# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Report: the sections of the analysis and its figures, composed into a document.

The report adds no conclusion of its own (design, section 11): it reports
those of the nodes, with their caveats, and all of them. Its structure is
the one tested in the October analysis:

1. a header: what was analysed, when, with what;
2. **What is missing**: the nodes whose sections did not arrive because they
   failed, or could not run because something upstream failed. A report
   that stays silent about what is not in it reads as if everything were;
3. **Warnings**: every guardrail raised, and every guardrail overridden,
   with the reason written for it;
4. **Key numbers**: the numbers the nodes marked as key, as they computed
   them (nothing is recomputed here). When pulse counts found at different
   thresholds sit in the table, a box says they must not be compared;
5. the figures;
6. one part per section: what was done, the result, the verdict with its
   caveats, every number, and the node's parameters.

Written in British English, or in Italian. Every sentence of the nodes is
translated through the catalogue; a sentence the catalogue lacks stays in
English and the report says how many did.

The report is a folder: ``report.md`` and the figures beside it in
``figures/`` (PNG, with the SVG next to each).
"""

import re
import shutil
from datetime import datetime
from typing import Any

from trifola_sdk import Context, Figure, Report, ReportSection
from trifola_sdk import wording as plain
from trifola_sdk._version import __version__
from trifola_sdk.report import every_message, missing_translations, render, say

NODE = {
    "id": "trifola.reports.report",
    "name": "Report",
    "category": "Reports",
    "summary": {
        "does": (
            "Composes the sections of the analysis and its figures into a report."
        ),
        "when": "At the end of a patch.",
        "gives": "A report to read and export.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "sections": {
            "type": "ReportSection",
            "multiple": True,
            "optional": True,
            "tolerant": True,
            "label": "Sections",
            "description": (
                "The report sections of the nodes, as many as you like, "
                "in the order linked."
            ),
        },
        "figures": {
            "type": "Figure",
            "multiple": True,
            "optional": True,
            "tolerant": True,
            "label": "Figures",
            "description": "Figures to place in the report, as many as you like.",
        },
    },
    "outputs": {
        "report": {
            "type": "Report",
            "label": "Report",
            "description": "The report, to read in the preview and export.",
        }
    },
    "params": {
        "title": {
            "type": "str",
            "default": "Analysis report",
            "label": "Title",
            "description": "The title of the report.",
        },
        "language": {
            "type": "choice",
            "default": "en",
            "choices": ["en", "it"],
            "label": "Language",
            "description": "The language of the report: English or Italian.",
        },
    },
    "example": "example",
}


class Writer:
    """Lines of Markdown in one language."""

    def __init__(self, language: str) -> None:
        self.language = language
        self.lines: list[str] = []

    def t(self, message: Any) -> str:
        """A message, or a fixed text of the report, in the report's language."""
        return render(message, self.language)

    def add(self, *lines: str) -> None:
        """Lines, as they are."""
        self.lines.extend(lines)

    def text(self) -> str:
        """The document."""
        return "\n".join(self.lines).rstrip() + "\n"


def slug(text: str) -> str:
    """A file name from a title: lower case, words joined by underscores."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    return "_".join(words) or "figure"


def cell(text: str) -> str:
    """Text safe inside a Markdown table cell."""
    return text.replace("|", "\\|").replace("\n", " ")


def warnings_of(sections: list[ReportSection]) -> list[tuple[str, str, str]]:
    """(section title, code, text) of every warning the nodes raised."""
    found = []
    for section in sections:
        for code, text in section.meta.get("warnings", []):
            found.append((section.title, str(code), str(text)))
    return found


def different_thresholds(sections: list[ReportSection]) -> list[tuple[str, float]]:
    """Count sections whose thresholds differ: (subject, threshold) or empty."""
    counts = [
        (s.meta.get("subject", s.title), float(s.data["threshold_uv"]))
        for s in sections
        if s.data.get("counts") and s.data.get("threshold_uv") is not None
    ]
    values = [v for _, v in counts]
    if len(values) < 2 or max(values) <= min(values) * 1.01:
        return []
    return counts


def compose(
    sections: list[ReportSection],
    figures: list[tuple[str, str]],
    missing: list[dict[str, str]],
    params: dict[str, Any],
    when: datetime,
) -> tuple[str, list[str]]:
    """The Markdown, and the sentences left untranslated."""
    w = Writer(params["language"])
    t = w.t
    w.add(f"# {params['title']}", "")
    w.add(
        t(
            say(
                "Composed on {date} at {time} by TRIFOLA (kit {version}).",
                date=when.strftime("%Y-%m-%d"),
                time=when.strftime("%H:%M"),
                version=__version__,
            )
        ),
        "",
    )
    subjects = []
    for s in sections:
        subject = s.meta.get("subject")
        if subject and subject not in subjects:
            subjects.append(subject)
    if subjects:
        w.add(t(say("Recordings: {names}.", names=", ".join(subjects))), "")

    # ---- what is missing
    if missing:
        w.add(f"## {t('What is missing')}", "")
        w.add(
            "> "
            + t(
                "These parts did not arrive: what they had to say is not in this "
                "report, and nothing here stands in for it."
            )
            + "  "
        )
        for m in missing:
            w.add(
                "> "
                + t(
                    say(
                        "{node} ({pin}): {error}",
                        node=m.get("node", "?"),
                        pin=m.get("pin", "?"),
                        error=m.get("error", ""),
                    )
                )
                + "  "
            )
        w.add("")

    # ---- warnings
    raised = warnings_of(sections)
    if raised:
        w.add(f"## {t('Warnings')}", "")
        for title, code, text in raised:
            mark = "**" if "overridden" in text else ""
            w.add(f"- {mark}{title}{mark}: {text} (`{code}`)")
        w.add("")

    # ---- key numbers
    rows = [(label, value) for s in sections for label, value in key_rows(s, w)]
    if rows:
        w.add(f"## {t('Key numbers')}", "")
        w.add(
            t(
                "These values are taken as they are from the sections of the "
                "nodes: nothing is recomputed here, and no conclusion is added to "
                "theirs."
            ),
            "",
        )
        differing = different_thresholds(sections)
        if differing:
            listed = ", ".join(f"{name} {value:.2f} µV" for name, value in differing)
            w.add(
                "> "
                + t(
                    say(
                        "**Counts are not to be compared with one another.** Each "
                        "recording has its own threshold, set on its own noise "
                        "({thresholds}): different thresholds find different "
                        "populations. The valid comparison, at a common amplitude, "
                        "is in the sections on counts at a common amplitude.",
                        thresholds=listed,
                    )
                ),
                "",
            )
        w.add("| | |", "|---|---|")
        for label, value in rows:
            w.add(f"| {cell(label)} | {cell(value)} |")
        w.add("")

    # ---- figures
    if figures:
        w.add(f"## {t('Figures')}", "")
        for title, path in figures:
            w.add(f"### {title}", "", f"![{title}]({path})", "")

    # ---- sections
    if sections:
        w.add(f"## {t('Sections')}", "")
    for s in sections:
        meta = s.meta
        title = t(meta["title"]) if meta.get("title") else s.title
        w.add(f"### {title}", "")
        for paragraph in meta.get("paragraphs", []):
            w.add(t(paragraph), "")
        verdict = meta.get("verdict")
        if verdict:
            short = f"{t(verdict['question'])}: {t(verdict['outcome'])}"
            p = f"p = {verdict['p']:.3g}" if verdict.get("p") is not None else ""
            if verdict.get("meaning") and params["language"] == "en":
                # the answer in a sentence; the test and its short answer after
                line = f"**{verdict['meaning']}** ({short}" + (f"; {p})" if p else ")")
            else:  # the sentence is not translated yet: the short answer
                line = f"**{short}**" + (f" ({p})" if p else "")
            w.add(line, "")
        for caveat in meta.get("caveats", []):
            w.add(f"- {t(caveat)}")
        if meta.get("caveats"):
            w.add("")
        numbers = meta.get("numbers", [])
        if numbers:
            w.add("| | |", "|---|---|")
            for n in numbers:
                w.add(f"| {cell(t(n['label']))} | {cell(t(n['value']))} |")
            w.add("")
        node = meta.get("node", {})
        if node:
            w.add(
                f"<details><summary>{t('Node and parameters')}</summary>",
                "",
                f"`{node.get('id', '')}` {node.get('version', '')}",
                "",
            )
            for key, value in meta.get("params", {}).items():
                w.add(f"- `{key}` = `{value}`")
            w.add("", "</details>", "")
    messages = [
        m for s in sections if s.meta.get("title") for m in every_message(s.meta)
    ]
    return w.text(), missing_translations(messages, params["language"])


def key_rows(section: ReportSection, writer: Writer) -> list[tuple[str, str]]:
    """The section's key numbers, in the report's language."""
    numbers = section.meta.get("numbers")
    if numbers is None:
        return list(section.key_numbers)
    return [(writer.t(n["label"]), writer.t(n["value"])) for n in numbers if n["key"]]


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Compose the report."""
    sections: list[ReportSection] = list(inputs.get("sections") or [])
    figures: list[Figure] = list(inputs.get("figures") or [])
    folder = ctx.workdir / "report"
    images = folder / "figures"
    images.mkdir(parents=True, exist_ok=True)
    placed: list[tuple[str, str]] = []
    for i, figure in enumerate(
        [*figures, *(f for s in sections for f in s.figures)], start=1
    ):
        stem = f"{i:02d}_{slug(figure.title or figure.path.stem)}"
        shutil.copy2(figure.path, images / f"{stem}{figure.path.suffix}")
        for other in figure.alternates:
            shutil.copy2(other, images / f"{stem}{other.suffix}")
        placed.append(
            (
                render(say(figure.title), params["language"])
                if figure.title
                else figure.path.stem,
                f"figures/{stem}{figure.path.suffix}",
            )
        )
    text, untranslated = compose(sections, placed, ctx.missing, params, datetime.now())
    if untranslated:
        text += (
            "\n---\n\n"
            + render(
                say(
                    "{count} sentence(s) of this report have no translation and are "
                    "written in English.",
                    count=len(untranslated),
                ),
                params["language"],
            )
            + "\n"
        )
        ctx.warn(
            "report.untranslated",
            f"{len(untranslated)} sentence(s) without a translation: "
            + "; ".join(untranslated[:5]),
        )
    (folder / "report.md").write_text(text, encoding="utf-8")
    ctx.log(
        f"report: {len(sections)} section(s), {len(placed)} figure(s), "
        f"{len(ctx.missing)} missing"
    )
    ctx.headline(
        f"Report written: {plain.counted(len(sections), 'section')}, "
        f"{plain.counted(len(placed), 'figure')}"
        + (
            f"; {plain.counted(len(ctx.missing), 'part')} missing, from nodes that did "
            "not finish"
            if ctx.missing
            else ""
        )
    )
    return {"report": Report(folder)}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two sections written by hand."""
    from trifola_sdk.report import number
    from trifola_sdk.report import section as report_section

    one = report_section(
        ctx,
        {"id": "example", "name": "Example", "version": "1"},
        {},
        say("Short pulses: {label}", label="specimen"),
        subject="specimen",
        numbers=[
            number(
                say("{label}: short pulses", label="specimen"),
                say(
                    "{count} in {hours} h (threshold {threshold:.2f} µV)",
                    count=18,
                    hours=10.23,
                    threshold=4.75,
                ),
                key=True,
            )
        ],
        data={"threshold_uv": 4.75, "counts": True},
    )
    return {"sections": [one], "figures": []}, {"language": "it"}
