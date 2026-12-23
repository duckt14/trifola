# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Campaigns, the project folder, fingerprints and the sample cache."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from support.usnea import START_T, SessionBuilder
from trifola.core import fingerprint
from trifola.core.cache import SampleCache
from trifola.core.campaign import Basis, CampaignError, Campaigns
from trifola.core.project import Project, ProjectError, SheetState
from trifola.core.review import ReviewSheet
from trifola.core.usnea import read_session

FIXTURE = (
    Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
)
T0 = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


def session_named(
    tmp_path: Path, name: str, organism: str, mac: str, offset: float
) -> Path:
    builder = SessionBuilder(tmp_path, name)
    builder.organism(1, organism)
    builder.node(1, mac=mac)
    builder.run(1, 0, 1, 50, start_t=START_T + offset)
    return builder.build()


# --------------------------------------------------------------- campaigns --


def test_a_single_session_is_a_campaign_of_one() -> None:
    session = read_session(FIXTURE)
    matches = Campaigns().propose(session)
    assert [(m.organism, m.basis) for m in matches] == [("Monstera", Basis.NEW)]
    campaigns = Campaigns().apply(matches[0])
    campaign = campaigns.campaigns[0]
    assert campaign.name == "Monstera" and not campaign.confirmed
    assert campaign.gaps() == []
    assert Campaigns().propose(session) and campaigns.propose(session) == []


def test_sessions_are_matched_by_name_and_mac(tmp_path: Path) -> None:
    mac = "5A:11:A7:00:00:01"
    first = read_session(session_named(tmp_path, "sessione_a", "Quercia", mac, 0))
    campaigns = Campaigns().apply(Campaigns().propose(first)[0], confirmed=True)
    cases = [
        ("sessione_b", " quercia ", mac, Basis.NAME_AND_MAC),
        ("sessione_c", "Quercia", "AA:AA:AA:AA:AA:AA", Basis.NAME),
        ("sessione_d", "Oak", mac, Basis.MAC),
        ("sessione_e", "Monstera", "BB:BB:BB:BB:BB:BB", Basis.NEW),
    ]
    for k, (name, organism, node_mac, basis) in enumerate(cases, 1):
        session = read_session(
            session_named(tmp_path, name, organism, node_mac, k * 7200)
        )
        (match,) = campaigns.propose(session)
        assert match.basis is basis, name


def test_between_sessions_there_is_always_a_declared_gap(tmp_path: Path) -> None:
    mac = "5A:11:A7:00:00:01"
    campaigns = Campaigns()
    for name, offset in (("sessione_b", 7200.0), ("sessione_a", 0.0)):
        session = read_session(session_named(tmp_path, name, "Quercia", mac, offset))
        campaigns = campaigns.apply(campaigns.propose(session)[0])
    (campaign,) = campaigns.campaigns
    assert [m.session for m in campaign.members] == ["sessione_a", "sessione_b"]
    ((before, after, seconds),) = campaign.gaps()
    assert (before.session, after.session) == ("sessione_a", "sessione_b")
    assert seconds == pytest.approx(7200 - 49 / 20)
    confirmed = campaigns.confirm("sessione_a", 1).confirm("sessione_b", 1)
    assert confirmed.campaigns[0].confirmed


def test_campaign_errors_and_disk(tmp_path: Path) -> None:
    session = read_session(FIXTURE)
    match = Campaigns().propose(session)[0]
    campaigns = Campaigns().apply(match)
    with pytest.raises(CampaignError, match="already"):
        campaigns.apply(match)
    with pytest.raises(CampaignError, match="no campaign"):
        campaigns.confirm("x", 1)
    path = tmp_path / "campaigns.json"
    campaigns.save(path)
    assert Campaigns.load(path) == campaigns
    assert Campaigns.load(tmp_path / "absent.json") == Campaigns()
    document = json.loads(path.read_text())
    with pytest.raises(CampaignError, match="cannot be read"):
        Campaigns.from_json({**document, "revision": "2.0"})
    with pytest.raises(CampaignError, match="malformed"):
        Campaigns.from_json({**document, "campaigns": [{"name": "x"}]})


def test_a_second_campaign_of_the_same_organism_gets_a_free_name() -> None:
    session = read_session(FIXTURE)
    match = Campaigns().propose(session)[0]
    campaigns = Campaigns().apply(match)
    other = type(match)(
        type(match.member)("sessione_x", 2, None, 0, 1), "Monstera", None, Basis.NEW
    )
    assert campaigns.apply(other).campaigns[1].name == "Monstera (2)"


# ------------------------------------------------------------- fingerprint --


def test_fingerprints_follow_content_not_names(tmp_path: Path) -> None:
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    a.write_text("1,2\n")
    b.write_text("1,2\n")
    assert fingerprint.of_file(a) == fingerprint.of_file(b)
    b.write_text("1,3\n")
    assert fingerprint.of_file(a) != fingerprint.of_file(b)
    assert fingerprint.combine(["ab", "c"]) != fingerprint.combine(["a", "bc"])
    assert fingerprint.of_file(a).startswith("blake2b:")


# ----------------------------------------------------------------- cache --


def test_the_sample_cache_round_trips(tmp_path: Path) -> None:
    samples = read_session(FIXTURE).recordings[1].samples
    cache = SampleCache(tmp_path / "cache")
    key = fingerprint.combine(["x"])
    assert cache.load(key) is None and not cache.has(key)
    cache.store(key, samples)
    loaded = cache.load(key)
    assert loaded is not None
    assert loaded.equals(samples)
    assert [p.name for p in (tmp_path / "cache").iterdir()] == [
        key.removeprefix("blake2b:") + ".parquet"
    ]
    (tmp_path / "cache" / (key.removeprefix("blake2b:") + ".parquet")).write_bytes(
        b"broken"
    )
    assert cache.load(key) is None  # rebuilt, never trusted
    with pytest.raises(ValueError, match="fingerprint"):
        cache.has("md5:00")


# --------------------------------------------------------------- project --


def test_a_new_project_has_the_documented_layout(tmp_path: Path) -> None:
    project = Project.create(tmp_path / "Monstera", when=T0)
    names = sorted(p.name for p in project.folder.iterdir())
    assert names == sorted(
        [
            ".gitignore",
            "cache",
            "campaigns.json",
            "exports",
            "logs",
            "nodes",
            "patches",
            "presets",
            "project.json",
            "results",
            "reviews",
            "structures",
            "sessions.json",
        ]
    )
    manifest = json.loads((project.folder / "project.json").read_text())
    assert (manifest["format"], manifest["revision"], manifest["name"]) == (
        "trifola-project",
        "1.0",
        "Monstera",
    )
    assert Project.open(project.folder).name == "Monstera"
    with pytest.raises(ProjectError, match="not empty"):
        Project.create(project.folder)


def test_opening_what_is_not_a_project(tmp_path: Path) -> None:
    with pytest.raises(ProjectError, match="not a TRIFOLA project"):
        Project.open(tmp_path)
    (tmp_path / "project.json").write_text(
        '{"format": "trifola-project", "revision": "2.0"}'
    )
    with pytest.raises(ProjectError, match=r"revision 2\.0"):
        Project.open(tmp_path)


def test_importing_links_checks_caches_and_proposes(tmp_path: Path) -> None:
    project = Project.create(tmp_path / "project", when=T0)
    report = project.import_session(FIXTURE, when=T0)
    (item,) = report.recordings
    assert (
        report.first_import
        and item.sheet_state is SheetState.PROPOSED
        and not item.cached
    )
    assert project.cache.has(item.fingerprint)
    assert ReviewSheet.load(project.review_path(FIXTURE.name, 1)) == item.sheet
    (entry,) = project.sessions()
    assert not Path(entry["path"]).is_absolute()  # paths inside a project are relative
    assert project.session_path(entry) == FIXTURE.resolve()
    assert entry["recordings"] == {"1": item.fingerprint}
    assert project.campaigns().campaigns[0].organism == "Monstera"
    again = project.import_session(FIXTURE, when=T0)
    assert not again.first_import and again.recordings[0].cached
    assert again.recordings[0].sheet_state is SheetState.KEPT
    assert again.campaign_matches == ()  # already in its campaign
    assert again.changed_files == ()


def test_a_changed_session_gets_a_new_proposal_and_keeps_the_old_sheet(
    tmp_path: Path,
) -> None:
    copy = tmp_path / FIXTURE.name
    shutil.copytree(FIXTURE, copy)
    project = Project.create(tmp_path / "project", when=T0)
    first = project.import_session(copy, when=T0).recordings[0]
    sheet = first.sheet.accept("role").accept("transient_s").confirm(T0)
    sheet.save(project.review_path(copy.name, 1))
    gaps = copy / "buchi.csv"
    gaps.write_text(gaps.read_text())  # same content: same fingerprint
    assert project.import_session(copy).recordings[0].sheet_state is SheetState.KEPT
    gaps.write_text(gaps.read_text() + "\n")
    report = project.import_session(copy, when=T0)
    assert report.changed_files == ("buchi.csv",)
    assert report.recordings[0].sheet_state is SheetState.REPROPOSED
    assert report.recordings[0].fingerprint != first.fingerprint
    folder = project.review_path(copy.name, 1).parent
    kept = [p.name for p in folder.iterdir() if p.name.startswith("node_")]
    assert len(kept) == 2  # the confirmed sheet is set aside, never lost
