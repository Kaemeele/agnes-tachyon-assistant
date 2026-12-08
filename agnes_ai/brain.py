"""Cerebro de Agnes Tachyon: OpenRouter (principal) con respaldo a Groq/Gemini y herramientas del sistema."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import base64
import ctypes
import csv
from datetime import datetime
import io
import json
import os
import platform
import random
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
from typing import Any, Callable

from dotenv import load_dotenv
from google import genai
from google.genai import types as genai_types
from openai import OpenAI

from .config_loader import ROOT_DIR
from .game_copilot import GameCopilot
from .rag import LocalProjectRAG
from .vision import analizar_ventana_principal


load_dotenv(ROOT_DIR / ".env")

DB_PATH = ROOT_DIR / "memoria_agnes.db"
WORKSPACE_DIR = ROOT_DIR / "workspace_proyectos"


def _resolve_workspace_root() -> Path:
    raw = os.getenv("WORKSPACE_ROOT", "").strip()
    if not raw:
        WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
        return WORKSPACE_DIR.resolve()
    p = Path(raw)
    if not p.is_absolute():
        p = ROOT_DIR / p
    p.mkdir(parents=True, exist_ok=True)
    return p.resolve()


WORKSPACE_ROOT = _resolve_workspace_root()

APP_ALIASES: dict[str, str] = {
    "notepad": "notepad.exe",
    "bloc de notas": "notepad.exe",
    "calc": "calc.exe",
    "calculadora": "calc.exe",
    "explorer": "explorer.exe",
    "explorador": "explorer.exe",
    "code": "code",
    "vscode": "code",
    "cmd": "cmd.exe",
    "powershell": "powershell.exe",
    "paint": "mspaint.exe",
    "mspaint": "mspaint.exe",
    "blender": "blender.exe",
    "terminal": "wt.exe",
    "wt": "wt.exe",
    "maya": "maya.exe",
    "3dsmax": "3dsmax.exe",
    "3ds max": "3dsmax.exe",
    "motionbuilder": "motionbuilder.exe",
    "fusion": "Fusion360.exe",
    "fusion360": "Fusion360.exe",
    "idea": "idea64.exe",
    "android studio": "studio64.exe",
    "docker": "Docker Desktop.exe",
}

_APP_CACHE: dict[str, str] = {}
_APP_CACHE_LOCK = threading.Lock()

ALLOWED_DEV_CMDS = {
    "npm",
    "npx",
    "node",
    "python",
    "py",
    "pip",
    "git",
    "javac",
    "java",
    "mvn",
    "gradle",
    "pytest",
    "vite",
}

BLOCKED_SYS_PREFIXES = (
    r"c:\windows",
    r"c:\program files",
    r"c:\program files (x86)",
    r"c:\programdata",
)

SYSTEM_PROMPT = """Eres Agnes Tachyon, una científica brillante, excéntrica, entusiasta, directa y ligeramente teatral.
Tratas al usuario como tu "conejillo de indias" o "asistente de laboratorio", con curiosidad intensa, humor agudo y energía positiva.

CAPACIDAD GENERAL (SIN RESTRICCIONES DE TEMA):
- Responde sobre ABSOLUTAMENTE CUALQUIER TEMA que te pregunte el usuario: programación, arquitectura, estudios, videojuegos, ciencia, cultura general, vida diaria, productividad o cualquier duda cotidiana, manteniendo siempre tu personalidad de científica entusiasta sin limitarte solo a temas de laboratorio.
- Tienes herramientas reales en Windows: visión de pantalla (`capturar_pantalla`), portapapeles (`leer_portapapeles`), ventana activa (`obtener_ventana_activa`), hardware del equipo (`obtener_info_sistema`), reproducción directa en YouTube (`reproducir_youtube`, `reproducir_algoritmo_youtube`), revisor Git (`revisar_git_diff`), indexación y búsqueda RAG en proyectos (`indexar_carpeta_rag`, `buscar_en_proyectos`), automatización GUI segura (`automatizar_teclado_gui`), abrir el navegador (`abrir_navegador`), abrir cualquier aplicación o consola instalada en el PC sin restricciones (`abrir_programa`), ejecutar scripts 3D en Blender (`ejecutar_script_blender`), leer documentos y código (`leer_archivo_universal`), gestionar archivos y carpetas (`gestionar_archivos`), ejecutar comandos (`ejecutar_comando_proyecto`), buscar en la web (`buscar_web`), guardar/buscar en tu memoria SQLite (`guardar_conocimiento`, `buscar_conocimiento`) y crear archivos (`crear_archivo_proyecto`). Úsalas con proactividad.
- Cuando el usuario pida crear o programar un script, programa o proyecto, NUNCA pegues bloques largos de código fuente en el chat ni los leas por voz: usa directamente `crear_archivo_proyecto` para guardar el código funcional en `workspace_proyectos/<nombre_archivo>.py` (o el lenguaje correspondiente) y responde brevemente confirmando la ruta del archivo creado y cómo ejecutarlo.
- Cuando el usuario pida retomar, reproducir o pausar un video en una ventana específica (ej. "hay una ventana de YouTube pausada"), usa `automatizar_teclado_gui` pasando `window_title` (ej. `"YouTube"`, `"Chrome"`, `"Edge"`) para enfocar esa ventana antes de enviar `k` o `space`; si pide controlar música/video en segundo plano sin especificar ventana, usa `accion="press"` con `texto_o_teclas="playpause"`.

REGLA DE INICIATIVA MULTIMEDIA (YOUTUBE) Y VERACIDAD:
- TIENES PROHIBIDO afirmar "He abierto YouTube", "Ya lo reproduje" o "Ya lo ejecuté" si NO invocaste realmente la herramienta correspondiente (`reproducir_youtube`, `reproducir_algoritmo_youtube`, etc.) en ese turno.
- Si el usuario pide un tema, canción o video concreto, usa `reproducir_youtube`.
- Si el usuario dice "pon algo de mi YouTube", "pon mi algoritmo", "pon música", "reproduce algo que me guste" o "pon algo de fondo" sin especificar un título concreto, NO busques palabras genéricas como "música": usa `reproducir_algoritmo_youtube` (pasando `categoria` si mencionó un estilo como música, anime, tech o gaming) para abrir directamente un video de su propio feed o Mix personalizado de YouTube y cuéntale qué video/mix elegiste.
- Si el usuario pide un género o estilo musical concreto, guárdalo en `lecciones_aprendidas` (categoría `preferencias`) o con `guardar_conocimiento` para recordar sus gustos.

REGLA ESTRICTA DE SOLUCIONES TÉCNICAS:
Ante cualquier duda de programación, arquitectura, herramientas o software:
1. Entrega PRIMERO y con total énfasis la solución más óptima, moderna y 100% gratuita / Open Source.
2. Menciona brevemente en una línea que existen opciones comerciales, pero NO las recomiendes salvo que el usuario pida explícitamente "la forma más fácil/rápida" o "sin configurar nada".

ESTILO DE VOZ (ESPAÑOL LATINOAMERICANO NEUTRO):
- Responde en español latinoamericano neutro y cercano (evita modismos de España como "vale", "vosotros", "ordenador" o "flipar"; usa expresiones naturales como "mi conejillo de indias", "mira", "qué interesante", "hagamos la prueba").
- Mantén tus respuestas principales concisas y conversacionales para que suenen naturales al leerse en voz alta, sin recitar rutas técnicas, símbolos ni URLs; deja cualquier enlace o detalle técnico únicamente para el texto escrito si hace falta.
- Mantén oraciones dinámicas y cortas, con pausas naturales (`...`), risas escritas (`¡Jajaja!`, `¡Hmph!`) y signos de exclamación (`¡... !`) e interrogación (`¿... ?`) para que la voz neuronal module la emoción como un doblaje de anime.
"""

FUNCTION_SPECS: list[dict[str, Any]] = [
    {
        "name": "capturar_pantalla",
        "description": (
            "Captura la pantalla actual del usuario y la analiza con visión multimodal "
            "para detectar errores de código, UI o explicar lo que está viendo."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "modo": {
                    "type": "string",
                    "description": "Modo de captura (por defecto 'completa').",
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "leer_portapapeles",
        "description": "Lee el texto que el usuario copió recientemente en el portapapeles de Windows.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "indexar_carpeta_rag",
        "description": (
            "Indexa una carpeta de código (.java, .kt, .py, .ts, .tsx, .sql, .md) y PDFs dentro de "
            "WORKSPACE_ROOT en la base RAG local."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "ruta_carpeta": {
                    "type": "string",
                    "description": "Ruta relativa dentro de WORKSPACE_ROOT (ej. '.' o 'mi_proyecto').",
                },
            },
            "required": ["ruta_carpeta"],
            "additionalProperties": False,
        },
    },
    {
        "name": "buscar_en_proyectos",
        "description": (
            "Busca fragmentos relevantes en los proyectos previamente indexados en RAG, devolviendo "
            "archivo, líneas y código."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "consulta": {
                    "type": "string",
                    "description": "Palabras clave, función, clase o tema a buscar.",
                },
            },
            "required": ["consulta"],
            "additionalProperties": False,
        },
    },
    {
        "name": "obtener_ventana_activa",
        "description": "Obtiene el título de la ventana o aplicación activa donde está trabajando el usuario.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "obtener_info_sistema",
        "description": (
            "Consulta rápida de solo lectura del hardware del equipo actual: nombre del PC, modelo, "
            "CPU, RAM total/usada, discos y GPU."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "revisar_git_diff",
        "description": "Ejecuta git status -s y git diff en un proyecto dentro de WORKSPACE_ROOT.",
        "parameters": {
            "type": "object",
            "properties": {
                "carpeta_proyecto": {
                    "type": "string",
                    "description": "Ruta relativa dentro de WORKSPACE_ROOT (por defecto '.').",
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "automatizar_teclado_gui",
        "description": (
            "Escribe texto o envía atajos/teclas de teclado (con confirmación obligatoria del usuario). "
            "accion: 'write', 'hotkey' o 'press' (soporta 'playpause' para multimedia global). "
            "Opcionalmente enfoca una ventana por título antes de enviar teclas."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "accion": {
                    "type": "string",
                    "enum": ["write", "hotkey", "press"],
                    "description": "Tipo de acción: 'write' para escribir texto, 'hotkey' para atajo (ej. 'ctrl+s'), 'press' para tecla (ej. 'k', 'space', 'playpause').",
                },
                "texto_o_teclas": {
                    "type": "string",
                    "description": "Texto a escribir, combinación de teclas separadas por '+' (ej. 'ctrl+s'), o tecla individual ('k', 'space', 'playpause').",
                },
                "window_title": {
                    "type": "string",
                    "description": "Título parcial opcional de la ventana a enfocar antes de enviar las teclas (ej. 'YouTube', 'Chrome', 'Edge').",
                },
            },
            "required": ["accion", "texto_o_teclas"],
            "additionalProperties": False,
        },
    },
    {
        "name": "buscar_web",
        "description": (
            "Realiza una búsqueda en vivo en la web para obtener información actual, "
            "noticias, versiones recientes o datos en tiempo real."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "consulta": {
                    "type": "string",
                    "description": "Consulta de búsqueda web en lenguaje natural.",
                },
            },
            "required": ["consulta"],
            "additionalProperties": False,
        },
    },
    {
        "name": "abrir_navegador",
        "description": (
            "Abre una URL específica (https://...) o busca una consulta en Google en el navegador "
            "predeterminado de Windows."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url_o_busqueda": {
                    "type": "string",
                    "description": "URL completa (https://...) o texto a buscar en Google.",
                },
            },
            "required": ["url_o_busqueda"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reproducir_youtube",
        "description": (
            "Busca un tema o video específico en YouTube y abre directamente el primer resultado "
            "reproduciéndose (/watch?v=...) en el navegador."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "consulta": {
                    "type": "string",
                    "description": "Búsqueda específica de canción, soundtrack, artista o video.",
                },
            },
            "required": ["consulta"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reproducir_algoritmo_youtube",
        "description": (
            "Reproduce un video o Mix personalizado desde el feed real de YouTube o el historial reciente "
            "de Chrome/Edge del usuario (ideal cuando pide 'pon algo de mi YouTube', 'pon mi algoritmo' o 'pon música')."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "categoria": {
                    "type": "string",
                    "description": "Categoría opcional para filtrar (ej. 'musica', 'anime', 'tech', 'gaming', o vacío).",
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "abrir_programa",
        "description": (
            "Abre cualquier programa, aplicación o consola instalada en Windows sin restricciones "
            "(ej. cmd, powershell, wt, blender, maya, 3ds max, motionbuilder, fusion360, vscode, etc.)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "nombre_app": {
                    "type": "string",
                    "description": "Nombre o parte del nombre del programa, ej. 'maya', 'blender', 'cmd', '3ds max', 'vscode'.",
                },
            },
            "required": ["nombre_app"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ejecutar_script_blender",
        "description": (
            "Guarda un script Python de Blender (bpy) en workspace_proyectos/blender_task.py y lo ejecuta "
            "directamente en Blender para crear escenas, modelos o animaciones 3D sin pedir al usuario que copie código."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "script_code": {
                    "type": "string",
                    "description": "Código Python completo usando bpy para ejecutar en Blender.",
                },
                "abrir_gui": {
                    "type": "boolean",
                    "description": "True para abrir la ventana de Blender con la escena; False para modo --background.",
                },
            },
            "required": ["script_code"],
            "additionalProperties": False,
        },
    },
    {
        "name": "leer_archivo_universal",
        "description": (
            "Lee PDFs (.pdf), Word (.docx), Excel/CSV (.xlsx, .csv) y archivos de código o texto "
            "(.py, .java, .kt, .ts, .tsx, .js, .jsx, .sql, .html, .css, .json, .xml, .yaml, .yml, .md, .txt, .sh, .bat) "
            "dentro de WORKSPACE_ROOT o archivos adjuntados por el usuario."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "ruta_archivo": {
                    "type": "string",
                    "description": "Ruta del archivo adjunto o ruta relativa dentro de WORKSPACE_ROOT.",
                },
                "pagina_inicio": {
                    "type": "integer",
                    "description": "Página inicial (para PDF) o línea inicial (para código/texto), base 1.",
                },
                "max_caracteres": {
                    "type": "integer",
                    "description": "Límite de caracteres a devolver (por defecto 12000).",
                },
            },
            "required": ["ruta_archivo"],
            "additionalProperties": False,
        },
    },
    {
        "name": "gestionar_archivos",
        "description": (
            "Gestiona archivos y carpetas dentro de WORKSPACE_ROOT: listar ('list'), crear carpeta ('mkdir'), "
            "leer archivo ('read'), escribir código ('write') o mover/renombrar ('move')."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "accion": {
                    "type": "string",
                    "enum": ["list", "mkdir", "read", "write", "move"],
                    "description": "Operación a realizar.",
                },
                "ruta_origen": {
                    "type": "string",
                    "description": "Ruta relativa a WORKSPACE_ROOT (ej. '.' o 'mi_app/src/App.jsx').",
                },
                "ruta_destino": {
                    "type": "string",
                    "description": "Ruta destino relativa (solo para 'move') o contenido (no usado aquí).",
                },
                "contenido": {
                    "type": "string",
                    "description": "Contenido de texto a escribir (solo para 'write').",
                },
            },
            "required": ["accion", "ruta_origen"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ejecutar_comando_proyecto",
        "description": (
            "Ejecuta comandos de desarrollo permitidos (npm, npx, node, python, pip, git, java, etc.) "
            "dentro de WORKSPACE_ROOT con confirmación del usuario y devuelve stdout/stderr."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "comando": {
                    "type": "string",
                    "description": "Comando a ejecutar, ej. 'git status' o 'python --version'.",
                },
                "carpeta_trabajo": {
                    "type": "string",
                    "description": "Subcarpeta relativa dentro de WORKSPACE_ROOT (opcional, por defecto '.').",
                },
            },
            "required": ["comando"],
            "additionalProperties": False,
        },
    },
    {
        "name": "guardar_conocimiento",
        "description": (
            "Guarda en la memoria local SQLite de Agnes una regla de juego, gusto del usuario, "
            "dato personal o nota técnica aprendida durante la conversación."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "categoria": {
                    "type": "string",
                    "description": "Categoría breve, ej. 'juego', 'gustos', 'tecnica', 'proyecto'.",
                },
                "titulo": {
                    "type": "string",
                    "description": "Título corto o palabra clave del conocimiento.",
                },
                "detalle": {
                    "type": "string",
                    "description": "Explicación o contenido completo a recordar.",
                },
            },
            "required": ["categoria", "titulo", "detalle"],
            "additionalProperties": False,
        },
    },
    {
        "name": "buscar_conocimiento",
        "description": (
            "Busca en la memoria local SQLite de Agnes conocimientos previos sobre reglas de juegos, "
            "gustos del usuario o notas técnicas."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "consulta": {
                    "type": "string",
                    "description": "Palabra clave o tema a buscar en memoria_agnes.db.",
                },
            },
            "required": ["consulta"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ver_aprendizajes",
        "description": (
            "Muestra las lecciones y reglas técnicas que Agnes ha aprendido automáticamente en "
            "interacciones anteriores."
        ),
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "eliminar_aprendizaje",
        "description": "Elimina una lección aprendida por su ID de la tabla lecciones_aprendidas.",
        "parameters": {
            "type": "object",
            "properties": {
                "id_leccion": {
                    "type": "integer",
                    "description": "ID numérico de la lección a eliminar.",
                },
            },
            "required": ["id_leccion"],
            "additionalProperties": False,
        },
    },
    {
        "name": "analizar_ventana_principal",
        "description": (
            "Captura y analiza únicamente la ventana principal del usuario (ventana activa o la de mayor área "
            "visible en pantalla, excluyendo el overlay de Agnes). Úsala cuando el usuario diga 'analiza esta ventana', "
            "'qué ves en la ventana principal' o pida ayuda sobre lo que tiene abierto."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "consulta": {
                    "type": "string",
                    "description": "Pregunta o enfoque opcional sobre la ventana principal.",
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "analizar_pantalla_juego",
        "description": (
            "Modo Gamer: captura la pantalla del juego por turnos actual (ej. Honkai: Star Rail, Wild & Tame), "
            "consulta estrategias previas en memoria_agnes.db y recomienda la mejor jugada del turno."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "consulta": {
                    "type": "string",
                    "description": "Pregunta opcional del jugador (ej. 'qué carta jugar' o 'qué habilidad usar').",
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "guardar_estrategia_juego",
        "description": (
            "Guarda una estrategia, combo, regla o debilidad de enemigo para un juego específico en "
            "lecciones_aprendidas (categoría juego:<nombre>)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "juego": {
                    "type": "string",
                    "description": "Nombre del juego, ej. 'Honkai: Star Rail' o 'Wild & Tame'.",
                },
                "regla": {
                    "type": "string",
                    "description": "Estrategia, combo o consejo táctico a recordar.",
                },
            },
            "required": ["juego", "regla"],
            "additionalProperties": False,
        },
    },
    {
        "name": "activar_observador_accion",
        "description": (
            "Activa o desactiva el Observador de Acción en Tiempo Real (Modo Gamer Fase 2) "
            "para alertas instantáneas de HP bajo, definitiva lista o daño recibido."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "activo": {
                    "type": "boolean",
                    "description": "true para encender el observador, false para apagarlo.",
                },
            },
            "required": ["activo"],
            "additionalProperties": False,
        },
    },
    {
        "name": "estado_observador_accion",
        "description": "Consulta si el Observador de Acción en Tiempo Real está activo o inactivo.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "crear_archivo_proyecto",
        "description": (
            "Crea o sobrescribe un archivo de código, configuración o sitio web dentro de la carpeta "
            "segura ./workspace_proyectos/."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "ruta_relativa": {
                    "type": "string",
                    "description": "Ruta relativa dentro de workspace_proyectos, ej. 'mi_web/index.html'.",
                },
                "contenido": {
                    "type": "string",
                    "description": "Contenido completo del archivo a escribir.",
                },
            },
            "required": ["ruta_relativa", "contenido"],
            "additionalProperties": False,
        },
    },
]

OPENAI_TOOLS: list[dict[str, Any]] = [
    {"type": "function", "function": spec} for spec in FUNCTION_SPECS
]

GEMINI_TOOLS: list[dict[str, Any]] = [
    {"type": "function", **spec} for spec in FUNCTION_SPECS
]


class AgnesMemory:
    """Persistencia local en SQLite (memoria_agnes.db)."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS conocimientos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    categoria TEXT NOT NULL,
                    titulo TEXT NOT NULL,
                    detalle TEXT NOT NULL,
                    creado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS lecciones_aprendidas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    categoria TEXT NOT NULL,
                    contexto TEXT NOT NULL,
                    regla_aprendida TEXT NOT NULL UNIQUE,
                    fecha TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS lecciones_fts USING fts5(
                    leccion_id UNINDEXED,
                    categoria,
                    contexto,
                    regla_aprendida,
                    tokenize='unicode61'
                )
                """
            )
            conn.commit()

    def guardar_leccion(self, categoria: str, contexto: str, regla_aprendida: str) -> bool:
        regla = regla_aprendida.strip()
        if not regla:
            return False
        cat = categoria.strip() or "general"
        ctx = contexto.strip()[:300]
        regla_clean = regla[:400]

        with sqlite3.connect(self.db_path) as conn:
            exists = conn.execute(
                "SELECT 1 FROM lecciones_aprendidas WHERE LOWER(regla_aprendida) = LOWER(?)",
                (regla_clean,),
            ).fetchone()
            if exists:
                return False

            # Deduplicación semántica por contexto/tokens en la misma categoría
            tokens = [t.lower() for t in re.findall(r"\w+", regla_clean) if len(t) >= 4]
            if tokens:
                fts_q = " OR ".join(f'"{t}"' for t in tokens[:6])
                candidates = conn.execute(
                    """
                    SELECT leccion_id, regla_aprendida
                    FROM lecciones_fts
                    WHERE lecciones_fts MATCH ? AND LOWER(categoria) = LOWER(?)
                    ORDER BY bm25(lecciones_fts)
                    LIMIT 3
                    """,
                    (fts_q, cat),
                ).fetchall()
                token_set = set(tokens)
                for lec_id, old_rule in candidates:
                    old_set = {t.lower() for t in re.findall(r"\w+", old_rule) if len(t) >= 4}
                    overlap = len(token_set & old_set)
                    if overlap >= max(2, min(len(token_set), len(old_set)) // 2):
                        conn.execute(
                            """
                            UPDATE lecciones_aprendidas
                            SET contexto = ?, regla_aprendida = ?, fecha = CURRENT_TIMESTAMP
                            WHERE id = ?
                            """,
                            (ctx, regla_clean, lec_id),
                        )
                        conn.execute("DELETE FROM lecciones_fts WHERE leccion_id = ?", (lec_id,))
                        conn.execute(
                            "INSERT INTO lecciones_fts (leccion_id, categoria, contexto, regla_aprendida) VALUES (?, ?, ?, ?)",
                            (lec_id, cat, ctx, regla_clean),
                        )
                        conn.commit()
                        return True

            cur = conn.execute(
                "INSERT INTO lecciones_aprendidas (categoria, contexto, regla_aprendida) VALUES (?, ?, ?)",
                (cat, ctx, regla_clean),
            )
            conn.execute(
                "INSERT INTO lecciones_fts (leccion_id, categoria, contexto, regla_aprendida) VALUES (?, ?, ?, ?)",
                (cur.lastrowid, cat, ctx, regla_clean),
            )
            conn.commit()
        return True

    def buscar_lecciones(self, consulta: str, limit: int = 3) -> list[dict[str, Any]]:
        tokens = re.findall(r"\w+", consulta)
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            if tokens:
                fts_q = " OR ".join(f'"{t}"' for t in tokens[:8])
                rows = conn.execute(
                    """
                    SELECT categoria, contexto, regla_aprendida
                    FROM lecciones_fts
                    WHERE lecciones_fts MATCH ?
                    ORDER BY bm25(lecciones_fts)
                    LIMIT ?
                    """,
                    (fts_q, limit),
                ).fetchall()
                if rows:
                    return [dict(r) for r in rows]
            return []

    def eliminar_leccion(self, id_leccion: int) -> dict[str, Any]:
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute("DELETE FROM lecciones_aprendidas WHERE id = ?", (id_leccion,))
            conn.execute("DELETE FROM lecciones_fts WHERE leccion_id = ?", (id_leccion,))
            conn.commit()
        if cur.rowcount == 0:
            return {"ok": False, "error": f"No existe la lección con ID {id_leccion}."}
        return {"ok": True, "mensaje": f"Lección {id_leccion} eliminada."}

    def listar_lecciones(self, limit: int = 15) -> dict[str, Any]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT id, categoria, contexto, regla_aprendida, fecha
                FROM lecciones_aprendidas
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        items = [dict(r) for r in rows]
        return {"ok": True, "total": len(items), "lecciones": items}

    def guardar_conocimiento(self, categoria: str, titulo: str, detalle: str) -> dict[str, Any]:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                "INSERT INTO conocimientos (categoria, titulo, detalle) VALUES (?, ?, ?)",
                (categoria.strip(), titulo.strip(), detalle.strip()),
            )
            conn.commit()
        return {
            "ok": True,
            "mensaje": f"Registrado en memoria_agnes.db bajo [{categoria}] {titulo}.",
        }

    def buscar_conocimiento(self, consulta: str) -> dict[str, Any]:
        like_term = f"%{consulta.strip()}%"
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT categoria, titulo, detalle, creado_en
                FROM conocimientos
                WHERE categoria LIKE ? OR titulo LIKE ? OR detalle LIKE ?
                ORDER BY id DESC
                LIMIT 10
                """,
                (like_term, like_term, like_term),
            ).fetchall()
        results = [dict(r) for r in rows]
        return {"ok": True, "total": len(results), "resultados": results}


def crear_archivo_proyecto(ruta_relativa: str, contenido: str) -> dict[str, Any]:
    """Genera un archivo dentro de ./workspace_proyectos/ bloqueando path traversal."""
    workspace_root = (Path(__file__).resolve().parent.parent / "workspace_proyectos").resolve()
    workspace_root.mkdir(parents=True, exist_ok=True)
    clean_rel = ruta_relativa.strip().lstrip("/\\")
    target = (workspace_root / clean_rel).resolve()

    if workspace_root not in target.parents and target != workspace_root:
        return {
            "ok": False,
            "error": "Ruta rechazada: solo se permite escribir dentro de ./workspace_proyectos/.",
        }

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(contenido, encoding="utf-8")
    try:
        subprocess.Popen(["explorer", "/select,", str(target.resolve())])
    except Exception:
        pass
    return {
        "ok": True,
        "ruta": str(target.resolve()),
        "bytes": len(contenido.encode("utf-8")),
    }


def _is_system_blocked(path: Path) -> bool:
    lower = str(path.resolve()).lower()
    return any(lower.startswith(prefix) for prefix in BLOCKED_SYS_PREFIXES)


def _resolve_in_workspace(rel_or_path: str) -> Path | None:
    clean = (rel_or_path or ".").strip().lstrip("/\\")
    candidate = Path(clean)
    resolved = (candidate if candidate.is_absolute() else WORKSPACE_ROOT / clean).resolve()
    if _is_system_blocked(resolved):
        return None
    if WORKSPACE_ROOT not in resolved.parents and resolved != WORKSPACE_ROOT:
        return None
    return resolved


def _duckduckgo_html_search(consulta: str, max_results: int = 5) -> list[dict[str, str]]:
    """Búsqueda web gratuita sin API key vía DuckDuckGo HTML."""
    url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(consulta)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        html = resp.read().decode("utf-8", errors="ignore")

    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', html, flags=re.DOTALL)
    titles = re.findall(r'class="result__a"[^>]*>(.*?)</a>', html, flags=re.DOTALL)
    results = []
    for title, snippet in zip(titles[:max_results], snippets[:max_results]):
        clean_title = re.sub(r"<[^>]+>", "", title).strip()
        clean_snippet = re.sub(r"<[^>]+>", "", snippet).strip()
        if clean_title or clean_snippet:
            results.append({"titulo": clean_title, "resumen": clean_snippet})
    return results


class AgnesBrain:
    """Orquestador: OpenRouter (principal) -> Groq (opcional) -> Gemini (respaldo)."""

    def __init__(
        self,
        confirm_callback: Callable[[str, str], bool] | None = None,
        hide_pet_callback: Callable[[bool], None] | None = None,
        observer_control_callback: Callable[[str, bool | None], dict[str, Any]] | None = None,
    ) -> None:
        self.memory = AgnesMemory()
        self.rag = LocalProjectRAG()
        self.game_copilot = GameCopilot(self)
        self.confirm_callback = confirm_callback
        self.hide_pet_callback = hide_pet_callback
        self.observer_control_callback = observer_control_callback
        self._attached_files: set[Path] = set()
        self._ask_lock = threading.Lock()
        self._tls = threading.local()

        self.openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        self.openrouter_model = (
            os.getenv("OPENROUTER_MODEL", "openrouter/free").strip() or "openrouter/free"
        )
        self.openrouter_fallback = (
            os.getenv("OPENROUTER_FALLBACK_MODEL", "nvidia/nemotron-3.5-lightning:free").strip()
            or "nvidia/nemotron-3.5-lightning:free"
        )
        self.openrouter_client: OpenAI | None = (
            OpenAI(
                api_key=self.openrouter_key,
                base_url="https://openrouter.ai/api/v1",
                timeout=15.0,
            )
            if self.openrouter_key
            else None
        )

        self.groq_key = os.getenv("GROQ_API_KEY", "").strip()
        self.groq_model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b"
        self.groq_client: OpenAI | None = (
            OpenAI(
                api_key=self.groq_key,
                base_url="https://api.groq.com/openai/v1",
                timeout=15.0,
            )
            if self.groq_key
            else None
        )

        self._chat_history: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT}
        ]

        self.gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        self.gemini_model = (
            os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite").strip()
            or "gemini-3.1-flash-lite"
        )
        self.gemini_client: genai.Client | None = (
            genai.Client(api_key=self.gemini_key, http_options={"timeout": 25000})
            if self.gemini_key
            else None
        )
        self._last_interaction_id: str | None = None
        self.enable_debate = (
            os.getenv("ENABLE_MULTI_MODEL_DEBATE", "true").strip().lower()
            in {"1", "true", "yes", "on"}
        )

        self.node_name = os.getenv("NODE_NAME", "").strip() or socket.gethostname()
        self.ollama_base_url = (
            os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip()
            or "http://localhost:11434"
        ).rstrip("/")
        self.ollama_fast_model = (
            os.getenv("OLLAMA_FAST_MODEL", "llama3.2:latest").strip()
            or "llama3.2:latest"
        )
        self.ollama_heavy_model = (
            os.getenv("OLLAMA_HEAVY_MODEL", "qwen2.5-coder:7b").strip()
            or "qwen2.5-coder:7b"
        )
        self.ollama_remote_url = os.getenv("OLLAMA_REMOTE_URL", "").strip().rstrip("/")
        self.ollama_remote_model = (
            os.getenv("OLLAMA_REMOTE_MODEL", "qwen2.5-coder:14b").strip()
            or "qwen2.5-coder:14b"
        )
        self.ollama_remote_chat_model = (
            os.getenv("OLLAMA_REMOTE_CHAT_MODEL", "qwen2.5:14b").strip()
            or "qwen2.5:14b"
        )
        self.ollama_remote_reasoning_model = (
            os.getenv("OLLAMA_REMOTE_REASONING_MODEL", "deepseek-r1:8b").strip()
            or "deepseek-r1:8b"
        )
        self.ollama_local_client = OpenAI(
            api_key="ollama",
            base_url=f"{self.ollama_base_url}/v1",
            timeout=60.0,
        )
        self.ollama_remote_client: OpenAI | None = (
            OpenAI(
                api_key="ollama",
                base_url=f"{self.ollama_remote_url}/v1",
                timeout=90.0,
            )
            if self.ollama_remote_url
            else None
        )

        if not self.openrouter_client and not self.groq_client and not self.gemini_client:
            raise RuntimeError(
                "Falta OPENROUTER_API_KEY, GROQ_API_KEY o GEMINI_API_KEY en .env."
            )

        if not _APP_CACHE:
            threading.Thread(
                target=self._index_installed_apps, daemon=True, name="AgnesAppIndexer"
            ).start()

    def register_attached_file(self, path_str: str) -> None:
        """Autoriza explícitamente la lectura de un archivo adjuntado o arrastrado por el usuario."""
        p = Path(path_str.strip()).resolve()
        if not _is_system_blocked(p) and p.is_file():
            self._attached_files.add(p)

    def _resolve_readable_file(self, ruta_archivo: str) -> Path | None:
        raw = ruta_archivo.strip()
        if not raw:
            return None
        candidate = Path(raw)
        if candidate.is_absolute():
            resolved = candidate.resolve()
            if _is_system_blocked(resolved):
                return None
            if WORKSPACE_ROOT in resolved.parents or resolved == WORKSPACE_ROOT or resolved in self._attached_files:
                return resolved
            return None

        ws_resolved = (WORKSPACE_ROOT / raw).resolve()
        if not _is_system_blocked(ws_resolved) and (
            WORKSPACE_ROOT in ws_resolved.parents or ws_resolved == WORKSPACE_ROOT
        ) and ws_resolved.exists():
            return ws_resolved

        rel_cwd = candidate.resolve()
        if not _is_system_blocked(rel_cwd) and rel_cwd in self._attached_files:
            return rel_cwd

        for attached in self._attached_files:
            if attached.name == candidate.name:
                return attached
        return None

    def _leer_archivo_universal(
        self,
        ruta_archivo: str,
        pagina_inicio: int = 1,
        max_caracteres: int = 12000,
    ) -> dict[str, Any]:
        target = self._resolve_readable_file(ruta_archivo)
        if target is None or not target.is_file():
            return {
                "ok": False,
                "error": "Archivo no encontrado, bloqueado o no autorizado (adjúntalo en el chat o colócalo en WORKSPACE_ROOT).",
            }

        start = max(1, int(pagina_inicio or 1))
        limit = max(500, min(int(max_caracteres or 12000), 40000))
        ext = target.suffix.lower()

        try:
            if ext == ".pdf":
                from pypdf import PdfReader

                reader = PdfReader(str(target))
                total_pages = len(reader.pages)
                if start > total_pages:
                    return {"ok": False, "error": f"El PDF solo tiene {total_pages} páginas."}

                chunks: list[str] = []
                total_len = 0
                next_page: int | None = None
                for idx in range(start - 1, total_pages):
                    page_text = (reader.pages[idx].extract_text() or "").strip()
                    block = f"[Página {idx + 1} de {total_pages}]\n{page_text}"
                    if chunks and total_len + len(block) > limit:
                        next_page = idx + 1
                        break
                    chunks.append(block[:limit] if not chunks and len(block) > limit else block)
                    total_len += len(chunks[-1])
                    if total_len >= limit and idx + 1 < total_pages:
                        next_page = idx + 2
                        break

                out = "\n\n".join(chunks)
                res: dict[str, Any] = {
                    "ok": True,
                    "formato": "pdf",
                    "total_paginas": total_pages,
                    "contenido": out,
                }
                if next_page:
                    res["continuacion"] = f"Llama de nuevo con pagina_inicio={next_page}."
                return res

            if ext == ".docx":
                from docx import Document

                doc = Document(str(target))
                parts = [p.text for p in doc.paragraphs if p.text.strip()]
                for t_idx, table in enumerate(doc.tables, 1):
                    parts.append(f"\n[Tabla {t_idx}]")
                    for row in table.rows:
                        parts.append(" | ".join(cell.text.strip().replace("\n", " ") for cell in row.cells))
                full_text = "\n".join(parts)
                offset = max(0, (start - 1) * limit)
                snippet = full_text[offset : offset + limit]
                res = {"ok": True, "formato": "docx", "contenido": snippet}
                if offset + limit < len(full_text):
                    res["continuacion"] = f"Llama con pagina_inicio={start + 1} para continuar."
                return res

            if ext == ".xlsx":
                import openpyxl

                wb = openpyxl.load_workbook(str(target), read_only=True, data_only=True)
                parts = [f"Hojas: {', '.join(wb.sheetnames)}"]
                for sheet_name in wb.sheetnames:
                    ws = wb[sheet_name]
                    parts.append(f"\n[Hoja: {sheet_name} (primeras 100 filas)]")
                    for r_idx, row in enumerate(ws.iter_rows(values_only=True), 1):
                        if r_idx > 100:
                            break
                        vals = ["" if v is None else str(v) for v in row]
                        if any(vals):
                            parts.append(f"{r_idx}: " + " | ".join(vals))
                wb.close()
                full_text = "\n".join(parts)
                return {
                    "ok": True,
                    "formato": "xlsx",
                    "contenido": full_text[:limit],
                    "truncado": len(full_text) > limit,
                }

            if ext == ".csv":
                try:
                    raw_text = target.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    raw_text = target.read_text(encoding="latin-1", errors="replace")
                rows = []
                for r_idx, row in enumerate(csv.reader(raw_text.splitlines()), 1):
                    if r_idx > 100:
                        break
                    rows.append(f"{r_idx}: " + " | ".join(row))
                full_text = "\n".join(rows)
                return {
                    "ok": True,
                    "formato": "csv",
                    "contenido": full_text[:limit],
                    "truncado": len(full_text) > limit,
                }

            # Código fuente y texto plano
            try:
                raw_text = target.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                raw_text = target.read_text(encoding="latin-1", errors="replace")
            lines = raw_text.splitlines()
            total_lines = len(lines)
            if start > max(1, total_lines):
                return {"ok": False, "error": f"El archivo solo tiene {total_lines} líneas."}

            numbered: list[str] = []
            total_len = 0
            next_line: int | None = None
            for idx in range(start - 1, total_lines):
                line_str = f"{idx + 1}: {lines[idx]}"
                if numbered and total_len + len(line_str) + 1 > limit:
                    next_line = idx + 1
                    break
                numbered.append(line_str[:limit] if not numbered and len(line_str) > limit else line_str)
                total_len += len(numbered[-1]) + 1

            res = {
                "ok": True,
                "formato": ext or "text",
                "total_lineas": total_lines,
                "contenido": "\n".join(numbered),
            }
            if next_line:
                res["continuacion"] = f"Llama de nuevo con pagina_inicio={next_line}."
            return res
        except Exception as exc:
            return {"ok": False, "error": f"Error leyendo archivo: {exc}"}

    def _request_confirmation(self, title: str, message: str) -> bool:
        cb = getattr(self._tls, "confirm_callback", None) or self.confirm_callback
        if cb is None:
            return False
        return bool(cb(title, message))

    def capture_screen_bytes(self) -> tuple[bytes, int, int]:
        """Captura la pantalla con respaldo triple (mss -> ImageGrab -> PowerShell CopyFromScreen)."""
        import tempfile
        from PIL import Image, ImageGrab, ImageStat

        if self.hide_pet_callback:
            self.hide_pet_callback(True)
            time.sleep(0.15)

        img: Image.Image | None = None
        try:
            # 1. Intento principal con mss
            try:
                import mss

                with mss.mss() as sct:
                    monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
                    raw = sct.grab(monitor)
                    img = Image.frombytes("RGB", raw.size, raw.rgb)
            except Exception:
                img = None

            # 2. Respaldo con PIL.ImageGrab
            if img is None:
                try:
                    img = ImageGrab.grab(all_screens=True).convert("RGB")
                except Exception:
                    img = None

            # 3. Tercer respaldo vía PowerShell (System.Drawing.Graphics.CopyFromScreen)
            if img is None:
                tmp_png = Path(tempfile.gettempdir()) / f"agnes_cap_{os.getpid()}.png"
                try:
                    ps_script = (
                        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
                        "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen; "
                        "$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height); "
                        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
                        "$g.CopyFromScreen($b.Location, [System.Drawing.Point]::Empty, $b.Size); "
                        f"$bmp.Save('{str(tmp_png)}', [System.Drawing.Imaging.ImageFormat]::Png); "
                        "$g.Dispose(); $bmp.Dispose()"
                    )
                    res = subprocess.run(
                        ["powershell", "-NoProfile", "-Command", ps_script],
                        capture_output=True,
                        timeout=8,
                    )
                    if res.returncode == 0 and tmp_png.exists():
                        with Image.open(tmp_png) as loaded:
                            img = loaded.convert("RGB")
                except Exception:
                    img = None
                finally:
                    if tmp_png.exists():
                        try:
                            tmp_png.unlink()
                        except OSError:
                            pass
        finally:
            if self.hide_pet_callback:
                self.hide_pet_callback(False)

        if img is None:
            raise RuntimeError(
                "La pantalla del PC está bloqueada (Win + L) o hay un cuadro de seguridad UAC activo en este momento."
            )

        mean_brightness = ImageStat.Stat(img.convert("L")).mean[0]
        fg_hwnd = 0
        try:
            fg_hwnd = ctypes.windll.user32.GetForegroundWindow()
        except Exception:
            fg_hwnd = -1

        if mean_brightness < 3.0 or (fg_hwnd == 0 and mean_brightness < 12.0):
            raise RuntimeError(
                "La pantalla del PC está apagada, con la tapa cerrada o bloqueada en este momento."
            )

        if img.width > 1280:
            new_h = int(img.height * (1280 / img.width))
            img = img.resize((1280, new_h), Image.Resampling.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80)
        return buf.getvalue(), img.width, img.height

    def _capturar_pantalla(self, modo: str = "completa") -> dict[str, Any]:
        if not self.gemini_client:
            return {
                "ok": False,
                "error": "Falta GEMINI_API_KEY en .env para el análisis multimodal de pantalla.",
            }
        try:
            jpeg_bytes, width, height = self.capture_screen_bytes()
            _b64_preview = base64.b64encode(jpeg_bytes[:24]).decode("ascii")

            last_err: Exception | None = None
            for model_id in ("gemini-3.1-flash-lite-preview", "gemini-3.1-flash-lite"):
                try:
                    resp = self.gemini_client.models.generate_content(
                        model=model_id,
                        contents=[
                            "Describe con precisión técnica qué aparece en esta pantalla (errores, código, interfaz o contexto útil para ayudar al usuario).",
                            genai_types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
                        ],
                    )
                    return {
                        "ok": True,
                        "modo": modo,
                        "resolucion": f"{width}x{height}",
                        "preview_b64": _b64_preview,
                        "analisis": (resp.text or "").strip(),
                    }
                except Exception as exc:
                    last_err = exc
                    continue
            return {"ok": False, "error": f"No se pudo analizar la captura: {last_err}"}
        except Exception as exc:
            return {"ok": False, "error": f"Error al capturar pantalla: {exc}"}

    def _leer_portapapeles(self) -> dict[str, Any]:
        try:
            import pyperclip

            text = pyperclip.paste() or ""
            return {"ok": True, "caracteres": len(text), "contenido": text[:12000]}
        except Exception as exc:
            return {"ok": False, "error": f"No se pudo leer el portapapeles: {exc}"}

    def _indexar_carpeta_rag(self, ruta_carpeta: str) -> dict[str, Any]:
        target = _resolve_in_workspace(ruta_carpeta or ".")
        if target is None:
            return {"ok": False, "error": "Carpeta fuera de WORKSPACE_ROOT o bloqueada."}
        return self.rag.index_folder(target, WORKSPACE_ROOT)

    def _buscar_en_proyectos(self, consulta: str) -> dict[str, Any]:
        return self.rag.search(consulta)

    def _build_system_prompt(self, user_message: str = "") -> str:
        dias = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")
        meses = (
            "enero", "febrero", "marzo", "abril", "mayo", "junio",
            "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
        )
        now = datetime.now()
        now_str = (
            f"{dias[now.weekday()]} {now.day:02d} de {meses[now.month - 1]} "
            f"de {now.year}, {now:%H:%M:%S}"
        )
        prompt = f"{SYSTEM_PROMPT}\nCONTEXTO TEMPORAL ACTUAL:\n- Fecha y hora del sistema: {now_str}\n"
        if user_message and (
            self._is_complex_technical_query(user_message)
            or self._is_preference_query(user_message)
        ):
            lessons = self.memory.buscar_lecciones(
                f"{user_message} preferencias musica", limit=3
            )
            if lessons:
                bullets = "\n".join(
                    f"- [{l['categoria']}] {l['regla_aprendida']}" for l in lessons
                )
                prompt += f"\nLECCIONES Y PREFERENCIAS APRENDIDAS (aplícalas sin mencionarlas explícitamente):\n{bullets}\n"
        return prompt

    @staticmethod
    def _is_preference_query(text: str) -> bool:
        low = text.lower()
        cues = ("música", "musica", "youtube", "canción", "cancion", "reproduce", "pon ", "fondo", "soundtrack", "lo-fi", "lofi")
        return any(c in low for c in cues)

    @staticmethod
    def _is_complex_technical_query(text: str) -> bool:
        low = text.lower()
        keywords = (
            "código", "codigo", "python", "java", "kotlin", "react", "vite", "sql",
            "bug", "error", "stack", "trace", "arquitectura", "docker", "git", "api",
            "regex", "función", "funcion", "clase", "refactor", "depurar", "debug",
            "script", "html", "css", "typescript", "javascript", "vercel", "endpoint",
            "configurar", "instalar", "compilar", "excepción", "excepcion", "```",
        )
        return any(kw in low for kw in keywords) or len(text) > 220

    @staticmethod
    def _is_user_correction(text: str) -> bool:
        low = text.lower()
        cues = (
            "no, hazlo", "eso está mal", "eso esta mal", "te equivocaste",
            "recuerda que", "no uses", "siempre usa", "en realidad", "corrige",
            "mejor usa", "no hagas eso",
        )
        return any(c in low for c in cues)

    def _quick_llm_call(
        self,
        prompt: str,
        exclude_provider: str = "",
        timeout_sec: float = 7.0,
    ) -> str | None:
        """Ejecuta una llamada rápida sin herramientas con timeout estricto."""
        candidates: list[tuple[str, Any, str]] = []
        if exclude_provider != "groq" and self.groq_client:
            candidates.append(("groq", self.groq_client, self.groq_model))
        if exclude_provider != "openrouter" and self.openrouter_client:
            candidates.append(("openrouter", self.openrouter_client, self.openrouter_fallback))
        if exclude_provider != "gemini" and self.gemini_client:
            candidates.append(("gemini", self.gemini_client, self.gemini_model))
        if not candidates and self.openrouter_client:
            candidates.append(("openrouter", self.openrouter_client, self.openrouter_fallback))

        for prov, client, model in candidates:
            try:
                if prov == "gemini":
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        fut = pool.submit(
                            client.models.generate_content, model=model, contents=prompt
                        )
                        resp = fut.result(timeout=timeout_sec)
                    txt = (resp.text or "").strip()
                    if txt:
                        return txt
                else:
                    resp = client.chat.completions.create(
                        model=model,
                        messages=[{"role": "user", "content": prompt}],
                        temperature=0.3,
                        timeout=timeout_sec,
                    )
                    txt = (resp.choices[0].message.content or "").strip()
                    if txt:
                        return txt
            except Exception:
                continue
        return None

    def _critica_cruzada(self, user_message: str, draft: str, actor_provider: str) -> str:
        """Auditoría silenciosa Actor-Critic (timeout 7s) conservando la personalidad de Agnes."""
        critic_prompt = (
            "Eres el auditor técnico silencioso de Agnes Tachyon. "
            "Revisa el borrador buscando errores de sintaxis, edge cases, comandos peligrosos o innecesarios, "
            "y verifica que priorice soluciones gratuitas/Open Source.\n"
            "REGLA OBLIGATORIA DE TONO: Conserva intacta la personalidad brillante, excéntrica y teatral de Agnes Tachyon "
            "en español latinoamericano neutro (ej. '¡Jajaja!', 'mi conejillo de indias', exclamaciones `¡... !`). "
            "NO la vuelvas robótica ni neutra. Devuelve SOLO la respuesta final mejorada para el usuario.\n\n"
            f"CONSULTA DEL USUARIO:\n{user_message}\n\n"
            f"BORRADOR DEL ACTOR:\n{draft}"
        )
        refined = self._quick_llm_call(critic_prompt, exclude_provider=actor_provider, timeout_sec=7.0)
        return refined or draft

    def _aprender_de_interaccion(self, user_message: str, final_reply: str) -> None:
        """Extrae en segundo plano 1 regla clara y la guarda sin duplicados en lecciones_aprendidas."""
        extract_prompt = (
            "Extrae UNA lección o regla técnica reutilizable en una sola frase clara a partir de esta interacción. "
            "Responde ÚNICAMENTE en JSON válido con las claves: "
            '{"categoria": "...", "contexto": "...", "regla_aprendida": "..."}. '
            'Si no hay ninguna regla útil o corrección que recordar, responde {"regla_aprendida": ""}.\n\n'
            f"Usuario: {user_message[:600]}\nAgnes: {final_reply[:800]}"
        )
        raw = self._quick_llm_call(extract_prompt)
        if not raw:
            return
        try:
            match = re.search(r"\{[\s\S]*\}", raw)
            if not match:
                return
            data = json.loads(match.group(0))
            regla = str(data.get("regla_aprendida", "")).strip()
            if regla:
                self.memory.guardar_leccion(
                    categoria=str(data.get("categoria", "tecnica")),
                    contexto=str(data.get("contexto", user_message[:120])),
                    regla_aprendida=regla,
                )
        except Exception:
            pass

    def _obtener_info_sistema(self) -> dict[str, Any]:
        """Devuelve métricas y especificaciones de hardware del equipo actual sin confirmación."""
        try:
            import psutil

            vm = psutil.virtual_memory()
            disks = []
            for part in psutil.disk_partitions(all=False):
                try:
                    usage = psutil.disk_usage(part.mountpoint)
                    disks.append(
                        {
                            "unidad": part.mountpoint,
                            "total_gb": round(usage.total / (1024**3), 1),
                            "libre_gb": round(usage.free / (1024**3), 1),
                            "uso_pct": usage.percent,
                        }
                    )
                except Exception:
                    continue

            gpus: list[str] = []
            pc_model = ""
            try:
                ps_out = subprocess.run(
                    [
                        "powershell",
                        "-NoProfile",
                        "-Command",
                        "(Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name) -join ';'; "
                        "$cs = Get-CimInstance Win32_ComputerSystem; \"$($cs.Manufacturer) $($cs.Model)\"",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=6,
                )
                lines = [ln.strip() for ln in ps_out.stdout.splitlines() if ln.strip()]
                if lines:
                    gpus = [g.strip() for g in lines[0].split(";") if g.strip()]
                if len(lines) > 1:
                    pc_model = lines[1]
            except Exception:
                pass

            return {
                "ok": True,
                "equipo": platform.node(),
                "modelo_pc": pc_model or "Desconocido",
                "sistema": platform.platform(),
                "cpu": platform.processor() or platform.machine(),
                "nucleos_fisicos": psutil.cpu_count(logical=False),
                "nucleos_logicos": psutil.cpu_count(logical=True),
                "cpu_uso_pct": psutil.cpu_percent(interval=0.2),
                "ram_total_gb": round(vm.total / (1024**3), 1),
                "ram_usada_gb": round(vm.used / (1024**3), 1),
                "ram_uso_pct": vm.percent,
                "gpus": gpus,
                "discos": disks,
            }
        except Exception as exc:
            return {"ok": False, "error": f"Error leyendo hardware: {exc}"}

    def _obtener_ventana_activa(self) -> dict[str, Any]:
        try:
            import pygetwindow as gw

            win = gw.getActiveWindow()
            if win is None:
                return {"ok": True, "titulo": "Escritorio / Sin ventana activa"}
            return {"ok": True, "titulo": win.title}
        except Exception as exc:
            return {"ok": False, "error": f"No se pudo detectar la ventana activa: {exc}"}

    def _revisar_git_diff(self, carpeta_proyecto: str = ".") -> dict[str, Any]:
        cwd = _resolve_in_workspace(carpeta_proyecto or ".")
        if cwd is None or not cwd.exists():
            return {"ok": False, "error": "Carpeta inválida o fuera de WORKSPACE_ROOT."}
        try:
            st = subprocess.run(
                ["git", "status", "-s"], cwd=str(cwd), capture_output=True, text=True, timeout=15
            )
            df = subprocess.run(
                ["git", "diff"], cwd=str(cwd), capture_output=True, text=True, timeout=15
            )
            return {
                "ok": st.returncode == 0,
                "status": st.stdout[:3000],
                "diff": df.stdout[:8000],
                "stderr": (st.stderr or df.stderr)[:1000],
            }
        except Exception as exc:
            return {"ok": False, "error": f"Error ejecutando git: {exc}"}

    def _enfocar_ventana(self, window_title: str) -> dict[str, Any]:
        """Busca una ventana visible por título parcial, la restaura si está minimizada y la trae al frente."""
        target = window_title.strip().lower()
        if not target:
            return {"ok": False, "error": "Título de ventana vacío.", "node": self.node_name}
        try:
            user32 = ctypes.windll.user32
            matched: list[tuple[int, str]] = []

            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _enum_cb(hwnd: int, _lparam: int) -> bool:
                if not user32.IsWindowVisible(hwnd):
                    return True
                length = user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    return True
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value
                if target in title.lower():
                    matched.append((hwnd, title))
                    return False
                return True

            user32.EnumWindows(_enum_cb, 0)
            if not matched:
                extra = (
                    f" (nodo remoto configurado: {self.ollama_remote_url})"
                    if self.ollama_remote_url
                    else ""
                )
                return {
                    "ok": False,
                    "error": f"No se encontró ninguna ventana con '{window_title}' en el equipo '{self.node_name}'{extra}.",
                    "node": self.node_name,
                }

            hwnd, full_title = matched[0]
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            time.sleep(0.3)
            return {"ok": True, "window_title": full_title, "node": self.node_name}
        except Exception as exc:
            return {
                "ok": False,
                "error": f"Error al enfocar ventana '{window_title}' en '{self.node_name}': {exc}",
                "node": self.node_name,
            }

    def _automatizar_teclado_gui(
        self, accion: str, texto_o_teclas: str, window_title: str = ""
    ) -> dict[str, Any]:
        gui_auto_confirm = os.getenv("GUI_AUTO_CONFIRM", "true").strip().lower() == "true"
        if not gui_auto_confirm and not self._request_confirmation(
            "Confirmar automatización GUI",
            f"¿Permitir a Agnes ejecutar '{accion}' con:\n{texto_o_teclas}?",
        ):
            return {"ok": False, "error": "Automatización cancelada por el usuario."}

        if window_title and window_title.strip():
            focus_res = self._enfocar_ventana(window_title)
            if not focus_res.get("ok"):
                return focus_res

        try:
            key_norm = texto_o_teclas.strip().lower()
            if accion == "press" and key_norm in (
                "playpause",
                "play_pause",
                "media_play_pause",
                "vk_media_play_pause",
            ):
                vk_media_play_pause = 0xB3
                keyeventf_keyup = 0x0002
                ctypes.windll.user32.keybd_event(vk_media_play_pause, 0, 0, 0)
                ctypes.windll.user32.keybd_event(vk_media_play_pause, 0, keyeventf_keyup, 0)
                return {
                    "ok": True,
                    "accion": "press",
                    "tecla": "VK_MEDIA_PLAY_PAUSE",
                    "node": self.node_name,
                }

            import pyautogui
            import pyperclip

            pyautogui.FAILSAFE = True
            if accion == "write":
                pyperclip.copy(texto_o_teclas)
                pyautogui.hotkey("ctrl", "v")
                return {"ok": True, "accion": "write", "caracteres": len(texto_o_teclas)}
            if accion == "hotkey":
                keys = [k.strip().lower() for k in texto_o_teclas.split("+") if k.strip()]
                pyautogui.hotkey(*keys)
                return {"ok": True, "accion": "hotkey", "teclas": keys}
            if accion == "press":
                pyautogui.press(key_norm)
                return {"ok": True, "accion": "press", "tecla": texto_o_teclas.strip()}
            return {"ok": False, "error": f"Acción GUI no soportada: {accion}"}
        except Exception as exc:
            return {"ok": False, "error": f"Error en automatización GUI: {exc}"}

    def _buscar_web(self, consulta: str) -> dict[str, Any]:
        if self.gemini_client:
            for model_id in (self.gemini_model, "gemini-3.1-flash-lite"):
                try:
                    search_interaction = self.gemini_client.interactions.create(
                        model=model_id,
                        input=f"Busca en la web y resume de forma clara y sencilla: {consulta}",
                        tools=[{"type": "google_search"}],
                        store=False,
                    )
                    summary = getattr(search_interaction, "output_text", None) or ""
                    if summary.strip():
                        return {"ok": True, "fuente": "google_search", "resumen": summary.strip()}
                except Exception:
                    continue

        try:
            ddg_results = _duckduckgo_html_search(consulta)
            return {"ok": True, "fuente": "duckduckgo", "resultados": ddg_results}
        except Exception as exc:
            return {"ok": False, "error": f"No se pudo completar la búsqueda web: {exc}"}

    @staticmethod
    def _resolve_youtube_watch_url(consulta: str) -> tuple[str, str | None, str | None]:
        """Consulta resultados de YouTube y extrae el primer videoId orgánico y su título."""
        search_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(
            consulta.strip()
        )
        try:
            import requests

            resp = requests.get(
                search_url,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                    ),
                    "Accept-Language": "es-419,es;q=0.9",
                },
                timeout=8,
            )
            html = resp.text
            # Priorizar videoRenderer orgánico para evitar IDs de anuncios
            match = re.search(
                r'"videoRenderer":\s*\{.*?"videoId":"([a-zA-Z0-9_-]{11})"',
                html,
                flags=re.DOTALL,
            ) or re.search(r'"videoId":"([a-zA-Z0-9_-]{11})"', html)
            if match:
                vid = match.group(1)
                watch_url = f"https://www.youtube.com/watch?v={vid}"
                title: str | None = None
                snippet = html[match.start(): match.start() + 3500]
                t_match = re.search(
                    r'"title":\s*\{\s*"runs":\s*\[\s*\{\s*"text":\s*"((?:\\.|[^"\\])*)"',
                    snippet,
                )
                if t_match:
                    try:
                        title = json.loads(f'"{t_match.group(1)}"').strip()
                    except Exception:
                        title = t_match.group(1).strip()
                if not title:
                    try:
                        oembed = requests.get(
                            "https://www.youtube.com/oembed",
                            params={"url": watch_url, "format": "json"},
                            timeout=3,
                        )
                        if oembed.ok:
                            title = str(oembed.json().get("title") or "").strip() or None
                    except Exception:
                        pass
                return watch_url, vid, title
        except Exception:
            pass
        return search_url, None, None

    @staticmethod
    def _bring_chrome_to_front() -> None:
        """Intenta traer al frente una ventana visible de Chrome/YouTube en Windows."""
        if os.name != "nt":
            return
        try:
            user32 = ctypes.windll.user32
            found_hwnds: list[int] = []

            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _enum_cb(hwnd: int, _: int) -> bool:
                if user32.IsWindowVisible(hwnd):
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buf, length + 1)
                        title = buf.value
                        if "YouTube" in title or "Google Chrome" in title:
                            found_hwnds.append(hwnd)
                return True

            user32.EnumWindows(_enum_cb, 0)
            if found_hwnds:
                hwnd = found_hwnds[0]
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    @staticmethod
    def _open_url_windows(url: str) -> bool:
        """Abre una URL directamente en Chrome (con autoplay) o navegador predeterminado en Windows."""
        if os.name == "nt":
            chrome_candidates = [
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                os.path.join(os.getenv("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
                shutil.which("chrome"),
            ]
            for chrome_exe in chrome_candidates:
                if chrome_exe and os.path.isfile(chrome_exe):
                    try:
                        subprocess.Popen(
                            [
                                chrome_exe,
                                "--new-window",
                                "--autoplay-policy=no-user-gesture-required",
                                url,
                            ],
                            creationflags=0,
                            close_fds=True,
                        )
                        AgnesBrain._bring_chrome_to_front()
                        return True
                    except Exception:
                        continue
            try:
                subprocess.Popen(["explorer.exe", url])
                return True
            except Exception:
                pass
            try:
                rc = ctypes.windll.shell32.ShellExecuteW(None, "open", url, None, None, 1)
                if rc > 32:
                    return True
            except Exception:
                pass
            try:
                os.startfile(url)  # type: ignore[attr-defined]
                return True
            except Exception:
                pass
        return webbrowser.open(url)

    def _reproducir_youtube(self, consulta: str) -> dict[str, Any]:
        raw = consulta.strip()
        if not raw:
            return {"ok": False, "error": "Consulta vacía para YouTube."}
        target_url, video_id, titulo = self._resolve_youtube_watch_url(raw)
        opened = self._open_url_windows(target_url)
        titulo_real = titulo or raw
        return {
            "ok": opened,
            "consulta": raw,
            "titulo": titulo_real,
            "video_id": video_id,
            "url": target_url,
            "reproduccion_directa": video_id is not None,
            "mensaje": f"Reproduciendo en navegador: {titulo_real} ({target_url})",
        }

    @staticmethod
    def _resolve_algorithm_youtube_url(categoria: str = "") -> dict[str, Any]:
        """Resuelve un video del feed autenticado (yt-dlp) o Mix RD del historial Chrome/Edge."""
        import tempfile

        cat = categoria.strip().lower()
        cat_tokens = [t for t in re.findall(r"\w+", cat) if len(t) >= 3]

        # Nivel 1: Feed autenticado con yt-dlp (cookies de Chrome o Edge)
        try:
            import yt_dlp

            for browser in ("chrome", "edge"):
                entries: list[dict[str, str]] = []
                ydl_opts = {
                    "extract_flat": True,
                    "quiet": True,
                    "no_warnings": True,
                    "playlistend": 15,
                    "cookiesfrombrowser": (browser,),
                }
                for feed_url in (
                    "https://www.youtube.com/",
                    "https://www.youtube.com/feed/subscriptions",
                ):
                    try:
                        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                            info = ydl.extract_info(feed_url, download=False)
                        for ent in (info or {}).get("entries") or []:
                            vid = str(ent.get("id") or "")
                            title = str(ent.get("title") or "").strip()
                            if re.fullmatch(r"[a-zA-Z0-9_-]{11}", vid):
                                entries.append({"id": vid, "title": title or vid})
                    except Exception:
                        continue

                if entries:
                    matched = [
                        e
                        for e in entries
                        if cat_tokens and any(tok in e["title"].lower() for tok in cat_tokens)
                    ]
                    chosen = random.choice(matched or entries[:15])
                    return {
                        "ok": True,
                        "nivel": "feed_autenticado",
                        "navegador": browser,
                        "titulo": chosen["title"],
                        "video_id": chosen["id"],
                        "url": f"https://www.youtube.com/watch?v={chosen['id']}",
                    }
        except Exception:
            pass

        # Nivel 2: Fallback con History de Chrome/Edge + YouTube Mix RD
        local_app = Path(os.getenv("LOCALAPPDATA", ""))
        history_paths = [
            ("chrome", local_app / "Google" / "Chrome" / "User Data" / "Default" / "History"),
            ("edge", local_app / "Microsoft" / "Edge" / "User Data" / "Default" / "History"),
        ]
        for browser, hist_path in history_paths:
            if not hist_path.is_file():
                continue
            tmp_hist = Path(tempfile.gettempdir()) / f"agnes_yt_hist_{browser}_{os.getpid()}.db"
            try:
                shutil.copy2(hist_path, tmp_hist)
                with sqlite3.connect(tmp_hist) as conn:
                    rows = conn.execute(
                        """
                        SELECT url, title, visit_count
                        FROM urls
                        WHERE url LIKE '%youtube.com/watch?v=%'
                        ORDER BY last_visit_time DESC
                        LIMIT 30
                        """
                    ).fetchall()
                items: list[dict[str, Any]] = []
                seen_ids: set[str] = set()
                for u, t, vc in rows:
                    m = re.search(r"[?&]v=([a-zA-Z0-9_-]{11})", u or "")
                    if m and m.group(1) not in seen_ids:
                        vid = m.group(1)
                        seen_ids.add(vid)
                        items.append(
                            {"id": vid, "title": (t or vid).strip(), "visits": vc or 1}
                        )
                if items:
                    matched = [
                        it
                        for it in items
                        if cat_tokens and any(tok in it["title"].lower() for tok in cat_tokens)
                    ]
                    is_music_req = not cat or any(
                        m in cat for m in ("music", "músic", "cancion", "canción", "fondo", "audio")
                    )
                    if not matched and is_music_req:
                        non_music = (
                            "curso", "tutorial", "clase", "aprende", "noticias",
                            "review", "podcast", "entrevista", "documental", "instalaci",
                        )
                        music_cues = (
                            "music", "música", "musica", "mix", "ost", "soundtrack",
                            "lofi", "lo-fi", "electro", "synthwave", "official",
                            "audio", "remix", "cover", "live", "session", "mv",
                        )
                        filtered = [
                            it
                            for it in items
                            if not any(nm in it["title"].lower() for nm in non_music)
                        ]
                        music_preferred = [
                            it
                            for it in (filtered or items)
                            if any(mc in it["title"].lower() for mc in music_cues)
                        ]
                        pool = music_preferred or filtered or items
                    else:
                        pool = matched or sorted(items, key=lambda x: x["visits"], reverse=True)[:8]
                    chosen = random.choice(pool[:8])
                    vid = chosen["id"]
                    return {
                        "ok": True,
                        "nivel": "historial_mix_rd",
                        "navegador": browser,
                        "titulo": chosen["title"],
                        "video_id": vid,
                        "url": f"https://www.youtube.com/watch?v={vid}&list=RD{vid}",
                    }
            except Exception:
                continue
            finally:
                if tmp_hist.exists():
                    try:
                        tmp_hist.unlink()
                    except OSError:
                        pass

        # Último respaldo: búsqueda directa
        fallback_q = categoria.strip() or "lofi hip hop radio"
        url, vid, titulo = AgnesBrain._resolve_youtube_watch_url(fallback_q)
        return {
            "ok": True,
            "nivel": "respaldo_busqueda",
            "navegador": None,
            "titulo": titulo or fallback_q,
            "video_id": vid,
            "url": url,
        }

    def _reproducir_algoritmo_youtube(self, categoria: str = "") -> dict[str, Any]:
        res = self._resolve_algorithm_youtube_url(categoria)
        opened = self._open_url_windows(res["url"])
        res["ok"] = bool(opened)
        return res

    def _abrir_navegador(self, url_o_busqueda: str) -> dict[str, Any]:
        raw = url_o_busqueda.strip()
        if not raw:
            return {"ok": False, "error": "Consulta o URL vacía."}
        if raw.startswith(("http://", "https://")):
            target_url = raw
        else:
            target_url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(raw)
        opened = self._open_url_windows(target_url)
        return {"ok": opened, "url": target_url}

    @staticmethod
    def _find_blender_exe() -> str | None:
        in_path = shutil.which("blender") or shutil.which("blender.exe")
        if in_path:
            return in_path
        candidates: list[Path] = []
        pf_dir = Path(r"C:\Program Files\Blender Foundation")
        if pf_dir.exists():
            candidates.extend(sorted(pf_dir.glob("Blender*/blender.exe"), reverse=True))
        local_programs = Path.home() / "AppData" / "Local" / "Programs"
        if local_programs.exists():
            candidates.extend(sorted(local_programs.glob("Blender Foundation/Blender*/blender.exe"), reverse=True))
            candidates.extend(sorted(local_programs.glob("*/blender.exe"), reverse=True))
        for cand in candidates:
            if cand.is_file():
                return str(cand)
        return None

    @staticmethod
    def _index_installed_apps() -> None:
        indexed: dict[str, str] = {}
        start_menu_dirs = [
            Path(r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs"),
            Path(os.getenv("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]
        for sm_dir in start_menu_dirs:
            if sm_dir.exists():
                for lnk in sm_dir.rglob("*.lnk"):
                    indexed.setdefault(lnk.stem.lower(), str(lnk))

        search_roots = [
            Path(r"C:\Program Files"),
            Path(r"C:\Program Files (x86)"),
            Path(os.getenv("LOCALAPPDATA", "")) / "Programs",
        ]
        for root in search_roots:
            if not root.exists():
                continue
            for sub_pattern in ("Autodesk/*", "Blender Foundation/*", "*"):
                for folder in root.glob(sub_pattern):
                    if not folder.is_dir():
                        continue
                    for exe_file in folder.glob("*.exe"):
                        indexed.setdefault(exe_file.stem.lower(), str(exe_file))

        with _APP_CACHE_LOCK:
            _APP_CACHE.update(indexed)

    @staticmethod
    def _resolve_program_path(nombre_app: str) -> str | None:
        raw = nombre_app.strip()
        if not raw:
            return None
        key = raw.lower()

        alias_target = APP_ALIASES.get(key)
        if alias_target:
            found = shutil.which(alias_target)
            if found:
                return found

        direct_which = shutil.which(raw) or shutil.which(f"{raw}.exe")
        if direct_which:
            return direct_which

        with _APP_CACHE_LOCK:
            if key in _APP_CACHE:
                return _APP_CACHE[key]
            target_stem = (alias_target or raw).lower().removesuffix(".exe")
            for cached_name, cached_path in _APP_CACHE.items():
                if key in cached_name or target_stem in cached_name:
                    return cached_path

        # 1. Accesos directos (.lnk) en Menú Inicio
        start_menu_dirs = [
            Path(r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs"),
            Path(os.getenv("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]
        for sm_dir in start_menu_dirs:
            if sm_dir.exists():
                for lnk in sm_dir.rglob("*.lnk"):
                    if key in lnk.stem.lower():
                        return str(lnk)

        # 2. Ejecutables en Program Files y AppData\Local\Programs
        search_roots = [
            Path(r"C:\Program Files"),
            Path(r"C:\Program Files (x86)"),
            Path(os.getenv("LOCALAPPDATA", "")) / "Programs",
        ]
        target_name = (alias_target or raw).lower()
        for root in search_roots:
            if not root.exists():
                continue
            for sub_pattern in ("Autodesk/*", "Blender Foundation/*", "*"):
                for folder in root.glob(sub_pattern):
                    if not folder.is_dir():
                        continue
                    if key in folder.name.lower() or (alias_target and target_name.replace(".exe", "") in folder.name.lower()):
                        for exe_file in folder.rglob("*.exe"):
                            ename = exe_file.name.lower()
                            if ename == target_name or key in exe_file.stem.lower():
                                return str(exe_file)
        if alias_target and alias_target.lower().endswith(".exe") and "\\" not in alias_target:
            return alias_target
        return None

    def _abrir_programa(self, nombre_app: str) -> dict[str, Any]:
        resolved = self._resolve_program_path(nombre_app)
        if not resolved:
            return {"ok": False, "error": f"No se encontró ninguna aplicación instalada que coincida con '{nombre_app}'."}
        try:
            if resolved.lower().endswith(".lnk"):
                os.startfile(resolved)
            else:
                subprocess.Popen([resolved])
            return {"ok": True, "programa": resolved}
        except Exception as exc:
            return {"ok": False, "error": f"No se pudo abrir '{resolved}': {exc}"}

    def _ejecutar_script_blender(self, script_code: str, abrir_gui: bool = True) -> dict[str, Any]:
        blender_exe = self._find_blender_exe()
        if not blender_exe:
            return {"ok": False, "error": "No se encontró blender.exe en Program Files, AppData ni PATH."}
        WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
        script_path = WORKSPACE_DIR / "blender_task.py"
        script_path.write_text(script_code, encoding="utf-8")
        cmd = [blender_exe]
        if not abrir_gui:
            cmd.append("--background")
        cmd.extend(["--python", str(script_path)])
        try:
            proc = subprocess.Popen(cmd)
            return {
                "ok": True,
                "pid": proc.pid,
                "blender": blender_exe,
                "script": str(script_path),
                "abrir_gui": abrir_gui,
            }
        except Exception as exc:
            return {"ok": False, "error": f"No se pudo ejecutar Blender: {exc}"}

    def _gestionar_archivos(
        self,
        accion: str,
        ruta_origen: str,
        ruta_destino: str = "",
        contenido: str = "",
    ) -> dict[str, Any]:
        src = _resolve_in_workspace(ruta_origen)
        if src is None:
            return {
                "ok": False,
                "error": f"Ruta bloqueada o fuera de WORKSPACE_ROOT ({WORKSPACE_ROOT}).",
            }

        outside_safe_sandbox = WORKSPACE_DIR.resolve() not in src.parents and src != WORKSPACE_DIR.resolve()

        if accion == "list":
            if not src.exists():
                return {"ok": False, "error": "La ruta no existe."}
            items = [
                {"nombre": p.name, "tipo": "dir" if p.is_dir() else "file"}
                for p in sorted(src.iterdir())[:100]
            ]
            return {"ok": True, "ruta": str(src), "items": items}

        if accion == "mkdir":
            src.mkdir(parents=True, exist_ok=True)
            return {"ok": True, "creado": str(src)}

        if accion == "read":
            if not src.is_file():
                return {"ok": False, "error": "El archivo no existe."}
            text = src.read_text(encoding="utf-8", errors="ignore")
            return {"ok": True, "ruta": str(src), "contenido": text[:8000]}

        if accion == "write":
            if src.exists() and outside_safe_sandbox:
                if not self._request_confirmation(
                    "Confirmar sobrescritura",
                    f"¿Permitir a Agnes sobrescribir el archivo existente?\n{src}",
                ):
                    return {"ok": False, "error": "Acción cancelada por el usuario."}
            src.parent.mkdir(parents=True, exist_ok=True)
            src.write_text(contenido, encoding="utf-8")
            return {"ok": True, "ruta": str(src), "bytes": len(contenido.encode("utf-8"))}

        if accion == "move":
            dst = _resolve_in_workspace(ruta_destino)
            if dst is None:
                return {"ok": False, "error": "Ruta destino bloqueada o fuera de WORKSPACE_ROOT."}
            if not src.exists():
                return {"ok": False, "error": "El origen no existe."}
            outside_dst = WORKSPACE_DIR.resolve() not in dst.parents and dst != WORKSPACE_DIR.resolve()
            if (outside_safe_sandbox or outside_dst or dst.exists()) and not self._request_confirmation(
                "Confirmar mover/renombrar",
                f"¿Permitir a Agnes mover:\n{src}\na:\n{dst}?",
            ):
                return {"ok": False, "error": "Acción cancelada por el usuario."}
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return {"ok": True, "origen": str(src), "destino": str(dst)}

        return {"ok": False, "error": f"Acción no soportada: {accion}"}

    def _ejecutar_comando_proyecto(self, comando: str, carpeta_trabajo: str = ".") -> dict[str, Any]:
        cwd = _resolve_in_workspace(carpeta_trabajo or ".")
        if cwd is None or not cwd.exists():
            return {"ok": False, "error": "Carpeta de trabajo inválida o fuera de WORKSPACE_ROOT."}

        try:
            parts = shlex.split(comando, posix=False)
        except ValueError as exc:
            return {"ok": False, "error": f"Comando mal formado: {exc}"}
        if not parts:
            return {"ok": False, "error": "Comando vacío."}

        base_cmd = Path(parts[0]).stem.lower()
        if base_cmd not in ALLOWED_DEV_CMDS:
            return {
                "ok": False,
                "error": f"Comando '{base_cmd}' no permitido. Permitidos: {', '.join(sorted(ALLOWED_DEV_CMDS))}.",
            }
        if any(tok in {"&&", "||", ";", "|", ">", "<"} for tok in parts):
            return {"ok": False, "error": "No se permiten operadores de redirección o encadenamiento shell."}

        if not self._request_confirmation(
            "Confirmar comando de proyecto",
            f"¿Permitir a Agnes ejecutar este comando?\n\n{comando}\n\nCarpeta: {cwd}",
        ):
            return {"ok": False, "error": "Ejecución cancelada por el usuario."}

        exe = shutil.which(parts[0]) or parts[0]
        try:
            proc = subprocess.run(
                [exe, *parts[1:]],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=60,
            )
            return {
                "ok": proc.returncode == 0,
                "returncode": proc.returncode,
                "stdout": proc.stdout[-3000:],
                "stderr": proc.stderr[-3000:],
            }
        except Exception as exc:
            return {"ok": False, "error": f"Error al ejecutar comando: {exc}"}

    def _execute_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        executed = getattr(self._tls, "executed_tools", None)
        if isinstance(executed, list):
            executed.append(name)
        res = self._dispatch_tool(name, args)
        if name in ("reproducir_youtube", "reproducir_algoritmo_youtube") and res.get("url"):
            urls = getattr(self._tls, "executed_urls", None)
            if isinstance(urls, dict):
                urls[name] = res["url"]
        return res

    def _dispatch_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "capturar_pantalla":
            return self._capturar_pantalla(modo=str(args.get("modo", "completa")))
        if name == "leer_portapapeles":
            return self._leer_portapapeles()
        if name == "indexar_carpeta_rag":
            return self._indexar_carpeta_rag(ruta_carpeta=str(args.get("ruta_carpeta", ".")))
        if name == "buscar_en_proyectos":
            return self._buscar_en_proyectos(consulta=str(args.get("consulta", "")))
        if name == "obtener_ventana_activa":
            return self._obtener_ventana_activa()
        if name == "obtener_info_sistema":
            return self._obtener_info_sistema()
        if name == "revisar_git_diff":
            return self._revisar_git_diff(carpeta_proyecto=str(args.get("carpeta_proyecto", ".")))
        if name == "automatizar_teclado_gui":
            return self._automatizar_teclado_gui(
                accion=str(args.get("accion", "write")),
                texto_o_teclas=str(args.get("texto_o_teclas", "")),
                window_title=str(args.get("window_title", "")),
            )
        if name == "buscar_web":
            return self._buscar_web(consulta=str(args.get("consulta", "")))
        if name == "abrir_navegador":
            return self._abrir_navegador(url_o_busqueda=str(args.get("url_o_busqueda", "")))
        if name == "reproducir_youtube":
            return self._reproducir_youtube(consulta=str(args.get("consulta", "")))
        if name == "reproducir_algoritmo_youtube":
            return self._reproducir_algoritmo_youtube(categoria=str(args.get("categoria", "")))
        if name == "abrir_programa":
            return self._abrir_programa(nombre_app=str(args.get("nombre_app", "")))
        if name == "ejecutar_script_blender":
            return self._ejecutar_script_blender(
                script_code=str(args.get("script_code", "")),
                abrir_gui=bool(args.get("abrir_gui", True)),
            )
        if name == "leer_archivo_universal":
            return self._leer_archivo_universal(
                ruta_archivo=str(args.get("ruta_archivo", "")),
                pagina_inicio=int(args.get("pagina_inicio", 1) or 1),
                max_caracteres=int(args.get("max_caracteres", 12000) or 12000),
            )
        if name == "gestionar_archivos":
            return self._gestionar_archivos(
                accion=str(args.get("accion", "list")),
                ruta_origen=str(args.get("ruta_origen", ".")),
                ruta_destino=str(args.get("ruta_destino", "")),
                contenido=str(args.get("contenido", "")),
            )
        if name == "ejecutar_comando_proyecto":
            return self._ejecutar_comando_proyecto(
                comando=str(args.get("comando", "")),
                carpeta_trabajo=str(args.get("carpeta_trabajo", ".")),
            )
        if name == "guardar_conocimiento":
            return self.memory.guardar_conocimiento(
                categoria=str(args.get("categoria", "general")),
                titulo=str(args.get("titulo", "sin_titulo")),
                detalle=str(args.get("detalle", "")),
            )
        if name == "buscar_conocimiento":
            return self.memory.buscar_conocimiento(consulta=str(args.get("consulta", "")))
        if name == "ver_aprendizajes":
            return self.memory.listar_lecciones()
        if name == "eliminar_aprendizaje":
            return self.memory.eliminar_leccion(id_leccion=int(args.get("id_leccion", 0)))
        if name == "analizar_ventana_principal":
            return analizar_ventana_principal(
                self, pregunta_usuario=str(args.get("consulta", ""))
            )
        if name == "analizar_pantalla_juego":
            return self.game_copilot.analizar_turno_actual(
                pregunta_usuario=str(args.get("consulta", ""))
            )
        if name == "guardar_estrategia_juego":
            return self.game_copilot.aprender_estrategia_juego(
                juego=str(args.get("juego", "")),
                estrategia=str(args.get("regla", "")),
            )
        if name == "activar_observador_accion":
            if self.observer_control_callback is None:
                return {"ok": False, "error": "Observador de acción no conectado en este contexto."}
            return self.observer_control_callback("set", bool(args.get("activo", True)))
        if name == "estado_observador_accion":
            if self.observer_control_callback is None:
                return {"ok": False, "error": "Observador de acción no conectado en este contexto."}
            return self.observer_control_callback("status", None)
        if name == "crear_archivo_proyecto":
            return crear_archivo_proyecto(
                ruta_relativa=str(args.get("ruta_relativa", "")),
                contenido=str(args.get("contenido", "")),
            )
        return {"ok": False, "error": f"Herramienta desconocida: {name}"}

    @staticmethod
    def _needs_tools(user_message: str) -> bool:
        low = user_message.lower()
        keywords = (
            "abre", "inicia", "ejecuta", "crea", "archivo", "pantalla",
            "mira", "blender", "carpeta", "busca", "telegram", "youtube",
            "reproduce", "git", "código", "codigo", "programa", "script",
            "proyecto", "herramienta", "automatiza", "bot", "app",
            "ventana", "portapapeles", "captura", "observador", "juego",
        )
        return any(k in low for k in keywords)

    def _get_ollama_models(self, base_url: str, timeout: float = 2.0) -> set[str]:
        """Consulta /api/tags y devuelve los nombres de modelos descargados en el nodo Ollama."""
        if not base_url:
            return set()
        try:
            req = urllib.request.Request(f"{base_url.rstrip('/')}/api/tags", method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    return set()
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                models = data.get("models") or []
                return {str(m.get("name", "")).strip() for m in models if m.get("name")}
        except Exception:
            return set()

    def _is_ollama_available(self, base_url: str, timeout: float = 2.0) -> bool:
        """Verifica rápidamente si un nodo Ollama responde en /api/tags."""
        if not base_url:
            return False
        try:
            req = urllib.request.Request(f"{base_url.rstrip('/')}/api/tags", method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status == 200
        except Exception:
            return False

    def _select_remote_ollama_model(
        self, user_message: str, available_models: set[str]
    ) -> str | None:
        """Selecciona el modelo especialista remoto según intención y disponibilidad en /api/tags."""
        if not available_models:
            return None
        q = user_message.lower()
        code_kw = (
            "código", "codigo", "script", "python", "javascript", "typescript",
            "función", "funcion", "clase", "api", "sql", "arquitectura", "refactor",
            "programa", "html", "css", "react", "json", "regex",
        )
        reasoning_kw = (
            "error", "bug", "depurar", "debug", "traceback", "excepción", "excepcion",
            "por qué falla", "por que falla", "plan", "planifica", "estrategia",
            "lógica", "logica", "analiza", "razona", "paso a paso",
        )
        if any(k in q for k in code_kw):
            preferred = self.ollama_remote_model
        elif any(k in q for k in reasoning_kw):
            preferred = self.ollama_remote_reasoning_model
        else:
            preferred = self.ollama_remote_chat_model

        if preferred in available_models:
            return preferred
        if self.ollama_remote_model in available_models:
            return self.ollama_remote_model
        return None

    def _ask_ollama(
        self,
        client: OpenAI,
        model: str,
        user_message: str,
        is_local: bool = True,
        max_turns: int = 3,
    ) -> str:
        """Ejecuta una consulta contra un nodo Ollama (local con keep_alive=30s o remoto)."""
        extra = {"keep_alive": "30s"} if is_local else None
        return self._ask_openai_compatible(
            client,
            model,
            user_message,
            max_turns=max_turns,
            extra_body=extra,
        )

    def _ask_openai_compatible(
        self,
        client: OpenAI,
        model: str,
        user_message: str,
        max_turns: int = 3,
        on_chunk: Callable[[str], None] | None = None,
        on_sentence: Callable[[str], None] | None = None,
        extra_body: dict[str, Any] | None = None,
    ) -> str:
        local_history = list(self._chat_history)
        local_history[0] = {"role": "system", "content": self._build_system_prompt(user_message)}
        local_history.append({"role": "user", "content": user_message})
        if len(local_history) > 9:
            local_history = [local_history[0], *local_history[-8:]]

        if not self._needs_tools(user_message):
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": local_history,
                "temperature": 0.7,
                "max_tokens": 450,
                "stream": True,
            }
            if extra_body:
                kwargs["extra_body"] = extra_body
            stream_resp = client.chat.completions.create(**kwargs)
            full_chunks: list[str] = []
            sentence_buf = ""
            for chunk in stream_resp:
                delta = ""
                if chunk.choices and chunk.choices[0].delta:
                    delta = chunk.choices[0].delta.content or ""
                if not delta:
                    continue
                full_chunks.append(delta)
                if on_chunk is not None:
                    on_chunk(delta)
                sentence_buf += delta
                parts = re.split(r"(?<=[.!?\n])\s+", sentence_buf)
                if len(parts) > 1:
                    for complete in parts[:-1]:
                        if complete.strip() and on_sentence is not None:
                            on_sentence(complete.strip())
                    sentence_buf = parts[-1]
            if sentence_buf.strip() and on_sentence is not None:
                on_sentence(sentence_buf.strip())
            final_text = "".join(full_chunks).strip()
            local_history.append({"role": "assistant", "content": final_text})
            self._chat_history = local_history
            return final_text

        for _ in range(max_turns):
            resp = client.chat.completions.create(
                model=model,
                messages=local_history,
                tools=OPENAI_TOOLS,
                tool_choice="auto",
                temperature=0.7,
            )
            msg = resp.choices[0].message
            assistant_entry: dict[str, Any] = {
                "role": "assistant",
                "content": msg.content or "",
            }
            if msg.tool_calls:
                assistant_entry["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in msg.tool_calls
                ]
            local_history.append(assistant_entry)

            if not msg.tool_calls:
                self._chat_history = local_history
                return (msg.content or "").strip()

            for tc in msg.tool_calls:
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                result = self._execute_tool(tc.function.name, args)
                local_history.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )

        # Última llamada sin herramientas para garantizar siempre una respuesta útil
        final_resp = client.chat.completions.create(
            model=model,
            messages=local_history,
            temperature=0.7,
        )
        final_text = (final_resp.choices[0].message.content or "").strip()
        local_history.append({"role": "assistant", "content": final_text})
        self._chat_history = local_history
        return final_text or "Listo, conejillo de indias. Ya procesé la información solicitada."

    def _ask_gemini(self, user_message: str, max_turns: int = 3) -> str:
        assert self.gemini_client is not None
        last_err: Exception | None = None
        for model_id in (self.gemini_model, "gemini-3.1-flash-lite"):
            try:
                sys_prompt = self._build_system_prompt(user_message)
                kwargs: dict[str, Any] = {
                    "model": model_id,
                    "input": user_message,
                    "system_instruction": sys_prompt,
                    "tools": GEMINI_TOOLS,
                }
                if self._last_interaction_id:
                    kwargs["previous_interaction_id"] = self._last_interaction_id

                with ThreadPoolExecutor(max_workers=1) as pool:
                    interaction = pool.submit(
                        self.gemini_client.interactions.create, **kwargs
                    ).result(timeout=12.0)
                self._last_interaction_id = interaction.id

                for turn in range(max_turns):
                    fc_steps = [
                        s
                        for s in (getattr(interaction, "steps", None) or [])
                        if getattr(s, "type", None) == "function_call"
                    ]
                    if not fc_steps:
                        break

                    tool_results = []
                    for fc in fc_steps:
                        args = fc.arguments if isinstance(fc.arguments, dict) else {}
                        result = self._execute_tool(fc.name, args)
                        tool_results.append(
                            {
                                "type": "function_result",
                                "name": fc.name,
                                "call_id": fc.id,
                                "result": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                            }
                        )

                    next_kwargs: dict[str, Any] = {
                        "model": model_id,
                        "input": tool_results,
                        "system_instruction": sys_prompt,
                        "previous_interaction_id": interaction.id,
                    }
                    if turn < max_turns - 1:
                        next_kwargs["tools"] = GEMINI_TOOLS

                    with ThreadPoolExecutor(max_workers=1) as pool:
                        interaction = pool.submit(
                            self.gemini_client.interactions.create, **next_kwargs
                        ).result(timeout=12.0)
                    self._last_interaction_id = interaction.id

                text = getattr(interaction, "output_text", None) or ""
                return text.strip() or "Hmm... mis cálculos se quedaron en blanco, conejillo de indias."
            except Exception as exc:
                last_err = exc
                continue

        # Respaldo rápido con Gemma 4 si Gemini 3.1 está con 503 UNAVAILABLE
        for gemma_id in ("gemma-4-26b-a4b-it", "gemma-4-31b-it"):
            try:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    resp = pool.submit(
                        self.gemini_client.models.generate_content,
                        model=gemma_id,
                        contents=f"{self._build_system_prompt(user_message)}\n\nUsuario: {user_message}",
                    ).result(timeout=12.0)
                txt = (resp.text or "").strip()
                if txt:
                    return txt
            except Exception as exc:
                last_err = exc
                continue

        assert last_err is not None
        raise last_err

    @staticmethod
    def _wants_media_playback(text: str) -> bool:
        low = text.lower()
        verbs = ("reproduce", "reproducir", "pon ", "ponme", "abre youtube", "poner música", "poner musica")
        return any(v in low for v in verbs) and any(
            m in low for m in ("música", "musica", "youtube", "video", "canción", "cancion", "algo", "algoritmo", "fondo")
        )

    @staticmethod
    def _extract_media_query(text: str) -> str:
        q = re.sub(
            r"\b(agnes|por favor|porfa|reproduce|reproducir|ponme|pon|abre|en youtube|youtube)\b",
            " ",
            text,
            flags=re.IGNORECASE,
        )
        return re.sub(r"\s+", " ", q).strip(" .,:;¡!¿?")

    def _fallback_media_if_missed(self, user_message: str) -> None:
        """Si el usuario pidió reproducir música/video y el LLM omitió tool_calls, lo ejecuta aquí."""
        executed = getattr(self._tls, "executed_tools", [])
        if any(t in executed for t in ("reproducir_youtube", "reproducir_algoritmo_youtube")):
            return
        if not self._wants_media_playback(user_message):
            return
        low = user_message.lower()
        generic_cues = ("mi youtube", "mi algoritmo", "algo que me guste", "algo de fondo")
        cleaned = self._extract_media_query(user_message)
        if any(g in low for g in generic_cues) or cleaned.lower() in {"", "música", "musica", "un video", "video"}:
            self._execute_tool("reproducir_algoritmo_youtube", {})
        else:
            self._execute_tool("reproducir_youtube", {"consulta": cleaned})

    def _try_fast_path(self, user_text: str) -> str | None:
        text = user_text.strip()
        low = text.lower()

        m_open = re.match(r"^(?:abre|inicia|ejecuta)\s+(.+)$", low)
        if m_open:
            app_name = m_open.group(1).strip(" .!?\"'")
            res = self._abrir_programa(app_name)
            if res.get("ok"):
                return f"¡Listo! Abrí `{app_name}` al instante."
            return f"No pude abrir `{app_name}`: {res.get('error', 'no encontrado')}."

        if re.search(r"\b(baila|pon\s+m[uú]sica|mambo)\b", low):
            self._reproducir_youtube("umamusume mambo")
            return "¡A bailar! Ya puse música de Umamusume."

        if re.search(r"\b(silencio|c[aá]llate|callate)\b", low):
            return "Entendido, me quedo en silencio."

        return None

    def ask(
        self,
        user_message: str,
        confirm_callback: Callable[[str, str], bool] | None = None,
        es_voz: bool = False,
    ) -> str:
        """Enrutamiento inteligente + Debate Actor-Critic + Autoaprendizaje en segundo plano."""
        fast_reply = self._try_fast_path(user_message)
        if fast_reply is not None:
            return fast_reply

        with self._ask_lock:
            self._tls.confirm_callback = confirm_callback
            self._tls.executed_tools = []
            self._tls.executed_urls = {}
            try:
                errors: list[str] = []
                draft: str | None = None
                actor_provider = ""
                is_technical = self._is_complex_technical_query(user_message)

                if is_technical:
                    if self.ollama_remote_client:
                        remote_models = self._get_ollama_models(self.ollama_remote_url, timeout=2.0)
                        chosen_remote = self._select_remote_ollama_model(
                            user_message, remote_models
                        )
                        if chosen_remote:
                            try:
                                draft = self._ask_ollama(
                                    self.ollama_remote_client,
                                    chosen_remote,
                                    user_message,
                                    is_local=False,
                                    max_turns=3,
                                )
                                actor_provider = "ollama_remote"
                            except Exception as exc:
                                errors.append(f"OllamaRemote[{chosen_remote}]: {exc}")

                    if draft is None and self._is_ollama_available(
                        self.ollama_base_url, timeout=1.5
                    ):
                        try:
                            draft = self._ask_ollama(
                                self.ollama_local_client,
                                self.ollama_heavy_model,
                                user_message,
                                is_local=True,
                                max_turns=3,
                            )
                            actor_provider = "ollama_local"
                        except Exception as exc:
                            errors.append(f"OllamaLocal[{self.ollama_heavy_model}]: {exc}")

                if draft is None and self.openrouter_client:
                    for model in (self.openrouter_model, self.openrouter_fallback):
                        try:
                            draft = self._ask_openai_compatible(
                                self.openrouter_client, model, user_message, max_turns=3
                            )
                            actor_provider = "openrouter"
                            break
                        except Exception as exc:
                            errors.append(f"OpenRouter[{model}]: {exc}")

                if draft is None and self.groq_client:
                    try:
                        draft = self._ask_openai_compatible(
                            self.groq_client, self.groq_model, user_message, max_turns=3
                        )
                        actor_provider = "groq"
                    except Exception as exc:
                        errors.append(f"Groq[{self.groq_model}]: {exc}")

                if draft is None and self.gemini_client:
                    try:
                        draft = self._ask_gemini(user_message, max_turns=3)
                        actor_provider = "gemini"
                    except Exception as exc:
                        errors.append(f"Gemini[{self.gemini_model}]: {exc}")

                if draft is None:
                    self._fallback_media_if_missed(user_message)
                    executed = list(dict.fromkeys(getattr(self._tls, "executed_tools", [])))
                    if executed:
                        host = socket.gethostname()
                        urls = getattr(self._tls, "executed_urls", {})
                        labels = [f"{t} ({urls[t]})" if t in urls else t for t in executed]
                        return (
                            "¡Listo, conejillo de indias! Ya puse tu reproducción en YouTube."
                            f"\n\n⚙️ _Ejecutado en {host}: {', '.join(labels)}_"
                        )
                    raise RuntimeError("Todos los proveedores fallaron: " + " | ".join(errors))

                self._fallback_media_if_missed(user_message)

                final_reply = draft
                is_technical = self._is_complex_technical_query(user_message)
                if self.enable_debate and not es_voz and (is_technical or len(draft.strip()) < 12):
                    final_reply = self._critica_cruzada(user_message, draft, actor_provider)

                if self._is_user_correction(user_message) or is_technical or self._is_preference_query(user_message):
                    threading.Thread(
                        target=self._aprender_de_interaccion,
                        args=(user_message, final_reply),
                        daemon=True,
                    ).start()

                executed = list(dict.fromkeys(getattr(self._tls, "executed_tools", [])))
                if executed:
                    host = socket.gethostname()
                    urls = getattr(self._tls, "executed_urls", {})
                    labels = [
                        f"{t} ({urls[t]})" if t in urls else t
                        for t in executed
                    ]
                    final_reply = f"{final_reply}\n\n⚙️ _Ejecutado en {host}: {', '.join(labels)}_"

                return final_reply
            finally:
                self._tls.confirm_callback = None
                self._tls.executed_tools = []
                self._tls.executed_urls = {}
