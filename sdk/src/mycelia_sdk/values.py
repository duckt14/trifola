# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The values that travel along links, and how they are stored.

Values never pass through the channel between engine and worker: the worker
writes each output into the result folder the engine gave it, and the next
node reads it from there (design, section 7). This module is the one place
that knows how each type is written and read, shared by both sides.

Each stored value is described by a small JSON *descriptor*: its type, its
kind of storage and the files that hold it, relative to the result folder,
so a whole result folder can be moved or copied and still be read.

Besides ``Scalar``, ``Verdict``, ``Table``, ``Figure``, ``ReportSection``,
``Report`` and :class:`Data` (namespaced types), the data types of the
analysis live in :mod:`mycelia_sdk.series`: ``Recording``, ``RecordingSet``,
``TimeSeries``, ``Events``, ``AllanCurve`` and ``Spectrum``, each a table with
its meta.
"""

from __future__ import annotations

import json
import math
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.feather as feather

from mycelia_sdk.series import TABULAR_TYPES, RecordingSet, Tabular
from mycelia_sdk.types import STANDARD_TYPES


class StorageError(ValueError):
    """A value that does not match its declared type, or cannot be stored."""


@dataclass(frozen=True)
class Scalar:
    """A number with its unit and, when known, its uncertainty."""

    value: float | None
    unit: str = ""
    uncertainty: float | None = None
    note: str = ""


@dataclass(frozen=True)
class Verdict:
    """The outcome of a test, with its statistic, p and cautions."""

    test: str
    outcome: str
    statistic: float | None = None
    p: float | None = None
    caveats: tuple[str, ...] = ()
    power_checked: bool = False
    correction: str = ""
    meaning: str = ""
    """The outcome said for a person, in a sentence: the node's headline,
    set when the node returns (``outcome`` stays the short answer)."""


@dataclass(frozen=True)
class Table:
    """A table, with the unit of each column and a small meta.

    The meta says what a bare table cannot: the ``label`` and ``role`` of the
    recording it was computed from, and anything a later node (a figure, a
    report) needs to read it right. JSON-serialisable.
    """

    data: pa.Table
    units: dict[str, str] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def of(cls, frame: Any, units: dict[str, str] | None = None, **meta: Any) -> Table:
        """A table from a pyarrow table or a pandas data frame."""
        if isinstance(frame, pa.Table):
            return cls(frame, dict(units or {}), dict(meta))
        return cls(
            pa.Table.from_pandas(frame, preserve_index=False),
            dict(units or {}),
            dict(meta),
        )

    @property
    def label(self) -> str:
        """The name of what it was computed from, if known."""
        return str(self.meta.get("label", ""))


@dataclass(frozen=True)
class Figure:
    """A finished figure, as a file, with the same figure in other formats.

    ``path`` is the image people look at (PNG); ``alternates`` are the same
    figure in other formats (SVG), kept beside it.
    """

    path: Path
    title: str = ""
    width_in: float | None = None
    height_in: float | None = None
    dpi: int | None = None
    alternates: tuple[Path, ...] = ()


@dataclass(frozen=True)
class ReportSection:
    """What a node contributes to a report.

    Attributes:
        title: The section's title.
        text: The text, for people.
        key_numbers: ``(label, value)`` pairs, already formatted.
        figures: The figures of the section.
        data: The numbers behind the text, JSON-serialisable.
        language: ``"en"`` or ``"it"``.
        meta: Anything else a report node may need, JSON-serialisable.
    """

    title: str
    text: str = ""
    key_numbers: tuple[tuple[str, str], ...] = ()
    figures: tuple[Figure, ...] = ()
    data: dict[str, Any] = field(default_factory=dict)
    language: str = "en"
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Report:
    """A composed report: a folder, with its main document."""

    folder: Path
    main: str = "report.md"


@dataclass(frozen=True)
class Data:
    """A value of a namespaced type: JSON content, owned by its nodes."""

    type: str
    content: dict[str, Any]


Value = (
    Scalar
    | Verdict
    | Table
    | Figure
    | ReportSection
    | Report
    | Data
    | Tabular
    | RecordingSet
)

_CLASSES: dict[str, type] = {
    "Scalar": Scalar,
    "Verdict": Verdict,
    "Table": Table,
    "Figure": Figure,
    "ReportSection": ReportSection,
    "Report": Report,
}


def type_of(value: Any) -> str | None:
    """The pin type a value belongs to, or ``None`` if it is not a value."""
    if isinstance(value, Data):
        return value.type
    if isinstance(value, Tabular | RecordingSet):
        return value.TYPE
    for name, cls in _CLASSES.items():
        if isinstance(value, cls):
            return name
    return None


def check(declared: str, value: Any) -> Any:
    """Return ``value`` if it may travel on a pin of type ``declared``.

    A pandas data frame or a pyarrow table is accepted for a ``Table`` pin.

    Raises:
        StorageError: If the value does not match the type.
    """
    if declared == "Table" and not isinstance(value, Table):
        try:
            return Table.of(value)
        except (TypeError, pa.ArrowException):
            pass
    found = type_of(value)
    if found != declared:
        raise StorageError(
            f"expected a value of type {declared}, got {type(value).__name__}"
        )
    return value


# ---------------------------------------------------------------- storage --


def _json_safe(value: Any) -> Any:
    """JSON with NaN and infinities written as null, never as invalid tokens."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_json_safe(v) for v in value]
    return value


def _write_json(path: Path, content: Any) -> None:
    path.write_text(
        json.dumps(_json_safe(content), ensure_ascii=False, indent=1, allow_nan=False),
        encoding="utf-8",
    )


def _copy_into(source: Path, folder: Path, name: str) -> str:
    target = folder / name
    if source.is_dir():
        shutil.copytree(source, target)
    else:
        shutil.copy2(source, target)
    return name


def encode(declared: str, value: Any, folder: Path, stem: str) -> dict[str, Any]:
    """Store ``value`` in ``folder`` and return its descriptor.

    Args:
        declared: The pin type.
        value: The value, already checked with :func:`check`.
        folder: The result folder.
        stem: A name unique within the folder, usually the pin name.
    """
    value = check(declared, value)
    if isinstance(value, Table):
        name = f"{stem}.arrow"
        feather.write_feather(value.data, folder / name, compression="zstd")
        return {
            "type": declared,
            "kind": "arrow",
            "file": name,
            "units": value.units,
            "meta": _json_safe(value.meta),
        }
    if isinstance(value, Figure):
        for path in (value.path, *value.alternates):
            if not path.is_file():
                raise StorageError(f"figure file not found: {path}")
        name = _copy_into(value.path, folder, f"{stem}{value.path.suffix}")
        others = [
            _copy_into(path, folder, f"{stem}{path.suffix}")
            for path in value.alternates
        ]
        return {
            "type": declared,
            "kind": "figure",
            "file": name,
            "alternates": others,
            "title": value.title,
            "width_in": value.width_in,
            "height_in": value.height_in,
            "dpi": value.dpi,
        }
    if isinstance(value, Report):
        if not (value.folder / value.main).is_file():
            raise StorageError(f"report file not found: {value.folder / value.main}")
        name = _copy_into(value.folder, folder, stem)
        return {"type": declared, "kind": "report", "folder": name, "main": value.main}
    if isinstance(value, ReportSection):
        figures = [
            encode("Figure", figure, folder, f"{stem}.figure{i}")
            for i, figure in enumerate(value.figures)
        ]
        name = f"{stem}.json"
        _write_json(
            folder / name,
            {
                "title": value.title,
                "text": value.text,
                "key_numbers": [list(pair) for pair in value.key_numbers],
                "data": value.data,
                "language": value.language,
                "meta": value.meta,
            },
        )
        return {"type": declared, "kind": "section", "file": name, "figures": figures}
    if isinstance(value, Scalar | Verdict):
        name = f"{stem}.json"
        _write_json(folder / name, value.__dict__)
        return {"type": declared, "kind": "json", "file": name}
    if isinstance(value, Data):
        name = f"{stem}.json"
        _write_json(folder / name, value.content)
        return {"type": declared, "kind": "data", "file": name}
    if isinstance(value, Tabular):
        return {
            "type": declared,
            "kind": "tabular",
            **_write_tabular(value, folder, stem),
        }
    if isinstance(value, RecordingSet):
        parts = [
            _write_tabular(r, folder, f"{stem}.{i}")
            for i, r in enumerate(value.recordings)
        ]
        return {"type": declared, "kind": "set", "parts": parts}
    raise StorageError(f"no storage for type {declared}")  # pragma: no cover


def _write_tabular(value: Tabular, folder: Path, stem: str) -> dict[str, Any]:
    name = f"{stem}.arrow"
    feather.write_feather(value.data, folder / name, compression="zstd")
    meta = f"{stem}.meta.json"
    _write_json(folder / meta, value.meta)
    return {"file": name, "meta": meta}


def _read_tabular(declared: str, part: dict[str, Any], folder: Path) -> Tabular:
    cls = TABULAR_TYPES[declared]
    data = feather.read_table(folder / part["file"], memory_map=True)
    meta = json.loads((folder / part["meta"]).read_text(encoding="utf-8"))
    return cls(data, meta)


def decode(descriptor: dict[str, Any], folder: Path) -> Any:
    """Read back a value stored by :func:`encode`."""
    kind = descriptor["kind"]
    declared = descriptor["type"]
    if kind == "arrow":
        return Table(
            feather.read_table(folder / descriptor["file"], memory_map=True),
            dict(descriptor.get("units", {})),
            dict(descriptor.get("meta", {})),
        )
    if kind == "figure":
        return Figure(
            folder / descriptor["file"],
            descriptor.get("title", ""),
            descriptor.get("width_in"),
            descriptor.get("height_in"),
            descriptor.get("dpi"),
            tuple(folder / name for name in descriptor.get("alternates", [])),
        )
    if kind == "report":
        return Report(
            folder / descriptor["folder"], descriptor.get("main", "report.md")
        )
    if kind == "tabular":
        return _read_tabular(declared, descriptor, folder)
    if kind == "set":
        return RecordingSet(
            tuple(
                _read_tabular("Recording", part, folder)  # type: ignore[misc]
                for part in descriptor["parts"]
            )
        )
    content = json.loads((folder / descriptor["file"]).read_text(encoding="utf-8"))
    if kind == "section":
        return ReportSection(
            title=content["title"],
            text=content.get("text", ""),
            key_numbers=tuple(tuple(p) for p in content.get("key_numbers", [])),
            figures=tuple(decode(f, folder) for f in descriptor.get("figures", [])),
            data=content.get("data", {}),
            language=content.get("language", "en"),
            meta=content.get("meta", {}),
        )
    if kind == "json":
        if declared == "Verdict":
            content["caveats"] = tuple(content.get("caveats", ()))
            return Verdict(**content)
        return Scalar(**content)
    if kind == "data":
        return Data(declared, content)
    raise StorageError(f"unknown storage kind {kind!r}")


def is_storable(type_name: str) -> bool:
    """Whether this build can store values of a pin type."""
    return (
        type_name in _CLASSES
        or type_name in TABULAR_TYPES
        or type_name == "RecordingSet"
        or ("." in type_name and type_name not in STANDARD_TYPES)
    )
