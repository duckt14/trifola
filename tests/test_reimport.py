# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Correcting how a session was read: its settings, content and results left behind."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from trifola.core import guess
from trifola.core.project import Project
from trifola.core.structure import Structure
from trifola.engine import reports
from trifola.engine.sessions import session_content, session_token


def garden(folder: Path) -> Path:
    rows = ["Date;CH1 (mV);Temp;RH"]
    for i in range(200):
        value = f"{2.5 * np.sin(i / 20):.4f}".replace(".", ",")
        rows.append(f"2026-11-20 00:{i // 60:02d}:{i % 60:02d};{value};20,5;55,0")
    (folder / "plant_a").mkdir(parents=True, exist_ok=True)
    (folder / "plant_a" / "log_20261120.csv").write_text("\n".join(rows) + "\n")
    return folder


def imported(tmp_path: Path) -> tuple[Project, Path, Structure]:
    folder = garden(tmp_path / "garden")
    project = Project.create(tmp_path / "project", "Garden")
    proposed = guess.propose(folder).structure
    project.import_session(folder, structure=proposed, name="garden")
    return project, folder, proposed


def test_a_session_read_with_a_structure_says_how(tmp_path: Path) -> None:
    project, folder, proposed = imported(tmp_path)
    settings = project.import_settings("garden")
    assert settings is not None
    where, used = settings
    assert where == folder.resolve()
    assert used.document() == proposed.document()


def test_its_content_changes_only_when_it_reads_differently(
    tmp_path: Path,
) -> None:
    project, folder, proposed = imported(tmp_path)
    first = session_content(project, "garden")
    token = session_token(project, "garden")
    project.import_session(folder, structure=proposed, name="garden")
    assert session_content(project, "garden") == first  # the same reading
    corrected = proposed.model_copy(update={"title": "Garden, corrected"})
    project.import_session(folder, structure=corrected, name="garden")
    assert session_content(project, "garden") != first
    assert session_token(project, "garden") != token
    assert session_content(project, "elsewhere") is None


def test_a_result_says_which_sessions_were_read_differently_since() -> None:
    record = {"session_contents": {"garden": "a", "pond": "b", "gone": "c"}}
    now = {"garden": "a", "pond": "B"}
    assert reports.outdated(record, now.get) == ("pond",)
    assert reports.outdated({"nodes": {}}, now.get) == ()  # before it was recorded
    assert reports.outdated(None, now.get) == ()


def test_a_fixed_result_records_what_its_sessions_were(tmp_path: Path) -> None:
    project, _, _ = imported(tmp_path)
    record = {"nodes": {"input": {"sessions": {"session": "garden"}}, "other": {}}}
    contents = reports._contents(project.folder, record)
    assert contents == {"garden": session_content(project, "garden")}
    assert reports._contents(tmp_path / "nowhere", record) == {}
