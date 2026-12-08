"""Escucha continua con VAD adaptativo, anti-eco y transcripción Groq Whisper."""

from __future__ import annotations

from collections import deque
import io
import os
import re
import threading
import time
from typing import Callable
import wave

import numpy as np
from openai import OpenAI
import sounddevice as sd


_NOISE_HALLUCINATIONS = {
    "",
    ".",
    "...",
    "gracias",
    "gracias.",
    "subtítulos realizados por la comunidad de amara.org",
    "subtitulos realizados por la comunidad de amara.org",
    "suscríbete al canal",
}


class VoiceListener:
    """Captura micrófono con VAD adaptativo y activa Agnes por wake word 'Agnes'."""

    def __init__(
        self,
        on_transcript: Callable[[str], None],
        is_agnes_speaking: Callable[[], bool] | None = None,
        on_state_changed: Callable[[bool], None] | None = None,
        sample_rate: int = 16000,
        silence_cutoff_sec: float = 1.1,
        conversation_window_sec: float = 15.0,
    ) -> None:
        self.on_transcript = on_transcript
        self.is_agnes_speaking = is_agnes_speaking or (lambda: False)
        self.on_state_changed = on_state_changed
        self.sample_rate = sample_rate
        self.silence_cutoff_sec = silence_cutoff_sec
        self.conversation_window_sec = conversation_window_sec

        self._groq_api_key = os.getenv("GROQ_API_KEY", "").strip()
        self._client: OpenAI | None = (
            OpenAI(api_key=self._groq_api_key, base_url="https://api.groq.com/openai/v1")
            if self._groq_api_key
            else None
        )
        if self._client is None:
            print(
                "[VoiceListener] Aviso: falta GROQ_API_KEY en .env; la transcripción por micrófono está desactivada.",
                flush=True,
            )

        env_always_on = os.getenv("VOICE_ALWAYS_ON", "true").strip().lower() in {
            "1",
            "true",
            "yes",
            "si",
            "on",
        }
        self._listening = bool(env_always_on and self._client is not None)
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._conversation_until = 0.0
        self._cooldown_after_tts_until = 0.0

    def is_listening(self) -> bool:
        with self._lock:
            return self._listening

    def set_listening(self, enabled: bool) -> bool:
        with self._lock:
            if enabled and self._client is None:
                self._listening = False
            else:
                self._listening = bool(enabled)
            state = self._listening
        if self.on_state_changed is not None:
            try:
                self.on_state_changed(state)
            except Exception:
                pass
        return state

    def toggle(self) -> bool:
        return self.set_listening(not self.is_listening())

    def notify_agnes_replied(self) -> None:
        """Abre una ventana de conversación continua tras cada respuesta de Agnes."""
        self._conversation_until = time.monotonic() + self.conversation_window_sec

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, daemon=True, name="AgnesVoiceListener"
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None

    def _pcm_to_wav_bytes(self, pcm: np.ndarray) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)  # int16
            wf.setframerate(self.sample_rate)
            wf.writeframes(pcm.tobytes())
        return buf.getvalue()

    def _transcribe_pcm(self, pcm: np.ndarray) -> str:
        if self._client is None or len(pcm) < int(self.sample_rate * 0.35):
            return ""
        wav_bytes = self._pcm_to_wav_bytes(pcm)
        try:
            resp = self._client.audio.transcriptions.create(
                model="whisper-large-v3-turbo",
                file=("speech.wav", wav_bytes, "audio/wav"),
                language="es",
            )
            text = str(getattr(resp, "text", "") or "").strip()
        except Exception as exc:
            print(f"[VoiceListener] Error Groq Whisper: {exc}", flush=True)
            return ""
        if text.lower() in _NOISE_HALLUCINATIONS:
            return ""
        return text

    @staticmethod
    def _contains_wake_word(text: str) -> bool:
        return bool(re.search(r"\b(agnes|ágnes|agne)\b", text.lower()))

    def _handle_segment(self, pcm: np.ndarray) -> None:
        text = self._transcribe_pcm(pcm)
        if not text:
            return
        now = time.monotonic()
        in_window = now <= self._conversation_until
        has_wake = self._contains_wake_word(text)
        if not has_wake and not in_window:
            return
        self._conversation_until = now + self.conversation_window_sec
        print(f"[VoiceListener] Transcripción activa: {text}", flush=True)
        try:
            self.on_transcript(text)
        except Exception as exc:
            print(f"[VoiceListener] Error al despachar transcripción: {exc}", flush=True)

    def _run_loop(self) -> None:
        blocksize = int(self.sample_rate * 0.05)  # 50 ms por chunk (800 muestras)
        pre_roll: deque[np.ndarray] = deque(maxlen=6)  # ~300 ms previos al inicio de voz
        speech_chunks: list[np.ndarray] = []
        in_speech = False
        last_voice_ts = 0.0
        speech_start_ts = 0.0
        noise_rms = 90.0

        while not self._stop_event.is_set():
            if not self.is_listening():
                in_speech = False
                speech_chunks.clear()
                pre_roll.clear()
                time.sleep(0.2)
                continue

            try:
                with sd.InputStream(
                    samplerate=self.sample_rate,
                    channels=1,
                    dtype="int16",
                    blocksize=blocksize,
                ) as stream:
                    while not self._stop_event.is_set() and self.is_listening():
                        data, _overflowed = stream.read(blocksize)
                        mono = data[:, 0].copy()
                        now = time.monotonic()

                        # Anti-eco: pausar mientras Agnes reproduce audio + 0.35s de cola
                        if self.is_agnes_speaking():
                            self._cooldown_after_tts_until = now + 0.35
                            in_speech = False
                            speech_chunks.clear()
                            pre_roll.clear()
                            continue
                        if now < self._cooldown_after_tts_until:
                            in_speech = False
                            speech_chunks.clear()
                            pre_roll.clear()
                            continue

                        chunk_rms = float(np.sqrt(np.mean(mono.astype(np.float32) ** 2)))
                        threshold = max(220.0, noise_rms * 2.4)

                        if not in_speech:
                            pre_roll.append(mono)
                            if chunk_rms >= threshold:
                                in_speech = True
                                speech_start_ts = now
                                last_voice_ts = now
                                speech_chunks = list(pre_roll)
                            else:
                                # Ajuste adaptativo lento del piso de ruido ambiente
                                noise_rms = min(2500.0, max(40.0, 0.96 * noise_rms + 0.04 * chunk_rms))
                        else:
                            speech_chunks.append(mono)
                            if chunk_rms >= threshold * 0.85:
                                last_voice_ts = now
                            silence_elapsed = now - last_voice_ts
                            phrase_elapsed = now - speech_start_ts
                            if silence_elapsed >= self.silence_cutoff_sec or phrase_elapsed >= 15.0:
                                segment = np.concatenate(speech_chunks)
                                in_speech = False
                                speech_chunks.clear()
                                pre_roll.clear()
                                threading.Thread(
                                    target=self._handle_segment,
                                    args=(segment,),
                                    daemon=True,
                                    name="AgnesWhisperReq",
                                ).start()
            except Exception as exc:
                print(f"[VoiceListener] Micrófono no disponible o error de stream: {exc}", flush=True)
                in_speech = False
                speech_chunks.clear()
                pre_roll.clear()
                time.sleep(2.0)
