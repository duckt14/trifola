# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""A node's references: declared, checked, found in a bibliography, worded."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from trifola_sdk.check import check_node
from trifola_sdk.declaration import DeclarationError, parse_declaration
from trifola_sdk.references import (
    BIBLIOGRAPHY,
    Bibliography,
    bibliography_for,
    citations_of,
    formatted,
    item_problems,
    parse_references,
    short,
)

ARTICLE: dict[str, Any] = {
    "id": "mann1947",
    "type": "article-journal",
    "author": [
        {"family": "Mann", "given": "Henry B."},
        {"family": "Whitney", "given": "D. R."},
    ],
    "issued": {"date-parts": [[1947]]},
    "title": "On a test of whether one of two random variables is "
    "stochastically larger than the other",
    "container-title": "The Annals of Mathematical Statistics",
    "volume": "18",
    "issue": "1",
    "page": "50-60",
    "DOI": "10.1214/aoms/1177730491",
}
BOOK: dict[str, Any] = {
    "id": "tukey1977",
    "type": "book",
    "author": [{"family": "Tukey", "given": "John W."}],
    "issued": {"date-parts": [[1977]]},
    "title": "Exploratory data analysis",
    "publisher": "Addison-Wesley",
    "publisher-place": "Reading, MA",
    "ISBN": "978-0-201-07616-5",
}


def declared(references: Any) -> dict[str, Any]:
    return {
        "id": "someone.events.find",
        "name": "Find",
        "category": "Events",
        "version": "1.0.0",
        "sdk": ">=0.1.dev0,<1",
        "inputs": {},
        "outputs": {"events": {"type": "Events"}},
        "references": references,
    }


def test_a_node_may_cite_nothing_or_what_it_rests_on() -> None:
    assert parse_declaration(declared([])).references == ()
    d = parse_declaration(
        declared(
            [
                {"key": "mann1947", "role": "method", "note": " the test "},
                {"key": "tukey1977", "role": "background"},
            ]
        )
    )
    assert [(c.key, c.role, c.note) for c in d.references] == [
        ("mann1947", "method", "the test"),
        ("tukey1977", "background", ""),
    ]


@pytest.mark.parametrize(
    ("references", "said"),
    [
        ("mann1947", "must be a list"),
        (["mann1947"], "must be a dictionary"),
        ([{"role": "method"}], "needs a 'key'"),
        ([{"key": "mann1947"}], "needs a 'role'"),
        ([{"key": "mann1947", "role": "inspiration"}], "needs a 'role'"),
        ([{"key": "mann1947", "role": "method", "page": 3}], "unknown keys"),
        (
            [{"key": "a1", "role": "method"}, {"key": "a1", "role": "background"}],
            "cited twice",
        ),
        ([{"key": "x1", "role": "method", "work": {"type": "book"}}], "'title'"),
    ],
)
def test_wrong_references_are_refused(references: Any, said: str) -> None:
    with pytest.raises(DeclarationError, match=said):
        parse_declaration(declared(references))


def test_a_node_can_carry_its_work() -> None:
    work = {key: value for key, value in BOOK.items() if key != "id"}
    (citation,) = parse_references(
        [{"key": "own1977", "role": "method", "work": work}], []
    )
    assert citation.work is not None
    assert citation.work["id"] == "own1977"


def test_works_are_worded_author_and_year_first() -> None:
    assert short(ARTICLE) == "Mann & Whitney 1947"
    assert short(BOOK) == "Tukey 1977"
    assert short({**ARTICLE, "author": [*ARTICLE["author"], {"family": "Z"}]}) == (
        "Mann et al. 1947"
    )
    assert formatted(ARTICLE) == (
        "Mann, H. B., & Whitney, D. R. (1947). On a test of whether one of two "
        "random variables is stochastically larger than the other. The Annals "
        "of Mathematical Statistics, 18(1), 50\u201360. "
        "https://doi.org/10.1214/aoms/1177730491"
    )
    junior = {
        **BOOK,
        "author": [{"family": "Mullen", "given": "James A.", "suffix": "Jr."}],
    }
    assert formatted(junior).startswith("Mullen, J. A., Jr. (1977).")
    assert formatted(BOOK) == (
        "Tukey, J. W. (1977). Exploratory data analysis. Addison-Wesley, "
        "Reading, MA. ISBN 978-0-201-07616-5."
    )
    report = {
        "id": "datasheet",
        "type": "report",
        "publisher": "Texas Instruments",
        "issued": {"date-parts": [[2021]]},
        "title": "A converter: data sheet",
        "number": "SBAS661C",
        "URL": "https://example.org/ds",
    }
    assert item_problems(report) == []
    assert formatted(report) == (
        "Texas Instruments (2021). A converter: data sheet (SBAS661C). "
        "https://example.org/ds"
    )


def test_the_nearest_bibliography_above_a_node_is_used(tmp_path: Path) -> None:
    (tmp_path / BIBLIOGRAPHY).write_text(json.dumps([ARTICLE]), encoding="utf-8")
    inner = tmp_path / "nodes" / "events"
    inner.mkdir(parents=True)
    node = inner / "find.py"
    found, where = bibliography_for(node)
    assert where == tmp_path / BIBLIOGRAPHY
    assert found.get("mann1947") == ARTICLE
    (inner / BIBLIOGRAPHY).write_text(json.dumps([BOOK]), encoding="utf-8")
    found, where = bibliography_for(node)
    assert where == inner / BIBLIOGRAPHY
    assert found.get("mann1947") is None
    assert len(Bibliography.read(tmp_path / "missing.json")) == 0


NODE_SOURCE = '''"""Find nothing, citing a test."""

NODE = {
    "id": "someone.events.find",
    "name": "Find",
    "category": "Events",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {},
    "outputs": {},
    "references": [
        {"key": "mann1947", "role": "method"},
        {"key": "nowhere2020", "role": "background"},
    ],
}


def run(inputs, params, ctx):
    return {}
'''


def test_check_says_which_keys_are_found_nowhere(tmp_path: Path) -> None:
    (tmp_path / BIBLIOGRAPHY).write_text(json.dumps([ARTICLE]), encoding="utf-8")
    node = tmp_path / "find.py"
    node.write_text(NODE_SOURCE, encoding="utf-8")
    report = check_node(node)
    assert report.passed
    assert any("'nowhere2020'" in w for w in report.warnings)
    assert not any("'mann1947'" in w for w in report.warnings)
    from trifola_sdk.declaration import read_declaration

    cited = citations_of(read_declaration(node))
    assert [(c.key, w is not None) for c, w in cited] == [
        ("mann1947", True),
        ("nowhere2020", False),
    ]
