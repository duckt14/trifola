# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""A TRIFOLA project folder and the import of a session into it (design, 4 and 9).

Sessions are linked, never copied: ``sessions.json`` keeps each session's
path, relative to the project, and the fingerprint of every file. A session
is either a USNEA session or a folder of CSV files read with an input
structure (:mod:`trifola.core.structure`); for the latter the whole structure
is kept in ``sessions.json``, so the session always reads as it was imported.
Importing
reads the session, runs the checks, stores a Parquet copy of each recording
in the cache, proposes a review sheet for each recording that has none, and
proposes the campaign each recording belongs to. Nothing is confirmed on the
user's behalf.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from trifola.core import fingerprint, package, revisions, station, tables
from trifola.core.cache import SampleCache
from trifola.core.campaign import Campaigns, Match
from trifola.core.checks import RecordingChecks, run_checks
from trifola.core.model import Session
from trifola.core.organisms import Organism, OrganismError, Organisms
from trifola.core.review import ReviewError, ReviewSheet
from trifola.core.revisions import Revision
from trifola.core.structure import Found, Place, Structure, StructureError, parse
from trifola.core.usnea import READER_VERSION, read_session, reopen_session
from trifola.core.usnea.reader import GAPS, MANIFEST

PROJECT_FORMAT = "trifola-project"
SESSIONS_FORMAT = "trifola-sessions"
IMPORT_FORMAT = "trifola-import"
IMPORT_RECORD = "import.json"
"""Name of the import record, next to the session's review sheets."""

FOLDERS = (
    "reviews",
    "patches",
    "presets",
    "nodes",
    "results",
    "cache",
    "logs",
    "exports",
    "structures",
)
GITIGNORE = "cache/\nlogs/\n"
RECEIVED = "received"
"""Where packages received as a ``.zip`` are unpacked, inside the project."""


class ProjectError(ValueError):
    """A folder that is not a project, or a project file that cannot be read."""


class SheetState(StrEnum):
    """What importing did with a recording's review sheet."""

    PROPOSED = "proposed"
    """No sheet existed: one was proposed."""

    KEPT = "kept"
    """A sheet for the same data existed and was left untouched."""

    REPROPOSED = "reproposed"
    """The data changed since the sheet was made: the old sheet was kept
    aside and a new one proposed."""


class SessionStatus(StrEnum):
    """Whether a linked session is where the project expects it, unchanged."""

    FOUND = "found"
    MISSING = "missing"
    CHANGED = "changed"


@dataclass(frozen=True)
class SessionCheck:
    """The state of one linked session's files."""

    name: str
    status: SessionStatus
    folder: Path
    changed: tuple[str, ...] = ()


@dataclass(frozen=True)
class RecordingImport:
    """What importing found and did for one recording."""

    node: int
    fingerprint: str
    checks: RecordingChecks
    sheet: ReviewSheet
    sheet_state: SheetState
    cached: bool


@dataclass(frozen=True)
class ImportReport:
    """The outcome of :meth:`Project.import_session`."""

    session: Session
    recordings: tuple[RecordingImport, ...]
    campaign_matches: tuple[Match, ...]
    changed_files: tuple[str, ...] = ()
    first_import: bool = True


def _write_json(path: Path, document: dict[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def _read_json(path: Path, expected: str, known: Revision) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as problem:
        raise ProjectError(f"cannot read {path.name}: {problem}") from None
    if not isinstance(document, dict) or document.get("format") != expected:
        raise ProjectError(f"{path.name} is not a {expected} file")
    found = Revision.parse(str(document.get("revision")))
    if not revisions.is_readable(found, known):
        raise ProjectError(
            f"{path.name} is revision {found}; this build reads {known.major}.x"
        )
    return document


class Project:
    """An open project folder."""

    def __init__(self, folder: Path, manifest: dict[str, Any]) -> None:
        self.folder = folder
        self.manifest = manifest

    # ------------------------------------------------------------ open --

    @classmethod
    def create(
        cls,
        folder: Path,
        name: str | None = None,
        when: datetime | None = None,
        adopt: bool = False,
    ) -> Project:
        """Create a new project in an empty (or absent) folder.

        With ``adopt``, a folder that already holds other files (data, for
        example) may become a project: its files are left untouched, and the
        project's own files and folders are added next to them.
        """
        if folder.exists() and any(folder.iterdir()) and not adopt:
            raise ProjectError(f"{folder} is not empty")
        if (folder / "project.json").exists():
            raise ProjectError(f"{folder} is already a project")
        folder.mkdir(parents=True, exist_ok=True)
        for sub in FOLDERS:
            (folder / sub).mkdir(exist_ok=True)
        manifest: dict[str, Any] = {
            "format": PROJECT_FORMAT,
            "revision": str(revisions.PROJECT),
            "name": name or folder.name,
            "created_at": (when or datetime.now(UTC))
            .astimezone(UTC)
            .isoformat(timespec="seconds"),
            "environment": None,
            "settings": {},
        }
        _write_json(folder / "project.json", manifest)
        _write_json(
            folder / "sessions.json",
            {
                "format": SESSIONS_FORMAT,
                "revision": str(revisions.SESSIONS),
                "sessions": [],
            },
        )
        Campaigns().save(folder / "campaigns.json")
        if not (folder / ".gitignore").exists():  # an adopted folder may have one
            (folder / ".gitignore").write_text(GITIGNORE, encoding="utf-8")
        return cls(folder, manifest)

    @classmethod
    def open(cls, folder: Path) -> Project:
        """Open an existing project."""
        path = folder / "project.json"
        if not path.is_file():
            raise ProjectError(
                f"{folder} has no project.json: it is not a TRIFOLA project"
            )
        manifest = _read_json(path, PROJECT_FORMAT, revisions.PROJECT)
        for sub in FOLDERS:
            (folder / sub).mkdir(exist_ok=True)
        return cls(folder, manifest)

    @classmethod
    def open_or_create(cls, folder: Path, adopt: bool = False) -> Project:
        """Open the project, creating it if the folder is absent or empty.

        With ``adopt``, a non-empty folder without a project becomes one.
        """
        if (folder / "project.json").is_file():
            return cls.open(folder)
        return cls.create(folder, adopt=adopt)

    # ----------------------------------------------------------- places --

    @property
    def name(self) -> str:
        """The project's name."""
        return str(self.manifest.get("name", self.folder.name))

    @property
    def cache(self) -> SampleCache:
        """The Parquet copies of the samples."""
        return SampleCache(self.folder / "cache" / "samples")

    def review_path(self, session: str, node: int) -> Path:
        """Where the review sheet of a recording lives."""
        return self.folder / "reviews" / session / f"node_{node:02d}.json"

    def sessions(self) -> list[dict[str, Any]]:
        """The entries of ``sessions.json``."""
        document = _read_json(
            self.folder / "sessions.json", SESSIONS_FORMAT, revisions.SESSIONS
        )
        return list(document.get("sessions", []))

    def campaigns(self) -> Campaigns:
        """The project's campaigns."""
        return Campaigns.load(self.folder / "campaigns.json")

    def session_path(self, entry: dict[str, Any]) -> Path:
        """The absolute folder of a linked session."""
        return (self.folder / str(entry["path"])).resolve()

    # ----------------------------------------------------------- import --

    def import_session(
        self,
        path: Path,
        when: datetime | None = None,
        structure: Found | Structure | None = None,
        name: str | None = None,
    ) -> ImportReport:
        """Read, check and link a session; propose sheets and campaigns.

        Args:
            path: A USNEA session, a folder of the monitoring station's
                days (:mod:`trifola.core.station`), or a folder of CSV files.
            when: The moment of the import (for tests); now if not given.
            structure: How to read a folder of CSV files; ``None`` for a USNEA
                session.
            name: The session's name in the project, for a folder read with a
                structure or a station folder; the folder's name if not given.

        Raises:
            trifola.core.usnea.SessionReadError: If the session must not be read.
        """
        if structure is None:
            if package.looks_like(Path(path)):
                try:
                    session = package.read_package_session(path, name)
                except package.PackageError as problem:
                    raise ProjectError(str(problem)) from None
            elif not (Path(path) / MANIFEST).is_file() and station.looks_like(
                Path(path)
            ):
                session = station.read_station_session(path, name)
            else:
                session = read_session(path)
        else:
            found = (
                structure
                if isinstance(structure, Found)
                else Found(structure, place=Place.FILE, path=None)
            )
            session = tables.read_table_session(
                path, found.structure, name, found.remarks, found.newer
            )
        files = _file_fingerprints(session)
        entries = self.sessions()
        previous = next((e for e in entries if e["name"] == session.name), None)
        changed = tuple(
            sorted(
                name
                for name, fp in files.items()
                if previous is not None
                and previous.get("files", {}).get(name) not in (None, fp)
            )
        )

        all_checks = run_checks(session)
        recordings: list[RecordingImport] = []
        prints: dict[str, str] = {}
        for number, recording in sorted(session.recordings.items()):
            stamp = recording_fingerprint(session, number, files)
            prints[str(number)] = stamp
            cached = self.cache.has(stamp)
            if not cached:
                self.cache.store(stamp, recording.samples)
            sheet, state = self._sheet(
                session.name, number, stamp, all_checks[number], when
            )
            recordings.append(
                RecordingImport(number, stamp, all_checks[number], sheet, state, cached)
            )

        readings: dict[str, str] = {}
        if session.origin is not None:
            for number, series in sorted(session.environment.items()):
                stamp = environment_fingerprint(session, number, files)
                readings[str(number)] = stamp
                if not self.cache.has(stamp):
                    self.cache.store_environment(stamp, series.data)

        self._write_import_record(session, all_checks, when)

        campaigns = self.campaigns()
        matches = tuple(campaigns.propose(session))
        for match in matches:
            campaigns = campaigns.apply(match, confirmed=False)
        campaigns.save(self.folder / "campaigns.json")

        entry = {
            "name": session.name,
            "path": _relative(session.path.resolve(), self.folder.resolve()),
            "revision": str(session.revision),
            "files": files,
            "recordings": prints,
            "imported_at": (when or datetime.now(UTC))
            .astimezone(UTC)
            .isoformat(timespec="seconds"),
        }
        if session.origin is not None:
            entry["importer"] = session.origin.importer
            entry["structure"] = session.origin.document
            entry["environment"] = readings
        others = [e for e in entries if e["name"] != session.name]
        _write_json(
            self.folder / "sessions.json",
            {
                "format": SESSIONS_FORMAT,
                "revision": str(revisions.SESSIONS),
                "sessions": sorted([*others, entry], key=lambda e: str(e["name"])),
            },
        )
        return ImportReport(
            session, tuple(recordings), matches, changed, first_import=previous is None
        )

    def import_package(
        self, folder: Path, when: datetime | None = None
    ) -> list[ImportReport]:
        """Import every session of an open package, with what it says of them.

        ``folder`` may also be the package's ``.zip``: it is unpacked first
        into the project's ``received`` folder, and imported from there.

        The package is checked first. Each session is imported under its name
        in the package; the judgements of its review sheets (role, settling,
        excluded windows, note) are proposed in the new sheets, each saying
        who decided it and when, to be confirmed or changed here; the
        organisms' descriptions fill those this project does not have yet.

        Raises:
            ProjectError: If the folder is not a package, it changed since it
                was written, or a session of the same name came from
                elsewhere.
        """
        folder = Path(folder)
        try:
            if package.is_archive(folder):
                folder = package.unpack(folder, self.folder / RECEIVED)
            names = package.sessions_in(folder)
            package.check(folder)
        except package.PackageError as problem:
            raise ProjectError(str(problem)) from None
        known = {str(e["name"]): e for e in self.sessions()}
        clashes = [
            n
            for n in names
            if n in known
            and not (
                _importer(known[n]) == package.IMPORTER
                and self.session_path(known[n]).resolve() == folder.resolve()
            )
        ]
        if clashes:
            raise ProjectError(
                "this project already has a session named "
                + ", ".join(repr(c) for c in clashes)
                + ", not from this package: rename it before importing"
            )
        reports = []
        for name in names:
            report = self.import_session(folder, when, name=name)
            reports.append(report)
            given = package.judgements(folder, name)
            for item in report.recordings:
                if item.sheet_state == SheetState.KEPT:
                    continue  # a sheet kept from an earlier import is the user's
                values = given.get(item.node)
                if values is None:
                    continue
                values.setdefault("excluded", [])
                sheet = item.sheet
                for field in ("role", "transient_s", "excluded", "note"):
                    if field not in values:
                        continue
                    current = sheet.current.fields[field].value
                    wanted = values[field]
                    if field == "excluded":
                        wanted = [list(w) for w in wanted]
                        current = [list(w) for w in current]
                    if wanted == current and field not in values.get("by_person", ()):
                        continue  # the checks here agree with the checks there
                    said = values["said"].get(field, "")
                    sheet = sheet.correct(
                        field,
                        wanted,
                        reason="as in the shared package"
                        + (f", {said}" if said else ""),
                        when=when,
                    )
                self.save_sheet(sheet)
        organisms = self.organisms()
        campaigns = self.campaigns()
        for row in package.organisms(folder):
            name = row.get("organism", "")
            if campaigns.get(name) is None or organisms.get(name).complete:
                continue
            values = {
                k: row.get(k, "")
                for k in (
                    "kind",
                    "scientific_name",
                    "description",
                    "common_name",
                    "electrode_material",
                    "electrode_placement",
                    "substrate",
                    "origin",
                    "conditions",
                    "notes",
                )
            }
            try:
                organism = Organism(
                    name,
                    unidentified=row.get("unidentified") == "yes",
                    updated_at=row.get("described_at", ""),
                    **values,
                )
            except OrganismError:
                continue
            organisms = organisms.put(organism)
        self.save_organisms(organisms)
        return reports

    def import_again(self, name: str, when: datetime | None = None) -> ImportReport:
        """Import a linked session again, as it was imported the first time.

        A folder of CSV files is read with the structure stored for it, under
        the same name.

        Raises:
            ProjectError: If the project has no such session.
            trifola.core.usnea.SessionReadError: If it must not be read.
        """
        entry = self.entry(name)
        structure = _structure_of(entry)
        folder = self.session_path(entry)
        if _importer(entry) in (station.IMPORTER, package.IMPORTER):
            return self.import_session(folder, when, name=name)
        if structure is None:
            return self.import_session(folder, when)
        return self.import_session(folder, when, structure, name)

    def _write_import_record(
        self,
        session: Session,
        checks: dict[int, RecordingChecks],
        when: datetime | None,
    ) -> None:
        folder = self.folder / "reviews" / session.name
        folder.mkdir(parents=True, exist_ok=True)
        _write_json(
            folder / IMPORT_RECORD,
            {
                "format": IMPORT_FORMAT,
                "revision": str(revisions.IMPORT),
                "session": session.name,
                "session_revision": str(session.revision),
                "read_at": _stamp(when),
                "notices": [
                    {
                        "code": n.code,
                        "severity": n.severity.value,
                        "message": n.message,
                        "node": n.node,
                        "file": n.file,
                        "rule": n.rule,
                    }
                    for n in session.notices
                ],
                "labels": {
                    str(node): {
                        "organism": recording.organism,
                        "point": recording.point,
                        "mac": recording.mac,
                    }
                    for node, recording in sorted(session.recordings.items())
                },
                "recordings": {
                    str(node): [
                        {
                            "check": r.check,
                            "title": r.title,
                            "status": r.status.value,
                            "summary": r.summary,
                            "evidence": _plain(r.evidence),
                            "notices": list(r.notices),
                        }
                        for r in result.results
                    ]
                    for node, result in sorted(checks.items())
                },
            },
        )

    def _sheet(
        self,
        session: str,
        node: int,
        stamp: str,
        checks: RecordingChecks,
        when: datetime | None,
    ) -> tuple[ReviewSheet, SheetState]:
        path = self.review_path(session, node)
        if path.is_file():
            existing = ReviewSheet.load(path)
            if existing.fingerprint == stamp:
                return existing, SheetState.KEPT
            aside = path.with_name(
                f"{path.stem}.{existing.fingerprint.removeprefix(fingerprint.PREFIX)[:12]}.json"
            )
            path.replace(aside)
            sheet = ReviewSheet.propose(session, stamp, checks, when)
            sheet.save(path)
            return sheet, SheetState.REPROPOSED
        sheet = ReviewSheet.propose(session, stamp, checks, when)
        sheet.save(path)
        return sheet, SheetState.PROPOSED

    # ------------------------------------------------- what the interface reads --

    @property
    def description(self) -> str:
        """The project's description, free text."""
        return str(self.manifest.get("description", ""))

    def set_description(self, text: str) -> None:
        """Change the description and save ``project.json``."""
        self.manifest = {**self.manifest, "description": text}
        _write_json(self.folder / "project.json", self.manifest)

    def import_settings(self, name: str) -> tuple[Path, Structure] | None:
        """Where a session was read from, and with which input structure.

        ``None`` for a session that describes itself (a USNEA session, a
        station folder, an open package): there is nothing to correct in how
        it was read.

        Raises:
            ProjectError: If the project has no such session, or its stored
                structure can no longer be used.
        """
        entry = self.entry(name)
        found = _structure_of(entry)
        if found is None:
            return None
        return self.session_path(entry), found

    def entry(self, name: str) -> dict[str, Any]:
        """The ``sessions.json`` entry of a session.

        Raises:
            ProjectError: If the project has no such session.
        """
        found = next((e for e in self.sessions() if e["name"] == name), None)
        if found is None:
            raise ProjectError(f"the project has no session '{name}'")
        return found

    def import_record(self, session: str) -> dict[str, Any] | None:
        """The notices and checks of a session's last import, if recorded."""
        path = self.folder / "reviews" / session / IMPORT_RECORD
        if not path.is_file():
            return None
        return _read_json(path, IMPORT_FORMAT, revisions.IMPORT)

    def verify_session(self, name: str) -> SessionCheck:
        """Whether a linked session is still where it was, with the same files."""
        entry = self.entry(name)
        folder = self.session_path(entry)
        if not _is_session(folder, entry):
            return SessionCheck(name, SessionStatus.MISSING, folder)
        changed = _differing(
            folder,
            entry.get("files", {}),
            _structure_of(entry),
            _importer(entry) == station.IMPORTER,
        )
        status = SessionStatus.CHANGED if changed else SessionStatus.FOUND
        return SessionCheck(name, status, folder, changed)

    def relink_session(self, name: str, folder: Path) -> None:
        """Point a session that was moved to its new folder.

        The files are recognised by their fingerprints, not by their names:
        the session is relinked only if every file is the same.

        Raises:
            ProjectError: If the folder does not hold the same files.
        """
        entry = self.entry(name)
        if not _is_session(folder, entry):
            what = {
                "usnea": "a USNEA session",
                station.IMPORTER: "a folder of the station's days",
                package.IMPORTER: "the open package the session came from",
            }.get(_importer(entry), "a folder of the session's CSV files")
            raise ProjectError(f"{folder} is not {what}")
        changed = _differing(
            folder,
            entry.get("files", {}),
            _structure_of(entry),
            _importer(entry) == station.IMPORTER,
        )
        if changed:
            raise ProjectError(
                f"{folder} does not hold the same files: {', '.join(changed)} differ"
            )
        entries = self.sessions()
        for item in entries:
            if item["name"] == name:
                item["path"] = _relative(folder.resolve(), self.folder.resolve())
        _write_json(
            self.folder / "sessions.json",
            {
                "format": SESSIONS_FORMAT,
                "revision": str(revisions.SESSIONS),
                "sessions": entries,
            },
        )

    def open_session(self, name: str) -> Session:
        """A linked session, with its samples from the cache when possible.

        The caller should have checked :meth:`verify_session`: the cached
        tables are those of the files as they were at import. If any table is
        missing from the cache, the session is read in full again.
        """
        entry = self.entry(name)
        folder = self.session_path(entry)
        structure = _structure_of(entry)
        kind = _importer(entry)
        zone = str((entry.get("structure") or {}).get("zone", station.DEFAULT_ZONE))

        def again() -> Session:
            if kind == station.IMPORTER:
                return station.read_station_session(folder, name, zone)
            if kind == package.IMPORTER:
                return package.read_package_session(folder, name)
            if structure is None:
                return read_session(folder)
            return tables.read_table_session(folder, structure, name)

        samples = {}
        for node, stamp in entry.get("recordings", {}).items():
            table = self.cache.load(stamp)
            if table is None:
                return again()
            samples[int(node)] = table
        if kind == "usnea":
            return reopen_session(folder, samples)
        readings = {}
        for node, stamp in entry.get("environment", {}).items():
            frame = self.cache.load_environment(stamp)
            if frame is None:
                return again()
            readings[int(node)] = frame
        if kind == station.IMPORTER:
            return station.reopen_station_session(folder, name, zone, samples, readings)
        if kind == package.IMPORTER:
            return package.read_package_session(folder, name, samples, readings)
        assert structure is not None
        return tables.reopen_table_session(folder, structure, name, samples, readings)

    def sheet(self, session: str, node: int) -> ReviewSheet | None:
        """The review sheet of a recording, if any."""
        path = self.review_path(session, node)
        if not path.is_file():
            return None
        try:
            return ReviewSheet.load(path)
        except ReviewError:
            return None

    def save_sheet(self, sheet: ReviewSheet) -> None:
        """Write a review sheet where it belongs."""
        sheet.save(self.review_path(sheet.session, sheet.node))

    def save_campaigns(self, campaigns: Campaigns) -> None:
        """Write ``campaigns.json``."""
        campaigns.save(self.folder / "campaigns.json")

    def organisms(self) -> Organisms:
        """What each campaign records (a project of an older build has none)."""
        return Organisms.load(self.folder / "organisms.json")

    def save_organisms(self, organisms: Organisms) -> None:
        """Write ``organisms.json``."""
        organisms.save(self.folder / "organisms.json")

    def describe(self, campaign: str, **values: Any) -> Organism:
        """Write some fields of a campaign's description, and return it.

        Raises:
            trifola.core.organisms.OrganismError: If there is no such
                campaign, or a field or kind is unknown.
        """
        if self.campaigns().get(campaign) is None:
            raise OrganismError(f"there is no campaign {campaign!r}")
        organisms = self.organisms()
        organism = organisms.get(campaign).changed(**values)
        self.save_organisms(organisms.put(organism))
        return organism

    def runs(self, limit: int = 50) -> list[dict[str, Any]]:
        """The records of the latest runs, newest first."""
        records: list[dict[str, Any]] = []
        for path in sorted((self.folder / "logs").glob("run_*.json"), reverse=True):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(record, dict):
                records.append({**record, "path": str(path)})
            if len(records) >= limit:
                break
        return records

    def results(self) -> list[Path]:
        """Every document a run has fixed in ``results/``, newest run first."""
        found = [
            p
            for p in (self.folder / "results").rglob("*.md")
            if p.is_file() and not any(part.startswith(".") for part in p.parts)
        ]
        return sorted(found, key=lambda p: (p.parent.parent.name, str(p)), reverse=True)


def _stamp(when: datetime | None) -> str:
    return (when or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds")


def _plain(value: Any) -> Any:
    """Evidence as plain JSON: numpy numbers and tuples made ordinary."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    if hasattr(value, "item") and callable(value.item):
        return value.item()
    if isinstance(value, float) and value != value:
        return None
    return value


def _importer(entry: dict[str, Any]) -> str:
    """``"usnea"``, ``"csv"`` or ``"station"``: how a session was imported."""
    return str(entry.get("importer", "usnea"))


def _structure_of(entry: dict[str, Any]) -> Structure | None:
    """The input structure a session was imported with.

    ``None`` for a USNEA session and for a station folder, which describe
    themselves.

    Raises:
        ProjectError: If the stored structure can no longer be used.
    """
    if _importer(entry) in ("usnea", station.IMPORTER, package.IMPORTER):
        return None
    try:
        structure, _, _ = parse(entry.get("structure"), f"session {entry['name']}")
    except StructureError as problem:
        raise ProjectError(str(problem)) from None
    return structure


def _is_session(folder: Path, entry: dict[str, Any]) -> bool:
    """Whether a folder holds the kind of session the entry is."""
    kind = _importer(entry)
    if kind == "usnea":
        return (folder / MANIFEST).is_file()
    if kind == station.IMPORTER:
        return station.looks_like(folder)
    if kind == package.IMPORTER:
        return package.looks_like(folder)
    return folder.is_dir()


def _differing(
    folder: Path,
    files: dict[str, str],
    structure: Structure | None = None,
    station_folder: bool = False,
) -> tuple[str, ...]:
    """The files whose content is not what the fingerprints say.

    For a folder read with a structure, or a station folder, a file that
    would now be read and was not there at import counts as changed too.
    """
    changed = []
    for name, stamp in sorted(files.items()):
        path = folder / name
        if not path.is_file() or fingerprint.of_file(path) != stamp:
            changed.append(name)
    if structure is not None and folder.is_dir():
        changed += [
            n for n in tables.matching_files(folder, structure) if n not in files
        ]
    if station_folder and folder.is_dir():
        changed += [n for n in station.files_of(folder) if n not in files]
    return tuple(sorted(changed))


def _relative(target: Path, base: Path) -> str:
    """``target`` relative to ``base``, with ``/``; absolute if on another drive."""
    try:
        return Path(os.path.relpath(target, base)).as_posix()
    except ValueError:  # different drives, on Windows only
        return target.as_posix()


def _file_fingerprints(session: Session) -> dict[str, str]:
    """Fingerprints of the files that determine what the reader returns."""
    if session.importer == package.IMPORTER:
        names = package.files_of(session.path, session.name)
        return {n: fingerprint.of_file(session.path / n) for n in names}
    if session.manifest is None:
        names = sorted({f for r in session.recordings.values() for f in r.files})
        return {n: fingerprint.of_file(session.path / n) for n in names}
    names = [MANIFEST, GAPS, "ambiente.csv", "diario.jsonl"]
    for node in session.manifest.organism_nodes:
        names.extend(node.files)
    result: dict[str, str] = {}
    for name in sorted(set(names)):
        path = session.path / name
        if path.is_file():
            result[name] = fingerprint.of_file(path)
    return result


def recording_fingerprint(session: Session, node: int, files: dict[str, str]) -> str:
    """The fingerprint of one recording: reader, manifest, gaps and its samples.

    For a folder read with an input structure: reader, structure and files.
    """
    if session.manifest is None:
        return _table_fingerprint(session, node, files, "samples")
    manifest_node = session.manifest.node(node)
    own = list(manifest_node.files) if manifest_node else []
    parts = [f"reader {READER_VERSION}", f"node {node}"]
    for name in [MANIFEST, GAPS, *own]:
        parts.append(f"{name}={files.get(name, 'absent')}")
    return fingerprint.combine(parts)


def environment_fingerprint(session: Session, node: int, files: dict[str, str]) -> str:
    """The fingerprint of the environmental readings of a structure-read session."""
    return _table_fingerprint(session, node, files, "environment")


def _table_fingerprint(
    session: Session, node: int, files: dict[str, str], what: str
) -> str:
    assert session.origin is not None
    structure = fingerprint.combine(
        [json.dumps(session.origin.document, sort_keys=True, ensure_ascii=False)]
    )
    parts = [
        f"table reader {tables.READER_VERSION}",
        f"structure {structure}",
        f"{what} {node}",
    ]
    own = (
        session.recordings[node].files if node in session.recordings else sorted(files)
    )
    parts += [f"{name}={files.get(name, 'absent')}" for name in own]
    return fingerprint.combine(parts)
