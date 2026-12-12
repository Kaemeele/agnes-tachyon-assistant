"""Captura y análisis contextual de la ventana principal (activa o mayor área visible)."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING, Any

try:
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        ctypes.windll.user32.SetProcessDPIAware()
except Exception:
    pass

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

    uma_aliases = ("umamusume", "uma musume", "pretty derby", "honchky", "google play games")
    is_uma = any(a in q for a in ("umamusume", "uma musume", "pretty derby"))

    target_win = None
    try:
        active = gw.getActiveWindow()
        if _is_valid_main_window(active):
            act_title = str(getattr(active, "title", "")).lower()
            if is_uma and any(a in act_title for a in uma_aliases):
                target_win = active
            elif q in act_title:
                target_win = active
    except Exception:
        active = None

    if target_win is None:
        all_windows = gw.getAllWindows()
        if is_uma:
            for win in all_windows:
                if not _is_valid_main_window(win):
                    continue
                w_title = str(getattr(win, "title", "")).lower()
                if "honchky" in w_title or "pretty derby" in w_title or "umamusume" in w_title:
                    target_win = win
                    break
            if target_win is None:
                for win in all_windows:
                    if not _is_valid_main_window(win):
                        continue
                    w_title = str(getattr(win, "title", "")).lower()
                    if "google play games" in w_title:
                        target_win = win
                        break
        else:
            for win in all_windows:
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


CANONICAL_VIEWPORT_SIZE = (540, 960)


def normalize_umamusume_viewport(frame_bgr: Any) -> tuple[Any, dict[str, Any]]:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    h, w = frame_bgr.shape[:2]
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    row_means = np.mean(gray, axis=1)
    col_means = np.mean(gray, axis=0)

    valid_rows = np.where(row_means > 10)[0]
    valid_cols = np.where(col_means > 10)[0]

    top = int(valid_rows[0]) if len(valid_rows) else 0
    bottom = int(valid_rows[-1] + 1) if len(valid_rows) else h
    left = int(valid_cols[0]) if len(valid_cols) else 0
    right = int(valid_cols[-1] + 1) if len(valid_cols) else w

    content_w = max(1, right - left)
    content_h = max(1, bottom - top)

    if content_w > content_h:
        target_w = int(content_h * (9.0 / 16.0))
        extra_x = max(0, (content_w - target_w) // 2)
        final_left = left + extra_x
        final_top = top
        final_w = min(target_w, content_w)
        final_h = content_h
    else:
        final_left = left
        final_top = top
        final_w = content_w
        final_h = content_h

    cropped = frame_bgr[final_top : final_top + final_h, final_left : final_left + final_w]
    if cropped.size == 0:
        cropped = frame_bgr
        final_left, final_top, final_w, final_h = 0, 0, w, h

    canonical = cv2.resize(cropped, CANONICAL_VIEWPORT_SIZE, interpolation=cv2.INTER_LINEAR)
    meta = {
        "original_width": w,
        "original_height": h,
        "crop_offset_x": final_left,
        "crop_offset_y": final_top,
        "target_width": final_w,
        "target_height": final_h,
    }
    return canonical, meta


def canonical_to_screen_coords(
    cx: int,
    cy: int,
    meta: dict[str, Any],
    window_bbox: dict[str, int] | None = None,
) -> tuple[int, int]:
    scale_x = float(meta.get("target_width", 540)) / 540.0
    scale_y = float(meta.get("target_height", 960)) / 960.0
    crop_x = int(cx * scale_x) + int(meta.get("crop_offset_x", 0))
    crop_y = int(cy * scale_y) + int(meta.get("crop_offset_y", 0))

    w_left = int(meta.get("window_left", 0))
    w_top = int(meta.get("window_top", 0))
    if window_bbox is not None:
        w_left = int(window_bbox.get("left", w_left))
        w_top = int(window_bbox.get("top", w_top))

    return w_left + crop_x, w_top + crop_y


def detect_energy_level(canonical_frame: Any) -> float:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    header = canonical_frame[50:85, 110:430]
    hsv = cv2.cvtColor(header, cv2.COLOR_BGR2HSV)
    mask = (
        cv2.inRange(hsv, (35, 60, 60), (85, 255, 255))
        + cv2.inRange(hsv, (18, 80, 80), (35, 255, 255))
        + cv2.inRange(hsv, (0, 80, 80), (15, 255, 255))
        + cv2.inRange(hsv, (170, 80, 80), (180, 255, 255))
    )
    col_sums = np.sum(mask > 0, axis=0)
    filled = int(np.sum(col_sums > 0))
    total_w = header.shape[1]
    if total_w <= 0:
        return 0.5
    return max(0.0, min(1.0, round(filled / float(total_w), 2)))


def detect_mood_state(canonical_frame: Any) -> str:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    mood_roi = canonical_frame[40:95, 435:525]
    hsv = cv2.cvtColor(mood_roi, cv2.COLOR_BGR2HSV)
    counts = {
        "Great": int(np.sum(cv2.inRange(hsv, (140, 90, 90), (170, 255, 255)) > 0)),
        "Good": int(np.sum(cv2.inRange(hsv, (8, 90, 90), (24, 255, 255)) > 0)),
        "Normal": int(np.sum(cv2.inRange(hsv, (25, 70, 70), (38, 255, 255)) > 0)),
        "Bad": int(np.sum(cv2.inRange(hsv, (100, 70, 70), (130, 255, 255)) > 0)),
        "Awful": int(np.sum(cv2.inRange(hsv, (130, 50, 40), (155, 255, 180)) > 0)),
    }
    best_mood, max_val = max(counts.items(), key=lambda item: item[1])
    return best_mood if max_val > 60 else "Normal"


def detect_training_slots(canonical_frame: Any) -> list[dict[str, Any]]:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    slot_defs = [
        ("speed", 15, 115),
        ("stamina", 120, 220),
        ("power", 225, 325),
        ("guts", 330, 430),
        ("wit", 435, 535),
    ]
    results: list[dict[str, Any]] = []

    for idx, (stat, x1, x2) in enumerate(slot_defs):
        roi = canonical_frame[715:875, x1:x2]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)

        mask_gold = cv2.inRange(hsv, (15, 130, 150), (35, 255, 255))
        mask_cyan = cv2.inRange(hsv, (80, 120, 160), (105, 255, 255))
        is_rainbow = bool((np.sum(mask_gold > 0) + np.sum(mask_cyan > 0)) > 75)

        hint_roi = canonical_frame[690:740, max(0, x2 - 40) : min(540, x2 + 10)]
        hsv_hint = cv2.cvtColor(hint_roi, cv2.COLOR_BGR2HSV)
        mask_red = cv2.inRange(hsv_hint, (0, 130, 120), (10, 255, 255)) + cv2.inRange(hsv_hint, (170, 130, 120), (180, 255, 255))
        has_hint = bool(np.sum(mask_red > 0) > 25)

        risk_roi = canonical_frame[835:875, x1:x2]
        hsv_risk = cv2.cvtColor(risk_roi, cv2.COLOR_BGR2HSV)
        mask_risk = cv2.inRange(hsv_risk, (0, 120, 120), (12, 255, 255)) + cv2.inRange(hsv_risk, (170, 120, 120), (180, 255, 255))
        high_risk = bool(np.sum(mask_risk > 0) > 30)

        results.append({
            "slot_index": idx,
            "stat": stat,
            "is_rainbow": is_rainbow,
            "has_hint": has_hint,
            "high_risk": high_risk,
            "click_canonical": (int((x1 + x2) // 2), 795),
        })

    return results


def detect_affinity_symbol(canonical_frame: Any) -> str:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    center_roi = canonical_frame[250:700, 50:490]
    gray = cv2.cvtColor(center_roi, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blurred, 50, 150)
    contours, hierarchy = cv2.findContours(edges, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)

    if hierarchy is not None:
        for idx, h in enumerate(hierarchy[0]):
            if h[2] != -1:
                child_idx = h[2]
                area_parent = cv2.contourArea(contours[idx])
                area_child = cv2.contourArea(contours[child_idx])
                if 200 < area_parent < 12000 and area_child > 50:
                    return "◎"

    circles = cv2.HoughCircles(
        blurred,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=40,
        param1=50,
        param2=30,
        minRadius=15,
        maxRadius=80,
    )
    if circles is not None and len(circles[0]) > 0:
        return "○"

    return "▲"


def detect_event_dialog_choices(canonical_frame: Any) -> list[dict[str, Any]]:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    dialog_roi = canonical_frame[440:700, 40:500]
    hsv = cv2.cvtColor(dialog_roi, cv2.COLOR_BGR2HSV)
    mask_btn = cv2.inRange(hsv, (35, 30, 100), (90, 255, 255)) + cv2.inRange(hsv, (0, 0, 180), (180, 40, 255))
    contours, _ = cv2.findContours(mask_btn, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    choices: list[dict[str, Any]] = []
    for cnt in sorted(contours, key=lambda c: cv2.boundingRect(c)[1]):
        x, y, w, h = cv2.boundingRect(cnt)
        if w > 200 and 35 < h < 85:
            center_x = 40 + x + w // 2
            center_y = 440 + y + h // 2
            choices.append({
                "choice_index": len(choices) + 1,
                "click_canonical": (center_x, center_y),
                "bbox_canonical": (40 + x, 440 + y, w, h),
            })

    return choices


def detect_skill_rows(canonical_frame: Any) -> list[dict[str, Any]]:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    hsv = cv2.cvtColor(canonical_frame, cv2.COLOR_BGR2HSV)
    skills: list[dict[str, Any]] = []
    y_starts = [240, 325, 410, 495, 580, 665, 750]

    for idx, y in enumerate(y_starts):
        if y + 60 > 840:
            break
        row_hsv = hsv[y:y+60, 40:500]
        icon_roi = row_hsv[:, 10:80]
        gold_mask = cv2.inRange(icon_roi, (15, 110, 130), (34, 255, 255))
        is_gold = bool(np.sum(gold_mask > 0) > 100)

        btn_area = row_hsv[:, 380:450]
        has_btn = bool(np.mean(btn_area[:, :, 2]) > 90)

        skills.append({
            "index": idx + 1,
            "y": y + 30,
            "click_canonical": (455, y + 30),
            "is_gold": is_gold,
            "available": has_btn,
        })

    return skills


def detect_screen_state(
    canonical_frame: Any,
    slots: list[dict[str, Any]] | None = None,
    events: list[dict[str, Any]] | None = None,
    affinity: str | None = None,
) -> str:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    hsv = cv2.cvtColor(canonical_frame, cv2.COLOR_BGR2HSV)

    resume_btn_roi = hsv[615:675, 290:440]
    mask_resume = cv2.inRange(resume_btn_roi, (35, 70, 70), (85, 255, 255))
    modal_center = canonical_frame[420:580, 100:440]
    if np.sum(mask_resume > 0) > 300 and np.mean(modal_center) > 130:
        return "career_resume_dialog"

    skill_btn_roi = hsv[855:925, 170:370]
    mask_skill_btn = cv2.inRange(skill_btn_roi, (35, 70, 70), (85, 255, 255))
    rest_btn_roi = hsv[800:870, 40:140]
    mask_rest = cv2.inRange(rest_btn_roi, (35, 70, 70), (85, 255, 255))
    if np.sum(mask_skill_btn > 0) > 400 and np.sum(mask_rest > 0) < 150:
        return "skill_acquire"

    career_roi = hsv[670:760, 220:420]
    mask_green_career = cv2.inRange(career_roi, (35, 70, 70), (85, 255, 255))
    if np.sum(mask_green_career > 0) > 400:
        return "home_hub"

    evs = events if events is not None else detect_event_dialog_choices(canonical_frame)
    if evs:
        return "event_dialog"

    sls = slots if slots is not None else detect_training_slots(canonical_frame)
    if any(s.get("is_rainbow") or s.get("has_hint") for s in sls):
        return "training"

    aff = affinity if affinity is not None else detect_affinity_symbol(canonical_frame)
    if aff in ("◎", "○"):
        return "parent_select"

    cards_roi = canonical_frame[280:600, 30:510]
    gray_cards = cv2.cvtColor(cards_roi, cv2.COLOR_BGR2GRAY)
    edges_cards = cv2.Canny(gray_cards, 50, 150)
    btn_roi = hsv[880:940, 320:510]
    mask_confirm = cv2.inRange(btn_roi, (15, 90, 90), (85, 255, 255))
    if np.sum(edges_cards > 0) > 3000 and np.sum(mask_confirm > 0) > 150:
        return "support_deck"

    return "training"


def analyze_umamusume_screen(frame_jpeg_or_bgr: Any) -> dict[str, Any]:
    import cv2  # type: ignore
    import numpy as np  # type: ignore

    if isinstance(frame_jpeg_or_bgr, bytes):
        arr = np.frombuffer(frame_jpeg_or_bgr, dtype=np.uint8)
        frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    else:
        frame = frame_jpeg_or_bgr

    if frame is None:
        return {"ok": False, "error": "Frame de imagen inválido."}

    canonical, meta = normalize_umamusume_viewport(frame)
    energy = detect_energy_level(canonical)
    mood = detect_mood_state(canonical)
    slots = detect_training_slots(canonical)
    events = detect_event_dialog_choices(canonical)
    affinity = detect_affinity_symbol(canonical)
    screen_type = detect_screen_state(canonical, slots=slots, events=events, affinity=affinity)
    skill_rows = detect_skill_rows(canonical) if screen_type == "skill_acquire" else []

    return {
        "ok": True,
        "screen_type": screen_type,
        "viewport": meta,
        "energy_pct": energy,
        "mood": mood,
        "training_slots": slots,
        "event_choices": events,
        "affinity_symbol": affinity,
        "skill_rows": skill_rows,
        "canonical_frame": canonical,
    }
