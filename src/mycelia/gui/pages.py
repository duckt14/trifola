# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Pages for people: what a value, a node or a run is, in the program's style.

Every view that explains something builds its page here, with
:class:`mycelia.gui.rich.Html`: a node's documentation (from its declaration,
not from Markdown), a node's receipt, and the overview of each kind of value
a node can produce. Nothing a value carries is left out: what has no place of
its own goes into a table of further details at the end.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import QCoreApplication
from PySide6.QtGui import QColor

from mycelia.engine import passive
from mycelia.engine.reports import shown
from mycelia.gui.patch.pins import SHAPE_WORDS, style
from mycelia.gui.rich import Html, badge, esc
from mycelia.gui.theme import Theme
from mycelia.gui.widgets import duration, number
from mycelia_sdk.declaration import (
    SUMMARY_KEYS,
    Declaration,
    Param,
    Pin,
    pin_description,
)
from mycelia_sdk.guardrails import RULES
from mycelia_sdk.references import citations_of, formatted, link
from mycelia_sdk.report import render
from mycelia_sdk.series import (
    AllanCurve,
    Events,
    Recording,
    RecordingSet,
    Spectrum,
    Tabular,
    TimeSeries,
)
from mycelia_sdk.types import TYPES, type_title
from mycelia_sdk.values import (
    Data,
    Figure,
    Report,
    ReportSection,
    Scalar,
    Table,
    Verdict,
)


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("Pages", text)


ROLE_WORDS = {
    "living specimen": "living specimen",
    "shorted input": "shorted input",
    "inert substrate": "inert substrate",
    "killed specimen": "killed specimen",
    "other": "other",
}

KNOWN_META = {
    "label": "Name",
    "role": "Role",
    "organism": "Organism",
    "node": "Node",
    "point": "Point",
    "session": "Session",
    "unit": "Unit",
    "clock": "Clock",
    "t0_unix": "First sample",
    "rate_sps": "Rate",
    "transient_s": "Discarded at the start",
    "discarded_s": "Discarded at the start",
    "reviewed": "Review sheet",
    "review_version": "Sheet version",
    "source": "Source",
    "threshold_uv": "Threshold",
    "band": "Band",
    "method": "Method",
    "hours": "Hours searched",
    "slope": "Log-log slope",
    "slope_band_hz": "Slope over",
    "note": "Note",
    "control": "Against",
}
SKIPPED_META = {"segments", "excluded", "instrument"}


def _moment(value: Any) -> str:
    try:
        return (
            datetime.fromtimestamp(float(value), UTC)
            .astimezone()
            .strftime("%d %b %Y, %H:%M:%S")
        )
    except (TypeError, ValueError, OverflowError, OSError):
        return shown(value)


def meta_value(key: str, value: Any) -> str:
    """One meta entry, written for people."""
    if value is None or value == "":
        return "—"
    if key == "t0_unix":
        return _moment(value)
    if key in ("transient_s", "discarded_s"):
        return duration(float(value))
    if key == "rate_sps":
        return f"{number(float(value))} samples per second"
    if key == "threshold_uv":
        return f"{number(float(value))} µV"
    if key == "reviewed":
        return tr("confirmed") if value else tr("not confirmed yet")
    if key == "clock":
        return (
            tr("the instrument's own clock")
            if value == "node"
            else tr("the wall clock")
        )
    if key == "unit":
        return "µV" if value == "uV" else str(value)
    if key == "band" and isinstance(value, list | tuple) and len(value) == 2:
        low, high = value
        lower = "—" if low is None else number(low)
        upper = "—" if high is None else number(high)
        return f"{lower} … {upper} Hz"
    if key == "hours":
        return duration(float(value) * 3600)
    if isinstance(value, float):
        return number(value)
    if isinstance(value, dict | list):
        text = json.dumps(value, ensure_ascii=False)
        return text if len(text) < 160 else text[:157] + "…"
    return str(value)


def meta_rows(meta: dict[str, Any]) -> list[tuple[str, str]]:
    """Every meta entry, known ones by their names, the others as they are."""
    rows = [
        (tr(KNOWN_META[k]), meta_value(k, meta[k]))
        for k in KNOWN_META
        if k in meta and meta[k] not in (None, "")
    ]
    rows += [
        (k, meta_value(k, v))
        for k, v in meta.items()
        if k not in KNOWN_META and k not in SKIPPED_META
    ]
    return rows


# --------------------------------------------------------------- values --


def _columns(page: Html, data: Any, units: dict[str, str]) -> None:
    rows = []
    for field in data.schema:
        name = str(field.name)
        rows.append([name, units.get(name, ""), str(field.type)])
    page.heading(tr("Columns"), 3)
    page.table([tr("Column"), tr("Unit"), tr("Kind")], rows)


def _segments(page: Html, meta: dict[str, Any]) -> None:
    segments = meta.get("segments") or []
    if not segments:
        return
    rows = []
    for i, s in enumerate(segments[:40], start=1):
        start, end = float(s.get("start_t", 0)), float(s.get("end_t", 0))
        rows.append(
            [
                str(i),
                duration(end - start),
                f"{int(s.get('rows', 0))}",
                str(s.get("after", "")),
            ]
        )
    page.heading(tr("Continuous stretches ({n})").format(n=len(segments)), 3)
    page.table(
        [tr("#"), tr("Length"), tr("Samples"), tr("After")], rows, right=(0, 1, 2)
    )
    if len(segments) > 40:
        page.para(tr("… and {n} more.").format(n=len(segments) - 40), "muted small")


def _excluded(page: Html, meta: dict[str, Any]) -> None:
    windows = meta.get("excluded") or []
    if not windows:
        return
    page.heading(tr("Excluded windows ({n})").format(n=len(windows)), 3)
    page.table(
        [tr("From"), tr("To"), tr("Why")],
        [
            [number(float(w[0])), number(float(w[1])), str(w[2]) if len(w) > 2 else ""]
            for w in windows
        ],
    )


def _instrument(page: Html, meta: dict[str, Any]) -> None:
    instrument = meta.get("instrument") or {}
    if not instrument:
        return
    page.heading(tr("Instrument"), 3)
    simple = [
        (k, meta_value(k, v)) for k, v in instrument.items() if k != "configurations"
    ]
    page.facts(simple)
    configurations = instrument.get("configurations") or []
    if len(configurations) > 1:
        page.table(
            [tr("From sample"), tr("Gain"), tr("Rate"), tr("Filter"), tr("Chopper")],
            [
                [
                    f"{c.get('boot')}/{c.get('sample')}",
                    shown(c.get("gain")),
                    shown(c.get("rate_sps")),
                    shown(c.get("filter")),
                    shown(c.get("chopper")),
                ]
                for c in configurations
            ],
        )


def tabular_page(theme: Theme, value: Tabular | Table) -> Html:
    """The overview of a table of numbers: what it is, its columns, its meta."""
    page = Html(theme)
    kind = value.TYPE if isinstance(value, Tabular) else "Table"
    title = value.label or {
        "Recording": tr("Recording"),
        "Events": tr("Events"),
        "AllanCurve": tr("Allan deviation curve"),
        "Spectrum": tr("Spectrum"),
        "TimeSeries": tr("Time series"),
    }.get(kind, tr("Table"))
    rows = value.data.num_rows
    note = f"{type_badge(theme, kind)} &nbsp; " + esc(
        tr("{rows} row(s), {cols} column(s)").format(
            rows=f"{rows:,}".replace(",", " "), cols=value.data.num_columns
        )
    )
    page.heading(title, 1, note)
    facts: list[tuple[str, str]] = []
    if isinstance(value, Recording):
        t = (
            value.column("t")
            if "t" in value.data.column_names and rows
            else np.zeros(0)
        )
        if len(t):
            facts.append((tr("Length"), duration(float(t[-1] - t[0]))))
        facts.append((tr("Role"), tr(ROLE_WORDS.get(value.role, value.role))))
        v = (
            value.column("value_uv")
            if "value_uv" in value.data.column_names and rows
            else np.zeros(0)
        )
        if len(v):
            facts.append(
                (
                    tr("Values"),
                    f"{number(float(np.nanmin(v)))} … {number(float(np.nanmax(v)))} µV "
                    f"(median {number(float(np.nanmedian(v)))})",
                )
            )
    elif isinstance(value, Events):
        facts.append((tr("Events"), f"{rows}"))
        if rows and "amplitude_uv" in value.data.column_names:
            a = value.column("amplitude_uv").astype(float)
            facts.append(
                (
                    tr("Amplitudes"),
                    f"{number(float(np.nanmin(a)))} … {number(float(np.nanmax(a)))} µV",
                )
            )
            above = int(np.sum(a > 0))
            facts.append((tr("Positive"), f"{above} of {rows}"))
    elif isinstance(value, AllanCurve) and rows:
        tau = np.asarray(value.column("tau_s"), dtype=float)
        facts.append(
            (tr("Averaging windows"), f"{number(tau.min())} … {number(tau.max())} s")
        )
    elif isinstance(value, Spectrum) and rows:
        frequencies = np.asarray(value.column("frequency_hz"), dtype=float)
        positive = frequencies[frequencies > 0]
        if len(positive):
            facts.append(
                (
                    tr("Frequencies"),
                    f"{number(positive.min())} … {number(positive.max())} Hz",
                )
            )
    elif isinstance(value, TimeSeries) and rows and "t" in value.data.column_names:
        t = value.column("t").astype(float)
        facts.append((tr("Length"), duration(float(t[-1] - t[0]))))
    meta = dict(value.meta)
    page.facts(facts + meta_rows(meta))
    _segments(page, meta)
    _excluded(page, meta)
    _instrument(page, meta)
    _columns(page, value.data, value.units if isinstance(value, Table) else {})
    return page


def recording_set_page(theme: Theme, value: RecordingSet) -> Html:
    """The overview of several recordings."""
    page = Html(theme)
    page.heading(
        tr("{n} recordings").format(n=len(value)),
        1,
        type_badge(theme, "RecordingSet"),
    )
    rows = []
    for r in value.recordings:
        t = r.column("t") if r.data.num_rows else np.zeros(0)
        rows.append(
            [
                r.label or "—",
                tr(ROLE_WORDS.get(r.role, r.role)),
                duration(float(t[-1] - t[0])) if len(t) else "—",
                f"{r.data.num_rows:,}".replace(",", " "),
                tr("confirmed") if r.meta.get("reviewed") else tr("not confirmed"),
            ]
        )
    page.table(
        [tr("Recording"), tr("Role"), tr("Length"), tr("Samples"), tr("Sheet")],
        rows,
        right=(2, 3),
    )
    page.para(
        tr("Choose a recording above the Table and Plot tabs to see its samples."),
        "muted small",
    )
    return page


def scalar_page(theme: Theme, value: Scalar) -> Html:
    """A number, large, with its unit and uncertainty."""
    page = Html(theme)
    shown_number = "—" if value.value is None else number(float(value.value), 4)
    big = (
        f'<span class="big">{esc(shown_number)}</span> '
        f'<span class="muted">{esc(value.unit)}</span>'
    )
    if value.uncertainty is not None:
        big += f' <span class="muted">± {esc(number(float(value.uncertainty)))}</span>'
    page.raw(f"<p>{big}</p>")
    if value.note:
        page.para(value.note, "muted")
    return page


VERDICT_KINDS = {
    "not applicable": "muted",
    "inconclusive": "caution",
    "not concluded": "caution",
}


def verdict_page(theme: Theme, value: Verdict) -> Html:
    """A test's outcome, its numbers and its cautions."""
    page = Html(theme)
    kind = VERDICT_KINDS.get(value.outcome, "info")
    # the answer in a sentence, the short answer and the test beside it
    if value.meaning:
        page.callout(kind, value.meaning, f"{value.outcome} · {value.test}")
    else:
        page.callout(kind, f"{value.test}: {value.outcome}")
    rows = []
    if value.statistic is not None:
        rows.append((tr("Statistic"), number(float(value.statistic), 4)))
    if value.p is not None:
        rows.append(
            (
                tr("p"),
                f"{value.p:.4g}"
                + (f" ({value.correction})" if value.correction else ""),
            )
        )
    rows.append(
        (
            tr("Power"),
            tr("checked: the test could have found it")
            if value.power_checked
            else tr("not checked"),
        )
    )
    page.facts(rows)
    if value.caveats:
        page.heading(tr("Cautions"), 3)
        page.raw(
            "<ul>" + "".join(f"<li>{esc(c)}</li>" for c in value.caveats) + "</ul>"
        )
    return page


def section_page(theme: Theme, value: ReportSection, base: Path | None) -> Html:
    """A node's report section, as it will read in the report."""
    page = Html(theme)
    meta = value.meta or {}
    title = render(meta["title"]) if meta.get("title") else value.title
    note = ""
    if meta.get("subject"):
        note = esc(tr("About {subject}").format(subject=meta["subject"]))
    page.heading(title, 1, note)
    paragraphs = meta.get("paragraphs")
    if paragraphs:
        for message in paragraphs:
            page.para(render(message))
    elif value.text:
        page.para(esc(value.text).replace("\n", "<br>"), escape=False)
    verdict = meta.get("verdict")
    if verdict:
        outcome = render(verdict.get("outcome", ""))
        question = render(verdict.get("question", ""))
        p = f"p = {verdict['p']:.3g}" if verdict.get("p") is not None else ""
        meaning = verdict.get("meaning", "")
        page.callout(
            VERDICT_KINDS.get(outcome, "info"),
            meaning or f"{question}: {outcome}",
            " · ".join(x for x in ((outcome, question, p) if meaning else (p,)) if x),
        )
    caveats = meta.get("caveats") or []
    if caveats:
        page.raw(
            "<ul>" + "".join(f"<li>{esc(render(c))}</li>" for c in caveats) + "</ul>"
        )
    numbers = meta.get("numbers")
    if numbers:
        page.heading(tr("Numbers"), 3)
        page.table(
            [tr("What"), tr("Value"), ""],
            [
                [
                    render(n["label"]),
                    render(n["value"]),
                    tr("key") if n.get("key") else "",
                ]
                for n in numbers
            ],
        )
    elif value.key_numbers:
        page.heading(tr("Key numbers"), 3)
        page.table([tr("What"), tr("Value")], [list(k) for k in value.key_numbers])
    for code, text in meta.get("warnings", []):
        page.callout("caution", str(code), str(text))
    for figure in value.figures:
        path = (
            figure.path
            if figure.path.is_absolute() or base is None
            else base / figure.path
        )
        page.figure(path, figure.title)
    skip = meta.get("skip_reason")
    if skip:
        page.callout("info", str(skip))
    node = meta.get("node") or {}
    params = meta.get("params") or {}
    if node or params:
        page.heading(tr("Node and parameters"), 4)
        page.facts(
            [
                (
                    tr("Node"),
                    f"{node.get('name', '')} · {node.get('id', '')} "
                    f"{node.get('version', '')}",
                )
            ]
            + [(k, shown(v)) for k, v in params.items()]
        )
    return page


def figure_page(theme: Theme, value: Figure) -> Html:
    """A figure, as wide as the view; a click opens the original."""
    page = Html(theme)
    if value.title:
        page.heading(value.title, 2)
    page.figure(value.path)
    rows = [(tr("File"), value.path.name)]
    if value.width_in and value.height_in:
        rows.append(
            (
                tr("Size"),
                f"{value.width_in:g} \u00d7 {value.height_in:g} in"
                + (f" at {value.dpi} dpi" if value.dpi else ""),
            )
        )
    if value.alternates:
        rows.append((tr("Also as"), ", ".join(p.name for p in value.alternates)))
    page.facts(rows)
    page.para(tr("Click the figure to open it at full size."), "muted small")
    return page


def data_page(theme: Theme, value: Data) -> Html:
    """Structured data: its simple entries as facts, the rest as written."""
    page = Html(theme)
    page.heading(value.type, 2, badge(theme, "Data", "info"))
    content: Any = value.content
    if isinstance(content, dict):
        simple = [
            (str(k), meta_value(str(k), v))
            for k, v in content.items()
            if not isinstance(v, dict | list)
        ]
        page.facts(simple)
        nested = {k: v for k, v in content.items() if isinstance(v, dict | list)}
        if nested:
            page.heading(tr("Further details"), 3)
            page.code(json.dumps(nested, indent=2, ensure_ascii=False)[:200_000])
    else:
        page.code(json.dumps(content, indent=2, ensure_ascii=False)[:200_000])
    return page


def problem_page(theme: Theme, title: str, why: str) -> Html:
    """A box saying something cannot be shown, and why."""
    return Html(theme).callout("problem", title, why)


def report_page(theme: Theme, value: Report) -> tuple[str, Path]:
    """A report's Markdown and the folder its figures are in."""
    main = value.folder / value.main
    return main.read_text(encoding="utf-8", errors="replace"), value.folder


# ---------------------------------------------------------------- nodes --


def _named(title: str, name: str) -> str:
    """A name people read, with the name in the code under it."""
    return f"<b>{esc(title)}</b><br><span class='mono faint'>{esc(name)}</span>"


def type_badge(theme: Theme, type_name: str) -> str:
    """A pin type in the colour its pins have on the canvas."""
    if type_name == passive.ANY:
        return badge(theme, tr("any type"), "muted")
    colour = QColor(style(type_name, theme).colour)
    ground = QColor(theme.surface)
    k = 0.16 if not theme.dark else 0.22
    tint = QColor(
        round(ground.red() + (colour.red() - ground.red()) * k),
        round(ground.green() + (colour.green() - ground.green()) * k),
        round(ground.blue() + (colour.blue() - ground.blue()) * k),
    )
    title = esc(type_title(type_name)).replace(" ", "&nbsp;")  # never on two lines
    return (
        f'<span style="background-color:{tint.name()}; color:{colour.name()}; '
        f'font-weight:600;">&nbsp;{title}&nbsp;</span>'
    )


def _pins(theme: Theme, pins: dict[str, Pin], output: bool) -> list[list[str]]:
    rows = []
    for name, pin in pins.items():
        notes = []
        if pin.optional:
            notes.append(tr("optional"))
        if pin.multiple:
            notes.append(tr("takes several links"))
        if getattr(pin, "tolerant", False):
            notes.append(tr("runs without the ones that fail"))
        if pin.roles:
            notes.append(tr("roles: ") + ", ".join(pin.roles))
        rows.append(
            [
                _named(pin.label or name, name),
                type_badge(theme, pin.type),
                esc(pin_description(pin, output))
                + (
                    f"<br><span class='faint'>{esc('; '.join(notes))}</span>"
                    if notes
                    else ""
                ),
            ]
        )
    return rows


def _default(param: Param) -> str:
    if param.required:
        return tr("required")
    if param.default is None:
        return "—"
    if isinstance(param.default, bool):
        return tr("on") if param.default else tr("off")
    return shown(param.default)


def _range(param: Param) -> str:
    if param.fills:
        # a preset: say what each choice sets
        return "; ".join(
            f"{choice}"
            + (
                " → "
                + ", ".join(f"{k} {shown(v)}" for k, v in param.fills[choice].items())
                if choice in param.fills
                else ""
            )
            for choice in param.choices
        )
    if param.choices:
        return ", ".join(str(c) for c in param.choices)
    if param.minimum is None and param.maximum is None:
        return ""
    low = "" if param.minimum is None else f"{param.minimum:g}"
    high = "" if param.maximum is None else f"{param.maximum:g}"
    return f"{low} … {high}"


SUMMARY_WORDS = {
    "does": "What it does",
    "when": "When to use it",
    "gives": "What you get",
}
"""The labels of a node's three plain lines."""

PIN_COLUMNS = (30, 20, 50)
"""Shares of the width, in percent, of the columns of a node's pins: name,
type, what it takes or gives. The parameters' first column has the same
width, so that the tables of a node's page line up."""


def node_page(theme: Theme, d: Declaration) -> Html:
    """A node's documentation, from its declaration and its docstring."""
    page = Html(theme)
    note = (
        f"{badge(theme, d.category, 'info')} &nbsp; "
        f"<span class='mono faint'>{esc(d.id)} · {esc(d.version)}</span>"
    )
    page.heading(d.name, 1, note)
    if d.summary:
        page.facts(
            [
                (tr(SUMMARY_WORDS[key]), d.summary[key])
                for key in SUMMARY_KEYS
                if key in d.summary
            ]
        )
    elif d.doc.strip():  # a node without the three lines: its text first
        page.markdown(d.doc.strip())
    page.heading(tr("Inputs"), 2)
    if d.inputs:
        page.table(
            [tr("Input"), tr("Type"), tr("What it takes")],
            _pins(theme, d.inputs, False),
            escape=False,
            widths=PIN_COLUMNS,
        )
    else:
        page.para(tr("None: this node starts a patch."), "muted")
    page.heading(tr("Outputs"), 2)
    if d.outputs:
        page.table(
            [tr("Output"), tr("Type"), tr("What it gives")],
            _pins(theme, d.outputs, True),
            widths=PIN_COLUMNS,
            escape=False,
        )
    else:
        page.para(tr("None."), "muted")
    if d.params:
        page.heading(tr("Parameters"), 2)
        rows = []
        for name, param in d.params.items():
            details = [
                f"{esc(tr('kind'))} <b>{esc(param.type)}</b>",
                f"{esc(tr('default'))} <b>{esc(_default(param))}</b>",
            ]
            limits = _range(param)
            if limits:
                details.append(f"{esc(tr('range'))} {esc(limits)}")
            if param.unit:
                details.append(esc(tr("in {u}").format(u=param.unit)))
            line = (
                (esc(param.description) + "<br>" if param.description else "")
                + "<span class='faint'>"
                + " · ".join(details)
                + "</span>"
            )
            if param.source:
                line += (
                    "<br><span class='faint small'>"
                    + esc(tr("its content enters the fingerprint"))
                    + "</span>"
                )
            rows.append([_named(param.label or name, name), line])
        page.table(
            [tr("Parameter"), tr("What it decides")],
            rows,
            escape=False,
            widths=(PIN_COLUMNS[0], 100 - PIN_COLUMNS[0]),
        )
    answers = [
        (pin, answer, meaning)
        for pin in d.outputs.values()
        for answer, meaning in pin.answers.items()
    ]
    if answers:
        page.heading(tr("Possible answers"), 2)
        page.table(
            [tr("Answer"), tr("What it means")],
            [[esc(a), esc(m)] for _, a, m in answers],
            escape=False,
            widths=(PIN_COLUMNS[0], 100 - PIN_COLUMNS[0]),
        )
    if d.guardrails:
        page.heading(tr("Guardrails"), 2)
        for rule_id in d.guardrails:
            rule = RULES.get(rule_id)
            if rule is None:
                continue
            kind = "problem" if rule.grade == "block" else "caution"
            page.callout(kind, f"{rule.title} · {rule.grade}", rule.why)
    if d.id in passive.DECLARATIONS:
        page.callout(
            "info",
            tr("Computes nothing"),
            tr(
                "It never runs and never enters a fingerprint: a patch with it "
                "computes exactly what the same patch computes without it."
            ),
        )
        return page
    facts = []
    if d.band is not None:
        facts.append((tr("Declared band"), shown(d.band)))
    facts.append((tr("Power check"), d.power_check or tr("not declared")))
    facts.append((tr("Example"), d.example or tr("not declared")))
    if d.requires:
        facts.append((tr("Needs"), ", ".join(d.requires)))
    facts.append((tr("Kit"), d.sdk))
    if d.path is not None:
        facts.append((tr("File"), str(d.path)))
    page.heading(tr("Checks and needs"), 2)
    page.facts(facts)
    if d.summary and d.doc.strip():
        page.heading(tr("Method"), 2)
        page.para(
            tr("How the node works, with its sources: for whoever wants the science."),
            "muted",
        )
        page.markdown(d.doc.strip())
    references_section(page, d)
    return page


ROLE_WORDS = {
    "method": "method",
    "adapted": "adapted",
    "background": "background",
}
"""How a citation's role is named on a node's page."""


def references_section(page: Html, d: Declaration) -> None:
    """The works a node rests on, each with its role and what it gives."""
    cited = citations_of(d)
    if not cited:
        return
    page.heading(tr("References"), 2)
    page.para(
        tr(
            "What the node rests on. Method: it computes what the work "
            "describes. Adapted: it follows the work, with the changes said. "
            "Background: evidence or reasons it builds on."
        ),
        "muted",
    )
    rows = []
    for citation, work in cited:
        if work is None:
            text = (
                f"<span class='mono'>{esc(citation.key)}</span> "
                f"<span class='faint'>{esc(tr('(not found in any bibliography)'))}"
                "</span>"
            )
        else:
            where = link(work)
            text = esc(formatted(work).removesuffix(where).strip())
            if where:
                text += f" <a href='{esc(where)}'>{esc(where)}</a>"
        if citation.note:
            text += f"<br><span class='faint'>{esc(citation.note)}</span>"
        rows.append([esc(tr(ROLE_WORDS.get(citation.role, citation.role))), text])
    page.table(
        [tr("Role"), tr("Work")],
        rows,
        escape=False,
        widths=(16, 84),
    )


# -------------------------------------------------------------- receipt --

STATE_KINDS = {
    "done": "good",
    "cached": "good",
    "warning": "caution",
    "failed": "problem",
    "blocked": "problem",
    "cancelled": "caution",
    "skipped": "muted",
}


def receipt_page(theme: Theme, outcome: Any, planned: Any, folder: Path | None) -> Html:
    """Where a node's latest result comes from, and what happened when it ran."""
    page = Html(theme)
    if outcome is None and planned is None:
        page.para(tr("Run the node to see where its result comes from."), "muted")
        return page
    if outcome is not None:
        state = outcome.state.value.lower()
        title = {
            "done": tr("Computed"),
            "cached": tr("Taken from the cache: nothing it depends on changed"),
            "warning": tr("Computed, with warnings"),
            "failed": tr("Failed"),
            "blocked": tr("Not run: something it needs failed"),
            "cancelled": tr("Stopped"),
        }.get(state, state.capitalize())
        body = (
            tr("in {t}").format(t=_seconds(outcome.seconds)) if outcome.seconds else ""
        )
        page.callout(STATE_KINDS.get(state, "info"), title, body)
        headline = getattr(outcome, "headline", "")
        if headline and state in ("done", "cached", "warning"):
            page.callout("good", tr("Result"), headline)
        if state in ("failed", "blocked") and outcome.error:
            _explain_failure(page, outcome)
        elif outcome.error:
            page.callout("caution", tr("What happened"), outcome.error)
        for code, text in outcome.warnings:
            page.callout("caution", str(code), str(text))
    if planned is not None:
        page.heading(tr("Parameters"), 3)
        declaration = planned.declaration
        rows = []
        for name, value in planned.params.items():
            param = declaration.params.get(name)
            label = param.label if param is not None and param.label else name
            default = param.default if param is not None else None
            changed = value != default
            text = esc(shown(value))
            if changed:
                text = (
                    f"<b>{text}</b> &nbsp;<span class='faint small'>"
                    f"{esc(tr('default'))} {esc(shown(default))}</span>"
                )
            rows.append([esc(label), text])
        if rows:
            page.table(
                [tr("Setting"), tr("Value")],
                rows,
                escape=False,
                widths=(PIN_COLUMNS[0], 100 - PIN_COLUMNS[0]),
            )
        else:
            page.para(tr("This node has no parameters."), "muted")
        sessions = getattr(planned, "sessions", {}) or {}
        overrides = getattr(planned, "overrides", {}) or {}
        facts = [
            (tr("Session ({p})").format(p=n), s)
            for n, (s, _t) in sorted(sessions.items())
        ]
        if planned.note:
            facts.append((tr("Note"), planned.note))
        page.facts(facts)
        for rule_id, reason in sorted(overrides.items()):
            page.callout(
                "caution", tr("Guardrail overridden: {r}").format(r=rule_id), reason
            )
    page.heading(tr("Where it comes from"), 3)
    facts = []
    if planned is not None:
        facts.append(
            (tr("Node"), f"{planned.declaration.id} · {planned.declaration.version}")
        )
        facts.append(
            (tr("Fingerprint"), f"<span class='mono'>{esc(planned.fingerprint)}</span>")
        )
    if outcome is not None and outcome.python:
        facts.append((tr("Python"), esc(outcome.python)))
    if folder is not None:
        facts.append((tr("Result in"), f"<span class='mono'>{esc(folder)}</span>"))
    page.facts([(a, b) for a, b in facts], escape=False)
    if outcome is not None and outcome.log:
        page.heading(tr("What the node wrote"), 3)
        page.para(tr("Its notes as it worked, step by step, in detail."), "muted")
        page.log(outcome.log[-200:])
    if outcome is not None and outcome.traceback:
        page.heading(tr("Technical details"), 3)
        page.para(
            tr(
                "Where the node stopped, in Python's words: useful to whoever "
                "maintains the node, not needed to use it."
            ),
            "muted",
        )
        page.link(DETAILS_LINK, tr("Show the technical details (and copy them)"))
    return page


DETAILS_LINK = "mycelia:details"
"""The receipt's link to the technical details of a failure."""


def _explain_failure(page: Html, outcome: Any) -> None:
    """What happened, why, and what to do; a fault of the node said as such."""
    why = getattr(outcome, "why", "")
    fix = getattr(outcome, "fix", "")
    if getattr(outcome, "fault", False):
        page.callout(
            "problem", tr("A fault in the node, not your error"), outcome.error
        )
    else:
        page.callout("problem", tr("What happened"), outcome.error)
    if why:
        page.callout("info", tr("Why"), why)
    if fix:
        page.callout("good", tr("What to do"), fix)


def _seconds(value: float) -> str:
    if value < 1:
        return f"{value * 1000:.0f} ms"
    if value < 60:
        return f"{value:.1f} s"
    return duration(value)


def types_page(theme: Theme, declarations: list[Declaration]) -> Html:
    """Every pin type: its look, what it holds, which nodes give and take it.

    The answer to "where do I get events from?" when a link is refused.
    """
    page = Html(theme)
    page.heading(tr("Pin types"), 1)
    page.para(
        tr(
            "A link joins an output to an input of the same type. Each type has "
            "its colour and its shape on the canvas; here is what it holds, and "
            "which nodes give it and take it. Routers and viewers take any type."
        ),
        "muted",
    )
    used = {
        pin.type
        for d in declarations
        for pin in (*d.inputs.values(), *d.outputs.values())
    }
    for name, info in TYPES.items():
        if name == passive.ANY or name not in used:
            continue
        givers = sorted({d.name for d in declarations if _has(d.outputs, name)})
        takers = sorted({d.name for d in declarations if _has(d.inputs, name)})
        shape = tr(SHAPE_WORDS[style(name, theme).shape])
        page.heading(
            info.title,
            2,
            f"{type_badge(theme, name)} &nbsp; "
            + (
                f"<span class='mono faint'>{esc(name)}</span> &nbsp; "
                if name != info.title
                else ""
            )
            + f"<span class='faint'>{esc(tr('pins: ') + shape)}</span>",
        )
        page.para(tr(info.description))
        page.table(
            [tr("Given by"), tr("Taken by")],
            [
                [
                    esc(", ".join(givers) or tr("none")),
                    esc(", ".join(takers) or tr("none")),
                ]
            ],
            escape=False,
            widths=(50, 50),
        )
    unused = [TYPES[n].title for n in TYPES if n not in used and n != passive.ANY]
    if unused:
        page.para(
            tr("Not used by any installed node yet: ") + ", ".join(unused) + ".",
            "muted",
        )
    return page


def _has(pins: dict[str, Pin], type_name: str) -> bool:
    return any(pin.type == type_name for pin in pins.values())


def about_page(theme: Theme) -> Html:
    """What MYCELIA is, its licence, and what it is built on.

    The notice the GPL asks of an interactive program: the copyright, that
    there is no warranty, and where to read the licence.
    """
    from mycelia import __version__, licence

    page = Html(theme)
    page.heading("MYCELIA", 1, f"<span class='faint'>{esc(__version__)}</span>")
    page.para(
        tr(
            "Post-hoc analysis of plant and fungal electrophysiology, with typed "
            "node patches; made to be checked, shared and done again."
        )
    )
    page.para(licence.COPYRIGHT, "muted")
    page.callout("info", tr("Free software"), licence.NOTICE)
    page.para(licence.WARRANTY, "muted")
    found = licence.licence_file()
    page.facts(
        [
            (
                tr("Licence"),
                f"<a href='{esc(licence.LICENCE_URL)}'>"
                f"{esc(licence.LICENCE_NAME)}</a>"
                + (
                    f" · <a href='{esc(found.as_uri())}'>"
                    f"{esc(tr('the copy installed with MYCELIA'))}</a>"
                    if found is not None
                    else ""
                ),
            ),
            (
                tr("Source code"),
                f"<a href='{esc(licence.SOURCE_URL)}'>{esc(licence.SOURCE_URL)}</a>",
            ),
            (
                tr("Website and manual"),
                f"<a href='{esc(licence.SITE_URL)}'>{esc(licence.SITE_URL)}</a>",
            ),
        ],
        escape=False,
    )
    page.heading(tr("Built on"), 2)
    page.para(
        tr(
            "MYCELIA stands on the work of others, all free software under "
            "licences compatible with the GPL."
        ),
        "muted",
    )
    page.table(
        [tr("Work"), tr("Version"), tr("Licence")],
        [
            [
                c.name + (f" ({c.note})" if c.note else ""),
                licence.version_of(c.distribution) or "—",
                c.licence,
            ]
            for c in licence.COMPONENTS
        ],
        widths=(50, 16, 34),
    )
    return page
