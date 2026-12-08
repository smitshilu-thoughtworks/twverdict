# `dashboard/assets/`: inlined into every dashboard

| File | Contents |
|---|---|
| `template.html` | The shell, with `{{TITLE}}`, `{{STYLE}}`, `{{SCRIPT}}` and `{{DATA}}` placeholders replaced by `render.py`. |
| `style.css` | Light and dark theme (`prefers-color-scheme`), KPI cards, the confusion matrix (sticky headers, per-cell pair labels), records table, verdict cards, diffs. |
| `app.js` | Vanilla ES5, no dependencies. It reads `#twv-data` and renders each section. |

## Sections in `app.js`

`header` → `kpis` → `perLabel` → `matrix`/`drawMatrix` → `judgePanel` → `noConsensus` →
`flips` → `recordsSection`/`drawRecords` → `promptConfig` → `usage`.

Interactive state lives in one `state` object: record filter, search, matrix cell filter,
page, normalization toggle, expanded rows, sort, flip tab. Interactions re-render only
the affected section.

Every confusion-matrix cell renders its own `actual → predicted` pair plus the count, so
it stays readable when the sticky headers are out of view. Clicking a cell sets
`state.cell` and filters the records table.

Data strings are inserted only through `h()` → `textContent`. Keep it that way.
