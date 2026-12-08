"""Turn a model response into one label from the configured label set - or a parse failure.

A parse failure is a first-class outcome: it is never guessed into the closest
label. The heuristics here are deliberately conservative.

Modes:
  label  - the whole response (trimmed of quotes/markdown/punctuation) must be a label
  json   - a JSON object (optionally inside a ```json fence) with ``json_field``
  regex  - ``regex`` with a named group ``label`` (or group 1)
  auto   - json, then label, then a "Label: X" line, then the last line
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from twverdict.config.schema import ParseConfig

_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)
_LABEL_LINE = re.compile(
    r"^\s*(?:final\s+)?(?:label|answer|category|class|classification)\s*[:=]\s*(.+?)\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_TRIM = " \t\r\n\"'`*_.,;:!()[]{}"


@dataclass
class ParseResult:
    label: str | None
    reasoning: str | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.label is not None


class LabelMatcher:
    def __init__(self, labels: list[str], case_sensitive: bool):
        self.case_sensitive = case_sensitive
        self._map = {self._key(lbl): lbl for lbl in labels}

    def _key(self, s: str) -> str:
        s = s.strip(_TRIM)
        return s if self.case_sensitive else s.casefold()

    def match(self, s: Any) -> str | None:
        if not isinstance(s, str):
            return None
        return self._map.get(self._key(s))


def _extract_json(text: str) -> dict[str, Any] | None:
    candidates = [m.group(1) for m in _FENCE.finditer(text)]
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for c in candidates:
        try:
            value = json.loads(c)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None


def parse_response(text: str, labels: list[str], cfg: ParseConfig) -> ParseResult:
    matcher = LabelMatcher(labels, cfg.case_sensitive)
    text = text or ""
    if not text.strip():
        return ParseResult(None, None, "empty response")

    if cfg.mode == "regex":
        m = re.search(cfg.regex or "", text, re.DOTALL)
        if not m:
            return ParseResult(None, text, "regex did not match")
        raw = m.group("label") if "label" in m.re.groupindex else m.group(1 if m.re.groups else 0)
        label = matcher.match(raw)
        return ParseResult(label, text, None if label else f"'{raw}' is not a configured label")

    if cfg.mode in ("json", "auto"):
        obj = _extract_json(text)
        if obj is not None and cfg.json_field in obj:
            raw = obj[cfg.json_field]
            reasoning = obj.get(cfg.reasoning_field)
            reasoning = reasoning if isinstance(reasoning, str) else None
            label = matcher.match(raw)
            if label:
                return ParseResult(label, reasoning)
            return ParseResult(None, reasoning, f"'{raw}' is not a configured label")
        if cfg.mode == "json":
            return ParseResult(None, text, f"no JSON object with field '{cfg.json_field}'")

    label = matcher.match(text)
    if label:
        return ParseResult(label, None)
    if cfg.mode == "label":
        return ParseResult(None, text, "response is not exactly one configured label")

    # auto: explicit "Label: X" line (last one wins), then the final non-empty line.
    lines = _LABEL_LINE.findall(text)
    if lines:
        label = matcher.match(lines[-1])
        if label:
            return ParseResult(label, text)
    last = next((ln for ln in reversed(text.strip().splitlines()) if ln.strip()), "")
    label = matcher.match(last)
    if label:
        return ParseResult(label, text)
    return ParseResult(None, text, "could not find a configured label in the response")
