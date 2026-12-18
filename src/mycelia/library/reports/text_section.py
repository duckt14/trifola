# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Text section: a part of the report written by hand.

An introduction, a description of the set-up, a note on what happened
during the recording: what the numbers cannot say. The text is written into
the report as it is, in whatever language it was written, and is never
translated. Paragraphs are separated by an empty line; Markdown works.
"""

from typing import Any

from mycelia_sdk import Context, ReportSection
from mycelia_sdk import wording as plain
from mycelia_sdk.report import literal
from mycelia_sdk.report import section as report_section

NODE = {
    "id": "mycelia.reports.text_section",
    "name": "Text section",
    "category": "Reports",
    "summary": {
        "does": "A part of the report written by hand.",
        "when": "To add notes, context or conclusions to a report.",
        "gives": "A report section.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {},
    "outputs": {"section": {"type": "ReportSection", "label": "Report section"}},
    "params": {
        "title": {
            "type": "str",
            "default": "Notes",
            "label": "Title",
            "description": "The title of the section.",
        },
        "text": {
            "type": "str",
            "default": "",
            "label": "Text",
            "description": "The text; a blank line starts a new paragraph.",
        },
    },
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The section, as written."""
    text = str(params["text"]).replace("\\n", "\n")
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    section: ReportSection = report_section(
        ctx,
        NODE,
        params,
        literal(str(params["title"]) or "Notes"),
        paragraphs=[literal(p) for p in paragraphs],
    )
    ctx.headline(
        f"A section for the report, “{str(params['title']) or 'Notes'}”: "
        f"{plain.counted(len(paragraphs), 'paragraph')}"
    )
    return {"section": section}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two paragraphs."""
    return {}, {
        "title": "Set-up",
        "text": "One electrode pair on the fruiting body.\n\nRoom at 21 °C.",
    }
