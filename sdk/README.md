# mycelia-sdk

The kit for writing and running nodes for [MYCELIA](../README.md).

A node is a Python file with a literal `NODE` declaration (inputs, outputs,
parameters) and a `run(inputs, params, ctx)` function. This package provides
the pin types, the run context and the worker process that executes nodes.

It is installed into the Python environment you choose for running nodes and
depends only on NumPy and PyArrow.

Status: pre-alpha. The node contract is described in the design document,
section 6, and arrives in code in stage 2 of the development plan.

## Report sections

A node that has something to say in a report declares an optional output
`section` of type `ReportSection` and builds it with `mycelia_sdk.report`:

```python
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

section = report_section(
    ctx,
    NODE,
    params,
    say("Short pulses: {label}", label=recording.label),
    subject=recording.label,
    paragraphs=[say("Pulses beyond {threshold:.2f} µV.", threshold=threshold)],
    numbers=[
        number(
            say("{label}: short pulses", label=recording.label),
            say("{count} in {hours} h", count=len(found), hours=round(hours, 2)),
            key=True,  # goes into the report's key-number table
        )
    ],
    verdict=verdict,
)
```

Every sentence is an English template with named values. The *Report* node
writes it in the language chosen, looking the template up in
`mycelia_sdk/translations/<language>.json` (English template → translated
template, same placeholders); a template without a translation stays in
English and the report says how many did. Numbers are formatted by the
template, the same in every language. Names and a person's own words go in
as values, or as `literal(text)`, and are never translated.
