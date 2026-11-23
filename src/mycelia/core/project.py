"""A MYCELIA project folder and the import of a session into it (design, 4 and 9).

Sessions are linked, never copied: ``sessions.json`` keeps each session's
path, relative to the project, and the fingerprint of every file. Importing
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

from mycelia.core import fingerprint, revisions
from mycelia.core.cache import SampleCache
from mycelia.core.campaign import Campaigns, Match
from mycelia.core.checks import RecordingChecks, run_checks
from mycelia.core.model import Session
from mycelia.core.review import ReviewSheet
from mycelia.core.revisions import Revision
from mycelia.core.usnea import READER_VERSION, read_session
from mycelia.core.usnea.reader import GAPS, MANIFEST

PROJECT_FORMAT = "mycelia-project"
SESSIONS_FORMAT = "mycelia-sessions"

FOLDERS = (
    "reviews",
    "patches",
    "presets",
    "nodes",
    "results",
    "cache",
    "logs",
    "exports",
)
GITIGNORE = "cache/\nlogs/\n"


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
                f"{folder} has no project.json: it is not a MYCELIA project"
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

    def import_session(self, path: Path, when: datetime | None = None) -> ImportReport:
        """Read, check and link a session; propose sheets and campaigns.

        Raises:
            mycelia.core.usnea.SessionReadError: If the session must not be read.
        """
        session = read_session(path)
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


def _relative(target: Path, base: Path) -> str:
    """``target`` relative to ``base``, with ``/``; absolute if on another drive."""
    try:
        return Path(os.path.relpath(target, base)).as_posix()
    except ValueError:  # different drives, on Windows only
        return target.as_posix()


def _file_fingerprints(session: Session) -> dict[str, str]:
    """Fingerprints of the files that determine what the reader returns."""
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
    """The fingerprint of one recording: reader, manifest, gaps and its samples."""
    manifest_node = session.manifest.node(node)
    own = list(manifest_node.files) if manifest_node else []
    parts = [f"reader {READER_VERSION}", f"node {node}"]
    for name in [MANIFEST, GAPS, *own]:
        parts.append(f"{name}={files.get(name, 'absent')}")
    return fingerprint.combine(parts)
