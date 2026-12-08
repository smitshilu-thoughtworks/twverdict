#!/usr/bin/env python3
"""A tiny OpenAI-compatible mock LLM for demos. Standard library only, no network.

    python examples/mock_server.py            # listens on http://127.0.0.1:8765/v1

It "classifies" support tickets with keyword rules so the examples run end to end
without an API key. It behaves like a real model in the ways that matter here:
  * temperature > 0 sometimes picks the runner-up label (judge repeats disagree),
  * different model names make different mistakes,
  * a prompt that describes each label (prompts/route_v2.j2) unlocks extra rules,
    so prompt iteration visibly flips records,
  * vague tickets get a non-answer, producing a parse failure.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_RULES = {
    "billing": ["charged", "refund", "invoice", "subscription", "card", "billed", "discount", "billing", "payment"],
    "technical": ["crash", "error", "app", "website", "button", "sync", "load", "notification", "dark mode", "firefox"],
    "account": ["log in", "password", "email address", "profile", "account", "username", "verification", "user"],
    "shipping": ["package", "parcel", "courier", "delivery", "tracking", "ship", "delivered", "address"],
}
# Extra rules a better prompt "teaches" the model.
V2_RULES = {
    "billing": ["vat", "declined", "trial", "annual", "monthly", "price"],
    "technical": ["api", "documentation", "seconds", "export"],
    "account": ["two-factor", "authentication", "merge", "transfer", "signing up"],
    "shipping": ["customs", "express shipping", "delivery address", "damaged"],
}
LABELS = ["billing", "technical", "account", "shipping", "other"]


def classify(ticket: str, prompt: str, model: str, temperature: float, seed: int | None) -> dict:
    text = ticket.lower()
    rules = {k: list(v) for k, v in BASE_RULES.items()}
    if "- billing:" in prompt:
        for k, extra in V2_RULES.items():
            rules[k] += extra
    scores = {label: sum(text.count(kw) for kw in kws) for label, kws in rules.items()}
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], LABELS.index(kv[0])))
    best = ranked[0][0] if ranked[0][1] > 0 else "other"

    # Different models have different blind spots.
    if "mini" in model and scores["account"] and scores["technical"]:
        best = "technical"

    rng = random.Random(hashlib.sha256(f"{ticket}|{model}|{temperature}|{seed}".encode()).digest())
    if temperature > 0 and rng.random() < 0.3 * temperature:
        runner_up = [lbl for lbl, s in ranked[1:] if s > 0]
        best = runner_up[0] if runner_up else rng.choice(LABELS)

    if len(text.split()) < 3:
        return {"text": "I can't tell what this ticket is about."}
    reason = f"Mentions {', '.join(kw for kw in rules.get(best, []) if kw in text)[:80] or 'nothing specific'}."
    return {"text": json.dumps({"reasoning": reason, "label": best})}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: object) -> None:  # keep the console quiet
        pass

    def do_POST(self) -> None:  # noqa: N802
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self.send_error(404)
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        prompt = "\n".join(m["content"] for m in body.get("messages", []))
        found = re.search(r'"""\s*(.*?)\s*"""', prompt, re.DOTALL)
        ticket = found.group(1) if found else prompt
        result = classify(
            ticket, prompt, body.get("model", ""), float(body.get("temperature", 0) or 0), body.get("seed")
        )
        time.sleep(random.uniform(0.02, 0.12))
        payload = {
            "id": "mock",
            "object": "chat.completion",
            "model": body.get("model"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": result["text"]}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": len(prompt.split()), "completion_tokens": len(result["text"].split())},
        }
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"mock LLM listening on http://{args.host}:{args.port}/v1  (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
