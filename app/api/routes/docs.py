"""Documentation du projet : tous les README, rendus en HTML pour la page README du front.

Le Markdown est rendu côté serveur (markdown-it, HTML brut désactivé : tout HTML présent dans
un README est échappé, jamais exécuté).
"""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter

from app.core.config import PROJECT_ROOT

router = APIRouter(tags=["docs"])

# Dossiers ignorés : outils, environnements, artefacts générés, et les lots d'images (des centaines de fichiers).
SKIP_DIRS = {"node_modules", "storage", "logs", "dist", "__pycache__", "mlruns"}
LOT_DIR = re.compile(r"^lot\d+$")


def find_readmes(root: Path = PROJECT_ROOT) -> list[Path]:
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames
                             if not d.startswith(".") and d not in SKIP_DIRS and not LOT_DIR.match(d))
        found += [Path(dirpath) / f for f in sorted(filenames) if re.match(r"(?i)^readme(\.md|\.markdown)?$", f)]
    # README racine d'abord, puis par chemin : chaque dossier est suivi de ses sous-dossiers.
    return sorted(found, key=lambda p: (p.parent != root, str(p.parent.relative_to(root)).lower()))


@lru_cache(maxsize=32)
def _render(path: str, mtime: float) -> tuple[str, str]:
    from markdown_it import MarkdownIt

    text = Path(path).read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^#\s+(.+)$", text, re.M)
    md = MarkdownIt("commonmark", {"html": False, "linkify": False}).enable("table").enable("strikethrough")
    return (m.group(1).strip() if m else Path(path).parent.name), md.render(text)


@router.get("/readmes")
def readmes() -> list[dict]:
    out = []
    for p in find_readmes():
        title, html = _render(str(p), p.stat().st_mtime)
        out.append({"path": str(p.relative_to(PROJECT_ROOT)), "title": title, "html": html})
    return out
