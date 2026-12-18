# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Proposing an input structure from a folder of files, and previewing it.

The guided import looks at a folder it knows nothing about and proposes how
to read it: which files, how they are written, which column is the time and
in what form, which columns are the signal and in what unit, how the files
make recordings, which columns are environmental. Every proposal carries the
evidence it rests on, in words, and says when it is a guess a person must
look at (``uncertain``): the review sheets work the same way.

Nothing here is ever applied on the user's behalf. :func:`propose` returns a
structure to start from; the person corrects it; :func:`preview` reads the
folder with it, quickly, so mistakes show before anything is imported.
"""

from __future__ import annotations

import contextlib
import csv
import fnmatch
import io
import itertools
import math
import os
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
import pandas as pd

from mycelia.core import revisions, structure, tables
from mycelia.core.checks import run_checks
from mycelia.core.model import CLOCK_COLUMN, Interruption, Session
from mycelia.core.structure import Found, Structure, StructureError

EXTENSIONS = (".csv", ".txt", ".tsv", ".dat")
"""Suffixes of files that may hold a table."""

DELIMITERS = ",;\t|"
SAMPLE_BYTES = 64 * 1024
SAMPLE_ROWS = 2000

UNIX_SECONDS = (9.4e8, 4.2e9)
"""Seconds since 1970 between 1999 and 2103: a plausible wall clock."""

TIME_NAMES = re.compile(
    r"^(t|ts|time|times|timestamp|timestamps|date|datetime|clock|elapsed|millis|"
    r"micros|.*_(s|ms|us|ns)|.*time.*|.*date.*|.*stamp.*)$",
    re.IGNORECASE,
)
INSTRUMENT_CLOCK = re.compile(
    r"(_ns|_us|_ms|ns$|us$|millis|micros|tick|elapsed|uptime|counter)", re.IGNORECASE
)
UNIT_IN_NAME = (
    (re.compile(r"(_ns$|nanos|_ns_|ns$)", re.IGNORECASE), "ns"),
    (re.compile(r"(_us$|micros|_us_|µs)", re.IGNORECASE), "us"),
    (re.compile(r"(_ms$|millis|_ms_)", re.IGNORECASE), "ms"),
)
ENVIRONMENT_NAMES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("temperature_c", re.compile(r"(temp|°c|celsius|fahrenheit)", re.IGNORECASE)),
    ("humidity_pct", re.compile(r"(humid|^rh$|^rh_|_rh$|umid)", re.IGNORECASE)),
    ("pressure_hpa", re.compile(r"(press|hpa|baro)", re.IGNORECASE)),
    ("light_lux", re.compile(r"(lux|light|^lx$|illum|luce)", re.IGNORECASE)),
)
SIGNAL_NAMES = re.compile(
    r"(channel|^ch\d|^ch_|^v$|^v\d|volt|signal|adc|^uv|^mv|value|potential|ain)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Reason:
    """Why a part of the structure was proposed, and whether to look at it."""

    topic: str
    evidence: str
    uncertain: bool = False


@dataclass(frozen=True)
class Proposal:
    """A structure proposed for a folder, with its reasons.

    Attributes:
        structure: What to start from.
        reasons: One per topic (files, delimiter, time, signal…), in order.
        first_file: The file looked at, relative to the folder.
        columns: Its columns, as read with the proposed options.
        rows: Its first rows, as text, for showing.
    """

    structure: Structure
    reasons: tuple[Reason, ...]
    first_file: str
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]

    @property
    def pending(self) -> list[str]:
        """Topics a person should look at."""
        return [r.topic for r in self.reasons if r.uncertain]


class ProposalError(ValueError):
    """A folder in which nothing can be proposed, with the reason."""


# ------------------------------------------------------------------ files --


def candidate_files(folder: Path) -> list[str]:
    """Files that may hold a table, relative to the folder, in name order."""
    found = []
    for path in folder.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
            continue
        parts = path.relative_to(folder).parts
        if any(p.startswith(".") for p in parts):
            continue
        found.append(Path(*parts).as_posix())
    return sorted(found)


def _pattern(names: Sequence[str]) -> tuple[str, str]:
    """A file pattern for these names, and why."""
    suffixes = Counter(Path(n).suffix for n in names)
    suffix, _ = suffixes.most_common(1)[0]
    stems = [Path(n).stem for n in names if Path(n).suffix == suffix]
    prefix = os.path.commonprefix(stems)  # noqa: RUF071 - a prefix of names
    cut = max(prefix.rfind("_"), prefix.rfind("-"))
    if len(stems) > 1 and cut >= 1:
        pattern = f"{prefix[: cut + 1]}*{suffix}"
        return pattern, f"{len(stems)} files named {pattern}"
    return f"*{suffix}", f"{len(stems)} {suffix} file(s)"


def _split(names: Sequence[str]) -> tuple[str, Reason]:
    tops = {n.split("/")[0] for n in names if "/" in n}
    loose = [n for n in names if "/" not in n]
    if len(tops) >= 2 and not loose:
        return "subfolder", Reason(
            "recordings",
            f"{len(tops)} subfolders ({', '.join(sorted(tops)[:4])}"
            + ("…" if len(tops) > 4 else "")
            + "): one recording each",
        )
    if len(names) == 1:
        return "folder", Reason("recordings", "one file: one recording")
    if len(tops) >= 2:
        return "subfolder", Reason(
            "recordings",
            f"{len(tops)} subfolders, one recording each; {len(loose)} file(s) "
            "outside them would be left out",
            uncertain=True,
        )
    return "folder", Reason(
        "recordings",
        f"{len(names)} files in one place: taken as parts of one recording (one "
        "file each would be a recording each: choose 'file')",
        uncertain=True,
    )


def _sniff(text: str) -> tuple[str, str, bool, int, list[Reason]]:
    """Delimiter, decimal sign, header, lines to skip; and why."""
    lines = [line for line in text.splitlines() if line.strip()][:50]
    if not lines:
        raise ProposalError("the first file is empty")
    counts = {d: Counter(line.count(d) for line in lines) for d in DELIMITERS}
    best = max(
        DELIMITERS,
        key=lambda d: (
            (counts[d].most_common(1)[0][1] if counts[d] else 0)
            * (counts[d].most_common(1)[0][0] > 0)
        ),
    )
    fields = counts[best].most_common(1)[0][0]
    delimiter = best if fields > 0 else ","
    names = {",": "comma", ";": "semicolon", "\t": "tab", "|": "vertical bar"}
    reasons = [
        Reason(
            "delimiter",
            f"{fields + 1} fields separated by a {names[delimiter]} on most lines",
            uncertain=fields == 0,
        )
    ]
    skip = 0
    for line in lines:
        if line.count(delimiter) == fields:
            break
        skip += 1
    body = lines[skip:]
    comma_decimals = sum(
        len(re.findall(r"(?<![\d.,])-?\d+,\d+(?![\d,])", line)) for line in body[1:]
    )
    decimal = "," if delimiter != "," and comma_decimals > 0 else "."
    reasons.append(
        Reason(
            "decimal",
            "numbers written with a decimal comma (3,14)"
            if decimal == ","
            else "numbers written with a decimal point (3.14)",
        )
    )
    first = next(csv.reader([body[0]], delimiter=delimiter)) if body else []
    numeric = sum(_is_number(cell, decimal) for cell in first)
    header = numeric < len(first) / 2
    reasons.append(
        Reason(
            "header",
            "the first line names the columns"
            if header
            else "the first line already holds numbers: no header",
            uncertain=0 < numeric < len(first),
        )
    )
    if skip:
        reasons.append(
            Reason("skip", f"{skip} line(s) before the table are skipped", True)
        )
    return delimiter, decimal, header, skip, reasons


def _is_number(cell: str, decimal: str) -> bool:
    text = cell.strip().replace(decimal, ".") if decimal == "," else cell.strip()
    try:
        float(text)
    except ValueError:
        return False
    return True


# ------------------------------------------------------------------- time --


def local_zone() -> str | None:
    """The computer's time zone as an IANA name, when it can be told."""
    candidates = [os.environ.get("TZ", "").lstrip(":")]
    with contextlib.suppress(OSError):
        target = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in target:
            candidates.append(target.split("zoneinfo/", 1)[1])
    with contextlib.suppress(OSError):
        candidates.append(Path("/etc/timezone").read_text(encoding="utf-8").strip())
    for name in candidates:
        if not name:
            continue
        try:
            ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            continue
        return name
    return None


def _numeric(frame: pd.DataFrame) -> dict[str, np.ndarray]:
    found = {}
    for column in frame.columns:
        values = pd.to_numeric(frame[column], errors="coerce").to_numpy(np.float64)
        if np.isfinite(values).mean() >= 0.9:
            found[str(column)] = values
    return found


def _unit_from_name(name: str) -> str | None:
    for pattern, unit in UNIT_IN_NAME:
        if pattern.search(name):
            return unit
    if re.search(r"(_s$|seconds|secs?$)", name, re.IGNORECASE):
        return "s"
    return None


def _as_unix(median: float) -> str | None:
    for unit, factor in structure.TIME_UNITS.items():
        if UNIX_SECONDS[0] <= median / factor <= UNIX_SECONDS[1]:
            return unit
    return None


def _increasing(values: np.ndarray) -> bool:
    finite = values[np.isfinite(values)]
    if len(finite) < 3:
        return False
    steps = np.diff(finite)
    return bool((steps >= 0).mean() >= 0.95 and np.median(steps) > 0)


def _datetime_columns(frame: pd.DataFrame, numeric: dict[str, np.ndarray]) -> list[str]:
    found = []
    for column in frame.columns:
        if str(column) in numeric:
            continue
        sample = frame[column].dropna().astype(str).head(50)
        if sample.empty:
            continue
        parsed = pd.to_datetime(sample, format="ISO8601", errors="coerce")
        if parsed.notna().mean() >= 0.9:
            found.append(str(column))
    return found


def _time(
    frame: pd.DataFrame, numeric: dict[str, np.ndarray]
) -> tuple[dict[str, Any], set[str], Reason]:
    """The time spec, the columns it uses, and why."""
    clocks = [c for c in numeric if _increasing(numeric[c])]
    named = sorted(clocks, key=lambda c: (not TIME_NAMES.match(c), clocks.index(c)))
    unix = [(c, u) for c in named if (u := _as_unix(float(np.median(numeric[c]))))]
    instrument = [
        c for c in named if INSTRUMENT_CLOCK.search(c) and c not in dict(unix)
    ]
    if instrument:
        column = instrument[0]
        unit = _unit_from_name(column) or "s"
        step = float(np.median(np.diff(numeric[column])))
        spec: dict[str, Any] = {"kind": "elapsed", "column": column, "unit": unit}
        used = {column}
        words = (
            f"'{column}' grows steadily (steps of {step:.4g} {unit}): the "
            "instrument's own clock"
        )
        if unix:
            wall, wall_unit = unix[0]
            spec["wall_clock"] = {"column": wall, "kind": "unix", "unit": wall_unit}
            used.add(wall)
            words += f"; '{wall}' gives the date (seconds since 1970)"
            return (
                spec,
                used,
                Reason("time", words, uncertain=_unit_from_name(column) is None),
            )
        return (
            spec,
            used,
            Reason(
                "time",
                words + "; no column gives the date: add a start",
                uncertain=True,
            ),
        )
    if unix:
        column, unit = unix[0]
        return (
            {"kind": "unix", "column": column, "unit": unit},
            {column},
            Reason(
                "time",
                f"'{column}' holds values like {np.median(numeric[column]):.6g}: "
                f"{'seconds' if unit == 's' else unit} since 1970",
            ),
        )
    dates = _datetime_columns(frame, numeric)
    if dates:
        zone = local_zone()
        sample = str(frame[dates[0]].dropna().iloc[0])
        spec = {"kind": "datetime", "column": dates[0]}
        offset = pd.to_datetime(sample, format="ISO8601", errors="coerce")
        aware = getattr(offset, "tzinfo", None) is not None
        if zone and not aware:
            spec["zone"] = zone
        return (
            spec,
            {dates[0]},
            Reason(
                "time",
                f"'{dates[0]}' holds dates and times such as {sample!r}"
                + (
                    ""
                    if aware
                    else f", read in the time zone {zone or 'UTC'}: check it"
                ),
                uncertain=not aware,
            ),
        )
    if named:
        column = named[0]
        unit = _unit_from_name(column) or "s"
        return (
            {"kind": "elapsed", "column": column, "unit": unit},
            {column},
            Reason(
                "time",
                f"'{column}' grows steadily: taken as a count in {unit}; no column "
                "gives the date",
                uncertain=True,
            ),
        )
    return (
        {"kind": "rate", "rate_sps": 1.0},
        set(),
        Reason(
            "time",
            "no column looks like a time: give the rate the samples were taken at",
            uncertain=True,
        ),
    )


# ----------------------------------------------------------------- signal --


def _environment(
    numeric: dict[str, np.ndarray], used: set[str]
) -> tuple[dict[str, Any], set[str]]:
    spec: dict[str, Any] = {}
    taken: set[str] = set()
    for quantity, pattern in ENVIRONMENT_NAMES:
        for column in numeric:
            if column in used or column in taken or not pattern.search(column):
                continue
            typical = float(np.nanmedian(numeric[column]))
            unit = {
                "temperature_c": "F"
                if re.search("fahrenheit|_f$", column, re.IGNORECASE)
                else "C",
                "humidity_pct": "%",
                "pressure_hpa": "Pa"
                if typical > 20_000
                else ("kPa" if typical < 200 else "hPa"),
                "light_lux": "lux",
            }[quantity]
            spec[quantity] = {"column": column, "unit": unit}
            taken.add(column)
            break
    return spec, taken


def _unit(values: np.ndarray) -> tuple[str, Reason]:
    finite = np.abs(values[np.isfinite(values)])
    typical = float(np.median(finite)) if len(finite) else 0.0
    spread = float(np.percentile(finite, 99)) if len(finite) else 0.0
    whole = bool(len(finite)) and bool(np.all(np.equal(np.mod(finite, 1), 0)))
    if whole and spread > 1000:
        return "uV", Reason(
            "unit",
            f"whole numbers up to {spread:.0f}: perhaps raw converter codes, which "
            "need a scale; taken as µV until you say otherwise",
            uncertain=True,
        )
    if spread < 0.1:
        return "V", Reason(
            "unit",
            f"typical value {typical:.3g}, 99% of values below {spread:.3g}: volts "
            "(0.1 V is already 100 000 µV)",
            uncertain=spread >= 0.01,
        )
    if spread < 200:
        return "mV", Reason(
            "unit",
            f"typical value {typical:.3g}: millivolts are likely, but microvolts "
            "are possible",
            uncertain=True,
        )
    return "uV", Reason(
        "unit", f"typical value {typical:.3g}: microvolts are likely", uncertain=True
    )


UNIT_WRITTEN = re.compile(r"(?:^|[\s_(\[])(nV|uV|µV|mV|V)(?:$|[\s_)\]])")


def _unit_written(name: str) -> str | None:
    """A unit written in a column's name, as in 'CH1 (mV)' or 'signal_uV'."""
    found = UNIT_WRITTEN.search(name)
    if found is None:
        return None
    unit = found.group(1)
    return "uV" if unit == "µV" else unit


def _signal(
    numeric: dict[str, np.ndarray], used: set[str]
) -> tuple[dict[str, Any], Reason, Reason]:
    left = [c for c in numeric if c not in used]
    named = [c for c in left if SIGNAL_NAMES.search(c)]
    chosen = named or left
    if not chosen:
        raise ProposalError("no numeric column is left for the signal")
    prefix = os.path.commonprefix([c.lower() for c in chosen])  # noqa: RUF071
    spec: dict[str, Any]
    if (
        len(chosen) > 1
        and len(prefix) >= 2
        and len(chosen) == len([c for c in left if c.lower().startswith(prefix)])
    ):
        spec = {"pattern": f"{chosen[0][: len(prefix)]}*"}
    else:
        spec = {"columns": list(chosen)}
    spec["combine"] = "separate"
    unit, unit_reason = _unit(np.concatenate([numeric[c] for c in chosen]))
    written = {u for c in chosen if (u := _unit_written(c))}
    if len(written) == 1:
        unit = written.pop()
        unit_reason = Reason(
            "unit", f"the column's name says {'µV' if unit == 'uV' else unit}"
        )
    spec["unit"] = unit
    words = (
        f"{', '.join(repr(c) for c in chosen[:4])}"
        + ("…" if len(chosen) > 4 else "")
        + (
            (" looks like the signal" if len(chosen) == 1 else " look like the signal")
            if named
            else (
                ": the numeric column left"
                if len(chosen) == 1
                else ": the numeric columns left"
            )
        )
    )
    if len(chosen) > 1:
        words += "; each a recording of its own (or their mean, or a difference)"
    return (
        spec,
        Reason("signal", words, uncertain=not named or len(chosen) > 1),
        unit_reason,
    )


# --------------------------------------------------------------- proposal --


def _slug(text: str) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return ("_".join(words) or "structure")[:64]


def read_sample(
    folder: Path, name: str, document: dict[str, Any]
) -> tuple[pd.DataFrame, tuple[str, ...]]:
    """The first rows of a file, as text, read as the structure's files say."""
    files = document.get("files", {})
    options = {
        "sep": files.get("delimiter", ","),
        "decimal": files.get("decimal", "."),
        "encoding": files.get("encoding", "utf-8"),
        "skiprows": files.get("skip_rows", 0),
        "comment": files.get("comment"),
        "header": 0 if files.get("header", True) else None,
        "nrows": SAMPLE_ROWS,
        "dtype": str,
        "keep_default_na": False,
    }
    frame = pd.read_csv(folder / name, **options)
    if files.get("header", True):
        frame.columns = [str(c).strip() for c in frame.columns]
    else:
        frame.columns = [str(i + 1) for i in range(len(frame.columns))]
    return frame, tuple(frame.columns)


def _numbers_of(frame: pd.DataFrame, decimal: str) -> pd.DataFrame:
    if decimal == ",":
        frame = frame.apply(lambda s: s.str.replace(",", ".", regex=False))
    return frame


def propose(folder: Path) -> Proposal:
    """A structure for a folder of files, with the reasons for each part.

    Raises:
        ProposalError: If the folder holds no table it can read.
    """
    names = candidate_files(folder)
    if not names:
        raise ProposalError(
            f"no file in {folder.name} looks like a table ({', '.join(EXTENSIONS)})"
        )
    pattern, pattern_words = _pattern(names)
    matching = [n for n in names if fnmatch.fnmatchcase(Path(n).name, pattern)]
    first = matching[0]
    raw = (folder / first).read_bytes()[:SAMPLE_BYTES]
    encoding = "utf-8"
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        encoding, text = "latin-1", raw.decode("latin-1")
    delimiter, decimal, header, skip, reasons = _sniff(text)
    reasons.insert(
        0,
        Reason(
            "files",
            pattern_words
            + (", in subfolders too" if any("/" in n for n in matching) else ""),
        ),
    )
    if encoding != "utf-8":
        reasons.append(Reason("encoding", "not UTF-8: read as Latin-1", True))
    files_spec: dict[str, Any] = {
        "pattern": pattern,
        "recursive": any("/" in n for n in matching),
        "delimiter": delimiter,
        "decimal": decimal,
        "encoding": encoding,
        "skip_rows": skip,
        "header": header,
    }
    document: dict[str, Any] = {"files": files_spec}
    try:
        frame, columns = read_sample(folder, first, document)
    except (ValueError, UnicodeDecodeError) as problem:
        raise ProposalError(f"{first} cannot be read: {problem}") from None
    numeric = _numeric(_numbers_of(frame, decimal))
    time_spec, used, time_reason = _time(frame, numeric)
    environment, environmental = _environment(numeric, used)
    signal_spec, signal_reason, unit_reason = _signal(numeric, used | environmental)
    split, split_reason = _split(matching)
    reasons += [time_reason, signal_reason, unit_reason, split_reason]
    if environment:
        reasons.append(
            Reason(
                "environment",
                ", ".join(f"'{v['column']}' as {k}" for k, v in environment.items()),
                uncertain=True,
            )
        )
    document = {
        "format": structure.FORMAT_NAME,
        "revision": str(revisions.STRUCTURE),
        "name": _slug(folder.name),
        "title": folder.name,
        "files": files_spec,
        "recordings": {"split": split},
        "time": time_spec,
        "signal": signal_spec,
        "environment": environment,
    }
    try:
        proposed, _, _ = structure.parse(document, "the proposal")
    except StructureError as problem:
        raise ProposalError(str(problem)) from None
    rows = tuple(
        tuple(str(v) for v in row) for row in frame.head(20).itertuples(index=False)
    )
    return Proposal(proposed, tuple(reasons), first, columns, rows)


def fitting(folder: Path, project: Path | None = None) -> list[Found]:
    """Saved structures that can read this folder: files match, columns are there."""
    found, _ = structure.available(project)
    usable = []
    for item in found:
        names = tables.matching_files(folder, item.structure)
        if not names:
            continue
        try:
            _, columns = read_sample(folder, names[0], item.structure.document())
        except (ValueError, UnicodeDecodeError, OSError):
            continue
        if all(c in columns for c in item.structure.required_columns()) and (
            tables.signal_columns(list(columns), item.structure)
        ):
            usable.append(item)
    return usable


# ---------------------------------------------------------------- preview --


@dataclass(frozen=True)
class RecordingPreview:
    """What one recording would be, in figures a person can judge."""

    node: int
    label: str
    role: str
    files: int
    rows: int
    start_t: float
    duration_s: float
    rate_sps: float | None
    segments: int
    deduced_gaps: int
    low_uv: float
    median_uv: float
    high_uv: float
    t: np.ndarray = field(repr=False)
    value_uv: np.ndarray = field(repr=False)


@dataclass(frozen=True)
class Preview:
    """A folder read with a structure, as far as a preview goes."""

    session: Session
    recordings: tuple[RecordingPreview, ...]
    notices: tuple[tuple[str, str, str], ...]
    partial: bool
    """Whether only the first files of each recording were read."""


POINTS = 2000
"""Points drawn per recording in a preview (minimum and maximum kept)."""


def _envelope(t: np.ndarray, v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    if len(v) <= POINTS:
        return t, v
    edges = np.linspace(0, len(v), POINTS // 2 + 1).astype(int)
    ts, vs = [], []
    for a, b in itertools.pairwise(edges):
        if b <= a:
            continue
        chunk = v[a:b]
        low, high = int(np.argmin(chunk)), int(np.argmax(chunk))
        for i in sorted((low, high)):
            ts.append(t[a + i])
            vs.append(chunk[i])
    return np.asarray(ts), np.asarray(vs)


def preview(
    folder: Path, chosen: Structure, name: str | None = None, max_files: int | None = 3
) -> Preview:
    """Read a folder with a structure and sum up what each recording would be.

    Raises:
        mycelia.core.usnea.SessionReadError: If nothing can be read.
    """
    session = tables.read_table_session(folder, chosen, name, max_files=max_files)
    checks = run_checks(session)
    partial = False
    found = []
    every = tables.plan(folder, chosen)
    for number, recording in sorted(session.recordings.items()):
        samples = recording.samples
        t = samples["t_unix"].to_numpy(np.float64)
        v = samples["value_uv"].to_numpy(np.float64)
        clock = (
            samples[CLOCK_COLUMN].to_numpy(np.float64)
            if CLOCK_COLUMN in samples.columns
            else t
        )
        rates = [s.measured_rate_sps for s in recording.segments if s.measured_rate_sps]
        total = len(every[number - 1].files) if number - 1 < len(every) else 0
        partial = partial or len(recording.files) < total
        shown_t, shown_v = _envelope(t, v)
        found.append(
            RecordingPreview(
                node=number,
                label=recording.point,
                role=checks[number].proposal.role.value,
                files=total,
                rows=len(v),
                start_t=float(t[0]),
                duration_s=float(clock[-1] - clock[0]),
                rate_sps=float(np.median(rates)) if rates else None,
                segments=len(recording.segments),
                deduced_gaps=sum(
                    s.after is Interruption.UNDECLARED_GAP for s in recording.segments
                ),
                low_uv=float(np.min(v)),
                median_uv=float(np.median(v)),
                high_uv=float(np.max(v)),
                t=shown_t,
                value_uv=shown_v,
            )
        )
    notices = tuple(
        (n.severity.value, n.code, n.message)
        for n in session.notices
        if n.severity.value != "info"
    )
    return Preview(session, tuple(found), notices, partial)


def describe_rate(rate: float | None) -> str:
    """A rate for people: '20 sps', '1 every 5 s'."""
    if rate is None or not math.isfinite(rate) or rate <= 0:
        return "—"
    if rate >= 1:
        return f"{rate:.3g} sps"
    return f"1 every {1 / rate:.3g} s"


def as_text(proposal: Proposal) -> str:
    """The reasons of a proposal, one per line (for the command line and tests)."""
    out = io.StringIO()
    for reason in proposal.reasons:
        mark = "?" if reason.uncertain else " "
        out.write(f"{mark} {reason.topic:<12} {reason.evidence}\n")
    return out.getvalue()
