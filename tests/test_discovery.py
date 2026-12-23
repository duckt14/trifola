# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Discovery packages: claims, data, method, environment, results expected."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pyarrow as pa
import pytest

from support.station import days_with_environment
from test_templates import ready
from trifola.cli import discovery as cli
from trifola.cli.commands import registry_for
from trifola.cli.main import main
from trifola.core.project import Project
from trifola.engine import discovery
from trifola.engine.discovery import (
    Claim,
    DiscoveryError,
    DiscoveryPlan,
    content_of,
    kind_of,
)
from trifola.engine.runner import Engine, RunResult, State
from trifola.engine.sharing import Author
from trifola_sdk.values import Figure, Table, Verdict

ADA = (Author("Ada", "https://orcid.org/0000-0002-1825-0097"),)


@pytest.fixture(scope="module")
def made(tmp_path_factory: pytest.TempPathFactory) -> tuple[Project, RunResult, str]:
    """Four days of a described fungus, and a run of the rhythms template."""
    root = tmp_path_factory.mktemp("discovery")
    week = days_with_environment(root / "04_days", days=4, rate=0.2)
    project = Project.create(root / "project", "Days")
    project.import_session(week, when=datetime(2026, 1, 1, tzinfo=UTC))
    for campaign in project.campaigns().campaigns:
        project.describe(
            campaign.name,
            kind="fungus",
            scientific_name="Schizophyllum commune",
            electrode_material="stainless steel",
            electrode_placement="in the cap",
        )
    engine = Engine(project.folder, registry_for(project.folder), workers=2)
    result = engine.run(engine.plan(ready("rhythms", week.name)))
    assert result.ok
    return project, result, week.name


def plan_of(result: RunResult, project: Project, **values: Any) -> DiscoveryPlan:
    claims = tuple(discovery.drafted_claims(result, project.folder)[:2])
    return replace(DiscoveryPlan("Rhythms of a fungus", ADA, claims), **values)


def every_text(folder: Path) -> str:
    return "\n".join(
        p.read_text(encoding="utf-8", errors="ignore")
        for p in folder.rglob("*")
        if p.is_file() and p.suffix in (".json", ".md", ".txt", ".csv", ".py", "")
    )


# ------------------------------------------------------------------ claims --


def test_claims_are_drafted_from_the_verdicts(made: tuple[Any, ...]) -> None:
    project, result, _ = made
    claims = discovery.drafted_claims(result, project.folder)
    ids = [c.id for c in claims]
    assert "search.verdict" in ids and "latent.verdict" in ids
    for claim in claims:
        assert claim.words and claim.node and claim.test
        assert claim.kind in discovery.KINDS
    by_id = {c.id: c for c in claims}
    assert by_id["search.verdict"].kind in ("positive", "negative")


def test_the_kind_of_a_claim_follows_its_outcome() -> None:
    assert kind_of("no hidden oscillation", 0.3) == "negative"
    assert kind_of("Nothing seen before", None) == "negative"
    assert kind_of("neither harmonic nor its own", 0.2) == "descriptive"
    assert kind_of("a daily rhythm", None) == "descriptive"
    assert kind_of("a daily rhythm", 0.01) == "positive"
    with pytest.raises(DiscoveryError):
        Claim("x", "certain", "words")


def test_outputs_are_fingerprinted_by_their_content(tmp_path: Path) -> None:
    frame = pd.DataFrame({"a": [1.0, 2.0], "b": ["x", "y"]})
    one = Table(pa.Table.from_pandas(frame), {"a": "s"}, {"label": "c0"})
    again = Table(pa.Table.from_pandas(frame.copy()), {"a": "s"}, {"label": "c0"})
    other = Table(pa.Table.from_pandas(frame.assign(a=[1.0, 2.5])), {"a": "s"}, {})
    assert content_of(one) == content_of(again)
    assert content_of(one) != content_of(other)
    assert content_of(Verdict("t", "o", p=0.1)) == content_of(Verdict("t", "o", p=0.1))
    assert content_of(Verdict("t", "o", p=0.1)) != content_of(Verdict("t", "o", p=0.2))
    picture = tmp_path / "f.png"
    picture.write_bytes(b"png")
    assert content_of(Figure(picture)) is None


# ------------------------------------------------------------------ write --


def test_a_discovery_holds_everything_to_check_it(
    made: tuple[Any, ...], tmp_path: Path
) -> None:
    project, result, session = made
    report = discovery.write_discovery(
        project, result, plan_of(result, project), tmp_path / "found"
    )
    folder = report.folder
    assert report.data_embedded and report.version == 1 and report.claims == 2
    for name in (
        "discovery.json",
        "ro-crate-metadata.json",
        "README.md",
        "LICENSE.txt",
        "SHA256SUMS",
        "method/patch.json",
        "method/run.json",
        "method/environment/environment.json",
        "method/environment/requirements.txt",
        "method/environment/Dockerfile",
        "expected/fingerprints.json",
        "expected/verdicts.json",
        "data/SHA256SUMS",
        "data/croissant.json",
    ):
        assert (folder / name).is_file(), name
    assert (folder / "method" / "nodes" / "rhythms" / "rhythm_search.py").is_file()
    assert not list(folder.rglob("__pycache__"))
    run = json.loads((folder / "method" / "run.json").read_text())
    assert run["nodes"]["search"]["code"] == "nodes/rhythms/rhythm_search.py"
    assert run["nodes"]["load"]["params"]["session"] == session
    assert run["nodes"]["search"]["computed_at"]
    fingerprints = json.loads((folder / "expected" / "fingerprints.json").read_text())
    assert fingerprints["search"]["verdict"]["content"].startswith("sha256:")
    assert fingerprints["report"]["report"]["content"] is None
    claimed = {c.node for c in plan_of(result, project).claims}
    for node in claimed:
        assert list((folder / "expected" / "outputs" / node).glob("*.parquet"))
    environment = json.loads(
        (folder / "method" / "environment" / "environment.json").read_text()
    )
    [described] = environment["environments"]
    assert described["python"] and described["packages"]
    assert (
        "numpy" in (folder / "method" / "environment" / "requirements.txt").read_text()
    )
    check = discovery.verify_discovery(folder)
    assert check.ok and check.data_matches
    text = every_text(folder)
    assert str(project.folder) not in text and str(Path.home()) not in text
    document = discovery.read(folder)
    assert document["data"]["sessions"] == [session]
    said = discovery.describe(document)
    assert "Rhythms of a fungus — version 1" in said and "Claims" in said
    readme = (folder / "README.md").read_text()
    assert "## What it claims" in readme and "sha256sum -c SHA256SUMS" in readme
    [ledger] = discovery.ledgers(project.folder)
    assert ledger["id"] == report.id and ledger["versions"][0]["claims"] == 2


def test_the_crate_describes_the_run_node_by_node(
    made: tuple[Any, ...], tmp_path: Path
) -> None:
    project, result, _ = made
    report = discovery.write_discovery(
        project, result, plan_of(result, project), tmp_path / "found"
    )
    crate = json.loads((report.folder / "ro-crate-metadata.json").read_text())
    graph = {entity["@id"]: entity for entity in crate["@graph"]}
    root = graph["./"]
    profiles = {p["@id"] for p in root["conformsTo"]}
    assert "https://w3id.org/ro/wfrun/provenance/0.5" in profiles
    assert root["mainEntity"] == {"@id": "method/patch.json"}
    assert "ComputationalWorkflow" in graph["method/patch.json"]["@type"]
    run = graph["#run"]
    assert run["instrument"] == {"@id": "method/patch.json"}
    assert run["object"] == {"@id": "data/"}
    for key in result.plan.order:
        action = graph[f"#run-{key}"]
        assert action["@type"] == "CreateAction"
        assert graph[f"#control-{key}"]["object"] == {"@id": f"#run-{key}"}
        assert {"@id": f"#run-{key}"} in root["mentions"]
    listed = {part["@id"] for part in root["hasPart"]}
    assert "README.md" in listed and "data/" in listed
    assert not any(name.startswith("data/") and name != "data/" for name in listed)
    assert graph["README.md"]["encodingFormat"] == "text/markdown"


def test_the_works_the_nodes_cite_travel_with_them(
    made: tuple[Any, ...], tmp_path: Path
) -> None:
    project, result, _ = made
    report = discovery.write_discovery(
        project, result, plan_of(result, project), tmp_path / "cited"
    )
    method = report.folder / "method"
    run = json.loads((method / "run.json").read_text())
    transient = next(
        node for node in run["nodes"].values() if node["id"].endswith("transient")
    )
    assert transient["references"] == [
        {
            "key": "mousavi2014",
            "role": "background",
            "note": "inserting electrodes causes a wound reaction in plant tissue",
        }
    ]
    works = json.loads((method / "nodes" / "references.json").read_text())
    cited = {c["key"] for node in run["nodes"].values() for c in node["references"]}
    assert {w["id"] for w in works} == cited
    readme = (report.folder / "README.md").read_text()
    assert "## What the method rests on" in readme
    assert "Mousavi, S. A. R., Nguyen, C. T." in readme
    crate = json.loads((report.folder / "ro-crate-metadata.json").read_text())
    graph = {entity["@id"]: entity for entity in crate["@graph"]}
    doi = "https://doi.org/10.1038/nprot.2014.136"
    assert graph[doi]["@type"] == "ScholarlyArticle"
    assert any(
        doi in json.dumps(entity.get("citation"))
        for entity in graph.values()
        if "SoftwareSourceCode" in entity.get("@type", [])
    )


def test_large_data_travel_apart_and_are_checked(
    made: tuple[Any, ...], tmp_path: Path
) -> None:
    project, result, _ = made
    report = discovery.write_discovery(
        project,
        result,
        plan_of(result, project, embed="never", data_url="https://doi.org/10.0/x"),
        tmp_path / "found",
    )
    assert not report.data_embedded
    assert report.data_folder == tmp_path / "found_data"
    reference = json.loads((report.folder / "data-reference.json").read_text())
    assert reference["url"] == "https://doi.org/10.0/x"
    assert reference["fingerprint"].startswith("sha256:")
    assert not (report.folder / "data").exists()
    assert discovery.verify_discovery(report.folder).data_matches is True
    moved = tmp_path / "elsewhere"
    assert report.data_folder is not None
    report.data_folder.rename(moved)
    check = discovery.verify_discovery(report.folder)
    assert check.ok and check.data is None and "not at hand" in check.words
    assert discovery.verify_discovery(report.folder, moved).data_matches is True
    (moved / "sessions.csv").write_text("changed\n")
    check = discovery.verify_discovery(report.folder, moved)
    assert not check.ok


def test_a_limit_decides_where_the_data_go(
    made: tuple[Any, ...], tmp_path: Path
) -> None:
    project, result, _ = made
    report = discovery.write_discovery(
        project, result, plan_of(result, project, limit=1000), tmp_path / "found"
    )
    assert not report.data_embedded and report.data_size > 1000


def test_a_new_version_keeps_the_earlier_and_reuses_the_data(
    made: tuple[Any, ...], tmp_path: Path
) -> None:
    project, result, _ = made
    first = discovery.write_discovery(
        project, result, plan_of(result, project, embed="never"), tmp_path / "v1"
    )
    second = discovery.write_discovery(
        project,
        result,
        plan_of(
            result,
            project,
            embed="never",
            version_of=first.id[:8],
            changes="the claims said more plainly",
        ),
        tmp_path / "v2",
    )
    assert second.id == first.id and second.version == 2
    assert second.data_reused and not (tmp_path / "v2_data").exists()
    document = discovery.read(second.folder)
    assert document["previous"][0]["fingerprint"] == first.fingerprint
    assert document["changes"] == "the claims said more plainly"
    assert discovery.verify_discovery(second.folder, first.data_folder).data_matches
    readme = (second.folder / "README.md").read_text()
    assert "## Versions" in readme and "the claims said more plainly" in readme
    ledger = discovery.find_ledger(project.folder, first.id[:6])
    assert [v["version"] for v in ledger["versions"]] == [1, 2]
    assert (project.folder / "discoveries" / f"{first.id}.json").stat().st_size < 20_000


def test_what_stops_a_discovery_is_said(made: tuple[Any, ...], tmp_path: Path) -> None:
    project, result, session = made
    said = discovery.problems(
        project, result, plan_of(result, project, claims=(), authors=())
    )
    assert any("at least one claim" in p for p in said)
    assert any("at least one author" in p for p in said)
    renamed = plan_of(result, project, texts={f"session/{session}": "elsewhere"})
    assert any(
        "keeps the names" in p for p in discovery.problems(project, result, renamed)
    )
    failed = replace(
        result,
        outcomes={
            **result.outcomes,
            "fit": replace(result.outcomes["fit"], state=State.FAILED),
        },
    )
    assert any(
        "did not finish everywhere (fit)" in p
        for p in discovery.problems(project, failed, plan_of(result, project))
    )
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "x").write_text("x")
    with pytest.raises(DiscoveryError, match="not empty"):
        discovery.write_discovery(
            project, result, plan_of(result, project), tmp_path / "busy"
        )


def test_paths_leave_as_a_file_name_only() -> None:
    declaration = SimpleNamespace(
        params={
            "export_folder": SimpleNamespace(type="path"),
            "session": SimpleNamespace(type="session"),
            "n": SimpleNamespace(type="int"),
        }
    )
    shown = discovery._sanitised(
        {
            "export_folder": "/media/archive/secret/detectors",
            "session": {"name": "s1", "folder": "/x"},
            "n": 3,
        },
        declaration,
    )
    assert shown == {"export_folder": "detectors", "session": "s1", "n": 3}


def test_a_later_revision_is_refused(made: tuple[Any, ...], tmp_path: Path) -> None:
    project, result, _ = made
    report = discovery.write_discovery(
        project, result, plan_of(result, project), tmp_path / "found"
    )
    path = report.folder / "discovery.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "revision": "2.0"}))
    with pytest.raises(DiscoveryError, match="update TRIFOLA"):
        discovery.read(report.folder)
    with pytest.raises(DiscoveryError, match="not a discovery"):
        discovery.read(tmp_path)


# --------------------------------------------------------------- commands --


def test_claims_are_chosen_and_said_in_ones_own_words() -> None:
    drafted = [
        Claim("a.verdict", "positive", "A"),
        Claim("b.verdict", "negative", "B"),
    ]
    chosen = cli.chosen_claims(
        drafted, ["b.verdict=descriptive"], ["b.verdict=In my words"], ["It rains."]
    )
    assert [(c.id, c.kind, c.words) for c in chosen] == [
        ("b.verdict", "descriptive", "In my words"),
        ("statement-1", "descriptive", "It rains."),
    ]
    assert len(cli.chosen_claims(drafted, [], [], [])) == 2
    with pytest.raises(DiscoveryError, match="no claim"):
        cli.chosen_claims(drafted, ["c.verdict"], [], [])


def test_the_commands_write_and_check_a_discovery(
    made: tuple[Any, ...], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project, _, session = made
    base = ["--project", str(project.folder), "--patch", "rhythms"]
    base += ["--set", f"load.session={session}"]
    assert main(["discovery", "claims", *base]) == 0
    assert "search.verdict" in capsys.readouterr().out
    out = tmp_path / "found"
    created = [
        "discovery",
        "create",
        *base,
        "--out",
        str(out),
        "--title",
        "Rhythms",
        "--author",
        "Ada <https://orcid.org/0000-0002-1825-0097>",
        "--claim",
        "search.verdict",
        "--say",
        "The activity rises at night.",
        "--zip",
    ]
    assert main(created) == 0
    said = capsys.readouterr().out
    assert "version 1, 2 claim(s)" in said and "are inside" in said
    assert out.with_suffix(".zip").is_file()
    assert main(["discovery", "show", str(out)]) == 0
    assert "[described] The activity rises at night." in capsys.readouterr().out
    assert main(["discovery", "verify", str(out)]) == 0
    assert "they are the data it was made from" in capsys.readouterr().out
    assert main(["discovery", "list", "--project", str(project.folder)]) == 0
    assert "Rhythms" in capsys.readouterr().out
    assert main(["discovery", "verify", str(tmp_path)]) == 3
    assert "not a discovery" in capsys.readouterr().err
