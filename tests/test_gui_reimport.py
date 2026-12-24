# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""A result made on a session read differently since says so, on its card."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from trifola.engine.reports import Entry
from trifola.gui.sections.results import run_card
from trifola.gui.theme import LIGHT


def entry(tmp_path: Path) -> Entry:
    record = {
        "patch": "first_look",
        "node_name": "Report",
        "nodes": {"input": {"sessions": {"session": "garden"}, "params": {}}},
    }
    return Entry(tmp_path / "report.md", record, datetime(2026, 12, 24, tzinfo=UTC))


def test_the_card_of_a_result_made_on_an_earlier_version_says_so(
    tmp_path: Path,
) -> None:
    card = run_card(LIGHT, entry(tmp_path), None, ("garden",))
    assert "Computed on an earlier version of garden" in card
    assert "Run the patch again" in card


def test_the_card_of_a_current_result_says_nothing_of_it(tmp_path: Path) -> None:
    card = run_card(LIGHT, entry(tmp_path), None)
    assert "earlier version" not in card
