# `twverdict` package

The Python package behind the `twverdict` CLI. It is split by responsibility so each
part can be read, tested and replaced on its own:

| Package | Responsibility | Depends on |
|---|---|---|
| [config/](config/) | Suite schema, YAML loading with line-aware errors, `${VAR}` secrets, starter templates | none |
| [providers/](providers/) | Auth strategies, provider adapters, endpoint pools, the shared HTTP client registry | config |
| [execution/](execution/) | Work items, prompt rendering, the retrying caller, the threaded runner, the run pipeline | config, providers, core, storage |
| [core/](core/) | Pure logic with no I/O: consensus, metrics, aggregation, compare, gates, redaction | config (types only) |
| [storage/](storage/) | Run directories, response cache, checkpoint, dataset loading | config |
| [dashboard/](dashboard/) | Builds dashboard data **from stored artifacts only** and renders one HTML file | core, storage |
| [cli/](cli/) | Typer commands: a thin layer over `execution.pipeline` | everything |

## How a run flows

```
cli ──► config.load_suite ──► execution.pipeline.execute_run
                                  │
        storage.datasets.load_records ──► execution.tasks (records × judges = WorkItems)
                                  │
        providers.registry.build_registry (one httpx.Client per origin)
                                  │
        execution.runner.Runner ──► storage.cache / execution.caller ──► providers.adapters
                                  │          (each result checkpointed to results.jsonl)
        core.aggregate ──► core.compare / core.gates ──► metrics.json, records.jsonl
                                  │
        dashboard.render.render_run (reads the files just written)
```

`__init__.py` only holds `__version__`.
