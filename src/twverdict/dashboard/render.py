"""Render dashboard data into ONE self-contained HTML file.

No server, no CDN, no external assets: CSS and JS are inlined and the data is
embedded as a JSON script tag, so the file can be emailed, committed, or opened
from a client laptop with no network.
"""

from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Any

from twverdict.dashboard.model import build_compare_dashboard, build_run_dashboard
from twverdict.storage.runs import RunDir, RunStore


def _asset(name: str) -> str:
    return resources.files("twverdict.dashboard").joinpath("assets", name).read_text(encoding="utf-8")


def _safe_json(data: Any) -> str:
    # Escape sequences that could terminate the <script> element or open a comment.
    return (
        json.dumps(data, default=str, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace(" ", "\\u2028")
        .replace(" ", "\\u2029")
    )


def _escape_html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render_html(data: dict[str, Any]) -> str:
    title = f"twverdict · {data['run']['manifest'].get('run_id', 'run')}"
    if data["kind"] == "compare" and data.get("baseline"):
        title = f"twverdict · {data['run']['manifest']['run_id']} vs {data['baseline']['manifest']['run_id']}"
    return (
        _asset("template.html")
        .replace("{{TITLE}}", _escape_html(title))
        .replace("{{STYLE}}", _asset("style.css"))
        .replace("{{SCRIPT}}", _asset("app.js"))
        .replace("{{DATA}}", _safe_json(data))
    )


def render_run(run: RunDir, store: RunStore | None = None) -> Path:
    html = render_html(build_run_dashboard(run, store))
    return run.write_text("dashboard.html", html)


def render_compare(current: RunDir, baseline: RunDir, out: Path) -> Path:
    html = render_html(build_compare_dashboard(current, baseline))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out
