# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Open packages: recordings anyone can read, without MYCELIA.

Whoever receives a package needs neither the instrument nor the input
structure that read it: the signals are written in physical units, in plain
tables, and described in Croissant 1.1 (JSON-LD on Schema.org), with a README
in plain words and a SHA-256 fingerprint for every file. ``docs/SHARING.md``
describes the package file by file.

What leaves is decided by the person sharing:

* the **licence**: CC BY 4.0 (whoever uses the data cites it) or CC0 (no
  condition);
* the **place**: none (the default), in words only, about 10 km, about
  1 km, or exact;
* every **name and note**: :func:`shared_texts` lists each one, and the plan
  can replace or remove it (:attr:`SharePlan.texts`);
* the **original files**, as provenance: only if asked, and then as they
  are, names and notes included.

What the organisms are and how the electrodes touch them must be described
(:mod:`mycelia.core.organisms`): :func:`problems` says what is missing.

The judgements of the review sheets (roles, settling, excluded windows,
notes) travel apart from the data, in ``annotations.csv`` and
``excluded_windows.csv``, each saying who decided it (the checks, or a
person), when, and why: whoever receives the package can accept them or
decide otherwise.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from mycelia import __version__
from mycelia.core import revisions
from mycelia.core.model import CLOCK_COLUMN, Session
from mycelia.core.model import Recording as CoreRecording
from mycelia.core.organisms import KIND_TITLES, MISSING_WORDS, Organism
from mycelia.core.project import Project, ProjectError
from mycelia.engine.sessions import instrument_of, segment_index

PACKAGE_FORMAT = "mycelia-package"
"""The ``format`` of ``mycelia-package.json``, the marker MYCELIA reads."""

MARKER = "mycelia-package.json"
CHECKSUMS = "SHA256SUMS"
CROISSANT = "croissant.json"
CONFORMS_TO = "http://mlcommons.org/croissant/1.1"

CONTEXT: dict[str, Any] = {
    "@language": "en",
    "@vocab": "https://schema.org/",
    "arrayShape": "cr:arrayShape",
    "citeAs": "cr:citeAs",
    "column": "cr:column",
    "conformsTo": "dct:conformsTo",
    "containedIn": "cr:containedIn",
    "cr": "http://mlcommons.org/croissant/",
    "rai": "http://mlcommons.org/croissant/RAI/",
    "data": {"@id": "cr:data", "@type": "@json"},
    "dataType": {"@id": "cr:dataType", "@type": "@vocab"},
    "dct": "http://purl.org/dc/terms/",
    "equivalentProperty": "cr:equivalentProperty",
    "examples": {"@id": "cr:examples", "@type": "@json"},
    "extract": "cr:extract",
    "field": "cr:field",
    "fileProperty": "cr:fileProperty",
    "fileObject": "cr:fileObject",
    "fileSet": "cr:fileSet",
    "format": "cr:format",
    "includes": "cr:includes",
    "isArray": "cr:isArray",
    "isLiveDataset": "cr:isLiveDataset",
    "jsonPath": "cr:jsonPath",
    "key": "cr:key",
    "md5": "cr:md5",
    "parentField": "cr:parentField",
    "path": "cr:path",
    "prov": "http://www.w3.org/ns/prov#",
    "recordSet": "cr:recordSet",
    "references": "cr:references",
    "regex": "cr:regex",
    "repeated": "cr:repeated",
    "replace": "cr:replace",
    "samplingRate": "cr:samplingRate",
    "sc": "https://schema.org/",
    "separator": "cr:separator",
    "source": "cr:source",
    "subField": "cr:subField",
    "transform": "cr:transform",
}
"""The JSON-LD context of Croissant 1.1, with PROV-O for the provenance."""


@dataclass(frozen=True)
class Licence:
    """A licence a package can carry."""

    key: str
    title: str
    url: str
    words: str
    """What it allows and asks, in one sentence for people."""


LICENCES = {
    "cc-by-4.0": Licence(
        "cc-by-4.0",
        "Creative Commons Attribution 4.0 International (CC BY 4.0)",
        "https://creativecommons.org/licenses/by/4.0/",
        "Anyone may copy, share, adapt and build on these data, for any purpose, "
        "as long as they credit the authors.",
    ),
    "cc0-1.0": Licence(
        "cc0-1.0",
        "Creative Commons Zero 1.0 Universal (CC0 1.0): public domain",
        "https://creativecommons.org/publicdomain/zero/1.0/",
        "The authors waive every right they can: anyone may use these data for "
        "any purpose, without asking and without credit (citing them is still "
        "good practice).",
    ),
}
"""The licences offered: one asks for credit, one asks for nothing."""

PLACE_LEVELS = ("none", "words", "10km", "1km", "exact")
"""How precisely the place is shared, from not at all to exactly."""

PLACE_WORDS = {
    "none": "not shared",
    "words": "in words only (a region or a country)",
    "10km": "to about 10 km",
    "1km": "to about 1 km",
    "exact": "exactly",
}
"""How each level of the place is said to people."""

DECIMALS = {"10km": 1, "1km": 2}
"""Decimal places of a coordinate kept at each rounded level (0.1° of
latitude is about 11 km, 0.01° about 1.1 km)."""

FORMATS = ("csv", "parquet")
"""How the signals can be written: CSV (opens anywhere), Parquet (compact)."""

CHUNK = 200_000
"""Rows written at a time, so that long recordings never wait in memory twice."""

TEXT_FIELDS = (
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
"""The fields of an organism's description that are free text."""

ORGANISM_FIELD_WORDS = {
    "scientific_name": "scientific name",
    "description": "description",
    "common_name": "common name",
    "electrode_material": "what the electrodes are made of",
    "electrode_placement": "where the electrodes touch it",
    "substrate": "substrate or medium",
    "origin": "where it comes from",
    "conditions": "conditions",
    "notes": "notes",
}
"""How each field of an organism's description is named to people."""

ENVIRONMENT_READINGS = ("temperature_c", "humidity_pct", "pressure_hpa", "light_lux")
"""The environmental readings a package can hold, in this order."""


class SharingError(ValueError):
    """A package that cannot be written, or a file that is not a package."""


@dataclass(frozen=True)
class Author:
    """A person who made the data, as they want to be credited."""

    name: str
    identifier: str = ""
    """An ORCID (https://orcid.org/...) or another link that identifies them."""

    @classmethod
    def parse(cls, text: str) -> Author:
        """``Name`` or ``Name <https://orcid.org/0000-...>``."""
        found = re.fullmatch(r"\s*(.*?)\s*(?:<\s*([^>]*)\s*>)?\s*", text)
        name, identifier = (
            (found.group(1), found.group(2) or "") if found else (text, "")
        )
        return cls(name.strip(), identifier.strip())


@dataclass(frozen=True)
class Place:
    """Where the recordings were made, and how precisely to say it."""

    level: str = "none"
    name: str = ""
    """In words: a region, a country, a town. Shared at every level but none."""
    latitude: float | None = None
    longitude: float | None = None

    def shared(self) -> dict[str, Any] | None:
        """The place as it leaves: ``None``, a name, or rounded coordinates."""
        if self.level == "none":
            return None
        found: dict[str, Any] = {"@type": "sc:Place"}
        if self.name.strip():
            found["name"] = self.name.strip()
        if (
            self.level in ("10km", "1km", "exact")
            and self.latitude is not None
            and self.longitude is not None
        ):
            digits = DECIMALS.get(self.level)
            latitude, longitude = self.latitude, self.longitude
            if digits is not None:
                latitude, longitude = (
                    _rounded(latitude, digits),
                    _rounded(longitude, digits),
                )
            found["geo"] = {
                "@type": "sc:GeoCoordinates",
                "latitude": latitude,
                "longitude": longitude,
            }
        return found


def _rounded(value: float, digits: int) -> float:
    """Rounded half away from zero, as people round: 7.55 to 7.6, not 7.5."""
    step = Decimal(1).scaleb(-digits)
    return float(Decimal(str(value)).quantize(step, rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class SharePlan:
    """What to share, and how."""

    title: str
    authors: tuple[Author, ...]
    licence: str = "cc-by-4.0"
    sessions: tuple[str, ...] = ()
    """The sessions to share; all of the project's when empty."""
    description: str = ""
    """What the data are, for people; MYCELIA writes one if empty."""
    keywords: tuple[str, ...] = ()
    place: Place = field(default_factory=Place)
    texts: dict[str, str] = field(default_factory=dict)
    """Replacements for the names and notes that leave, by the key
    :func:`shared_texts` gives; an empty text removes a note, and gives a
    neutral name (``session 1``, ``organism 1``) to a name."""
    formats: tuple[str, ...] = ("csv",)
    originals: bool = False
    """Whether to add the original files and the input structure, as they are."""
    url: str = ""
    """Where the package will be published, if known."""


@dataclass(frozen=True)
class SharedText:
    """A name or a note that would leave with the package."""

    key: str
    where: str
    """Where it appears, in words: ``the name of session …``."""
    text: str
    kind: str
    """``name`` (replaced by a neutral one when removed) or ``note``."""


@dataclass(frozen=True)
class WrittenFile:
    """A file of a written package."""

    path: str
    size: int
    sha256: str


@dataclass(frozen=True)
class PackageReport:
    """What :func:`write_package` wrote."""

    folder: Path
    files: tuple[WrittenFile, ...]
    sessions: tuple[str, ...]
    recordings: int
    warnings: tuple[str, ...]

    @property
    def size(self) -> int:
        """Bytes, every file together."""
        return sum(f.size for f in self.files)


@dataclass(frozen=True)
class Verification:
    """What checking a package's fingerprints found."""

    checked: int
    wrong: tuple[str, ...]
    missing: tuple[str, ...]
    unlisted: tuple[str, ...]

    @property
    def ok(self) -> bool:
        """Whether every file is there, listed, and unchanged."""
        return not (self.wrong or self.missing or self.unlisted)


# ------------------------------------------------------------- the content --


@dataclass(frozen=True)
class _Item:
    """One recording of the project, with everything the package says of it."""

    session: str
    node: int
    recording: CoreRecording
    campaign: str | None
    sheet: Any


def _chosen(project: Project, plan: SharePlan) -> list[str]:
    known = [str(e["name"]) for e in project.sessions()]
    if not plan.sessions:
        return known
    unknown = [s for s in plan.sessions if s not in known]
    if unknown:
        raise SharingError(f"the project has no session {', '.join(unknown)}")
    return list(plan.sessions)


def _campaign_of(project: Project, session: str, node: int) -> str | None:
    for campaign in project.campaigns().campaigns:
        if any(m.session == session and m.node == node for m in campaign.members):
            return campaign.name
    return None


def _sheet_texts(sheet: Any) -> Iterable[tuple[str, str, str]]:
    """(field, what, text) for every free text of a sheet's current version."""
    if sheet is None:
        return
    fields = sheet.current.fields
    note = str(fields["note"].value).strip() if "note" in fields else ""
    if note:
        yield "note", "the note of the review sheet", note
    for name, value in fields.items():
        if value.reason.strip():
            yield f"reason/{name}", f"why '{name}' was decided by hand", value.reason
    for i, window in enumerate(
        fields["excluded"].value if "excluded" in fields else []
    ):
        if len(window) > 2 and str(window[2]).strip():
            yield f"window/{i}", f"why window {i + 1} is excluded", str(window[2])


def shared_texts(project: Project, plan: SharePlan) -> list[SharedText]:
    """Every name and note that would leave with the package, with its key.

    Names are the sessions', the organisms' (the campaigns') and the
    electrodes' positions; notes are the organisms' descriptions, the review
    sheets' notes and reasons, and the reasons of excluded windows. The
    original files, if added, are not covered: they leave as they are.
    """
    found: list[SharedText] = []
    campaigns: list[str] = []
    for session in _chosen(project, plan):
        found.append(
            SharedText(
                f"session/{session}",
                f"the name of session '{session}'",
                session,
                "name",
            )
        )
        entry = project.entry(session)
        for node in sorted(int(n) for n in entry.get("recordings", {})):
            sheet = project.sheet(session, node)
            campaign = _campaign_of(project, session, node)
            if campaign is not None and campaign not in campaigns:
                campaigns.append(campaign)
            for key, what, text in _sheet_texts(sheet):
                found.append(
                    SharedText(
                        f"{key.split('/')[0]}/{session}/{node}"
                        + (f"/{key.split('/', 1)[1]}" if "/" in key else ""),
                        f"{what}, session '{session}', node {node}",
                        text,
                        "note",
                    )
                )
        found.extend(_points(project, session))
    organisms = project.organisms()
    for campaign in campaigns:
        found.append(
            SharedText(
                f"organism/{campaign}",
                f"the name of the organism (campaign '{campaign}')",
                campaign,
                "name",
            )
        )
        organism = organisms.get(campaign)
        for name in TEXT_FIELDS:
            text = str(getattr(organism, name)).strip()
            if text:
                found.append(
                    SharedText(
                        f"organism/{campaign}/{name}",
                        f"'{campaign}': {ORGANISM_FIELD_WORDS[name]}",
                        text,
                        "note",
                    )
                )
    return found


def _points(project: Project, session: str) -> list[SharedText]:
    """The positions of the electrodes, as the session names them."""
    found: list[SharedText] = []
    try:
        opened = project.open_session(session)
    except Exception:  # reading problems are said when writing
        return found
    for node, recording in sorted(opened.recordings.items()):
        if recording.point.strip():
            found.append(
                SharedText(
                    f"point/{session}/{node}",
                    f"where node {node} sits, session '{session}'",
                    recording.point,
                    "name",
                )
            )
    return found


class _Names:
    """The names as they leave: kept, replaced, or neutral."""

    def __init__(self, plan: SharePlan) -> None:
        self.texts = plan.texts
        self.given: dict[str, str] = {}

    def name(
        self, kind: str, original: str, neutral: str, shown: str | None = None
    ) -> str:
        """The name ``original`` leaves with.

        ``shown`` is the text it is known by when the key is not the text
        itself (an electrode's position, keyed by session and node).
        """
        key = f"{kind}/{original}"
        if key in self.given:
            return self.given[key]
        text = self.texts.get(key, original if shown is None else shown).strip()
        if not text:
            number = 1 + sum(1 for k in self.given if k.startswith(kind + "/"))
            text = f"{neutral} {number}"
        self.given[key] = text
        return text

    def text(self, key: str, original: str) -> str:
        return self.texts.get(key, original).strip()


def problems(project: Project, plan: SharePlan) -> list[str]:
    """What stops the package from being written, in words; empty when ready."""
    found = []
    if not plan.title.strip():
        found.append("The package needs a title.")
    if not any(a.name.strip() for a in plan.authors):
        found.append("Name at least one author: the person who made the data.")
    if plan.licence not in LICENCES:
        found.append(f"Choose a licence: {', '.join(LICENCES)} (not {plan.licence!r}).")
    if plan.place.level not in PLACE_LEVELS:
        found.append(f"The place's detail must be one of {', '.join(PLACE_LEVELS)}.")
    elif plan.place.level in ("10km", "1km", "exact"):
        if plan.place.latitude is None or plan.place.longitude is None:
            found.append(
                "To share the place in coordinates, give its latitude and longitude."
            )
        elif not (
            -90 <= plan.place.latitude <= 90 and -180 <= plan.place.longitude <= 180
        ):
            found.append(
                "The latitude must lie within ±90° and the longitude within ±180°."
            )
    elif plan.place.level == "words" and not plan.place.name.strip():
        found.append("To share the place in words, write it (a region or a country).")
    wrong = [f for f in plan.formats if f not in FORMATS]
    if wrong or not plan.formats:
        found.append(f"The signals are written as {' or '.join(FORMATS)}.")
    try:
        sessions = _chosen(project, plan)
    except SharingError as problem:
        said = str(problem)
        return [*found, said[:1].upper() + said[1:] + "."]
    if not sessions:
        found.append("The project has no session to share.")
    names = _Names(plan)
    seen: dict[str, str] = {}
    for session in sessions:
        shown = names.name("session", session, "session")
        if shown in seen:
            found.append(
                f"Two sessions would leave with the same name '{shown}': "
                "give one of them another."
            )
        seen[shown] = session
    organisms = project.organisms()
    campaigns: list[str] = []
    for session in sessions:
        for node in sorted(
            int(n) for n in project.entry(session).get("recordings", {})
        ):
            campaign = _campaign_of(project, session, node)
            if campaign is None:
                found.append(
                    f"Node {node} of session '{session}' belongs to no campaign: link "
                    "it in Data first."
                )
            elif campaign not in campaigns:
                campaigns.append(campaign)
    for campaign in campaigns:
        organism = organisms.get(campaign)
        texts = {
            name: names.text(f"organism/{campaign}/{name}", getattr(organism, name))
            for name in TEXT_FIELDS
        }
        missing = Organism(
            campaign, organism.kind, unidentified=organism.unidentified, **texts
        ).missing()
        if missing:
            found.append(
                f"Describe the organism '{campaign}' (Data, its campaign): "
                + "; ".join(MISSING_WORDS[m] for m in missing)
                + "."
            )
    return found


# ------------------------------------------------------------ writing out --


def _utc(t: np.ndarray | pd.Series) -> pd.Series:
    """Times as ISO 8601 in UTC, to the microsecond: ``2026-11-23T10:45:56.250000Z``."""
    return pd.Series(
        pd.to_datetime(np.asarray(t, dtype=np.float64), unit="s", utc=True).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
    )


def _utc_one(t: float | None) -> str:
    if t is None or not np.isfinite(t):
        return ""
    return str(_utc(np.array([t]))[0])


def slug(text: str) -> str:
    """A file name from a name: letters, digits, ``-``, ``_`` and ``.`` only."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", text.strip()).strip("._") or "unnamed"
    return cleaned[:80]


def sha256(path: Path) -> str:
    """The SHA-256 of a file, as ``sha256sum`` prints it."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _write_table(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, lineterminator="\n")


def _write_signal(frame: pd.DataFrame, path: Path, kind: str) -> None:
    """Write a long table in chunks, as CSV or as Parquet."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == "parquet":
        table = pa.Table.from_pandas(
            frame.drop(columns=["time_utc"], errors="ignore").assign(
                time_utc=pd.to_datetime(frame["t_unix"], unit="s", utc=True)
            )[list(frame.columns)],
            preserve_index=False,
        )
        pq.write_table(table, path)
        return
    with path.open("w", encoding="utf-8", newline="") as handle:
        for start in range(0, max(len(frame), 1), CHUNK):
            part = frame.iloc[start : start + CHUNK].copy()
            if "time_utc" in part.columns:
                part["time_utc"] = _utc(part["t_unix"]).to_numpy()
            part.to_csv(handle, index=False, header=start == 0, lineterminator="\n")


def _signal_frame(recording: CoreRecording) -> tuple[pd.DataFrame, list[Any]]:
    """The signal as it leaves, in time order, and the segments' rows."""
    index = segment_index(recording)
    samples = recording.samples
    order = np.lexsort((samples["sample"].to_numpy(), samples["boot"].to_numpy()))
    frame = pd.DataFrame(
        {
            "t_unix": samples["t_unix"].to_numpy(dtype=np.float64)[order],
            "time_utc": "",
            "value_uv": samples["value_uv"].to_numpy(dtype=np.float64)[order],
            "segment": index[order].astype(np.int64) + 1,
        }
    )
    if CLOCK_COLUMN in samples.columns:
        frame[CLOCK_COLUMN] = samples[CLOCK_COLUMN].to_numpy(dtype=np.float64)[order]
    return frame, list(recording.segments)


def _instrument(session: Session, recording: CoreRecording) -> dict[str, Any]:
    """How the instrument recorded, without addresses that identify a device."""
    found = instrument_of(session, recording)
    return {k: v for k, v in found.items() if k not in ("mac", "address")}


def _date(text: str | None) -> str:
    return text or ""


def write_package(
    project: Project,
    plan: SharePlan,
    folder: Path,
    when: datetime | None = None,
    progress: Callable[[str], None] | None = None,
) -> PackageReport:
    """Write the package into ``folder`` (new or empty), and check it.

    Raises:
        SharingError: If :func:`problems` finds anything, or ``folder`` is not
            empty, or the package written does not check.
    """
    found = problems(project, plan)
    if found:
        raise SharingError(" ".join(found))
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise SharingError(f"{folder} is not empty: choose a new or empty folder")
    folder.mkdir(parents=True, exist_ok=True)
    moment = (when or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
    say = progress or (lambda _text: None)
    names = _Names(plan)
    organisms = project.organisms()
    warnings: list[str] = []

    rows_sessions: list[dict[str, Any]] = []
    rows_recordings: list[dict[str, Any]] = []
    rows_segments: list[dict[str, Any]] = []
    rows_annotations: list[dict[str, Any]] = []
    rows_windows: list[dict[str, Any]] = []
    rows_environment: list[dict[str, Any]] = []
    campaigns: list[str] = []
    signal_files: dict[str, list[str]] = {f: [] for f in plan.formats}
    environment_files: dict[str, list[str]] = {f: [] for f in plan.formats}
    shown_sessions: list[str] = []
    recordings = 0
    start_all: float | None = None
    end_all: float | None = None

    for session_name in _chosen(project, plan):
        say(f"Reading session {session_name}")
        try:
            session = project.open_session(session_name)
        except (ProjectError, OSError) as problem:
            raise SharingError(f"session {session_name}: {problem}") from None
        shown = names.name("session", session_name, "session")
        shown_sessions.append(shown)
        folder_name = slug(shown)
        first: float | None = None
        last: float | None = None
        for node, recording in sorted(session.recordings.items()):
            recordings += 1
            say(f"Writing {shown}, node {node}")
            campaign = _campaign_of(project, session_name, node)
            assert campaign is not None  # problems() refuses it otherwise
            if campaign not in campaigns:
                campaigns.append(campaign)
            organism_name = names.name("organism", campaign, "organism")
            recording_id = f"{shown}/node_{node:02d}"
            frame, segments = _signal_frame(recording)
            files = []
            for kind in plan.formats:
                relative = f"signals/{folder_name}/node_{node:02d}.{kind}"
                _write_signal(frame, folder / relative, kind)
                signal_files[kind].append(relative)
                files.append(relative)
            t = frame["t_unix"].to_numpy()
            if len(t):
                first = float(t[0]) if first is None else min(first, float(t[0]))
                last = float(t[-1]) if last is None else max(last, float(t[-1]))
            rates = [s.measured_rate_sps for s in segments if s.measured_rate_sps]
            point = recording.point
            if point.strip():
                point = names.name(
                    "point", f"{session_name}/{node}", "position", recording.point
                )
            rows_recordings.append(
                {
                    "recording": recording_id,
                    "session": shown,
                    "node": node,
                    "organism": organism_name,
                    "point": point,
                    "start_utc": _utc_one(float(t[0]) if len(t) else None),
                    "end_utc": _utc_one(float(t[-1]) if len(t) else None),
                    "samples": len(frame),
                    "segments": len(segments),
                    "rate_sps": float(np.median(rates)) if rates else "",
                    "unit": "uV",
                    "clock": "instrument" if CLOCK_COLUMN in frame.columns else "wall",
                    "files": " ".join(files),
                    "instrument": json.dumps(
                        _instrument(session, recording), ensure_ascii=False, default=str
                    ),
                }
            )
            for number, segment in enumerate(segments, start=1):
                rows_segments.append(
                    {
                        "recording": recording_id,
                        "segment": number,
                        "boot": segment.boot,
                        "start_utc": _utc_one(segment.start_t),
                        "end_utc": _utc_one(segment.end_t),
                        "start_t_unix": segment.start_t,
                        "end_t_unix": segment.end_t,
                        "rows": segment.rows,
                        "after": segment.after.value,
                        "rate_sps": segment.measured_rate_sps or "",
                    }
                )
            sheet = project.sheet(session_name, node)
            _annotate(
                sheet,
                recording_id,
                f"{session_name}/{node}",
                names,
                rows_annotations,
                rows_windows,
            )
        for env_node, series in sorted(session.environment.items()):
            # every file has every column, empty where a sensor is missing,
            # so that one description fits them all
            data = series.data.reindex(
                columns=["t_unix", "time_utc", *ENVIRONMENT_READINGS]
            )
            for kind in plan.formats:
                relative = f"environment/{folder_name}/node_{env_node:02d}.{kind}"
                _write_signal(data, folder / relative, kind)
                environment_files[kind].append(relative)
            rows_environment.append(
                {
                    "session": shown,
                    "node": env_node,
                    "readings": len(data),
                    "sensors": " ".join(series.sensors),
                }
            )
        rows_sessions.append(
            {
                "session": shown,
                "start_utc": _utc_one(first),
                "end_utc": _utc_one(last),
                "recordings": len(session.recordings),
                "environment_nodes": len(session.environment),
                "read_by_mycelia_as": names.text(
                    f"format/{session_name}", session.described
                ),
            }
        )
        if first is not None:
            start_all = first if start_all is None else min(start_all, first)
        if last is not None:
            end_all = last if end_all is None else max(end_all, last)
        if plan.originals:
            warnings.extend(_originals(project, session_name, folder_name, folder))

    rows_organisms = []
    for campaign in campaigns:
        organism = organisms.get(campaign)
        rows_organisms.append(
            {
                "organism": names.name("organism", campaign, "organism"),
                "kind": organism.kind,
                "kind_in_words": KIND_TITLES.get(organism.kind, ""),
                "unidentified": "yes" if organism.unidentified else "no",
                **{
                    n: names.text(f"organism/{campaign}/{n}", getattr(organism, n))
                    for n in TEXT_FIELDS
                },
                "described_at": organism.updated_at,
            }
        )

    say("Writing the tables")
    _write_table(
        pd.DataFrame(rows_sessions, columns=SESSION_COLUMNS), folder / "sessions.csv"
    )
    _write_table(
        pd.DataFrame(rows_recordings, columns=RECORDING_COLUMNS),
        folder / "recordings.csv",
    )
    _write_table(
        pd.DataFrame(rows_segments, columns=SEGMENT_COLUMNS), folder / "segments.csv"
    )
    _write_table(
        pd.DataFrame(rows_organisms, columns=ORGANISM_COLUMNS), folder / "organisms.csv"
    )
    _write_table(
        pd.DataFrame(rows_annotations, columns=ANNOTATION_COLUMNS),
        folder / "annotations.csv",
    )
    _write_table(
        pd.DataFrame(rows_windows, columns=WINDOW_COLUMNS),
        folder / "excluded_windows.csv",
    )
    _write_table(
        pd.DataFrame(rows_environment, columns=ENVIRONMENT_COLUMNS),
        folder / "environment.csv",
    )
    licence = LICENCES[plan.licence]
    (folder / "LICENSE.txt").write_text(
        f"{licence.title}\n{licence.url}\n\n{licence.words}\n", encoding="utf-8"
    )
    description = plan.description.strip() or _description(
        rows_organisms, recordings, shown_sessions, start_all, end_all
    )
    (folder / MARKER).write_text(
        json.dumps(
            {
                "format": PACKAGE_FORMAT,
                "revision": str(revisions.PACKAGE),
                "written_by": f"MYCELIA {__version__}",
                "written_at": moment.isoformat(),
                "sessions": [{"name": s, "folder": slug(s)} for s in shown_sessions],
                "formats": list(plan.formats),
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    readme = _readme(
        plan, description, rows_organisms, rows_sessions, recordings, moment, warnings
    )
    (folder / "README.md").write_text(readme, encoding="utf-8")

    say("Describing the package")
    listed = sorted(
        p.relative_to(folder).as_posix()
        for p in folder.rglob("*")
        if p.is_file() and p.name not in (CROISSANT, CHECKSUMS)
    )
    written = {
        name: WrittenFile(name, (folder / name).stat().st_size, sha256(folder / name))
        for name in listed
    }
    croissant = _croissant(
        plan,
        description,
        moment,
        written,
        signal_files,
        environment_files,
        start_all,
        end_all,
    )
    (folder / CROISSANT).write_text(
        json.dumps(croissant, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    written[CROISSANT] = WrittenFile(
        CROISSANT, (folder / CROISSANT).stat().st_size, sha256(folder / CROISSANT)
    )
    (folder / CHECKSUMS).write_text(
        "".join(
            f"{w.sha256}  {w.path}\n"
            for w in sorted(written.values(), key=lambda w: w.path)
        ),
        encoding="utf-8",
    )
    say("Checking the package")
    check = verify_package(folder)
    if not check.ok:
        raise SharingError(f"the package written does not check: {describe(check)}")
    return PackageReport(
        folder,
        tuple(sorted(written.values(), key=lambda w: w.path)),
        tuple(shown_sessions),
        recordings,
        tuple(warnings),
    )


SESSION_COLUMNS = (
    "session",
    "start_utc",
    "end_utc",
    "recordings",
    "environment_nodes",
    "read_by_mycelia_as",
)
RECORDING_COLUMNS = (
    "recording",
    "session",
    "node",
    "organism",
    "point",
    "start_utc",
    "end_utc",
    "samples",
    "segments",
    "rate_sps",
    "unit",
    "clock",
    "files",
    "instrument",
)
SEGMENT_COLUMNS = (
    "recording",
    "segment",
    "boot",
    "start_utc",
    "end_utc",
    "start_t_unix",
    "end_t_unix",
    "rows",
    "after",
    "rate_sps",
)
ORGANISM_COLUMNS = (
    "organism",
    "kind",
    "kind_in_words",
    "unidentified",
    *TEXT_FIELDS,
    "described_at",
)
ANNOTATION_COLUMNS = (
    "recording",
    "field",
    "value",
    "decided_by",
    "evidence",
    "reason",
    "decided_at",
    "sheet_version",
    "confirmed_at",
)
WINDOW_COLUMNS = (
    "recording",
    "window",
    "start_utc",
    "end_utc",
    "start_t_unix",
    "end_t_unix",
    "reason",
    "decided_by",
)
ENVIRONMENT_COLUMNS = ("session", "node", "readings", "sensors")


def _annotate(
    sheet: Any,
    recording_id: str,
    key: str,
    names: _Names,
    rows: list[dict[str, Any]],
    windows: list[dict[str, Any]],
) -> None:
    """The judgements of a review sheet, one row per field."""
    if sheet is None:
        return
    version = sheet.current
    for name in ("role", "transient_s", "note"):
        if name not in version.fields:
            continue
        value = version.fields[name]
        shown = value.value
        if name == "note":
            shown = names.text(f"note/{key}", str(value.value))
        rows.append(
            {
                "recording": recording_id,
                "field": name,
                "value": shown,
                "decided_by": "checks" if value.origin.value == "auto" else "person",
                "evidence": value.evidence,
                "reason": names.text(f"reason/{key}/{name}", value.reason),
                "decided_at": _date(value.decided_at or version.created_at),
                "sheet_version": version.number,
                "confirmed_at": _date(version.confirmed_at),
            }
        )
    excluded = version.fields.get("excluded")
    if excluded is None:
        return
    by = "checks" if excluded.origin.value == "auto" else "person"
    for i, window in enumerate(excluded.value):
        reason = str(window[2]) if len(window) > 2 else ""
        windows.append(
            {
                "recording": recording_id,
                "window": i + 1,
                "start_utc": _utc_one(float(window[0])),
                "end_utc": _utc_one(float(window[1])),
                "start_t_unix": float(window[0]),
                "end_t_unix": float(window[1]),
                "reason": names.text(f"window/{key}/{i}", reason),
                "decided_by": by,
            }
        )


def _originals(project: Project, session: str, on_disk: str, folder: Path) -> list[str]:
    """Copy a session's original files, and its input structure if any."""
    entry = project.entry(session)
    source = project.session_path(entry)
    target = folder / "provenance" / on_disk
    copied = 0
    for name in sorted(entry.get("files", {})):
        path = source / name
        if path.is_file():
            destination = target / "files" / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
            copied += 1
    structure = entry.get("structure")
    if structure:
        target.mkdir(parents=True, exist_ok=True)
        (target / "input_structure.json").write_text(
            json.dumps(structure, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    return [
        f"The {copied} original file(s) of session '{session}' are shared as they "
        "are: the names and notes in them were not changed."
    ]


def _description(
    organisms: list[dict[str, Any]],
    recordings: int,
    sessions: list[str],
    start: float | None,
    end: float | None,
) -> str:
    living = [o for o in organisms if o["kind"] != "none"]
    what = ", ".join(
        (o["scientific_name"] or "an organism not identified yet")
        + f" ({o['kind_in_words'].lower()})"
        for o in living
    )
    span = (
        f" from {_utc_one(start)[:10]} to {_utc_one(end)[:10]}"
        if start is not None and end is not None
        else ""
    )
    controls = len(organisms) - len(living)
    return (
        f"Electrophysiological recordings of {what or 'controls only'}: "
        f"{recordings} recording(s) in {len(sessions)} session(s){span}"
        + (f", with {controls} control(s) without an organism" if controls else "")
        + ". Values in microvolts, times in UTC."
    )


def _readme(
    plan: SharePlan,
    description: str,
    organisms: list[dict[str, Any]],
    sessions: list[dict[str, Any]],
    recordings: int,
    moment: datetime,
    warnings: list[str],
) -> str:
    licence = LICENCES[plan.licence]
    authors = ", ".join(
        a.name + (f" ({a.identifier})" if a.identifier else "") for a in plan.authors
    )
    place = plan.place.shared()
    where = "The place is not shared."
    if place is not None:
        parts = [place.get("name", "")]
        if "geo" in place:
            parts.append(
                f"latitude {place['geo']['latitude']}, longitude "
                f"{place['geo']['longitude']}"
            )
        where = (
            f"Where: {'; '.join(p for p in parts if p)} "
            f"(shared {PLACE_WORDS[plan.place.level]})."
        )
    lines = [
        f"# {plan.title.strip()}",
        "",
        description,
        "",
        f"Authors: {authors}.  ",
        f"Shared on {moment.date().isoformat()} under {licence.title}: "
        f"{licence.words} ({licence.url})  ",
        where,
        "",
        "## What was recorded",
        "",
    ]
    for organism in organisms:
        name = organism["scientific_name"] or (
            "not identified yet: " + organism["description"]
            if organism["unidentified"] == "yes"
            else "no organism"
        )
        lines.append(
            f"- **{organism['organism']}**: {organism['kind_in_words']}, {name}."
        )
        lines.append(
            f"  Electrodes: {organism['electrode_material']}; "
            f"{organism['electrode_placement']}."
        )
        for column, words in (
            ("common_name", "Common name"),
            ("substrate", "Substrate or medium"),
            ("origin", "Comes from"),
            ("conditions", "Conditions"),
            ("notes", "Notes"),
        ):
            if organism[column]:
                lines.append(f"  {words}: {organism[column]}.")
    lines += [
        "",
        "## Sessions",
        "",
        *[
            f"- {s['session']}: {s['recordings']} recording(s), from "
            f"{s['start_utc']} to {s['end_utc']}."
            for s in sessions
        ],
        "",
        "## The files",
        "",
        "Every table is a CSV file (comma-separated, UTF-8, a header row, a "
        "dot for decimals) unless said otherwise.",
        "",
        "- `signals/<session>/node_NN.csv` (or `.parquet`): one recording each. "
        "`t_unix` is the time in seconds since 1 January 1970 UTC, `time_utc` the "
        "same time in words, `value_uv` the signal in microvolts, `segment` the "
        "continuous stretch the sample belongs to (see `segments.csv`). Some "
        "recordings also have `t_clock`: seconds on the instrument's own clock, "
        "more precise for differences of time.",
        "- `environment/<session>/node_NN.csv`: environmental readings "
        "(temperature in °C, relative humidity in %, pressure in hPa, light in "
        "lux), with the same times.",
        "- `recordings.csv`: one row per recording: its session, node, organism, "
        "position, span, number of samples, rate, and what the instrument says "
        "about how it recorded (`instrument`, as JSON).",
        "- `segments.csv`: the continuous stretches of each recording, and why "
        "each one begins (`after`: the start, a restart, a gap).",
        "- `organisms.csv`: what each organism is, and how the electrodes touch it.",
        "- `annotations.csv` and `excluded_windows.csv`: judgements, not "
        "measurements. For each recording: its role (living specimen, control…), "
        "the hours of settling to leave out at the start, a note, and the windows "
        "to leave out; each says whether the automatic checks or a person decided "
        "it, when, and why. Accept them, or decide otherwise.",
        "- `sessions.csv`, `environment.csv`: what each session holds.",
        f"- `{CROISSANT}`: the same description for machines, in Croissant 1.1 "
        "(JSON-LD on Schema.org).",
        f"- `{CHECKSUMS}`: the SHA-256 fingerprint of every file. To check that "
        f"nothing changed: `sha256sum -c {CHECKSUMS}` (Linux), "
        f"`shasum -a 256 -c {CHECKSUMS}` (macOS).",
        f"- `{MARKER}`: lets MYCELIA open the package; nobody else needs it.",
    ]
    if plan.originals:
        lines.append(
            "- `provenance/<session>/`: the original files as the instrument wrote "
            "them, and the input structure MYCELIA read them with: to check that "
            "the tables above are what the instrument recorded."
        )
    if warnings:
        lines += ["", "## Notes on this package", "", *[f"- {w}" for w in warnings]]
    lines += [
        "",
        "## How to cite",
        "",
        _cite(plan, moment),
        "",
        f"Written by MYCELIA {__version__}.",
        "",
    ]
    return "\n".join(lines)


def _cite(plan: SharePlan, moment: datetime) -> str:
    authors = ", ".join(a.name for a in plan.authors if a.name.strip())
    where = f" {plan.url}" if plan.url else ""
    return f"{authors} ({moment.year}). {plan.title.strip()} [data set].{where}"


def _file_object(written: WrittenFile, kind: str) -> dict[str, Any]:
    formats = {
        "csv": "text/csv",
        "parquet": "application/x-parquet",
        "md": "text/markdown",
        "txt": "text/plain",
        "json": "application/json",
    }
    suffix = written.path.rsplit(".", 1)[-1]
    return {
        "@type": "cr:FileObject",
        "@id": written.path,
        "name": written.path,
        "description": kind,
        "contentUrl": written.path,
        "contentSize": f"{written.size} B",
        "encodingFormat": formats.get(suffix, "application/octet-stream"),
        "sha256": written.sha256,
    }


def _field(
    record: str, name: str, kind: str, about: str, source: dict[str, Any]
) -> dict[str, Any]:
    return {
        "@type": "cr:Field",
        "@id": f"{record}/{name}",
        "name": name,
        "description": about,
        "dataType": kind,
        "source": source,
    }


def _from_file(file_id: str, column: str) -> dict[str, Any]:
    return {"fileObject": {"@id": file_id}, "extract": {"column": column}}


def _from_set(set_id: str, column: str) -> dict[str, Any]:
    return {"fileSet": {"@id": set_id}, "extract": {"column": column}}


TABLE_FIELDS: dict[str, tuple[str, list[tuple[str, str, str]]]] = {
    "sessions.csv": (
        "What each session holds.",
        [
            ("session", "sc:Text", "The session's name."),
            ("start_utc", "sc:Text", "First sample, ISO 8601 in UTC."),
            ("end_utc", "sc:Text", "Last sample, ISO 8601 in UTC."),
            ("recordings", "sc:Integer", "How many recordings."),
            ("environment_nodes", "sc:Integer", "How many environmental nodes."),
            ("read_by_mycelia_as", "sc:Text", "The original format, in words."),
        ],
    ),
    "recordings.csv": (
        "One row per recording.",
        [
            ("recording", "sc:Text", "The recording: session/node_NN."),
            ("session", "sc:Text", "Its session."),
            ("node", "sc:Integer", "The node (channel) number."),
            ("organism", "sc:Text", "The organism it records (see organisms.csv)."),
            ("point", "sc:Text", "Where on the organism, if said."),
            ("start_utc", "sc:Text", "First sample, ISO 8601 in UTC."),
            ("end_utc", "sc:Text", "Last sample, ISO 8601 in UTC."),
            ("samples", "sc:Integer", "Number of samples."),
            ("segments", "sc:Integer", "Number of continuous stretches."),
            ("rate_sps", "sc:Float", "Samples per second, as measured."),
            ("unit", "sc:Text", "The unit of value_uv: uV (microvolts)."),
            (
                "clock",
                "sc:Text",
                "wall: times from the wall clock; instrument: t_clock too.",
            ),
            ("files", "sc:Text", "The signal files, separated by spaces."),
            ("instrument", "sc:Text", "How the instrument recorded, as JSON."),
        ],
    ),
    "segments.csv": (
        "The continuous stretches of each recording.",
        [
            ("recording", "sc:Text", "The recording."),
            ("segment", "sc:Integer", "Its number, from 1."),
            ("boot", "sc:Integer", "The instrument's start this stretch belongs to."),
            ("start_utc", "sc:Text", "First sample, ISO 8601 in UTC."),
            ("end_utc", "sc:Text", "Last sample, ISO 8601 in UTC."),
            ("start_t_unix", "sc:Float", "First sample, seconds since 1970 UTC."),
            ("end_t_unix", "sc:Float", "Last sample, seconds since 1970 UTC."),
            ("rows", "sc:Integer", "Samples in the stretch."),
            ("after", "sc:Text", "Why it begins: start, reboot, gap…"),
            ("rate_sps", "sc:Float", "Samples per second, as measured."),
        ],
    ),
    "organisms.csv": (
        "What each organism is, and how the electrodes touch it.",
        [
            ("organism", "sc:Text", "The organism's name in these data."),
            (
                "kind",
                "sc:Text",
                "fungus, plant, lichen, protist, bacterium, animal, other, "
                "or none (a control).",
            ),
            ("kind_in_words", "sc:Text", "The kind, in words."),
            ("unidentified", "sc:Text", "yes while not identified."),
            *[
                (n, "sc:Text", ORGANISM_FIELD_WORDS[n].capitalize() + ".")
                for n in TEXT_FIELDS
            ],
            ("described_at", "sc:Text", "When the description was last changed."),
        ],
    ),
    "annotations.csv": (
        "Judgements of the review sheets, not measurements.",
        [
            ("recording", "sc:Text", "The recording."),
            (
                "field",
                "sc:Text",
                "role, transient_s (hours of settling, in seconds) or note.",
            ),
            ("value", "sc:Text", "The value decided."),
            ("decided_by", "sc:Text", "checks (automatic) or person."),
            ("evidence", "sc:Text", "Why the checks propose it."),
            ("reason", "sc:Text", "Why a person decided it, if said."),
            ("decided_at", "sc:Text", "When, ISO 8601 in UTC."),
            ("sheet_version", "sc:Integer", "The version of the review sheet."),
            (
                "confirmed_at",
                "sc:Text",
                "When a person confirmed the sheet, if they did.",
            ),
        ],
    ),
    "excluded_windows.csv": (
        "Windows to leave out of the analyses, and why.",
        [
            ("recording", "sc:Text", "The recording."),
            ("window", "sc:Integer", "Its number."),
            ("start_utc", "sc:Text", "Start, ISO 8601 in UTC."),
            ("end_utc", "sc:Text", "End, ISO 8601 in UTC."),
            ("start_t_unix", "sc:Float", "Start, seconds since 1970 UTC."),
            ("end_t_unix", "sc:Float", "End, seconds since 1970 UTC."),
            ("reason", "sc:Text", "Why."),
            ("decided_by", "sc:Text", "checks (automatic) or person."),
        ],
    ),
    "environment.csv": (
        "The environmental nodes of each session.",
        [
            ("session", "sc:Text", "The session."),
            ("node", "sc:Integer", "The environmental node."),
            ("readings", "sc:Integer", "Number of readings."),
            ("sensors", "sc:Text", "The readings it has, separated by spaces."),
        ],
    ),
}
"""Every table of a package, with each column's type and meaning."""

SIGNAL_FIELDS = [
    ("file", "sc:Text", "The file the sample comes from (see recordings.csv)."),
    ("t_unix", "sc:Float", "Time, seconds since 1 January 1970 UTC."),
    ("time_utc", "sc:Text", "The same time, ISO 8601 in UTC."),
    ("value_uv", "sc:Float", "The signal, in microvolts (µV)."),
    ("segment", "sc:Integer", "The continuous stretch (segments.csv)."),
]
ENVIRONMENT_FIELDS = [
    ("file", "sc:Text", "The file the reading comes from."),
    ("t_unix", "sc:Float", "Time, seconds since 1 January 1970 UTC."),
    ("time_utc", "sc:Text", "The same time, ISO 8601 in UTC."),
    ("temperature_c", "sc:Float", "Air temperature, °C."),
    ("humidity_pct", "sc:Float", "Relative humidity, %."),
    ("pressure_hpa", "sc:Float", "Air pressure, hPa."),
    ("light_lux", "sc:Float", "Light, lux."),
]


def _croissant(
    plan: SharePlan,
    description: str,
    moment: datetime,
    written: dict[str, WrittenFile],
    signals: dict[str, list[str]],
    environment: dict[str, list[str]],
    start: float | None,
    end: float | None,
) -> dict[str, Any]:
    licence = LICENCES[plan.licence]
    creators = [
        {
            "@type": "sc:Person",
            "name": a.name.strip(),
            **({"identifier": a.identifier} if a.identifier else {}),
        }
        for a in plan.authors
        if a.name.strip()
    ]
    distribution: list[dict[str, Any]] = []
    for name, item in sorted(written.items()):
        kind = (
            "A recording's signal."
            if name.startswith("signals/")
            else "Environmental readings."
            if name.startswith("environment/")
            else "An original file, as the instrument wrote it."
            if name.startswith("provenance/")
            else TABLE_FIELDS.get(name, ("A file of the package.", []))[0]
        )
        distribution.append(_file_object(item, kind))
    record_sets: list[dict[str, Any]] = []
    for name, (about, columns) in TABLE_FIELDS.items():
        record = name.removesuffix(".csv")
        record_sets.append(
            {
                "@type": "cr:RecordSet",
                "@id": record,
                "name": record,
                "description": about,
                "field": [
                    _field(record, column, kind, words, _from_file(name, column))
                    for column, kind, words in columns
                ],
            }
        )
    for label, groups, fields, words in (
        ("signals", signals, SIGNAL_FIELDS, "Every sample of every recording."),
        (
            "environment_readings",
            environment,
            ENVIRONMENT_FIELDS,
            "Every environmental reading.",
        ),
    ):
        for kind, files in groups.items():
            if not files:
                continue
            set_id = f"{label}-{kind}"
            folder = "signals" if label == "signals" else "environment"
            distribution.append(
                {
                    "@type": "cr:FileSet",
                    "@id": set_id,
                    "name": set_id,
                    "description": f"The {folder} files, as {kind.upper()}.",
                    "encodingFormat": "text/csv"
                    if kind == "csv"
                    else "application/x-parquet",
                    "includes": f"{folder}/*/*.{kind}",
                }
            )
            record = f"{label}_{kind}"
            record_sets.append(
                {
                    "@type": "cr:RecordSet",
                    "@id": record,
                    "name": record,
                    "description": words,
                    "field": [
                        _field(
                            record,
                            column,
                            dtype,
                            about,
                            {
                                "fileSet": {"@id": set_id},
                                "extract": {"fileProperty": "filepath"},
                            }
                            if column == "file"
                            else _from_set(set_id, column),
                        )
                        for column, dtype, about in fields
                    ],
                }
            )
            break  # one record set describes the samples; the other format repeats it
    document: dict[str, Any] = {
        "@context": CONTEXT,
        "@type": "sc:Dataset",
        "conformsTo": CONFORMS_TO,
        "name": plan.title.strip(),
        "description": description,
        "license": licence.url,
        "url": plan.url or "urn:mycelia:unpublished",
        "creator": creators,
        "datePublished": moment.date().isoformat(),
        "dateCreated": moment.isoformat(),
        "version": "1.0.0",
        "inLanguage": "en",
        "keywords": [
            "electrophysiology",
            "bioelectric signals",
            *plan.keywords,
        ],
        "citeAs": _cite(plan, moment),
        "isAccessibleForFree": True,
        "prov:wasGeneratedBy": {
            "@type": "prov:Activity",
            "prov:label": f"Written by MYCELIA {__version__} from the recordings as "
            "read and reviewed in a MYCELIA project.",
        },
        "distribution": distribution,
        "recordSet": record_sets,
    }
    place = plan.place.shared()
    if place is not None:
        document["spatialCoverage"] = place
    if start is not None and end is not None:
        document["temporalCoverage"] = f"{_utc_one(start)}/{_utc_one(end)}"
    return document


# --------------------------------------------------------------- checking --


def describe(check: Verification) -> str:
    """What a verification found, in words."""
    if check.ok:
        return f"all {check.checked} files are as they were written"
    parts = []
    if check.wrong:
        parts.append(f"changed since it was written: {', '.join(check.wrong)}")
    if check.missing:
        parts.append(f"missing: {', '.join(check.missing)}")
    if check.unlisted:
        parts.append(f"not part of the package: {', '.join(check.unlisted)}")
    return "; ".join(parts)


def verify_package(folder: Path) -> Verification:
    """Check every file of a package against its SHA-256 in ``SHA256SUMS``.

    Raises:
        SharingError: If the folder is not a package.
    """
    folder = Path(folder)
    listing = folder / CHECKSUMS
    if not listing.is_file():
        raise SharingError(f"{folder} is not a package: it has no {CHECKSUMS}")
    expected: dict[str, str] = {}
    for line in listing.read_text(encoding="utf-8").splitlines():
        if line.strip():
            digest, _, name = line.partition("  ")
            expected[name.strip()] = digest.strip()
    wrong, missing = [], []
    for name, digest in sorted(expected.items()):
        path = folder / name
        if not path.is_file():
            missing.append(name)
        elif sha256(path) != digest:
            wrong.append(name)
    present = {
        p.relative_to(folder).as_posix()
        for p in folder.rglob("*")
        if p.is_file() and p.name != CHECKSUMS
    }
    unlisted = sorted(present - set(expected))
    return Verification(len(expected), tuple(wrong), tuple(missing), tuple(unlisted))


def zip_package(folder: Path) -> Path:
    """The package as one ``.zip`` beside its folder, for sending."""
    folder = Path(folder)
    target = folder.with_suffix(".zip")
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                archive.write(
                    path, f"{folder.name}/{path.relative_to(folder).as_posix()}"
                )
    return target
