"""Stage 2 exit criterion: ``analisi_completa`` as a patch, with identical numbers.

The reference is the report of 29 October 2026 (``analisi_2026-10-29_1233``):
its JSON summaries and its table of key numbers are in
``tests/regression/october/reference``. The three October recordings are in
``recordings.tar.xz`` next to it; without that archive the regression test
is skipped and says why.

*Identical* means: the table of key numbers is the same text, character by
character; every value of every JSON summary is the same, except the time it
was written. Floating-point numbers are compared to the last bits (relative
difference below 1e-12): running the very same script with another release
of SciPy can change the sixteenth significant digit of a p-value, and that
is not a difference in the analysis.
"""

from __future__ import annotations

import json
import math
import os
import tarfile
from pathlib import Path
from typing import Any

import pytest

from mycelia.cli.commands import LIBRARY, bundled_patches, registry_for
from mycelia.engine.patch import Patch
from mycelia.engine.runner import Engine, State
from mycelia_sdk import Context, Data
from mycelia_sdk.declaration import read_declaration
from mycelia_sdk.loader import load_node

REGRESSION = Path(__file__).parent / "regression" / "october"
ARCHIVE = REGRESSION / "recordings.tar.xz"
REFERENCE = REGRESSION / "reference"
OCTOBER = LIBRARY / "october"
FOLDERS = ("raw_data", "raw_data_corto", "raw_data_elettrodi")


def test_every_provisional_node_is_valid() -> None:
    nodes = [p for p in OCTOBER.glob("*.py") if not p.name.startswith("_")]
    assert len(nodes) == 13
    for path in nodes:
        declaration = read_declaration(path)
        assert declaration.id.startswith("mycelia.october.")
        assert declaration.doc and declaration.supports_sdk()
        assert "Provisional" in declaration.doc


def test_the_patch_is_bundled_and_plans(tmp_path: Path) -> None:
    assert bundled_patches()["analisi_completa"] == OCTOBER / "analisi_completa.json"
    for name in FOLDERS:
        (tmp_path / name).mkdir()
        (tmp_path / name / "data_00-00-00.csv").write_text("t,timestamp_ns,channel_0\n")
    plan = Engine(tmp_path, registry_for(tmp_path)).plan(
        Patch.load(OCTOBER / "analisi_completa.json")
    )
    assert len(plan.order) == 20 and plan.order[-1] == "report"
    assert plan.nodes["events"].upstream == {"carpoforo", "scan"}
    assert plan.nodes["count_common"].upstream >= {"count"}
    assert len(plan.nodes["report"].inputs["sections"]) == 16


def folder(path: Path, role: str) -> Data:
    return Data("mycelia.october.RawFolder", {"name": role, "path": str(path)})


@pytest.mark.parametrize("name", ["pulse_origin", "pulse_figure"])
def test_steps_without_electrodes_are_skipped_and_say_so(
    tmp_path: Path, name: str
) -> None:
    module = load_node(OCTOBER / f"{name}.py")
    declaration = read_declaration(OCTOBER / f"{name}.py")
    result = module.run(
        {
            "fruiting_body": folder(tmp_path, "carpoforo"),
            "short": None,
            "electrodes": None,
        },
        declaration.resolve_params({}),
        Context(tmp_path, 0),
    )
    section = result["section"]
    assert section.meta["outcome"] == "saltato"
    assert "elettrodi" in section.meta["skip_reason"]


def test_a_common_threshold_needs_the_local_count(tmp_path: Path) -> None:
    module = load_node(OCTOBER / "pulse_count.py")
    declaration = read_declaration(OCTOBER / "pulse_count.py")
    result = module.run(
        {
            "fruiting_body": folder(tmp_path, "carpoforo"),
            "short": None,
            "electrodes": None,
            "local_count": None,
        },
        declaration.resolve_params({"mode": "common", "step": "3.4"}),
        Context(tmp_path, 0),
    )
    assert result["section"].meta["skip_reason"] == (
        "il passo 3.3 non ha prodotto una soglia da imporre"
    )


def test_a_missing_folder_fails_clearly(tmp_path: Path) -> None:
    module = load_node(OCTOBER / "recording_folder.py")
    with pytest.raises(FileNotFoundError, match="no data_"):
        module.run(
            {}, {"path": str(tmp_path), "role": "carpoforo"}, Context(tmp_path, 0)
        )
    with pytest.raises(FileNotFoundError, match="not a folder"):
        module.run(
            {}, {"path": str(tmp_path / "x"), "role": "carpoforo"}, Context(tmp_path, 0)
        )


# ------------------------------------------------------------ regression --


def differences(reference: Any, found: Any, path: str = "") -> list[str]:
    """Every difference between two JSON values, floats to the last bits."""
    if isinstance(reference, dict) and isinstance(found, dict):
        out: list[str] = []
        for key in sorted(set(reference) | set(found)):
            if key == "generato":
                continue
            if key not in reference or key not in found:
                out.append(f"{path}/{key}: present in one only")
            else:
                out += differences(reference[key], found[key], f"{path}/{key}")
        return out
    if isinstance(reference, list) and isinstance(found, list):
        if len(reference) != len(found):
            return [f"{path}: {len(reference)} items against {len(found)}"]
        return [
            d
            for i, (a, b) in enumerate(zip(reference, found, strict=True))
            for d in differences(a, b, f"{path}[{i}]")
        ]
    if isinstance(reference, float) and isinstance(found, float):
        if math.isclose(reference, found, rel_tol=1e-12, abs_tol=0.0) or (
            math.isnan(reference) and math.isnan(found)
        ):
            return []
        return [f"{path}: {reference!r} against {found!r}"]
    if reference != found or type(reference) is not type(found):
        return [f"{path}: {reference!r} against {found!r}"]
    return []


def key_numbers(report: str) -> str:
    lines = report.splitlines(keepends=True)
    start = next(
        i for i, line in enumerate(lines) if line.startswith("## Numeri chiave")
    )
    end = next(i for i, line in enumerate(lines) if line.startswith("## Figure"))
    return "".join(lines[start:end])


@pytest.mark.skipif(
    not ARCHIVE.is_file(),
    reason=(
        "the October recordings (tests/regression/october/recordings.tar.xz) are not "
        "in this checkout"
    ),
)
def test_analisi_completa_as_a_patch_gives_identical_numbers(tmp_path: Path) -> None:
    project = tmp_path / "ottobre"
    project.mkdir()
    with tarfile.open(ARCHIVE) as archive:
        archive.extractall(project, filter="data")
    workers = max(1, min(3, (os.cpu_count() or 2) - 1))
    engine = Engine(project, registry_for(project), workers=workers)
    patch = Patch.load(OCTOBER / "analisi_completa.json")
    result = engine.run(patch)
    failed = {
        k: (o.error, o.traceback)
        for k, o in result.outcomes.items()
        if o.state is not State.DONE
    }
    assert result.ok, failed

    report = result.output("report", "report").folder
    expected = (REFERENCE / "numeri_chiave.md").read_text()
    assert key_numbers((report / "report.md").read_text()) == expected

    produced = sorted(p.name for p in (report / "riepiloghi").glob("*.json"))
    reference_files = sorted(p.name for p in (REFERENCE / "riepiloghi").glob("*.json"))
    assert produced == reference_files
    found_differences = {
        name: differences(
            json.loads((REFERENCE / "riepiloghi" / name).read_text()),
            json.loads((report / "riepiloghi" / name).read_text()),
        )
        for name in produced
    }
    assert not any(found_differences.values()), found_differences
    assert sorted(p.name for p in (report / "figure").iterdir()) == [
        "1_rumore.png",
        "2_spettri.png",
        "3_segnale.png",
        "4_spettrogramma.png",
        "5_impulsi.png",
    ]
    assert len(list((report / "log").glob("*.txt"))) == 16

    again = engine.run(patch)
    assert {o.state for o in again.outcomes.values()} == {State.CACHED}
