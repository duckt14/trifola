# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The session as a whole: revisions, files, manifest, organisms, other files."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from support.usnea import START_T, SessionBuilder, covers, node_of
from trifola.core.notices import Severity
from trifola.core.revisions import Revision
from trifola.core.usnea import SessionReadError, read_session

FIXTURE = (
    Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
)


def severities(session_path: Path, code: str) -> list[Severity]:
    return [n.severity for n in read_session(session_path).notices.with_code(code)]


# ---------------------------------------------------------------- real --


@covers(
    "13-real-session",
    "6.1-before-start",
    "6.1-numbering-start",
    "6.1-quality-redundancy",
    "10-live-analysis",
)
def test_the_session_written_by_usnea_reads_cleanly() -> None:
    session = read_session(FIXTURE)
    assert session.revision == Revision(1, 2)
    # Nothing above information level, and the only information is the first
    # block arriving before "inizio", which the format allows (6.1).
    assert session.notices.at_least(Severity.WARNING) == []
    assert session.notices.codes() == ["time.before-start"]
    recording = session.recordings[1]
    assert recording.organism == "Monstera"
    assert recording.display_unit == "mV"
    assert recording.rows == 12912
    assert recording.samples["sample"].iloc[0] == 177  # a node already on
    assert recording.samples["t_unix"].iloc[0] < session.start_t  # kept, not cut
    assert int(((recording.samples["quality"] & 8) != 0).sum()) == 64
    assert len(recording.segments) == 1
    assert recording.segments[0].measured_rate_sps == pytest.approx(20.0, rel=1e-4)
    assert len(session.environment[100].data) == 127
    assert len(session.diary) > 0
    # grandezze.csv and ensemble.csv are in the folder and simply not needed.


# ----------------------------------------------------------- revisions --


@covers("2-major-unknown")
@pytest.mark.parametrize("revision", ["2.0", "0.9"])
def test_an_unknown_major_is_refused(tmp_path: Path, revision: str) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.revision = revision
    with pytest.raises(SessionReadError, match="major"):
        read_session(builder.build())


@covers("2-minor-newer")
def test_a_newer_minor_is_read_and_its_additions_ignored(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.revision = "1.7"

    def future(manifest: dict[str, Any]) -> None:
        manifest["chiave_futura"] = {"qualcosa": 1}
        node_of(manifest, 1)["campo_nuovo"] = [1, 2]

    builder.patch_manifest(future)
    builder.patch_bytes(
        "nodo_01/campioni_2026-11-23.csv",
        lambda b: b"\n".join(
            line + (b",colonna_nuova" if i == 0 else b",7") if line else line
            for i, line in enumerate(b.split(b"\n"))
        ),
    )
    builder.extra_files["file_futuro.csv"] = b"a,b\n1,2\n"
    session = read_session(builder.build())
    assert session.notices.with_code("revision.newer-minor")
    assert (
        session.notices.with_code("file.unknown-columns")[0].severity is Severity.INFO
    )
    assert not session.notices.at_least(Severity.WARNING)
    assert session.recordings[1].rows == 400


@covers("5-format-name")
def test_another_format_is_refused(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.patch_manifest(lambda m: m.update(formato="altro-formato"))
    with pytest.raises(SessionReadError, match="format"):
        read_session(builder.build())


@covers("5-manifest-missing")
def test_a_folder_without_manifest_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SessionReadError, match="not a USNEA session"):
        read_session(tmp_path)


@covers("5-manifest-malformed")
@pytest.mark.parametrize(
    "content",
    [
        b"{not json",
        b"[1, 2]",
        b'{"formato": "usnea-sessione", "revisione": "uno"}',
        b'{"formato": "usnea-sessione", "revisione": "1.2", "nodi": []}',
    ],
)
def test_a_malformed_manifest_is_refused(tmp_path: Path, content: bytes) -> None:
    path = SessionBuilder.simple(tmp_path).build()
    (path / "sessione.json").write_bytes(content)
    with pytest.raises(SessionReadError):
        read_session(path)


# ------------------------------------------------ revision 1.0 and 1.1 --


@covers("2-1.0-environment-riavvii")
def test_revision_1_0_environment_nodes_with_riavvii(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.revision = "1.0"

    def legacy(manifest: dict[str, Any]) -> None:
        env = node_of(manifest, 100)
        env["riavvii"] = []
        del env["avvii"], env["pacchetti"]
        del manifest["file"]

    builder.patch_manifest(legacy)
    session = read_session(builder.build())
    for code in ("environment.no-packets", "environment.no-boots"):
        assert [n.severity for n in session.notices.with_code(code)] == [Severity.INFO]
    assert not session.notices.with_code("files.no-list")  # 1.0 had no list
    assert not session.notices.at_least(Severity.WARNING)


@covers("2-1.0-organism-partial")
def test_revision_1_0_organism_listing_fewer_nodes(tmp_path: Path) -> None:
    builder = SessionBuilder(tmp_path)
    builder.revision = "1.0"
    builder.organism(1, "Quercia", nodes=[1, 3])  # node 3 configured but absent
    builder.node(1)
    builder.run(1, 0, 101, 200)
    builder.node(2, organism=1, point="foglia")
    builder.run(2, 0, 51, 200)
    path = builder.build()
    session = read_session(path)
    for code in ("organisms.absent-node", "organisms.members"):
        assert [n.severity for n in session.notices.with_code(code)] == [Severity.INFO]
    assert set(session.recordings) == {1, 2}


@covers("2-1.0-boot-start-gap", "2-1.2-strict")
@pytest.mark.parametrize(
    ("revision", "severity"), [("1.0", Severity.INFO), ("1.2", Severity.WARNING)]
)
def test_boot_start_gap_missing(
    tmp_path: Path, revision: str, severity: Severity
) -> None:
    builder = SessionBuilder.simple(tmp_path, environment=False)
    builder.revision = revision
    builder.run(1, 1, 5, 100)  # reboot, samples 1-4 missing, undeclared
    path = builder.build()
    assert severities(path, "gaps.undeclared-boot-start") == [severity]


@covers("2-1.1-counts-larger", "2-1.2-strict")
@pytest.mark.parametrize(
    ("revision", "severity"), [("1.1", Severity.INFO), ("1.2", Severity.WARNING)]
)
def test_counts_larger_than_the_files(
    tmp_path: Path, revision: str, severity: Severity
) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.revision = revision

    def monitoring(manifest: dict[str, Any]) -> None:
        counts = node_of(manifest, 1)["campioni"]
        counts["dal_vivo"] += 500
        counts["ridondanza"] += 3
        counts["persi"] += 2
        node_of(manifest, 100)["pacchetti"]["ricevuti"] += 40

    builder.patch_manifest(monitoring)
    session = read_session(builder.build())
    for code in (
        "counts.live",
        "counts.redundancy",
        "counts.lost",
        "counts.identity",
        "environment.packets",
    ):
        assert [n.severity for n in session.notices.with_code(code)] == [severity], code


@covers("2-1.1-counts-larger")
def test_rows_are_never_tolerated(tmp_path: Path) -> None:
    # "righe" is the rows of the files even in 1.1: a reader counts them itself.
    builder = SessionBuilder.simple(tmp_path)
    builder.revision = "1.1"
    builder.patch_manifest(lambda m: node_of(m, 1)["campioni"].update(righe=999))
    assert severities(builder.build(), "counts.rows") == [Severity.WARNING]


@covers("2-1.1-boots-earlier", "2-1.2-strict")
@pytest.mark.parametrize(
    ("revision", "severity"), [("1.1", Severity.INFO), ("1.2", Severity.WARNING)]
)
def test_boots_and_configurations_starting_earlier(
    tmp_path: Path, revision: str, severity: Severity
) -> None:
    builder = SessionBuilder(tmp_path)
    builder.revision = revision
    builder.organism(1)
    builder.node(1)
    builder.run(1, 2, 300, 200)  # the files start at boot 2

    def earlier(manifest: dict[str, Any]) -> None:
        node = node_of(manifest, 1)
        node["avvii"] = [
            {"avvio": 0, "t_unix": START_T - 900, "accensioni": 8},
            {"avvio": 1, "t_unix": START_T - 400, "accensioni": 9},
            *node["avvii"],
        ]
        node["configurazioni"] = [
            {**node["configurazioni"][0], "avvio": 0, "numero": 1},
            *node["configurazioni"],
        ]

    builder.patch_manifest(earlier)
    session = read_session(builder.build())
    assert [
        n.severity for n in session.notices.with_code("boots.before-recording")
    ] == [severity]
    assert [n.severity for n in session.notices.with_code("config.first-entry")] == [
        severity
    ]
    assert all(n.severity is severity for n in session.notices.with_code("boots.time"))
    # Each row's own configuration word is used either way.
    assert not session.notices.with_code("config.rows-mismatch")


@covers("2-1.1-gaps-before", "2-1.2-strict")
@pytest.mark.parametrize(
    ("revision", "severity"), [("1.1", Severity.INFO), ("1.2", Severity.WARNING)]
)
def test_gaps_before_the_first_sample(
    tmp_path: Path, revision: str, severity: Severity
) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.revision = revision
    builder.gap(1, 0, 40, 10, t_unix=START_T - 5)  # sample 101 is the first written
    session = read_session(builder.build())
    assert [n.severity for n in session.notices.with_code("gaps.before-recording")] == [
        severity
    ]
    assert session.recordings[1].gaps == ()  # not part of the recording


# ---------------------------------------------------- common conventions --


@covers("4-bom")
def test_a_byte_order_mark_is_ignored_and_reported(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    for name in ("sessione.json", "nodo_01/campioni_2026-11-23.csv", "ambiente.csv"):
        builder.patch_bytes(name, lambda b: b"\xef\xbb\xbf" + b)
    session = read_session(builder.build())
    assert {n.file for n in session.notices.with_code("file.bom")} == {
        "sessione.json",
        "nodo_01/campioni_2026-11-23.csv",
        "ambiente.csv",
    }
    assert session.recordings[1].rows == 400


@covers("4-crlf")
def test_crlf_line_endings_are_accepted(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    for name in (
        "nodo_01/campioni_2026-11-23.csv",
        "ambiente.csv",
        "buchi.csv",
        "diario.jsonl",
    ):
        builder.patch_bytes(name, lambda b: b.replace(b"\n", b"\r\n"))
    session = read_session(builder.build())
    assert not session.notices.at_least(Severity.WARNING)
    assert session.recordings[1].rows == 400
    assert len(session.environment[100].data) == 10


@covers("4-incomplete-last-line")
def test_an_incomplete_last_line_is_discarded(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.patch_manifest(
        lambda m: node_of(m, 1)["campioni"].update(righe=399, dal_vivo=399)
    )
    builder.patch_bytes("nodo_01/campioni_2026-11-23.csv", lambda b: b[:-20])
    builder.patch_bytes("ambiente.csv", lambda b: b + b"1795430900.1,4000")
    session = read_session(builder.build())
    files = {n.file for n in session.notices.with_code("file.incomplete-last-line")}
    assert files == {"nodo_01/campioni_2026-11-23.csv", "ambiente.csv"}
    assert session.recordings[1].rows == 399
    assert not session.notices.at_least(Severity.WARNING)


@covers("4-empty-field")
def test_empty_fields_are_missing_values(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    t, clock, *_ = builder.environment[100].rows[3]
    builder.environment[100].rows[3] = (t, clock, None, None, 1012.0, None)
    session = read_session(builder.build())
    row = session.environment[100].data.iloc[3]
    assert row["temperature_c"] != row["temperature_c"]  # NaN
    assert row["pressure_hpa"] == 1012.0


# ---------------------------------------------------------------- manifest --


@covers("5-open-session")
def test_an_open_session_is_read(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.closed = False
    session = read_session(builder.build())
    assert session.end_t is None
    assert session.notices.with_code("session.open")[0].severity is Severity.WARNING
    assert session.recordings[1].rows == 400


@covers("5-file-list")
def test_the_file_list_is_compared_with_the_folder(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.patch_manifest(lambda m: m["file"].append("rapporto.json"))
    builder.extra_files["esportazioni/organismo_01/x.csv"] = b"x\n"  # never listed
    path = builder.build()
    (path / "eventi.csv").write_text("t_unix\n")  # written after the last manifest
    session = read_session(path)
    missing = session.notices.with_code("files.listed-missing")
    assert len(missing) == 1 and "rapporto.json" in missing[0].message
    unlisted = session.notices.with_code("files.unlisted")
    assert len(unlisted) == 1 and unlisted[0].severity is Severity.INFO
    assert "eventi.csv" in unlisted[0].message
    assert "esportazioni" not in unlisted[0].message


@covers("5-file-list")
def test_files_outside_the_session_are_never_read(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)

    def escape(manifest: dict[str, Any]) -> None:
        manifest["file"].append("../segreto.txt")
        node_of(manifest, 1)["file"].append("../segreto.csv")

    builder.patch_manifest(escape)
    session = read_session(builder.build())
    assert (
        session.notices.with_code("files.outside-session")[0].severity is Severity.ERROR
    )
    assert session.recordings[1].rows == 400


@covers("5-file-list")
def test_a_missing_samples_file_is_an_error(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.nodes[1].split_at = 200
    path = builder.build()
    (path / "nodo_01" / "campioni_2026-11-24.csv").unlink()
    session = read_session(path)
    assert (
        session.notices.with_code("samples.missing-file")[0].severity is Severity.ERROR
    )
    assert session.recordings[1].rows == 200


@covers("5-environment-packets", "8-environment")
def test_environment_rows_by_node(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.env(101, rows=4, start_t=START_T + 3)
    path = builder.build()
    lines = (path / "ambiente.csv").read_text().splitlines()
    (path / "ambiente.csv").write_text(
        "\n".join([*lines, lines[1].replace(",100,", ",250,")]) + "\n"
    )
    session = read_session(path)
    assert len(session.environment[100].data) == 10
    assert len(session.environment[101].data) == 4
    assert session.notices.with_code("environment.undeclared-node")[0].node == 250
    assert "node" not in session.environment[100].data.columns


@covers("5-conversion", "11-converted-with-log")
def test_a_session_converted_from_the_packet_log(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.patch_manifest(
        lambda m: m.update(
            conversione={
                "da": "USNEA 1.2",
                "sorgente": "pacchetti.log",
                "cartella_originale": "x",
                "data": "2026-11-18T12:00:00+01:00",
                "limiti": "pause riconosciute solo col firmware 1.1",
            }
        )
    )
    session = read_session(builder.build())
    notice = session.notices.with_code("session.converted")[0]
    assert "pacchetti.log" in notice.message and "firmware 1.1" in notice.message
    assert not session.notices.at_least(Severity.WARNING)


@covers("11-converted-without-log", "6.1-quality-no-raw")
def test_a_session_converted_without_the_packet_log(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    for row in builder.nodes[1].rows:
        row.written = -1234.5 + row.sample / 10
        row.code = row.status = row.word = None
        row.quality = 64

    def converted(manifest: dict[str, Any]) -> None:
        manifest["conversione"] = {
            "da": "USNEA 1.1",
            "sorgente": "raw_data",
            "limiti": "no raw",
        }
        node_of(manifest, 1)["configurazioni"] = []

    builder.patch_manifest(converted)
    session = read_session(builder.build())
    samples = session.recordings[1].samples
    assert samples["code"].isna().all()
    assert samples["value_uv"].iloc[0] == pytest.approx(-1234.5 + 10.1)
    assert not session.notices.with_code("values.missing-raw")
    assert not session.notices.at_least(Severity.WARNING)


# --------------------------------------------------------------- organisms --


@covers("5.1-single-node")
def test_a_single_node_is_the_whole_organism(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.nodes[1].point = "base"
    session = read_session(builder.build())
    assert session.notices.with_code("organisms.single-node-position")
    assert session.recordings[1].organism_reference == 1


@covers("5.1-several-nodes", "5.1-node-mid-session")
def test_an_organism_of_several_nodes(tmp_path: Path) -> None:
    builder = SessionBuilder(tmp_path)
    builder.organism(1, "Quercia", nodes=[1, 2])
    builder.node(1, point="tronco")
    builder.run(1, 0, 101, 300)
    builder.node(2, organism=1, point="foglia")
    builder.run(2, 0, 1, 100, start_t=START_T + 8)  # powered on during the recording
    session = read_session(builder.build())
    assert not session.notices.at_least(Severity.WARNING)
    assert {r.organism for r in session.recordings.values()} == {"Quercia"}
    assert session.recordings[2].point == "foglia"


@covers("5.1-several-nodes", "2-1.2-strict")
def test_organism_membership_must_agree_from_1_1(tmp_path: Path) -> None:
    builder = SessionBuilder(tmp_path)
    builder.organism(1, "Quercia", nodes=[1])
    builder.node(1)
    builder.run(1, 0, 101, 100)
    builder.node(2, organism=1, point="foglia")
    builder.run(2, 0, 1, 100)
    session = read_session(builder.build())
    assert (
        session.notices.with_code("organisms.members")[0].severity is Severity.WARNING
    )


# ------------------------------------------------------------ other files --


@covers("9-diary")
def test_the_diary_is_read_and_its_text_kept(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.diary = [
        json.dumps(
            {
                "t_unix": START_T,
                "ora": "11:45:56",
                "categoria": "nota",
                "livello": 0,
                "nodo": 1,
                "testo": "annaffiata, «nota» con accenti",
            },
            ensure_ascii=False,
        ),
        "{rotta",
        json.dumps({"ora": "11:46:00"}),
    ]
    session = read_session(builder.build())
    assert len(session.diary) == 1
    assert session.diary[0].text == "annaffiata, «nota» con accenti"
    assert session.diary[0].category == "nota" and session.diary[0].node == 1
    assert len(session.notices.with_code("diary.malformed-line")) == 2


def test_missing_optional_files_are_reported(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path, environment=True)
    builder.write_gap_file = False
    path = builder.build()
    (path / "diario.jsonl").unlink()
    (path / "ambiente.csv").unlink()
    session = read_session(path)
    files = {n.file for n in session.notices.with_code("files.missing")}
    assert files == {"buchi.csv", "diario.jsonl", "ambiente.csv"}


def test_the_reader_does_not_touch_the_session(tmp_path: Path) -> None:
    copy = tmp_path / FIXTURE.name
    shutil.copytree(FIXTURE, copy)
    before = {p: p.read_bytes() for p in copy.rglob("*") if p.is_file()}
    read_session(copy)
    after = {p: p.read_bytes() for p in copy.rglob("*") if p.is_file()}
    assert before == after
