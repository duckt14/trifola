# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The library's bibliography: every work well described, every citation found.

TRIFOLA's nodes cite the published works they rest on
(``src/trifola/library/references.json``, CSL-JSON). Every work there is
cited by some node, every citation of a node is found there, and every
work says enough to be found again.
"""

from __future__ import annotations

import json
import re

from trifola.cli.commands import LIBRARY
from trifola.cli.main import main
from trifola.engine.registry import Registry
from trifola_sdk.references import BIBLIOGRAPHY, citations_of, item_problems

DOI = re.compile(r"^10\.\d{4,9}/\S+$")


def _works() -> list[dict[str, object]]:
    return list(json.loads((LIBRARY / BIBLIOGRAPHY).read_text(encoding="utf-8")))


def test_every_work_is_well_described() -> None:
    works = _works()
    keys = [str(work["id"]) for work in works]
    assert keys == sorted(keys)
    assert len(keys) == len(set(keys))
    for work in works:
        assert item_problems(work) == [], work["id"]
        findable = work.get("DOI") or work.get("URL") or work.get("ISBN")
        # An article older than DOIs is found by its journal, volume and pages.
        located = all(work.get(k) for k in ("container-title", "volume", "page"))
        assert findable or located, work["id"]
        if work.get("DOI"):
            assert DOI.match(str(work["DOI"])), work["id"]


def test_every_citation_is_found_and_every_work_is_cited() -> None:
    registry = Registry([LIBRARY])
    cited: set[str] = set()
    for node_id, versions in registry.nodes.items():
        for declaration in versions.values():
            for citation, work in citations_of(declaration):
                assert work is not None, f"{node_id}: {citation.key}"
                assert citation.note, f"{node_id}: {citation.key} has no note"
                cited.add(citation.key)
    assert cited == {str(work["id"]) for work in _works()}


def test_the_command_line_lists_them(capsys) -> None:  # type: ignore[no-untyped-def]
    assert main(["node", "references"]) == 0
    shown = capsys.readouterr().out
    assert "Hampel, F. R. (1974)" in shown
    assert "cited by: " in shown
    assert main(["node", "references", "trifola.quality.resample", "--csl"]) == 0
    works = json.loads(capsys.readouterr().out)
    assert {w["id"] for w in works} == {
        "butterworth1930",
        "kormylo1974",
        "shannon1949",
        "adamatzky2023",
    }
    assert main(["node", "references", "trifola.input.load_session"]) == 0
    assert "cites no published work" in capsys.readouterr().out
    assert main(["node", "references", "nobody.no.node"]) == 3
