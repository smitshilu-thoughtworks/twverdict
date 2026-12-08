"""Endpoints and per-model endpoint pools.

A model may list several endpoints (regions, deployments, or simply several API
keys for the same URL). The pool rotates across them round-robin and fails over:

  * 429 -> that endpoint cools down (Retry-After if given) and the next one is used,
  * 401/403 -> that endpoint is disabled for the rest of the run.

Per-endpoint usage is counted so the run summary can show where traffic went.
"""

from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass

import httpx

from twverdict.config.schema import EndpointConfig


@dataclass
class EndpointStats:
    requests: int = 0
    successes: int = 0
    rate_limited: int = 0
    server_errors: int = 0
    auth_failures: int = 0
    other_errors: int = 0
    tokens_in: int = 0
    tokens_out: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)


class Endpoint:
    def __init__(
        self,
        endpoint_id: str,
        config: EndpointConfig,
        auth: httpx.Auth,
        client: httpx.Client,
    ):
        self.id = endpoint_id
        self.config = config
        self.auth = auth
        self.client = client
        self.stats = EndpointStats()
        self.cooldown_until = 0.0
        self.disabled = False
        self.disabled_reason: str | None = None


class NoUsableEndpointError(RuntimeError):
    """Every endpoint of a model is disabled (usually all keys failed auth)."""


class EndpointPool:
    def __init__(self, model_name: str, endpoints: list[Endpoint]):
        self.model_name = model_name
        self.endpoints = endpoints
        self._next = 0
        self._lock = threading.Lock()

    def acquire(self) -> tuple[Endpoint, float]:
        """Return the next endpoint and how long to wait before using it (0 if ready)."""
        with self._lock:
            live = [e for e in self.endpoints if not e.disabled]
            if not live:
                reasons = "; ".join(f"{e.id}: {e.disabled_reason}" for e in self.endpoints)
                raise NoUsableEndpointError(
                    f"model '{self.model_name}' has no usable endpoints ({reasons})"
                )
            now = time.monotonic()
            n = len(self.endpoints)
            for offset in range(n):
                ep = self.endpoints[(self._next + offset) % n]
                if not ep.disabled and ep.cooldown_until <= now:
                    self._next = (self._next + offset + 1) % n
                    ep.stats.requests += 1
                    return ep, 0.0
            soonest = min(live, key=lambda e: e.cooldown_until)
            soonest.stats.requests += 1
            return soonest, max(0.0, soonest.cooldown_until - now)

    def has_ready_alternative(self, current: Endpoint) -> bool:
        now = time.monotonic()
        with self._lock:
            return any(
                e is not current and not e.disabled and e.cooldown_until <= now
                for e in self.endpoints
            )

    def mark_rate_limited(self, ep: Endpoint, cooldown: float) -> None:
        with self._lock:
            ep.stats.rate_limited += 1
            ep.cooldown_until = max(ep.cooldown_until, time.monotonic() + cooldown)

    def mark_auth_failed(self, ep: Endpoint, status: int) -> None:
        with self._lock:
            ep.stats.auth_failures += 1
            ep.disabled = True
            ep.disabled_reason = f"HTTP {status}"

    def mark_server_error(self, ep: Endpoint) -> None:
        with self._lock:
            ep.stats.server_errors += 1

    def mark_other_error(self, ep: Endpoint) -> None:
        with self._lock:
            ep.stats.other_errors += 1

    def mark_success(self, ep: Endpoint, tokens_in: int, tokens_out: int) -> None:
        with self._lock:
            ep.stats.successes += 1
            ep.stats.tokens_in += tokens_in
            ep.stats.tokens_out += tokens_out

    def usage(self) -> list[dict[str, object]]:
        with self._lock:
            return [
                {
                    "endpoint": e.id,
                    "url": str(httpx.URL(e.config.url).copy_with(query=None)),
                    "disabled": e.disabled,
                    **e.stats.as_dict(),
                }
                for e in self.endpoints
            ]
