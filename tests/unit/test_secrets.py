import logging

import pytest

from twverdict.config.secrets import (
    SECRETS,
    EnvResolver,
    MissingSecretError,
    ScrubbingFilter,
    interpolate,
)


def test_interpolate_resolves_env():
    assert interpolate("Bearer ${TWV_TEST_KEY}", EnvResolver()) == "Bearer sk-test-SECRET-1234"


def test_missing_secret_raises():
    with pytest.raises(MissingSecretError):
        interpolate("${TWV_DEFINITELY_UNSET}", EnvResolver())


def test_custom_resolver_backend():
    class Vault:
        def resolve(self, name):
            return {"K": "vault-value"}.get(name)

    assert interpolate("${K}", Vault()) == "vault-value"


def test_logs_are_scrubbed(caplog):
    interpolate("${TWV_TEST_KEY}", EnvResolver())
    logger = logging.getLogger("twverdict.test")
    logger.addFilter(ScrubbingFilter())
    with caplog.at_level(logging.WARNING, logger="twverdict.test"):
        logger.warning("token is %s", "sk-test-SECRET-1234")
    assert "sk-test-SECRET-1234" not in caplog.text
    assert "***" in caplog.text
    assert SECRETS.scrub("x sk-test-SECRET-1234 y") == "x *** y"
