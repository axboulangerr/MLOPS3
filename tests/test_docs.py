"""Page README : découverte des README et rendu Markdown sûr."""
from __future__ import annotations

from app.api.routes.docs import _render, find_readmes


def test_find_readmes_skips_tools_and_data(tmp_path):
    (tmp_path / "README.md").write_text("# Racine\n")
    (tmp_path / "frontend").mkdir()
    (tmp_path / "frontend" / "README.md").write_text("# Front\n")
    (tmp_path / "app" / "data" / "lot3").mkdir(parents=True)
    (tmp_path / "app" / "data" / "README.md").write_text("# Données\n")
    (tmp_path / "app" / "data" / "lot3" / "README.md").write_text("# Ignoré\n")
    for skipped in (".pytest_cache", "node_modules", "storage"):
        (tmp_path / skipped).mkdir()
        (tmp_path / skipped / "README.md").write_text("# Ignoré\n")
    paths = [str(p.relative_to(tmp_path)) for p in find_readmes(tmp_path)]
    assert paths == ["README.md", "app/data/README.md", "frontend/README.md"]


def test_render_escapes_raw_html_and_keeps_tables(tmp_path):
    p = tmp_path / "README.md"
    p.write_text("# Titre\n\n<script>alert(1)</script>\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
    title, html = _render(str(p), p.stat().st_mtime)
    assert title == "Titre"
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<table>" in html
