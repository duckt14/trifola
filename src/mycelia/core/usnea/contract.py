# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The contract between a node's samples and the manifest.

Given the raw table of one organism node, these functions put it in order,
compute the values MYCELIA uses, and compare every statement the manifest
and ``buchi.csv`` make about the node with what the files contain. Each
departure becomes a notice with a stable code; nothing is silently fixed
except what the format itself says a reader must fix (order and duplicates
of an unconsolidated session, section 6.3).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from mycelia.core.model import SAMPLE_COLUMNS, Gap
from mycelia.core.notices import Notices
from mycelia.core.usnea.manifest import Node
from mycelia.core.usnea.policy import Policy
from mycelia.core.usnea.segments import covered, missing_runs
from mycelia.core.usnea.words import FULL_SCALE_V, KNOWN_QUALITY_BITS, Quality, decode

VALUE_TOLERANCE_UV = 6e-5
"""Largest accepted difference between ``valore_uV`` and the recomputed value.

The file writes four decimals, so rounding alone can differ by 5e-5.
"""

TIME_TOLERANCE_S = 1e-3
"""Largest accepted difference between two statements of the same instant."""

BLOCK = 16
"""Samples per radio block (format, section 6.1)."""

_SATURATION_STATUS_BITS = 0b0000_1110
_REFERENCE_STATUS_BIT = 0b0001_0000


def _key(boot: np.ndarray, sample: np.ndarray) -> np.ndarray:
    """One sortable integer per (boot, sample): sample numbers stay below 2**40."""
    return boot.astype(np.int64) * (1 << 40) + sample.astype(np.int64)


# ------------------------------------------------------------------ order --


def put_in_order(
    table: pd.DataFrame, consolidated: bool, node: int, notices: Notices
) -> pd.DataFrame:
    """Sort by (boot, sample) and drop duplicates, keeping the first (6.3)."""
    keys = _key(table["boot"].to_numpy(), table["sample"].to_numpy())
    in_order = bool(np.all(keys[1:] >= keys[:-1])) if len(keys) > 1 else True
    ordered = table.iloc[np.argsort(keys, kind="stable")].reset_index(drop=True)
    repeated = ordered.duplicated(subset=["boot", "sample"], keep="first")
    duplicates = int(repeated.sum())
    conflicting = duplicates - int(ordered.duplicated(keep="first").sum())
    if consolidated and (not in_order or duplicates):
        notices.warning(
            "order.not-consolidated",
            "The session is marked consolidated, but its samples are "
            f"{'out of order' if not in_order else 'in order'} and contain "
            f"{duplicates} duplicates; they were sorted and deduplicated.",
            node=node,
            rule="6.3",
        )
    elif not consolidated and (not in_order or duplicates):
        notices.info(
            "order.sorted",
            f"The session is not consolidated: samples were sorted and {duplicates} "
            "duplicates removed, keeping the first occurrence.",
            node=node,
            rule="6.3",
        )
    if conflicting > 0:
        notices.warning(
            "order.conflicting-duplicates",
            f"{conflicting} duplicated samples differ from their first occurrence; "
            "the first was kept.",
            node=node,
            rule="6.3",
        )
    return ordered[~repeated].reset_index(drop=True)


# ----------------------------------------------------------------- values --


def compute_values(table: pd.DataFrame, node: int, notices: Notices) -> pd.DataFrame:
    """Add ``value_uv`` and check the raw columns against the quality flags."""
    quality = table["quality"].to_numpy(dtype=np.int64)
    code = table["code"]
    word = table["config_word"]
    written = table["value_uv_written"].to_numpy(dtype=np.float64)
    corrupted = (quality & Quality.CORRUPTED) != 0
    no_raw = (quality & Quality.NO_RAW) != 0

    _check_words(word, node, notices)

    has_raw = (code.notna() & word.notna()).to_numpy()
    usable_word = word.where((word >= 0) & (word <= 0xFFFF))
    gain = np.power(2.0, (usable_word.fillna(0).to_numpy(dtype=np.int64) & 0x7))
    raw = code.fillna(0).to_numpy(dtype=np.float64)
    computed = raw * FULL_SCALE_V / gain / 2**31 * 1e6  # microvolts(), per row
    compute = has_raw & usable_word.notna().to_numpy() & ~corrupted
    value = np.where(compute, computed, np.where(corrupted, np.nan, written))

    differs = (
        compute & ~np.isnan(written) & (np.abs(computed - written) > VALUE_TOLERANCE_UV)
    )
    if differs.any():
        worst = float(np.max(np.abs(computed - written)[differs]))
        notices.warning(
            "values.written-mismatch",
            f"{int(differs.sum())} rows have a 'valore_uV' that differs from the "
            f"value recomputed from 'codice' (largest difference {worst:.6f} µV); "
            "the recomputed value is used.",
            node=node,
            rule="6.1",
        )
    _count(
        notices,
        corrupted & ~np.isnan(written),
        "values.corrupted-has-value",
        "corrupted rows carry a 'valore_uV', which the format leaves empty",
        node,
    )
    _count(
        notices,
        ~corrupted & np.isnan(written),
        "values.missing-value",
        "rows that are not corrupted have an empty 'valore_uV'",
        node,
    )
    _count(
        notices,
        ~corrupted & ~no_raw & ~has_raw,
        "values.missing-raw",
        "rows without SENZA_GREZZI lack 'codice' or 'configurazione'; their "
        "written value is used",
        node,
    )
    _count(
        notices,
        (quality & ~KNOWN_QUALITY_BITS) != 0,
        "quality.unknown-bits",
        "rows carry quality bits this build does not know; they are kept",
        node,
        info=True,
        rule="2",
    )
    _check_flags(table, quality, corrupted, node, notices)

    result = table.copy()
    result["value_uv"] = value
    return result


def _check_words(word: pd.Series, node: int, notices: Notices) -> None:
    for value in sorted(int(w) for w in word.dropna().unique()):
        try:
            problems = decode(value).problems
        except ValueError:
            problems = ["it is outside 0-65535"]
            code = "config.word-out-of-range"
        else:
            code = "config.word-invalid"
        if problems:
            notices.warning(
                code,
                f"Configuration word {value}: {'; '.join(problems)}.",
                node=node,
                rule="6.4",
            )


def _check_flags(
    table: pd.DataFrame,
    quality: np.ndarray,
    corrupted: np.ndarray,
    node: int,
    notices: Notices,
) -> None:
    word = table["config_word"]
    present = word.notna().to_numpy()
    shorted = ((word.fillna(0).to_numpy(dtype=np.int64) >> 11) & 1) == 1
    flagged = (quality & Quality.NOISE_TEST) != 0
    _count(
        notices,
        present & (shorted != flagged),
        "quality.noise-test-mismatch",
        "rows disagree between bit 11 of 'configurazione' and PROVA_RUMORE",
        node,
    )
    status = table["adc_status"]
    known = status.notna().to_numpy() & ~corrupted
    bits = status.fillna(0).to_numpy(dtype=np.int64)
    saturated = (bits & _SATURATION_STATUS_BITS) != 0
    _count(
        notices,
        known & (saturated != ((quality & Quality.SATURATION) != 0)),
        "quality.saturation-mismatch",
        "rows disagree between bits 1-3 of 'stato_adc' and SATURAZIONE",
        node,
    )
    low_reference = (bits & _REFERENCE_STATUS_BIT) != 0
    _count(
        notices,
        known & (low_reference != ((quality & Quality.REFERENCE) != 0)),
        "quality.reference-mismatch",
        "rows disagree between bit 4 of 'stato_adc' and RIFERIMENTO",
        node,
    )


def _count(
    notices: Notices,
    mask: np.ndarray,
    code: str,
    text: str,
    node: int,
    *,
    info: bool = False,
    rule: str = "6.1",
) -> None:
    found = int(np.count_nonzero(mask))
    if found:
        record = notices.info if info else notices.warning
        record(code, f"{found} {text}.", node=node, rule=rule)


# ------------------------------------------------------------------- time --


def check_time(
    table: pd.DataFrame,
    start_t: float,
    end_t: float | None,
    node: int,
    notices: Notices,
) -> None:
    """Clocks run forward inside a boot; first samples may precede ``inizio``."""
    boot = table["boot"].to_numpy(dtype=np.int64)
    same = boot[1:] == boot[:-1]
    node_clock = table["t_node_us"].to_numpy(dtype=np.int64)
    t_unix = table["t_unix"].to_numpy(dtype=np.float64)
    _count(
        notices,
        same & (np.diff(node_clock) <= 0),
        "time.node-clock-backwards",
        "consecutive samples of the same boot do not advance 't_nodo_us'",
        node,
    )
    _count(
        notices,
        same & (np.diff(t_unix) < 0),
        "time.unix-backwards",
        "consecutive samples of the same boot go back in 't_unix'",
        node,
    )
    if table.empty:
        return
    first_word = table["config_word"].dropna()
    rate = 2.5
    if not first_word.empty and 0 <= int(first_word.iloc[0]) <= 0xFFFF:
        rate = decode(int(first_word.iloc[0])).nominal_rate_sps or rate
    allowance = max(2.0, 2 * BLOCK / rate)
    lead = start_t - float(t_unix.min())
    if lead > allowance:
        notices.warning(
            "time.long-before-start",
            f"The first sample is {lead:.3f} s before 'inizio', more than the "
            f"{allowance:.1f} s one block can explain.",
            node=node,
            rule="6.1",
        )
    elif lead > 0:
        notices.info(
            "time.before-start",
            f"The first sample is {lead:.3f} s before 'inizio', as the format "
            "allows for the first block; it is kept.",
            node=node,
            rule="6.1",
        )
    if end_t is not None:
        trail = float(t_unix.max()) - end_t
        if trail > allowance:
            notices.warning(
                "time.after-end",
                f"The last sample is {trail:.3f} s after 'fine'.",
                node=node,
                rule="5",
            )


# ----------------------------------------------------------------- counts --


def check_counts(
    table: pd.DataFrame,
    gaps: list[Gap],
    manifest_node: Node,
    policy: Policy,
    notices: Notices,
) -> None:
    """Compare ``campioni`` with the rows and with ``buchi.csv`` (6.2)."""
    node = manifest_node.number
    declared = manifest_node.samples
    if declared is None:
        notices.warning(
            "counts.missing",
            "The manifest gives no 'campioni' counts.",
            node=node,
            rule="6.2",
        )
        return
    quality = table["quality"].to_numpy(dtype=np.int64)
    recovered = int(np.count_nonzero(quality & Quality.RECOVERED))
    measured = {
        "rows": len(table),
        "live": len(table) - recovered,
        "redundancy": int(np.count_nonzero(quality & Quality.REDUNDANCY)),
        "recovered": recovered,
        "lost": sum(g.lost for g in gaps),
        "paused": sum(g.paused for g in gaps),
        "corrupted": int(np.count_nonzero(quality & Quality.CORRUPTED)),
    }
    names = {
        "rows": "righe",
        "live": "dal_vivo",
        "redundancy": "ridondanza",
        "recovered": "recuperati",
        "lost": "persi",
        "paused": "in_pausa",
        "corrupted": "corrotti",
    }
    for key, found in measured.items():
        stated = getattr(declared, key)
        if stated is None:
            notices.warning(
                f"counts.{key}",
                f"'campioni.{names[key]}' is missing from the manifest.",
                node=node,
                rule="6.2",
            )
            continue
        if stated == found:
            continue
        policy.report(
            notices,
            policy.counts_may_include_monitoring and key != "rows" and stated > found,
            f"counts.{key}",
            f"'campioni.{names[key]}' is {stated}, the files give {found}.",
            node=node,
            rule="6.2",
        )
    if (
        declared.rows is not None
        and declared.live is not None
        and declared.recovered is not None
        and declared.rows != declared.live + declared.recovered
    ):
        policy.report(
            notices,
            policy.counts_may_include_monitoring,
            "counts.identity",
            f"In the manifest 'righe' ({declared.rows}) is not 'dal_vivo' + "
            f"'recuperati' ({declared.live} + {declared.recovered}).",
            node=node,
            rule="6.2",
        )


# ------------------------------------------------------------------ boots --


def check_boots(
    table: pd.DataFrame, manifest_node: Node, policy: Policy, notices: Notices
) -> None:
    """Compare ``avvii`` with the ``avvio`` column (5, 5.2)."""
    node = manifest_node.number
    in_files = sorted(int(b) for b in table["boot"].unique())
    declared = {b.boot: b for b in manifest_node.boots}
    if not declared:
        notices.warning(
            "boots.missing", "The manifest lists no 'avvii'.", node=node, rule="5"
        )
        return
    undeclared = [b for b in in_files if b not in declared]
    if undeclared:
        notices.warning(
            "boots.undeclared",
            f"Boots in the files but not in 'avvii': {undeclared}.",
            node=node,
            rule="5",
        )
    numbers = sorted(declared)
    early = [b for b in numbers if in_files and b < in_files[0]]
    if (in_files and in_files[0] != 0) or early:
        policy.report(
            notices,
            policy.counts_may_include_monitoring,
            "boots.before-recording",
            "'avvii' or the 'avvio' column do not start at 0 with the first "
            "recorded sample.",
            node=node,
            rule="5.2",
        )
    elif numbers != list(range(len(numbers))):
        notices.warning(
            "boots.numbering",
            f"'avvii' are not numbered 0, 1, 2... : {numbers}.",
            node=node,
            rule="5",
        )
    quality = table["quality"].to_numpy(dtype=np.int64)
    live = table[(quality & Quality.RECOVERED) == 0]
    first_live = live.groupby("boot")["t_unix"].min()
    for number, boot in declared.items():
        expected = first_live.get(number)
        if expected is None:
            # Either every sample of the boot was recovered (nothing to compare
            # with), or the boot has no samples and its time must be null.
            if number not in in_files and boot.t_unix is not None:
                policy.report(
                    notices,
                    policy.counts_may_include_monitoring,
                    "boots.time",
                    f"Boot {number} has no samples, so its 't_unix' should be null.",
                    node=node,
                    rule="5",
                )
            continue
        if boot.t_unix is None or abs(boot.t_unix - float(expected)) > TIME_TOLERANCE_S:
            policy.report(
                notices,
                policy.counts_may_include_monitoring,
                "boots.time",
                f"Boot {number}: 't_unix' is {boot.t_unix}, the first live sample "
                f"is at {float(expected):.6f}.",
                node=node,
                rule="5",
            )


# --------------------------------------------------------- configurations --


def check_configurations(
    table: pd.DataFrame, manifest_node: Node, policy: Policy, notices: Notices
) -> None:
    """Compare ``configurazioni`` with the ``configurazione`` column (5)."""
    node = manifest_node.number
    entries = sorted(manifest_node.configurations, key=lambda c: (c.boot, c.sample))
    word = table["config_word"]
    if not entries:
        if word.notna().any():
            notices.warning(
                "config.missing",
                "The manifest lists no 'configurazioni'.",
                node=node,
                rule="5",
            )
        return
    for entry in entries:
        try:
            decoded = decode(entry.word)
        except ValueError:
            continue  # pydantic already bounds the word; defensive only
        stated = (
            entry.gain,
            entry.rate_sps,
            entry.chopper,
            entry.filter,
            entry.noise_test,
        )
        actual = (
            decoded.gain,
            decoded.nominal_rate_sps,
            decoded.chopper,
            decoded.filter,
            decoded.noise_test,
        )
        differing = [
            name
            for name, s, a in zip(
                ("guadagno", "frequenza_sps", "chopper", "filtro", "prova_rumore"),
                stated,
                actual,
                strict=True,
            )
            if s is not None and s != a
        ]
        if differing:
            notices.warning(
                "config.fields-mismatch",
                f"Configuration from boot {entry.boot}, sample {entry.sample}: "
                f"{', '.join(differing)} disagree with word {entry.word}.",
                node=node,
                rule="6.4",
            )
    if table.empty:
        return
    boot = table["boot"].to_numpy(dtype=np.int64)
    sample = table["sample"].to_numpy(dtype=np.int64)
    first = (int(boot[0]), int(sample[0]))
    head = (entries[0].boot, entries[0].sample)
    if head != first:
        policy.report(
            notices,
            policy.counts_may_include_monitoring and head < first,
            "config.first-entry",
            f"The first configuration is from boot {head[0]}, sample {head[1]}; "
            f"the first recorded sample is boot {first[0]}, sample {first[1]}.",
            node=node,
            rule="5.2",
        )
    entry_keys = _key(
        np.array([e.boot for e in entries]), np.array([e.sample for e in entries])
    )
    entry_boots = np.array([e.boot for e in entries], dtype=np.int64)
    entry_words = np.array([e.word for e in entries], dtype=np.int64)
    position = np.searchsorted(entry_keys, _key(boot, sample), side="right") - 1
    valid = position >= 0
    clipped = np.clip(position, 0, None)
    same_boot = valid & (entry_boots[clipped] == boot)
    predicted = np.where(same_boot, entry_words[clipped], -1)
    present = word.notna().to_numpy()
    actual_words = word.fillna(-1).to_numpy(dtype=np.int64)
    wrong = present & (predicted != actual_words)
    if wrong.any():
        at = int(np.flatnonzero(wrong)[0])
        notices.warning(
            "config.rows-mismatch",
            f"{int(wrong.sum())} rows have a 'configurazione' the manifest does not "
            f"announce; the first is boot {int(boot[at])}, sample {int(sample[at])} "
            f"(word {int(actual_words[at])}). Each row's own word is used.",
            node=node,
            rule="5",
        )


# ------------------------------------------------------------------- gaps --


def check_gaps(
    table: pd.DataFrame,
    gaps: list[Gap],
    policy: Policy,
    node: int,
    notices: Notices,
) -> list[Gap]:
    """Compare ``buchi.csv`` with the sample numbers (7).

    Returns:
        The gaps that belong to the recording, in (boot, first) order. Gaps
        before the first recorded sample are left out.
    """
    if table.empty:
        return sorted(gaps, key=lambda g: (g.boot, g.first))
    boot = table["boot"].to_numpy(dtype=np.int64)
    sample = table["sample"].to_numpy(dtype=np.int64)
    recovered_flag = (
        table["quality"].to_numpy(dtype=np.int64) & Quality.RECOVERED
    ) != 0
    t_unix = table["t_unix"].to_numpy(dtype=np.float64)
    keys = _key(boot, sample)
    first_boot = int(boot[0])
    # Sorted by (boot, sample): the first row of each boot holds its first sample.
    boots, first_rows = np.unique(boot, return_index=True)
    first_of_boot = {
        int(b): int(sample[i]) for b, i in zip(boots, first_rows, strict=True)
    }

    kept: list[Gap] = []
    for gap in sorted(gaps, key=lambda g: (g.boot, g.first)):
        start = first_of_boot.get(gap.boot)
        before_recording = gap.boot < first_boot or (
            gap.boot == first_boot
            and start is not None
            and gap.first < start
            and gap.first != 1
        )
        if before_recording:
            policy.report(
                notices,
                policy.counts_may_include_monitoring,
                "gaps.before-recording",
                f"The gap at boot {gap.boot}, sample {gap.first} precedes the first "
                "recorded sample; it is not part of the recording.",
                node=node,
                file="buchi.csv",
                rule="7",
            )
            continue
        low = np.searchsorted(
            keys, _key(np.array([gap.boot]), np.array([gap.first]))[0]
        )
        high = np.searchsorted(
            keys, _key(np.array([gap.boot]), np.array([gap.last]))[0], side="right"
        )
        inside = recovered_flag[low:high]
        live_inside = int(np.count_nonzero(~inside))
        if live_inside:
            notices.warning(
                "gaps.overlaps-live",
                f"The gap at boot {gap.boot}, sample {gap.first} covers {live_inside} "
                "samples that arrived live.",
                node=node,
                file="buchi.csv",
                rule="7",
            )
        if int(np.count_nonzero(inside)) != gap.recovered:
            notices.warning(
                "gaps.recovered-mismatch",
                f"The gap at boot {gap.boot}, sample {gap.first} declares "
                f"{gap.recovered} recovered samples; the files hold "
                f"{int(np.count_nonzero(inside))} with RECUPERATO.",
                node=node,
                file="buchi.csv",
                rule="7",
            )
        if (
            gap.t_unix is not None
            and low > 0
            and keys[low - 1]
            == _key(np.array([gap.boot]), np.array([gap.first - 1]))[0]
        ):
            previous = float(t_unix[low - 1])
            if abs(previous - gap.t_unix) > TIME_TOLERANCE_S:
                notices.warning(
                    "gaps.time",
                    f"The gap at boot {gap.boot}, sample {gap.first} gives 't_unix' "
                    f"{gap.t_unix:.6f}; the sample before it is at {previous:.6f}.",
                    node=node,
                    file="buchi.csv",
                    rule="7",
                )
        kept.append(gap)

    undeclared = [run for run in missing_runs(table) if not covered(*run, kept)]
    if undeclared:
        samples = sum(last - first + 1 for _, first, last in undeclared)
        b, f, _ = undeclared[0]
        notices.warning(
            "gaps.undeclared",
            f"{len(undeclared)} runs of missing samples ({samples} samples) are not "
            f"in buchi.csv; the first starts at boot {b}, sample {f}.",
            node=node,
            file="buchi.csv",
            rule="7",
        )
    for later_boot, start in first_of_boot.items():
        if later_boot == first_boot or start <= 1:
            continue
        if not covered(later_boot, 1, start - 1, kept):
            policy.report(
                notices,
                policy.boot_start_gaps_may_be_missing,
                "gaps.undeclared-boot-start",
                f"Boot {later_boot} starts at sample {start}, but samples 1 to "
                f"{start - 1} are not in buchi.csv.",
                node=node,
                file="buchi.csv",
                rule="7",
            )
    return kept


def finish(table: pd.DataFrame) -> pd.DataFrame:
    """The table with MYCELIA's columns, in order, and compact types."""
    result = table.loc[:, list(SAMPLE_COLUMNS)].copy()
    for column in ("boot", "sample", "t_node_us", "quality"):
        result[column] = result[column].astype(np.int64)
    return result.reset_index(drop=True)
