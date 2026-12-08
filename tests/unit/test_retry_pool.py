import time

import httpx

from twverdict.config.schema import EndpointConfig
from twverdict.execution.retry import RetryPolicy, is_retryable_status, parse_retry_after
from twverdict.providers.auth import NoopAuth
from twverdict.providers.pool import Endpoint, EndpointPool, NoUsableEndpointError


def test_backoff_grows_with_jitter_and_caps():
    p = RetryPolicy(max_attempts=5, base_delay=1.0, max_delay=8.0)
    for attempt, cap in [(1, 1), (2, 2), (3, 4), (4, 8), (6, 8)]:
        for _ in range(20):
            d = p.backoff(attempt)
            assert cap / 2 <= d <= cap


def test_retry_after_header():
    r = httpx.Response(429, headers={"retry-after": "3"})
    assert parse_retry_after(r) == 3.0
    assert RetryPolicy(max_delay=2).delay_for(1, r) == 2  # capped
    assert parse_retry_after(httpx.Response(429)) is None


def test_retryable_statuses():
    assert is_retryable_status(503) and is_retryable_status(429)
    assert not is_retryable_status(400) and not is_retryable_status(404)


def _pool(n: int) -> EndpointPool:
    client = httpx.Client()
    eps = [Endpoint(f"m/{i}", EndpointConfig(url="https://e.test"), NoopAuth(), client) for i in range(n)]
    return EndpointPool("m", eps)


def test_round_robin_rotation():
    pool = _pool(3)
    ids = [pool.acquire()[0].id for _ in range(6)]
    assert ids == ["m/0", "m/1", "m/2", "m/0", "m/1", "m/2"]


def test_rate_limited_endpoint_is_skipped():
    pool = _pool(2)
    ep0 = pool.endpoints[0]
    pool.mark_rate_limited(ep0, 60)
    assert {pool.acquire()[0].id for _ in range(4)} == {"m/1"}
    assert not pool.has_ready_alternative(pool.endpoints[1])


def test_all_cooling_returns_wait():
    pool = _pool(1)
    pool.mark_rate_limited(pool.endpoints[0], 0.2)
    ep, wait = pool.acquire()
    assert 0 < wait <= 0.2


def test_auth_failure_disables_and_eventually_raises():
    pool = _pool(2)
    pool.mark_auth_failed(pool.endpoints[0], 401)
    assert pool.acquire()[0].id == "m/1"
    pool.mark_auth_failed(pool.endpoints[1], 403)
    try:
        pool.acquire()
        raise AssertionError("expected NoUsableEndpointError")
    except NoUsableEndpointError as exc:
        assert "HTTP 401" in str(exc) and "HTTP 403" in str(exc)
    usage = pool.usage()
    assert all(u["disabled"] for u in usage)
    assert time.monotonic() > 0
