"""Shared by the regression tests against the October 2026 reference."""

from __future__ import annotations

import importlib
import json
import math
import sys
import tarfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np

from mycelia_sdk import Recording
from support.october import read_october
from support.run_node import run_node

HERE = Path(__file__).parents[1] / "regression" / "october"
ARCHIVE = HERE / "recordings.tar.xz"
REFERENCE = HERE / "reference" / "riepiloghi"
NAMES = {"carpoforo": 0, "cortocircuito": 1, "elettrodi": 2}
SCRIPTS = Path(__file__).parents[2] / "src/mycelia/library/october/_scripts/diagnostics"


def reference(name: str) -> dict[str, Any]:
    """A reference summary, without the fields that say when and by what."""
    found = json.loads((REFERENCE / f"{name}.json").read_text("utf-8"))
    found.pop("generato", None)
    found.pop("script", None)
    return dict(found)


def same(a: Any, b: Any, where: str = "") -> None:
    """Equal to 1e-12 relative, recursively, keys and all."""
    if isinstance(a, dict):
        assert isinstance(b, dict) and set(a) == set(b), (where, sorted(a), sorted(b))
        for key in a:
            same(a[key], b[key], f"{where}.{key}")
    elif isinstance(a, list):
        assert isinstance(b, list) and len(a) == len(b), (where, a, b)
        for k, (x, y) in enumerate(zip(a, b, strict=True)):
            same(x, y, f"{where}[{k}]")
    elif isinstance(a, float) or isinstance(b, float):
        assert a is not None and b is not None, where
        assert math.isclose(float(a), float(b), rel_tol=1e-12, abs_tol=0.0), (
            where,
            a,
            b,
        )
    else:
        assert a == b, (where, a, b)


def october_recordings(root: Path) -> dict[str, Recording]:
    """The three October recordings, unpacked under ``root``, by October name."""
    with tarfile.open(ARCHIVE) as archive:
        archive.extractall(root, filter="data")
    recordings = read_october(root).recordings
    return {name: recordings[i] for name, i in NAMES.items()}


def discarded(recording: Recording, hours: float = 1.0) -> Recording:
    """The recording without its first hours, by the library node."""
    outputs, _ = run_node(
        "quality/discard_transient.py",
        {"recording": recording},
        {"from_sheet": False, "hours": hours, "minimum_samples": 3000},
    )
    kept: Recording = outputs["recording"]
    return kept


def script_arrays(recording: Recording, hours: float) -> tuple[np.ndarray, np.ndarray]:
    """Time and values as the October scripts held them after skipping ``hours``."""
    t, v = recording.arrays()
    time = t - t[0]
    if hours > 0:
        inside = time >= hours * 3600
        time, v = time[inside] - time[inside][0], v[inside]
    return time, v


@contextmanager
def october_scripts(*names: str) -> Iterator[dict[str, Any]]:
    """The October scripts, verbatim, imported for an exact comparison."""
    sys.path.insert(0, str(SCRIPTS))
    try:
        yield {name: importlib.import_module(name) for name in names}
    finally:
        sys.path.remove(str(SCRIPTS))
