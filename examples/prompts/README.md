# `examples/prompts/`

Jinja2 prompt templates. Available variables: `{{ input }}`, `{{ record.<field> }}`,
`{{ labels }}` and `{{ labels_text }}`. Undefined variables are an error.

| File | Notes |
|---|---|
| `route.j2` | v1: lists the labels and asks for `{"reasoning", "label"}` JSON. |
| `route_v2.j2` | v2: adds a one-line description per label. Against the mock server this fixes several records, which shows up as **wrong → correct** flips when run with `--baseline`. |

The exact template text is stored with every run (`prompt.txt`), and the dashboard shows a line diff against the baseline's prompt.
