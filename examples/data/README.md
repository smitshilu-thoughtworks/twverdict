# `examples/data/`

`tickets.jsonl`: 40 synthetic customer-support tickets.

| Field | Meaning |
|---|---|
| `id` | Stable record id (`T001`…), used to match records across runs. |
| `text` | The ticket (the `input_field`). |
| `label` | Gold label: one of `billing, technical, account, shipping, other`. |
| `predicted` | A pretend production prediction for `judge score`. Some are wrong, and one (`garbage`) is not a valid label, so it shows up as a parse failure. |
| `customer_email` | Fake PII used to demonstrate `redact.fields`. |

Several tickets are deliberately ambiguous (refund for shipping, customs fees, login vs technical), so judge panels disagree on them. All data is synthetic.
