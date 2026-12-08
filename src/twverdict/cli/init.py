"""``twverdict init``: scaffold a commented starter suite."""

from __future__ import annotations

from importlib import resources
from pathlib import Path
from typing import Annotated

import typer

from twverdict.cli.common import out

FILES = {
    "starter.yaml": "twverdict.yaml",
    "classify.j2": "prompts/classify.j2",
    "sample.jsonl": "data/sample.jsonl",
}


def init_cmd(
    directory: Annotated[Path, typer.Argument(help="Where to create the suite.")] = Path("."),
    force: Annotated[bool, typer.Option("--force", help="Overwrite existing files.")] = False,
) -> None:
    """Scaffold a commented twverdict.yaml, a prompt template and sample data."""
    templates = resources.files("twverdict.config").joinpath("templates")
    targets = {src: directory / dst for src, dst in FILES.items()}
    existing = [str(p) for p in targets.values() if p.exists()]
    if existing and not force:
        out.print(f"[red]refusing to overwrite[/red] {', '.join(existing)} (use --force)")
        raise typer.Exit(2)
    for src, dst in targets.items():
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(templates.joinpath(src).read_text(encoding="utf-8"), encoding="utf-8")
        out.print(f"created {dst}")
    out.print("\nnext: export OPENAI_API_KEY=...  then  twverdict eval -c "
              f"{directory / 'twverdict.yaml'}")
