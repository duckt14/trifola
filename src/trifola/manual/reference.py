# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The manual's Reference, written from the program itself.

Every page under ``manual/reference/`` comes from here: the nodes (from
their declarations and docstrings, as the node pages of the interface), the
patch templates (from their ``template`` and frames), the pin types, the
guardrails, the command line (from its parser) and the bibliography (from
``references.json``, with the nodes that cite each work). None of it is typed
by hand, so it cannot disagree with the program; none of it is kept in git.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from trifola.cli import main as cli
from trifola.cli.commands import LIBRARY, bundled_patches
from trifola.engine import passive
from trifola.engine.registry import Registry
from trifola.engine.reports import shown
from trifola_sdk.declaration import (
    SUMMARY_KEYS,
    Declaration,
    Param,
    Pin,
    pin_description,
)
from trifola_sdk.guardrails import RULES
from trifola_sdk.references import BIBLIOGRAPHY, citations_of, formatted, link, short
from trifola_sdk.types import TYPES, type_title

FOLDER = "reference"
"""Where the Reference is written, inside the manual."""

SOURCE = "https://github.com/duckt14/trifola/blob/main/"
"""Where a node's file can be read."""

REPOSITORY = LIBRARY.parents[2]
"""The repository (or the installed tree) the library's paths are relative to."""

ISSUES = "https://github.com/duckt14/trifola/issues"

FOOTER = (
    "\n---\n\n<small>This page is written from the program each time the manual "
    f"is built. Something wrong or unclear? [Report a problem]({ISSUES}).</small>\n"
)
"""The end of every page of the Reference, in place of "Edit this page"."""

CSL_FILE = "trifola-references.json"
"""The bibliography offered for download, as CSL-JSON."""

CATEGORY_ORDER = (
    "Input",
    "Quality",
    "Events",
    "Rhythms",
    "Environment",
    "Time-frequency",
    "Noise",
    "Origin",
    "Activity",
    "Motifs",
    "States",
    "Statistics",
    "Figures",
    "Reports",
    "Patch",
)
"""Categories in the order of an analysis; any other comes after, by name."""

CATEGORY_WORDS = {
    "Input": "Where a patch starts: sessions, campaigns and the recordings in them.",
    "Quality": (
        "How much of a recording can be used: segments and gaps, quality block "
        "by block, stretches to keep or leave out."
    ),
    "Events": "Short events in the signal: pulses, slow events, their shapes.",
    "Rhythms": "Rhythms in the signal: their periods, their phase, how they change.",
    "Environment": (
        "The signal and its surroundings: responses to temperature, light and "
        "humidity, and what remains once they are accounted for."
    ),
    "Time-frequency": (
        "How the content of the signal changes across frequencies and time."
    ),
    "Noise": "The noise of the recording and of the instrument.",
    "Origin": (
        "Ruling out where a signal could come from: the instrument, the "
        "environment, a control that behaves the same."
    ),
    "Activity": "How active a recording is, in one number per window.",
    "Motifs": "Shapes and sequences that recur, beyond chance, and their catalogue.",
    "States": "States the activity passes through, and how it moves between them.",
    "Statistics": "Comparisons between recordings: rates and amplitudes.",
    "Figures": "Figures of signals, events, spectra and noise.",
    "Reports": "Reports that gather the results of a patch.",
    "Patch": "Nodes that organise a patch and compute nothing.",
}
"""One line per category, at the top of its page."""

PINS = (26, 18, 56)
"""Shares of a pin table, as on a node's page in the window: name, type, text."""
TWO = (26, 74)
"""Shares of the two-column tables of a node, lined up with its pins."""

SUMMARY_WORDS = {
    "does": "What it does",
    "when": "When to use it",
    "gives": "What you get",
}
GRADE_WORDS = {"block": "Stops the run", "warning": "Warns", "note": "Notes"}
ROLE_WORDS = {"method": "method", "adapted": "adapted", "background": "background"}


# ------------------------------------------------------------- helpers --


def slug(text: str) -> str:
    """A name fit for a file or an anchor: ``Time-frequency`` → ``time-frequency``."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def node_anchor(node_id: str) -> str:
    """Where a node's section starts: ``node-trifola-states-recurrence``."""
    return "node-" + slug(node_id)


def rule_anchor(rule_id: str) -> str:
    """Where a guardrail's section starts."""
    return "rule-" + slug(rule_id)


def type_anchor(type_name: str) -> str:
    """Where a pin type's section starts."""
    return "type-" + slug(type_name)


def cell(text: str) -> str:
    """Text fit for a cell of a Markdown table."""
    return " ".join(str(text).split()).replace("|", "\\|")


def table(
    header: list[str], rows: Iterable[list[str]], widths: tuple[int, ...] = ()
) -> str:
    """A pipe table; ``widths`` are the columns' shares, in percent.

    Pandoc reads the shares from the lengths of the dashes under the header
    when a row is longer than a line, which is always the case here.
    """
    dashes = widths or (10,) * len(header)
    lines = [
        "| " + " | ".join(header) + " |",
        "|" + "|".join("-" * w for w in dashes) + "|",
    ]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def front(title: str, *, subtitle: str = "", toc_depth: int = 3) -> str:
    """A page's front matter, marked as written by the program."""
    lines = ["---", f"title: {json.dumps(title, ensure_ascii=False)}"]
    if subtitle:
        lines.append(f"subtitle: {json.dumps(subtitle, ensure_ascii=False)}")
    # depth 3 and only the first level open: with depth 2, Quarto 1.11 folds
    # the whole table of contents away
    lines += [f"toc-depth: {toc_depth}", "toc-expand: 1"]
    # a page written by the program has no source to edit (see FOOTER)
    lines += ["repo-actions: false", "---", ""]
    lines.insert(1, "# Written by `python -m trifola.manual`: do not edit.")
    return "\n".join(lines)


def demoted(markdown: str, below: int) -> str:
    """A docstring's own headings pushed below the page's (``below`` = level)."""
    return re.sub(
        r"^(#{1,6})(?=\s)",
        lambda m: "#" * min(6, len(m.group(1)) + below),
        markdown,
        flags=re.MULTILINE,
    )


def source_link(d: Declaration) -> str:
    """Where a node's file can be read on GitHub."""
    if d.path is None:
        return SOURCE + "src/trifola/engine/passive.py"
    try:
        return SOURCE + Path(d.path).resolve().relative_to(REPOSITORY).as_posix()
    except ValueError:
        return SOURCE + "src/trifola/library/" + Path(d.path).name


# --------------------------------------------------------------- model --


@dataclass(frozen=True)
class Library:
    """What the Reference describes, read once."""

    nodes: list[Declaration]
    """The latest version of every node, passive ones included."""
    pages: dict[str, str]
    """Node id → the page (``nodes/03-events.qmd``) that describes it."""
    works: list[dict[str, Any]]
    templates: list[tuple[str, dict[str, Any]]]


def _category_key(category: str) -> tuple[int, str]:
    if category in CATEGORY_ORDER:
        return (CATEGORY_ORDER.index(category), "")
    return (len(CATEGORY_ORDER), category)


def categories(nodes: Iterable[Declaration]) -> list[str]:
    """The categories present, in the order of an analysis."""
    return sorted({d.category for d in nodes}, key=_category_key)


def category_page(category: str, all_categories: list[str]) -> str:
    """The page of a category, numbered so that the sidebar keeps the order."""
    number = all_categories.index(category) + 1
    return f"nodes/{number:02d}-{slug(category)}.qmd"


def read_library() -> Library:
    """The library as installed: latest nodes, works, templates."""
    registry = Registry([LIBRARY])
    latest = [
        max(
            versions.values(), key=lambda d: tuple(int(p) for p in d.version.split("."))
        )
        for versions in registry.nodes.values()
    ]
    nodes = sorted(
        [*latest, *passive.DECLARATIONS.values()],
        key=lambda d: (_category_key(d.category), d.name.lower()),
    )
    found = categories(nodes)
    pages = {d.id: category_page(d.category, found) for d in nodes}
    works = json.loads((LIBRARY / BIBLIOGRAPHY).read_text(encoding="utf-8"))
    templates = []
    for name, path in bundled_patches().items():
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(data.get("view", {}).get("template"), dict):
            templates.append((name, data))
    templates.sort(key=lambda t: (t[1]["view"]["template"].get("order", 99), t[0]))
    return Library(nodes, pages, works, templates)


def node_link(
    library: Library, node_id: str, here: str, text: str | None = None
) -> str:
    """A link to a node's section, from the page ``here``."""
    target = library.pages.get(node_id)
    name = text or next((d.name for d in library.nodes if d.id == node_id), node_id)
    if target is None:
        return f"`{node_id}`"
    rel = os.path.relpath(target, Path(here).parent).replace(".qmd", ".html")
    if rel == Path(here).name.replace(".qmd", ".html"):
        rel = ""
    return f"[{name}]({rel}#{node_anchor(node_id)})"


def ref_link(here: str, page: str, anchor: str, text: str) -> str:
    """A link to a place of another page of the Reference, from ``here``."""
    rel = os.path.relpath(page, Path(here).parent).replace(".qmd", ".html")
    return f"[{text}]({rel}#{anchor})"


# --------------------------------------------------------------- nodes --


def _pin_rows(pins: dict[str, Pin], output: bool, here: str) -> list[list[str]]:
    rows = []
    for name, pin in pins.items():
        notes = []
        if pin.optional:
            notes.append("optional")
        if pin.multiple:
            notes.append("takes several links")
        if pin.tolerant:
            notes.append("runs without the ones that fail")
        if pin.roles:
            notes.append("roles: " + ", ".join(pin.roles))
        what = pin_description(pin, output)
        if notes:
            what += f" *({'; '.join(notes)})*"
        kind = (
            "any type"
            if pin.type == passive.ANY
            else ref_link(
                here, "types.qmd", type_anchor(pin.type), type_title(pin.type)
            )
            + "{.nowrap}"
        )
        rows.append([f"**{cell(pin.label or name)}**<br>`{name}`", kind, cell(what)])
    return rows


def _default(param: Param) -> str:
    if param.required:
        return "required"
    if param.default is None:
        return "—"
    return shown(param.default)


def _range(param: Param) -> str:
    if param.fills:
        return "; ".join(
            str(choice)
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


def _param_rows(params: dict[str, Param]) -> list[list[str]]:
    rows = []
    for name, param in params.items():
        details = [f"kind {param.type}", f"default **{cell(_default(param))}**"]
        limits = _range(param)
        if limits:
            details.append(f"range {limits}")
        if param.unit:
            details.append(f"in {param.unit}")
        if param.source:
            details.append("its content enters the fingerprint")
        text = (cell(param.description) + "<br>" if param.description else "") + (
            "<small>" + cell(" · ".join(details)) + "</small>"
        )
        rows.append([f"**{cell(param.label or name)}**<br>`{name}`", text])
    return rows


def _declared(function: str | None) -> str:
    """A function the node's file declares for a check, or that it has none."""
    return f"`{function}()`, in the node's file" if function else "not declared"


def node_section(library: Library, d: Declaration, here: str) -> str:
    """A node's section: what its page in the window says, in Markdown."""
    out = [f"## {d.name} {{#{node_anchor(d.id)} .node}}", ""]
    out += [
        "::: {.meta}",
        f"`{d.id}` · version {d.version} · [source]({source_link(d)})",
        ":::",
        "",
    ]
    if d.summary:
        out.append("::: {.summary}")
        for key in SUMMARY_KEYS:
            if key in d.summary:
                out += [f"**{SUMMARY_WORDS[key]}.** {d.summary[key]}", ""]
        out += [":::", ""]
    elif d.doc.strip():
        out += [demoted(d.doc.strip(), 2), ""]
    out += ["### Inputs", ""]
    if d.inputs:
        out.append(
            table(
                ["Input", "Type", "What it takes"],
                _pin_rows(d.inputs, False, here),
                PINS,
            )
        )
    else:
        out.append("None: this node starts a patch.")
    out += ["", "### Outputs", ""]
    if d.outputs:
        out.append(
            table(
                ["Output", "Type", "What it gives"],
                _pin_rows(d.outputs, True, here),
                PINS,
            )
        )
    else:
        out.append("None.")
    out.append("")
    if d.params:
        out += [
            "### Parameters",
            "",
            table(["Parameter", "What it decides"], _param_rows(d.params), TWO),
            "",
        ]
    answers = [(a, m) for pin in d.outputs.values() for a, m in pin.answers.items()]
    if answers:
        out += [
            "### Possible answers",
            "",
            table(
                ["Answer", "What it means"],
                [[f"`{a}`", cell(m)] for a, m in answers],
                TWO,
            ),
            "",
        ]
    rules = [RULES[r] for r in d.guardrails if r in RULES]
    if rules:
        out += ["### Guardrails", ""]
        out += [
            f"- {ref_link(here, 'guardrails.qmd', rule_anchor(r.id), r.title)} "
            f"*({GRADE_WORDS.get(r.grade, r.grade).lower()})*"
            for r in rules
        ]
        out.append("")
    if d.id in passive.DECLARATIONS:
        out += [
            "::: {.callout-note}",
            "## Computes nothing",
            "It never runs and never enters a fingerprint: a patch with it computes "
            "exactly what the same patch computes without it.",
            ":::",
            "",
        ]
        return "\n".join(out)
    facts = []
    if d.band is not None:
        facts.append(["Declared band", cell(shown(d.band))])
    facts.append(["Power check", _declared(d.power_check)])
    facts.append(["Example", _declared(d.example)])
    if d.requires:
        facts.append(["Needs", cell(", ".join(d.requires))])
    facts.append(["Kit", f"`{d.sdk}`"])
    out += ["### Checks and needs", "", table(["", ""], facts, TWO), ""]
    if d.summary and d.doc.strip():
        out += [
            "### Method",
            "",
            "*How the node works, with its sources: for whoever wants the science.*",
            "",
            "::: {.method}",
            demoted(d.doc.strip(), 3),
            ":::",
            "",
        ]
    cited = citations_of(d)
    if cited:
        rows = []
        for citation, work in cited:
            if work is None:
                text = f"`{citation.key}` *(not found in any bibliography)*"
            else:
                text = ref_link(
                    here,
                    "bibliography.qmd",
                    "work-" + slug(citation.key),
                    short_name(work),
                )
                text += " · " + cell(formatted(work).removesuffix(link(work)).strip())
            if citation.note:
                text += f"<br><small>{cell(citation.note)}</small>"
            rows.append([ROLE_WORDS.get(citation.role, citation.role), text])
        out += [
            "### References",
            "",
            "*Method: it computes what the work describes. Adapted: it follows the "
            "work, with the changes said. Background: evidence or reasons it "
            "builds on.*",
            "",
            table(["Role", "Work"], rows, (14, 86)),
            "",
        ]
    return "\n".join(out)


def short_name(work: dict[str, Any]) -> str:
    """How a work is named in a node's list: "Benjamini & Hochberg (1995)"."""
    return short(work)


def category_text(library: Library, category: str) -> str:
    """The page of one category: a table of its nodes, then each node."""
    here = library.pages[next(d.id for d in library.nodes if d.category == category)]
    members = [d for d in library.nodes if d.category == category]
    out = [
        front(category, subtitle=CATEGORY_WORDS.get(category, "")),
        table(
            ["Node", "What it does"],
            [
                [node_link(library, d.id, here), cell(d.summary.get("does", ""))]
                for d in members
            ],
        ),
        "",
    ]
    for d in members:
        out += [node_section(library, d, here), ""]
    return "\n".join(out)


# ----------------------------------------------------------- templates --


def templates_text(library: Library) -> str:
    """The page of the patch templates."""
    here = "templates.qmd"
    out = [
        front(
            "Patch templates",
            subtitle="Ready-made patches: open one, choose your recordings, run it.",
        ),
        "Each template answers one question. In the window, the **Patch** section's "
        "**From a template…** button opens them all; from the terminal, "
        "`trifola run NAME --project FOLDER` "
        "runs it as it is. The frames on its canvas say what each part does.",
        "",
        table(
            ["Template", "The question it answers"],
            [
                [
                    f"[{cell(t['view']['template']['title'])}](#template-{slug(name)})",
                    cell(t["view"]["template"].get("question", "")),
                ]
                for name, t in library.templates
            ],
        ),
        "",
    ]
    for name, data in library.templates:
        meta = data["view"]["template"]
        out += [f"## {meta['title']} {{#template-{slug(name)} .template}}", ""]
        if meta.get("question"):
            out += ["::: {.question}", meta["question"], ":::", ""]
        theme = f" · {meta['theme']}" if meta.get("theme") else ""
        out += ["::: {.meta}", f"`{name}`{theme}", ":::", ""]
        if meta.get("gives") or meta.get("needs"):
            out.append("::: {.summary}")
            if meta.get("gives"):
                out += [f"**What you get.** {meta['gives']}", ""]
            if meta.get("needs"):
                out += ["**What it needs.** " + ", ".join(meta["needs"]) + ".", ""]
            out += [":::", ""]
        frames = [f for f in data["view"].get("frames", []) if f.get("title")]
        if frames:
            out += ["### Its steps", "", "::: {.steps}"]
            for frame in frames:
                title = cell(frame["title"])
                text = " ".join(str(frame.get("text", "")).split())
                out += [f"- **{title}**  ", f"  {text}" if text else ""]
            out += [":::", ""]
        used = []
        for node in data.get("nodes", []):
            if node["node"] not in used:
                used.append(node["node"])
        out += [
            "### Its nodes",
            "",
            ", ".join(node_link(library, node_id, here) for node_id in used) + ".",
            "",
        ]
    return "\n".join(out)


# --------------------------------------------------------------- types --


def types_text(library: Library) -> str:
    """The page of the pin types, with the nodes that give and take each."""
    here = "types.qmd"
    makers: dict[str, list[str]] = defaultdict(list)
    takers: dict[str, list[str]] = defaultdict(list)
    for d in library.nodes:
        for pin in d.outputs.values():
            if d.id not in makers[pin.type]:
                makers[pin.type].append(d.id)
        for pin in d.inputs.values():
            if d.id not in takers[pin.type]:
                takers[pin.type].append(d.id)
    out = [
        front("Pin types", subtitle="What travels along a link between two nodes."),
        "Every pin has a type, and a link joins only pins of the same type: that is "
        "how the editor stops a figure going where a recording is expected. On the "
        "canvas each type has its own colour.",
        "",
    ]
    for name, info in TYPES.items():
        out += [
            f"## {info.title} {{#{type_anchor(name)} .ptype}}",
            "",
            "::: {.meta}",
            f"`{name}`",
            ":::",
            "",
            info.description,
            "",
        ]
        if makers.get(name):
            out.append(
                "**Given by:** "
                + ", ".join(node_link(library, n, here) for n in makers[name])
                + "."
            )
            out.append("")
        if takers.get(name):
            out.append(
                "**Taken by:** "
                + ", ".join(node_link(library, n, here) for n in takers[name])
                + "."
            )
            out.append("")
    return "\n".join(out)


# ---------------------------------------------------------- guardrails --


def guardrails_text(library: Library) -> str:
    """The page of the guardrails, with the nodes that check each."""
    here = "guardrails.qmd"
    checked: dict[str, list[str]] = defaultdict(list)
    for d in library.nodes:
        for rule_id in d.guardrails:
            checked[rule_id].append(d.id)
    counts = {
        grade: sum(1 for r in RULES.values() if r.grade == grade)
        for grade in GRADE_WORDS
    }
    out = [
        front("Guardrails", subtitle="Rules of method that TRIFOLA applies by itself."),
        "Each rule comes from a mistake already made in this research. It has a grade:",
        "",
        f"- **Stops the run** ({counts['block']} rules): the node refuses to go "
        "on, and says why;",
        f"- **Warns** ({counts['warning']} rules): the node goes on, marked, "
        "and the warning reaches the report;",
        f"- **Notes** ({counts['note']} rule{'s' if counts['note'] != 1 else ''}): "
        "a line is added to the node's log and to the report.",
        "",
        "A rule that stops the run can be overridden by someone who knows what they "
        "are doing, node by node, with a reason in writing: the reason is kept in the "
        "patch, enters the result's fingerprint, and is printed in the receipt and the "
        "report. A guardrail is never silent, and never silently skipped.",
        "",
        table(
            ["Rule", "Grade"],
            [
                [
                    f"[{cell(r.title)}](#{rule_anchor(r.id)})",
                    f"[{GRADE_WORDS.get(r.grade, r.grade)}]{{.grade .grade-{r.grade}}}",
                ]
                for r in RULES.values()
            ],
        ),
        "",
    ]
    for rule in RULES.values():
        out += [f"## {rule.title} {{#{rule_anchor(rule.id)} .rule}}", ""]
        out += [
            "::: {.meta}",
            f"[{GRADE_WORDS.get(rule.grade, rule.grade)}]{{.grade .grade-{rule.grade}}}"
            f" · `{rule.id}`",
            ":::",
            "",
            rule.why,
            "",
        ]
        nodes = checked.get(rule.id, [])
        if nodes:
            out += [
                "**Checked by:** "
                + ", ".join(node_link(library, n, here) for n in nodes)
                + ".",
                "",
            ]
        else:
            out += ["*Checked by the engine for every run, not by a single node.*", ""]
    return "\n".join(out)


# ---------------------------------------------------------- the command --


def _subcommands(
    parser: argparse.ArgumentParser,
) -> list[tuple[str, str, argparse.ArgumentParser]]:
    found = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            helps = {c.dest: c.help or "" for c in action._choices_actions}
            for name, sub in action.choices.items():
                found.append((name, helps.get(name, ""), sub))
    return found


def as_code(text: str) -> str:
    """Options named in a text set as code, so that ``--project`` keeps its dashes.

    Left as plain text, Pandoc's typography would turn ``--`` into a dash.
    """
    return re.sub(r"(?<![\w`-])(--?[a-z][\w-]*)", r"`\1`", text)


def _argument_rows(parser: argparse.ArgumentParser) -> list[list[str]]:
    rows = []
    for action in parser._actions:
        if isinstance(action, argparse._HelpAction | argparse._SubParsersAction):
            continue
        if action.option_strings:
            name = ", ".join(f"`{o}`" for o in action.option_strings)
            if action.nargs != 0:
                name += f" `{action.metavar or action.dest.upper()}`"
        else:
            name = f"`{action.metavar or action.dest}`"
        text = as_code(
            cell(str(action.help or "").replace("%(default)s", str(action.default)))
        )
        extra = []
        if action.choices and not isinstance(action.choices, dict):
            extra.append("one of " + ", ".join(f"`{c}`" for c in action.choices))
        if action.required and action.option_strings:
            extra.append("required")
        if extra:
            text += f" <small>({'; '.join(extra)})</small>"
        rows.append([name, text])
    return rows


def command_line_text() -> str:
    """The page of the command line, from its parser."""
    old = os.environ.get("COLUMNS")
    os.environ["COLUMNS"] = (
        "88"  # usage lines as wide as the page, wherever it is built
    )
    try:
        root = cli._build_parser()
        out = [
            front("Command line", subtitle="Everything the `trifola` command does."),
            "The `trifola` command does from the terminal what the window does, and "
            "gives the same results with the same receipts. Every command also "
            "explains "
            "itself: `trifola COMMAND --help`.",
            "",
            "```{.terminal}",
            root.format_usage().strip(),
            "```",
            "",
            table(["Option", "What it does"], _argument_rows(root), (34, 66)),
            "",
        ]

        def walk(parser: argparse.ArgumentParser, path: list[str], level: int) -> None:
            for name, help_text, sub in _subcommands(parser):
                full = " ".join([*path, name])
                out.extend(
                    [f"{'#' * level} `{full}` {{#cmd-{slug(full)} .command}}", ""]
                )
                if help_text:
                    out.extend([as_code(help_text), ""])
                if sub.description and sub.description != help_text:
                    out.extend([as_code(" ".join(sub.description.split())), ""])
                children = _subcommands(sub)
                usage = sub.format_usage().strip().removeprefix("usage: ")
                out.extend(["```{.terminal}", usage, "```", ""])
                rows = _argument_rows(sub)
                if rows:
                    out.extend(
                        [table(["Argument", "What it gives"], rows, (34, 66)), ""]
                    )
                if children:
                    walk(sub, [*path, name], min(level + 1, 4))

        walk(root, ["trifola"], 2)
        out += [
            "## What the command answers {#cmd-exit .command}",
            "",
            "Every command ends with a number the shell can test (`$?`):",
            "",
            table(
                ["Number", "Meaning"],
                [
                    [str(cli.EXIT_OK), "done"],
                    [
                        str(cli.EXIT_CHECKS_FAILED),
                        "the session was read, but at least one check failed",
                    ],
                    [
                        str(cli.EXIT_REFUSED),
                        "the session, the project or the patch could not be read "
                        "at all",
                    ],
                    [str(cli.EXIT_CANCELLED), "stopped with Ctrl-C"],
                ],
            ),
            "",
        ]
        return "\n".join(out)
    finally:
        if old is None:
            os.environ.pop("COLUMNS", None)
        else:
            os.environ["COLUMNS"] = old


# -------------------------------------------------------- bibliography --


def bibliography_text(library: Library) -> str:
    """The page of the bibliography, with the nodes that cite each work."""
    here = "bibliography.qmd"
    cited: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for d in library.nodes:
        for citation, _work in citations_of(d):
            cited[citation.key].append((d.id, citation.role))
    works = sorted(library.works, key=lambda w: (formatted(w).lower(), w["id"]))
    out = [
        front("Bibliography", subtitle="The published works TRIFOLA's nodes rest on."),
        f"The nodes cite {len(works)} works, each where it is used, with the role it "
        "plays: **method** (the node computes what the work describes), **adapted** "
        "(it follows the work, with the changes said) or **background** (evidence "
        "or reasons it builds on). Each node's page lists its own.",
        "",
        f"[Download the bibliography as CSL-JSON]({CSL_FILE})"
        f'{{download="{CSL_FILE}"}}, '
        "for Zotero, Pandoc or Quarto. From the terminal: "
        "`trifola node references --csl`.",
        "",
    ]
    for work in works:
        where = link(work)
        text = formatted(work).removesuffix(where).strip()
        out += [
            f"::: {{#work-{slug(work['id'])} .work}}",
            text + (f" <{where}>" if where else ""),
        ]
        users = cited.get(work["id"], [])
        if users:
            out += [
                "",
                "<small>Cited by "
                + ", ".join(
                    node_link(library, node_id, here)
                    + ("" if role == "method" else f" ({role})")
                    for node_id, role in users
                )
                + "</small>",
            ]
        out += [":::", ""]
    return "\n".join(out)


# --------------------------------------------------------------- index --


def index_text(library: Library) -> str:
    """The first page of the Reference."""
    found = categories(library.nodes)
    rows = []
    for category in found:
        members = [d for d in library.nodes if d.category == category]
        page = category_page(category, found).replace(".qmd", ".html")
        rows.append(
            [
                f"[{category}]({page})",
                str(len(members)),
                cell(CATEGORY_WORDS.get(category, "")),
            ]
        )
    return "\n".join(
        [
            front(
                "Reference",
                subtitle="Written from the program itself, so it always matches it.",
            ),
            "These pages are not written by hand: they are generated from TRIFOLA "
            "every time the manual is built. A node's page here says exactly what "
            "its page in the window says.",
            "",
            "- [Patch templates](templates.qmd): ready-made patches, and the "
            "question each answers.",
            "- [Pin types](types.qmd): what travels along the links.",
            "- [Guardrails](guardrails.qmd): the rules TRIFOLA applies by itself.",
            "- [Command line](command-line.qmd): every command and option.",
            "- [Bibliography](bibliography.qmd): the published works the nodes "
            "rest on.",
            "",
            "## Nodes by category",
            "",
            table(["Category", "Nodes", "What they are for"], rows),
            "",
        ]
    )


# --------------------------------------------------------------- write --


def pages(library: Library | None = None) -> dict[str, str]:
    """Every page of the Reference, by its path inside ``reference/``."""
    library = library or read_library()
    found = categories(library.nodes)
    written = {
        "index.qmd": index_text(library),
        "templates.qmd": templates_text(library),
        "types.qmd": types_text(library),
        "guardrails.qmd": guardrails_text(library),
        "command-line.qmd": command_line_text(),
        "bibliography.qmd": bibliography_text(library),
    }
    for category in found:
        written[category_page(category, found)] = category_text(library, category)
    return written


NODE_PAGES = "nodes.json"
"""Where each node's section is, for the program's manual window (its ``?``)."""


def node_pages(library: Library | None = None) -> dict[str, str]:
    """For each node id, its section: ``nodes/03-events.html#node-…``."""
    library = library or read_library()
    found = categories(library.nodes)
    return {
        d.id: category_page(d.category, found).replace(".qmd", ".html")
        + "#"
        + node_anchor(d.id)
        for d in sorted(library.nodes, key=lambda d: d.id)
    }


def write(manual: Path, write_text: Any) -> list[Path]:
    """Write the Reference into ``manual/reference``; remove pages no longer made."""
    folder = manual / FOLDER
    library = read_library()
    made = pages(library)
    changed: list[Path] = []
    where = folder / NODE_PAGES
    folder.mkdir(parents=True, exist_ok=True)
    if write_text(where, json.dumps(node_pages(library), indent=1) + "\n"):
        changed.append(where)
    for name, text in made.items():
        text = text.rstrip("\n") + "\n" + FOOTER
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if write_text(target, text):
            changed.append(target)
    csl = folder / CSL_FILE
    if write_text(csl, (LIBRARY / BIBLIOGRAPHY).read_text(encoding="utf-8")):
        changed.append(csl)
    for old in folder.rglob("*.qmd"):
        if old.relative_to(folder).as_posix() not in made:
            old.unlink()
            changed.append(old)
    return changed
