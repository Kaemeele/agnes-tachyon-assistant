
"""Sistema de audio hÃ­brido: .wav nativos + Fish Audio opcional + edge-tts gratuito + micrÃ³fono."""

from __future__ import annotations
import queue
import threading


import asyncio
import io
import os
import re
import tempfile
import wave
from pathlib import Path

import edge_tts
import numpy as np
import pygame
import requests
import speech_recognition as sr

from .config_loader import SOUNDS_DIR


DEFAULT_VOICE = os.getenv("AGNES_TTS_VOICE", "es-MX-MarinaNeural")
DEFAULT_RATE = os.getenv("AGNES_TTS_RATE", "+6%")
DEFAULT_PITCH = os.getenv("AGNES_TTS_PITCH", "+0Hz")
DEFAULT_FISH_REF_ID = os.getenv("FISH_AUDIO_REFERENCE_ID", "6e5b608cc921421ca5b25e8a72d6f526")
EDGE_FALLBACK_VOICES = ("es-MX-DaliaNeural", "es-CO-SalomeNeural")
CACHE_VOZ_DIR = Path(__file__).resolve().parent / "cache_voz"
F5_TTS_URL = "http://127.0.0.1:9881/tts"
F5_TTS_TIMEOUT = 180
F5_TTS_GAIN = 1.8

ACTION_CUES: dict[str, str] = {
    "activo": "Â¡Sensores de combate activados! Analizando tus reflejos en tiempo real.",
    "pausado": "Modo de observaciÃ³n en tiempo real desactivado.",
    "hp_bajo": "Â¡Cuidado, conejillo de indias! Tu vitalidad estÃ¡ crÃ­tica, cÃºrate ya.",
    "ultimate_lista": "Â¡EnergÃ­a al mÃ¡ximo! Tienes la definitiva lista para liberar.",
    "daÃ±o_recibido": "Â¡Impacto detectado! Esquiva y reposiciÃ³nate.",
}


_EMOJI_RE = re.compile(
    "["
    "\U0001F1E0-\U0001F1FF"
    "\U0001F300-\U0001FAFF"
    "\u2600-\u27BF"
    "\u2300-\u23FF"
    "\u2B00-\u2BFF"
    "\uFE0E\uFE0F\u200D"
    "]+",
    flags=re.UNICODE,
)


def clean_text_for_speech(text: str, max_chars: int = 350) -> str:
    """Sanitiza Markdown, cÃ³digo, URLs, emojis y sÃ­mbolos para una lectura fluida en espaÃ±ol."""
    cleaned = re.sub(r"\n*âš™ï¸\s*_Ejecutado en [^\n]+_", "", text)
    cleaned = re.sub(r"```[\s\S]*?```", " Revisa el cÃ³digo en pantalla. ", cleaned)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+|www\.\S+", "", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"^\s*#{1,6}\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*>\s*", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*[-*_]{3,}\s*$", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"^\s*[-*â€¢]\s+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"(\*{1,3}|_{1,3})([^*_]+?)\1", r"\2", cleaned)
    cleaned = _EMOJI_RE.sub(" ", cleaned)
    cleaned = re.sub(r"[|/\\\[\]{}~^@*#_<>`]+", " ", cleaned)
    cleaned = re.sub(r"\.{2,}", ", ", cleaned)
    cleaned = re.sub(r"!{2,}", "!", cleaned)
    cleaned = re.sub(r"\?{2,}", "?", cleaned)
    cleaned = re.sub(r"\s+([,;:.!?])", r"\1", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > max_chars:
        truncated = cleaned[:max_chars].rsplit(" ", 1)[0].rstrip(",;:")
        cleaned = truncated if truncated.endswith((".", "!", "?")) else truncated + "."
    if not re.search(r"[a-zA-ZÃ¡Ã©Ã­Ã³ÃºÃÃ‰ÃÃ“ÃšÃ±Ã‘0-9]", cleaned):
        return "Listo, revisa la pantalla."
    return cleaned


def _clean_text_for_tts(text: str, max_chars: int = 350) -> str:
    return clean_text_for_speech(text, max_chars=max_chars)


class AgnesVoice:
    """Reproductor de .wav locales, Fish Audio opcional, edge-tts gratuito y micrÃ³fono."""

    def __init__(
        self,
        voice: str = DEFAULT_VOICE,
        rate: str = DEFAULT_RATE,
        pitch: str = DEFAULT_PITCH,
    ) -> None:
        self.voice = voice
        self.rate = rate
        self.pitch = pitch
        self.fish_api_key = os.getenv("FISH_AUDIO_API_KEY", "").strip()
        self.fish_ref_id = DEFAULT_FISH_REF_ID
        self.voice_mode = os.getenv("VOICE_MODE", "tts").strip().lower()
        self.rvc_model_path = os.getenv("RVC_MODEL_PATH", "").strip()
        self.sfx_muted = False
        self._dance_channel = None
        self._tts_queue: queue.Queue[str | None] = queue.Queue()
        self._tts_worker = threading.Thread(
            target=self._tts_worker_loop, daemon=True, name="AgnesTTSQueue"
        )
        self._tts_worker.start()
        threading.Thread(
            target=self._preload_kokoro, daemon=True, name="AgnesKokoroPreload"
        ).start()
        self._mixer_ready = False
        self._init_mixer()
        self._sfx_cache: dict[str, pygame.mixer.Sound] = {}
        self._cue_cache: dict[str, pygame.mixer.Sound] = {}

    def precache_action_cues(self) -> dict[str, str]:
        """Genera una sola vez los clips MP3 cortos para alertas instantÃ¡neas de combate."""
        CACHE_VOZ_DIR.mkdir(parents=True, exist_ok=True)
        paths: dict[str, str] = {}
        for cue_name, phrase in ACTION_CUES.items():
            safe_name = cue_name.replace("Ã±", "n")
            target = CACHE_VOZ_DIR / f"{safe_name}.mp3"
            if not target.exists() or target.stat().st_size == 0:
                try:
                    self.synthesize_to_mp3(phrase, out_path=target)
                except Exception:
                    continue
            if target.exists():
                paths[cue_name] = str(target)
        return paths

    def play_cached_cue(self, nombre_cue: str) -> bool:
        """Reproduce de inmediato (<50ms) un clip cacheado en agnes_ai/cache_voz/."""
        if not self._mixer_ready:
            return False
        safe_name = nombre_cue.replace("Ã±", "n")
        path = CACHE_VOZ_DIR / f"{safe_name}.mp3"
        if not path.exists():
            self.precache_action_cues()
        if not path.exists():
            return False
        try:
            snd = self._cue_cache.get(nombre_cue)
            if snd is None:
                snd = pygame.mixer.Sound(str(path))
                self._cue_cache[nombre_cue] = snd
            snd.play()
            return True
        except Exception:
            try:
                pygame.mixer.music.load(str(path))
                pygame.mixer.music.play()
                return True
            except Exception:
                return False

    def set_sfx_muted(self, muted: bool) -> None:
        """Silencia o reactiva los efectos .wav y la voz TTS."""
        self.sfx_muted = muted
        if muted:
            self.stop_speaking()
            if self._dance_channel is not None:
                try:
                    self._dance_channel.stop()
                except Exception:
                    pass
                self._dance_channel = None

    def is_dance_audio_playing(self) -> bool:
        if self.sfx_muted:
            return False
        if self._dance_channel is not None:
            try:
                if self._dance_channel.get_busy():
                    return True
            except Exception:
                pass
        try:
            if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
                return True
        except Exception:
            pass
        return False

    def _init_mixer(self) -> None:
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=24000, size=-16, channels=2, buffer=512)
            self._mixer_ready = True
        except Exception:
            self._mixer_ready = False

    def play_wav(self, filename: str) -> None:
        """Reproduce un archivo .wav nativo de Release/Sounds/Agnes/ sin bloquear."""
        if not self._mixer_ready or self.sfx_muted:
            return
        path = SOUNDS_DIR / filename
        if not path.exists():
            return
        try:
            sound = self._sfx_cache.get(filename)
            if sound is None:
                sound = pygame.mixer.Sound(str(path))
                self._sfx_cache[filename] = sound
            channel = sound.play()
            if filename in {"mambo.wav", "emote3.wav", "emote4.wav"}:
                self._dance_channel = channel
        except Exception:
            pass

    @staticmethod
    def _amplify_wav_bytes(wav_bytes: bytes, gain: float = F5_TTS_GAIN) -> bytes:
        """Amplifica la amplitud de un WAV por `gain` haciendo clip entre -1.0 y 1.0."""
        try:
            with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                n_channels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                framerate = wf.getframerate()
                raw_frames = wf.readframes(wf.getnframes())

            if sampwidth == 2:
                samples = np.frombuffer(raw_frames, dtype=np.int16).astype(np.float32) / 32768.0
                amplified = np.clip(samples * gain, -1.0, 1.0)
                out_frames = (amplified * 32767.0).astype(np.int16).tobytes()
            elif sampwidth == 4:
                samples = np.frombuffer(raw_frames, dtype=np.int32).astype(np.float32) / 2147483648.0
                amplified = np.clip(samples * gain, -1.0, 1.0)
                out_frames = (amplified * 2147483647.0).astype(np.int32).tobytes()
            elif sampwidth == 1:
                samples = (np.frombuffer(raw_frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
                amplified = np.clip(samples * gain, -1.0, 1.0)
                out_frames = np.clip(amplified * 127.0 + 128.0, 0, 255).astype(np.uint8).tobytes()
            else:
                return wav_bytes

            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf_out:
                wf_out.setnchannels(n_channels)
                wf_out.setsampwidth(sampwidth)
                wf_out.setframerate(framerate)
                wf_out.writeframes(out_frames)
            return buf.getvalue()
        except Exception:
            return wav_bytes

    _kokoro_instance = None
    _kokoro_lock = threading.Lock()

    @classmethod
    def _get_kokoro(cls):
        if cls._kokoro_instance is not None:
            return cls._kokoro_instance
        with cls._kokoro_lock:
            if cls._kokoro_instance is None:
                from kokoro_onnx import Kokoro

                models_dir = Path(__file__).resolve().parent.parent / "assets" / "models"
                model_path = models_dir / "kokoro-v1.0.onnx"
                voices_path = models_dir / "voices-v1.0.bin"
                cls._kokoro_instance = Kokoro(str(model_path), str(voices_path))
        return cls._kokoro_instance

    def _synthesize_kokoro(self, text: str, out_path: Path) -> bool:
        """Sintetiza en español local usando Kokoro ONNX en CPU."""
        try:
            import soundfile as sf

            kokoro = self._get_kokoro()
            samples, sample_rate = kokoro.create(
                text, voice="ef_dora", speed=1.08, lang="es"
            )
            sf.write(str(out_path), samples, sample_rate)
            print("[TTS] Usando Kokoro ONNX local", flush=True)
            return True
        except Exception as exc:
            print(f"[TTS FALLBACK] Error Kokoro ONNX: {exc}", flush=True)
            return False

    def _synthesize_fish_audio(self, text: str, out_path: Path) -> bool:
        """Intenta sintetizar vÃ­a Fish Audio si hay FISH_AUDIO_API_KEY; cae a edge-tts si falla."""
        if not self.fish_api_key:
            return False
        try:
            resp = requests.post(
                "https://api.fish.audio/v1/tts",
                headers={
                    "Authorization": f"Bearer {self.fish_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "text": text,
                    "reference_id": self.fish_ref_id,
                    "format": "mp3",
                },
                timeout=15,
            )
            if resp.status_code in (401, 402, 429) or resp.status_code >= 400:
                return False
            if not resp.content:
                return False
            out_path.write_bytes(resp.content)
            return True
        except Exception:
            return False

    async def _synthesize_with_edge(self, text: str, out_path: Path) -> None:
        candidates = [self.voice, *(v for v in EDGE_FALLBACK_VOICES if v != self.voice)]
        last_err: Exception | None = None
        for voice_id in candidates:
            try:
                communicate = edge_tts.Communicate(
                    text, voice_id, rate=self.rate, pitch=self.pitch
                )
                await communicate.save(str(out_path))
                return
            except Exception as exc:
                last_err = exc
                continue
        if last_err is not None:
            raise last_err

    def _apply_rvc_if_enabled(self, audio_path: Path) -> Path:
        """Hook RVC: si VOICE_MODE=rvc y RVC_MODEL_PATH apunta a un .pth vÃ¡lido, convierte el timbre."""
        if self.voice_mode != "rvc" or not self.rvc_model_path:
            return audio_path
        model_path = Path(self.rvc_model_path)
        if not model_path.exists():
            return audio_path
        try:
            from rvc_python.infer import RVCInference  # type: ignore

            rvc_out = audio_path.with_name(f"rvc_{audio_path.name}")
            infer = RVCInference(device="cpu")
            infer.load_model(str(model_path))
            infer.infer_file(str(audio_path), str(rvc_out))
            return rvc_out if rvc_out.exists() else audio_path
        except Exception:
            return audio_path

    def synthesize_to_mp3(self, text: str, out_path: Path | None = None) -> Path:
        """Sintetiza el texto en español a un archivo de audio (F5-TTS -> fallback edge-tts + hook RVC)."""
        spoken_text = clean_text_for_speech(text) or "Listo."
        wav_tmp = out_path or (Path(tempfile.gettempdir()) / f"agnes_tts_{os.getpid()}.wav")
        if self._synthesize_kokoro(spoken_text, wav_tmp):
            tmp_file = wav_tmp
        else:
            tmp_file = out_path or (Path(tempfile.gettempdir()) / f"agnes_tts_{os.getpid()}.mp3")
            try:
                asyncio.run(self._synthesize_with_edge(spoken_text, tmp_file))
            except Exception as exc:
                print(f"[TTS Error] edge-tts fallback falló: {exc}")
                raise
        final_file = self._apply_rvc_if_enabled(tmp_file)
        if final_file != tmp_file and tmp_file.exists():
            try:
                tmp_file.unlink()
            except OSError:
                pass
        return final_file

    def _tts_worker_loop(self) -> None:
        while True:
            sentence = self._tts_queue.get()
            try:
                if sentence is None:
                    break
                if sentence.strip() and not self.sfx_muted:
                    self.speak_blocking(sentence)
            except Exception:
                pass
            finally:
                self._tts_queue.task_done()

    def enqueue_sentence(self, sentence: str) -> None:
        clean = clean_text_for_speech(sentence).strip()
        if clean and not self.sfx_muted:
            self._tts_queue.put(clean)

    def clear_tts_queue(self) -> None:
        while not self._tts_queue.empty():
            try:
                self._tts_queue.get_nowait()
                self._tts_queue.task_done()
            except queue.Empty:
                break

    def _preload_kokoro(self) -> None:
        """Precarga kokoro-onnx en segundo plano al arrancar."""
        try:
            from kokoro_onnx import Kokoro  # type: ignore
            model_path = os.getenv("KOKORO_MODEL_PATH", "kokoro-v1.0.onnx")
            voices_path = os.getenv("KOKORO_VOICES_PATH", "voices-v1.0.bin")
            if Path(model_path).exists() and Path(voices_path).exists():
                self._kokoro_instance = Kokoro(model_path, voices_path)
        except Exception:
            pass

    def _synthesize_kokoro_wav(self, text: str) -> Path | None:
        """Sintetiza audio local con kokoro-onnx (ef_dora) si el modelo está disponible."""
        try:
            from kokoro_onnx import Kokoro  # type: ignore
        except Exception:
            return None

        model_path = os.getenv("KOKORO_MODEL_PATH", "kokoro-v1.0.onnx")
        voices_path = os.getenv("KOKORO_VOICES_PATH", "voices-v1.0.bin")
        if not (Path(model_path).exists() and Path(voices_path).exists()):
            return None

        kokoro = getattr(self, "_kokoro_instance", None)
        if kokoro is None:
            kokoro = Kokoro(model_path, voices_path)
            self._kokoro_instance = kokoro

        samples, sample_rate = kokoro.create(
            text, voice="ef_dora", speed=1.15, lang="es"
        )
        fd, tmp_name = tempfile.mkstemp(prefix="agnes_kokoro_", suffix=".wav")
        os.close(fd)
        tmp_path = Path(tmp_name)
        pcm = np.clip(samples * 32767.0, -32768, 32767).astype(np.int16)
        with wave.open(str(tmp_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(int(sample_rate))
            wf.writeframes(pcm.tobytes())
        return tmp_path

    def _synthesize_fish_local(self, text: str) -> Path | None:
        """Prioridad 1: Servidor local de Fish Speech con audio de referencia japonés."""
        fish_url = os.getenv("FISH_LOCAL_URL", "http://192.168.0.167:8080/v1/tts").strip()
        if not fish_url:
            return None
        ref_audio_path = Path(os.getenv("FISH_REF_AUDIO", "assets/agnes_ref_jp.wav").strip())
        ref_text = os.getenv("FISH_REF_TEXT", "").strip()
        try:
            payload: dict[str, object] = {"text": text, "format": "wav"}
            if ref_audio_path.exists():
                import base64
                payload["references"] = [
                    {
                        "audio": base64.b64encode(ref_audio_path.read_bytes()).decode("ascii"),
                        "text": ref_text,
                    }
                ]
            resp = requests.post(fish_url, json=payload, timeout=0.35)
            if resp.status_code != 200 or not resp.content:
                return None
            fd, tmp_name = tempfile.mkstemp(prefix="agnes_fish_", suffix=".wav")
            os.close(fd)
            tmp_path = Path(tmp_name)
            tmp_path.write_bytes(resp.content)
            return tmp_path
        except Exception:
            return None

    def speak_blocking(self, text: str, reaction_wav: str | None = None) -> None:
        """Sintetiza únicamente en español (Fish Speech -> edge-tts -> kokoro-onnx ef_dora)."""
        if self.sfx_muted:
            return
        if reaction_wav:
            self.play_wav(reaction_wav)

        spoken_text = clean_text_for_speech(text)
        if not spoken_text or not self._mixer_ready:
            return

        final_file: Path | None = None
        try:
            final_file = self._synthesize_fish_local(spoken_text)
            if final_file is None:
                try:
                    final_file = self.synthesize_to_mp3(spoken_text)
                except Exception:
                    final_file = self._synthesize_kokoro_wav(spoken_text)
            if final_file is None:
                return
            pygame.mixer.music.load(str(final_file))
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                pygame.time.wait(50)
            pygame.mixer.music.unload()
        except Exception:
            pass
        finally:
            if final_file and final_file.exists():
                try:
                    final_file.unlink()
                except OSError:
                    pass

    def is_speaking(self) -> bool:
        """Indica si pygame estÃ¡ reproduciendo voz de Agnes en este momento."""
        if not self._mixer_ready:
            return False
        try:
            return bool(pygame.mixer.music.get_busy())
        except Exception:
            return False

    def stop_speaking(self) -> None:
        """Detiene la reproducciÃ³n actual de voz."""
        if self._mixer_ready:
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass

    def listen_once(self, language: str = "es-ES", timeout: int = 5, phrase_time_limit: int = 15) -> str:
        """Escucha una frase del micrÃ³fono y la transcribe usando reconocimiento gratuito."""
        recognizer = sr.Recognizer()
        try:
            with sr.Microphone() as source:
                recognizer.adjust_for_ambient_noise(source, duration=0.4)
                audio = recognizer.listen(source, timeout=timeout, phrase_time_limit=phrase_time_limit)
            return recognizer.recognize_google(audio, language=language)
        except (OSError, AttributeError):
            try:
                import sounddevice as sd

                sample_rate = 16000
                duration = min(6, phrase_time_limit)
                recording = sd.rec(
                    int(duration * sample_rate),
                    samplerate=sample_rate,
                    channels=1,
                    dtype="int16",
                )
                sd.wait()
                audio = sr.AudioData(recording.tobytes(), sample_rate, 2)
                return recognizer.recognize_google(audio, language=language)
            except Exception as exc:
                raise RuntimeError(
                    "MicrÃ³fono no disponible en este equipo. Puedes seguir usando el chat por texto."
                ) from exc
