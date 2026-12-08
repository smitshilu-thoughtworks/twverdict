"""Run directories: ``<storage>/runs/<run-id>/``.

Layout of one run:
  manifest.json      run id, command, status, timestamps, hashes, models, baseline
  config.yaml        effective config snapshot (secrets stay as ${VAR} placeholders)
  prompt.txt         exact prompt template (system + user)
  results.jsonl      one line per (record, judge) call - also the resume checkpoint
  raw/responses.jsonl raw provider responses (redacted)
  records.jsonl      one line per record: input, expected, predicted, outcome, verdicts
  metrics.json       machine-readable metrics (what CI reads)
  dashboard.html     self-contained dashboard
  labelled.jsonl     judge label mode: records that reached consensus
  no_consensus.jsonl judge label mode: records that did not
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class RunNotFoundError(LookupError):
    pass


def utcnow() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "suite"


class RunDir:
    def __init__(self, path: Path):
        self.path = path

    @property
    def id(self) -> str:
        return self.path.name

    def file(self, name: str) -> Path:
        return self.path / name

    def exists(self, name: str) -> bool:
        return (self.path / name).exists()

    def write_text(self, name: str, text: str) -> Path:
        p = self.path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(p)
        return p

    def write_json(self, name: str, data: Any) -> Path:
        return self.write_text(name, json.dumps(data, indent=2, default=str, ensure_ascii=False))

    def write_jsonl(self, name: str, rows: list[dict[str, Any]]) -> Path:
        return self.write_text(
            name, "".join(json.dumps(r, default=str, ensure_ascii=False) + "\n" for r in rows)
        )

    def read_text(self, name: str) -> str:
        return (self.path / name).read_text(encoding="utf-8")

    def read_json(self, name: str) -> Any:
        return json.loads(self.read_text(name))

    def read_jsonl(self, name: str) -> list[dict[str, Any]]:
        p = self.path / name
        if not p.exists():
            return []
        return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line]

    @property
    def manifest(self) -> dict[str, Any]:
        return self.read_json("manifest.json")

    def update_manifest(self, **fields: Any) -> dict[str, Any]:
        data = self.manifest if self.exists("manifest.json") else {}
        data.update(fields)
        self.write_json("manifest.json", data)
        return data


class RunStore:
    def __init__(self, root: Path):
        self.root = root
        self.runs_dir = root / "runs"

    def new_run_id(self, suite: str, config_hash: str) -> str:
        stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        base = f"{stamp}-{slugify(suite)}-{config_hash[:6]}"
        run_id, n = base, 1
        while (self.runs_dir / run_id).exists():
            n += 1
            run_id = f"{base}-{n}"
        return run_id

    def create(self, run_id: str) -> RunDir:
        path = self.runs_dir / run_id
        path.mkdir(parents=True, exist_ok=True)
        return RunDir(path)

    def list(self) -> list[RunDir]:
        if not self.runs_dir.exists():
            return []
        return sorted(
            (RunDir(p) for p in self.runs_dir.iterdir() if (p / "manifest.json").exists()),
            key=lambda r: r.id,
        )

    def resolve(self, ref: str) -> RunDir:
        """Accept a run id, a unique id prefix, 'latest', or a path to a run directory."""
        candidate = Path(ref).expanduser()
        if (candidate / "manifest.json").exists():
            return RunDir(candidate.resolve())
        runs = self.list()
        if ref == "latest":
            if not runs:
                raise RunNotFoundError(f"no runs under {self.runs_dir}")
            return runs[-1]
        exact = [r for r in runs if r.id == ref]
        if exact:
            return exact[0]
        matches = [r for r in runs if r.id.startswith(ref)]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise RunNotFoundError(f"run reference '{ref}' is ambiguous: {[r.id for r in matches]}")
        raise RunNotFoundError(f"run '{ref}' not found under {self.runs_dir}")
