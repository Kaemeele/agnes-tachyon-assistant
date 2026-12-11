"""Captura y análisis contextual de la ventana principal (activa o mayor área visible)."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING, Any

from google.genai import types as genai_types
import mss
from PIL import Image
import pygetwindow as gw

if TYPE_CHECKING:
    from .brain import AgnesBrain


_EXCLUDED_TITLES = ("agnes", "mangamicbubble", "program manager")


def _is_valid_main_window(win: Any) -> bool:
    if win is None:
        return False
    title = str(getattr(win, "title", "") or "").strip()
    if not title:
        return False
    low = title.lower()
    if any(excl in low for excl in _EXCLUDED_TITLES):
        return False
    if bool(getattr(win, "isMinimized", False)):
        return False
    if not bool(getattr(win, "visible", True)):
        return False
    width = int(getattr(win, "width", 0) or 0)
    height = int(getattr(win, "height", 0) or 0)
    return width >= 300 and height >= 200


def _pick_monitor_for_rect(
    monitors: list[dict[str, int]], left: int, top: int, width: int, height: int
) -> dict[str, int]:
    cx = left + width // 2
    cy = top + height // 2
    for mon in monitors[1:]:
        if (
            mon["left"] <= cx <= mon["left"] + mon["width"]
            and mon["top"] <= cy <= mon["top"] + mon["height"]
        ):
            return mon
    return monitors[1] if len(monitors) > 1 else monitors[0]


def capture_main_window() -> dict[str, Any]:
    """Detecta la ventana principal (activa o mayor área) y captura solo su región con mss."""
    target = None
    try:
        active = gw.getActiveWindow()
        if _is_valid_main_window(active):
            target = active
    except Exception:
        active = None

    if target is None:
        try:
            candidates = [w for w in gw.getAllWindows() if _is_valid_main_window(w)]
            if candidates:
                target = max(candidates, key=lambda w: int(w.width) * int(w.height))
        except Exception as exc:
            return {"ok": False, "error": f"No se pudieron enumerar las ventanas: {exc}"}

    if target is None:
        return {"ok": False, "error": "No se encontró ninguna ventana principal visible."}

    raw_left = int(target.left)
    raw_top = int(target.top)
    raw_width = int(target.width)
    raw_height = int(target.height)
    title = str(getattr(target, "title", "") or "Ventana principal").strip()

    try:
        with mss.mss() as sct:
            mon = _pick_monitor_for_rect(sct.monitors, raw_left, raw_top, raw_width, raw_height)
            mon_right = mon["left"] + mon["width"]
            mon_bottom = mon["top"] + mon["height"]

            clamped_left = max(mon["left"], raw_left)
            clamped_top = max(mon["top"], raw_top)
            clamped_right = min(mon_right, raw_left + raw_width)
            clamped_bottom = min(mon_bottom, raw_top + raw_height)

            cap_w = clamped_right - clamped_left
            cap_h = clamped_bottom - clamped_top
            if cap_w < 100 or cap_h < 100:
                region = mon
            else:
                region = {
                    "left": clamped_left,
                    "top": clamped_top,
                    "width": cap_w,
                    "height": cap_h,
                }

            shot = sct.grab(region)
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            if img.width > 1600:
                ratio = 1600 / float(img.width)
                img = img.resize(
                    (1600, max(1, int(img.height * ratio))), Image.Resampling.LANCZOS
                )

            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85)
            return {
                "ok": True,
                "titulo": title,
                "width": img.width,
                "height": img.height,
                "bbox": region,
                "jpeg_bytes": buf.getvalue(),
            }
    except Exception as exc:
        return {"ok": False, "titulo": title, "error": f"Error capturando ventana '{title}': {exc}"}


def analizar_ventana_principal(brain: AgnesBrain, pregunta_usuario: str = "") -> dict[str, Any]:
    """Captura la ventana principal y la analiza contextualmente con Gemini Vision."""
    if not brain.gemini_client:
        return {
            "ok": False,
            "error": "Falta GEMINI_API_KEY en .env para analizar visualmente la ventana.",
        }

    cap = capture_main_window()
    if not cap.get("ok"):
        return cap

    title = str(cap.get("titulo", "Ventana principal"))
    jpeg_bytes = cap["jpeg_bytes"]
    extra_q = (
        f"\nPregunta o pedido específico del usuario: {pregunta_usuario.strip()}"
        if pregunta_usuario.strip()
        else ""
    )

    prompt = (
        f"Eres Agnes Tachyon analizando la ventana principal del usuario: '{title}'.\n"
        f"{extra_q}\n\n"
        "INSTRUCCIONES:\n"
        "1) Identifica qué tipo de contenido hay en esta ventana (código/IDE, documento, "
        "navegador web, diagrama, terminal o videojuego).\n"
        "2) Da un resumen útil, diagnóstico o ayuda directa en 2 a 4 frases claras y accionables.\n"
        "3) Responde en español latinoamericano neutro con la personalidad entusiasta de Agnes Tachyon, "
        "sin markdown pesado para que suene natural al leerse en voz alta."
    )

    last_err: Exception | None = None
    for model_id in (brain.gemini_model, "gemini-3.1-flash-lite-preview", "gemini-3.1-flash-lite"):
        if not model_id:
            continue
        try:
            resp = brain.gemini_client.models.generate_content(
                model=model_id,
                contents=[
                    prompt,
                    genai_types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
                ],
            )
            analisis = (resp.text or "").strip()
            if analisis:
                return {
                    "ok": True,
                    "titulo": title,
                    "resolucion": f"{cap['width']}x{cap['height']}",
                    "analisis": analisis,
                }
        except Exception as exc:
            last_err = exc
            continue

    return {
        "ok": False,
        "titulo": title,
        "error": f"No se pudo analizar la ventana '{title}': {last_err}",
    }


def capturar_ventana_juego(game_title: str) -> tuple[bytes, dict[str, int]] | None:
    """Captura la ventana del juego objetivo en JPEG (máx 1280x720, calidad 80)."""
    q = game_title.strip().lower()
    if not q:
        return None

    target_win = None
    for win in gw.getAllWindows():
        if not _is_valid_main_window(win):
            continue
        if q in str(getattr(win, "title", "")).lower():
            target_win = win
            break

    if target_win is None:
        return None

    bbox = {
        "left": int(getattr(target_win, "left", 0)),
        "top": int(getattr(target_win, "top", 0)),
        "width": max(1, int(getattr(target_win, "width", 1))),
        "height": max(1, int(getattr(target_win, "height", 1))),
    }
    with mss.mss() as sct:
        raw = sct.grab(bbox)
        img = Image.frombytes("RGB", raw.size, raw.rgb)

    img.thumbnail((1280, 720), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80, optimize=True)
    return buf.getvalue(), bbox


def detectar_plantilla_juego(
    frame_jpeg: bytes,
    game_slug: str,
    threshold: float = 0.85,
) -> dict[str, Any] | None:
    """Busca coincidencias rápidas con cv2.matchTemplate en assets/game_templates/<juego>/."""
    try:
        import cv2  # type: ignore
        import numpy as np
    except Exception:
        return None

    from .config_loader import ROOT_DIR

    tpl_dir = ROOT_DIR / "assets" / "game_templates" / game_slug.strip().lower().replace(" ", "_")
    if not tpl_dir.exists():
        return None

    arr = np.frombuffer(frame_jpeg, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame is None:
        return None

    for tpl_path in tpl_dir.glob("*.png"):
        tpl = cv2.imread(str(tpl_path), cv2.IMREAD_COLOR)
        if tpl is None:
            continue
        th, tw = tpl.shape[:2]
        fh, fw = frame.shape[:2]
        if th > fh or tw > fw:
            continue
        res = cv2.matchTemplate(frame, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val >= threshold:
            return {
                "template": tpl_path.stem,
                "score": float(max_val),
                "x": int(max_loc[0] + tw // 2),
                "y": int(max_loc[1] + th // 2),
            }
    return None
