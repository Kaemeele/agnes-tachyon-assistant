"""Fase 2 del Modo Gamer: Observador de Acción en Tiempo Real (solo lectura, <50ms/frame)."""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

import numpy as np


IGNORED_WORK_WINDOWS = (
    "visual studio code",
    "antigravity",
    "powershell",
    "command prompt",
    "cmd.exe",
    "pycharm",
    "android studio",
    "notepad",
    "explorador de archivos",
    "file explorer",
    "telegram",
)

KNOWN_ACTION_GAMES = (
    "genshin",
    "star rail",
    "wuthering",
    "valorant",
    "counter-strike",
    "apex",
    "fortnite",
    "overwatch",
    "elden ring",
    "zenless",
)


class ActionObserver:
    """Monitoriza ROIs relativas de la pantalla a ~8 FPS en un hilo daemon."""

    def __init__(
        self,
        on_event: Callable[[str, str], None],
        cooldown_sec: float = 12.0,
        fps_delay: float = 0.12,
    ) -> None:
        self.on_event = on_event
        self.cooldown_sec = cooldown_sec
        self.fps_delay = fps_delay

        self._running = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_fired: dict[str, float] = {}
        self._ult_was_dim = True
        self._events_count = 0

    def is_running(self) -> bool:
        return self._running

    def status(self) -> dict[str, Any]:
        return {
            "activo": self._running,
            "cooldown_seg": self.cooldown_sec,
            "eventos_disparados": self._events_count,
        }

    def start(self) -> bool:
        if self._running:
            return True
        self._stop_event.clear()
        self._running = True
        self._thread = threading.Thread(
            target=self._loop, daemon=True, name="AgnesActionObserver"
        )
        self._thread.start()
        self.on_event("activo", "¡Sensores de combate activados!")
        return True

    def stop(self) -> bool:
        if not self._running:
            return False
        self._running = False
        self._stop_event.set()
        self.on_event("pausado", "Modo de observación en tiempo real desactivado.")
        return True

    def toggle(self) -> bool:
        if self._running:
            self.stop()
            return False
        self.start()
        return True

    @staticmethod
    def _is_game_or_fullscreen_active(screen_w: int, screen_h: int) -> bool:
        try:
            import pygetwindow as gw

            win = gw.getActiveWindow()
            if win is None:
                return False
            title = (win.title or "").lower()
            if any(w in title for w in IGNORED_WORK_WINDOWS):
                return False
            if any(g in title for g in KNOWN_ACTION_GAMES):
                return True
            return win.width >= (screen_w - 24) and win.height >= (screen_h - 48)
        except Exception:
            return False

    def _emit_with_cooldown(self, cue: str, message: str) -> None:
        now = time.monotonic()
        if now - self._last_fired.get(cue, 0.0) < self.cooldown_sec:
            return
        self._last_fired[cue] = now
        self._events_count += 1
        self.on_event(cue, message)

    @staticmethod
    def _roi_box(mon: dict[str, int], rx: float, ry: float, rw: float, rh: float) -> dict[str, int]:
        return {
            "left": mon["left"] + int(mon["width"] * rx),
            "top": mon["top"] + int(mon["height"] * ry),
            "width": max(8, int(mon["width"] * rw)),
            "height": max(8, int(mon["height"] * rh)),
        }

    def inspect_rois_once(self, sct: Any, mon: dict[str, int]) -> dict[str, Any]:
        """Captura y evalúa las 3 ROIs relativas en <50ms."""
        # 1. ROI HP Bajo (inferior-central)
        hp_box = self._roi_box(mon, 0.36, 0.90, 0.28, 0.04)
        hp_arr = np.asarray(sct.grab(hp_box), dtype=np.uint8)[:, :, :3]  # BGR
        b, g, r = hp_arr[:, :, 0], hp_arr[:, :, 1], hp_arr[:, :, 2]
        green_active = (g > 110) & (g > r + 15) & (g > b + 15)
        red_low = (r > 140) & (r > g + 40) & (r > b + 40)
        hp_ratio = float(np.mean(green_active))
        low_red_ratio = float(np.mean(red_low))

        # 2. ROI Habilidad / Ultimate Lista (inferior-derecha)
        ult_box = self._roi_box(mon, 0.86, 0.80, 0.10, 0.14)
        ult_arr = np.asarray(sct.grab(ult_box), dtype=np.uint8)[:, :, :3]
        ult_luma = float(np.mean(ult_arr))

        # 3. ROI Flash de Daño (borde izquierdo)
        dmg_box = self._roi_box(mon, 0.02, 0.25, 0.04, 0.50)
        dmg_arr = np.asarray(sct.grab(dmg_box), dtype=np.int16)[:, :, :3]
        red_dom = dmg_arr[:, :, 2] - ((dmg_arr[:, :, 1] + dmg_arr[:, :, 0]) // 2)
        dmg_ratio = float(np.mean(red_dom > 75))

        return {
            "hp_ratio": hp_ratio,
            "low_red_ratio": low_red_ratio,
            "ult_luma": ult_luma,
            "dmg_ratio": dmg_ratio,
        }

    def _loop(self) -> None:
        import mss

        with mss.mss() as sct:
            mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            while not self._stop_event.is_set():
                if self._is_game_or_fullscreen_active(mon["width"], mon["height"]):
                    try:
                        metrics = self.inspect_rois_once(sct, mon)
                        # HP crítico si hay barra roja activa o caída fuerte sin barra verde
                        if metrics["low_red_ratio"] > 0.18 and metrics["hp_ratio"] < 0.22:
                            self._emit_with_cooldown(
                                "hp_bajo", "⚠️ ¡Vitalidad crítica! Cúrate ahora."
                            )

                        # Ultimate lista (transición de apagado a brillante)
                        if metrics["ult_luma"] >= 145 and self._ult_was_dim:
                            self._ult_was_dim = False
                            self._emit_with_cooldown(
                                "ultimate_lista", "⚡ ¡Definitiva lista para liberar!"
                            )
                        elif metrics["ult_luma"] < 115:
                            self._ult_was_dim = True

                        # Flash de daño en bordes
                        if metrics["dmg_ratio"] > 0.35:
                            self._emit_with_cooldown(
                                "daño_recibido", "🛡️ ¡Impacto detectado! Esquiva."
                            )
                    except Exception:
                        pass

                self._stop_event.wait(self.fps_delay)
