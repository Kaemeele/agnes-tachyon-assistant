"""Fase 1 del Modo Gamer: Copiloto Táctico para Juegos por Turnos."""

from __future__ import annotations

import ctypes
import json
from pathlib import Path
import random
import re
import sqlite3
import threading
import time
from typing import TYPE_CHECKING, Any, Callable

from google.genai import types as genai_types

from .uma_knowledge import UmaRunProfile, load_run_profile, parse_user_instruction
from .vision import (
    analyze_umamusume_screen,
    canonical_to_screen_coords,
    capturar_ventana_juego,
)

if TYPE_CHECKING:
    from .brain import AgnesBrain


KNOWN_GAMES = {
    "honkai: star rail": "Honkai: Star Rail",
    "honkai star rail": "Honkai: Star Rail",
    "star rail": "Honkai: Star Rail",
    "wild & tame": "Wild & Tame",
    "wild and tame": "Wild & Tame",
    "slay the spire": "Slay the Spire",
    "hearthstone": "Hearthstone",
    "balatro": "Balatro",
    "magic: the gathering": "Magic: The Gathering",
    "limbus company": "Limbus Company",
    "persona": "Persona",
    "uma musume": "Uma Musume",
}

COMPETITIVE_COPILOT_ONLY = {"league of legends", "lol", "marvel rivals", "valorant", "cs2"}


class GameCopilot:
    """Analiza turnos de juegos por captura de pantalla y aprende estrategias en SQLite."""

    def __init__(self, brain: AgnesBrain) -> None:
        self.brain = brain
        self.uma_engine = UmaCopilotEngine(brain=brain)

    @staticmethod
    def normalizar_nombre_juego(titulo_ventana: str) -> str:
        raw = (titulo_ventana or "").strip()
        if not raw:
            return "Juego Desconocido"
        low = raw.lower()
        for key, canonical in KNOWN_GAMES.items():
            if key in low:
                return canonical

        # Quitar sufijos típicos de navegadores o launchers
        cleaned = re.sub(
            r"\s*[-—|]\s*(Google Chrome|Microsoft Edge|Mozilla Firefox|Opera|Steam|Epic Games).*$",
            "",
            raw,
            flags=re.IGNORECASE,
        ).strip()
        return cleaned[:60] or "Juego Desconocido"

    def aprender_estrategia_juego(self, juego: str, estrategia: str) -> dict[str, Any]:
        juego_norm = self.normalizar_nombre_juego(juego)
        categoria = f"juego:{juego_norm}"
        saved = self.brain.memory.guardar_leccion(
            categoria=categoria,
            contexto=f"Estrategia táctica para {juego_norm}",
            regla_aprendida=estrategia,
        )
        return {
            "ok": True,
            "juego": juego_norm,
            "categoria": categoria,
            "guardado_o_actualizado": saved,
            "regla": estrategia.strip(),
        }

    def obtener_estrategias_juego(self, juego: str, limit: int = 5) -> list[str]:
        juego_norm = self.normalizar_nombre_juego(juego)
        categoria = f"juego:{juego_norm}"
        with sqlite3.connect(self.brain.memory.db_path) as conn:
            rows = conn.execute(
                """
                SELECT regla_aprendida
                FROM lecciones_aprendidas
                WHERE LOWER(categoria) = LOWER(?)
                ORDER BY id DESC
                LIMIT ?
                """,
                (categoria, limit),
            ).fetchall()
        return [r[0] for r in rows]

    def analizar_turno_actual(self, pregunta_usuario: str = "") -> dict[str, Any]:
        if not self.brain.gemini_client:
            return {
                "ok": False,
                "error": "Falta GEMINI_API_KEY en .env para el análisis visual de partidas.",
            }

        win_info = self.brain._obtener_ventana_activa()
        win_title = str(win_info.get("titulo", "Escritorio"))
        juego = self.normalizar_nombre_juego(win_title)
        estrategias = self.obtener_estrategias_juego(juego, limit=5)

        try:
            jpeg_bytes, width, height = self.brain.capture_screen_bytes()
        except Exception as exc:
            return {"ok": False, "juego": juego, "error": str(exc)}

        estrategias_txt = (
            "\n".join(f"- {e}" for e in estrategias)
            if estrategias
            else "Ninguna estrategia previa registrada aún."
        )
        extra_q = f"\nPregunta específica del jugador: {pregunta_usuario.strip()}" if pregunta_usuario.strip() else ""

        prompt = (
            f"Eres Agnes Tachyon actuando como Copiloto Táctico de Juegos por Turnos para '{juego}' "
            f"(ventana: '{win_title}').\n"
            f"Estrategias aprendidas de partidas anteriores:\n{estrategias_txt}\n"
            f"{extra_q}\n\n"
            "INSTRUCCIONES:\n"
            "1) Resume brevemente el estado actual visible en pantalla (HP, energía/puntos de habilidad, "
            "cartas o habilidades disponibles y estado enemigo).\n"
            "2) Da la MEJOR jugada recomendada en máximo 2 o 3 frases directas y accionables.\n"
            "3) Mantén la personalidad entusiasta de Agnes Tachyon en español latinoamericano neutro "
            "(sin markdown pesado para poder leerse en voz alta)."
        )

        last_err: Exception | None = None
        for model_id in ("gemini-3.1-flash-lite-preview", "gemini-3.1-flash-lite"):
            try:
                resp = self.brain.gemini_client.models.generate_content(
                    model=model_id,
                    contents=[
                        prompt,
                        genai_types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
                    ],
                )
                consejo = (resp.text or "").strip()
                if consejo:
                    return {
                        "ok": True,
                        "juego": juego,
                        "resolucion": f"{width}x{height}",
                        "estrategias_usadas": len(estrategias),
                        "consejo": consejo,
                    }
            except Exception as exc:
                last_err = exc
                continue

        return {"ok": False, "juego": juego, "error": f"No se pudo analizar el turno: {last_err}"}


    def _init_loop_state(self) -> None:
        if not hasattr(self, "_loop_stop"):
            self._loop_stop = threading.Event()
            self._loop_thread: threading.Thread | None = None
            self._loop_state = "IDLE"

    @staticmethod
    def _check_kill_switch() -> bool:
        """Detiene si se presiona F12 o el cursor está en la esquina (0, 0)."""
        if ctypes.windll.user32.GetAsyncKeyState(0x7B) & 0x8000:  # VK_F12
            return True
        pt = ctypes.wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            if pt.x <= 2 and pt.y <= 2:
                return True
        return False

    def start_autonomous_loop(
        self,
        game_name: str,
        mode: str = "autonomous",
        on_voice: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        self._init_loop_state()
        if self._loop_thread and self._loop_thread.is_alive():
            return {"ok": False, "error": "Ya hay un bucle de juego activo."}

        low = game_name.strip().lower()
        if any(comp in low for comp in COMPETITIVE_COPILOT_ONLY):
            mode = "copilot_only"
        elif mode not in ("autonomous", "copilot_only"):
            mode = "copilot_only"

        self._loop_stop.clear()
        self._loop_thread = threading.Thread(
            target=self._loop_worker,
            args=(game_name, mode, on_voice),
            daemon=True,
            name="AgnesGameLoop",
        )
        self._loop_thread.start()
        return {"ok": True, "game": game_name, "mode": mode}

    def stop_autonomous_loop(self, on_voice: Callable[[str], None] | None = None) -> dict[str, Any]:
        self._init_loop_state()
        self._loop_stop.set()
        self._loop_state = "IDLE"
        if on_voice:
            on_voice("Control del juego detenido.")
        return {"ok": True, "mensaje": "Control del juego detenido."}

    def _loop_worker(
        self,
        game_name: str,
        mode: str,
        on_voice: Callable[[str], None] | None,
    ) -> None:
        from .vision import capturar_ventana_juego, detectar_plantilla_juego

        while not self._loop_stop.is_set():
            if self._check_kill_switch():
                self._loop_stop.set()
                self._loop_state = "IDLE"
                if on_voice:
                    on_voice("Kill-switch activado. Control del juego detenido de inmediato.")
                break

            self._loop_state = "OBSERVAR"
            captured = capturar_ventana_juego(game_name)
            if captured is None:
                self._loop_state = "ESPERAR"
                time.sleep(1.5)
                continue

            frame_jpeg, bbox = captured
            self._loop_state = "DECIDIR"
            tpl_hit = detectar_plantilla_juego(frame_jpeg, game_name)
            if tpl_hit:
                action = {
                    "accion": "click",
                    "x": bbox["left"] + tpl_hit["x"],
                    "y": bbox["top"] + tpl_hit["y"],
                    "tecla": "",
                    "razon": f"Plantilla {tpl_hit['template']} detectada",
                }
            else:
                action = self._decide_action_fallback(game_name)

            self._loop_state = "ACTUAR"
            if mode == "autonomous":
                self._execute_action(action)
            elif on_voice and action.get("razon"):
                on_voice(str(action["razon"]))

            self._loop_state = "ESPERAR"
            time.sleep(random.uniform(0.15, 0.45) + 0.8)

    def _decide_action_fallback(self, game_name: str) -> dict[str, Any]:
        return {
            "accion": "wait",
            "x": 0,
            "y": 0,
            "tecla": "",
            "razon": f"Esperando estado claro en {game_name}",
        }

    @staticmethod
    def _execute_action(action: dict[str, Any]) -> None:
        try:
            import pydirectinput  # type: ignore
        except Exception:
            return

        time.sleep(random.uniform(0.15, 0.45))
        act = str(action.get("accion", "wait")).lower()
        if act == "click":
            x = int(action.get("x", 0))
            y = int(action.get("y", 0))
            if x > 0 or y > 0:
                pydirectinput.click(x=x, y=y)
        elif act == "key":
            tecla = str(action.get("tecla", "")).strip()
            if tecla:
                pydirectinput.press(tecla)

    def analizar_turno_umamusume(
        self, modo_ejecucion: str = "asistir", modo: str = "asistir", max_pasos: int = 4
    ) -> dict[str, Any]:
        modo_final = modo if modo != "asistir" else modo_ejecucion
        return self.uma_engine.decide_turn(modo_ejecucion=modo_final, max_pasos=max_pasos)


class UmaCopilotEngine:
    def __init__(self, brain: AgnesBrain | None = None) -> None:
        self.brain = brain

    @staticmethod
    def _focus_game_window() -> bool:
        try:
            import pygetwindow as gw  # type: ignore
            import ctypes
            user32 = ctypes.windll.user32
            uma_aliases = ("honchky", "pretty derby", "umamusume", "google play games")
            for w in gw.getAllWindows():
                title = str(getattr(w, "title", "")).lower()
                if any(a in title for a in uma_aliases):
                    hwnd = getattr(w, "_hWnd", None)
                    if hwnd:
                        try:
                            user32.keybd_event(0x12, 0, 0, 0)
                            user32.keybd_event(0x12, 0, 2, 0)
                            if user32.IsIconic(hwnd):
                                user32.ShowWindow(hwnd, 9)
                            user32.SetForegroundWindow(hwnd)
                            time.sleep(0.12)
                            return True
                        except Exception:
                            pass
                    if hasattr(w, "activate"):
                        w.activate()
                        time.sleep(0.12)
                        return True
        except Exception:
            pass
        return False

    @staticmethod
    def _perform_robust_click(x: int, y: int) -> bool:
        try:
            import pydirectinput  # type: ignore
            pydirectinput.PAUSE = 0.05
            pydirectinput.moveTo(x, y)
            time.sleep(0.02)
            pydirectinput.mouseDown(button="left")
            time.sleep(0.08)
            pydirectinput.mouseUp(button="left")
            return True
        except Exception:
            return False

    @staticmethod
    def _save_debug_telemetry(
        canonical_bgr: Any,
        click_canonical: tuple[int, int] | None,
        screen_type: str,
    ) -> None:
        if canonical_bgr is None:
            return
        try:
            import cv2  # type: ignore
            debug_img = canonical_bgr.copy()
            if click_canonical and len(click_canonical) == 2:
                cx, cy = int(click_canonical[0]), int(click_canonical[1])
                cv2.circle(debug_img, (cx, cy), 16, (0, 0, 255), 3)
                cv2.circle(debug_img, (cx, cy), 4, (0, 0, 255), -1)
            label = f"STATE: {screen_type.upper()}"
            cv2.putText(debug_img, label, (20, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 4, cv2.LINE_AA)
            cv2.putText(debug_img, label, (20, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2, cv2.LINE_AA)
            out_dir = Path("./workspace_proyectos")
            out_dir.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(out_dir / "debug_uma.png"), debug_img)
        except Exception:
            pass

    @staticmethod
    def _check_kill_switch() -> bool:
        if ctypes.windll.user32.GetAsyncKeyState(0x7B) & 0x8000:
            return True
        pt = ctypes.wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            if pt.x <= 2 and pt.y <= 2:
                return True
        return False

    def get_profile(self) -> UmaRunProfile:
        return load_run_profile() or parse_user_instruction("entrenar una Agnes Tachyon de Pasto, Media y Pace Chaser")

    def score_training_slots(
        self,
        slots: list[dict[str, Any]],
        energy_pct: float,
        mood: str,
        profile: UmaRunProfile,
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        weights = profile.stat_weights
        scored: list[dict[str, Any]] = []

        for slot in slots:
            stat = str(slot.get("stat", "speed")).lower()
            w = float(weights.get(stat, 0.5))
            score = w * 100.0

            if slot.get("is_rainbow"):
                score += 140.0 * w
            if slot.get("has_hint"):
                score += 35.0
            if slot.get("high_risk"):
                score -= 190.0

            if energy_pct < 0.35:
                if stat == "wit":
                    score += 55.0
                else:
                    score -= 75.0

            slot_res = dict(slot)
            slot_res["score"] = round(score, 1)
            scored.append(slot_res)

        scored.sort(key=lambda s: s["score"], reverse=True)
        best = scored[0] if scored else None
        return best, scored

    def decide_turn(
        self,
        modo_ejecucion: str = "asistir",
        max_pasos: int = 4,
    ) -> dict[str, Any]:
        pasos_historial: list[dict[str, Any]] = []
        limit_pasos = max_pasos if modo_ejecucion == "asistir" else 1
        last_screen_type = ""
        last_result: dict[str, Any] = {}

        for step_idx in range(limit_pasos):
            if modo_ejecucion == "asistir":
                self._focus_game_window()

            captured = capturar_ventana_juego("umamusume")
            if captured is None:
                if step_idx > 0:
                    break
                return {
                    "ok": False,
                    "error": "No se encontró la ventana de Umamusume abierta (Steam o Google Play Games PC).",
                    "mensaje": "No se encontró la ventana de Umamusume abierta (Steam o Google Play Games PC). Clic omitido.",
                }

            frame_jpeg, bbox = captured
            analysis = analyze_umamusume_screen(frame_jpeg)
            if not analysis.get("ok"):
                if step_idx > 0:
                    break
                return analysis

            profile = self.get_profile()
            screen_type = analysis.get("screen_type", "training")
            energy_pct = float(analysis.get("energy_pct", 0.5))
            mood = str(analysis.get("mood", "Normal"))
            viewport_meta = analysis.get("viewport", {})

            if step_idx > 0 and screen_type == last_screen_type:
                break

            action_type = "none"
            target_stat = ""
            target_canonical = (270, 480)
            reason = ""
            clicks_sequence: list[tuple[int, int]] = []

            if screen_type == "career_resume_dialog":
                target_canonical = (365, 645)
                action_type = "resume_career"
                reason = "Modal de carrera pendiente detectado: pulsando el botón de aceptar/reanudar para continuar la run abierta."

            elif screen_type == "skill_acquire":
                skill_rows = analysis.get("skill_rows", [])
                gold_skills = [s for s in skill_rows if s.get("is_gold") and s.get("available")]
                other_skills = [s for s in skill_rows if not s.get("is_gold") and s.get("available")]
                selected_candidates = gold_skills + other_skills

                for cand in selected_candidates[:3]:
                    clicks_sequence.append(cand.get("click_canonical", (455, cand.get("y", 300))))
                confirm_pos = (270, 885)
                clicks_sequence.append(confirm_pos)

                target_canonical = confirm_pos
                action_type = "acquire_skills"
                reason = (
                    f"Pantalla de adquisición de habilidades detectada: seleccionando skills compatibles con {profile.character} "
                    f"({profile.strategy}) [{len(gold_skills)} doradas priorizadas] y confirmando compra."
                )

            elif screen_type == "home_hub":
                target_canonical = (315, 715)
                action_type = "career_start"
                reason = "Pantalla principal (Home) detectada: pulsando el botón verde CAREER para iniciar el flujo de crianza y preparación."

            elif screen_type == "support_deck":
                target_canonical = (420, 910)
                action_type = "confirm_deck"
                reason = f"Pantalla de mazo de soporte detectada: arquetipo recomendado para {profile.character} ({profile.strategy}) es '{profile.deck_archetype}'. Pulsando confirmar."

            elif screen_type == "parent_select":
                affinity = analysis.get("affinity_symbol", "▲")
                target_canonical = (420, 910)
                if affinity in ("◎", "○"):
                    reason = f"Selección de padres con afinidad estimada {affinity}. Priorizando combinación de alta herencia para sparks 3★ y confirmando."
                    action_type = "confirm_parents"
                else:
                    reason = "Selección de padres detectada. Confirmando configuración seleccionada para avanzar al inicio de carrera."
                    action_type = "confirm_parents"

            elif screen_type == "event_dialog":
                choices = analysis.get("event_choices", [])
                choice_count = len(choices)
                if choice_count == 2:
                    chosen_idx = 2 if energy_pct < 0.55 else 1
                else:
                    chosen_idx = 1 if energy_pct >= 0.50 else (2 if choice_count >= 2 else 1)

                selected = next((c for c in choices if c.get("choice_index") == chosen_idx), choices[0] if choices else None)
                if selected:
                    target_canonical = selected.get("click_canonical", (270, 550))
                reason = f"Evento de {choice_count} opciones: se recomienda la Opción {chosen_idx} " + (
                    "(recuperación de energía)" if chosen_idx == 2 and energy_pct < 0.55 else "(maximización de estadísticas del perfil)."
                )
                action_type = "event_choice"

            else:
                slots = analysis.get("training_slots", [])
                best_slot, scored_slots = self.score_training_slots(slots, energy_pct, mood, profile)

                needs_rest = energy_pct < 0.28 and not any(s.get("is_rainbow") for s in slots)
                if needs_rest:
                    action_type = "rest"
                    target_canonical = (90, 835)
                    reason = f"Energía crítica ({int(energy_pct * 100)}%): descansar para recargar antes de la siguiente fase."
                elif best_slot:
                    action_type = "train"
                    target_stat = best_slot["stat"].upper()
                    target_canonical = best_slot.get("click_canonical", (270, 795))
                    tags = []
                    if best_slot.get("is_rainbow"):
                        tags.append("Rainbow Training")
                    if best_slot.get("has_hint"):
                        tags.append("Skill Hint (!)")
                    tag_str = f" [{', '.join(tags)}]" if tags else ""
                    reason = f"Entrenamiento óptimo en {target_stat}{tag_str} (Score: {best_slot['score']}) alineado al perfil {profile.character} ({profile.strategy})."

            self._save_debug_telemetry(analysis.get("canonical_frame"), target_canonical, screen_type)

            screen_x, screen_y = canonical_to_screen_coords(
                target_canonical[0], target_canonical[1], viewport_meta, bbox
            )

            executed = False
            click_detail = ""
            if action_type == "none":
                click_detail = f"clic omitido (acción no requerida o pantalla '{screen_type}' desconocida)"
            elif modo_ejecucion != "asistir":
                click_detail = f"clic omitido por modo='{modo_ejecucion}' en ({screen_x}, {screen_y})"
            else:
                if self._check_kill_switch():
                    return {
                        "ok": True,
                        "modo": modo_ejecucion,
                        "ejecutado": False,
                        "kill_switch": True,
                        "motivo": "Kill-switch activado (F12 o esquina superior). Acción cancelada.",
                        "mensaje": f"Pantalla '{screen_type}'. Coordenadas ({screen_x}, {screen_y}). Clic omitido por kill-switch (F12 o cursor en esquina superior).",
                        "pasos_ejecutados": pasos_historial,
                    }
                try:
                    if action_type == "acquire_skills" and clicks_sequence:
                        for c_pos in clicks_sequence:
                            if self._check_kill_switch():
                                break
                            sx, sy = canonical_to_screen_coords(c_pos[0], c_pos[1], viewport_meta, bbox)
                            self._perform_robust_click(sx, sy)
                            time.sleep(random.uniform(0.25, 0.45))
                        executed = True
                        click_detail = f"secuencia de {len(clicks_sequence)} clics ejecutada exitosamente"
                    else:
                        time.sleep(random.uniform(0.15, 0.35))
                        executed = self._perform_robust_click(screen_x, screen_y)
                        click_detail = f"clic real ejecutado en ({screen_x}, {screen_y})" if executed else f"falló envío de clic a ({screen_x}, {screen_y})"
                except Exception as exc:
                    click_detail = f"error al enviar clic a ({screen_x}, {screen_y}): {exc}"

            step_record = {
                "paso": step_idx + 1,
                "pantalla": screen_type,
                "accion": action_type,
                "stat_objetivo": target_stat,
                "coordenadas": {"x": screen_x, "y": screen_y},
                "detalle": reason,
                "ejecutado": executed,
                "estado_click": click_detail,
            }
            pasos_historial.append(step_record)
            last_screen_type = screen_type
            step_msg = f"Pantalla '{screen_type}'. Coordenadas: ({screen_x}, {screen_y}). Estado: {click_detail}. Acción: {reason}."
            last_result = {
                "ok": True,
                "pantalla": screen_type,
                "modo": modo_ejecucion,
                "ejecutado": executed,
                "accion": action_type,
                "stat_objetivo": target_stat,
                "energia_pct": int(energy_pct * 100),
                "animo": mood,
                "coordenadas_click": {"x": screen_x, "y": screen_y},
                "recomendacion": reason,
                "accion_ejecutada": f"Acción '{action_type}' ejecutada en pantalla '{screen_type}'.",
                "mensaje": step_msg,
                "perfil_activo": {
                    "character": profile.character,
                    "strategy": profile.strategy,
                    "objective": profile.objective,
                    "deck": profile.deck_archetype,
                },
            }

            if screen_type == "training" or modo_ejecucion != "asistir":
                break

            wait_time = 2.0 if screen_type == "career_resume_dialog" else 1.8
            time.sleep(wait_time)

            if self._check_kill_switch():
                break

        if pasos_historial:
            last_result["pasos_ejecutados"] = pasos_historial
            if len(pasos_historial) > 1:
                summary = " -> ".join(f"{p['pantalla']}({p['accion']})" for p in pasos_historial)
                last_result["mensaje"] = (
                    f"Flujo asistido ({len(pasos_historial)} pasos): {summary}. "
                    f"Último paso en pantalla '{last_result.get('pantalla')}', ({last_result.get('coordenadas_click', {}).get('x')}, {last_result.get('coordenadas_click', {}).get('y')}): "
                    f"{pasos_historial[-1].get('estado_click')}."
                )

        return last_result
