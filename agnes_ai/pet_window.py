"""Ventana transparente PyQt6, máquina de estados finitos, física de escritorio y barra flotante."""

from __future__ import annotations

import os
import random
import time
from enum import Enum

from PyQt6.QtCore import QPoint, QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QFont,
    QGuiApplication,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from pathlib import Path
from PyQt6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSystemTrayIcon,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .config_loader import RELEASE_DIR, SPRITES_DIR, AgnesConfig, SpriteSpec


class PetState(str, Enum):
    INTRO = "intro"
    IDLE = "idle"
    WALKING = "walking"
    GRABBED = "grabbed"
    PETTED = "petted"
    SLEEPING = "sleeping"
    TALKING = "talking"
    EMOTE = "emote"


class MangaMicBubble(QWidget):
    """Globo de diálogo estilo manga/cómic con botón interactivo de micrófono abierto."""

    clicked = pyqtSignal()
    hovered = pyqtSignal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._listening = True
        self._tail_height = 14

        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12 + self._tail_height)
        layout.setSpacing(10)

        self.icon_label = QLabel("🎙️")
        self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_label.setFixedSize(36, 36)
        layout.addWidget(self.icon_label)

        self.text_label = QLabel()
        self.text_label.setFont(QFont("Comic Sans MS", 10, QFont.Weight.Bold))
        layout.addWidget(self.text_label)

        self.set_listening(True)

    def set_listening(self, listening: bool) -> None:
        self._listening = bool(listening)
        if self._listening:
            self.icon_label.setText("🎙️")
            self.icon_label.setStyleSheet(
                "QLabel { background: #DCFCE7; border: 2px solid #16A34A; "
                "border-radius: 18px; font-size: 18px; }"
            )
            self.text_label.setText("〰️ Escuchando... (Clic para silenciar)")
            self.text_label.setStyleSheet("QLabel { color: #C2410C; background: transparent; }")
        else:
            self.icon_label.setText("🔇")
            self.icon_label.setStyleSheet(
                "QLabel { background: #FEE2E2; border: 2px solid #DC2626; "
                "border-radius: 18px; font-size: 18px; }"
            )
            self.text_label.setText("Micrófono silenciado (Clic para activar)")
            self.text_label.setStyleSheet("QLabel { color: #991B1B; background: transparent; }")
        self.adjustSize()
        self.update()

    def enterEvent(self, event) -> None:
        self.hovered.emit(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.hovered.emit(False)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = self.width()
        h = self.height() - self._tail_height
        rect = QRect(3, 3, max(10, w - 6), max(10, h - 4))
        tail_x = w // 2

        path = QPainterPath()
        path.addRoundedRect(float(rect.x()), float(rect.y()), float(rect.width()), float(rect.height()), 16.0, 16.0)

        tail = QPainterPath()
        tail.moveTo(float(tail_x - 10), float(rect.bottom() - 1))
        tail.lineTo(float(tail_x), float(self.height() - 3))
        tail.lineTo(float(tail_x + 12), float(rect.bottom() - 1))
        tail.closeSubpath()
        path = path.united(tail)

        # Sombra sutil estilo cómic
        painter.save()
        painter.translate(2, 2)
        painter.fillPath(path, QColor(0, 0, 0, 55))
        painter.restore()

        fill_color = QColor("#FFFDF5") if self._listening else QColor("#F8FAFC")
        border_color = QColor("#111111")
        painter.setBrush(fill_color)
        painter.setPen(QPen(border_color, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(path)


class ChatBarWindow(QWidget):
    """Barra flotante de chat y micrófono para interactuar con Agnes."""

    message_submitted = pyqtSignal(str)
    mic_requested = pyqtSignal()
    sfx_toggled = pyqtSignal(bool)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAcceptDrops(True)
        self.setFixedWidth(380)
        self._attached_file: str | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        card = QWidget()
        card.setObjectName("AgnesCard")
        card.setStyleSheet(
            """
            #AgnesCard {
                background-color: rgba(22, 24, 34, 238);
                border: 1px solid rgba(116, 224, 178, 160);
                border-radius: 14px;
            }
            QLabel {
                color: #74E0B2;
                font-weight: bold;
                font-size: 12px;
            }
            QTextEdit {
                background-color: rgba(14, 16, 24, 210);
                color: #ECF2F8;
                border: 1px solid rgba(255, 255, 255, 30);
                border-radius: 8px;
                padding: 6px;
                font-size: 12px;
            }
            QLineEdit {
                background-color: rgba(14, 16, 24, 230);
                color: #FFFFFF;
                border: 1px solid rgba(116, 224, 178, 120);
                border-radius: 8px;
                padding: 6px 10px;
                font-size: 12px;
            }
            QPushButton {
                background-color: #2B7A62;
                color: #FFFFFF;
                border: none;
                border-radius: 8px;
                padding: 6px 10px;
                font-weight: bold;
                font-size: 12px;
            }
            QPushButton:hover {
                background-color: #36987A;
            }
            QPushButton:disabled {
                background-color: #44495A;
                color: #9AA0B4;
            }
            """
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(8)

        header = QHBoxLayout()
        self.title_label = QLabel("⚗️ Laboratorio de Agnes Tachyon")
        self.sfx_btn = QPushButton("🔊")
        self.sfx_btn.setCheckable(True)
        self.sfx_btn.setFixedSize(28, 24)
        self.sfx_btn.setToolTip("Silenciar efectos SFX")
        self.sfx_btn.setStyleSheet(
            "background-color: rgba(255,255,255,20); border-radius: 12px; padding: 0px;"
        )
        self.sfx_btn.toggled.connect(self._on_sfx_toggled)

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(24, 24)
        close_btn.setStyleSheet(
            "background-color: rgba(255,255,255,20); border-radius: 12px; padding: 0px;"
        )
        close_btn.clicked.connect(self.hide)
        header.addWidget(self.title_label)
        header.addStretch()
        header.addWidget(self.sfx_btn)
        header.addWidget(close_btn)

        self.response_box = QTextEdit()
        self.response_box.setReadOnly(True)
        self.response_box.setFixedHeight(120)
        self.response_box.setPlainText(
            "¡Ah, mi conejillo de indias! ¿Qué experimento técnico o duda tienes hoy?"
        )

        self.attachment_row = QWidget()
        attach_layout = QHBoxLayout(self.attachment_row)
        attach_layout.setContentsMargins(4, 0, 4, 0)
        attach_layout.setSpacing(6)
        self.attachment_label = QLabel("")
        self.attachment_label.setStyleSheet("color: #A8E6CF; font-size: 11px; font-weight: normal;")
        clear_attach_btn = QPushButton("✕")
        clear_attach_btn.setFixedSize(18, 18)
        clear_attach_btn.setStyleSheet(
            "background-color: rgba(255,255,255,25); border-radius: 9px; padding: 0px; font-size: 10px;"
        )
        clear_attach_btn.clicked.connect(self._clear_attachment)
        attach_layout.addWidget(self.attachment_label, stretch=1)
        attach_layout.addWidget(clear_attach_btn)
        self.attachment_row.hide()

        input_row = QHBoxLayout()
        self.input_edit = QLineEdit()
        self.input_edit.setPlaceholderText("Escribe o arrastra un archivo aquí...")
        self.input_edit.returnPressed.connect(self._submit)

        self.attach_btn = QPushButton("📎")
        self.attach_btn.setToolTip("Adjuntar PDF, Office o archivo de código")
        self.attach_btn.setFixedWidth(36)
        self.attach_btn.clicked.connect(self._pick_file)

        self.mic_btn = QPushButton("🎤")
        self.mic_btn.setToolTip("Hablar por micrófono")
        self.mic_btn.setFixedWidth(36)
        self.mic_btn.clicked.connect(self.mic_requested.emit)

        self.send_btn = QPushButton("Enviar")
        self.send_btn.clicked.connect(self._submit)

        input_row.addWidget(self.input_edit, stretch=1)
        input_row.addWidget(self.attach_btn)
        input_row.addWidget(self.mic_btn)
        input_row.addWidget(self.send_btn)

        layout.addLayout(header)
        layout.addWidget(self.response_box)
        layout.addWidget(self.attachment_row)
        layout.addLayout(input_row)
        outer.addWidget(card)

    def _set_attachment(self, file_path: str) -> None:
        self._attached_file = file_path
        self.attachment_label.setText(f"📄 Adjunto: {Path(file_path).name}")
        self.attachment_row.show()

    def _clear_attachment(self) -> None:
        self._attached_file = None
        self.attachment_label.setText("")
        self.attachment_row.hide()

    def _pick_file(self) -> None:
        file_filter = (
            "Documentos y Código (*.pdf *.docx *.xlsx *.csv *.py *.java *.kt *.ts *.tsx "
            "*.js *.jsx *.sql *.html *.css *.json *.xml *.yaml *.yml *.md *.txt *.sh *.bat);;"
            "Todos los archivos (*.*)"
        )
        path, _ = QFileDialog.getOpenFileName(
            self, "Seleccionar archivo para Agnes", "", file_filter
        )
        if path:
            self._set_attachment(path)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile():
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self._set_attachment(url.toLocalFile())
                event.acceptProposedAction()
                return

    def _on_sfx_toggled(self, muted: bool) -> None:
        self.sfx_btn.setText("🔇" if muted else "🔊")
        self.sfx_toggled.emit(muted)

    def _submit(self) -> None:
        text = self.input_edit.text().strip()
        if not text and not self._attached_file:
            return
        if self._attached_file:
            prompt_body = text or "Lee y analiza este archivo adjunto."
            full_msg = f"[Archivo adjunto: {self._attached_file}]\n{prompt_body}"
            self._clear_attachment()
        else:
            full_msg = text
        self.input_edit.clear()
        self.message_submitted.emit(full_msg)

    def set_busy(self, busy: bool, status_text: str | None = None) -> None:
        self.input_edit.setEnabled(not busy)
        self.send_btn.setEnabled(not busy)
        self.mic_btn.setEnabled(not busy)
        self.attach_btn.setEnabled(not busy)
        if status_text:
            self.response_box.setPlainText(status_text)

    def set_response(self, text: str) -> None:
        self.response_box.setPlainText(text)
        self.set_busy(False)


class AgnesPetWindow(QWidget):
    """Desktop Pet transparente con física básica y animación por spritesheets."""

    play_sound_requested = pyqtSignal(str)
    chat_message_submitted = pyqtSignal(str)
    mic_requested = pyqtSignal()
    ptt_triggered = pyqtSignal()
    game_analyze_requested = pyqtSignal()
    main_window_analyze_requested = pyqtSignal()
    action_observer_toggle_requested = pyqtSignal()
    mic_toggle_requested = pyqtSignal()

    def __init__(self, config: AgnesConfig) -> None:
        super().__init__()
        self.cfg = config
        self.scale_factor = float(os.getenv("AGNES_SCALE", "1.0"))
        self.sprite_w = int(self.cfg.frame_width * self.scale_factor)
        self.sprite_h = int(self.cfg.frame_height * self.scale_factor)
        # Margen transparente en los 4 lados para evitar recortes de manos o antialiasing
        self.render_pad = max(16, int(24 * self.scale_factor))
        self.win_w = self.sprite_w + 2 * self.render_pad
        self.win_h = self.sprite_h + 2 * self.render_pad

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setFixedSize(self.win_w, self.win_h)
        self._observer_active = False
        self._mic_active = False
        self._tray_observer_act: QAction | None = None
        self._tray_mic_act: QAction | None = None
        self._ptt_listener = None

        self.mic_bubble = MangaMicBubble()
        self.mic_bubble.clicked.connect(self.mic_toggle_requested.emit)
        self.mic_bubble.hovered.connect(self._on_mic_bubble_hovered)
        self._mic_hide_timer = QTimer(self)
        self._mic_hide_timer.setSingleShot(True)
        self._mic_hide_timer.timeout.connect(self._hide_mic_bubble_if_outside)

        self._start_ptt_listener()

        ico_path = RELEASE_DIR / "ico.ico"
        if ico_path.exists():
            self.setWindowIcon(QIcon(str(ico_path)))

        self.chat_bar = ChatBarWindow()
        self.chat_bar.message_submitted.connect(self.chat_message_submitted.emit)
        self.chat_bar.mic_requested.connect(self.mic_requested.emit)

        self._frames: dict[str, list[QPixmap]] = {}
        # Carga perezosa: solo intro e idle al inicio para ahorrar RAM y arranque instantáneo
        self._get_frames("intro")
        self._get_frames("idle")

        self.state = PetState.INTRO
        self.active_anim = "intro"
        self.frame_idx = 0

        # Física y movimiento
        self.vy = 0.0
        self.gravity = 0.85
        self.walk_dir = 1
        self.walk_target_x: int | None = None
        self.dragging = False
        self.drag_offset = QPoint()

        # Tiempos de inactividad / caricias
        now = time.monotonic()
        self.last_interaction_ts = now
        self.next_random_action_ts = now + random.randint(
            self.cfg.min_action_interval_sec, self.cfg.max_action_interval_sec
        )
        self._last_hover_pos: QPoint | None = None
        self._hover_start_ts: float | None = None
        self._hover_accum = 0.0
        self._last_pat_ts = 0.0

        self._place_on_floor()
        self._init_tray_icon()

        interval_ms = max(1, round(1000 / max(1, self.cfg.fps)))
        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self._on_tick)
        self.anim_timer.start(interval_ms)

        self.play_sound_requested.emit("intro.wav")
        self.ensure_visible_on_screen()
        self.show()
        self.raise_()
        self.activateWindow()

    def _slice_spritesheet(self, spec: SpriteSpec) -> list[QPixmap]:
        path = SPRITES_DIR / spec.filename
        sheet = QPixmap(str(path))
        if sheet.isNull():
            return []
        frames: list[QPixmap] = []
        fw, fh, cols = self.cfg.frame_width, self.cfg.frame_height, self.cfg.columns
        for i in range(spec.frame_count):
            col = i % cols
            row = i // cols
            x = col * fw
            y = row * fh
            if x + fw > sheet.width() or y + fh > sheet.height():
                break
            crop = sheet.copy(QRect(x, y, fw, fh))
            if self.scale_factor != 1.0:
                crop = crop.scaled(
                    self.sprite_w,
                    self.sprite_h,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            frames.append(crop)
        return frames

    def _get_frames(self, anim_name: str) -> list[QPixmap]:
        """Carga perezosa por animación para evitar decodificar los ~1500 frames al iniciar."""
        if anim_name not in self._frames:
            spec = self.cfg.sprites.get(anim_name)
            self._frames[anim_name] = self._slice_spritesheet(spec) if spec else []
        return self._frames[anim_name]

    def _current_pixmap(self) -> QPixmap | None:
        frames = self._get_frames(self.active_anim)
        if not frames:
            return None
        return frames[min(self.frame_idx, len(frames) - 1)]

    def _start_ptt_listener(self) -> None:
        raw_hotkey = os.getenv("PTT_HOTKEY", "ctrl+shift+space").strip().lower()
        try:
            from pynput import keyboard

            hotkeys: dict[str, object] = {
                "<f7>": lambda: self.main_window_analyze_requested.emit(),
                "<f8>": lambda: self.mic_toggle_requested.emit(),
                "<f9>": lambda: self.game_analyze_requested.emit(),
                "<f10>": lambda: self.action_observer_toggle_requested.emit(),
            }
            if raw_hotkey:
                parts = [p.strip() for p in raw_hotkey.split("+") if p.strip()]
                formatted = "+".join(f"<{p}>" if len(p) > 1 else p for p in parts)
                hotkeys[formatted] = lambda: self.ptt_triggered.emit()

            self._ptt_listener = keyboard.GlobalHotKeys(hotkeys)
            self._ptt_listener.daemon = True
            self._ptt_listener.start()
        except Exception as exc:
            print(f"[PTT hotkey warning] {exc}", flush=True)

    def set_visibility_sync(self, hidden: bool, event_obj) -> None:
        if hidden:
            self.hide()
        else:
            self.show()
        event_obj.set()

    def closeEvent(self, event) -> None:
        if self._ptt_listener is not None:
            try:
                self._ptt_listener.stop()
            except Exception:
                pass
        self.mic_bubble.close()
        super().closeEvent(event)

    def _init_tray_icon(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon = None
            return
        ico_path = RELEASE_DIR / "ico.ico"
        icon = QIcon(str(ico_path)) if ico_path.exists() else self.windowIcon()
        self.tray_icon = QSystemTrayIcon(icon, self)
        self.tray_icon.setToolTip("Agnes Tachyon AI")

        tray_menu = QMenu(self)
        center_act = QAction("Traer Agnes al frente / Centrar", self)
        center_act.triggered.connect(self.bring_to_front_and_center)
        game_act = QAction("🎮 Analizar turno de juego (F9)", self)
        game_act.triggered.connect(self.game_analyze_requested.emit)
        self._tray_observer_act = QAction(self._observer_menu_text(), self)
        self._tray_observer_act.triggered.connect(self.action_observer_toggle_requested.emit)
        self._tray_mic_act = QAction(self._mic_menu_text(), self)
        self._tray_mic_act.triggered.connect(self.mic_toggle_requested.emit)
        chat_act = QAction("Abrir / Cerrar Chat", self)
        chat_act.triggered.connect(self.toggle_chat_bar)
        quit_act = QAction("Salir de Agnes AI", self)
        quit_act.triggered.connect(QGuiApplication.quit)
        tray_menu.addAction(center_act)
        tray_menu.addAction(self._tray_mic_act)
        win_act = QAction("🪟 Analizar ventana principal (F7)", self)
        win_act.triggered.connect(self.main_window_analyze_requested.emit)
        tray_menu.addAction(win_act)
        tray_menu.addAction(game_act)
        tray_menu.addAction(self._tray_observer_act)
        tray_menu.addAction(chat_act)
        tray_menu.addSeparator()
        tray_menu.addAction(quit_act)

        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

    def _observer_menu_text(self) -> str:
        estado = "Activo" if self._observer_active else "Inactivo"
        return f"⚡ Observador Acción en Tiempo Real (F10) [{estado}]"

    def _mic_menu_text(self) -> str:
        estado = "Escuchando" if self._mic_active else "Silenciado"
        return f"🎙️ Micrófono Abierto (F8) [{estado}]"

    def set_observer_active_ui(self, active: bool) -> None:
        self._observer_active = active
        if self._tray_observer_act is not None:
            self._tray_observer_act.setText(self._observer_menu_text())

    def set_mic_active_ui(self, active: bool, flash: bool = False) -> None:
        self._mic_active = bool(active)
        self.mic_bubble.set_listening(self._mic_active)
        if self._tray_mic_act is not None:
            self._tray_mic_act.setText(self._mic_menu_text())
        if flash:
            self._show_mic_bubble()
            self._mic_hide_timer.start(1800)

    def _position_mic_bubble(self) -> None:
        bounds = self._screen_bounds()
        bx = self.x() + (self.win_w - self.mic_bubble.width()) // 2
        by = self.y() + self.render_pad - self.mic_bubble.height() + 8
        bx = max(bounds.left() + 6, min(bx, bounds.right() - self.mic_bubble.width() - 6))
        if by < bounds.top() + 6:
            by = self.y() + self.win_h - self.render_pad
        self.mic_bubble.move(bx, by)

    def _show_mic_bubble(self) -> None:
        self._mic_hide_timer.stop()
        self._position_mic_bubble()
        self.mic_bubble.show()
        self.mic_bubble.raise_()

    def _on_mic_bubble_hovered(self, inside: bool) -> None:
        if inside:
            self._mic_hide_timer.stop()
        else:
            self._mic_hide_timer.start(400)

    def _hide_mic_bubble_if_outside(self) -> None:
        cursor = QCursor.pos()
        if self.geometry().contains(cursor) or self.mic_bubble.geometry().contains(cursor):
            return
        self.mic_bubble.hide()

    def enterEvent(self, event) -> None:
        self._show_mic_bubble()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._mic_hide_timer.start(400)
        super().leaveEvent(event)

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.bring_to_front_and_center()

    def ensure_visible_on_screen(self) -> None:
        """Verifica que la ventana esté dentro de la pantalla principal; si no, la centra."""
        primary = QGuiApplication.primaryScreen()
        bounds = primary.availableGeometry() if primary else self._screen_bounds()
        pos = self.pos()
        center_pt = QPoint(pos.x() + self.win_w // 2, pos.y() + self.win_h // 2)
        if not bounds.contains(center_pt) or (pos.x() == 0 and pos.y() == 0):
            cx = bounds.center().x() - self.win_w // 2
            cy = bounds.bottom() - self.sprite_h - self.render_pad + 1
            self.move(cx, cy)

    def bring_to_front_and_center(self) -> None:
        """Centra a Agnes en un punto visible del escritorio y la trae al frente."""
        primary = QGuiApplication.primaryScreen()
        bounds = primary.availableGeometry() if primary else self._screen_bounds()
        cx = bounds.center().x() - self.win_w // 2
        cy = bounds.bottom() - self.sprite_h - self.render_pad + 1
        self.move(cx, cy)
        self.show()
        self.raise_()
        self.activateWindow()

    def _screen_bounds(self) -> QRect:
        screen = QGuiApplication.screenAt(self.geometry().center()) or QGuiApplication.primaryScreen()
        return screen.availableGeometry()

    def _place_on_floor(self) -> None:
        bounds = self._screen_bounds()
        x = bounds.right() - self.win_w - 40
        y = bounds.bottom() - self.sprite_h - self.render_pad + 1
        self.move(x, y)

    def set_state(self, new_state: PetState, anim_name: str | None = None, play_sfx: bool = True) -> None:
        self.state = new_state
        if anim_name is None:
            anim_map = {
                PetState.INTRO: "intro",
                PetState.IDLE: "idle",
                PetState.WALKING: "walkR" if self.walk_dir >= 0 else "walkL",
                PetState.GRABBED: "grab",
                PetState.PETTED: "pat",
                PetState.SLEEPING: "sleep",
                PetState.TALKING: "emote1",
                PetState.EMOTE: random.choice(["emote1", "emote2", "emote3", "emote4"]),
            }
            anim_name = anim_map[new_state]

        self.active_anim = anim_name
        self.frame_idx = 0
        if play_sfx:
            spec = self.cfg.sprites.get(anim_name)
            if spec and spec.sound_name:
                if anim_name in {"walkL", "walkR"} and not self.cfg.allow_footstep_sounds:
                    return
                self.play_sound_requested.emit(spec.sound_name)

    def start_talking(self) -> None:
        self.last_interaction_ts = time.monotonic()
        self.set_state(PetState.TALKING, anim_name="emote1", play_sfx=False)

    def finish_talking(self) -> None:
        if self.state == PetState.TALKING:
            self.set_state(PetState.IDLE, play_sfx=False)

    def _apply_physics_and_bounds(self) -> None:
        bounds = self._screen_bounds()
        floor_y = bounds.bottom() - self.sprite_h - self.render_pad + 1
        x, y = self.x(), self.y()

        if not self.dragging:
            if y < floor_y:
                self.vy += self.gravity
                y = min(floor_y, int(y + self.vy))
                if y >= floor_y:
                    self.vy = 0.0
            else:
                y = floor_y
                self.vy = 0.0

        if self.state == PetState.WALKING and not self.dragging:
            step = 2 * self.walk_dir
            x += step
            if x <= bounds.left() - self.render_pad:
                x = bounds.left() - self.render_pad
                self.walk_dir = 1
                self.set_state(PetState.WALKING, "walkR", play_sfx=False)
            elif x + self.win_w >= bounds.right() + self.render_pad:
                x = bounds.right() + self.render_pad - self.win_w
                self.walk_dir = -1
                self.set_state(PetState.WALKING, "walkL", play_sfx=False)
            elif self.walk_target_x is not None and (
                (self.walk_dir > 0 and x >= self.walk_target_x)
                or (self.walk_dir < 0 and x <= self.walk_target_x)
            ):
                self.walk_target_x = None
                self.set_state(PetState.IDLE, play_sfx=False)

        x = max(bounds.left() - self.render_pad, min(x, bounds.right() + self.render_pad - self.win_w))
        y = max(bounds.top() - self.render_pad, min(y, floor_y))
        self.move(x, y)

        if self.chat_bar.isVisible():
            self._position_chat_bar()

    def _position_chat_bar(self) -> None:
        bounds = self._screen_bounds()
        bar_w = self.chat_bar.width()
        bar_h = self.chat_bar.height() or 210
        x = self.x() + (self.win_w - bar_w) // 2
        x = max(bounds.left() + 8, min(x, bounds.right() - bar_w - 8))
        y = self.y() - bar_h - 4
        if y < bounds.top() + 8:
            y = min(bounds.bottom() - bar_h - 8, self.y() + self.win_h + 4)
        self.chat_bar.move(x, y)

    def toggle_chat_bar(self) -> None:
        if self.chat_bar.isVisible():
            self.chat_bar.hide()
        else:
            self._position_chat_bar()
            self.chat_bar.show()
            self.chat_bar.raise_()
            self.chat_bar.input_edit.setFocus()

    def ask_confirmation(self, title: str, message: str, holder: dict) -> None:
        """Muestra un cuadro de confirmación en el hilo principal de Qt."""
        try:
            msg = QMessageBox(self)
            msg.setIcon(QMessageBox.Icon.Question)
            msg.setWindowTitle(title)
            msg.setText(message)
            msg.setStandardButtons(
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            msg.setDefaultButton(QMessageBox.StandardButton.No)
            msg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            msg.show()
            msg.raise_()
            msg.activateWindow()
            answer = msg.exec()
            holder["approved"] = answer == int(QMessageBox.StandardButton.Yes)
        except Exception as exc:
            print(f"[ask_confirmation error] {exc}", flush=True)
            holder["approved"] = False
        finally:
            holder["event"].set()

    def _on_tick(self) -> None:
        frames = self._get_frames(self.active_anim)
        spec = self.cfg.sprites.get(self.active_anim)
        if frames and spec:
            self.frame_idx += 1
            if self.frame_idx >= len(frames):
                if spec.loop:
                    self.frame_idx = 0
                else:
                    self.set_state(PetState.IDLE, play_sfx=False)

        self._apply_physics_and_bounds()

        now = time.monotonic()
        if self.state == PetState.IDLE:
            if now - self.last_interaction_ts >= self.cfg.sleep_time_sec:
                self.set_state(PetState.SLEEPING)
            elif self.cfg.allow_random_actions and now >= self.next_random_action_ts:
                self.next_random_action_ts = now + random.randint(
                    self.cfg.min_action_interval_sec, self.cfg.max_action_interval_sec
                )
                if random.random() < 0.65:
                    self.walk_dir = random.choice([-1, 1])
                    dist = random.randint(60, max(60, self.cfg.random_move_distance))
                    self.walk_target_x = self.x() + dist * self.walk_dir
                    self.set_state(PetState.WALKING)
                else:
                    self.set_state(PetState.EMOTE)

        self.update()

    def paintEvent(self, event) -> None:
        pix = self._current_pixmap()
        if pix is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(self.render_pad, self.render_pad, pix)

    def _is_opaque_at(self, local_pos: QPoint) -> bool:
        pix = self._current_pixmap()
        sprite_pos = QPoint(local_pos.x() - self.render_pad, local_pos.y() - self.render_pad)
        if pix is None or not pix.rect().contains(sprite_pos):
            return False
        return pix.toImage().pixelColor(sprite_pos).alpha() >= 20

    def mousePressEvent(self, event) -> None:
        local_pos = event.position().toPoint()
        if not self._is_opaque_at(local_pos):
            event.ignore()
            return
        self.last_interaction_ts = time.monotonic()
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = True
            self.drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.set_state(PetState.GRABBED)
            event.accept()
        elif event.button() == Qt.MouseButton.RightButton:
            self.toggle_chat_bar()
            event.accept()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._is_opaque_at(event.position().toPoint()):
            self.toggle_chat_bar()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        pos = event.globalPosition().toPoint()
        if self.dragging:
            self.move(pos - self.drag_offset)
            event.accept()
            return

        # Caricia solo si hay movimiento sostenido >= 400ms sobre la cabeza (y < 140 escalado) y cooldown de 4s
        local_pos = event.position().toPoint()
        head_limit_y = int(140 * self.scale_factor)
        if (
            self.state in {PetState.IDLE, PetState.SLEEPING, PetState.WALKING}
            and local_pos.y() < head_limit_y
            and self._is_opaque_at(local_pos)
        ):
            now = time.monotonic()
            if self._hover_start_ts is None:
                self._hover_start_ts = now
                self._hover_accum = 0.0
            elif self._last_hover_pos is not None:
                self._hover_accum += (pos - self._last_hover_pos).manhattanLength()
                if (
                    (now - self._hover_start_ts) >= 0.4
                    and self._hover_accum > 100
                    and (now - self._last_pat_ts) > 4.0
                ):
                    self._hover_accum = 0.0
                    self._hover_start_ts = None
                    self._last_pat_ts = now
                    self.last_interaction_ts = now
                    self.set_state(PetState.PETTED)
            self._last_hover_pos = pos
        else:
            self._hover_start_ts = None
            self._hover_accum = 0.0
            self._last_hover_pos = None

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.dragging:
            self.dragging = False
            self.vy = 0.0
            self.set_state(PetState.IDLE, play_sfx=False)
            event.accept()

    def contextMenuEvent(self, event) -> None:
        # El clic derecho abre la barra flotante; Shift+Clic derecho muestra menú rápido de salida.
        if QGuiApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
            menu = QMenu(self)
            center_act = QAction("Traer Agnes al frente / Centrar", self)
            center_act.triggered.connect(self.bring_to_front_and_center)
            mic_act = QAction(self._mic_menu_text(), self)
            mic_act.triggered.connect(self.mic_toggle_requested.emit)
            win_act = QAction("🪟 Analizar ventana principal (F7)", self)
            win_act.triggered.connect(self.main_window_analyze_requested.emit)
            game_act = QAction("🎮 Analizar turno de juego (F9)", self)
            game_act.triggered.connect(self.game_analyze_requested.emit)
            obs_act = QAction(self._observer_menu_text(), self)
            obs_act.triggered.connect(self.action_observer_toggle_requested.emit)
            chat_act = QAction("Abrir / Cerrar Chat", self)
            chat_act.triggered.connect(self.toggle_chat_bar)
            quit_act = QAction("Salir de Agnes AI", self)
            quit_act.triggered.connect(QGuiApplication.quit)
            menu.addAction(center_act)
            menu.addAction(mic_act)
            menu.addAction(win_act)
            menu.addAction(game_act)
            menu.addAction(obs_act)
            menu.addAction(chat_act)
            menu.addAction(quit_act)
            menu.exec(QCursor.pos())
