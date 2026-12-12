from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from .config_loader import ROOT_DIR
from .tools import WORKSPACE_DIR, _duckduckgo_html_search

PROFILE_PATH = WORKSPACE_DIR / "uma_run_profile.json"
CACHE_PATH = WORKSPACE_DIR / ".cache_uma.json"

KNOWN_CHARACTERS = [
    "Oguri Cap",
    "Agnes Tachyon",
    "Daiwa Scarlet",
    "Vodka",
    "Gold Ship",
    "Silence Suzuka",
    "Tokai Teio",
    "Special Week",
    "Mejiro McQueen",
    "Maruzensky",
    "Symboli Rudolf",
    "Rice Shower",
    "Taiki Shuttle",
    "Grass Wonder",
    "El Condor Pasa",
    "Super Creek",
    "Mayano Top Gun",
    "Narita Brian",
    "Manhattan Cafe",
    "Tamamo Cross",
    "Inari One",
    "Seiun Sky",
    "King Halo",
    "Nice Nature",
    "Kitasan Black",
    "Satono Diamond",
    "Twin Turbo",
]

AFFINITY_GROUPS = {
    "Oguri Cap": {"Tamamo Cross": 32, "Inari One": 30, "Super Creek": 28, "Symboli Rudolf": 26, "Agnes Tachyon": 24, "Vodka": 22},
    "Agnes Tachyon": {"Daiwa Scarlet": 31, "Manhattan Cafe": 29, "Silence Suzuka": 26, "Vodka": 25, "Oguri Cap": 24, "Symboli Rudolf": 22},
    "Daiwa Scarlet": {"Vodka": 34, "Agnes Tachyon": 31, "Mayano Top Gun": 25, "Grass Wonder": 23, "El Condor Pasa": 22},
    "Vodka": {"Daiwa Scarlet": 34, "Agnes Tachyon": 25, "Oguri Cap": 24, "Maruzensky": 23, "Symboli Rudolf": 22},
    "Silence Suzuka": {"Special Week": 33, "Agnes Tachyon": 26, "Tokai Teio": 25, "Mejiro McQueen": 24},
    "Tokai Teio": {"Symboli Rudolf": 33, "Mejiro McQueen": 31, "Silence Suzuka": 25, "Special Week": 24},
    "Mejiro McQueen": {"Tokai Teio": 31, "Gold Ship": 28, "Rice Shower": 26, "Silence Suzuka": 24},
    "Gold Ship": {"Mejiro McQueen": 28, "Daiwa Scarlet": 24, "Vodka": 23, "Oguri Cap": 22},
    "Symboli Rudolf": {"Tokai Teio": 33, "Super Creek": 27, "Oguri Cap": 26, "Maruzensky": 25},
    "Super Creek": {"Oguri Cap": 28, "Tamamo Cross": 27, "Inari One": 26, "Symboli Rudolf": 25},
}

DECK_ARCHETYPES = {
    "Sprint": {
        "archetype": "4 Speed + 2 Power",
        "description": "Velocidad máxima y aceleración pura para distancias cortas.",
        "skills": ["Sprint Gear", "Professor of Curvature", "Straightaway Adept"],
    },
    "Mile": {
        "archetype": "3 Speed + 2 Power + 1 Friend",
        "description": "Potencia balanceada con velocidad para sostener el ritmo en milla.",
        "skills": ["Mile Corner", "Speedster", "Swallowtail Jump"],
    },
    "Medium": {
        "archetype": "3 Speed + 2 Stamina + 1 Friend",
        "description": "Equilibrio estándar con resistencia suficiente para rematar en 2000m-2400m.",
        "skills": ["Maestro of Arcs", "Homestretch Burst", "Professor of Curvature"],
    },
    "Long": {
        "archetype": "2 Speed + 3 Stamina + 1 Friend",
        "description": "Alta estamina y recuperación obligatoria para carreras de 2500m+.",
        "skills": ["Maestro of Arcs", "Cool Down", "Long Distance Corner", "Iron Will"],
    },
}


@dataclass
class UmaRunProfile:
    objective: str
    character: str
    surface: str
    distance: str
    strategy: str
    stat_weights: dict[str, float] = field(default_factory=lambda: {
        "speed": 1.0,
        "stamina": 0.8,
        "power": 0.7,
        "guts": 0.4,
        "wit": 0.5,
    })
    target_thresholds: dict[str, int] = field(default_factory=lambda: {
        "speed": 600,
        "stamina": 600,
        "power": 600,
        "guts": 400,
        "wit": 400,
    })
    deck_archetype: str = "3 Speed + 2 Stamina + 1 Friend"
    priority_skills: list[str] = field(default_factory=list)


def get_affinity_rating(uma1: str, uma2: str) -> str:
    norm1 = uma1.strip()
    norm2 = uma2.strip()
    score = AFFINITY_GROUPS.get(norm1, {}).get(norm2) or AFFINITY_GROUPS.get(norm2, {}).get(norm1) or 15
    if score >= 27:
        return "◎"
    if score >= 18:
        return "○"
    return "▲"


def _build_profile_config(objective: str, character: str, surface: str, distance: str, strategy: str) -> UmaRunProfile:
    is_parent = objective == "parent_spark_farm"
    deck_info = DECK_ARCHETYPES.get(distance, DECK_ARCHETYPES["Medium"])

    if distance == "Sprint":
        weights = {"speed": 1.0, "stamina": 0.25, "power": 0.9, "guts": 0.35, "wit": 0.65}
        thresholds = {"speed": 1100 if is_parent else 1000, "stamina": 400, "power": 1100 if is_parent else 900, "guts": 350, "wit": 600}
    elif distance == "Mile":
        weights = {"speed": 1.0, "stamina": 0.55, "power": 0.85, "guts": 0.4, "wit": 0.6}
        thresholds = {"speed": 1100 if is_parent else 1000, "stamina": 600, "power": 1100 if is_parent else 850, "guts": 400, "wit": 600}
    elif distance == "Long":
        weights = {"speed": 0.95, "stamina": 1.0, "power": 0.7, "guts": 0.5, "wit": 0.55}
        thresholds = {"speed": 1000, "stamina": 1100 if is_parent else 950, "power": 750, "guts": 450, "wit": 500}
    else:
        weights = {"speed": 1.0, "stamina": 0.85, "power": 0.75, "guts": 0.4, "wit": 0.6}
        thresholds = {"speed": 1100 if is_parent else 1000, "stamina": 1100 if is_parent else 800, "power": 800, "guts": 400, "wit": 600}

    if is_parent:
        for k in ("speed", "stamina", "power"):
            if thresholds[k] < 600:
                thresholds[k] = 600

    skills = list(deck_info["skills"])
    if strategy == "Front Runner":
        skills.insert(0, "Leading Pride")
    elif strategy == "Pace Chaser":
        skills.insert(0, "Pace Tactician")
    elif strategy == "Late Surger":
        skills.insert(0, "Burst Ahead")
    elif strategy == "End Closer":
        skills.insert(0, "Shadow Break")

    return UmaRunProfile(
        objective=objective,
        character=character,
        surface=surface,
        distance=distance,
        strategy=strategy,
        stat_weights=weights,
        target_thresholds=thresholds,
        deck_archetype=deck_info["archetype"],
        priority_skills=skills,
    )


def save_run_profile(profile: UmaRunProfile) -> Path:
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    PROFILE_PATH.write_text(json.dumps(asdict(profile), indent=2, ensure_ascii=False), encoding="utf-8")
    return PROFILE_PATH


def load_run_profile() -> UmaRunProfile | None:
    if not PROFILE_PATH.exists():
        return None
    try:
        data = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
        return UmaRunProfile(**data)
    except Exception:
        return None


def parse_user_instruction(text: str) -> UmaRunProfile:
    low = text.lower()

    objective = "parent_spark_farm" if any(w in low for w in ("padre", "parent", "crianza", "spark", "herencia", "factor")) else "ace"

    surface = "Dirt" if any(w in low for w in ("tierra", "dirt", "arena")) else "Turf"

    if any(w in low for w in ("sprint", "corta")):
        distance = "Sprint"
    elif any(w in low for w in ("milla", "mile")):
        distance = "Mile"
    elif any(w in low for w in ("larga", "long")):
        distance = "Long"
    else:
        distance = "Medium"

    if any(w in low for w in ("front runner", "runner", "escapada", "fuga", "líder fugitivo")):
        strategy = "Front Runner"
    elif any(w in low for w in ("pace chaser", "líder", "lider", "pace", "seguidor")):
        strategy = "Pace Chaser"
    elif any(w in low for w in ("late surger", "betweener", "inserción", "insercion", "medio")):
        strategy = "Late Surger"
    elif any(w in low for w in ("end closer", "chaser", "persecución", "persecucion", "rematador", "cierre")):
        strategy = "End Closer"
    else:
        strategy = "Pace Chaser"

    character = "Agnes Tachyon"
    for name in KNOWN_CHARACTERS:
        if name.lower() in low or name.split()[0].lower() in low:
            character = name
            break

    if character == "Agnes Tachyon" and not any(w in low for w in ("tachyon", "agnes")):
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if api_key and api_key != "tu_api_key_aqui":
            try:
                from google import genai
                from google.genai import types as genai_types

                client = genai.Client(api_key=api_key)
                prompt = (
                    "Analiza esta petición de entrenamiento para Umamusume y devuelve ÚNICAMENTE un JSON con: "
                    '{"character": "...", "objective": "ace|parent_spark_farm", "surface": "Turf|Dirt", '
                    '"distance": "Sprint|Mile|Medium|Long", "strategy": "Front Runner|Pace Chaser|Late Surger|End Closer"}.\n\n'
                    f"Petición: {text}"
                )
                resp = client.models.generate_content(
                    model="gemini-2.5-flash",
                    contents=prompt,
                    config=genai_types.GenerateContentConfig(temperature=0.1, response_mime_type="application/json"),
                )
                parsed = json.loads(resp.text or "{}")
                if parsed.get("character"):
                    character = str(parsed["character"])
                if parsed.get("objective") in ("ace", "parent_spark_farm"):
                    objective = str(parsed["objective"])
                if parsed.get("surface") in ("Turf", "Dirt"):
                    surface = str(parsed["surface"])
                if parsed.get("distance") in ("Sprint", "Mile", "Medium", "Long"):
                    distance = str(parsed["distance"])
                if parsed.get("strategy") in ("Front Runner", "Pace Chaser", "Late Surger", "End Closer"):
                    strategy = str(parsed["strategy"])
            except Exception:
                pass

    profile = _build_profile_config(objective, character, surface, distance, strategy)
    save_run_profile(profile)
    return profile


def query_uma_knowledge(query: str, ttl_seconds: float = 86400.0) -> dict[str, Any]:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    cache: dict[str, Any] = {}
    if CACHE_PATH.exists():
        try:
            cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            cache = {}

    key = query.strip().lower()
    now = time.time()
    entry = cache.get(key)
    if entry and isinstance(entry, dict):
        if now - entry.get("timestamp", 0) < ttl_seconds:
            return {"ok": True, "cached": True, "data": entry.get("data")}

    hits = []
    try:
        hits = _duckduckgo_html_search(f"umamusume gametora {query}", max_results=3)
    except Exception:
        hits = []

    res_data = {
        "query": query,
        "results": hits,
        "source": "gametora_search",
    }
    cache[key] = {"timestamp": now, "data": res_data}
    try:
        CACHE_PATH.write_text(json.dumps(cache, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return {"ok": True, "cached": False, "data": res_data}
