"""Indexador semántico ligero local basado en SQLite FTS5 (BM25) para código y PDFs."""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from .config_loader import ROOT_DIR

load_dotenv(ROOT_DIR / ".env")


def _resolve_rag_db_path() -> Path:
    raw = os.getenv("RAG_DB_PATH", "").strip()
    if not raw:
        return ROOT_DIR / "memoria_rag.db"
    p = Path(raw)
    if not p.is_absolute():
        p = ROOT_DIR / p
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


RAG_DB_PATH = _resolve_rag_db_path()
INDEXABLE_EXTS = {".java", ".kt", ".py", ".ts", ".tsx", ".sql", ".md", ".pdf"}
SKIP_DIRS = {".git", "node_modules", "dist", "build", "__pycache__", ".venv", "venv"}


class LocalProjectRAG:
    """Índice local FTS5 por fragmentos con archivo y rango de líneas exactos."""

    def __init__(self, db_path: Path = RAG_DB_PATH) -> None:
        self.db_path = db_path
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                    ruta,
                    linea_inicio UNINDEXED,
                    linea_fin UNINDEXED,
                    contenido,
                    tokenize='unicode61'
                )
                """
            )
            conn.commit()

    def _extract_chunks(self, file_path: Path, rel_label: str) -> list[tuple[str, int, int, str]]:
        ext = file_path.suffix.lower()
        chunks: list[tuple[str, int, int, str]] = []

        if ext == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(file_path))
            for idx, page in enumerate(reader.pages, 1):
                text = (page.extract_text() or "").strip()
                if text:
                    chunks.append((rel_label, idx, idx, text[:4000]))
            return chunks

        try:
            raw = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            raw = file_path.read_text(encoding="latin-1", errors="replace")

        lines = raw.splitlines()
        window = 40
        step = 30
        for start in range(0, max(1, len(lines)), step):
            end = min(len(lines), start + window)
            block = "\n".join(lines[start:end]).strip()
            if block:
                chunks.append((rel_label, start + 1, end, block))
            if end >= len(lines):
                break
        return chunks

    def index_folder(self, folder: Path, base_root: Path) -> dict[str, Any]:
        """Indexa todos los archivos de código y PDFs dentro de `folder`."""
        if not folder.exists() or not folder.is_dir():
            return {"ok": False, "error": f"Carpeta no válida: {folder}"}

        indexed_files = 0
        total_chunks = 0

        with sqlite3.connect(self.db_path) as conn:
            for path in folder.rglob("*"):
                if any(part in SKIP_DIRS for part in path.parts):
                    continue
                if not path.is_file() or path.suffix.lower() not in INDEXABLE_EXTS:
                    continue
                try:
                    rel_label = str(path.relative_to(base_root)).replace("\\", "/")
                except ValueError:
                    rel_label = str(path)

                conn.execute("DELETE FROM chunks_fts WHERE ruta = ?", (rel_label,))
                try:
                    chunks = self._extract_chunks(path, rel_label)
                except Exception:
                    continue

                if chunks:
                    conn.executemany(
                        "INSERT INTO chunks_fts (ruta, linea_inicio, linea_fin, contenido) VALUES (?, ?, ?, ?)",
                        chunks,
                    )
                    indexed_files += 1
                    total_chunks += len(chunks)
            conn.commit()

        return {
            "ok": True,
            "archivos_indexados": indexed_files,
            "fragmentos": total_chunks,
            "carpeta": str(folder),
        }

    def search(self, query: str, limit: int = 6) -> dict[str, Any]:
        """Busca fragmentos relevantes usando BM25 en SQLite FTS5."""
        tokens = re.findall(r"[a-zA-Z0-9_áéíóúÁÉÍÓÚñÑ]+", query)
        if not tokens:
            return {"ok": False, "error": "Consulta vacía para búsqueda RAG."}

        fts_query = " OR ".join(f'"{t}"' for t in tokens[:10])
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                """
                SELECT ruta, linea_inicio, linea_fin, contenido
                FROM chunks_fts
                WHERE chunks_fts MATCH ?
                ORDER BY bm25(chunks_fts)
                LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()

        results = [
            {
                "archivo": r["ruta"],
                "linea_inicio": r["linea_inicio"],
                "linea_fin": r["linea_fin"],
                "fragmento": r["contenido"][:1200],
            }
            for r in rows
        ]
        return {"ok": True, "total": len(results), "resultados": results}
