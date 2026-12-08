"""End-to-end eval through the real pipeline with a mock provider."""

import json
from functools import partial

from typer.testing import CliRunner

from tests.conftest import FakeLLM, write_suite
from twverdict.cli.main import app
from twverdict.config.loader import load_suite
from twverdict.dashboard.render import render_run
from twverdict.execution import pipeline
from twverdict.execution.pipeline import RunOptions, execute_run
from twverdict.providers import registry as registry_mod
from twverdict.storage.runs import RunStore


def run_eval(config, fake, **overrides):
    loaded = load_suite(config, overrides=overrides)
    return execute_run(loaded, RunOptions(command="eval", transport=fake.transport))


def test_eval_end_to_end(tmp_path, fake):
    report = run_eval(write_suite(tmp_path), fake)
    m = report.metrics
    assert report.exit_code == 0
    assert m["headline"]["accuracy"] == 1.0
    assert m["classification"]["total"] == 6
    assert m["usage"]["tokens_in"] == 60
    assert abs(m["headline"]["cost_total"] - (60 * 1 + 30 * 2) / 1e6) < 1e-12
    for name in ("manifest.json", "config.yaml", "prompt.txt", "results.jsonl", "records.jsonl",
                 "metrics.json", "dashboard.html", "raw/responses.jsonl"):
        assert report.run_dir.exists(name), name
    assert report.run_dir.manifest["status"] == "completed"
    assert fake.calls == 6


def test_rerun_hits_cache_and_costs_nothing(tmp_path, fake):
    config = write_suite(tmp_path)
    run_eval(config, fake)
    second = run_eval(config, fake)
    assert fake.calls == 6  # no new HTTP calls
    assert second.metrics["usage"]["cache_hit_rate"] == 1.0
    assert second.metrics["usage"]["cost"]["spent"] == 0.0
    no_cache = run_eval(config, fake, **{"execution.cache": False})
    assert fake.calls == 12 and no_cache.metrics["usage"]["cache_hit_rate"] == 0


def test_parse_failures_tracked_separately(tmp_path):
    fake = FakeLLM(decide=lambda text, body: "no idea" if "Berlin" in text else
                   json.dumps({"label": "billing"}))
    m = run_eval(write_suite(tmp_path), fake).metrics
    assert m["classification"]["parse_failures"] == 1
    assert m["outcomes"]["parse_failure"] == 1
    assert m["classification"]["incorrect"] == 3  # the parse failure is not in here


def test_baseline_flips_prompt_diff_and_regression_gate(tmp_path):
    config = write_suite(tmp_path, extra="gates:\n  max_accuracy_drop: 0.05\n")
    good = run_eval(config, FakeLLM())
    # a "worse prompt": everything that isn't billing becomes 'other'
    worse = FakeLLM(decide=lambda t, b: json.dumps({"label": "billing" if "charged" in t or "refund" in t else "other"}))
    (tmp_path / "prompt.j2").write_text("v2 Labels: {{ labels_text }}\nTicket: <<{{ input }}>>\n")
    report = run_eval(config, worse, baseline=good.run_dir.id)
    comp = report.metrics["comparison"]
    assert comp["baseline_id"] == good.run_dir.id
    assert comp["flips"]["to_wrong"] == 3 and comp["flips"]["to_right"] == 0
    assert comp["prompt_changed"]
    assert comp["metric_deltas"]["accuracy"]["direction"] == "worse"
    assert not report.gates_passed and report.exit_code == 1


def test_baseline_latest_means_previous_run(tmp_path, fake):
    config = write_suite(tmp_path)
    first = run_eval(config, fake)
    second = run_eval(config, fake, baseline="latest")
    assert second.metrics["comparison"]["baseline_id"] == first.run_dir.id


def test_dashboard_regenerates_from_artifacts_only(tmp_path, fake):
    report = run_eval(write_suite(tmp_path), fake)
    html = report.run_dir.read_text("dashboard.html")
    calls = fake.calls
    path = render_run(report.run_dir, RunStore(tmp_path / "store"))
    assert fake.calls == calls
    regenerated = path.read_text()
    # identical apart from the generation timestamp
    strip = lambda s: s.split('"generated_at"')[0] + s.split('"twverdict_version"')[1]  # noqa: E731
    assert strip(regenerated) == strip(html)
    assert "<script src" not in html and "<link" not in html and "http://" not in html.split("twv-data")[0]


def test_redaction_and_no_secrets_on_disk(tmp_path, fake):
    config = write_suite(tmp_path, extra="redact:\n  fields: [email]\n  patterns: ['Berlin']\n")
    report = run_eval(config, fake)
    store = tmp_path / "store"
    files = [p for p in store.rglob("*") if p.is_file()]
    assert files
    for path in files:
        blob = path.read_bytes()
        assert b"sk-test-SECRET" not in blob, path
        assert b"a@x.com" not in blob, path
        if path.name not in ("config.yaml", "dashboard.html"):  # both embed the config, incl. the pattern
            assert b"Berlin" not in blob, path
    assert b"[REDACTED]" in report.run_dir.file("records.jsonl").read_bytes()
    html = report.run_dir.read_text("dashboard.html")
    blob = html.split('id="twv-data">')[1].split("</script>")[0]
    data = json.loads(blob)
    shown = json.dumps([data["run"]["records"], data["run"]["metrics"]])
    assert "Berlin" not in shown and "a@x.com" not in shown


def test_one_shared_client_per_origin(tmp_path, fake, monkeypatch):
    extra_endpoint = """
      - url: https://llm.test/v1
        auth: { type: bearer, token: "${TWV_TEST_KEY_2}" }
"""
    config = write_suite(tmp_path)
    text = config.read_text().replace(
        '        auth: { type: bearer, token: "${TWV_TEST_KEY}" }\n',
        '        auth: { type: bearer, token: "${TWV_TEST_KEY}" }\n' + extra_endpoint, 1)
    config.write_text(text)
    created = []
    original = registry_mod.build_registry

    def spy(*a, **kw):
        reg = original(*a, **kw)
        created.append(reg)
        return reg

    monkeypatch.setattr(pipeline, "build_registry", spy)
    report = run_eval(config, fake)
    assert created[0].client_count == 1  # two keys, one URL -> one pooled client
    assert set(fake.by_auth) == {"Bearer sk-test-SECRET-1234", "Bearer sk-test-SECRET-5678"}
    usage = {e["endpoint"]: e["successes"] for e in report.metrics["endpoints"]}
    assert sum(usage.values()) == 6 and all(v > 0 for v in usage.values())


def test_cli_eval_exit_codes(tmp_path, fake, monkeypatch):
    monkeypatch.setattr(pipeline, "build_registry", partial(registry_mod.build_registry, transport=fake.transport))
    config = write_suite(tmp_path)
    runner = CliRunner()
    ok = runner.invoke(app, ["eval", "-c", str(config), "-q"])
    assert ok.exit_code == 0, ok.output
    bad = runner.invoke(app, ["eval", "-c", str(config), "-q", "--set", "gates.min_accuracy=1.01"])
    assert bad.exit_code == 2 and "gates.min_accuracy" in bad.output  # config error names the key
    # Score against the 'pred' column instead (4/6 correct) with a 90% gate -> exit 1.
    gate = runner.invoke(app, ["eval", "-c", str(config), "-q", "--set", "data.label_field=pred",
                               "--set", "gates.min_accuracy=0.9"])
    assert gate.exit_code == 1, gate.output
    assert "FAIL" in gate.output
