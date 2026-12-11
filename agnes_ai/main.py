"""Orquestador principal de Agnes Tachyon AI con hilos QThread."""

from __future__ import annotations

import ctypes
import os
import re
import sys
import threading

from dotenv import load_dotenv
from PyQt6.QtCore import QObject, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from .action_observer import ActionObserver
from .brain import AgnesBrain
from .config_loader import ROOT_DIR, load_agnes_config
from .pet_window import AgnesPetWindow, PetState
from .telegram_bridge import start_telegram_bridge
from .vision import analizar_ventana_principal
from .voice import AgnesVoice
from .voice_listener import VoiceListener


class BrainWorker(QObject):
    """Ejecuta consultas a Gemini en un hilo separado para no congelar la UI."""

    finished = pyqtSignal(str)
    failed = pyqtSignal(str)
    tier_changed = pyqtSignal(int)
    notice = pyqtSignal(str)

    def __init__(self, brain: AgnesBrain, prompt: str, voice: AgnesVoice | None = None) -> None:
        super().__init__()
        self.brain = brain
        self.prompt = prompt
        self.voice = voice

    def run(self) -> None:
        try:
            from .router import ModelRouter

            tier, _ = ModelRouter.classify_tier(self.prompt)
            self.tier_changed.emit(tier)
            reply = self.brain.ask(
                self.prompt,
                on_chat_notice=self.notice.emit,
                on_voice_notice=self.voice.enqueue_sentence if self.voice else None,
            )
            self.finished.emit(reply or "...")
        except Exception as exc:
            self.failed.emit(f"Error en el laboratorio: {exc}")


class SpeechWorker(QObject):
    """Sintetiza con edge-tts y reproduce con pygame en un hilo separado."""

    finished = pyqtSignal()
    speaking_changed = pyqtSignal(bool)

    def __init__(self, voice: AgnesVoice, text: str, reaction_wav: str | None = None) -> None:
        super().__init__()
        self.voice = voice
        self.text = text
        self.reaction_wav = reaction_wav

    def run(self) -> None:
        self.speaking_changed.emit(True)
        try:
            self.voice.speak_blocking(self.text, reaction_wav=self.reaction_wav)
        finally:
            self.speaking_changed.emit(False)
            self.finished.emit()


class MicWorker(QObject):
    """Captura voz del micrófono en segundo plano."""

    recognized = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, voice: AgnesVoice) -> None:
        super().__init__()
        self.voice = voice

    def run(self) -> None:
        try:
            text = self.voice.listen_once()
            self.recognized.emit(text)
        except Exception as exc:
            self.failed.emit(f"No pude escucharte bien, conejillo de indias: {exc}")


class MainWindowWorker(QObject):
    """Captura y analiza la ventana principal (F7) en segundo plano."""

    finished = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, brain: AgnesBrain) -> None:
        super().__init__()
        self.brain = brain

    def run(self) -> None:
        try:
            res = analizar_ventana_principal(self.brain)
            if res.get("ok"):
                self.finished.emit(f"🪟 [{res.get('titulo', 'Ventana')}]\n{res['analisis']}")
            else:
                self.failed.emit(f"⚠️ {res.get('error', 'No se pudo analizar la ventana principal.')}")
        except Exception as exc:
            self.failed.emit(f"⚠️ Error al analizar ventana principal: {exc}")


class GameCopilotWorker(QObject):
    """Ejecuta el análisis táctico de turno en segundo plano."""

    finished = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, brain: AgnesBrain) -> None:
        super().__init__()
        self.brain = brain

    def run(self) -> None:
        try:
            res = self.brain.game_copilot.analizar_turno_actual()
            if res.get("ok"):
                self.finished.emit(f"🎮 [{res.get('juego', 'Juego')}]\n{res['consejo']}")
            else:
                self.failed.emit(f"⚠️ {res.get('error', 'No se pudo analizar el turno.')}")
        except Exception as exc:
            self.failed.emit(f"⚠️ Error en Copiloto Gamer: {exc}")


class AgnesAppController(QObject):
    """Conecta la ventana PyQt6, el cerebro Gemini y el sistema de audio."""

    confirmation_requested = pyqtSignal(str, str, object)
    pet_visibility_requested = pyqtSignal(bool, object)
    observer_event_received = pyqtSignal(str, str)
    voice_transcript_received = pyqtSignal(str)
    mic_state_changed = pyqtSignal(bool)
    _worker_done = pyqtSignal(object, object, object)

    def __init__(self) -> None:
        super().__init__()
        self.config = load_agnes_config()
        self.voice = AgnesVoice()
        self.window = AgnesPetWindow(self.config)
        self._active_threads: list[QThread] = []
        self._active_workers: list[QObject] = []
        self._worker_done.connect(self._cleanup_worker, Qt.ConnectionType.QueuedConnection)

        self.action_observer = ActionObserver(on_event=self._emit_observer_event)
        self.observer_event_received.connect(
            self._handle_observer_event, Qt.ConnectionType.QueuedConnection
        )

        self.confirmation_requested.connect(
            self.window.ask_confirmation, Qt.ConnectionType.QueuedConnection
        )
        self.pet_visibility_requested.connect(
            self.window.set_visibility_sync, Qt.ConnectionType.QueuedConnection
        )

        try:
            self.brain: AgnesBrain | None = AgnesBrain(
                confirm_callback=self._confirm_action,
                hide_pet_callback=self._set_pet_hidden,
                observer_control_callback=self._control_action_observer,
            )
        except Exception as exc:
            self.brain = None
            self.window.chat_bar.set_response(str(exc))

        self.window.play_sound_requested.connect(self.voice.play_wav)
        self.window.chat_message_submitted.connect(self.handle_user_message)
        self.window.mic_requested.connect(self.handle_mic_request)
        self.window.ptt_triggered.connect(self.handle_mic_request)
        self.window.game_analyze_requested.connect(self.handle_game_analysis)
        self.window.main_window_analyze_requested.connect(self.handle_main_window_analysis)
        self.window.action_observer_toggle_requested.connect(self.toggle_action_observer)
        self.window.mic_toggle_requested.connect(self.toggle_open_mic)
        self.window.chat_bar.sfx_toggled.connect(self.voice.set_sfx_muted)
        import time as _time
        self._last_activity_ts = _time.monotonic()
        self._inactivity_timer = QTimer(self.window)
        self._inactivity_timer.setInterval(10_000)
        self._inactivity_timer.timeout.connect(
            lambda: self.window.check_inactivity_sleep(
                _time.monotonic() - self._last_activity_ts, threshold=300.0
            )
        )
        self._inactivity_timer.start()

        self.voice_transcript_received.connect(
            self.handle_user_message, Qt.ConnectionType.QueuedConnection
        )
        self.mic_state_changed.connect(
            lambda active: self.window.set_mic_active_ui(active, flash=True),
            Qt.ConnectionType.QueuedConnection,
        )
        self.voice_listener = VoiceListener(
            on_transcript=self.voice_transcript_received.emit,
            is_agnes_speaking=self.voice.is_speaking,
            on_state_changed=self.mic_state_changed.emit,
        )
        self.window.set_mic_active_ui(self.voice_listener.is_listening(), flash=False)
        self.voice_listener.start()

        # Precarga silenciosa de clips instantáneos para combate (<50ms)
        threading.Thread(
            target=self.voice.precache_action_cues, daemon=True, name="AgnesVoicePrecache"
        ).start()

        # Puente móvil de Telegram (opcional si hay token e ID en .env)
        self.telegram_bridge = (
            start_telegram_bridge(
                self.brain,
                self.voice,
                mic_control_callback=self._set_open_mic,
            )
            if self.brain is not None
            else None
        )

        # Temporizador Pomodoro / descanso (por defecto 90 minutos)
        pomodoro_min = int(os.getenv("POMODORO_MINUTES", "90") or "0")
        self.pomodoro_timer: QTimer | None = None
        if pomodoro_min > 0:
            self.pomodoro_timer = QTimer(self)
            self.pomodoro_timer.timeout.connect(
                lambda: self._trigger_pomodoro_reminder(pomodoro_min)
            )
            self.pomodoro_timer.start(pomodoro_min * 60 * 1000)

        if self.brain is not None:
            threading.Thread(
                target=self._warmup_tier1_model, daemon=True, name="AgnesTier1Warmup"
            ).start()

    def _warmup_tier1_model(self) -> None:
        """Precalienta el modelo de Nivel 1 en el nodo Ollama activo."""
        if self.brain is None:
            return
        try:
            import json
            import urllib.request

            decision = self.brain.router.resolve_route("hola", es_voz=True)
            if decision and decision.provider.startswith("ollama_") and decision.base_url:
                payload = json.dumps(
                    {"model": decision.model, "prompt": "", "keep_alive": "30m"}
                ).encode("utf-8")
                req = urllib.request.Request(
                    f"{decision.base_url.rstrip('/')}/api/generate",
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=2.5):
                    pass
        except Exception:
            pass

    def _set_pet_hidden(self, hidden: bool) -> None:
        ev = threading.Event()
        self.pet_visibility_requested.emit(hidden, ev)
        ev.wait(timeout=1.0)

    def _trigger_pomodoro_reminder(self, minutes: int) -> None:
        msg = (
            f"¡Hey, mi conejillo de indias! Llevas {minutes} minutos continuos en el laboratorio... "
            "¡Es hora de estirar las piernas y tomar agua!"
        )
        self.window.chat_bar.set_response(msg)
        self.window.start_talking()
        speech_worker = SpeechWorker(self.voice, msg, reaction_wav=None)
        speech_worker.finished.connect(self.window.finish_talking)
        self._run_in_thread(speech_worker)

    def _confirm_action(self, title: str, message: str) -> bool:
        holder: dict = {"event": threading.Event(), "approved": False}
        self.confirmation_requested.emit(title, message, holder)
        holder["event"].wait()
        return bool(holder["approved"])

    def _run_in_thread(self, worker: QObject, on_cleanup=None) -> None:
        thread = QThread()
        worker.moveToThread(thread)
        thread.started.connect(worker.run)

        def _notify(*_args) -> None:
            self._worker_done.emit(thread, worker, on_cleanup)

        for sig_name in ("finished", "failed", "recognized"):
            sig = getattr(worker, sig_name, None)
            if sig is not None:
                sig.connect(_notify, Qt.ConnectionType.DirectConnection)

        self._active_threads.append(thread)
        self._active_workers.append(worker)
        thread.start()

    def _cleanup_worker(self, thread: QThread, worker: QObject, on_cleanup) -> None:
        if worker not in self._active_workers:
            return
        if on_cleanup:
            on_cleanup()
        thread.quit()
        thread.wait(2000)
        if thread in self._active_threads:
            self._active_threads.remove(thread)
        self._active_workers.remove(worker)
        worker.deleteLater()
        thread.deleteLater()

    def handle_user_message(self, prompt: str) -> None:
        if self.brain is None:
            self.window.chat_bar.set_response(
                "Falta GEMINI_API_KEY en .env. Configúrala antes de iniciar el experimento."
            )
            return

        for attached in re.findall(r"\[Archivo adjunto:\s*([^\]]+)\]", prompt):
            self.brain.register_attached_file(attached)

        self.voice.stop_speaking()
        self.window.chat_bar.set_busy(True, "🧪 Analizando hipótesis...")
        self.window.set_state(PetState.EMOTE, anim_name="emote4", play_sfx=False)

        worker = BrainWorker(self.brain, prompt, voice=self.voice)
        worker.finished.connect(self._on_brain_reply)
        worker.failed.connect(self._on_brain_error)
        worker.tier_changed.connect(self.window.router_tier_changed)
        worker.notice.connect(self.window.chat_notice_requested)
        self._run_in_thread(worker)

    def _on_brain_reply(self, reply: str) -> None:
        self.voice_listener.notify_agnes_replied()
        self.window.chat_bar.set_response(reply)
        self.window.start_talking()

        speech_worker = SpeechWorker(self.voice, reply, reaction_wav=None)
        speech_worker.speaking_changed.connect(self.window.voice_playback_changed)
        speech_worker.finished.connect(self.window.finish_talking)
        self._run_in_thread(speech_worker)

    def _on_brain_error(self, err: str) -> None:
        self.window.chat_bar.set_response(err)
        self.window.finish_talking()

    def handle_mic_request(self) -> None:
        self.voice.stop_speaking()
        self.window.chat_bar.set_busy(True, "🎤 Escuchando... habla ahora.")
        mic_worker = MicWorker(self.voice)
        mic_worker.recognized.connect(self.handle_user_message)
        mic_worker.failed.connect(self._on_brain_error)
        self._run_in_thread(mic_worker)

    def _emit_observer_event(self, cue: str, message: str) -> None:
        self.observer_event_received.emit(cue, message)

    def _handle_observer_event(self, cue: str, message: str) -> None:
        self.voice.play_cached_cue(cue)
        self.window.chat_bar.set_response(f"⚡ {message}")
        self.window.set_observer_active_ui(self.action_observer.is_running())

    def toggle_action_observer(self) -> None:
        active = self.action_observer.toggle()
        self.window.set_observer_active_ui(active)

    def _set_open_mic(self, enabled: bool) -> bool:
        return self.voice_listener.set_listening(enabled)

    def toggle_open_mic(self) -> None:
        active = self.voice_listener.toggle()
        self.window.set_mic_active_ui(active, flash=True)
        self.voice.play_wav("petted.wav" if active else "click.wav")

    def _control_action_observer(self, action: str, target_state: bool | None) -> dict:
        if action == "set":
            if target_state:
                self.action_observer.start()
            else:
                self.action_observer.stop()
            self.window.observer_ui_changed.emit(self.action_observer.is_running())
        return {"ok": True, **self.action_observer.status()}

    def handle_main_window_analysis(self) -> None:
        if self.brain is None:
            self.window.chat_bar.set_response("Falta configurar una API key en .env.")
            return
        self.voice.stop_speaking()
        self.voice.play_wav("click.wav")
        if not self.window.chat_bar.isVisible():
            self.window.toggle_chat_bar()
        self.window.chat_bar.set_busy(True, "🪟 Capturando ventana principal...")
        self.window.set_state(PetState.EMOTE, anim_name="emote4", play_sfx=False)
        worker = MainWindowWorker(self.brain)
        worker.finished.connect(self._on_brain_reply)
        worker.failed.connect(self._on_brain_error)
        self._run_in_thread(worker)

    def handle_game_analysis(self) -> None:
        if self.brain is None:
            self.window.chat_bar.set_response("Falta configurar una API key en .env.")
            return
        self.voice.stop_speaking()
        if not self.window.chat_bar.isVisible():
            self.window.toggle_chat_bar()
        self.window.chat_bar.set_busy(True, "🎮 Analizando turno de juego...")
        self.window.set_state(PetState.EMOTE, anim_name="emote4", play_sfx=False)
        worker = GameCopilotWorker(self.brain)
        worker.finished.connect(self._on_brain_reply)
        worker.failed.connect(self._on_brain_error)
        self._run_in_thread(worker)

    def show(self) -> None:
        self.window.ensure_visible_on_screen()
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()


def _save_openrouter_key_to_env(api_key: str) -> None:
    env_path = ROOT_DIR / ".env"
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    updated = False
    new_lines: list[str] = []
    for line in lines:
        if line.strip().startswith("OPENROUTER_API_KEY="):
            new_lines.append(f"OPENROUTER_API_KEY={api_key}")
            updated = True
        else:
            new_lines.append(line)
    if not updated:
        new_lines.insert(0, f"OPENROUTER_API_KEY={api_key}")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    os.environ["OPENROUTER_API_KEY"] = api_key


def _prompt_api_key_if_missing() -> None:
    """Si no hay ninguna API key configurada, pide OPENROUTER_API_KEY en un diálogo visual."""
    load_dotenv(ROOT_DIR / ".env", override=True)
    if any(
        os.getenv(k, "").strip()
        for k in ("OPENROUTER_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY")
    ):
        return

    dlg = QDialog()
    dlg.setWindowTitle("Configuración inicial - Agnes Tachyon AI")
    dlg.setFixedWidth(440)
    layout = QVBoxLayout(dlg)

    info = QLabel(
        'Para activar el cerebro de Agnes necesitas una API Key gratuita de OpenRouter.<br>'
        'Consíguela en segundos aquí: '
        '<a href="https://openrouter.ai/keys">https://openrouter.ai/keys</a>'
    )
    info.setOpenExternalLinks(True)
    info.setWordWrap(True)

    key_input = QLineEdit()
    key_input.setPlaceholderText("Pega aquí tu OPENROUTER_API_KEY (sk-or-v1-...)")

    btn_row = QHBoxLayout()
    save_btn = QPushButton("Guardar e iniciar")
    skip_btn = QPushButton("Omitir por ahora")
    save_btn.clicked.connect(dlg.accept)
    skip_btn.clicked.connect(dlg.reject)
    btn_row.addStretch()
    btn_row.addWidget(skip_btn)
    btn_row.addWidget(save_btn)

    layout.addWidget(info)
    layout.addWidget(key_input)
    layout.addLayout(btn_row)

    if dlg.exec() == int(QDialog.DialogCode.Accepted):
        entered = key_input.text().strip()
        if entered:
            _save_openrouter_key_to_env(entered)


_SINGLE_INSTANCE_MUTEX = None


def _acquire_single_instance_mutex() -> bool:
    """Garantiza una única instancia activa en Windows evitando conflictos en Telegram."""
    global _SINGLE_INSTANCE_MUTEX
    if os.name != "nt":
        return True
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, False, "Local\\AgnesTachyonAI_SingleInstance_Mutex")
    if not handle:
        return True
    _SINGLE_INSTANCE_MUTEX = handle
    # ERROR_ALREADY_EXISTS = 183
    return kernel32.GetLastError() != 183


def main() -> int:
    # Bajo pythonw.exe sys.stdout/stderr pueden ser None; redirigir a log para no perder errores
    if sys.stdout is None or sys.stderr is None:
        log_fh = open(ROOT_DIR / "agnes_app.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_fh
        if sys.stderr is None:
            sys.stderr = log_fh

    if not _acquire_single_instance_mutex():
        print("[AgnesAI] Ya hay una instancia activa ejecutándose.", flush=True)
        return 0
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    _prompt_api_key_if_missing()
    controller = AgnesAppController()
    controller.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
