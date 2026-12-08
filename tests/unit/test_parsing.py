import pytest

from twverdict.config.schema import ParseConfig
from twverdict.execution.parsing import parse_response

LABELS = ["billing", "technical", "other"]


@pytest.mark.parametrize(
    "text,label",
    [
        ('{"label": "billing", "reasoning": "money"}', "billing"),
        ('Sure!\n```json\n{"label": "Technical"}\n```', "technical"),
        ("billing", "billing"),
        ("  **Billing.**  ", "billing"),
        ("The ticket is about a crash.\nLabel: technical", "technical"),
        ("Thinking...\nother", "other"),
    ],
)
def test_auto_mode_accepts(text, label):
    assert parse_response(text, LABELS, ParseConfig()).label == label


@pytest.mark.parametrize(
    "text",
    [
        "",
        '{"label": "shipping"}',
        "It might be billing or technical, hard to say.",  # never guessed into a bucket
        '{"category": "billing"}',
    ],
)
def test_auto_mode_rejects(text):
    r = parse_response(text, LABELS, ParseConfig())
    assert r.label is None and r.error


def test_json_reasoning_extracted():
    r = parse_response('{"label": "other", "reasoning": "small talk"}', LABELS, ParseConfig())
    assert r.reasoning == "small talk"


def test_label_mode_is_strict():
    assert parse_response("Label: billing", LABELS, ParseConfig(mode="label")).label is None
    assert parse_response("billing", LABELS, ParseConfig(mode="label")).label == "billing"


def test_regex_mode():
    cfg = ParseConfig(mode="regex", regex=r"ANSWER=(?P<label>\w+)")
    assert parse_response("blah ANSWER=technical", LABELS, cfg).label == "technical"
    assert parse_response("no answer", LABELS, cfg).label is None


def test_case_sensitive():
    cfg = ParseConfig(case_sensitive=True)
    assert parse_response("Billing", LABELS, cfg).label is None
