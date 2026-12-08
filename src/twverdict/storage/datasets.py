"""Load input records from JSONL, JSON or CSV - or from a previous judge run.

``data.from_run`` points eval at the gold set a ``judge label`` run produced, so
the label -> iterate loop needs no manual file copying.
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from twverdict.config.schema import DataConfig
from twverdict.storage.runs import RunStore


class DataError(ValueError):
    pass


@dataclass
class Record:
    id: str
    fields: dict[str, Any]
    input_text: str
    gold: str | None = None
    prediction: str | None = None


def _read_rows(path: Path, fmt: str) -> list[dict[str, Any]]:
    if not path.exists():
        raise DataError(f"data file not found: {path}")
    if fmt == "auto":
        fmt = {".jsonl": "jsonl", ".ndjson": "jsonl", ".json": "json", ".csv": "csv"}.get(
            path.suffix.lower(), "jsonl"
        )
    if fmt == "jsonl":
        rows = []
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise DataError(f"{path}:{n}: invalid JSON ({exc.msg})") from exc
        return rows
    if fmt == "json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("records"), list):
            data = data["records"]
        if not isinstance(data, list):
            raise DataError(f"{path}: expected a list of objects (or {{'records': [...]}})")
        return data
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def resolve_data_source(
    cfg: DataConfig, base_dir: Path, store: RunStore
) -> tuple[Path, DataConfig]:
    """Return the file to read and the effective data config (from_run fills label_field)."""
    if cfg.path:
        p = Path(cfg.path).expanduser()
        return (p if p.is_absolute() else base_dir / p), cfg
    if cfg.from_run == "latest":
        gold_runs = [r for r in store.list() if r.exists("labelled.jsonl")]
        if not gold_runs:
            raise DataError(f"data.from_run: no 'judge label' runs under {store.runs_dir}")
        run = gold_runs[-1]
    else:
        run = store.resolve(cfg.from_run or "")
    if not run.exists("labelled.jsonl"):
        raise DataError(f"run {run.id} has no labelled.jsonl (only 'judge label' runs produce one)")
    manifest = run.manifest
    updates: dict[str, Any] = {}
    if cfg.label_field is None:
        updates["label_field"] = manifest.get("label_field", "label")
    if manifest.get("id_field") and cfg.id_field == "id":
        updates["id_field"] = manifest["id_field"]
    return run.file("labelled.jsonl"), cfg.model_copy(update=updates)


def load_records(
    cfg: DataConfig,
    base_dir: Path,
    store: RunStore,
    *,
    need_gold: bool = False,
    need_prediction: bool = False,
) -> tuple[list[Record], DataConfig, Path]:
    path, cfg = resolve_data_source(cfg, base_dir, store)
    rows = _read_rows(path, cfg.format)
    if cfg.limit:
        rows = rows[: cfg.limit]
    if not rows:
        raise DataError(f"{path}: no records")
    if need_gold and not cfg.label_field:
        raise DataError("data.label_field is required (the column holding the gold label)")
    if need_prediction and not cfg.prediction_field:
        raise DataError("data.prediction_field is required in score mode")

    has_ids = any(cfg.id_field in r for r in rows)
    records: list[Record] = []
    seen: set[str] = set()
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise DataError(f"{path}: record {n} is not an object")
        if has_ids:
            if cfg.id_field not in row:
                raise DataError(f"{path}: record {n} has no '{cfg.id_field}' field")
            rid = str(row[cfg.id_field])
        else:
            rid = str(n)
        if rid in seen:
            raise DataError(f"{path}: duplicate record id '{rid}'")
        seen.add(rid)
        missing = [f for f in cfg.input_fields if f not in row]
        if missing:
            raise DataError(f"{path}: record '{rid}' is missing input field(s) {missing}")
        if len(cfg.input_fields) == 1:
            text = str(row[cfg.input_fields[0]])
        else:
            text = "\n".join(f"{f}: {row[f]}" for f in cfg.input_fields)
        gold = row.get(cfg.label_field) if cfg.label_field else None
        pred = row.get(cfg.prediction_field) if cfg.prediction_field else None
        records.append(
            Record(
                id=rid,
                fields=row,
                input_text=text,
                gold=str(gold) if gold not in (None, "") else None,
                prediction=str(pred) if pred not in (None, "") else None,
            )
        )
    return records, cfg, path
