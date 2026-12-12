"""Herramientas del sistema, esquemas de funciones y utilidades para Agnes Tachyon."""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .config_loader import ROOT_DIR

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
    "steam": "steam://open/main",
    "league of legends": "LeagueClient.exe",
    "lol": "LeagueClient.exe",
    "marvel rivals": "MarvelRivals.exe",
    "hollow knight": "hollow_knight.exe",
    "edge": "msedge.exe",
    "brave": "brave.exe",
    "antigravity": "Antigravity.exe",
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
        "name": "git_repo",
        "description": (
            "Ejecuta operaciones seguras de Git sobre el repositorio local: 'status', 'diff', 'add', 'commit' o 'push' "
            "(hacia origin main sin flags destructivos ni --force). Para 'add', verifica que los archivos no sean sensibles (.env, claves)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "accion": {
                    "type": "string",
                    "enum": ["status", "diff", "add", "commit", "push"],
                    "description": "Operación de Git a ejecutar.",
                },
                "archivos": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Lista de rutas de archivos para 'add' o 'diff' (opcional para 'diff').",
                },
                "mensaje": {
                    "type": "string",
                    "description": "Mensaje descriptivo para 'commit' (obligatorio en commit).",
                },
            },
            "required": ["accion"],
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
            "Abre cualquier programa, aplicación, consola instalada o carpeta del sistema en Windows "
            "(ej. 'GitHub', 'Documents', cmd, powershell, wt, blender, maya, vscode, etc.). "
            "Para abrir carpetas o proyectos, pasa directamente el nombre de la carpeta (ej. 'GitHub', 'workspace_proyectos') "
            "en 'nombre_app' en lugar de invocar 'explorer' sin argumentos."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "nombre_app": {
                    "type": "string",
                    "description": "Nombre de la aplicación, ejecutable o nombre/ruta de la carpeta a abrir (ej. 'GitHub', 'vscode', 'blender', 'cmd').",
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
            "leer archivo ('read'), escribir código ('write'), mover/renombrar ('move') o abrir en el explorador ('open')."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "accion": {
                    "type": "string",
                    "enum": ["list", "mkdir", "read", "write", "move", "open"],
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
        "name": "configurar_perfil_umamusume",
        "description": (
            "Interpreta una petición en lenguaje natural antes de iniciar la partida en Umamusume "
            "(ej. 'necesito entrenar para padre una Oguri Cap de Tierra, Larga y Pace Chaser') y genera el perfil estructurado "
            "con pesos de stats, umbrales de chispas 3★ y mazo recomendado en uma_run_profile.json."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "instruccion": {
                    "type": "string",
                    "description": "Instrucción de entrenamiento (personaje, objetivo ace/padre, distancia, terreno y estrategia).",
                },
            },
            "required": ["instruccion"],
            "additionalProperties": False,
        },
    },
    {
        "name": "analizar_turno_umamusume",
        "description": (
            "Captura la ventana de Umamusume (Steam o Google Play Games PC), normaliza el viewport 9:16 y evalúa el turno actual "
            "(entrenamiento con rainbow/hints, eventos o selección de padres) ejecutando la acción asistida en pantalla."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "modo_ejecucion": {
                    "type": "string",
                    "enum": ["asistir", "recomendar"],
                    "default": "asistir",
                    "description": "Modo de operación: 'asistir' (por defecto, ejecuta clic asistido con pydirectinput) o 'recomendar' (solo devuelve sugerencia).",
                },
                "max_pasos": {
                    "type": "integer",
                    "default": 4,
                    "description": "Número máximo de pasos encadenados automáticos en modo asistir (1 a 4). Por defecto 4 para avanzar por Home, modales y skills hasta entrenamiento.",
                },
            },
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
    {
        "name": "abrir_aplicacion_o_juego",
        "description": "Abre un juego o aplicación de escritorio buscando en alias o accesos directos (.lnk/.url).",
        "parameters": {
            "type": "object",
            "properties": {
                "nombre": {"type": "string", "description": "Nombre del juego o aplicación a abrir."},
            },
            "required": ["nombre"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ejecutar_comando_sistema",
        "description": "Ejecuta un comando controlado en CMD o PowerShell (estándar o administrador) con lista negra.",
        "parameters": {
            "type": "object",
            "properties": {
                "comando": {"type": "string", "description": "Comando a ejecutar."},
                "shell": {"type": "string", "description": "'powershell' o 'cmd'."},
                "admin": {"type": "boolean", "description": "Si requiere elevación UAC."},
            },
            "required": ["comando"],
            "additionalProperties": False,
        },
    },
    {
        "name": "iniciar_modo_jugador",
        "description": "Inicia el agente jugador autónomo o copiloto sobre la ventana de un juego.",
        "parameters": {
            "type": "object",
            "properties": {
                "juego": {"type": "string", "description": "Nombre del juego objetivo."},
                "modo": {"type": "string", "description": "'autonomous' o 'copilot_only'."},
            },
            "required": ["juego"],
            "additionalProperties": False,
        },
    },
    {
        "name": "detener_modo_jugador",
        "description": "Detiene inmediatamente el bucle de control autónomo del juego.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": [],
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


def _is_system_blocked(path: Path) -> bool:
    lower = str(path.resolve()).lower()
    return any(lower.startswith(prefix) for prefix in BLOCKED_SYS_PREFIXES)


def is_sensitive_path(path: Path) -> bool:
    try:
        resolved = path.resolve()
    except Exception:
        resolved = path
    name = resolved.name.lower()
    parts = [p.lower() for p in resolved.parts]
    if name == "config" and ".git" in parts:
        return True
    if name.startswith(".env"):
        return True
    if name.endswith(".key") or name.endswith(".pem"):
        return True
    if "secret" in name or "credential" in name:
        return True
    return False


def _get_allowed_read_roots() -> list[Path]:
    roots = [ROOT_DIR.resolve(), WORKSPACE_DIR.resolve(), WORKSPACE_ROOT.resolve()]
    for p in (
        Path.home() / "Documents",
        Path.home() / "Documents" / "GitHub",
        Path.home() / "OneDrive" / "Documents",
        Path.home() / "OneDrive" / "Documents" / "GitHub",
        Path.home() / "OneDrive" / "Documentos",
        Path.home() / "OneDrive" / "Documentos" / "GitHub",
    ):
        if p.exists():
            roots.append(p.resolve())
    return roots


def resolve_read_path(rel_or_path: str | Path) -> Path | None:
    raw = str(rel_or_path or ".").strip()
    if not raw:
        return None
    cleaned = re.sub(r"^(?:la\s+|el\s+)?(?:carpeta|directorio|folder)\s+", "", raw, flags=re.IGNORECASE).strip()
    variants = [raw] if raw == cleaned else [cleaned, raw]
    for variant in variants:
        p = Path(variant).expanduser()
        if not p.is_absolute():
            candidate = (WORKSPACE_ROOT / variant).resolve()
            if not candidate.exists():
                for root in _get_allowed_read_roots():
                    maybe = (root / variant).resolve()
                    if maybe.exists():
                        candidate = maybe
                        break
            resolved = candidate
        else:
            resolved = p.resolve()

        if _is_system_blocked(resolved) or is_sensitive_path(resolved):
            continue

        allowed_roots = _get_allowed_read_roots()
        if any(resolved == r or resolved.is_relative_to(r) for r in allowed_roots):
            return resolved
    return None


def resolve_write_path(rel_or_path: str | Path) -> Path | None:
    raw = str(rel_or_path).strip().lstrip("/\\")
    if not raw:
        return None
    ws_dir = WORKSPACE_DIR.resolve()
    p = Path(raw).expanduser()
    resolved = p.resolve() if p.is_absolute() else (ws_dir / raw).resolve()
    if _is_system_blocked(resolved) or is_sensitive_path(resolved):
        return None
    if resolved == ws_dir or resolved.is_relative_to(ws_dir):
        return resolved
    return None


def write_file(ruta_relativa: str, contenido: str) -> dict[str, Any]:
    target = resolve_write_path(ruta_relativa)
    if target is None:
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


def sanitize_output(text: str) -> str:
    if not text:
        return text
    text = re.sub(r"\bAIza[0-9A-Za-z\-_]{35}\b", "[REDACTED]", text)
    text = re.sub(r"\bsk-[0-9A-Za-z\-_]{20,}\b", "[REDACTED]", text)
    pattern = r"(?i)\b(password|passwd|pass|pwd|secret|token|api_key|apikey|access_token|private_key)\s*[:=]\s*([\"'][^\"'\r\n]+[\"']|[^\s,;]+)"
    text = re.sub(pattern, r"\1=[REDACTED]", text)
    return text


def read_file_safe(ruta: str | Path, max_caracteres: int = 12000) -> dict[str, Any]:
    target = resolve_read_path(ruta)
    if target is None:
        return {
            "ok": False,
            "error": "Lectura rechazada: ruta no autorizada o archivo sensible.",
        }
    if not target.exists() or not target.is_file():
        return {"ok": False, "error": "El archivo no existe o no es válido."}
    raw_text = target.read_text(encoding="utf-8", errors="ignore")[:max_caracteres]
    return {
        "ok": True,
        "ruta": str(target.resolve()),
        "contenido": sanitize_output(raw_text),
    }


def delete_file(ruta_relativa: str) -> dict[str, Any]:
    target = resolve_write_path(ruta_relativa)
    if target is None:
        return {
            "ok": False,
            "error": "Ruta rechazada: solo se permite borrar dentro de ./workspace_proyectos/.",
        }
    if not target.exists():
        return {"ok": False, "error": "El archivo a borrar no existe."}
    if target.is_dir():
        return {"ok": False, "error": "Solo se permite borrar archivos, no directorios."}
    target.unlink()
    return {"ok": True, "eliminado": str(target.resolve())}


def open_file_safe(ruta: str | Path) -> dict[str, Any]:
    target = resolve_read_path(ruta)
    if target is None:
        return {
            "ok": False,
            "error": "Apertura rechazada: ruta no autorizada o archivo sensible.",
        }
    if not target.exists():
        return {"ok": False, "error": "El archivo o directorio no existe."}
    try:
        os.startfile(str(target))
        return {"ok": True, "abierto": str(target)}
    except OSError as exc:
        return {"ok": False, "error": f"No se pudo abrir '{target}': {exc}"}


def crear_archivo_proyecto(ruta_relativa: str, contenido: str) -> dict[str, Any]:
    """Genera un archivo dentro de ./workspace_proyectos/ bloqueando path traversal."""
    return write_file(ruta_relativa, contenido)


def git_repo_safe(accion: str, archivos: list[str] | None = None, mensaje: str = "") -> dict[str, Any]:
    allowed_actions = {"status", "diff", "add", "commit", "push"}
    act = (accion or "").strip().lower()
    if act not in allowed_actions:
        return {
            "ok": False,
            "error": f"Acción '{accion}' no permitida. Solo se permite: status, diff, add, commit, push.",
        }

    repo_root = WORKSPACE_ROOT.resolve()
    if not (repo_root / ".git").exists() and (ROOT_DIR / ".git").exists():
        repo_root = ROOT_DIR.resolve()

    if act == "status":
        cmd = ["git", "status", "-s"]

    elif act == "diff":
        cmd = ["git", "diff"]
        if archivos:
            validated: list[str] = []
            for f in archivos:
                p = resolve_read_path(f)
                if p is None or is_sensitive_path(p):
                    return {"ok": False, "error": f"Archivo no permitido o sensible: {f}"}
                validated.append(str(p))
            cmd.extend(["--", *validated])

    elif act == "add":
        if not archivos:
            return {"ok": False, "error": "Debe especificar al menos un archivo para 'add'."}
        validated: list[str] = []
        for f in archivos:
            p = resolve_read_path(f)
            if p is None or is_sensitive_path(p):
                return {"ok": False, "error": f"Archivo sensible o no permitido rechazado: {f}"}
            validated.append(str(p))
        cmd = ["git", "add", "--", *validated]

    elif act == "commit":
        msg = mensaje.strip()
        if not msg:
            return {"ok": False, "error": "El mensaje de commit no puede estar vacío."}
        cmd = ["git", "commit", "-m", msg]

    elif act == "push":
        if (archivos and any(a in ("--force", "-f") for a in archivos)) or "--force" in mensaje or "-f" in mensaje:
            return {"ok": False, "error": "Push forzado (--force / -f) prohibido."}
        cmd = ["git", "push", "origin", "main"]

    try:
        timeout_sec = 35 if act == "push" else 15
        res = subprocess.run(
            cmd,
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            shell=False,
            timeout=timeout_sec,
        )
        return {
            "ok": res.returncode == 0,
            "accion": act,
            "stdout": res.stdout.strip(),
            "stderr": res.stderr.strip(),
            "codigo_salida": res.returncode,
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "La operación de git superó el tiempo límite de 15 segundos."}
    except Exception as exc:
        return {"ok": False, "error": f"Error al ejecutar git: {exc}"}


def configurar_perfil_umamusume(instruccion: str) -> dict[str, Any]:
    from dataclasses import asdict
    from .uma_knowledge import parse_user_instruction

    profile = parse_user_instruction(instruccion)
    return {
        "ok": True,
        "perfil": asdict(profile),
        "mensaje": f"Perfil de entrenamiento configurado para {profile.character} ({profile.strategy}, {profile.distance}, {profile.surface}) - Objetivo: {profile.objective}.",
    }


def analizar_turno_umamusume(
    modo_ejecucion: str = "asistir",
    modo: str = "asistir",
    max_pasos: int = 4,
    copilot: Any = None,
) -> dict[str, Any]:
    modo_final = modo if modo != "asistir" else modo_ejecucion
    if copilot is not None:
        return copilot.analizar_turno_umamusume(modo_ejecucion=modo_final, max_pasos=max_pasos)
    from .game_copilot import GameCopilot
    cop = GameCopilot()
    return cop.analizar_turno_umamusume(modo_ejecucion=modo_final, max_pasos=max_pasos)


def _resolve_in_workspace(rel_or_path: str, for_write: bool = False) -> Path | None:
    if for_write:
        return resolve_write_path(rel_or_path)
    return resolve_read_path(rel_or_path)


SEARCH_CACHE: dict[str, tuple[float, list[dict[str, str]]]] = {}
SEARCH_CACHE_TTL = 900.0
_SEARCH_CACHE_LOCK = threading.Lock()


def _duckduckgo_html_search(consulta: str, max_results: int = 3) -> list[dict[str, str]]:
    max_results = max(1, min(max_results, 3))
    key = " ".join(consulta.lower().split())
    now = time.monotonic()
    with _SEARCH_CACHE_LOCK:
        cached = SEARCH_CACHE.get(key)
        if cached and now - cached[0] < SEARCH_CACHE_TTL:
            return cached[1][:max_results]
    results = _duckduckgo_fetch(consulta, max_results)
    if results:
        with _SEARCH_CACHE_LOCK:
            SEARCH_CACHE[key] = (now, results)
    return results


def _duckduckgo_fetch(consulta: str, max_results: int) -> list[dict[str, str]]:
    """Búsqueda web gratuita sin API key vía DuckDuckGo HTML."""
    url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote_plus(consulta)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    )
    with urllib.request.urlopen(req, timeout=4) as resp:
        html = resp.read().decode("utf-8", errors="ignore")

    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', html, flags=re.DOTALL)
    titles = re.findall(r'class="result__a"[^>]*>(.*?)</a>', html, flags=re.DOTALL)
    results = []
    for title, snippet in zip(titles[:max_results], snippets[:max_results]):
        clean_title = re.sub(r"<[^>]+>", "", title).strip()
        clean_snippet = re.sub(r"<[^>]+>", "", snippet).strip()
        if clean_title or clean_snippet:
            results.append({"titulo": clean_title[:140], "resumen": clean_snippet[:140]})
    return results




DANGEROUS_PATTERNS = (
    "format ",
    "diskpart",
    "remove-item -recurse",
    "rd /s",
    "del /f /s",
    "reg delete",
    "shutdown /s",
)


def _find_shortcut(query: str) -> Path | None:
    q = query.strip().lower()
    if not q:
        return None
    search_roots = [
        Path(os.path.expandvars(r"%USERPROFILE%\Desktop")),
        Path(r"C:\Users\Public\Desktop"),
        Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs")),
        Path(r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs"),
    ]
    for root in search_roots:
        if not root.exists():
            continue
        for ext in ("*.lnk", "*.url"):
            for item in root.rglob(ext):
                if q in item.stem.lower():
                    return item
    return None


def abrir_aplicacion_o_juego(nombre: str) -> dict[str, Any]:
    """Busca coincidencias en APP_ALIASES, accesos directos o carpetas y abre con explorer/startfile."""
    raw = nombre.strip()
    if not raw:
        return {"ok": False, "error": "Nombre de aplicación o juego vacío."}

    clean = re.sub(r"^(?:la\s+|el\s+)?(?:carpeta|directorio|folder)\s+", "", raw, flags=re.IGNORECASE).strip()
    for cand in (raw, clean):
        target_dir = resolve_read_path(cand)
        if target_dir is not None and target_dir.exists() and target_dir.is_dir():
            try:
                subprocess.Popen(["explorer", str(target_dir)])
                return {"ok": True, "mensaje": f"Abriendo carpeta {target_dir}."}
            except Exception as exc:
                return {"ok": False, "error": f"No se pudo abrir la carpeta '{target_dir}': {exc}"}

    if "\\" in raw or "/" in raw or raw.startswith("~") or Path(raw).exists():
        open_res = open_file_safe(raw)
        if open_res.get("ok"):
            return {"ok": True, "mensaje": f"Abriendo {raw}."}
        if "rechazada" in open_res.get("error", ""):
            return open_res

    key = raw.lower()
    shortcut = _find_shortcut(raw)
    if shortcut is not None:
        os.startfile(str(shortcut))
        return {"ok": True, "mensaje": f"Abriendo {shortcut.stem}."}

    target = APP_ALIASES.get(key)
    if target is None:
        for alias_k, alias_v in APP_ALIASES.items():
            if alias_k in key or key in alias_k:
                target = alias_v
                break

    if target:
        try:
            os.startfile(target)
            return {"ok": True, "mensaje": f"Abriendo {raw}."}
        except OSError as exc:
            return {"ok": False, "error": f"No se pudo abrir {target}: {exc}"}

    return {"ok": False, "error": f"No encontré '{raw}' en alias ni en accesos directos."}


def ejecutar_comando_sistema(
    comando: str,
    shell: str = "powershell",
    admin: bool = False,
    from_telegram: bool = False,
    chat_id: int | str | None = None,
) -> dict[str, Any]:
    """Ejecuta comandos CMD/PowerShell con lista negra y soporte opcional de elevación UAC."""
    if os.getenv("ENABLE_SYSTEM_COMMANDS", "true").strip().lower() not in ("1", "true", "yes", "on"):
        return {"ok": False, "error": "ENABLE_SYSTEM_COMMANDS está deshabilitado en .env."}

    if from_telegram:
        allow_tg = os.getenv("TELEGRAM_ALLOW_ADMIN_CMD", "false").strip().lower() in ("1", "true", "yes", "on")
        admin_chat = os.getenv("TELEGRAM_ADMIN_CHAT_ID", "").strip()
        if not allow_tg or not admin_chat or str(chat_id or "").strip() != admin_chat:
            return {"ok": False, "error": "Comando bloqueado: Telegram no autorizado para comandos de sistema."}

    cmd_clean = comando.strip()
    if not cmd_clean:
        return {"ok": False, "error": "Comando vacío."}

    low = cmd_clean.lower()
    for pattern in DANGEROUS_PATTERNS:
        if pattern in low:
            return {
                "ok": False,
                "requires_confirmation": True,
                "error": f"Comando bloqueado por patrón peligroso ('{pattern.strip()}'). Requiere confirmación manual.",
            }

    use_cmd = shell.strip().lower() == "cmd"
    if not admin:
        args = ["cmd.exe", "/c", cmd_clean] if use_cmd else ["powershell.exe", "-NoProfile", "-Command", cmd_clean]
        try:
            res = subprocess.run(args, capture_output=True, text=True, timeout=30)
            out = (res.stdout or "").strip()
            err = (res.stderr or "").strip()
            combined = "\n".join(p for p in (out, err) if p)
            if len(combined) > 1800:
                combined = combined[:1800] + "\n...[salida truncada]"
            return {"ok": res.returncode == 0, "returncode": res.returncode, "salida": combined or "(sin salida)"}
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "Tiempo de espera agotado (30s)."}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    if is_admin:
        args = ["cmd.exe", "/c", cmd_clean] if use_cmd else ["powershell.exe", "-NoProfile", "-Command", cmd_clean]
        res = subprocess.run(args, capture_output=True, text=True, timeout=30)
        combined = "\n".join(p for p in ((res.stdout or "").strip(), (res.stderr or "").strip()) if p)
        return {"ok": res.returncode == 0, "returncode": res.returncode, "salida": combined[:1800] or "(sin salida)"}

    fd, out_path = tempfile.mkstemp(prefix="agnes_admin_", suffix=".log")
    os.close(fd)
    log_file = Path(out_path)
    inner = f"cmd /c {cmd_clean}" if use_cmd else cmd_clean
    ps_script = f"& {{ {inner} }} *> '{log_file}'"
    rc = ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        "powershell.exe",
        f'-NoProfile -ExecutionPolicy Bypass -Command "{ps_script}"',
        None,
        0,
    )
    if rc <= 32:
        log_file.unlink(missing_ok=True)
        return {"ok": False, "error": f"Elevación UAC cancelada o fallida (código {rc})."}

    for _ in range(30):
        time.sleep(0.3)
        if log_file.exists() and log_file.stat().st_size > 0:
            break
    output = log_file.read_text(encoding="utf-8", errors="ignore").strip()
    log_file.unlink(missing_ok=True)
    return {"ok": True, "elevated": True, "salida": output[:1800] or "Comando elevado ejecutado."}


def iniciar_modo_jugador(
    copilot: Any,
    juego: str,
    modo: str = "autonomous",
    on_voice: Any = None,
    on_game_state: Any = None,
) -> dict[str, Any]:
    """Inicia el bucle de juego autónomo o copiloto sobre la ventana objetivo."""
    res = copilot.start_autonomous_loop(juego, mode=modo, on_voice=on_voice)
    if res.get("ok") and on_game_state:
        on_game_state(True)
    return res


def detener_modo_jugador(
    copilot: Any,
    on_voice: Any = None,
    on_game_state: Any = None,
) -> dict[str, Any]:
    """Detiene inmediatamente el bucle de control del juego."""
    res = copilot.stop_autonomous_loop(on_voice=on_voice)
    if on_game_state:
        on_game_state(False)
    return res
