"""Retry policy: exponential backoff with jitter for 429, 5xx and transport errors."""

from __future__ import annotations

import random
from dataclasses import dataclass
from email.utils import parsedate_to_datetime

import httpx

from twverdict.config.schema import RetryConfig

RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524, 529}
AUTH_STATUS = {401, 403}


@dataclass
class RetryPolicy:
    max_attempts: int = 5
    base_delay: float = 1.0
    max_delay: float = 30.0

    @classmethod
    def from_config(cls, cfg: RetryConfig) -> RetryPolicy:
        return cls(cfg.max_attempts, cfg.base_delay, cfg.max_delay)

    def backoff(self, attempt: int) -> float:
        """Delay before retry number ``attempt`` (1-based): equal jitter on 2^n growth."""
        cap = min(self.max_delay, self.base_delay * (2 ** (attempt - 1)))
        return cap / 2 + random.uniform(0, cap / 2)

    def delay_for(self, attempt: int, response: httpx.Response | None) -> float:
        retry_after = parse_retry_after(response) if response is not None else None
        if retry_after is not None:
            return min(self.max_delay, retry_after)
        return self.backoff(attempt)


def parse_retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        from datetime import UTC, datetime

        return max(0.0, (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds())
    except (TypeError, ValueError):
        return None


def is_retryable_status(status: int) -> bool:
    return status in RETRYABLE_STATUS or 500 <= status < 600
