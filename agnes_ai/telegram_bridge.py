"""Puente móvil privado y gratuito vía Telegram para controlar a Agnes desde el celular."""

from __future__ import annotations

import asyncio
import io
import os
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .brain import AgnesBrain
from .voice import AgnesVoice


class TelegramBridge:
    """Ejecuta python-telegram-bot en un hilo daemon aislado."""

    def __init__(
        self,
        token: str,
        allowed_user_id: int,
        brain: AgnesBrain,
        voice: AgnesVoice,
    ) -> None:
        self.token = token
        self.allowed_user_id = allowed_user_id
        self.brain = brain
        self.voice = voice
        self.audio_mode = False

        self._loop: asyncio.AbstractEventLoop | None = None
        self._app: Application | None = None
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

        async def _send() -> None:
            assert self._app is not None
            await self._app.bot.send_message(
                chat_id=self.allowed_user_id,
                text=text[:3900],
                reply_markup=keyboard,
            )

        try:
            asyncio.run_coroutine_threadsafe(_send(), self._loop).result(timeout=10)
            holder["event"].wait(timeout=120)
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
            "• /pantalla — Envía una captura actual de tu PC."
        )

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
        try:
            reply = await asyncio.to_thread(
                self.brain.ask, prompt, self._remote_confirm
            )
        except Exception as exc:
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

    async def _on_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not self._is_authorized(update) or update.message is None:
            return
        text = (update.message.text or "").strip()
        if not text:
            return
        send_voice = self.audio_mode
        if text.lower().startswith("/voz "):
            text = text[5:].strip()
            send_voice = True
        await self._process_chat(update, text, send_voice=send_voice)

    async def _run_async(self) -> None:
        app = Application.builder().token(self.token).build()
        self._app = app

        app.add_handler(CommandHandler("start", self._cmd_start))
        app.add_handler(CommandHandler("audio", self._cmd_audio_toggle))
        app.add_handler(CommandHandler("pantalla", self._cmd_pantalla))
        app.add_handler(CommandHandler("voz", self._cmd_voz))
        app.add_handler(CallbackQueryHandler(self._on_callback))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self._on_text))

        await app.initialize()
        await app.start()
        assert app.updater is not None
        await app.updater.start_polling(drop_pending_updates=True)

        # Mantener vivo el loop hasta que el proceso principal termine
        while True:
            await asyncio.sleep(3600)

    def start(self) -> None:
        def _runner() -> None:
            loop = asyncio.new_event_loop()
            self._loop = loop
            asyncio.set_event_loop(loop)
            try:
                loop.run_until_complete(self._run_async())
            except Exception as exc:
                print(f"[TelegramBridge error] {exc}", flush=True)

        self._thread = threading.Thread(target=_runner, daemon=True, name="AgnesTelegramBridge")
        self._thread.start()


def start_telegram_bridge(brain: AgnesBrain, voice: AgnesVoice) -> TelegramBridge | None:
    """Inicia el bot de Telegram en segundo plano si están configurados token e ID."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    raw_uid = os.getenv("TELEGRAM_ALLOWED_USER_ID", "").strip()
    if not token or not raw_uid:
        return None
    try:
        allowed_uid = int(raw_uid)
    except ValueError:
        print("[TelegramBridge] TELEGRAM_ALLOWED_USER_ID debe ser numérico.", flush=True)
        return None

    bridge = TelegramBridge(token=token, allowed_user_id=allowed_uid, brain=brain, voice=voice)
    bridge.start()
    return bridge
