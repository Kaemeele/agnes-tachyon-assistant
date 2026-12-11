"""Puente móvil privado y gratuito vía Telegram para controlar a Agnes desde el celular."""

from __future__ import annotations

import asyncio
import io
import logging
import os
import socket
import tempfile
import threading
import traceback
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import Conflict, NetworkError, TimedOut
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .brain import AgnesBrain
from .config_loader import ROOT_DIR
from .voice import AgnesVoice


LOG_PATH = ROOT_DIR / "telegram_bridge.log"
_tg_logger = logging.getLogger("agnes.telegram")
if not _tg_logger.handlers:
    _tg_logger.setLevel(logging.INFO)
    _fh = logging.FileHandler(LOG_PATH, encoding="utf-8")
    _fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    _tg_logger.addHandler(_fh)


class TelegramBridge:
    """Ejecuta python-telegram-bot en un hilo daemon aislado."""

    def __init__(
        self,
        token: str,
        allowed_user_id: int,
        brain: AgnesBrain,
        voice: AgnesVoice,
        mic_control_callback=None,
    ) -> None:
        self.token = token
        self.allowed_user_id = allowed_user_id
        self.brain = brain
        self.voice = voice
        self.mic_control_callback = mic_control_callback
        self.audio_mode = False

        self._loop: asyncio.AbstractEventLoop | None = None
        self._app: Application | None = None
        self._stop_event: asyncio.Event | None = None
        self._conflict_detected = False
        self._pending_confirms: dict[str, dict[str, Any]] = {}
        self._thread: threading.Thread | None = None

    def _is_authorized(self, update: Update) -> bool:
        user = update.effective_user
        return user is not None and user.id == self.allowed_user_id

    def _remote_confirm(self, title: str, message: str) -> bool:
        """Envía botones inline en Telegram y espera aprobación remota del usuario."""
        if self._loop is None or self._app is None:
            return False

        req_id = uuid.uuid4().hex[:10]
        holder: dict[str, Any] = {"event": threading.Event(), "approved": False}
        self._pending_confirms[req_id] = holder

        keyboard = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("✅ Aprobar", callback_data=f"confirm:{req_id}:yes"),
                    InlineKeyboardButton("❌ Cancelar", callback_data=f"confirm:{req_id}:no"),
                ]
            ]
        )
        text = f"🔐 *{title}*\n\n{message}"

        sent_msg_id: int | None = None

        async def _send() -> None:
            nonlocal sent_msg_id
            assert self._app is not None
            msg = await self._app.bot.send_message(
                chat_id=self.allowed_user_id,
                text=text[:3900],
                reply_markup=keyboard,
            )
            sent_msg_id = msg.message_id

        async def _expire_buttons() -> None:
            if sent_msg_id is None or self._app is None:
                return
            try:
                await self._app.bot.edit_message_text(
                    chat_id=self.allowed_user_id,
                    message_id=sent_msg_id,
                    text="⏱️ Tiempo agotado (120s) — acción cancelada automáticamente.",
                )
            except Exception:
                pass

        try:
            asyncio.run_coroutine_threadsafe(_send(), self._loop).result(timeout=10)
            responded = holder["event"].wait(timeout=120)
            if not responded:
                asyncio.run_coroutine_threadsafe(_expire_buttons(), self._loop)
                return False
            return bool(holder["approved"])
        except Exception:
            return False
        finally:
            self._pending_confirms.pop(req_id, None)

    async def _on_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update) or update.callback_query is None:
            return
        query = update.callback_query
        await query.answer()
        data = query.data or ""
        parts = data.split(":")
        if len(parts) != 3 or parts[0] != "confirm":
            return
        _, req_id, choice = parts
        holder = self._pending_confirms.get(req_id)
        if holder is None:
            await query.edit_message_text("⏱️ Solicitud expirada.")
            return
        approved = choice == "yes"
        holder["approved"] = approved
        holder["event"].set()
        status = "✅ Aprobado desde tu celular." if approved else "❌ Cancelado desde tu celular."
        await query.edit_message_text(status)

    async def _cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update) or update.message is None:
            return
        await update.message.reply_text(
            "⚗️ ¡Conexión móvil establecida, conejillo de indias!\n"
            "Comandos disponibles:\n"
            "• Escríbeme cualquier consulta.\n"
            "• /voz <mensaje> — Responde con nota de voz en español.\n"
            "• /audio — Activa o desactiva notas de voz automáticas.\n"
            "• /mic_on — Enciende el micrófono abierto en tu PC.\n"
            "• /mic_off — Silencia el micrófono abierto en tu PC.\n"
            "• /pantalla — Envía una captura actual de tu PC."
        )

    async def _cmd_mic_on(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update) or update.message is None:
            return
        if self.mic_control_callback is None:
            await update.message.reply_text("⚠️ El control de micrófono abierto no está disponible.")
            return
        active = await asyncio.to_thread(self.mic_control_callback, True)
        if active:
            await update.message.reply_text("🎙️ Micrófono abierto activado en el PC (di 'Agnes' para hablar).")
        else:
            await update.message.reply_text("⚠️ No se pudo activar el micrófono abierto (verifica GROQ_API_KEY).")

    async def _cmd_mic_off(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update) or update.message is None:
            return
        if self.mic_control_callback is None:
            await update.message.reply_text("⚠️ El control de micrófono abierto no está disponible.")
            return
        await asyncio.to_thread(self.mic_control_callback, False)
        await update.message.reply_text("🔇 Micrófono abierto silenciado en el PC.")

    async def _cmd_audio_toggle(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update) or update.message is None:
            return
        self.audio_mode = not self.audio_mode
        state = "activado 🔊" if self.audio_mode else "desactivado 🔇"
        await update.message.reply_text(f"Modo nota de voz automática {state}.")

    async def _cmd_pantalla(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update) or update.message is None:
            return
        try:
            jpeg_bytes, width, height = await asyncio.to_thread(self.brain.capture_screen_bytes)
            bio = io.BytesIO(jpeg_bytes)
            bio.name = "pantalla.jpg"
            await update.message.reply_photo(
                photo=bio, caption=f"🖥️ Captura de tu PC ({width}x{height})"
            )
        except Exception as exc:
            await update.message.reply_text(f"⚠️ Error al capturar pantalla: {exc}")

    async def _process_chat(self, update: Update, prompt: str, send_voice: bool) -> None:
        assert update.message is not None
        _tg_logger.info("Mensaje recibido (user_id=%s): %s", self.allowed_user_id, prompt[:200])
        try:
            reply = await asyncio.wait_for(
                asyncio.to_thread(
                    self.brain.ask, prompt, self._remote_confirm, send_voice
                ),
                timeout=30.0,
            )
            _tg_logger.info("Respuesta generada (%d chars)", len(reply))
        except asyncio.TimeoutError:
            _tg_logger.error("Timeout (>30s) procesando mensaje: %s", prompt[:120])
            await update.message.reply_text(
                "⏱️ El modelo tardó demasiado (>30s) por saturación de red. Intenta de nuevo."
            )
            return
        except Exception as exc:
            _tg_logger.error("Error en brain.ask: %s\n%s", exc, traceback.format_exc())
            await update.message.reply_text(f"⚠️ Error en el laboratorio: {exc}")
            return

        for i in range(0, len(reply), 3900):
            await update.message.reply_text(reply[i : i + 3900])

        if send_voice:
            tmp_mp3 = Path(tempfile.gettempdir()) / f"agnes_tg_{uuid.uuid4().hex[:8]}.mp3"
            try:
                out_file = await asyncio.to_thread(self.voice.synthesize_to_mp3, reply, tmp_mp3)
                with open(out_file, "rb") as audio_fh:
                    await update.message.reply_voice(voice=audio_fh)
                if out_file != tmp_mp3 and out_file.exists():
                    out_file.unlink()
            except Exception as exc:
                await update.message.reply_text(f"⚠️ No pude generar la nota de voz: {exc}")
            finally:
                if tmp_mp3.exists():
                    try:
                        tmp_mp3.unlink()
                    except OSError:
                        pass

    async def _cmd_voz(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update) or update.message is None:
            return
        prompt = " ".join(context.args).strip()
        if not prompt:
            await update.message.reply_text("Uso: /voz <tu pregunta o mensaje>")
            return
        await self._process_chat(update, prompt, send_voice=True)

    def _transcribe_ogg_bytes(self, ogg_bytes: bytes) -> str:
        """Transcribe una nota de voz .ogg usando Groq Whisper (si hay clave) o Gemini."""
        if self.brain.groq_client:
            try:
                bio = io.BytesIO(ogg_bytes)
                bio.name = "voice.ogg"
                tr = self.brain.groq_client.audio.transcriptions.create(
                    model="whisper-large-v3-turbo",
                    file=bio,
                    language="es",
                )
                if getattr(tr, "text", "").strip():
                    return tr.text.strip()
            except Exception:
                pass

        if self.brain.gemini_client:
            from google.genai import types as genai_types

            for model_id in ("gemini-3.1-flash-lite-preview", "gemini-3.1-flash-lite"):
                try:
                    resp = self.brain.gemini_client.models.generate_content(
                        model=model_id,
                        contents=[
                            "Transcribe exactamente este audio en español sin agregar comentarios.",
                            genai_types.Part.from_bytes(data=ogg_bytes, mime_type="audio/ogg"),
                        ],
                    )
                    if (resp.text or "").strip():
                        return resp.text.strip()
                except Exception:
                    continue

        raise RuntimeError(
            "Configura GROQ_API_KEY o GEMINI_API_KEY en .env para transcribir notas de voz."
        )

    async def _on_voice(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update) or update.message is None or update.message.voice is None:
            return
        try:
            tg_file = await context.bot.get_file(update.message.voice.file_id)
            buf = io.BytesIO()
            await tg_file.download_to_memory(out=buf)
            transcript = await asyncio.to_thread(self._transcribe_ogg_bytes, buf.getvalue())
            await update.message.reply_text(f"🎙️ Escuché: \"{transcript}\"")
            await self._process_chat(update, transcript, send_voice=True)
        except Exception as exc:
            await update.message.reply_text(f"⚠️ No pude transcribir tu nota de voz: {exc}")

    async def _on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update) or update.message is None:
            return
        try:
            text = (update.message.text or "").strip()
            if not text:
                return
            send_voice = self.audio_mode
            if text.lower().startswith("/voz "):
                text = text[5:].strip()
                send_voice = True
            await self._process_chat(update, text, send_voice=send_voice)
        except Exception as exc:
            _tg_logger.error("Error inesperado en _on_text: %s\n%s", exc, traceback.format_exc())
            try:
                await update.message.reply_text(f"⚠️ Error procesando mensaje: {exc}")
            except Exception:
                pass

    async def _on_error(self, update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
        err = context.error
        if isinstance(err, Conflict):
            if not self._conflict_detected:
                self._conflict_detected = True
                msg = (
                    "[TelegramBridge] Conflicto getUpdates: otra instancia ya está usando este bot. "
                    "Deteniendo puente de Telegram en este equipo; la interfaz, voz y herramientas locales siguen activas."
                )
                _tg_logger.info(msg)
                print(msg, flush=True)
                if self._stop_event is not None:
                    self._stop_event.set()
        elif isinstance(err, (NetworkError, TimedOut)):
            print(f"[TelegramBridge] Microcorte de red, reintentando: {err}", flush=True)
        else:
            print(f"[TelegramBridge] Error en handler: {err}", flush=True)

    async def _run_async(self) -> None:
        app = Application.builder().token(self.token).concurrent_updates(True).build()
        self._app = app

        app.add_handler(CommandHandler("start", self._cmd_start))
        app.add_handler(CommandHandler("audio", self._cmd_audio_toggle))
        app.add_handler(CommandHandler("mic_on", self._cmd_mic_on))
        app.add_handler(CommandHandler("mic_off", self._cmd_mic_off))
        app.add_handler(CommandHandler("pantalla", self._cmd_pantalla))
        app.add_handler(CommandHandler("voz", self._cmd_voz))
        app.add_handler(CallbackQueryHandler(self._on_callback))
        app.add_handler(MessageHandler(filters.VOICE, self._on_voice))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self._on_text))
        app.add_error_handler(self._on_error)

        await app.initialize()
        await app.bot.delete_webhook(drop_pending_updates=True)
        me = await app.bot.get_me()
        await app.start()
        assert app.updater is not None
        await app.updater.start_polling(drop_pending_updates=True)
        _tg_logger.info(
            "Polling iniciado correctamente (@%s, user_id=%s)", me.username, self.allowed_user_id
        )
        print(
            f"[TelegramBridge] Polling iniciado correctamente (@{me.username}, user_id={self.allowed_user_id})",
            flush=True,
        )
        try:
            await app.bot.send_message(
                chat_id=self.allowed_user_id,
                text=f"🟢 Agnes reconectada en {socket.gethostname()}",
            )
            _tg_logger.info("Mensaje de reconexión enviado a user_id=%s", self.allowed_user_id)
        except Exception as exc:
            _tg_logger.warning("No se pudo enviar aviso de reconexión: %s", exc)

        self._stop_event = asyncio.Event()
        try:
            await self._stop_event.wait()
        finally:
            try:
                await app.updater.stop()
                await app.stop()
                await app.shutdown()
            except Exception:
                pass

    def start(self) -> None:
        def _runner() -> None:
            backoff = 5
            while True:
                loop = asyncio.new_event_loop()
                self._loop = loop
                asyncio.set_event_loop(loop)
                try:
                    loop.run_until_complete(self._run_async())
                    break
                except Conflict:
                    if not self._conflict_detected:
                        self._conflict_detected = True
                        msg = (
                            "[TelegramBridge] Conflicto al iniciar polling: otra instancia ya está usando este bot. "
                            "Deteniendo puente de Telegram; la interfaz, voz y herramientas locales siguen activas."
                        )
                        _tg_logger.info(msg)
                        print(msg, flush=True)
                    break
                except (NetworkError, TimedOut, OSError) as exc:
                    print(f"[TelegramBridge] Reconectando en {backoff}s tras error de red: {exc}", flush=True)
                except Exception as exc:
                    print(f"[TelegramBridge] Error inesperado, reintentando en {backoff}s: {exc}", flush=True)
                finally:
                    try:
                        loop.close()
                    except Exception:
                        pass
                import time
                time.sleep(backoff)
                backoff = min(30, backoff * 2)

        self._thread = threading.Thread(target=_runner, daemon=True, name="AgnesTelegramBridge")
        self._thread.start()


def start_telegram_bridge(
    brain: AgnesBrain,
    voice: AgnesVoice,
    mic_control_callback=None,
) -> TelegramBridge | None:
    """Inicia el bot de Telegram en segundo plano si está habilitado y configurado."""
    load_dotenv(ROOT_DIR / ".env", override=False)
    enable_raw = os.getenv("ENABLE_TELEGRAM", "true").strip().lower()
    if enable_raw in ("false", "0", "no", "off"):
        msg = "[TelegramBridge] Deshabilitado por configuración (ENABLE_TELEGRAM=false)."
        _tg_logger.info(msg)
        print(msg, flush=True)
        return None

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    raw_uid = os.getenv("TELEGRAM_ALLOWED_USER_ID", "").strip()
    if not token:
        msg = "[TelegramBridge] TELEGRAM_BOT_TOKEN vacío; puente de Telegram omitido."
        _tg_logger.info(msg)
        print(msg, flush=True)
        return None
    if not raw_uid:
        msg = "[TelegramBridge] TELEGRAM_ALLOWED_USER_ID vacío; puente de Telegram omitido."
        _tg_logger.info(msg)
        print(msg, flush=True)
        return None
    try:
        allowed_uid = int(raw_uid)
    except ValueError:
        print("[TelegramBridge] TELEGRAM_ALLOWED_USER_ID debe ser numérico.", flush=True)
        return None

    bridge = TelegramBridge(
        token=token,
        allowed_user_id=allowed_uid,
        brain=brain,
        voice=voice,
        mic_control_callback=mic_control_callback,
    )
    bridge.start()
    return bridge
