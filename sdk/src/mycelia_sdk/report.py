# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Report sections: what a node says about its result, in any language.

A node does not print conclusions (design, section 6): it returns numbers,
verdicts and caveats, and the *Report* node composes them. To let the
report be written in British English or in Italian, a node writes its
sentences as *messages*: an English template with named values,

    say("{count} in {hours} h (threshold {threshold:.2f} µV)",
        count=18, hours=10.23, threshold=4.75)

The template is the key of the translation: the report looks it up in the
catalogue of the language it writes (``translations/<language>.json``,
English template -> translated template, same placeholders) and fills it.
A template missing from a catalogue is written in English, and the report
counts it, so a missing translation is seen rather than hidden. Numbers are
formatted by the template, identically in every language.

:func:`section` builds the node's ``ReportSection``: the title, paragraphs,
numbers (those marked *key* go into the report's key-number table), the
verdict with its caveats, the node's warnings so far, and what node and
parameters produced it.
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

from mycelia_sdk.values import ReportSection, Verdict

LANGUAGES = ("en", "it")
"""The languages a report can be written in."""

CATALOGUES = Path(__file__).resolve().parent / "translations"

Message = dict[str, Any]
"""``{"text": template, "values": {...}}``."""


def say(text: str, **values: Any) -> Message:
    """A sentence to be written in the report's language."""
    return {"text": text, "values": values}


def literal(text: str) -> Message:
    """Text written as it is in every language: names, a person's own words."""
    return {"text": text, "values": {}, "literal": True}


@cache
def catalogue(language: str) -> dict[str, str]:
    """English template -> template in ``language`` (empty for English)."""
    if language == "en":
        return {}
    path = CATALOGUES / f"{language}.json"
    if not path.is_file():
        return {}
    found = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in found.items() if not k.startswith("//")}


def translated(text: str, language: str) -> str | None:
    """The template in ``language``, or None if the catalogue lacks it."""
    if language == "en":
        return text
    return catalogue(language).get(text)


def render(message: Message | str, language: str = "en") -> str:
    """A message written out in ``language`` (English if not translated)."""
    if isinstance(message, str):
        message = say(message)
    if message.get("literal"):
        return str(message["text"])
    template = translated(message["text"], language) or message["text"]
    values = {
        k: (render(v, language) if isinstance(v, dict) and "text" in v else v)
        for k, v in message.get("values", {}).items()
    }
    try:
        return template.format(**values)
    except (TypeError, ValueError):
        # a value that is missing (stored as null) or not a number: written
        # plainly, as a dash when absent, rather than failing the report
        plain = re.sub(r"\{(\w+)(?:![rsa])?(?::[^}]*)?\}", r"{\1}", template)
        return plain.format(**{k: "—" if v is None else v for k, v in values.items()})


def missing_translations(messages: list[Message], language: str) -> list[str]:
    """The templates of ``messages`` the catalogue of ``language`` lacks."""
    lacking: list[str] = []
    for message in messages:
        if message.get("literal"):
            continue
        for template in templates(message):
            if translated(template, language) is None and template not in lacking:
                lacking.append(template)
    return lacking


def templates(message: Message) -> list[str]:
    """Every template in a message, nested ones included."""
    found = [] if message.get("literal") else [message["text"]]
    for value in message.get("values", {}).values():
        if isinstance(value, dict) and "text" in value:
            found += templates(value)
    return found


def number(label: Message, value: Message, key: bool = False) -> dict[str, Any]:
    """A labelled number; ``key`` puts it in the report's key-number table."""
    return {"label": label, "value": value, "key": bool(key)}


def _json(value: Any) -> Any:
    """Parameters as JSON, numbers and strings as they are."""
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return str(value)
    return value


def section(
    ctx: Any,
    node: dict[str, Any],
    params: dict[str, Any],
    title: Message,
    *,
    subject: str = "",
    paragraphs: list[Message] | tuple[Message, ...] = (),
    numbers: list[dict[str, Any]] | tuple[dict[str, Any], ...] = (),
    verdict: Verdict | None = None,
    caveats: list[Message] | tuple[Message, ...] = (),
    data: dict[str, Any] | None = None,
) -> ReportSection:
    """The node's section, with its English text ready for a preview.

    Args:
        ctx: The run context; its warnings so far go into the section.
        node: The node's ``NODE`` declaration.
        params: The parameters the node ran with.
        title: The section's title.
        subject: The recording (or pair) the section is about.
        paragraphs: Sentences that explain the result.
        numbers: Results from :func:`number`.
        verdict: The node's verdict, if it gives one.
        caveats: The verdict's caveats, as messages.
        data: Numbers behind the text, for anything that reads the section.
    """
    lines = [render(p) for p in paragraphs]
    if verdict is not None:
        lines.append(f"{verdict.test}: {verdict.outcome}.")
    lines += [f"- {render(c)}" for c in caveats]
    key_numbers = tuple(
        (render(n["label"]), render(n["value"])) for n in numbers if n["key"]
    )
    meta: dict[str, Any] = {
        "node": {
            "id": node.get("id", ""),
            "name": node.get("name", ""),
            "version": node.get("version", ""),
        },
        "params": {k: _json(v) for k, v in params.items()},
        "subject": subject,
        "title": title,
        "paragraphs": list(paragraphs),
        "numbers": list(numbers),
        "caveats": list(caveats),
        "warnings": [list(w) for w in getattr(ctx, "warnings", [])],
        "verdict": None
        if verdict is None
        else {
            "question": verdict.test,
            "outcome": verdict.outcome,
            "p": verdict.p,
            "statistic": verdict.statistic,
            "power_checked": verdict.power_checked,
            "meaning": verdict.meaning,
        },
    }
    return ReportSection(
        title=render(title),
        text="\n".join(lines),
        key_numbers=key_numbers,
        data=dict(data or {}),
        language="en",
        meta=meta,
    )


def every_message(section_meta: dict[str, Any]) -> list[Message]:
    """All the messages of a section's meta, for checking translations."""
    found: list[Message] = [section_meta["title"], *section_meta.get("paragraphs", [])]
    for n in section_meta.get("numbers", []):
        found += [n["label"], n["value"]]
    found += section_meta.get("caveats", [])
    verdict = section_meta.get("verdict")
    if verdict:
        found += [say(verdict["question"]), say(verdict["outcome"])]
    return found
