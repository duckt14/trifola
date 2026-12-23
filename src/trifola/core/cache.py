# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The project's cache of read samples (design, section 3, *Archiviazione*).

The session's CSV files stay the truth. The first time a recording is read,
its sample table is written in Parquet under ``cache/samples/``, named by the
recording's fingerprint; later readings load it in a fraction of the time.
A changed CSV changes the fingerprint, so a stale copy is never found. The
whole folder can be deleted at any time: it is rebuilt.

A sample table may carry the instrument's clock as one more column
(:data:`~trifola.core.model.CLOCK_COLUMN`), and a session read with an input
structure keeps its environmental readings here too, by their own
fingerprint.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from trifola.core.fingerprint import PREFIX
from trifola.core.model import CLOCK_COLUMN, ENVIRONMENT_COLUMNS, SAMPLE_COLUMNS


class SampleCache:
    """Parquet copies of sample tables, by fingerprint."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def _path(self, fingerprint: str) -> Path:
        if not fingerprint.startswith(PREFIX):
            raise ValueError(f"not a fingerprint: {fingerprint!r}")
        return self.folder / f"{fingerprint.removeprefix(PREFIX)}.parquet"

    def has(self, fingerprint: str) -> bool:
        """Whether a copy exists for this fingerprint."""
        return self._path(fingerprint).is_file()

    def store(self, fingerprint: str, samples: pd.DataFrame) -> Path:
        """Write a sample table atomically and return where."""
        columns = list(SAMPLE_COLUMNS)
        if CLOCK_COLUMN in samples.columns:
            columns.append(CLOCK_COLUMN)
        return self._write(fingerprint, samples.loc[:, columns])

    def store_environment(self, fingerprint: str, readings: pd.DataFrame) -> Path:
        """Write a table of environmental readings atomically and return where."""
        return self._write(fingerprint, readings.loc[:, list(ENVIRONMENT_COLUMNS)])

    def _write(self, fingerprint: str, frame: pd.DataFrame) -> Path:
        path = self._path(fingerprint)
        path.parent.mkdir(parents=True, exist_ok=True)
        table = pa.Table.from_pandas(frame, preserve_index=False)
        temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        try:
            pq.write_table(table, temporary, compression="zstd")
            temporary.replace(path)
        finally:
            with contextlib.suppress(FileNotFoundError):
                temporary.unlink()
        return path

    def load(self, fingerprint: str) -> pd.DataFrame | None:
        """The stored sample table, or ``None`` if absent or unreadable."""
        frame = self._read(fingerprint)
        if frame is None or tuple(frame.columns) not in (
            SAMPLE_COLUMNS,
            (*SAMPLE_COLUMNS, CLOCK_COLUMN),
        ):
            return None
        return frame

    def load_environment(self, fingerprint: str) -> pd.DataFrame | None:
        """The stored environmental readings, or ``None`` if absent or unreadable."""
        frame = self._read(fingerprint)
        if frame is None or tuple(frame.columns) != ENVIRONMENT_COLUMNS:
            return None
        return frame

    def _read(self, fingerprint: str) -> pd.DataFrame | None:
        path = self._path(fingerprint)
        if not path.is_file():
            return None
        try:
            frame: pd.DataFrame = pq.read_table(path).to_pandas()
        except (OSError, pa.ArrowException):
            return None  # a damaged copy is just rebuilt
        return frame
