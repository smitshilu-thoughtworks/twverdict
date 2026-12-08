"""``twverdict eval`` and ``twverdict judge label|score``."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from twverdict.cli.common import DEFAULT_CONFIG, build_overrides, load_or_exit, run_command
from twverdict.execution.pipeline import RunOptions

ConfigOpt = Annotated[Path, typer.Option("--config", "-c", help="Suite YAML file.")]
DataOpt = Annotated[str | None, typer.Option("--data", help="Input data file (data.path).")]
LimitOpt = Annotated[int | None, typer.Option("--limit", help="Only the first N records (data.limit).")]
WorkersOpt = Annotated[int | None, typer.Option("--workers", "-w", help="Thread count (execution.workers).")]
NoCacheOpt = Annotated[bool, typer.Option("--no-cache", help="Ignore the response cache (execution.cache=false).")]
StorageOpt = Annotated[str | None, typer.Option("--storage", help="Storage root (storage.path).")]
BaselineOpt = Annotated[str | None, typer.Option("--baseline", "-b", help="Baseline run id/prefix/'latest' (baseline).")]
ResumeOpt = Annotated[str | None, typer.Option("--resume", help="Resume an interrupted run by id.")]
SetOpt = Annotated[list[str] | None, typer.Option("--set", help="Any config key: --set models.main.params.temperature=0.2")]
QuietOpt = Annotated[bool, typer.Option("--quiet", "-q", help="No progress bar.")]
NoDashOpt = Annotated[bool, typer.Option("--no-dashboard", help="Skip HTML rendering (twverdict render can do it later).")]


def eval_cmd(
    config: ConfigOpt = Path(DEFAULT_CONFIG),
    data: DataOpt = None,
    limit: LimitOpt = None,
    workers: WorkersOpt = None,
    no_cache: NoCacheOpt = False,
    storage: StorageOpt = None,
    baseline: BaselineOpt = None,
    resume: ResumeOpt = None,
    set_: SetOpt = None,
    quiet: QuietOpt = False,
    no_dashboard: NoDashOpt = False,
) -> None:
    """Run the prompt over the dataset and score it against gold labels.

    Exits 1 if a configured gate fails, 2 on config/data errors, 3 if the run failed,
    130 if interrupted (resumable with --resume).
    """
    overrides = build_overrides(
        data=data, limit=limit, workers=workers, no_cache=no_cache,
        storage=storage, baseline=baseline, sets=set_,
    )
    loaded = load_or_exit(config, overrides)
    report = run_command(
        loaded, RunOptions(command="eval", resume=resume, render_dashboard=not no_dashboard), quiet
    )
    raise typer.Exit(report.exit_code)


judge_app = typer.Typer(
    help="LLM-as-judge: build a gold set (label) or score production predictions (score).",
    no_args_is_help=True,
)

AgreementOpt = Annotated[
    str | None,
    typer.Option("--agreement", help="unanimous | majority | a fraction like 0.8 (agreement)."),
]


def _judge(mode: str, config: Path, overrides: dict, resume: str | None, quiet: bool, no_dashboard: bool) -> None:
    loaded = load_or_exit(config, overrides)
    report = run_command(
        loaded,
        RunOptions(command="judge", mode=mode, resume=resume, render_dashboard=not no_dashboard),
        quiet,
    )
    raise typer.Exit(report.exit_code)


@judge_app.command("label")
def judge_label(
    config: ConfigOpt = Path(DEFAULT_CONFIG),
    data: DataOpt = None,
    limit: LimitOpt = None,
    workers: WorkersOpt = None,
    agreement: AgreementOpt = None,
    no_cache: NoCacheOpt = False,
    storage: StorageOpt = None,
    baseline: BaselineOpt = None,
    resume: ResumeOpt = None,
    set_: SetOpt = None,
    quiet: QuietOpt = False,
    no_dashboard: NoDashOpt = False,
) -> None:
    """Build a gold set: records where the judge panel agrees.

    Writes labelled.jsonl (consensus records) and no_consensus.jsonl (kept, not discarded).
    """
    overrides = build_overrides(
        data=data, limit=limit, workers=workers, no_cache=no_cache, storage=storage,
        baseline=baseline, agreement=agreement, sets=set_,
    )
    _judge("label", config, overrides, resume, quiet, no_dashboard)


@judge_app.command("score")
def judge_score(
    config: ConfigOpt = Path(DEFAULT_CONFIG),
    data: DataOpt = None,
    limit: LimitOpt = None,
    workers: WorkersOpt = None,
    agreement: AgreementOpt = None,
    prediction_field: Annotated[
        str | None, typer.Option("--prediction-field", help="Production prediction column (data.prediction_field).")
    ] = None,
    no_cache: NoCacheOpt = False,
    storage: StorageOpt = None,
    baseline: BaselineOpt = None,
    resume: ResumeOpt = None,
    set_: SetOpt = None,
    quiet: QuietOpt = False,
    no_dashboard: NoDashOpt = False,
) -> None:
    """Score production predictions against panel consensus.

    Consensus is treated as ground truth; supports baselines and gates like eval.
    """
    overrides = build_overrides(
        data=data, limit=limit, workers=workers, no_cache=no_cache, storage=storage,
        baseline=baseline, agreement=agreement, sets=set_,
    )
    if prediction_field:
        overrides["data.prediction_field"] = prediction_field
    _judge("score", config, overrides, resume, quiet, no_dashboard)
