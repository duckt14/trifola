# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 4b.4b: the report nodes and the kit's report sentences."""

from __future__ import annotations

from pathlib import Path

import pytest

from support.run_node import run_node
from trifola.cli.commands import LIBRARY
from trifola_sdk import Context, Figure
from trifola_sdk.check import check_node
from trifola_sdk.declaration import DeclarationError, read_declaration
from trifola_sdk.report import literal, missing_translations, number, render, say
from trifola_sdk.report import section as report_section


@pytest.mark.parametrize("name", ["report", "text_section", "save_figure"])
def test_every_report_node_passes_its_check(name: str) -> None:
    report = check_node(LIBRARY / "reports" / f"{name}.py")
    assert report.errors == [] and report.example == "ran"


def test_sentences_are_written_in_the_language_asked() -> None:
    message = say(
        "{count} in {hours} h (threshold {threshold:.2f} µV)",
        count=18,
        hours=10.23,
        threshold=4.75,
    )
    assert render(message) == "18 in 10.23 h (threshold 4.75 µV)"
    assert render(message, "it") == "18 in 10.23 h (soglia 4.75 µV)"
    nested = say("not concluded — {reason}", reason=say("too few events to conclude"))
    assert render(nested, "it") == "non conclusa — troppo pochi eventi per concludere"
    # a name or a person's words are never translated
    assert render(literal("yes"), "it") == "yes"
    # a sentence without a translation stays in English, and is counted
    unknown = say("A sentence nobody translated: {x}", x=1)
    assert render(unknown, "it") == "A sentence nobody translated: 1"
    assert missing_translations([unknown, message, literal("x")], "it") == [
        "A sentence nobody translated: {x}"
    ]
    # a missing value is written as a dash, never fails the report
    assert render(say("{share:.0f}%", share=None)) == "—%"


def test_a_section_carries_its_node_numbers_and_warnings(tmp_path: Path) -> None:
    ctx = Context(tmp_path, 0)
    ctx.warn("guardrail.transient.same", "different hours discarded")
    section = report_section(
        ctx,
        {"id": "trifola.x.y", "name": "Y", "version": "1.0.0"},
        {"sigmas": 8.0},
        say("Short pulses: {label}", label="A"),
        subject="A",
        numbers=[
            number(
                say("{label}: short pulses", label="A"), say("{count}", count=3), True
            ),
            number(say("{label}: slow events", label="A"), say("{count}", count=1)),
        ],
    )
    assert section.title == "Short pulses: A"
    assert section.key_numbers == (("A: short pulses", "3"),)
    assert section.meta["node"]["id"] == "trifola.x.y"
    assert section.meta["params"] == {"sigmas": 8.0}
    assert section.meta["warnings"] == [
        ["guardrail.transient.same", "different hours discarded"]
    ]


def test_only_a_multiple_input_can_be_tolerant(tmp_path: Path) -> None:
    path = tmp_path / "node.py"
    path.write_text(
        'NODE = {"id": "a.b.c", "name": "C", "category": "T", "version": "1.0.0",\n'
        '        "sdk": ">=0.1.dev0,<1",\n'
        '        "inputs": {"x": {"type": "Table", "tolerant": True}},\n'
        '        "outputs": {}, "params": {}}\n'
        "def run(inputs, params, ctx):\n    return {}\n"
    )
    with pytest.raises(DeclarationError, match="only a multiple input can be tolerant"):
        read_declaration(path)


def test_save_figure_writes_the_file_asked(tmp_path: Path) -> None:
    from matplotlib.figure import Figure as Drawing
    from PIL import Image

    drawing = Drawing(figsize=(4, 3))
    drawing.add_subplot().plot([0, 1], [0, 1])
    source = tmp_path / "drawn.png"
    drawing.savefig(source, dpi=200)
    figure = Figure(source, "Drawn", 4.0, 3.0, 200)
    folder = tmp_path / "exports"
    work = tmp_path / "work"
    work.mkdir()
    outputs, ctx = run_node(
        "reports/save_figure.py",
        {"figure": figure},
        {"format": "jpg", "dpi": 100, "name": "my figure", "folder": str(folder)},
        workdir=work,
    )
    saved = folder / "my_figure.jpg"
    with Image.open(saved) as image:
        assert image.format == "JPEG" and image.size == (400, 300)
        assert round(image.info["dpi"][0]) == 100
    assert outputs["figure"].dpi == 100 and ctx.warnings == []
    outputs, ctx = run_node(
        "reports/save_figure.py",
        {"figure": figure},
        {"format": "png", "dpi": 400, "name": "", "folder": str(folder)},
        workdir=work,
    )
    with Image.open(folder / "drawn.png") as image:
        assert image.size == (1600, 1200)
    assert [code for code, _ in ctx.warnings] == ["figure.enlarged"]
