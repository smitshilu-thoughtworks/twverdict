# `config/`: suite configuration

| File | Contents |
|---|---|
| `schema.py` | Pydantic v2 models for the whole suite (`SuiteConfig`). Unknown keys are rejected. Auth types are a discriminated union on `type`. Secret fields must be `${VAR}` references. `NON_OUTPUT_KEYS` lists the sections excluded from the config hash. |
| `loader.py` | `load_suite()`: parses YAML with ruamel (keeping line numbers), applies CLI overrides, validates, and turns every pydantic error into `<key.path> line N: message`. Also loads prompt files, checks referenced env vars exist (`_check_secrets`), and computes `config_hash`. `LoadedSuite.snapshot_yaml()` writes the effective config, with placeholders intact. |
| `secrets.py` | `SecretResolver` protocol, `EnvResolver`, `interpolate()`, and the log `ScrubbingFilter`, which replaces any resolved secret with `***`. |
| `templates/` | Files copied by `twverdict init`. |

## Secrets model

Config objects only ever hold `${VAR}` placeholders. Values are resolved in exactly one
place, `providers.auth.build_auth`, through a `SecretResolver`. That means:

- the config snapshot, manifest and dashboard can never contain a secret,
- adding a vault backend means implementing `resolve(name) -> str | None` and passing it as `RunOptions(resolver=...)`.

## Adding a config key

1. Add the field to the right model in `schema.py`, with a default so existing suites keep working.
2. If it changes model output, leave it out of `NON_OUTPUT_KEYS` so it is part of the config hash.
3. If it should be a CLI flag, map it in `cli/common.py::build_overrides`.
4. Document it in the top-level README's config reference and in `templates/starter.yaml`.
