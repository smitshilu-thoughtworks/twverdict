"""Judge label/score modes, consensus coverage, and judge -> eval via from_run."""

import json

from tests.conftest import FakeLLM, keyword_label, write_suite
from twverdict.config.loader import load_suite
from twverdict.execution.pipeline import RunOptions, execute_run

PANEL = """
models:
  m:
    provider: openai
    model: fake-model
    endpoints:
      - url: https://llm.test/v1
        auth: { type: bearer, token: "${TWV_TEST_KEY}" }
  contrarian:
    provider: openai
    model: contrarian
    endpoints:
      - url: https://llm.test/v1
        auth: { type: bearer, token: "${TWV_TEST_KEY}" }
panel:
  - { model: m, repeats: 2, temperatures: [0.0, 0.9] }
  - { model: contrarian, repeats: 1 }
"""


def decide(text, body):
    label = keyword_label(text)
    # the contrarian judge disagrees on technical tickets
    if body["model"] == "contrarian" and label == "technical":
        label = "account"
    return json.dumps({"label": label, "reasoning": f"{body['model']} says {label}"})


def suite(tmp_path, agreement="unanimous"):
    config = write_suite(tmp_path, extra=f"agreement: {agreement}\n")
    text = config.read_text()
    start, end = text.index("models:"), text.index("prompt:")
    config.write_text(text[:start] + PANEL.strip() + "\n" + text[end:])
    return config


def run(config, mode, fake, **overrides):
    loaded = load_suite(config, overrides=overrides)
    return execute_run(loaded, RunOptions(command="judge", mode=mode, transport=fake.transport))


def test_judge_label_unanimous(tmp_path):
    fake = FakeLLM(decide)
    report = run(suite(tmp_path), "label", fake)
    m = report.metrics
    assert fake.calls == 6 * 3
    assert m["headline"]["coverage"] == 4 / 6  # two technical tickets lack consensus
    assert m["consensus"]["not_covered"] == 2
    labelled = report.run_dir.read_jsonl("labelled.jsonl")
    assert {r["id"] for r in labelled} == {"r1", "r3", "r4", "r5"}
    assert all(r["label"] == keyword_label(r["text"]) for r in labelled)
    nc = report.run_dir.read_jsonl("no_consensus.jsonl")
    assert {r["id"] for r in nc} == {"r2", "r6"}
    assert nc[0]["twverdict_verdicts"]["contrarian#0"] == "account"
    judges = {j["judge"]: j for j in m["judges"]}
    assert judges["contrarian#0"]["agreement_with_panel"] == 4 / 6
    assert judges["m#0"]["agreement_with_panel"] == 1.0
    assert m["judge_pairwise_agreement"]["matrix"]["m#0"]["m#1"] == 1.0


def test_repeats_get_distinct_params_and_cache_keys(tmp_path):
    fake = FakeLLM(decide)
    run(suite(tmp_path), "label", fake)
    temps = sorted({json.loads(r.content).get("temperature", -1) for r in fake.requests
                    if json.loads(r.content)["model"] == "fake-model"})
    assert temps == [0.0, 0.9]


def test_majority_agreement_override(tmp_path):
    report = run(suite(tmp_path), "label", FakeLLM(decide), agreement="majority")
    assert report.metrics["headline"]["coverage"] == 1.0


def test_judge_score_mode(tmp_path):
    report = run(suite(tmp_path, "majority"), "score", FakeLLM(decide))
    m = report.metrics
    assert m["headline"]["coverage"] == 1.0
    # prod predictions: r3 and r6 are wrong vs consensus
    assert m["classification"]["correct"] == 4 and m["headline"]["accuracy"] == 4 / 6
    rows = {r["id"]: r for r in report.run_dir.read_jsonl("records.jsonl")}
    assert rows["r3"]["outcome"] == "incorrect" and rows["r3"]["expected"] == "account"


def test_score_mode_invalid_prediction_is_parse_failure(tmp_path):
    from tests.conftest import RECORDS
    records = [dict(r) for r in RECORDS]
    records[0]["pred"] = "garbage"
    config = write_suite(tmp_path, extra="agreement: majority\n", records=records)
    loaded = load_suite(config)
    report = execute_run(loaded, RunOptions(command="judge", mode="score", transport=FakeLLM().transport))
    cls = report.metrics["classification"]
    assert cls["parse_failures"] == 1 and cls["invalid_predictions"] == {"garbage": 1}


def test_eval_from_judge_run(tmp_path):
    fake = FakeLLM(decide)
    label_run = run(suite(tmp_path), "label", fake)
    (tmp_path / "eval").mkdir()
    config = write_suite(tmp_path / "eval")
    loaded = load_suite(config, overrides={
        "data.path": None,
        "data.from_run": str(label_run.run_dir.path),
        "data.label_field": None,
        "storage.path": str(tmp_path / "store"),
    })
    report = execute_run(loaded, RunOptions(command="eval", transport=fake.transport))
    assert report.metrics["classification"]["total"] == 4
    assert report.metrics["headline"]["accuracy"] == 1.0
