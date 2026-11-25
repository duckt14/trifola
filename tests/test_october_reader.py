"""The test-only reader of the October recordings gives the scripts' samples."""

from __future__ import annotations

import json
import tarfile
from pathlib import Path

import numpy as np
import pytest

from support.october import read_october

HERE = Path(__file__).parent / "regression" / "october"
ARCHIVE = HERE / "recordings.tar.xz"
REFERENCE = HERE / "reference" / "riepiloghi"

pytestmark = pytest.mark.skipif(
    not ARCHIVE.is_file(), reason="the October recordings are not here"
)


@pytest.fixture(scope="module")
def october(tmp_path_factory: pytest.TempPathFactory):  # type: ignore[no-untyped-def]
    root = tmp_path_factory.mktemp("october")
    with tarfile.open(ARCHIVE) as archive:
        archive.extractall(root, filter="data")
    return read_october(root)


def test_the_three_recordings_have_the_reference_sample_counts(october) -> None:  # type: ignore[no-untyped-def]
    assert [r.meta["october"] for r in october.recordings] == [
        "carpoforo",
        "cortocircuito",
        "elettrodi",
    ]
    for recording in october.recordings:
        name = recording.meta["october"]
        reference = json.loads(
            (REFERENCE / f"integrita_{name}.json").read_text("utf-8")
        )
        inspection = REFERENCE / f"ispeziona_{name}.json"
        inspected = json.loads(inspection.read_text("utf-8"))
        assert recording.data.num_rows == inspected["righe"], name
        t = recording.column("t")
        # the integrity script counts what follows the first hour, discarded
        assert int(np.sum(t - t[0] >= 3600.0)) == reference["campioni"], name
        assert recording.meta["clock"] == "node" and recording.meta["t0_unix"] > 1.7e9
        assert recording.meta["unit"] == "uV" and recording.reviewed
        assert np.all(np.diff(t) >= 0)
        assert sum(s.rows for s in recording.segments) == recording.data.num_rows
