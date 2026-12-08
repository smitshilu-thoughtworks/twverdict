"""Retries, failover across keys, fatal auth failure, graceful stop and resume."""

import threading

from tests.conftest import FakeLLM, write_suite
from twverdict.config.loader import load_suite
from twverdict.execution.pipeline import EXIT_INTERRUPTED, RunOptions, execute_run

KEY1, KEY2 = "Bearer sk-test-SECRET-1234", "Bearer sk-test-SECRET-5678"

TWO_KEYS = """
      - url: https://llm.test/v1
        auth: { type: bearer, token: "${TWV_TEST_KEY_2}" }
"""


def two_key_suite(tmp_path):
    config = write_suite(tmp_path)
    marker = '        auth: { type: bearer, token: "${TWV_TEST_KEY}" }\n'
    config.write_text(config.read_text().replace(marker, marker + TWO_KEYS, 1))
    return config


def run(config, fake, **kw):
    return execute_run(load_suite(config), RunOptions(command="eval", transport=fake.transport, **kw))


def test_429_fails_over_to_second_key(tmp_path):
    fake = FakeLLM()
    fake.always[KEY1] = 429
    report = run(two_key_suite(tmp_path), fake)
    assert report.metrics["headline"]["accuracy"] == 1.0
    usage = {e["endpoint"]: e for e in report.metrics["endpoints"]}
    assert usage["m/0"]["rate_limited"] >= 1 and usage["m/0"]["successes"] == 0
    assert usage["m/1"]["successes"] == 6


def test_auth_failure_disables_key_and_continues(tmp_path):
    fake = FakeLLM()
    fake.always[KEY1] = 401
    report = run(two_key_suite(tmp_path), fake)
    assert report.exit_code == 0
    usage = {e["endpoint"]: e for e in report.metrics["endpoints"]}
    assert usage["m/0"]["disabled"] and usage["m/0"]["auth_failures"] == 1
    assert fake.by_auth[KEY1] == 1  # disabled after the first 401, never retried


def test_all_keys_dead_is_fatal(tmp_path):
    fake = FakeLLM()
    fake.always[KEY1] = 403
    report = run(write_suite(tmp_path), fake)
    assert report.fatal_error and "no usable endpoints" in report.fatal_error
    assert report.exit_code == 3
    assert report.run_dir.manifest["status"] == "failed"


def test_5xx_is_retried(tmp_path):
    fake = FakeLLM()
    fake.script[KEY1] = [503, 500]
    report = run(write_suite(tmp_path), fake)
    assert report.metrics["headline"]["accuracy"] == 1.0
    assert fake.calls == 8
    assert report.metrics["endpoints"][0]["server_errors"] == 2


def test_exhausted_retries_become_error_outcome(tmp_path):
    fake = FakeLLM()
    fake.script[KEY1] = [500] * 4  # max_attempts=4: the first record to run gives up
    report = run(write_suite(tmp_path), fake)
    cls = report.metrics["classification"]
    assert cls["errors"] == 1 and cls["correct"] == 5
    assert report.metrics["outcomes"]["error"] == 1


def test_graceful_stop_then_resume(tmp_path):
    config = write_suite(tmp_path, extra="")
    config.write_text(config.read_text().replace("workers: 4", "workers: 1"))
    fake = FakeLLM()
    holder = {}
    count = {"n": 0}
    lock = threading.Lock()

    def after_two():
        with lock:
            count["n"] += 1
            if count["n"] == 2:
                holder["runner"].request_stop()

    fake.on_request = after_two
    first = run(config, fake, on_runner=lambda r: holder.__setitem__("runner", r))
    assert first.interrupted and first.exit_code == EXIT_INTERRUPTED
    assert first.run_dir.manifest["status"] == "interrupted"
    done = len(first.run_dir.read_jsonl("results.jsonl"))
    assert 1 <= done < 6
    assert first.metrics["pending_records"] == 6 - done

    fake.on_request = None
    resumed = run(config, fake, resume=first.run_dir.id)
    assert resumed.run_dir.path == first.run_dir.path
    assert resumed.skipped == done
    assert resumed.exit_code == 0
    assert resumed.metrics["classification"]["total"] == 6
    assert resumed.run_dir.manifest["status"] == "completed"


def test_resume_refuses_changed_config(tmp_path):
    config = write_suite(tmp_path)
    first = run(config, FakeLLM())
    (tmp_path / "prompt.j2").write_text("changed {{ input }}")
    import pytest

    from twverdict.execution.pipeline import RunError
    with pytest.raises(RunError, match="changed"):
        run(config, FakeLLM(), resume=first.run_dir.id)
