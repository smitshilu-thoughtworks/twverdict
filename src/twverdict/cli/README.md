# `cli/`: command-line interface

Typer commands. They are deliberately thin: parse flags, turn them into config overrides,
call `execution.pipeline.execute_run`, print a summary, and exit with the right code.
No evaluation logic lives here.

| File | Contents |
|---|---|
| `main.py` | The `app` (entry point `twverdict`): registers every command and `--version`. Local-variable dumps in tracebacks are disabled, because locals may hold secrets. |
| `run_cmds.py` | `eval`, `judge label` and `judge score`, with their flags. |
| `inspect_cmds.py` | `compare`, `render` and `runs`. These read stored runs and never call a model. |
| `init.py` | `init`: copies the starter suite from `config/templates/`. |
| `common.py` | Flag → config-key mapping (`build_overrides`), config loading with friendly errors, rich progress bar, run summary table, storage-root discovery. |

## Conventions

- **Every run flag maps to a config key**, and CLI values win. `--set key.path=value` reaches any key, with the value parsed as YAML.
- Exit codes come from `execution.pipeline`: `0` ok, `1` gate failed, `2` config/data error, `3` run failed, `130` interrupted.
- The progress bar and errors go to **stderr**, and summaries go to **stdout**.

## Adding a command

Write a function with `Annotated[..., typer.Option(...)]` parameters in a module here, then register it in `main.py` with `app.command("name")(fn)`.
