# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

r"""Reading the individual files of a session.

Each function reads one kind of file, maps the format's column names onto
MYCELIA's, and records in ``notices`` everything it had to tolerate. None of
them decides whether the content agrees with the manifest: that is done once,
in :mod:`mycelia.core.usnea.reader`, with every file in view.

Common rules applied here (format, section 4): UTF-8, comma separator, empty
field for a missing value, ``\r\n`` accepted, and a last line without its
newline discarded, because files only grow at the end and an interrupted
write leaves at most one incomplete line.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pandas as pd

from mycelia.core.model import DiaryEntry, Gap
from mycelia.core.notices import Notices

BOM = b"\xef\xbb\xbf"

SAMPLE_SOURCE_COLUMNS: dict[str, str] = {
    "avvio": "boot",
    "numero": "sample",
    "t_unix": "t_unix",
    "t_nodo_us": "t_node_us",
    "valore_uV": "value_uv_written",
    "codice": "code",
    "stato_adc": "adc_status",
    "configurazione": "config_word",
    "qualita": "quality",
}
"""Format column -> MYCELIA column, for samples files (section 6.1)."""

SAMPLE_REQUIRED = ("avvio", "numero", "t_unix", "t_nodo_us", "valore_uV", "qualita")
"""Columns without which a samples file cannot be used.

``codice``, ``stato_adc`` and ``configurazione`` are columns of every samples
file, but in sessions converted without raw data they are empty; their
absence as columns is therefore an error of a different kind, reported but
not fatal.
"""

_SAMPLE_DTYPES: dict[str, str] = {
    "avvio": "Int64",
    "numero": "Int64",
    "t_unix": "float64",
    "t_nodo_us": "Int64",
    "valore_uV": "float64",
    "codice": "Int64",
    "stato_adc": "Int64",
    "configurazione": "Int64",
    "qualita": "Int64",
}

ENVIRONMENT_SOURCE_COLUMNS: dict[str, str] = {
    "t_unix": "t_unix",
    "t_nodo_us": "t_node_us",
    "nodo": "node",
    "temperatura_C": "temperature_c",
    "umidita_pct": "humidity_pct",
    "pressione_hPa": "pressure_hpa",
    "luce_lux": "light_lux",
}
"""Format column -> MYCELIA column, for ``ambiente.csv`` (section 8)."""

GAP_COLUMNS = (
    "nodo",
    "avvio",
    "primo",
    "campioni",
    "t_unix",
    "durata_s",
    "tipo",
    "motivo",
    "recuperati",
    "persi",
    "esito",
)
"""Columns of ``buchi.csv`` (section 7)."""

GAP_KINDS = frozenset({"perdita", "pausa"})
GAP_REASONS = frozenset({"", "autotest", "configurazione", "controllo", "adc"})
GAP_OUTCOMES = frozenset(
    {"recuperato", "parziale", "irrecuperabile", "interrotto", "non_richiesto", "pausa"}
)


def _clean_bytes(path: Path, relative: str, notices: Notices) -> bytes:
    """The file's bytes with a BOM removed and an incomplete last line cut."""
    raw = path.read_bytes()
    if raw.startswith(BOM):
        notices.warning(
            "file.bom",
            "The file starts with a byte-order mark, which the format excludes; "
            "it was ignored.",
            file=relative,
            rule="4",
        )
        raw = raw[len(BOM) :]
    if raw and not raw.endswith(b"\n"):
        cut = raw.rfind(b"\n")
        dropped = raw[cut + 1 :] if cut >= 0 else raw
        notices.info(
            "file.incomplete-last-line",
            f"The last line had no newline ({len(dropped)} bytes) and was "
            "discarded, as the format prescribes for an interrupted write.",
            file=relative,
            rule="4",
        )
        raw = raw[: cut + 1] if cut >= 0 else b""
    return raw


def _unknown_columns(
    columns: list[str], known: set[str], relative: str, notices: Notices
) -> None:
    extra = [c for c in columns if c not in known]
    if extra:
        notices.info(
            "file.unknown-columns",
            f"Columns not in this build's revision were ignored: {', '.join(extra)}.",
            file=relative,
            rule="2",
        )


def read_samples(
    path: Path, relative: str, node: int, notices: Notices
) -> pd.DataFrame | None:
    """Read one samples file.

    Args:
        path: The file on disk.
        relative: Its path relative to the session folder, for notices.
        node: The node it belongs to, for notices.
        notices: Where to record what was tolerated.

    Returns:
        A table with MYCELIA's column names (``value_uv`` not yet computed),
        in file order, or ``None`` if the file cannot be used at all.
    """
    raw = _clean_bytes(path, relative, notices)
    if not raw.strip():
        notices.error(
            "samples.empty", "The samples file is empty.", node=node, file=relative
        )
        return None
    header = raw.split(b"\n", 1)[0].decode("utf-8", errors="replace").strip()
    columns = header.split(",")
    missing = [c for c in SAMPLE_REQUIRED if c not in columns]
    if missing:
        notices.error(
            "samples.missing-columns",
            f"Required columns are missing: {', '.join(missing)}.",
            node=node,
            file=relative,
            rule="6.1",
        )
        return None
    _unknown_columns(columns, set(SAMPLE_SOURCE_COLUMNS), relative, notices)
    try:
        table = pd.read_csv(
            io.BytesIO(raw),
            usecols=[c for c in columns if c in SAMPLE_SOURCE_COLUMNS],
            dtype={c: t for c, t in _SAMPLE_DTYPES.items() if c in columns},
            keep_default_na=False,
            na_values=[""],
            encoding="utf-8",
        )
    except (ValueError, UnicodeDecodeError) as problem:
        notices.error(
            "samples.unreadable",
            f"The samples file could not be parsed: {problem}.",
            node=node,
            file=relative,
            rule="6.1",
        )
        return None
    for source in ("codice", "stato_adc", "configurazione"):
        if source not in table.columns:
            notices.warning(
                "samples.missing-raw-column",
                f"Column '{source}' is missing; it is treated as empty.",
                node=node,
                file=relative,
                rule="6.1",
            )
            table[source] = pd.array([pd.NA] * len(table), dtype="Int64")
    table = table.rename(columns=SAMPLE_SOURCE_COLUMNS)
    for key in ("boot", "sample", "t_unix", "t_node_us", "quality"):
        empty = int(table[key].isna().sum())
        if empty:
            notices.error(
                "samples.empty-key-field",
                f"{empty} rows have an empty '{key}'; they were discarded.",
                node=node,
                file=relative,
                rule="6.1",
            )
            table = table[table[key].notna()]
    return table.reset_index(drop=True)


def read_gaps(path: Path, notices: Notices) -> list[Gap]:
    """Read ``buchi.csv``. Malformed rows are reported and skipped."""
    relative = path.name
    raw = _clean_bytes(path, relative, notices)
    if not raw.strip():
        notices.warning(
            "gaps.empty-file",
            "buchi.csv is empty, without even its header.",
            file=relative,
            rule="7",
        )
        return []
    table = pd.read_csv(
        io.BytesIO(raw), dtype=str, keep_default_na=False, encoding="utf-8"
    )
    missing = [c for c in GAP_COLUMNS if c not in table.columns]
    if missing:
        notices.error(
            "gaps.missing-columns",
            f"Required columns are missing: {', '.join(missing)}.",
            file=relative,
            rule="7",
        )
        return []
    _unknown_columns(list(table.columns), set(GAP_COLUMNS), relative, notices)
    gaps: list[Gap] = []
    for index, row in table.iterrows():
        line = int(str(index)) + 2  # header is line 1
        try:
            gap = Gap(
                node=int(row["nodo"]),
                boot=int(row["avvio"]),
                first=int(row["primo"]),
                count=int(row["campioni"]),
                t_unix=float(row["t_unix"]) if row["t_unix"] else None,
                duration_s=float(row["durata_s"]) if row["durata_s"] else None,
                kind=row["tipo"],
                reason=row["motivo"],
                recovered=int(row["recuperati"] or 0),
                lost=int(row["persi"] or 0),
                outcome=row["esito"],
            )
        except ValueError as problem:
            notices.warning(
                "gaps.malformed-row",
                f"Line {line} could not be read ({problem}); it was skipped.",
                file=relative,
                rule="7",
            )
            continue
        _check_gap_row(gap, line, relative, notices)
        gaps.append(gap)
    return gaps


def _check_gap_row(gap: Gap, line: int, relative: str, notices: Notices) -> None:
    problems: list[tuple[str, bool, str]] = [
        (
            "gaps.unknown-kind",
            True,
            f"kind '{gap.kind}' is neither 'perdita' nor 'pausa'.",
        ),
        (
            "gaps.unknown-reason",
            False,
            f"reason '{gap.reason}' is not one this build knows.",
        ),
        (
            "gaps.unknown-outcome",
            True,
            f"outcome '{gap.outcome}' is not defined by the format.",
        ),
        (
            "gaps.bad-range",
            True,
            "a gap must start at sample 1 or later and cover at least one sample.",
        ),
        (
            "gaps.counts",
            True,
            f"recovered ({gap.recovered}) plus lost ({gap.lost}) exceed the "
            f"missing samples ({gap.count}).",
        ),
    ]
    applies = (
        gap.kind not in GAP_KINDS,
        gap.reason not in GAP_REASONS,
        gap.outcome not in GAP_OUTCOMES,
        gap.count < 1 or gap.first < 1,
        gap.recovered < 0 or gap.lost < 0 or gap.paused < 0,
    )
    for (code, serious, text), found in zip(problems, applies, strict=True):
        if not found:
            continue
        record = notices.warning if serious else notices.info
        record(code, f"Line {line}: {text}", node=gap.node, file=relative, rule="7")


def read_environment(path: Path, notices: Notices) -> pd.DataFrame | None:
    """Read ``ambiente.csv``, with MYCELIA's column names."""
    relative = path.name
    raw = _clean_bytes(path, relative, notices)
    if not raw.strip():
        notices.warning(
            "environment.empty-file", "ambiente.csv is empty.", file=relative, rule="8"
        )
        return None
    table = pd.read_csv(
        io.BytesIO(raw), keep_default_na=False, na_values=[""], encoding="utf-8"
    )
    missing = [c for c in ("t_unix", "nodo") if c not in table.columns]
    if missing:
        notices.error(
            "environment.missing-columns",
            f"Required columns are missing: {', '.join(missing)}.",
            file=relative,
            rule="8",
        )
        return None
    _unknown_columns(
        list(table.columns), set(ENVIRONMENT_SOURCE_COLUMNS), relative, notices
    )
    table = table[[c for c in table.columns if c in ENVIRONMENT_SOURCE_COLUMNS]]
    table = table.rename(columns=ENVIRONMENT_SOURCE_COLUMNS)
    for column in ENVIRONMENT_SOURCE_COLUMNS.values():
        if column not in table.columns:
            table[column] = float("nan")
    return table


def read_diary(path: Path, notices: Notices) -> list[DiaryEntry]:
    """Read ``diario.jsonl``. The ``testo`` field is kept, never interpreted."""
    relative = path.name
    raw = _clean_bytes(path, relative, notices)
    entries: list[DiaryEntry] = []
    for number, line in enumerate(
        raw.decode("utf-8", errors="replace").splitlines(), 1
    ):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            entries.append(
                DiaryEntry(
                    t_unix=float(item["t_unix"]),
                    time=str(item.get("ora", "")),
                    category=str(item.get("categoria", "")),
                    level=int(item.get("livello", 0)),
                    node=int(item["nodo"]) if item.get("nodo") is not None else None,
                    text=str(item.get("testo", "")),
                )
            )
        except (ValueError, KeyError, TypeError) as problem:
            notices.warning(
                "diary.malformed-line",
                f"Line {number} could not be read ({problem}); it was skipped.",
                file=relative,
                rule="9",
            )
    return entries
