# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared test set-up."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

# Qt needs no display when it draws offscreen. Set before any Qt import, and
# only if the caller has not chosen a platform already.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(autouse=True)
def private_settings(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
    """Every test writes its settings to a file of its own, never the user's."""
    path = tmp_path_factory.mktemp("settings") / "settings.json"
    monkeypatch.setenv("TRIFOLA_SETTINGS", str(path))
    yield path
