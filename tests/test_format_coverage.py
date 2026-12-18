# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Every case of the USNEA format document is covered by a test.

This is the exit criterion of stage 1. ``CASES`` lists what FORMATO_DATI.md
(revision 1.2) asks of a reader, paragraph by paragraph; each test that
exercises a case says so with ``@covers("<case>")``. The meta-test below
reads the test sources and fails if a case has no test, or if a test names a
case that is not in the list (a typo would otherwise hide a gap).
"""

from __future__ import annotations

import re
from pathlib import Path

CASES: dict[str, str] = {
    # 2. Revisions
    "2-major-unknown": "an unknown major revision is refused",
    "2-minor-newer": "a newer minor is read, unknown keys, columns and files ignored",
    "2-quality-bits-unknown": "unknown quality bits are kept and reported",
    "2-1.0-environment-riavvii": "1.0: environmental nodes, riavvii, no pacchetti",
    "2-1.0-organism-partial": "1.0: an organism lists fewer nodes than took part",
    "2-1.0-boot-start-gap": "1.0: samples 1.. after a reboot missing from buchi.csv",
    "2-1.1-counts-larger": "1.1: counts larger than the files",
    "2-1.1-boots-earlier": "1.1: avvii, configurazioni earlier; avvio not from 0",
    "2-1.1-gaps-before": "1.1: buchi.csv lists gaps before the first sample",
    "2-1.2-strict": "1.2: the same departures are warnings, not tolerated",
    # 4. Common conventions
    "4-bom": "a byte-order mark is tolerated and reported",
    "4-crlf": "lines ending in \\r\\n are accepted",
    "4-empty-field": "an empty field is a missing value",
    "4-incomplete-last-line": "an incomplete last line is discarded",
    # 5. Manifest
    "5-format-name": "formato other than usnea-sessione is refused",
    "5-manifest-missing": "a folder without sessione.json is refused",
    "5-manifest-malformed": "a manifest that is not valid JSON or structure is refused",
    "5-open-session": "fine null: an open or interrupted session is read",
    "5-file-list": "the file list: missing and unlisted files",
    "5-boots": "avvii agree with the avvio column and first live samples",
    "5-configurations": "configurazioni agree with the configurazione column",
    "5-environment-packets": "pacchetti.ricevuti is the node's rows in ambiente.csv",
    "5-conversion": "conversione is reported",
    "5.1-single-node": "a single node is the whole organism",
    "5.1-several-nodes": "an organism of several nodes, with its reference",
    "5.1-node-mid-session": "a node that appears during the session",
    "5.2-first-written": "counts and boots start from the first written sample",
    # 6. Samples
    "6-multi-day": "several daily files are concatenated",
    "6.1-numbering-start": "a node already on starts at any number, without a gap",
    "6.1-reboot-from-1": "a reboot starts at 1; the missing first ones in buchi.csv",
    "6.1-before-start": "first samples before inizio are kept",
    "6.1-value-from-code": "valore_uV is recomputed from codice and checked",
    "6.1-quality-corrupted": "CORROTTO: no value, code ignored",
    "6.1-quality-saturation": "SATURAZIONE agrees with stato_adc",
    "6.1-quality-reference": "RIFERIMENTO agrees with stato_adc",
    "6.1-quality-redundancy": "RIDONDANZA is counted",
    "6.1-quality-recovered": "RECUPERATO is counted, not live",
    "6.1-quality-noise-test": "PROVA_RUMORE agrees with bit 11 of the word",
    "6.1-quality-no-raw": "SENZA_GREZZI: empty raw columns, written value used",
    "6.2-counts": "each count of campioni is checked against the files",
    "6.3-unconsolidated": "consolidata false: sorted and deduplicated, first kept",
    "6.3-consolidated-disorder": "consolidata true but out of order is reported",
    "6.4-word": "the configuration word is decoded bit by bit",
    "6.4-word-invalid": "undefined codes and reserved bits are reported",
    "6.4-config-change": "a configuration change during the session",
    "6.4-chopper-rate": "with the chopper the real rate is about half",
    # 7. Gaps
    "7-outcomes": "every esito of buchi.csv",
    "7-pause": "a pause with its motivo; paused = campioni - recuperati - persi",
    "7-mixed": "a gap with both a loss and a pause",
    "7-boot-start": "a gap at the start of a boot begun during the recording",
    "7-organisms-only": "rows for environmental nodes are refused from 1.1",
    "7-reboot-not-gap": "a reboot is not a gap",
    "7-undeclared": "missing samples not in buchi.csv are reported",
    "7-overlap-live": "a gap covering live samples is reported",
    "7-time": "t_unix of a gap is the sample before it",
    # 8-10. Other files
    "8-environment": "ambiente.csv: rows by node, empty readings",
    "9-diary": "diario.jsonl is read, testo kept, malformed lines skipped",
    "10-live-analysis": "the live-analysis files are not needed and are ignored",
    # 11. Converted sessions
    "11-converted-with-log": "a session converted from pacchetti.log",
    "11-converted-without-log": "a session converted without pacchetti.log",
    # 13. Reading
    "13-real-session": "a session written by USNEA itself reads without departures",
}

_COVERS = re.compile(r"""covers\(([^)]*)\)""")
_ID = re.compile(r"""["']([^"']+)["']""")


def _covered() -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for path in Path(__file__).parent.glob("test_*.py"):
        if path.name == Path(__file__).name:
            continue
        for match in _COVERS.finditer(path.read_text(encoding="utf-8")):
            for case in _ID.findall(match.group(1)):
                found.setdefault(case, []).append(path.name)
    return found


def test_every_case_of_the_format_has_a_test() -> None:
    missing = sorted(set(CASES) - set(_covered()))
    assert not missing, f"cases of the format without a test: {missing}"


def test_every_named_case_exists() -> None:
    unknown = sorted(set(_covered()) - set(CASES))
    assert not unknown, f"tests name cases that are not listed: {unknown}"
