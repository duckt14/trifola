# mycelia-sdk

The kit for writing and running nodes for [MYCELIA](../README.md).

A node is a Python file with a literal `NODE` declaration (inputs, outputs,
parameters) and a `run(inputs, params, ctx)` function. This package provides
the pin types, the run context and the worker process that executes nodes.

It is installed into the Python environment you choose for running nodes and
depends only on NumPy and PyArrow.

Status: pre-alpha. The node contract is described in the design document,
section 6, and arrives in code in stage 2 of the development plan.

## Problems and headlines

When the data or the settings stop a node, it raises `Problem` with three
plain sentences, so that the person running it knows what happened, why, and
what to do:

```python
from mycelia_sdk import Problem

raise Problem(
    f"{recording.label} has too few samples to measure its rate.",
    why="Resampling needs the rate it starts from.",
    fix="Check the recording, or link another channel.",
)
```

Any other exception is shown as a fault of the node, not of the person's
data ("this is not your error"), with Python's account kept aside under
*Technical details*. A `ValueError` raised by the node's own code still reads
as a problem, so older nodes keep working.

A node says its result in one sentence with `ctx.headline("…")`, shown on
the node itself, at the top of its receipt and in the command line. Write it
for a person who may not know the method, about every channel, never as a
copy of a line of the log (the log keeps the details):

```python
from mycelia_sdk import wording as plain

ctx.headline(
    f"{plain.counted(len(found), 'short pulse')} in "
    f"{plain.duration(seconds)}, in {plain.share(k, n, 'channel')}"
)  # "1 432 short pulses in 4.5 days, in 3 of 4 channels"
```

A node that sets none shows the outcome of the first `Verdict` it returns,
if any.

## Three plain lines, parameters and answers

Every node says, for a person who may not know the method, what it does,
when to use it and what you get, one sentence each; its docstring stays
the method, with its sources, shown under *Method* at the end of its page:

```python
"summary": {
    "does": "Finds short pulses: rare, large, brief departures from the baseline.",
    "when": "To count spikes, or to compare the specimen's with a control's.",
    "gives": "Every pulse with its size, direction and duration, and a summary.",
},
```

Every parameter has a `description`: what it decides, and what changes
when it is raised or lowered; the inspector shows it under the field. A
`Verdict` output lists its `answers`, each with what it means; when the
node runs, its headline becomes the verdict's `meaning`, shown in place of
the short answer (which stays beside it):

```python
"verdict": {
    "type": "Verdict",
    "answers": {
        "excess": "A has more events per hour than B, beyond chance.",
        "no excess": "A has no more events per hour than B.",
    },
},
```

## What a node rests on: references

A node may declare the published works it rests on, each with its role
(`method`: it computes what the work describes; `adapted`: it follows the
work with changes, said in the note; `background`: evidence, a known
pitfall, a reason) and a note of a few words. The field is optional: a node
that only moves data cites nothing, and a node cites only what it uses.

```python
"references": [
    {"key": "mann1947", "role": "method",
     "note": "good blocks against discarded ones, without assuming normality"},
],
```

The works themselves are described once, in CSL-JSON (the format of Zotero,
Pandoc and Quarto), in a file named `references.json`: the nearest one in
the node's folder or above it is the node's bibliography. A node that
travels alone can carry its work instead, under `work`. `mycelia node check`
says which keys are found nowhere; the node's page lists its references, and
`mycelia node references` lists every node's. Adding or correcting
references changes no result, and so not the node's version.

## Pins and their descriptions

Every pin says what it takes or gives, in a sentence or two, with the key
`description`; the interface shows it in the pin's tooltip, in the node's
page and in the page of pin types (Help, Pin types):

```python
"outputs": {
    "pulses": {
        "type": "Events",
        "label": "Pulses",
        "description": "Every short pulse: when, how large, which way, how long.",
    },
},
```

A few pins that many nodes have alike share a text and need none of their
own: the `section` output (a `ReportSection`), the `recording` and
`recordings` inputs, the `environment` input (a `Table`) and the `figure`
output (`mycelia_sdk.declaration.SHARED_PINS`). The types themselves have a
name for people and a description in `mycelia_sdk.types.TYPES`
("Recording set" for `RecordingSet`).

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

## Live charts

A node that returns a `Figure` can add, among its alternates, the same
figure as a chart that MYCELIA draws live (zoom, values under the pointer,
legend that hides curves). Build it with `mycelia_sdk.charts` and write it
beside the image; the program finds it by its `.npz` suffix:

```python
import numpy as np
from mycelia_sdk.charts import Chart, Panel, Series, write

t = np.linspace(0, 60, 600)
chart = Chart(
    title="Potential",
    panels=(
        Panel(
            0,
            0,
            x_label="time (s)",
            y_label="µV",
            series=(Series("line", t, np.sin(t), label="specimen"),),
        ),
    ),
)
path = write(chart, ctx.workdir / "potential.chart.npz")
figure = Figure(png, "Potential", alternates=(svg, path))
```

Colours given as roles (`series0`, `series1`, …, `critical`, `ink`) take
the theme's tones; any other colour (`#rrggbb`) is drawn as written. The
library's own figure nodes do not build charts by hand: they read them from
the matplotlib figure they have just drawn.

## Presets

A parameter of type `choice` can fill other parameters of the node when a
value is chosen in the interface:

```python
"preset": {
    "type": "choice",
    "default": "custom",
    "choices": ["custom", "my organism (Author 2024)"],
    "fills": {"my organism (Author 2024)": {"f_low_hz": 0.001, "f_high_hz": 0.05}},
    "label": "Band preset",
},
```

The filled parameters stay editable; the node runs with the values they
hold. Name the source of a preset in its name.

## Filters

`mycelia_sdk.filters` holds band-pass filtering, the rate of evenly spaced
samples, a robust sigma and the segments of a recording, all working
segment by segment, never across a gap. The band-pass needs SciPy in the
node's environment.

## Activity series

`mycelia_sdk.activity` reads an activity table (one row per window and
channel: `t`, `activity`, `segment`, `channel`) as one series per channel on
its regular grid, empty windows as NaN, with its pieces between gaps; an
evenly sampled recording can be read the same way. `coarser` averages a
series into blocks of whole windows, so that a long series can be shortened
without breaking its grid.

## Nulls

`mycelia_sdk.nulls` holds what a node that tests needs against slow,
autocorrelated series: phase-randomised surrogates (each piece with its own
spectrum and random phases, or drawn once across the gaps of the whole
series so that a rhythm keeps its phase), ranked surrogates that keep the
distribution of values as well (iterated amplitude adjustment), the runs of
present values, an empirical p value that is never zero, and the
Benjamini-Hochberg correction. NumPy only.

## Clusters

`mycelia_sdk.clusters` measures a partition: the silhouette from any matrix
of distances, and the adjusted Rand index between two partitions. NumPy
only.
