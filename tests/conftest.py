"""Shared fixtures. Nothing in the test suite touches a network: every HTTP call
goes through ``httpx.MockTransport`` driven by ``FakeLLM``."""

from __future__ import annotations

import json
import threading
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

LABELS = ["billing", "technical", "account", "other"]

RECORDS = [
    {"id": "r1", "text": "I was charged twice", "label": "billing", "pred": "billing", "email": "a@x.com"},
    {"id": "r2", "text": "the app crashes on start", "label": "technical", "pred": "technical", "email": "b@x.com"},
    {"id": "r3", "text": "change my profile email", "label": "account", "pred": "billing", "email": "c@x.com"},
    {"id": "r4", "text": "do you have an office in Berlin", "label": "other", "pred": "other", "email": "d@x.com"},
    {"id": "r5", "text": "refund my invoice please", "label": "billing", "pred": "billing", "email": "e@x.com"},
    {"id": "r6", "text": "website error 500", "label": "technical", "pred": "account", "email": "f@x.com"},
]

KEYWORDS = {
    "billing": ["charged", "refund", "invoice"],
    "technical": ["crash", "error"],
    "account": ["profile"],
}


def keyword_label(text: str) -> str:
    for label, words in KEYWORDS.items():
        if any(w in text for w in words):
            return label
    return "other"


class FakeLLM:
    """OpenAI-compatible fake. ``decide(text, body)`` returns the reply content.

    ``script`` maps an Authorization header value to a list of status codes to
    return before answering normally (e.g. {"Bearer k1": [429, 429]}).
    """

    def __init__(self, decide: Callable[[str, dict[str, Any]], str] | None = None):
        self.decide = decide or (lambda text, body: json.dumps(
            {"reasoning": f"keywords in '{text}'", "label": keyword_label(text)}))
        self.calls = 0
        self.by_auth: Counter[str] = Counter()
        self.script: dict[str, list[int]] = defaultdict(list)
        self.always: dict[str, int] = {}
        self.requests: list[httpx.Request] = []
        self.lock = threading.Lock()
        self.on_request: Callable[[], None] | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization", "none")
        with self.lock:
            self.calls += 1
            self.by_auth[auth] += 1
            self.requests.append(request)
            scripted = self.script[auth].pop(0) if self.script[auth] else None
        if self.on_request:
            self.on_request()
        status = self.always.get(auth) or scripted
        if status:
            return httpx.Response(status, json={"error": "scripted"})
        body = json.loads(request.content)
        prompt = body["messages"][-1]["content"]
        text = prompt.split("<<")[1].split(">>")[0] if "<<" in prompt else prompt
        content = self.decide(text, body)
        return httpx.Response(200, json={
            "choices": [{"message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        })

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)


@pytest.fixture
def fake() -> FakeLLM:
    return FakeLLM()


def write_suite(tmp_path: Path, extra: str = "", records: list[dict] | None = None) -> Path:
    data = tmp_path / "data.jsonl"
    data.write_text("".join(json.dumps(r) + "\n" for r in (records or RECORDS)))
    (tmp_path / "prompt.j2").write_text("Labels: {{ labels_text }}\nTicket: <<{{ input }}>>\n")
    config = tmp_path / "suite.yaml"
    config.write_text(f"""
suite: test-suite
labels: {json.dumps(LABELS)}
data:
  path: data.jsonl
  label_field: label
  prediction_field: pred
models:
  m:
    provider: openai
    model: fake-model
    endpoints:
      - url: https://llm.test/v1
        auth: {{ type: bearer, token: "${{TWV_TEST_KEY}}" }}
    price: {{ input_per_1m: 1.0, output_per_1m: 2.0 }}
prompt:
  template_file: prompt.j2
storage:
  path: store
execution:
  workers: 4
  retry: {{ max_attempts: 4, base_delay: 0, max_delay: 0 }}
{extra}
""")
    return config


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TWV_TEST_KEY", "sk-test-SECRET-1234")
    monkeypatch.setenv("TWV_TEST_KEY_2", "sk-test-SECRET-5678")
