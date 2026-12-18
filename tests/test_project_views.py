# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What the interface asks of a project: reopening, relinking, records, settings."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest

from mycelia.core import settings
from mycelia.core.project import Project, ProjectError, SessionStatus
from mycelia.core.usnea import read_session, reopen_session

FIXTURE = (
    Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
)
T0 = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


@pytest.fixture
def imported(tmp_path: Path) -> tuple[Project, Path]:
    session = tmp_path / "sessions" / FIXTURE.name
    shutil.copytree(FIXTURE, session)
    project = Project.create(tmp_path / "project", "Test")
    project.import_session(session, when=T0)
    return project, session


def test_reopening_with_cached_tables_gives_the_same_session() -> None:
    full = read_session(FIXTURE)
    tables = {n: r.samples for n, r in full.recordings.items()}
    again = reopen_session(FIXTURE, tables)
    assert again.name == full.name and again.revision == full.revision
    assert again.recordings.keys() == full.recordings.keys()
    for number, recording in full.recordings.items():
        other = again.recordings[number]
        assert other.segments == recording.segments
        assert other.gaps == recording.gaps
        pd.testing.assert_frame_equal(other.samples, recording.samples)
    assert again.diary == full.diary
    assert again.environment.keys() == full.environment.keys()


def test_the_import_record_keeps_notices_checks_and_labels(
    imported: tuple[Project, Path],
) -> None:
    project, _session = imported
    record = project.import_record(FIXTURE.name)
    assert record is not None
    assert record["format"] == "mycelia-import" and record["session"] == FIXTURE.name
    assert record["labels"]["1"]["organism"] == "Monstera"
    checks = record["recordings"]["1"]
    assert len(checks) == 11
    assert {c["status"] for c in checks} <= {
        "passed",
        "warning",
        "failed",
        "not applicable",
    }
    json.dumps(record)  # plain JSON all the way down
    assert project.import_record("absent") is None


def test_a_session_is_opened_from_the_cache(imported: tuple[Project, Path]) -> None:
    project, _session = imported
    session = project.open_session(FIXTURE.name)
    assert set(session.recordings) == {1}
    assert len(session.recordings[1].samples) == len(
        read_session(FIXTURE).recordings[1].samples
    )
    with pytest.raises(ProjectError):
        project.entry("absent")


def test_a_moved_session_is_found_and_relinked_by_fingerprint(
    imported: tuple[Project, Path], tmp_path: Path
) -> None:
    project, session = imported
    assert project.verify_session(FIXTURE.name).status is SessionStatus.FOUND
    moved = tmp_path / "elsewhere" / FIXTURE.name
    moved.parent.mkdir()
    session.rename(moved)
    check = project.verify_session(FIXTURE.name)
    assert check.status is SessionStatus.MISSING
    with pytest.raises(ProjectError):
        project.relink_session(FIXTURE.name, tmp_path)
    project.relink_session(FIXTURE.name, moved)
    assert project.verify_session(FIXTURE.name).status is SessionStatus.FOUND
    assert project.session_path(project.entry(FIXTURE.name)) == moved.resolve()


def test_changed_files_are_reported_and_refuse_relinking(
    imported: tuple[Project, Path], tmp_path: Path
) -> None:
    project, session = imported
    diary = session / "diario.jsonl"
    diary.write_text(diary.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    check = project.verify_session(FIXTURE.name)
    assert check.status is SessionStatus.CHANGED and "diario.jsonl" in check.changed
    with pytest.raises(ProjectError, match=r"diario\.jsonl"):
        project.relink_session(FIXTURE.name, session)


def test_description_runs_and_results(imported: tuple[Project, Path]) -> None:
    project, _session = imported
    project.set_description("Monstera, first week")
    assert Project.open(project.folder).description == "Monstera, first week"
    logs = project.folder / "logs"
    for stamp in ("2026-11-20_100000", "2026-11-21_100000"):
        (logs / f"run_{stamp}_p.json").write_text(
            json.dumps({"patch": stamp, "ok": True}), encoding="utf-8"
        )
    (logs / "run_2026-11-22_100000_bad.json").write_text("{", encoding="utf-8")
    assert [r["patch"] for r in project.runs()] == [
        "2026-11-21_100000",
        "2026-11-20_100000",
    ]
    assert len(project.runs(limit=1)) == 1
    report = project.folder / "results" / "run_a" / "p" / "report.md"
    report.parent.mkdir(parents=True)
    report.write_text("# Report\n", encoding="utf-8")
    hidden = project.folder / "results" / ".staging" / "x.md"
    hidden.parent.mkdir(parents=True)
    hidden.write_text("no", encoding="utf-8")
    assert project.results() == [report]


def test_sheets_are_read_and_saved(imported: tuple[Project, Path]) -> None:
    project, _session = imported
    sheet = project.sheet(FIXTURE.name, 1)
    assert sheet is not None
    for name in sheet.pending:
        sheet = sheet.accept(name)
    project.save_sheet(sheet.confirm())
    again = project.sheet(FIXTURE.name, 1)
    assert again is not None and again.reviewed
    project.review_path(FIXTURE.name, 1).write_text("{}", encoding="utf-8")
    assert project.sheet(FIXTURE.name, 1) is None
    assert project.sheet(FIXTURE.name, 9) is None


def test_settings_are_small_safe_and_private(
    private_settings: Path, tmp_path: Path
) -> None:
    assert settings.settings_path() == private_settings
    assert settings.load() == {} and settings.get("theme", "system") == "system"
    settings.put("theme", "dark")
    assert settings.get("theme") == "dark"
    private_settings.write_text("not json", encoding="utf-8")
    assert settings.load() == {}
    projects = []
    for k in range(12):
        folder = tmp_path / f"p{k}"
        Project.create(folder, f"p{k}")
        settings.add_recent_project(folder)
        projects.append(folder.resolve())
    recent = settings.recent_projects()
    assert recent[0] == projects[-1] and len(recent) == settings.RECENT_LIMIT
    shutil.rmtree(projects[-1])
    assert projects[-1] not in settings.recent_projects()
    settings.add_recent_project(projects[5])
    assert settings.recent_projects()[0] == projects[5]
