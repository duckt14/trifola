# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Every library node says its result in a sentence of its own.

The headline is what a person reads on the node: written for them, about
every channel, never a copy of a line of the log (Enrico's request after
R4.1: Load session showed the last of its four channels as its result).
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest

from trifola.cli.commands import LIBRARY
from trifola_sdk import Context
from trifola_sdk import wording as plain
from trifola_sdk.declaration import coerce, read_declaration
from trifola_sdk.loader import load_node

NODES = sorted(p for p in LIBRARY.glob("*/*.py") if not p.name.startswith("_"))
LONGEST = 140
"""Characters a headline may take: it is read on the node, at a glance."""


def name_of(path: Path) -> str:
    return f"{path.parent.name}/{path.stem}"


def test_every_node_writes_a_headline() -> None:
    silent = [
        name_of(p)
        for p in NODES
        if "ctx.headline(" not in p.read_text(encoding="utf-8")
    ]
    assert not silent, f"nodes without ctx.headline: {silent}"


@pytest.mark.parametrize("path", NODES, ids=name_of)
def test_the_headline_is_a_sentence_of_its_own(path: Path, tmp_path: Path) -> None:
    module = importlib.import_module(f"trifola.library.{path.parent.name}.{path.stem}")
    if not hasattr(module, "example"):
        pytest.skip("no example (it reads a session of the project)")
    inputs, given = module.example(Context(tmp_path, 0))
    declaration = read_declaration(path)
    params = {
        name: coerce(param, given.get(name, param.default), declaration.id)
        for name, param in declaration.params.items()
    }
    lines: list[str] = []

    def keep(message: dict[str, Any]) -> None:
        if message.get("type") == "log":
            lines.append(str(message["text"]))

    ctx = Context(tmp_path, 0, send=keep)
    load_node(path).run(inputs, params, ctx)
    headline = ctx.headline_text
    assert headline, "no headline"
    assert headline not in lines, "the headline repeats a line of the log"
    assert len(headline) <= LONGEST, f"{len(headline)} characters: {headline}"
    assert "(s)" not in headline, f"a plural left to the reader: {headline}"


def test_the_words_of_the_kit() -> None:
    assert plain.counted(1, "channel") == "1 channel"
    assert plain.counted(1432, "pulse") == "1\u2009432 pulses"
    assert plain.counted(2, "change of level", "changes of level") == (
        "2 changes of level"
    )
    assert plain.share(1, 1, "channel") == "the channel"
    assert plain.share(2, 2, "channel") == "both channels"
    assert plain.share(4, 4, "channel") == "all 4 channels"
    assert plain.share(0, 3, "channel") == "none of the 3 channels"
    assert plain.share(2, 5, "channel") == "2 of 5 channels"
    assert plain.duration(45) == "45 s"
    assert plain.duration(5400) == "90 min"
    assert plain.duration(36 * 3600) == "36 h"
    assert plain.duration(4.5 * 86400) == "4.5 days"
    assert plain.listing(["a"]) == "a"
    assert plain.listing(["a", "b", "c"]) == "a, b and c"
    assert plain.listing(["a", "b", "c", "d", "e"]) == "a, b and 3 more"
    assert plain.percent(0.512) == "51%"
    assert plain.percent(0.004) == "0.4%"
    assert plain.by_role(["living specimen"] * 3) == "living specimen"
    assert plain.by_role(["shorted input", "living specimen", "living specimen"]) == (
        "2 living specimen, 1 shorted input"
    )
    assert plain.reading("humidity_pct") == "humidity"
    assert plain.reading("leaf_wetness") == "leaf wetness"
    assert plain.periods([24.0, 24.3]) == "about 24 h"
    assert plain.periods([11.0, 25.0]) == "from 11 h to 25 h"


def test_a_verdict_is_said_in_a_sentence() -> None:
    """The worker gives each verdict, and its report section, the headline."""
    from trifola_sdk import ReportSection, Verdict
    from trifola_sdk.worker import with_meaning

    verdict = Verdict("Poisson test", "excess", p=0.01)
    section = ReportSection(
        "Rates",
        text="Counted.\nPoisson test: excess.",
        meta={"verdict": {"question": "Poisson test", "outcome": "excess"}},
    )
    said = "A has more events than B, beyond chance"
    out = with_meaning({"verdict": verdict, "section": section}, said)
    assert out["verdict"].meaning == said and out["verdict"].outcome == "excess"
    assert out["section"].meta["verdict"]["meaning"] == said
    assert out["section"].text.endswith(f"{said}. (Poisson test: excess)")
    assert with_meaning({"verdict": verdict}, "")["verdict"].meaning == ""
