# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Input structures: how to read a folder of CSV files as a session.

USNEA sessions describe themselves; a folder of CSV files written by another
instrument does not. An *input structure* says what the files are: which
files to read, how they are written, which column is the time and in what
form, which columns are the signal and in what unit, how the files make
recordings, and, if there are any, which columns are environmental readings.

A structure is a small JSON document of its own format,
``trifola-input-structure``, with a revision like every format TRIFOLA
touches (``docs/INPUT_STRUCTURES.md`` describes it key by key). Structures
live in three places, searched in this order:

1. the project, in ``structures/`` (for that project only);
2. the user's own, next to the general settings (for every project);
3. those that come with TRIFOLA.

When a session is imported, the whole structure is copied into the
project's list of sessions: editing or deleting a structure later never
changes how an imported session reads.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from trifola.core import fingerprint, revisions, settings
from trifola.core.revisions import Readability, Revision, RevisionError

FORMAT_NAME = "trifola-input-structure"
FOLDER = "structures"
"""Name of the folder that holds structures, in a project and in the settings."""

BUNDLED = Path(__file__).resolve().parents[1] / "library" / "structures"
"""The structures that come with TRIFOLA."""

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

TIME_UNITS: dict[str, float] = {"s": 1.0, "ms": 1e3, "us": 1e6, "ns": 1e9}
"""Units of a numeric time, and how many make a second."""

SIGNAL_UNITS: dict[str, float] = {
    "V": 1e6,
    "mV": 1e3,
    "uV": 1.0,
    "µV": 1.0,
    "nV": 1e-3,
}
"""Units of a signal column, and the factor that turns them into µV."""

ROLES = (
    "living specimen",
    "shorted input",
    "inert substrate",
    "killed specimen",
    "other",
)
"""The roles a structure may propose (design, section 3)."""


class StructureError(ValueError):
    """A structure that cannot be used, with the reason in words."""


class Place(StrEnum):
    """Where a structure was found."""

    PROJECT = "project"
    USER = "user"
    BUNDLED = "bundled"
    FILE = "file"


class _Model(BaseModel):
    # Unknown keys are kept aside, not refused: a newer minor revision may add
    # them, and a typing slip deserves a warning rather than a refusal.
    model_config = ConfigDict(extra="allow", frozen=True)


class Files(_Model):
    """Which files to read, and how they are written."""

    pattern: str = "*.csv"
    recursive: bool = True
    delimiter: str = Field(default=",", min_length=1, max_length=1)
    decimal: str = Field(default=".", min_length=1, max_length=1)
    encoding: str = "utf-8"
    skip_rows: int = Field(default=0, ge=0)
    comment: str | None = Field(default=None, min_length=1, max_length=1)
    header: bool = True


class Recordings(_Model):
    """How the files make recordings, and what to call them."""

    split: Literal["folder", "subfolder", "file"] = "folder"
    names: dict[str, str] = Field(default_factory=dict)
    roles: dict[str, str] = Field(default_factory=dict)
    organism: str | None = None

    @model_validator(mode="after")
    def _known_roles(self) -> Recordings:
        wrong = sorted(r for r in self.roles.values() if r not in ROLES)
        if wrong:
            raise ValueError(
                f"unknown role(s) {', '.join(map(repr, wrong))}: use one of "
                + ", ".join(ROLES)
            )
        return self


class WallClock(_Model):
    """A column that gives the wall-clock time beside an elapsed time."""

    column: str
    kind: Literal["unix", "datetime"] = "unix"
    unit: Literal["s", "ms", "us", "ns"] = "s"
    format: str | None = None
    zone: str | None = None


class Time(_Model):
    """Where the time of each sample comes from.

    ``unix``: a number of seconds (or ``unit``) since 1970. ``elapsed``: a
    number counted by the instrument from some moment of its own, with the
    wall clock from ``wall_clock`` or ``start``. ``datetime``: a date and
    time written as text. ``rate``: no time column, samples evenly spaced at
    ``rate_sps`` from ``start``.
    """

    kind: Literal["unix", "elapsed", "datetime", "rate"]
    column: str | None = None
    unit: Literal["s", "ms", "us", "ns"] = "s"
    format: str | None = None
    zone: str | None = None
    rate_sps: float | None = Field(default=None, gt=0)
    start: str | None = None
    wall_clock: WallClock | None = None

    @model_validator(mode="after")
    def _complete(self) -> Time:
        if self.kind == "rate":
            if self.rate_sps is None:
                raise ValueError("a time of kind 'rate' needs rate_sps")
        elif not self.column:
            raise ValueError(f"a time of kind {self.kind!r} needs a column")
        if self.wall_clock is not None and self.kind != "elapsed":
            raise ValueError("wall_clock is for a time of kind 'elapsed' only")
        return self


class Signal(_Model):
    """Which columns are the signal, in what unit, and how they combine."""

    columns: tuple[str, ...] = ()
    pattern: str | None = None
    unit: Literal["V", "mV", "uV", "µV", "nV"] = "uV"
    scale: float = 1.0
    combine: Literal["separate", "mean", "difference"] = "separate"

    @model_validator(mode="after")
    def _chosen(self) -> Signal:
        if bool(self.columns) == bool(self.pattern):
            raise ValueError("give the signal either columns or a pattern, not both")
        if self.scale == 0:
            raise ValueError("a scale of zero would erase the signal")
        if self.combine == "difference" and self.columns and len(self.columns) != 2:
            raise ValueError("a difference needs exactly two columns")
        return self

    @property
    def factor(self) -> float:
        """What turns a value of the files into µV."""
        base = SIGNAL_UNITS[self.unit]
        return base if self.scale == 1.0 else base * self.scale


class Segments(_Model):
    """When a pause in the times starts a new continuous stretch."""

    pause_factor: float = Field(default=5.0, gt=1.0)


class Reading(_Model):
    """One environmental column and its unit."""

    column: str
    unit: str


ENVIRONMENT_UNITS: dict[str, tuple[str, ...]] = {
    "temperature_c": ("C", "°C", "F", "°F", "K"),
    "humidity_pct": ("%",),
    "pressure_hpa": ("hPa", "mbar", "Pa", "kPa"),
    "light_lux": ("lux", "lx"),
}
"""Environmental quantities and the units each may be written in."""


class Environment(_Model):
    """Columns that are environmental readings."""

    temperature_c: Reading | None = None
    humidity_pct: Reading | None = None
    pressure_hpa: Reading | None = None
    light_lux: Reading | None = None

    @model_validator(mode="after")
    def _units(self) -> Environment:
        for name, allowed in ENVIRONMENT_UNITS.items():
            reading = getattr(self, name)
            if reading is not None and reading.unit not in allowed:
                raise ValueError(
                    f"{name}: unit {reading.unit!r} is not one of {', '.join(allowed)}"
                )
        return self

    def readings(self) -> dict[str, Reading]:
        """The quantities given, by TRIFOLA's column name."""
        return {
            name: reading
            for name in ENVIRONMENT_UNITS
            if (reading := getattr(self, name)) is not None
        }


class Structure(_Model):
    """A whole input structure."""

    format: str
    revision: str
    name: str
    title: str = ""
    description: str = ""
    files: Files = Field(default_factory=Files)
    recordings: Recordings = Field(default_factory=Recordings)
    time: Time
    signal: Signal
    segments: Segments = Field(default_factory=Segments)
    environment: Environment = Field(default_factory=Environment)
    instrument: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _identity(self) -> Structure:
        if not NAME_PATTERN.match(self.name):
            raise ValueError(
                f"name {self.name!r}: use lower-case letters, digits, '_' and '-'"
            )
        return self

    @property
    def label(self) -> str:
        """The title, or the name when there is no title."""
        return self.title or self.name

    def required_columns(self) -> list[str]:
        """Columns every file must have (the signal pattern aside)."""
        found: list[str] = []
        if self.time.column:
            found.append(self.time.column)
        if self.time.wall_clock is not None:
            found.append(self.time.wall_clock.column)
        found.extend(self.signal.columns)
        return found

    def document(self) -> dict[str, Any]:
        """The structure as plain JSON, as it is stored with a session."""
        return self.model_dump(mode="json", exclude_none=True)

    @property
    def fingerprint(self) -> str:
        """Identifies what the structure says, whatever its layout on disk."""
        return fingerprint.combine(
            [json.dumps(self.document(), sort_keys=True, ensure_ascii=False)]
        )


@dataclass(frozen=True)
class Found:
    """A structure, where it was found, and what reading it noticed."""

    structure: Structure
    place: Place
    path: Path | None
    remarks: tuple[str, ...] = ()
    newer: bool = False


def _unknown_keys(model: BaseModel, where: str = "") -> Iterator[str]:
    """Keys of the document no model field knows, as dotted paths."""
    for key in model.model_extra or {}:
        yield f"{where}{key}"
    for name in type(model).model_fields:
        value = getattr(model, name)
        if isinstance(value, BaseModel):
            yield from _unknown_keys(value, f"{where}{name}.")


def parse(
    document: Any, where: str = "the structure"
) -> tuple[Structure, list[str], bool]:
    """A structure from its JSON document.

    Returns:
        The structure, remarks on keys it does not know, and whether its
        revision is newer than this build's (then unknown keys are expected).

    Raises:
        StructureError: If it is not a structure this build can use.
    """
    if not isinstance(document, dict):
        raise StructureError(f"{where} is not a JSON object")
    if document.get("format") != FORMAT_NAME:
        raise StructureError(
            f"{where} declares format {document.get('format')!r}, not {FORMAT_NAME!r}"
        )
    try:
        revision = Revision.parse(str(document.get("revision")))
    except RevisionError as problem:
        raise StructureError(f"{where}: {problem}") from None
    standing = revisions.readability(revision, revisions.STRUCTURE)
    if standing is Readability.UNKNOWN_MAJOR:
        raise StructureError(
            f"{where} is revision {revision}; this build reads major revision "
            f"{revisions.STRUCTURE.major} only"
        )
    try:
        structure = Structure.model_validate(document)
    except ValidationError as problem:
        details = "; ".join(
            f"{'.'.join(str(p) for p in error['loc']) or 'document'}: {error['msg']}"
            for error in problem.errors()
        )
        raise StructureError(f"{where} is not valid: {details}") from None
    newer = standing is Readability.NEWER_MINOR
    remarks = [
        f"'{key}' is not part of revision {revisions.STRUCTURE} and is ignored"
        for key in _unknown_keys(structure)
    ]
    return structure, remarks, newer


def load(path: Path, place: Place = Place.FILE) -> Found:
    """A structure from a file.

    Raises:
        StructureError: If the file is not a usable structure.
    """
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as problem:
        raise StructureError(f"{path.name} cannot be read: {problem}") from None
    except json.JSONDecodeError as problem:
        raise StructureError(f"{path.name} is not valid JSON: {problem}") from None
    structure, remarks, newer = parse(document, path.name)
    return Found(structure, place, path, tuple(remarks), newer)


def user_folder() -> Path:
    """Where the user's own structures live, beside the general settings."""
    return settings.settings_path().parent / FOLDER


def folders(project: Path | None) -> list[tuple[Place, Path]]:
    """The places searched for structures, in order."""
    places: list[tuple[Place, Path]] = []
    if project is not None:
        places.append((Place.PROJECT, project / FOLDER))
    places.append((Place.USER, user_folder()))
    places.append((Place.BUNDLED, BUNDLED))
    return places


def available(project: Path | None = None) -> tuple[list[Found], list[str]]:
    """Every structure found, the first of each name winning; and the problems.

    A structure hidden by one of the same name earlier in the search is not
    listed; a file that cannot be used is reported, not raised.
    """
    found: dict[str, Found] = {}
    problems: list[str] = []
    for place, folder in folders(project):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.json")):
            try:
                item = load(path, place)
            except StructureError as problem:
                problems.append(f"{place.value}: {problem}")
                continue
            found.setdefault(item.structure.name, item)
    return sorted(found.values(), key=lambda f: f.structure.name), problems


def find(name_or_path: str, project: Path | None = None) -> Found:
    """A structure by name (project, user, bundled), or from a file path.

    Raises:
        StructureError: If there is no such structure, or it cannot be used.
    """
    candidate = Path(name_or_path).expanduser()
    if candidate.suffix == ".json" and candidate.is_file():
        return load(candidate)
    for place, folder in folders(project):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.json")):
            try:
                item = load(path, place)
            except StructureError:
                continue
            if item.structure.name == name_or_path:
                return item
    raise StructureError(
        f"no input structure named {name_or_path!r} in the project, in your own "
        "structures or among those of TRIFOLA"
    )


def save(structure: Structure, folder: Path) -> Path:
    """Write a structure as ``<name>.json`` in a folder, atomically."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{structure.name}.json"
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(structure.document(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
    return path


# ------------------------------------------------------------- management --


def folder_of(place: Place, project: Path | None) -> Path:
    """The folder where structures of a place are written.

    Raises:
        StructureError: For TRIFOLA's own structures, which are never written,
            or the project's when no project is open.
    """
    if place is Place.USER:
        return user_folder()
    if place is Place.PROJECT and project is not None:
        return project / FOLDER
    if place is Place.PROJECT:
        raise StructureError("no project is open")
    raise StructureError("the structures of TRIFOLA cannot be changed: duplicate one")


def store(
    structure: Structure,
    place: Place,
    project: Path | None = None,
    replace_existing: bool = False,
) -> Found:
    """Save a structure in the project or among the user's own.

    Raises:
        StructureError: If one of that name is already there and
            ``replace_existing`` is not set, or the place cannot be written.
    """
    folder = folder_of(place, project)
    path = folder / f"{structure.name}.json"
    if path.exists() and not replace_existing:
        raise StructureError(
            f"a structure named '{structure.name}' is already there: choose "
            "another name"
        )
    return Found(structure, place, save(structure, folder))


def _writable(found: Found) -> Path:
    if found.place not in (Place.PROJECT, Place.USER) or found.path is None:
        raise StructureError(
            "the structures of TRIFOLA cannot be changed: duplicate one"
        )
    return found.path


def remove(found: Found) -> None:
    """Delete a structure of the project or of the user.

    Sessions imported with it keep their own copy and read as before.

    Raises:
        StructureError: For TRIFOLA's own structures.
    """
    _writable(found).unlink(missing_ok=True)


def rename(found: Found, name: str, title: str | None = None) -> Found:
    """Give a structure of the project or of the user another name.

    Raises:
        StructureError: If the name is not valid, is taken in that place, or
            the structure is TRIFOLA's.
    """
    path = _writable(found)
    document = {**found.structure.document(), "name": name}
    if title is not None:
        document["title"] = title
    renamed, _, _ = parse(document, f"'{name}'")
    if renamed.name != found.structure.name and (path.parent / f"{name}.json").exists():
        raise StructureError(f"a structure named '{name}' is already there")
    new_path = save(renamed, path.parent)
    if new_path != path:
        path.unlink(missing_ok=True)
    return Found(renamed, found.place, new_path)


def duplicate(
    found: Found, place: Place, project: Path | None = None, name: str | None = None
) -> Found:
    """A copy of a structure in the project or among the user's own.

    Without a name, ``<name>_copy`` (``_copy_2``… if taken) is used.

    Raises:
        StructureError: If the place cannot be written or the name is taken.
    """
    folder = folder_of(place, project)
    base = name or f"{found.structure.name}_copy"
    chosen, number = base, 2
    while name is None and (folder / f"{chosen}.json").exists():
        chosen, number = f"{base}_{number}", number + 1
    document = {**found.structure.document(), "name": chosen[:64]}
    copy, _, _ = parse(document, f"'{chosen}'")
    return store(copy, place, project)


def export(found: Found, path: Path) -> Path:
    """Write a structure to a file of the user's choosing."""
    path.write_text(
        json.dumps(found.structure.document(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return path
