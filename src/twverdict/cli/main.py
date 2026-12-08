"""twverdict command-line entry point."""

from __future__ import annotations

from typing import Annotated

import typer

from twverdict import __version__
from twverdict.cli.init import init_cmd
from twverdict.cli.inspect_cmds import compare_cmd, render_cmd, runs_cmd
from twverdict.cli.run_cmds import eval_cmd, judge_app

app = typer.Typer(
    name="twverdict",
    help="Config-driven evaluation for LLM classification systems. Runs locally; no telemetry.",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_show_locals=False,  # never print locals: they may hold secrets
)


def _version(value: bool) -> None:
    if value:
        typer.echo(f"twverdict {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: Annotated[
        bool, typer.Option("--version", callback=_version, is_eager=True, help="Show version.")
    ] = False,
) -> None:
    pass


app.command("init")(init_cmd)
app.command("eval")(eval_cmd)
app.add_typer(judge_app, name="judge")
app.command("compare")(compare_cmd)
app.command("render")(render_cmd)
app.command("runs")(runs_cmd)


if __name__ == "__main__":  # pragma: no cover
    app()
