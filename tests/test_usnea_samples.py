# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Samples files: order, values, quality, counts, boots and configurations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from mycelia.core.model import SAMPLE_COLUMNS, Interruption
from mycelia.core.notices import Severity
from mycelia.core.usnea import read_session
from mycelia.core.usnea.words import Quality, microvolts
from support.usnea import START_T, SessionBuilder, covers, node_of


def codes_at_least_warning(path: Path) -> list[str]:
    return [n.code for n in read_session(path).notices.at_least(Severity.WARNING)]


@covers("6-multi-day")
def test_daily_files_are_concatenated(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.nodes[1].split_at = 250
    session = read_session(builder.build())
    samples = session.recordings[1].samples
    assert len(samples) == 400
    assert samples["sample"].is_monotonic_increasing
    assert len(session.recordings[1].files) == 2
    assert not session.notices.at_least(Severity.WARNING)


def test_the_sample_table_has_the_documented_columns(tmp_path: Path) -> None:
    samples = (
        read_session(SessionBuilder.simple(tmp_path).build()).recordings[1].samples
    )
    assert tuple(samples.columns) == SAMPLE_COLUMNS
    assert samples["boot"].dtype == np.int64 and samples["quality"].dtype == np.int64


# ------------------------------------------------------------------ order --


@covers("6.3-unconsolidated")
def test_an_unconsolidated_session_is_sorted_and_deduplicated(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.consolidated = False
    rows = builder.nodes[1].rows
    # Recovered samples arriving late, and two duplicates of which the first wins.
    late = rows[100:110]
    first_copy = rows[50]
    rows[:] = rows[:100] + rows[110:] + late
    rows.insert(
        60, type(first_copy)(**{**first_copy.__dict__, "code": first_copy.code})
    )
    rows.append(type(first_copy)(**{**first_copy.__dict__, "code": 12345}))
    session = read_session(builder.build())
    samples = session.recordings[1].samples
    assert len(samples) == 400
    assert samples["sample"].is_monotonic_increasing
    assert (
        samples.loc[samples["sample"] == first_copy.sample, "code"].item()
        == first_copy.code
    )
    assert session.notices.with_code("order.sorted")[0].severity is Severity.INFO
    assert session.notices.with_code("order.conflicting-duplicates")


@covers("6.3-consolidated-disorder")
def test_a_consolidated_session_out_of_order_is_reported(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    order = list(range(400))
    order[10], order[11] = order[11], order[10]
    builder.shuffle[1] = order
    session = read_session(builder.build())
    assert (
        session.notices.with_code("order.not-consolidated")[0].severity
        is Severity.WARNING
    )
    assert session.recordings[1].samples["sample"].is_monotonic_increasing


# ----------------------------------------------------------------- values --


@covers("6.1-value-from-code")
def test_values_are_recomputed_from_the_code(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.row(1, 0, 150).written = 1.0  # wrong by much more than rounding
    session = read_session(builder.build())
    samples = session.recordings[1].samples
    row = samples[samples["sample"] == 150].iloc[0]
    assert row["value_uv"] == pytest.approx(microvolts(int(row["code"]), 16), abs=1e-12)
    assert row["value_uv_written"] == 1.0
    notice = session.notices.with_code("values.written-mismatch")[0]
    assert notice.severity is Severity.WARNING and notice.message.startswith("1 rows")
    # Elsewhere the written value agrees within the four decimals of the file.
    others = samples[samples["sample"] != 150]
    assert np.max(np.abs(others["value_uv"] - others["value_uv_written"])) <= 5e-5


@covers("6.1-value-from-code")
def test_missing_raw_columns_fall_back_to_the_written_value(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    row = builder.row(1, 0, 120)
    row.written = row_value = 42.0
    row.code = None
    session = read_session(builder.build())
    samples = session.recordings[1].samples
    assert samples.loc[samples["sample"] == 120, "value_uv"].item() == row_value
    assert session.notices.with_code("values.missing-raw")


@covers("6.1-quality-corrupted")
def test_corrupted_samples_have_no_value(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.flag(1, 0, 130, 132, Quality.CORRUPTED)
    builder.row(1, 0, 140).quality |= Quality.CORRUPTED
    builder.row(1, 0, 140).written = 3.0  # the format leaves it empty
    session = read_session(builder.build())
    samples = session.recordings[1].samples
    corrupted = samples[(samples["quality"] & int(Quality.CORRUPTED)) != 0]
    assert len(corrupted) == 4 and corrupted["value_uv"].isna().all()
    assert session.notices.with_code("values.corrupted-has-value")
    assert not session.notices.with_code("counts.corrupted")


@covers("6.1-quality-saturation", "6.1-quality-reference")
def test_alarm_flags_agree_with_the_status_byte(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    for sample in range(150, 155):
        row = builder.row(1, 0, sample)
        row.status = 64 | 0b0010
        row.quality |= Quality.SATURATION
    builder.row(1, 0, 160).status = 64 | 0b1_0000  # low reference, not flagged
    builder.row(1, 0, 161).quality |= Quality.SATURATION  # flagged, status clean
    session = read_session(builder.build())
    assert session.notices.with_code("quality.reference-mismatch")[
        0
    ].message.startswith("1 ")
    assert session.notices.with_code("quality.saturation-mismatch")[
        0
    ].message.startswith("1 ")


@covers("6.1-quality-noise-test")
def test_noise_test_flag_agrees_with_bit_11(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.run(1, 0, 501, 50, word=804 | 1 << 11, quality=Quality.NOISE_TEST)
    builder.run(1, 0, 551, 10, word=804 | 1 << 11)  # shorted, but not flagged
    session = read_session(builder.build())
    assert session.notices.with_code("quality.noise-test-mismatch")[
        0
    ].message.startswith("10 ")


@covers("6.1-quality-recovered", "6.1-quality-redundancy", "6.2-counts")
def test_counts_follow_the_quality_flags(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.flag(1, 0, 150, 165, Quality.REDUNDANCY)
    builder.flag(1, 0, 200, 209, Quality.RECOVERED)
    builder.gap(1, 0, 200, 10, recovered=10, lost=0, outcome="recuperato")
    session = read_session(builder.build())
    assert not session.notices.at_least(Severity.WARNING)
    assert session.manifest is not None
    manifest = session.manifest.node(1)
    assert manifest is not None and manifest.samples is not None
    assert (manifest.samples.redundancy, manifest.samples.recovered) == (16, 10)
    assert manifest.samples.live == 390


@covers("2-quality-bits-unknown")
def test_unknown_quality_bits_are_kept(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.flag(1, 0, 300, 304, 128)
    session = read_session(builder.build())
    samples = session.recordings[1].samples
    assert int(((samples["quality"] & 128) != 0).sum()) == 5
    assert (
        session.notices.with_code("quality.unknown-bits")[0].severity is Severity.INFO
    )


@covers("6.2-counts")
@pytest.mark.parametrize(
    ("key", "code"),
    [
        ("righe", "counts.rows"),
        ("dal_vivo", "counts.live"),
        ("ridondanza", "counts.redundancy"),
        ("recuperati", "counts.recovered"),
        ("persi", "counts.lost"),
        ("in_pausa", "counts.paused"),
        ("corrotti", "counts.corrupted"),
    ],
)
def test_each_count_is_checked(tmp_path: Path, key: str, code: str) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.patch_manifest(lambda m: node_of(m, 1)["campioni"].update({key: 7}))
    session = read_session(builder.build())
    assert [n.severity for n in session.notices.with_code(code)] == [Severity.WARNING]


@covers("6.2-counts")
def test_missing_counts_are_reported(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.patch_manifest(lambda m: node_of(m, 1).pop("campioni"))
    assert "counts.missing" in codes_at_least_warning(builder.build())


# ------------------------------------------------- boots and segments --


@covers("5.2-first-written", "6.1-numbering-start")
def test_a_node_already_on_starts_anywhere_without_a_gap(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path, first=98_765)
    session = read_session(builder.build())
    assert not session.notices.at_least(Severity.WARNING)
    assert session.recordings[1].segments[0].after is Interruption.START
    assert session.recordings[1].gaps == ()


@covers("6.1-reboot-from-1", "7-boot-start", "7-reboot-not-gap", "5-boots")
def test_a_reboot_starts_a_new_segment_from_sample_1(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path, environment=False)
    builder.run(1, 1, 4, 100, start_t=START_T + 40)
    builder.gap(1, 1, 1, 3, outcome="irrecuperabile", t_unix=START_T + 39.85)
    session = read_session(builder.build())
    assert not session.notices.at_least(Severity.WARNING)
    segments = session.recordings[1].segments
    assert [s.after for s in segments] == [Interruption.START, Interruption.REBOOT]
    assert segments[1].first_sample == 4
    assert session.manifest is not None
    manifest = session.manifest.node(1)
    assert manifest is not None and [b.boot for b in manifest.boots] == [0, 1]


@covers("5-boots", "2-1.2-strict")
def test_boot_problems_are_reported(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path, environment=False)
    builder.run(1, 1, 1, 50, start_t=START_T + 40)

    def wrong(manifest: dict[str, Any]) -> None:
        node = node_of(manifest, 1)
        node["avvii"][0]["t_unix"] += 3  # not the first live sample
        node["avvii"].pop()  # boot 1 undeclared
        node["avvii"].append(
            {"avvio": 2, "t_unix": START_T + 99}
        )  # no samples, time not null

    builder.patch_manifest(wrong)
    codes = codes_at_least_warning(builder.build())
    assert codes.count("boots.time") == 2
    assert "boots.undeclared" in codes and "boots.numbering" in codes


def test_a_boot_whose_samples_were_all_recovered_needs_no_time_check(
    tmp_path: Path,
) -> None:
    builder = SessionBuilder.simple(tmp_path, environment=False)
    builder.run(1, 1, 1, 20, start_t=START_T + 40, quality=Quality.RECOVERED)
    builder.gap(
        1, 1, 1, 20, recovered=20, lost=0, outcome="recuperato", t_unix=START_T + 40
    )
    session = read_session(builder.build())
    assert not session.notices.with_code("boots.time")


@covers("6.1-before-start")
def test_first_samples_long_before_start_are_reported(tmp_path: Path) -> None:
    builder = SessionBuilder(tmp_path)
    builder.organism(1)
    builder.node(1)
    builder.run(1, 0, 101, 100, start_t=START_T - 30)
    session = read_session(builder.build())
    assert session.recordings[1].rows == 100  # still kept
    assert (
        session.notices.with_code("time.long-before-start")[0].severity
        is Severity.WARNING
    )


def test_clocks_going_backwards_are_reported(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.row(1, 0, 200).t_node_us -= 10_000_000
    builder.row(1, 0, 300).t_unix -= 10
    codes = codes_at_least_warning(builder.build())
    assert "time.node-clock-backwards" in codes and "time.unix-backwards" in codes


# --------------------------------------------------------- configurations --


@covers("6.4-config-change", "5-configurations")
def test_a_configuration_change_during_the_session(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.run(1, 0, 501, 200, word=803)  # gain 8
    session = read_session(builder.build())
    assert not session.notices.at_least(Severity.WARNING)
    samples = session.recordings[1].samples
    late = samples[samples["sample"] == 600].iloc[0]
    assert late["value_uv"] == pytest.approx(microvolts(int(late["code"]), 8))
    assert session.manifest is not None
    manifest = session.manifest.node(1)
    assert manifest is not None and [c.word for c in manifest.configurations] == [
        804,
        803,
    ]


@covers("5-configurations", "2-1.2-strict")
def test_configuration_problems_are_reported(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.run(1, 0, 501, 50, word=803)

    def wrong(manifest: dict[str, Any]) -> None:
        configs = node_of(manifest, 1)["configurazioni"]
        configs[0]["guadagno"] = 32  # disagrees with word 804
        configs.pop()  # the change at sample 501 is not announced

    builder.patch_manifest(wrong)
    session = read_session(builder.build())
    assert session.notices.with_code("config.fields-mismatch")
    notice = session.notices.with_code("config.rows-mismatch")[0]
    assert "50 rows" in notice.message and "sample 501" in notice.message


@covers("5-configurations")
def test_missing_configurations_are_reported(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.patch_manifest(lambda m: node_of(m, 1).update(configurazioni=[]))
    assert "config.missing" in codes_at_least_warning(builder.build())


@covers("6.4-word-invalid")
def test_undefined_configuration_codes_are_reported(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    word = 804 | (1 << 13)  # a reserved bit
    builder.run(1, 0, 501, 20, word=word, rate=20.0)
    session = read_session(builder.build())
    notice = session.notices.with_code("config.word-invalid")[0]
    assert str(word) in notice.message and "reserved" in notice.message


@covers("6.4-chopper-rate")
def test_the_chopper_halves_the_measured_rate(tmp_path: Path) -> None:
    builder = SessionBuilder(tmp_path)
    builder.organism(1)
    builder.node(1)
    builder.run(1, 0, 1, 200, word=804 | 1 << 7, rate=10.0, start_t=START_T)
    session = read_session(builder.build())
    rate = session.recordings[1].segments[0].measured_rate_sps
    assert rate == pytest.approx(10.0, rel=1e-3)


def test_samples_file_without_required_columns(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.patch_bytes(
        "nodo_01/campioni_2026-11-23.csv", lambda b: b.replace(b"numero", b"numeri", 1)
    )
    session = read_session(builder.build())
    assert session.notices.with_code("samples.missing-columns")
    assert session.notices.with_code("samples.none")
    assert session.recordings == {}


def test_empty_key_fields_discard_the_row(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.patch_manifest(
        lambda m: node_of(m, 1)["campioni"].update(righe=399, dal_vivo=399)
    )
    builder.patch_bytes(
        "nodo_01/campioni_2026-11-23.csv", lambda b: b.replace(b"\n0,150,", b"\n0,,", 1)
    )
    session = read_session(builder.build())
    assert (
        session.notices.with_code("samples.empty-key-field")[0].severity
        is Severity.ERROR
    )
    assert session.recordings[1].rows == 399
