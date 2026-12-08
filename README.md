# twverdict

A config-driven evaluation toolkit for LLM **classification** systems. Two commands
share one engine (providers, concurrency, caching, metrics, dashboard):

| Command | What it is for |
|---|---|
| `twverdict judge label` | LLM-as-judge with no ground truth: a **panel** of judges labels every record, and records where the panel agrees become a **gold set**. |
| `twverdict judge score` | Production monitoring: the panel's **consensus** becomes ground truth, and your production predictions are scored against it. |
| `twverdict eval` | The prompt-iteration loop: change a prompt, run one command, and get a dashboard that compares itself to the previous run. |
| `twverdict compare A B` | Side-by-side diff of any two runs (eval or judge). |
| `twverdict render <run>` | Rebuild a dashboard from stored artifacts, with no model calls. |
| `twverdict runs` | List recent runs. |
| `twverdict init` | Create a fully commented starter suite. |

eval is built for **100 runs a day**: fast (thread pool, pooled keep-alive connections), cheap (response cache), resumable (checkpointing), and comparable without manual work (baselines, flipped records, prompt diffs).

Everything runs locally: there's no telemetry and nothing phones home. Every run produces a **single self-contained HTML dashboard** with no CDN and no external assets, so you can email it, commit it, or open it on a client laptop.

---

## Contents

- [Vocabulary](#vocabulary)
- [Install](#install)
- [Quickstart (no API key needed)](#quickstart-no-api-key-needed)
- [Worked example: label, iterate, gate](#worked-example-label-iterate-gate)
- [Commands](#commands)
- [Config reference](#config-reference)
- [Providers and auth](#providers-and-auth)
- [Concurrency, retries and failover](#concurrency-retries-and-failover)
- [Consensus](#consensus)
- [Metrics](#metrics)
- [The dashboard](#the-dashboard)
- [Run storage, caching and resume](#run-storage-caching-and-resume)
- [CI](#ci)
- [Client safety](#client-safety)
- [Extending twverdict](#extending-twverdict)
- [Development](#development)
- [Repository layout](#repository-layout)

---

## Vocabulary

These names are used consistently in code, config, output files and the dashboard.

| Term | Meaning |
|---|---|
| **run** | One execution. It has a stable run id: `<utc-timestamp>-<suite>-<config-hash[:6]>`. |
| **suite** | The YAML config file that defines a run. |
| **panel** | The set of judges. |
| **judge** | One (model, repeat index) pair. Two models at 5 repeats each is a panel of 10. |
| **verdict** | One judge's output for one record. |
| **consensus** | The panel's agreed label for a record, if it reached the agreement threshold. |

---

## Install

Requires Python 3.11 or later.

```bash
pip install -e .            # from a checkout
pip install -e '.[aws]'     # + AWS SigV4 for Bedrock (botocore)
pip install -e '.[dev]'     # + pytest, ruff
```

---

## Quickstart (no API key needed)

The repo includes a tiny OpenAI-compatible mock LLM (standard library only) so you can see everything end to end:

```bash
python examples/mock_server.py &                     # http://127.0.0.1:8765/v1

twverdict eval -c examples/eval.yaml                 # first run
open .twverdict/runs/*/dashboard.html                # or xdg-open / start
```

For your own project:

```bash
twverdict init my-eval            # twverdict.yaml + prompts/classify.j2 + data/sample.jsonl
cd my-eval
export OPENAI_API_KEY=sk-...
twverdict eval                    # reads ./twverdict.yaml by default
```

---

## Worked example: label, iterate, gate

The examples use a 40-ticket support dataset ([examples/data/tickets.jsonl](examples/data/tickets.jsonl)) with five labels: `billing, technical, account, shipping, other`. The mock server must be running.

**1. Build a gold set with a judge panel.** [examples/judge-label.yaml](examples/judge-label.yaml) defines a panel of 5 judges: `large` ×3 at temperatures 0/0.7/1.0 (variance sampling) and `mini` ×2 at temperature 0 with distinct seeds (a stability check). Agreement is unanimous.

```bash
twverdict judge label -c examples/judge-label.yaml
```

```
 coverage             │   70.0%
 consensus_records    │      28
 no_consensus_records │      12
 mean_judge_agreement │   94.4%
```

28 records became `labelled.jsonl`. The other 12 are kept in `no_consensus.jsonl` and get their own dashboard section, which shows every judge's verdict and reasoning side by side. The judge panel view flags `large#1` (T=0.7) as an outlier.

**2. Evaluate a prompt against that gold set.** No file copying: [examples/eval-from-gold.yaml](examples/eval-from-gold.yaml) uses `data: { from_run: latest }`.

```bash
twverdict eval -c examples/eval-from-gold.yaml
```

**3. Iterate on the prompt.** Run v1, then v2 with a baseline:

```bash
twverdict eval -c examples/eval.yaml
twverdict eval -c examples/eval.yaml \
  --set prompt.template_file=prompts/route_v2.j2 --baseline latest
```

```
 accuracy           │   97.5% │  +12.5pp
 macro_f1           │   0.982 │  +0.124
 ...
flipped vs baseline: 0 correct→wrong · 5 wrong→correct · 0 other
gate PASS min_accuracy: accuracy 0.9750 >= 0.6000
gate PASS max_accuracy_drop: accuracy changed +0.1250 vs baseline (allowed drop 0.0500)
```

The dashboard shows which 5 records flipped, the prompt diff, and the config diff. A rerun of either command costs nothing, because every response comes from the cache.

**4. Score production predictions.** [examples/judge-score.yaml](examples/judge-score.yaml) scores the `predicted` column against a `fraction: 0.75` consensus:

```bash
twverdict judge score -c examples/judge-score.yaml
```

**5. Compare any two runs** and get a compare dashboard:

```bash
twverdict compare <baseline-run> <current-run>
```

---

## Commands

All run commands read `./twverdict.yaml` unless `-c/--config` is given. **Every flag maps to a config key**, and the CLI value wins over the file.

### Shared run flags (`eval`, `judge label`, `judge score`)

| Flag | Config key | Notes |
|---|---|---|
| `-c, --config PATH` | | Suite file. |
| `--data PATH` | `data.path` | Also clears `data.from_run`. |
| `--limit N` | `data.limit` | First N records only (smoke runs). |
| `-w, --workers N` | `execution.workers` | Thread count. |
| `--no-cache` | `execution.cache: false` | Force fresh calls. |
| `--storage PATH` | `storage.path` | Where runs and the cache live. |
| `-b, --baseline REF` | `baseline` | Run id, unique prefix, `latest`, or a path. `latest` means the run *before* this one. |
| `--set KEY=VALUE` | any key | Repeatable. The value is parsed as YAML: `--set agreement=0.8`, `--set models.main.params.temperature=0.2`. |
| `--resume RUN_ID` | | Continue an interrupted run (the config must be unchanged). |
| `-q, --quiet` | | No progress bar. |
| `--no-dashboard` | | Skip HTML. You can produce it later with `twverdict render`. |

`judge label` and `judge score` add `--agreement unanimous|majority|0.8`. `judge score` adds `--prediction-field COL`.

### Inspection commands (no model calls)

```bash
twverdict compare BASELINE CURRENT [-o out.html]   # deltas, flips, prompt + config diff
twverdict render [RUN]                             # regenerate dashboard.html (default: latest)
twverdict runs [-n 20]                             # recent runs with headline numbers
```

These find storage from `--storage`, or from `storage.path` in `./twverdict.yaml` (or `-c`), or else they fall back to `.twverdict`.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Success, and all gates passed |
| 1 | A configured gate failed |
| 2 | Config, data or prompt error (the message names the key and line) |
| 3 | Run failed (for example, every key for a model was rejected) |
| 130 | Interrupted. Resume with `--resume <run-id>` |

---

## Config reference

One YAML file. The common case is short:

```yaml
suite: ticket-routing
labels: [billing, technical, account, other]
data: { path: data/tickets.jsonl, label_field: label }
models:
  main:
    provider: openai
    model: gpt-4.1-mini
    endpoints:
      - url: https://api.openai.com/v1
        auth: { type: bearer, token: "${OPENAI_API_KEY}" }
prompt: { template_file: prompts/classify.j2 }
```

Relative paths resolve against the suite file's directory. Unknown keys are rejected, so a typo becomes an error that names the key and its line:

```
invalid config in suite.yaml:
  - models.main.endpoints[0].auth.type line 13: Input tag 'baerer' found using 'type' does not match any of the expected tags: 'bearer', 'api_key_header', ...
```

> **YAML tip:** quote `${VAR}` inside flow mappings `{ ... }`, because `{` and `}` are YAML syntax there: `auth: { type: bearer, token: "${KEY}" }`. In block style (`token: ${KEY}`) quoting is optional.

### Top level

| Key | Type | Default | Description |
|---|---|---|---|
| `suite` | str | required | Name used in run ids and titles. |
| `labels` | list[str] | required | The fixed label set (at least 2, unique). It defines the confusion matrix shape, including labels with zero occurrences. |
| `data` | map | required | See [data](#data). |
| `models` | map name → model | required | See [models](#models). |
| `prompt` | map | required | See [prompt](#prompt). |
| `parse` | map | auto | See [parse](#parse). |
| `target` | map | the only model | eval: `{model: <name>, params: {...}}`. Required if more than one model is defined. |
| `panel` | list | every model ×1 | judge: see [panel](#panel). |
| `agreement` | `unanimous` \| `majority` \| `{fraction: f}` \| `f` | `unanimous` | Consensus rule. A bare number is shorthand for a fraction. |
| `baseline` | str | none | Run to compare against automatically. |
| `gates` | map | none | See [gates](#gates). |
| `redact` | map | none | See [redact](#redact). |
| `storage.path` | str | `.twverdict` | Point at shared storage for a team. |
| `execution` | map | | See [execution](#execution). |

### data

| Key | Default | Description |
|---|---|---|
| `path` | | `.jsonl`, `.json` (a list, or `{records: [...]}`) or `.csv`. Exactly one of `path` and `from_run`. |
| `from_run` | | Use the `labelled.jsonl` of a `judge label` run (an id, prefix or path). `latest` picks the latest run that has a gold set. `label_field` and `id_field` default to that run's. |
| `format` | `auto` | `auto` (by extension) \| `jsonl` \| `json` \| `csv`. |
| `id_field` | `id` | Stable record id, used to match records across runs (flips). If no record has it, the 1-based row number is used. |
| `input_field` | `text` | A field name, or a list of fields (rendered as `field: value` lines). |
| `label_field` | | eval: the gold label column (required). judge label: the column name written to `labelled.jsonl` (default `label`). |
| `prediction_field` | | judge score: the production prediction column (required). |
| `limit` | | Only the first N records. |

### models

Each entry under `models:` is a named model used by `target` and `panel`.

| Key | Default | Description |
|---|---|---|
| `provider` | required | `openai` \| `anthropic` \| `bedrock` \| `azure_openai` \| `generic`. |
| `model` | required (not for generic) | Provider model id (the Azure deployment name if `endpoint.deployment` is unset). |
| `endpoints` | required | One or more endpoints. Several = rotation and failover. See below. |
| `params` | `{}` | Passed to the provider, e.g. `temperature`, `max_tokens`, `seed`, `top_p`. |
| `price` | 0 | `{input_per_1m, output_per_1m}` in USD per 1M tokens, for cost metrics. |
| `concurrency` | `execution.workers` | This model's own in-flight limit (rate limits differ by provider). |
| `timeout` | 60 | Seconds per request. |
| `generic` | | Required for `provider: generic`. See [generic adapter](#generic-adapter-your-own-service). |

Endpoint keys:

| Key | Description |
|---|---|
| `url` | Base URL. The adapter appends its path unless the URL already ends with it. |
| `auth` | See [auth types](#auth-types). Default `{type: none}`. |
| `headers` | Extra static headers for this endpoint. |
| `name` | Label for usage reporting (default: the index). |
| `deployment`, `api_version` | Azure OpenAI only. |

### prompt

| Key | Description |
|---|---|
| `template` / `template_file` | Jinja2 user message (exactly one of the two). |
| `system` / `system_file` | Optional Jinja2 system message. |

Template variables: `{{ input }}` (the record's input text), `{{ record.<field> }}` (any field), `{{ labels }}` (list), and `{{ labels_text }}` (comma-separated). Undefined variables are an error, not silently blank.

### parse

How a response becomes a label. **A response that is not a valid label is a parse failure. It is never guessed into the nearest bucket.**

| Key | Default | Description |
|---|---|---|
| `mode` | `auto` | `auto`: JSON object (also inside a ```json fence), then the exact label, then a `Label: X` line, then the last line. `json`: JSON only. `label`: the whole response must be a label. `regex`: use `regex`. |
| `json_field` | `label` | JSON key holding the label. |
| `reasoning_field` | `reasoning` | JSON key holding the reasoning (shown in the dashboard). |
| `regex` | | With a named group `label`, or group 1. |
| `case_sensitive` | `false` | |

### panel

```yaml
panel:
  - model: large
    repeats: 3                     # judges large#0, large#1, large#2
    temperatures: [0.0, 0.7, 1.0]  # cycled per repeat (variance sampling)
  - model: mini
    repeats: 2
    temperatures: [0.0]            # stability check...
    seeds: auto                    # ...with distinct seeds: base_seed + repeat index
    params: { max_tokens: 200 }    # merged over models.mini.params
```

| Key | Default | Description |
|---|---|---|
| `model` | required | A name under `models`. |
| `repeats` | 1 | Number of judges for this model. |
| `temperatures` | | Per-repeat temperatures, cycled. |
| `seeds` | | A list (cycled), or `auto` (`base_seed + i`). |
| `base_seed` | 1 | |
| `params` | `{}` | Extra params for these judges. |

The repeat index is always part of the cache key, so repeats with identical params are still distinct calls.

### gates

All optional. Any failure means exit code 1.

| Key | Meaning |
|---|---|
| `min_accuracy` | accuracy ≥ value |
| `min_macro_f1` | macro F1 ≥ value |
| `min_coverage` | judge coverage ≥ value |
| `max_parse_failure_rate` | parse failure rate ≤ value |
| `max_accuracy_drop` | accuracy may drop at most this much vs the baseline (absolute: `0.02` = 2 points). Skipped when there is no baseline. |
| `max_macro_f1_drop` | Same, for macro F1. |

### redact

```yaml
redact:
  fields: [customer_email, account.number]      # dotted paths for nested fields
  patterns: ['[\w.+-]+@[\w-]+\.[\w.]+']          # regexes applied to every stored string
  replacement: "[REDACTED]"
```

Redaction is applied **before anything is written to disk or the dashboard**: records, model reasoning and raw responses, the response cache, labelled outputs, and the HTML. The values of redacted fields are also scrubbed wherever they appear verbatim, for example when a model echoes them.

### execution

| Key | Default | Description |
|---|---|---|
| `workers` | 16 | Thread pool size. It also sizes each HTTP connection pool. |
| `cache` | `true` | Response cache. |
| `retry.max_attempts` | 5 | Per call, across endpoints. |
| `retry.base_delay` | 1.0 | Seconds. Exponential: base × 2^(n-1), with jitter. |
| `retry.max_delay` | 30.0 | Cap, which also caps `Retry-After`. |

---

## Providers and auth

### Adapters

| `provider` | API | Notes |
|---|---|---|
| `openai` | Chat Completions | Also vLLM, Ollama, LM Studio, LiteLLM, and any OpenAI-compatible gateway. |
| `anthropic` | Messages | `max_tokens` defaults to 1024. `seed` is dropped (unsupported). |
| `bedrock` | Converse | Use `auth: {type: sigv4}`. Params map to `inferenceConfig` (`temperature`, `max_tokens`→`maxTokens`, `top_p`→`topP`). |
| `azure_openai` | Chat Completions | `/openai/deployments/<deployment>/chat/completions?api-version=...` |
| `generic` | any JSON over HTTP | Config-driven request template and JSONPath extraction. |

### Auth types

**Secrets come from environment variables only**, written as `${VAR_NAME}`. Secret fields (`token`, `key`, `password`, `client_secret`, AWS keys) *must* be `${...}` references, and inline secrets are rejected at load time. A missing variable is reported with the exact key path. Resolved secrets are never logged, and never written to the config snapshot, results, cache or dashboard.

| `type` | Keys | Sends |
|---|---|---|
| `bearer` | `token` | `Authorization: Bearer <token>` |
| `api_key_header` | `key`, `header` (default `x-api-key`), `prefix` | `<header>: <prefix><key>`. Use `header: api-key` for Azure and `x-api-key` for Anthropic. |
| `query_param` | `key`, `param` (default `api_key`) | `?<param>=<key>` |
| `basic` | `username`, `password` | HTTP Basic |
| `sigv4` | `region`, `service` (default `bedrock`), `access_key_id`, `secret_access_key`, `session_token` | AWS Signature V4. Omit the keys to use the standard AWS credential chain. Needs `twverdict[aws]`. |
| `azure_ad` / `oauth2_client_credentials` | `client_id`, `client_secret`, `tenant_id` or `token_url`, `scope` | Bearer token from the client-credentials flow. Cached, refreshed 60s before expiry, and refreshed again on a 401. |
| `headers` | `headers: {Name: value}` | Static headers (values may use `${VAR}`). |
| `none` | | Nothing (local models). |

[examples/providers.yaml](examples/providers.yaml) is a reference showing every provider and auth type.

### Generic adapter (your own service)

eval's target is an abstraction: an LLM target with a prompt template. Point it at a `generic` model and eval calls **your own service** through the same path:

```yaml
models:
  my_service:
    provider: generic
    endpoints:
      - url: https://classifier.internal
        auth: { type: bearer, token: "${CLASSIFIER_TOKEN}" }
    generic:
      request:
        path: /v2/classify
        method: POST
        body: { text: "{{ prompt }}", options: "{{ params }}" }
      response:
        text: $.result.label          # JSONPath; the value is then parsed like any reply
        tokens_in: $.usage.input
        tokens_out: $.usage.output
target: { model: my_service }
prompt: { template: "{{ input }}" }  # send the raw input
```

Body strings are rendered with `prompt`, `system`, `model` and `params`. A string that is exactly one expression (`"{{ params }}"`) keeps its JSON type.

---

## Concurrency, retries and failover

- **Threads:** a `ThreadPoolExecutor` with `execution.workers` threads.
- **Connections:** exactly **one shared `httpx.Client` per endpoint origin** (scheme://host:port). Its connection pool is sized to the worker count, and the client is reused by every thread, record and judge for the whole run. Several keys for the same URL share that one client, with auth applied per request. Keep-alive connections are reused instead of re-handshaking.
- **Per-provider limits:** each model has its own semaphore (`models.<name>.concurrency`).
- **Retries:** 429, 408/409/425 and 5xx responses, transport errors and malformed bodies are retried with exponential backoff and jitter. `Retry-After` is honoured (capped at `max_delay`). Other 4xx responses are not retried.
- **Rotation and failover:** with several endpoints or keys, calls rotate round-robin. A 429 puts that endpoint in cooldown and moves on immediately. A 401/403 disables that endpoint for the run. If every endpoint of a model is disabled, the run stops with exit code 3. Per-endpoint usage (requests, successes, 429s, 5xx, auth failures) is in `metrics.json` and the dashboard.
- **Ctrl-C:** no new calls start, in-flight calls finish and are checkpointed, and the run exits with code 130 and prints the resume command. A second Ctrl-C aborts immediately.

---

## Consensus

Each judge gives one verdict per record: a label, or nothing if it failed (parse failure or error). **The denominator is always the full panel**, so a failed judge counts against consensus rather than being dropped.

| Rule | Reached when |
|---|---|
| `unanimous` (default) | Every judge gave the same valid label. |
| `majority` | The top label has more than half of the panel. |
| `{fraction: f}` | The top label has at least f of the panel, and is not tied. |

**Coverage**, the share of records that reached consensus, is a headline metric. A strict panel drops many records, and you should see that. Records without consensus are kept: they get their own dashboard section with every verdict and its reasoning side by side, plus `no_consensus.jsonl` in label mode.

Per-judge agreement comes in two forms:
- **agreement with panel**: agreement with the plurality label on every record. This drives outlier detection and works under any rule.
- **agreement with consensus**: only on covered records (100% by definition under `unanimous`).

There is also a pairwise judge-agreement matrix.

---

## Metrics

| Metric | Definition |
|---|---|
| accuracy | correct / all scored records. **Parse failures and errors count as not correct.** |
| accuracy_excluding_failures | correct / records that produced a label |
| precision, recall, F1 per label | Recall's denominator includes that label's parse failures (they are misses). |
| macro F1 / P / R | Unweighted mean over labels present in the gold data |
| weighted F1 / P / R | Support-weighted mean |
| confusion matrix | rows = actual, columns = predicted, over the config `labels`, plus *parse failure* and *error* columns |
| parse_failure_rate, error_rate | First-class outcomes, never folded into another bucket |
| coverage | judge: records with consensus / records |
| tokens | in, out and total |
| cost | `total` (all calls at list price) and `spent` (excluding cache hits) |
| latency | p50, p90, p99 (linear interpolation), mean, max, per successful request |

Record outcomes: `correct`, `incorrect`, `parse_failure`, `error`, `no_consensus`, `invalid_gold`, and `consensus` in label mode. In score mode, a production prediction that is not one of the labels is a parse failure, listed in `invalid_predictions`.

`metrics.json` is machine-readable (`schema_version: 1`). `headline` holds the flat numbers CI reads, and `comparison` holds baseline deltas and flip counts.

---

## The dashboard

`dashboard.html` is one file, with CSS, JS and data all inlined. It needs no server, CDN or network, and it adapts to light and dark mode.

- **Header**: run id, timestamp, models, config hash, baseline, agreement rule, gate status.
- **Headline metrics**: accuracy and/or coverage, macro and weighted F1, parse failures, cost, tokens, latency p50/p90/p99. Each shows a delta vs the baseline, colored by whether it got better or worse (lower cost and latency count as better).
- **Per-label table**: precision, recall, F1, support and predicted counts.
- **Confusion matrix**:
  - **Every cell shows its own `actual → predicted` pair inline, plus the count**, so a cell stays readable when the headers have scrolled away.
  - Sticky row and column headers.
  - Click a cell to filter the records table to that pair.
  - Color intensity by count, with diagonal and off-diagonal on separate scales, and a toggle between counts and row-normalized percentages.
  - Parse-failure and error columns.
- **Judge panel** (judge modes): per-judge agreement with outlier highlighting, sampling params, label distribution, pairwise agreement heatmap, consensus label distribution.
- **No consensus** (judge modes): each ambiguous record with every verdict and its reasoning side by side, with dissenting verdicts highlighted.
- **Flipped records** (with a baseline): correct → wrong, wrong → correct, and other changes, each with baseline and current reasoning.
- **Records**: every record. Filter by failed / correct / incorrect / parse failure / error / no consensus, search, sort, page through, and expand a row for the full input, reasoning, raw response and all fields. **Failures are the default view.**
- **Prompt and config**: the exact prompt (collapsible), a line diff vs the baseline, a config diff, and the full config snapshot.
- **Usage**: per model and per endpoint, plus gate results.

The dashboard is built **only from stored artifacts**. `twverdict render <run>` regenerates it from `metrics.json`, `records.jsonl` and the snapshots, without calling a model.

---

## Run storage, caching and resume

```
.twverdict/                       # storage.path
  cache.sqlite                    # response cache, shared across runs
  compare/<a>__vs__<b>.html       # twverdict compare output
  runs/<run-id>/
    manifest.json                 # id, command, status, timestamps, config + prompt hash, models, judges, baseline
    config.yaml                   # effective config snapshot (secrets stay ${VAR})
    prompt.txt                    # exact prompt template
    results.jsonl                 # one line per (record, judge) call; also the resume checkpoint
    raw/responses.jsonl           # raw provider responses (redacted)
    records.jsonl                 # one line per record: input, expected, predicted, outcome, verdicts
    metrics.json                  # machine-readable metrics
    dashboard.html                # self-contained dashboard
    labelled.jsonl                # judge label: the gold set
    no_consensus.jsonl            # judge label: records without consensus
```

- **Response cache:** keyed on (prompt template hash, rendered input hash, provider and model identity, params including temperature and seed, repeat index). Rerunning after a crash or a partial change only pays for calls that actually changed. `--no-cache` forces fresh calls. Endpoints, keys and prices are not part of the key.
- **Checkpointing:** every finished call is appended to `results.jsonl` immediately. `--resume <run-id>` skips completed calls. Resume refuses if the config or prompt changed: start a new run instead, and the cache keeps it cheap.
- **Config hash:** a hash of everything that affects outputs (labels, data, models, prompt text, parse rules, panel, agreement, redaction), excluding `execution`, `storage`, `baseline` and `gates`.

---

## CI

```yaml
# .github/workflows/eval.yml (excerpt)
- run: pip install -e .
- run: twverdict eval -c evals/routing.yaml --baseline $BASELINE_RUN -q
  env: { OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }} }
- uses: actions/upload-artifact@v4
  with: { name: eval, path: .twverdict/runs/ }
```

Configure `gates:` in the suite. A failure exits with code 1. Read `runs/<id>/metrics.json` for anything else. Point `storage.path` at shared storage so CI and developers see the same baselines.

---

## Client safety

- **Local only:** no telemetry, analytics or update checks. The only network calls go to the endpoints in your config.
- **Secrets:** environment variables only, referenced as `${VAR}`. Inline secrets are rejected. Secret values are scrubbed from logs (`ScrubbingFilter`) and error snippets, and are never written to any artifact. Typer's local-variable dumps are disabled.
- **Redaction:** `redact.fields` and `redact.patterns` are applied before anything touches disk or HTML.
- **Self-contained HTML:** the dashboard loads nothing external. Data is embedded as escaped JSON and rendered with `textContent`, never `innerHTML`.

---

## Extending twverdict

- **A new provider:** implement `build_request` and `parse_response` (see [providers/adapters/base.py](src/twverdict/providers/adapters/base.py)), register it in `ADAPTERS` in [providers/adapters/\_\_init\_\_.py](src/twverdict/providers/adapters/__init__.py), and add the name to `ProviderName` in [config/schema.py](src/twverdict/config/schema.py).
- **A new auth type:** add a pydantic model to `AuthConfig` in [config/schema.py](src/twverdict/config/schema.py), and an `httpx.Auth` plus a `match` arm in [providers/auth.py](src/twverdict/providers/auth.py).
- **A vault for secrets:** implement `SecretResolver.resolve(name) -> str | None` ([config/secrets.py](src/twverdict/config/secrets.py)) and pass it as `RunOptions(resolver=...)`.
- **A service target:** use the `generic` provider (no code needed). A non-HTTP target would implement the same `Target` idea as [execution/target.py](src/twverdict/execution/target.py).
- **Dashboard changes:** edit [dashboard/assets](src/twverdict/dashboard/assets/), then run `twverdict render` on existing runs. No rerun is needed.

Each package directory has its own README explaining what lives there.

---

## Development

```bash
uv venv && uv pip install -e '.[dev]'     # or: python -m venv .venv && pip install -e '.[dev]'
pytest                                    # 89 tests, no network (httpx.MockTransport)
ruff check src tests examples
```

- **Unit tests** cover metrics, consensus, parsing, config validation and errors, secrets, retry and pool logic, compare, gates, redaction, adapters and auth.
- **Integration tests** run the full pipeline against a mock provider: eval end to end, the cache, parse failures, baseline flips and gates, `latest` baselines, dashboard regeneration, redaction and no secrets on disk, one shared client per origin, CLI exit codes, judge label/score, `from_run`, 429 failover, auth failover, a fatal all-keys-dead run, 5xx retries, a graceful stop followed by resume, and resume refusal.

---

## Repository layout

```
src/twverdict/
  cli/          Typer commands: thin layer over execution.pipeline
  config/       schema, YAML loading with line-aware errors, secrets, starter templates
  providers/    auth strategies, endpoint pools, shared client registry
    adapters/   OpenAI, Anthropic, Bedrock, Azure OpenAI, generic
  execution/    work items, prompt rendering, caller (retries/failover), runner, pipeline
  core/         pure logic: consensus, metrics, aggregation, compare, gates, redaction
  storage/      run directories, response cache, checkpoint, dataset loading
  dashboard/    data model from artifacts + single-file HTML renderer
    assets/     template.html, style.css, app.js (vanilla, no deps)
tests/          unit/ and integration/ (mock provider only)
examples/       suites for every command, sample data, prompts, mock LLM server
```
