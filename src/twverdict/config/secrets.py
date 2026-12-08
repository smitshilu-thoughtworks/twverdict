"""Secret resolution.

Secrets are referenced in config as ``${VAR_NAME}`` and resolved at the moment an
auth strategy is built. The config objects themselves only ever hold the
placeholder, so config snapshots written to disk can never contain a secret.

The resolver is a tiny protocol so a vault backend can be added later without
touching callers: implement ``resolve(name) -> str | None`` and pass it to
``build_registry``.
"""

from __future__ import annotations

import logging
import os
import re
import threading
from typing import Protocol

PLACEHOLDER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
FULL_PLACEHOLDER = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")


class MissingSecretError(Exception):
    def __init__(self, name: str):
        super().__init__(f"environment variable ${{{name}}} is not set")
        self.name = name


class SecretResolver(Protocol):
    def resolve(self, name: str) -> str | None:
        """Return the secret value for ``name`` or None if it is not defined."""


class EnvResolver:
    """Resolve secrets from process environment variables."""

    def resolve(self, name: str) -> str | None:
        return os.environ.get(name)


class _SecretRegistry:
    """Remembers every resolved secret value so log output can be scrubbed."""

    def __init__(self) -> None:
        self._values: set[str] = set()
        self._lock = threading.Lock()

    def add(self, value: str) -> None:
        if value and len(value) >= 4:
            with self._lock:
                self._values.add(value)

    def scrub(self, text: str) -> str:
        with self._lock:
            values = sorted(self._values, key=len, reverse=True)
        for v in values:
            text = text.replace(v, "***")
        return text


SECRETS = _SecretRegistry()


def interpolate(value: str, resolver: SecretResolver) -> str:
    """Replace every ``${VAR}`` in ``value`` with its resolved secret."""

    def sub(match: re.Match[str]) -> str:
        name = match.group(1)
        resolved = resolver.resolve(name)
        if resolved is None:
            raise MissingSecretError(name)
        SECRETS.add(resolved)
        return resolved

    return PLACEHOLDER.sub(sub, value)


def referenced_vars(value: str) -> list[str]:
    return PLACEHOLDER.findall(value)


def is_placeholder(value: str) -> bool:
    return bool(FULL_PLACEHOLDER.match(value.strip()))


class ScrubbingFilter(logging.Filter):
    """Logging filter that replaces any resolved secret value with ``***``."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = SECRETS.scrub(record.getMessage())
        record.args = None
        return True


def install_log_scrubbing(logger: logging.Logger | None = None) -> None:
    target = logger or logging.getLogger("twverdict")
    if not any(isinstance(f, ScrubbingFilter) for f in target.filters):
        target.addFilter(ScrubbingFilter())
