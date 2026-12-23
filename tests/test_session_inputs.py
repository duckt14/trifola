# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Sessions as node inputs: prepared once, fingerprinted by content and review."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from trifola.cli.commands import registry_for
from trifola.core.project import Project
from trifola.engine.patch import Link, Patch, PatchNode
from trifola.engine.plan import PlanError
from trifola.engine.runner import Engine, State
from trifola.engine.sessions import prepare, session_token, to_kit
from trifola_sdk import RecordingSet
from trifola_sdk.series import ROLES, load_session
from trifola_sdk.values import decode

FIXTURE = (
    Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
)
NAME = FIXTURE.name


@pytest.fixture
def project(tmp_path: Path) -> Project:
    session = tmp_path / "sessions" / NAME
    shutil.copytree(FIXTURE, session)
    project = Project.create(tmp_path / "project", "Inputs")
    project.import_session(session, when=datetime(2026, 11, 23, 12, tzinfo=UTC))
    return project


def patch(session: str = NAME, role: str = "any") -> Patch:
    return Patch(
        "inputs",
        (
            PatchNode(
                "load", "trifola.input.load_session", "1.0.0", {"session": session}
            ),
            PatchNode(
                "pick", "trifola.input.select_recordings", "1.0.0", {"role": role}
            ),
        ),
        (Link("load", "recordings", "pick", "recordings"),),
    )


def test_a_session_becomes_the_kits_recordings(
    project: Project, tmp_path: Path
) -> None:
    kit = to_kit(project, NAME)
    assert isinstance(kit, RecordingSet) and len(kit) == 1
    recording = kit.recordings[0]
    session = project.open_session(NAME)
    assert recording.data.num_rows == session.recordings[1].rows
    assert recording.meta["clock"] == "unix" and recording.meta["unit"] == "uV"
    assert recording.role in ROLES and not recording.reviewed
    instrument = recording.meta["instrument"]
    assert instrument["gain"] == 16 and len(instrument["configurations"]) >= 1
    assert instrument["configurations"][0]["gain"] == 16
    assert recording.meta["rate_sps"] == instrument["rate_sps"]
    assert sum(s.rows for s in recording.segments) == recording.data.num_rows
    folder = prepare(project, NAME, tmp_path / "prepared")
    again = load_session({"name": NAME, "folder": str(folder)})
    assert again.recordings[0].data.equals(recording.data)
    assert prepare(project, NAME, folder) == folder  # reused, not rebuilt
    with pytest.raises(ValueError, match="prepares the session"):
        load_session(NAME)


def test_the_token_follows_files_and_reviews(project: Project) -> None:
    before = session_token(project, NAME)
    assert session_token(project, NAME) == before
    sheet = project.sheet(NAME, 1)
    assert sheet is not None
    for name in sheet.pending:
        sheet = sheet.accept(name)
    project.save_sheet(sheet.confirm())
    assert session_token(project, NAME) != before


def test_running_load_and_select(project: Project) -> None:
    engine = Engine(project.folder, registry_for(project.folder), workers=1)
    plan = engine.plan(patch())
    assert plan.nodes["load"].sessions["session"][0] == NAME
    result = engine.run(plan)
    assert result.ok
    load = result.outcomes["load"]
    assert load.state is State.WARNING  # the sheet is not confirmed yet
    assert any(code == "review.unreviewed" for code, _ in load.warnings)
    # the result in a sentence, about the whole session
    assert load.headline.startswith("1 recording (")
    assert load.headline.endswith("; 1 sheet not yet confirmed")
    folder = result.outcomes["pick"].folder
    assert folder is not None
    import json

    descriptors = json.loads((folder / "outputs.json").read_text("utf-8"))
    selected = decode(descriptors["selected"], folder)
    assert isinstance(selected, RecordingSet) and len(selected) == 1
    # a confirmed sheet makes everything downstream stale
    sheet = project.sheet(NAME, 1)
    assert sheet is not None
    for name in sheet.pending:
        sheet = sheet.accept(name)
    project.save_sheet(sheet.confirm())
    replanned = engine.plan(patch())
    assert replanned.nodes["pick"].fingerprint != plan.nodes["pick"].fingerprint
    states = engine.states(replanned)
    assert states["load"] is State.STALE and states["pick"] is State.STALE


def test_problems_are_said_before_running(project: Project) -> None:
    engine = Engine(project.folder, registry_for(project.folder), workers=1)
    with pytest.raises(PlanError, match="no session 'nowhere'"):
        engine.plan(patch("nowhere"))
    result = engine.run(engine.plan(patch(role="shorted input")))
    assert result.outcomes["pick"].state is State.FAILED
    assert "No recording matches" in (result.outcomes["pick"].error or "")


def test_the_role_choices_are_the_review_sheets_roles() -> None:
    from trifola.cli.commands import LIBRARY
    from trifola_sdk.declaration import read_declaration

    declaration = read_declaration(LIBRARY / "input" / "select_recordings.py")
    assert declaration.params["role"].choices == ("any", *ROLES)


def test_overrides_enter_the_plan_and_its_fingerprint(project: Project) -> None:
    from trifola.engine.patch import Override

    engine = Engine(project.folder, registry_for(project.folder), workers=1)
    plain = engine.plan(patch())
    with_reason = Patch(
        "inputs",
        patch().nodes,
        patch().links,
        overrides=(Override("load", "units.microvolts", "checked by hand"),),
    )
    planned = engine.plan(with_reason)
    assert planned.nodes["load"].overrides == {"units.microvolts": "checked by hand"}
    assert planned.nodes["load"].fingerprint != plain.nodes["load"].fingerprint
    assert planned.nodes["pick"].fingerprint != plain.nodes["pick"].fingerprint
    for override, words in (
        (Override("load", "made.up", "x"), "unknown guardrail"),
        (Override("load", "band.same", "x"), "not a block"),
        (Override("load", "units.microvolts", " "), "reason in writing"),
    ):
        broken = Patch("inputs", patch().nodes, patch().links, overrides=(override,))
        with pytest.raises(PlanError, match=words):
            engine.plan(broken)
