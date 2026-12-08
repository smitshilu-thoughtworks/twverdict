"""Redaction applied before anything is written to disk or into the dashboard.

``fields`` are record keys (dotted paths for nested objects) whose values are
replaced wholesale. ``patterns`` are regexes applied to every string written
(inputs, reasoning, raw responses) - e.g. emails or account numbers.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from twverdict.config.schema import RedactConfig


class Redactor:
    def __init__(self, cfg: RedactConfig | None = None):
        cfg = cfg or RedactConfig()
        self.fields = [f.split(".") for f in cfg.fields]
        self.patterns = [re.compile(p) for p in cfg.patterns]
        self.replacement = cfg.replacement
        self._field_values: set[str] = set()

    @property
    def active(self) -> bool:
        return bool(self.fields or self.patterns)

    def text(self, value: str | None) -> str | None:
        if value is None or not self.active:
            return value
        # Values of redacted fields are also scrubbed wherever they appear verbatim
        # (e.g. echoed back inside a rendered input or model reasoning).
        for v in sorted(self._field_values, key=len, reverse=True):
            value = value.replace(v, self.replacement)
        for p in self.patterns:
            value = p.sub(self.replacement, value)
        return value

    def record(self, record: dict[str, Any]) -> dict[str, Any]:
        if not self.active:
            return record
        out = copy.deepcopy(record)
        for path in self.fields:
            node: Any = out
            for key in path[:-1]:
                node = node.get(key) if isinstance(node, dict) else None
                if node is None:
                    break
            if isinstance(node, dict) and path[-1] in node:
                original = node[path[-1]]
                if isinstance(original, str) and len(original) >= 3:
                    self._field_values.add(original)
                node[path[-1]] = self.replacement
        return self.deep(out)

    def deep(self, obj: Any) -> Any:
        if not self.active:
            return obj
        if isinstance(obj, str):
            return self.text(obj)
        if isinstance(obj, dict):
            return {k: self.deep(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.deep(v) for v in obj]
        return obj
