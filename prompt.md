# Build prompt: twverdict

Paste everything below the line into Claude Code. Fill in the four decisions in
"Before you start" first, or leave them and let Claude Code ask you.

---

You are building a Python CLI toolkit called **twverdict**. Read this whole brief
before writing any code. Ask me about anything underspecified rather than guessing,
and propose a plan before you start implementing.

## Before you start: confirm these with me

1. **Task type.** Default assumption: single-label classification over a fixed label
   set defined in config. Confirm whether free-form rubric scoring is also needed.
2. **Judge repeats.** A "judge" is one (model, repeat index) pair, so 2 models at 5
   repeats is a panel of 10. Confirm whether repeats are meant to sample variance
   (each repeat needs its own temperature or seed) or to check stability at low
   temperature.
3. **Accuracy in score mode.** Default assumption: compare an existing prediction
   column in the input data against panel consensus. Confirm whether twverdict should
   instead call a system-under-test endpoint to generate predictions itself.
4. **Eval target.** Default assumption: eval mode calls a raw LLM endpoint with a
   prompt template from config. Confirm whether it should call my own service endpoint
   instead.

## What twverdict is

A config-driven evaluation toolkit for LLM classification systems, used both
internally and in client environments. Two commands share one engine (providers,
concurrency, metrics, dashboard):

- `twverdict judge` — LLM-as-judge: build labelled data, or score production data
  against panel consensus.
- `twverdict eval` — the prompt iteration loop: change a prompt, run one command,
  get a dashboard that is trivially comparable to the previous run.

The design target for eval is **100 runs a day**. Every decision should serve that:
fast, cheap, resumable, and comparable without manual work.

## Vocabulary (use these names consistently in code and docs)

- **run** — one execution, with a stable run id
- **suite** — the config file defining a run
- **panel** — the set of judges
- **judge** — one (model, repeat) pair
- **verdict** — one judge's output for one record
- **consensus** — the panel's agreed label for a record

## Command: `twverdict judge`

One command, all parameters available in config and overridable by flag. Two modes:

### `--mode label`
Input has no ground truth. Run every judge in the panel over every record. Records
where the panel agrees become the gold set. Output: a labelled dataset file plus a
dashboard.

### `--mode score`
Input is production data with existing predictions. Run the panel, treat consensus as
ground truth, score the production prediction against it. Output: dashboard with full
metrics.

### Consensus rules
- Default: unanimous agreement across all judges.
- Threshold must be configurable (`agreement: unanimous | fraction: 0.8 | majority`).
- **Coverage** (percent of records reaching consensus) is a headline metric, not a
  footnote. A strict panel drops a lot of records and the user must see that.
- Records that fail to reach consensus are kept and shown as their own dashboard
  section with every judge's verdict and reasoning side by side. These are usually
  where the task itself is ambiguous, so they are valuable, not waste.

## Command: `twverdict eval`

Run a prompt against a dataset, score against gold labels, emit the dashboard.
Also:

- `twverdict eval compare <run-a> <run-b>` — side-by-side diff of two runs.
- Config can pin a baseline run id so every run auto-compares against it.
- The dashboard must show **flipped records**: which records went correct → wrong and
  wrong → correct versus the baseline. This is the real signal when iterating on a
  prompt, more useful than the aggregate delta.
- Store the exact prompt text, model, params and a config hash with every run, and
  show a **prompt diff** between compared runs.

## Concurrency (important, get this right)

- Thread-based: a `ThreadPoolExecutor` with configurable worker count.
- **One shared `httpx.Client` per provider endpoint**, with a connection pool sized to
  the worker count, reused across all threads. Do not create a client per request,
  per thread, or per record. Keep-alive and connection reuse are the point.
- Separate concurrency limits per provider, since rate limits differ.
- Retries with exponential backoff and jitter on 429 and 5xx.
- When a model has multiple endpoints or keys configured, rotate across them and fail
  over on 429 or auth failure. Report per-endpoint usage in the run summary.
- Graceful shutdown on Ctrl-C: finish in-flight requests, checkpoint, exit cleanly.

## Providers and auth

Support multiple endpoints and multiple keys per model. Auth types in config, all of
these:

- bearer token
- API key header (configurable header name, e.g. `x-api-key`)
- query parameter
- basic auth
- AWS SigV4 (Bedrock)
- Azure AD / OAuth2 client credentials with token refresh
- custom static headers
- no auth (local models)

Secrets come from env vars only, referenced in config as `${VAR_NAME}`. Never inline a
secret in config, never log one, never write one to a run artifact. Keep the secret
resolution layer behind a small interface so a vault backend can be added later.

Request and response shapes vary by provider, so put an adapter layer behind one
interface: OpenAI-compatible, Anthropic, Bedrock, Azure OpenAI, and a generic adapter
driven by config (JSONPath-style extraction for the response field).

## Dashboard

A **single self-contained HTML file** per run: no server, no CDN, no external assets.
Everything inlined so it can be emailed, committed, or opened from a client laptop.
It must look good and be genuinely interactive, not a dump of tables.

Contents:

- **Header**: run id, timestamp, model, config hash, baseline comparison if set.
- **Headline metrics**: accuracy, coverage, macro and weighted F1, total cost, total
  tokens, latency p50/p90/p99. Each with a delta versus baseline, colored by direction.
- **Per-label table**: precision, recall, F1, support, per label.
- **Confusion matrix**. This is the piece to get right:
  - Labels come from a `labels:` list in config so the matrix always has a fixed,
    known shape, including labels with zero occurrences.
  - **Every cell shows its own predicted and actual label inline**, not only via the
    row and column headers. With a large matrix the headers scroll out of view, so each
    cell must be readable on its own. Show the pair in small text inside or adjacent to
    the cell, plus the count.
  - Sticky row and column headers as a second line of defense.
  - Cells are clickable and filter the record table below to that pair.
  - Color intensity by count, with a toggle for raw counts versus row-normalized
    percentages.
- **Records table**: all records, filterable by correct/incorrect/parse-failure/
  no-consensus, searchable, with the full input, expected label, predicted label, and
  the model's reasoning. Failed records are the default view, since that is what people
  actually open the dashboard to read.
- **Judge panel view** (judge mode): per-record verdict from every judge, with
  per-judge agreement rate so an outlier judge is visible.
- **Prompt and config**: the exact prompt used, collapsible, with diff versus baseline.

## Metrics

- Accuracy, precision, recall, F1 per label, plus macro and weighted averages.
- Confusion matrix over the config-declared label set.
- Coverage (judge mode).
- Token counts in and out, and **cost**, using a per-model price per 1M tokens in
  config.
- Latency p50, p90, p99, not just the mean.
- **Parse failures are a first-class outcome.** A response that is not a valid label is
  neither correct nor incorrect. Track it separately, show it in the dashboard, and
  never silently fold it into the wrong bucket.

## Run storage and caching

- Runs land in `.twverdict/runs/<run-id>/` by default, path configurable so a team can
  point at shared storage.
- Each run directory: config snapshot, prompt, raw responses, per-record results,
  metrics JSON, and the HTML dashboard.
- **Response cache** keyed on (prompt hash, input hash, model, params). Re-running
  after a crash or a partial change should cost almost nothing. `--no-cache` to force.
- Checkpoint during the run so an interrupted run resumes instead of restarting.

## CI

`twverdict eval` exits non-zero when a configured gate fails: accuracy below an
absolute threshold, or a regression against baseline beyond a configured margin.
Machine-readable metrics JSON alongside the HTML.

## Client safety

Everything runs locally. No telemetry, no phoning home. Config can declare fields to
redact before anything is written to the HTML or to disk, because dashboards contain
production data and get shared.

## Config

Single YAML file, with every CLI flag also settable in config and CLI taking
precedence. Design it so the common case is short and the full case is expressible.
Include a `twverdict init` that scaffolds a commented starter config, and validate
config with clear, specific error messages that name the offending key and line.

## Deliverables

1. A plan, for my review, before implementation.
2. The package, with a clean separation between: providers/auth, execution and
   concurrency, metrics, storage, dashboard rendering, and CLI.
3. Tests: unit tests for metrics and consensus logic, and integration tests against a
   mock provider so nothing in the test suite hits a real API.
4. A README with a quickstart, the full config reference, and a worked example.
5. Example configs for both commands and a small sample dataset.

## Working style

- Start with the engine and a working end-to-end slice on one provider, then add
  breadth.
- Keep the dashboard rendering decoupled from the runner, so it can be regenerated
  from a stored metrics JSON without re-running the models.
- Prefer clarity over cleverness. This will be read and extended by other people.