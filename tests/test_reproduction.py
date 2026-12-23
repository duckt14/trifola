# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Doing a discovery again: checking, running, comparing, the receipt."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from test_discovery import made, plan_of
from trifola.cli import catalogue as catalogue_cli
from trifola.cli.commands import registry_for
from trifola.cli.main import main
from trifola.core import catalogue as catalogues
from trifola.core.catalogue import Reproduction, credibility
from trifola.engine import catalogue_input, discovery, reproduction
from trifola.engine.reproduction import (
    FORMAT_NAME,
    ReproductionError,
    compare,
    frames_agree,
    read_receipt,
    record_receipt,
    rerun,
    seal_of,
)
from trifola.engine.sharing import Author

__all__ = ["made"]  # the fixture, shared with the discovery's tests


@pytest.fixture(scope="module")
def written(
    made: tuple[Any, ...], tmp_path_factory: pytest.TempPathFactory
) -> tuple[Path, Path]:
    """A discovery with its data inside, and one with its data apart."""
    project, result, _ = made
    root = tmp_path_factory.mktemp("written")
    inside = discovery.write_discovery(
        project, result, plan_of(result, project), root / "inside"
    )
    apart = discovery.write_discovery(
        project, result, plan_of(result, project, embed="never"), root / "apart"
    )
    return inside.folder, apart.folder


def test_a_discovery_done_again_is_identical(
    written: tuple[Path, Path], tmp_path: Path
) -> None:
    inside, _ = written
    done = rerun(
        inside,
        tmp_path / "again",
        author=Author("Bo", "https://orcid.org/0000-0001-0000-0000"),
        workers=2,
        installed=registry_for,
    )
    assert done.comparison.level == "identical"
    assert done.comparison.differences == () and done.notes == ()
    assert all(c["held"] for c in done.comparison.claims)
    receipt = read_receipt(done.receipt)
    assert receipt["format"] == FORMAT_NAME
    assert receipt["discovery"]["fingerprint"] == discovery.package_fingerprint(inside)
    assert receipt["by"] == {
        "name": "Bo",
        "identifier": "https://orcid.org/0000-0001-0000-0000",
    }
    assert receipt["environment"]["python"] and not receipt["environment"]["rebuilt"]
    project = done.project.folder
    assert (project / "discovery" / "method" / "patch.json").is_file()
    assert not (project / "discovery" / "data").exists()
    assert str(tmp_path) not in json.dumps(
        {k: v for k, v in receipt.items() if k != "environment"}
    )
    said = reproduction.describe_receipt(receipt)
    assert "Identical: every output has the same content." in said
    assert said.count("[held]") == 2


def test_data_apart_must_be_at_hand(written: tuple[Path, Path], tmp_path: Path) -> None:
    _, apart = written
    elsewhere = tmp_path / "elsewhere"
    shutil.copytree(apart.parent / f"{apart.name}_data", elsewhere)
    copy = tmp_path / "discovery"
    shutil.copytree(apart, copy)
    with pytest.raises(ReproductionError, match="not at hand"):
        rerun(copy, tmp_path / "again")
    done = rerun(copy, tmp_path / "again", data=elsewhere, workers=2)
    assert done.comparison.level == "identical"


def test_a_changed_discovery_is_not_done_again(
    written: tuple[Path, Path], tmp_path: Path
) -> None:
    inside, _ = written
    copy = tmp_path / "discovery"
    shutil.copytree(inside, copy)
    (copy / "method" / "patch.json").write_text("{}")
    with pytest.raises(ReproductionError, match="changed since it was written"):
        rerun(copy, tmp_path / "again")
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "x").write_text("x")
    with pytest.raises(ReproductionError, match="not empty"):
        rerun(inside, tmp_path / "busy")


def edited(folder: Path, tmp_path: Path) -> Path:
    """A copy of a discovery whose expectations a test may change."""
    copy = tmp_path / "edited"
    shutil.copytree(folder, copy, ignore=shutil.ignore_patterns("data"))
    return copy


def change(path: Path, how: Any) -> None:
    document = json.loads(path.read_text())
    how(document)
    path.write_text(json.dumps(document))


def test_the_four_levels(
    written: tuple[Path, Path], made: tuple[Any, ...], tmp_path: Path
) -> None:
    _, result, _ = made
    inside, _ = written
    copy = edited(inside, tmp_path)
    assert compare(copy, result).level == "identical"
    fingerprints = copy / "expected" / "fingerprints.json"
    change(fingerprints, lambda d: d["search"]["peaks"].update(content="sha256:x"))
    equivalent = compare(copy, result)
    assert equivalent.level == "equivalent"
    assert equivalent.other_content == ("search.peaks",)
    verdicts = copy / "expected" / "verdicts.json"
    change(verdicts, lambda d: d["search"]["verdict"].update(p=0.5))
    confirmed = compare(copy, result)
    assert confirmed.level == "confirmed"
    assert any("the same outcome, with p" in d for d in confirmed.differences)
    change(verdicts, lambda d: d["search"]["verdict"].update(outcome="something else"))
    different = compare(copy, result)
    assert different.level == "different"
    assert any("'something else' was expected" in d for d in different.differences)


def test_tables_agree_to_a_millionth() -> None:
    a = pd.DataFrame({"x": [1.0, 2.0, float("nan")], "c": ["a", "b", "c"]})
    assert frames_agree(a, a.assign(x=[1.0 + 1e-9, 2.0, float("nan")])) == ""
    assert "'x' differs" in frames_agree(a, a.assign(x=[1.1, 2.0, float("nan")]))
    assert "'c' differs" in frames_agree(a, a.assign(c=["a", "b", "d"]))
    assert "rows" in frames_agree(a, a.iloc[:2])
    assert "columns" in frames_agree(a, a[["c", "x"]])


def receipt_for(
    path: Path, entry: str, catalogue: str, held: bool, by: str = "Bo"
) -> Path:
    document: dict[str, Any] = {
        "format": FORMAT_NAME,
        "revision": "1.0",
        "discovery": {"id": "d" * 32, "version": 1, "title": "t"},
        "level": "identical" if held else "different",
        "words": "",
        "claims": [
            {
                "id": "x",
                "kind": "positive",
                "words": "w",
                "entry": entry,
                "catalogue": catalogue,
                "expected": "",
                "obtained": "",
                "held": held,
            },
            {
                "id": "y",
                "kind": "descriptive",
                "words": "v",
                "entry": "",
                "catalogue": "",
                "expected": "",
                "obtained": "",
                "held": None,
            },
        ],
        "differences": [],
        "notes": [],
        "environment": {},
        "by": {"name": by, "identifier": ""},
        "at": "2026-12-18T09:00:00+00:00",
    }
    document["seal"] = seal_of(document)
    path.write_text(json.dumps(document))
    return path


def test_a_receipt_is_sealed(tmp_path: Path) -> None:
    path = receipt_for(tmp_path / "r.json", "e", "c", True)
    assert read_receipt(path)["level"] == "identical"
    change(path, lambda d: d.update(level="equivalent"))
    with pytest.raises(ReproductionError, match="changed since it was sealed"):
        read_receipt(path)
    with pytest.raises(ReproductionError, match="not a receipt"):
        read_receipt(tmp_path / "missing.json")


def test_reproductions_are_kept_beside_the_sightings(tmp_path: Path) -> None:
    own = catalogues.mine()
    entry = catalogue_cli.example_entries()[0]
    own.add(entry)
    first = receipt_for(tmp_path / "1.json", entry.id, own.id, True)
    [kept] = record_receipt(first)
    assert kept.held and kept.author == "Bo" and kept.level == "identical"
    with pytest.raises(ReproductionError, match="already recorded"):
        record_receipt(first)
    record_receipt(receipt_for(tmp_path / "2.json", entry.id, own.id, False, "Cy"))
    redone = catalogues.all_reproductions()
    held = credibility(entry, [], own.id, redone)
    assert (held.reproduced, held.unconfirmed) == (1, 1)
    assert held.words.endswith(
        "; reproduced by 1 person; 1 reproduction did not confirm it"
    )
    shown = catalogue_cli.describe(own, entry, [], redone)
    assert "Reproductions (2)" in shown and "did NOT hold" in shown
    none = receipt_for(tmp_path / "3.json", "", "", True)
    with pytest.raises(ReproductionError, match="no claim"):
        record_receipt(none)
    assert Reproduction.from_json(kept.to_json()) == kept


def test_a_copy_of_catalogues_is_chosen_by_its_folder(tmp_path: Path) -> None:
    made_here = catalogue_cli.write_example(tmp_path / "theirs")
    copies = tmp_path / "copies"
    catalogue_input.prepare("all", [made_here], copies)
    [found] = catalogue_input.chosen(f"{catalogue_input.COPY}{copies}")
    assert found.id == made_here.id and len(found.ids()) == 3
    with pytest.raises(catalogues.CatalogueError, match="no copy"):
        catalogue_input.chosen(f"{catalogue_input.COPY}{tmp_path / 'none'}")


def test_the_libraries_of_the_window_are_not_rebuilt() -> None:
    wanted = reproduction._wanted
    assert wanted("numpy==2.5.5") and wanted("scipy==1.18.1")
    assert not wanted("PySide6==6.10.0") and not wanted("pytest-qt==4.5.0")
    assert not wanted("# trifola==0.1") and not wanted("")


def test_the_commands_do_it_again(
    written: tuple[Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    inside, _ = written
    again = tmp_path / "again"
    assert main(["discovery", "rerun", str(inside), "--into", str(again)]) == 0
    said = capsys.readouterr().out
    assert "Identical: every output has the same content." in said
    assert "Send it to the discovery's authors" in said
    assert main(["discovery", "receipt", str(again)]) == 0
    assert "The seal holds" in capsys.readouterr().out
    assert main(["discovery", "record", str(again)]) == 3
    assert "no claim of this discovery rests" in capsys.readouterr().err
