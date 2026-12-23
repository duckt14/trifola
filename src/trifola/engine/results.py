# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The cache of results: one folder per fingerprint (design, section 7).

``cache/results/<fingerprint>/`` holds a node's outputs, as the kit stores
them, with ``outputs.json`` describing each, and ``run.json`` saying how they
were produced. A result folder appears all at once: the worker writes into a
temporary folder that the engine renames only when the node has finished, so
a crash or a cancellation never leaves half a result to be found later.

The cache can be deleted at any time; it is rebuilt.
"""

from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path
from typing import Any

from trifola.core.fingerprint import PREFIX


class ResultCache:
    """Result folders under ``<project>/cache``."""

    def __init__(self, cache_folder: Path) -> None:
        self.results = cache_folder / "results"
        self.work = cache_folder / "work"

    def folder(self, fingerprint: str) -> Path:
        """Where the result of this fingerprint lives (complete or not)."""
        if not fingerprint.startswith(PREFIX):
            raise ValueError(f"not a fingerprint: {fingerprint!r}")
        return self.results / fingerprint.removeprefix(PREFIX)

    def has(self, fingerprint: str) -> bool:
        """Whether a complete result exists."""
        return (self.folder(fingerprint) / "outputs.json").is_file()

    def outputs(self, fingerprint: str) -> dict[str, Any]:
        """The descriptors of a complete result."""
        text = (self.folder(fingerprint) / "outputs.json").read_text(encoding="utf-8")
        return dict(json.loads(text))

    def run_record(self, fingerprint: str) -> dict[str, Any]:
        """How a result was produced; empty if unknown."""
        path = self.folder(fingerprint) / "run.json"
        try:
            return dict(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            return {}

    def staging(self, fingerprint: str) -> tuple[Path, Path]:
        """A fresh temporary result folder and work folder for a job."""
        tag = f"{fingerprint.removeprefix(PREFIX)[:16]}-{uuid.uuid4().hex[:8]}"
        staging = self.results / f".staging-{tag}"
        work = self.work / tag
        staging.mkdir(parents=True)
        work.mkdir(parents=True)
        return staging, work

    def commit(self, fingerprint: str, staging: Path, record: dict[str, Any]) -> Path:
        """Make a staged result the result of ``fingerprint``, atomically."""
        (staging / "run.json").write_text(
            json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8"
        )
        target = self.folder(fingerprint)
        if target.exists():  # an older, incomplete or identical result
            shutil.rmtree(target)
        staging.replace(target)
        return target

    @staticmethod
    def discard(*folders: Path) -> None:
        """Remove temporary folders, quietly."""
        for folder in folders:
            shutil.rmtree(folder, ignore_errors=True)
