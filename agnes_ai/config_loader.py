"""Carga dinámica de configuración y metadatos de spritesheets desde Release/."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path


if getattr(sys, "frozen", False):
    ROOT_DIR = Path(sys.executable).resolve().parent
else:
    ROOT_DIR = Path(__file__).resolve().parent.parent
RELEASE_DIR = ROOT_DIR / "Release"
SPRITES_DIR = RELEASE_DIR / "SpriteSheet" / "Gremlins" / "Agnes"
SOUNDS_DIR = RELEASE_DIR / "Sounds" / "Agnes"


@dataclass(frozen=True)
class SpriteSpec:
    """Metadatos de un spritesheet de Agnes."""

    filename: str
    frame_count: int
    loop: bool
    sound_name: str | None = None


@dataclass(frozen=True)
class AgnesConfig:
    """Parámetros extraídos de Release/config.txt y Agnes/config.txt."""

    fps: int
    frame_width: int
    frame_height: int
    columns: int
    sleep_time_sec: int
    min_action_interval_sec: int
    max_action_interval_sec: int
    random_move_distance: int
    follow_radius: float
    allow_random_actions: bool
    allow_footstep_sounds: bool
    sprites: dict[str, SpriteSpec]


def _parse_kv_file(path: Path) -> dict[str, str]:
    """Lee pares CLAVE = VALOR o CLAVE=VALOR ignorando comentarios."""
    data: dict[str, str] = {}
    if not path.exists():
        return data
    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(">>") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip()
    return data


def load_agnes_config() -> AgnesConfig:
    """Construye la configuración oficial desde los archivos config.txt locales."""
    global_cfg = _parse_kv_file(RELEASE_DIR / "config.txt")
    char_cfg = _parse_kv_file(SPRITES_DIR / "config.txt")

    def _int(src: dict[str, str], key: str, default: int) -> int:
        try:
            return int(float(src.get(key, default)))
        except (TypeError, ValueError):
            return default

    def _bool(src: dict[str, str], key: str, default: bool) -> bool:
        val = src.get(key)
        if val is None:
            return default
        return val.lower() in {"true", "1", "yes"}

    sprites = {
        "idle": SpriteSpec("idle.png", _int(char_cfg, "IDLE", 340), True),
        "idle2": SpriteSpec("idle2.png", _int(char_cfg, "IDLE2", 44), True),
        "walkL": SpriteSpec("walkL.png", _int(char_cfg, "WALK_L", 30), True, "walk.wav"),
        "walkR": SpriteSpec("walkR.png", _int(char_cfg, "WALK_R", 30), True, "walk.wav"),
        "grab": SpriteSpec("grab.png", _int(char_cfg, "GRAB", 40), True, "grab.wav"),
        "pat": SpriteSpec("pat.png", _int(char_cfg, "PAT", 35), False, "pat.wav"),
        "sleep": SpriteSpec("sleep.png", _int(char_cfg, "SLEEP", 255), True, "sleep.wav"),
        "intro": SpriteSpec("intro.png", _int(char_cfg, "INTRO", 50), False, "intro.wav"),
        "emote1": SpriteSpec("emote1.png", _int(char_cfg, "EMOTE1", 42), True, "emote1.wav"),
        "emote2": SpriteSpec("emote2.png", _int(char_cfg, "EMOTE2", 42), False, "emote2.wav"),
        "emote3": SpriteSpec("emote3.png", _int(char_cfg, "EMOTE3", 189), False, "emote3.wav"),
        "emote4": SpriteSpec("emote4.png", _int(char_cfg, "EMOTE4", 24), True, "emote4.wav"),
    }

    return AgnesConfig(
        fps=_int(global_cfg, "SPRITE_FRAMERATE", 60),
        frame_width=_int(char_cfg, "WIDTH", 300),
        frame_height=_int(char_cfg, "HEIGHT", 300),
        columns=_int(char_cfg, "COLUMN", 10),
        sleep_time_sec=_int(global_cfg, "SLEEP_TIME", 400),
        min_action_interval_sec=_int(global_cfg, "MIN_INTERVAL", 25),
        max_action_interval_sec=_int(global_cfg, "MAX_INTERVAL", 35),
        random_move_distance=_int(global_cfg, "RANDOM_MOVE_DISTANCE", 120),
        follow_radius=float(global_cfg.get("FOLLOW_RADIUS", "125.0")),
        allow_random_actions=_bool(global_cfg, "ALLOW_RANDOM_ACTIONS", True),
        allow_footstep_sounds=_bool(global_cfg, "ALLOW_FOOTSTEP_SOUNDS", True),
        sprites=sprites,
    )
