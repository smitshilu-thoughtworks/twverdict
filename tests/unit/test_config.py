import pytest

from twverdict.config.loader import ConfigError, load_suite

BASE = """\
suite: s
labels: [a, b]
data:
  path: d.jsonl
  label_field: y
models:
  m:
    provider: openai
    model: x
    endpoints:
      - url: https://e.test/v1
        auth:
          type: bearer
          token: ${TWV_TEST_KEY}
prompt:
  template: "{{ input }}"
"""


def test_minimal_config_loads_with_defaults():
    s = load_suite(text=BASE)
    assert s.config.execution.workers == 16
    assert s.config.agreement == "unanimous"
    assert s.config.resolved_target().model == "m"
    assert len(s.config_hash) == 64


def test_error_names_key_and_line():
    bad = BASE.replace("type: bearer", "type: baerer")
    with pytest.raises(ConfigError) as exc:
        load_suite(text=bad)
    msg = str(exc.value)
    assert "models.m.endpoints[0].auth.type" in msg
    assert "line 13" in msg
    assert "baerer" in msg


def test_unknown_key_rejected_with_line():
    with pytest.raises(ConfigError) as exc:
        load_suite(text=BASE + "workerz: 3\n")
    assert "workerz" in str(exc.value) and "line 17" in str(exc.value)


def test_inline_secret_rejected():
    with pytest.raises(ConfigError) as exc:
        load_suite(text=BASE.replace("${TWV_TEST_KEY}", "sk-live-abc"))
    assert "never allowed inline" in str(exc.value)


def test_missing_env_var_named(monkeypatch):
    monkeypatch.delenv("TWV_TEST_KEY")
    with pytest.raises(ConfigError) as exc:
        load_suite(text=BASE)
    assert "models.m.endpoints[0].auth.token" in str(exc.value)
    assert "${TWV_TEST_KEY}" in str(exc.value)


def test_cli_overrides_win():
    s = load_suite(text=BASE + "execution:\n  workers: 2\n", overrides={"execution.workers": 9})
    assert s.config.execution.workers == 9


def test_override_errors_point_at_command_line():
    with pytest.raises(ConfigError) as exc:
        load_suite(text=BASE, overrides={"execution.workers": 0})
    assert "from command line" in str(exc.value)


def test_agreement_shorthand_and_null_sections():
    s = load_suite(text=BASE + "agreement: 0.8\ngates:\n")
    assert s.config.agreement.fraction == 0.8
    assert s.config.gates.min_accuracy is None


def test_yaml_syntax_error_has_line():
    with pytest.raises(ConfigError) as exc:
        load_suite(text=BASE + "bad: [unclosed\n")
    assert "YAML syntax error at line" in str(exc.value)


def test_panel_must_reference_models():
    with pytest.raises(ConfigError) as exc:
        load_suite(text=BASE + "panel:\n  - model: nope\n")
    assert "panel[0].model 'nope'" in str(exc.value)


def test_snapshot_keeps_placeholders():
    s = load_suite(text=BASE)
    snap = s.snapshot_yaml()
    assert "${TWV_TEST_KEY}" in snap and "SECRET" not in snap


def test_config_hash_ignores_execution_settings():
    a = load_suite(text=BASE).config_hash
    b = load_suite(text=BASE, overrides={"execution.workers": 3}).config_hash
    c = load_suite(text=BASE, overrides={"models.m.params": {"temperature": 0.5}}).config_hash
    assert a == b != c


def test_init_scaffold_produces_a_valid_suite(tmp_path):
    from typer.testing import CliRunner

    from twverdict.cli.main import app

    result = CliRunner().invoke(app, ["init", str(tmp_path)])
    assert result.exit_code == 0, result.output
    s = load_suite(tmp_path / "twverdict.yaml", check_secrets=False)
    assert s.config.labels == ["billing", "technical", "account", "other"]
    assert len(s.config.resolved_panel()) == 1 and s.config.resolved_panel()[0].repeats == 3
    assert "{{ input }}" in s.prompt.template
    again = CliRunner().invoke(app, ["init", str(tmp_path)])
    assert again.exit_code == 2  # refuses to overwrite without --force
