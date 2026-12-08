# `dashboard/`: the self-contained HTML report

| File | Contents |
|---|---|
| `model.py` | Builds the dashboard data dict **only from stored run artifacts** (`manifest.json`, `metrics.json`, `records.jsonl`, `prompt.txt`, `config.yaml`) plus the baseline run's artifacts. That decoupling is why `twverdict render` can regenerate any dashboard without calling a model. |
| `render.py` | Inlines `assets/` and the data (as escaped JSON in a `<script type="application/json">` tag) into one HTML file. `render_run()` writes `dashboard.html`, and `render_compare()` writes a compare dashboard. |
| `assets/` | The HTML shell, CSS and vanilla JS app. |

## Rules

- **No external assets**: no CDN, fonts, images or network fetches. The file must work offline from an email attachment.
- **No `innerHTML` with data**: the JS builds DOM nodes and inserts strings with `textContent`.
- The JSON blob escapes `<`, `>`, `&`, U+2028 and U+2029, so data cannot break out of the script tag.

## Changing the dashboard

Edit `assets/`, then regenerate existing runs: `twverdict render <run-id>`. No rerun is needed.
