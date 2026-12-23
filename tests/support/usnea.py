# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Building synthetic USNEA sessions for tests.

:class:`SessionBuilder` writes a session folder that is, by default, exactly
consistent with revision 1.2 of the format: the manifest's boots,
configurations, counts and file list are derived from the rows and gaps the
test put in. A test then breaks one thing on purpose, either in the data
(drop rows, flag them, reorder them) or in the manifest (``patch_manifest``)
or in the bytes of a file (``patch_bytes``), and checks that the reader says
exactly that.

Every value written follows the format: µV from the code with the gain of the
configuration word, four decimals; ``t_unix`` with six.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from trifola.core.usnea.words import Quality, decode, microvolts

START_T = 1_795_430_756.5
"""``inizio.t_unix`` of every synthetic session: 2026-11-23 10:45:56 UTC."""

DEFAULT_WORD = 804
"""Gain 16, 20 samples per second, chopper off, SINC4."""


@dataclass
class Row:
    """One row of a samples file, with the format's meaning."""

    boot: int
    sample: int
    t_unix: float
    t_node_us: int
    code: int | None
    status: int | None
    word: int | None
    quality: int = 0
    written: float | None = None
    """Override of ``valore_uV``; ``None`` computes it from the code."""
    blank_value: bool = False
    """Write an empty ``valore_uV`` whatever the code."""

    def value_text(self) -> str:
        if self.blank_value:
            return ""
        if self.written is not None:
            return f"{self.written:.4f}"
        if self.quality & Quality.CORRUPTED or self.code is None or self.word is None:
            return ""
        return f"{microvolts(self.code, decode(self.word).gain):.4f}"

    def csv(self) -> str:
        def text(v: int | None) -> str:
            return "" if v is None else str(v)

        return ",".join(
            [
                str(self.boot),
                str(self.sample),
                f"{self.t_unix:.6f}",
                str(self.t_node_us),
                self.value_text(),
                text(self.code),
                text(self.status),
                text(self.word),
                str(self.quality),
            ]
        )


SAMPLE_HEADER = (
    "avvio,numero,t_unix,t_nodo_us,valore_uV,codice,stato_adc,configurazione,qualita"
)
GAP_HEADER = (
    "nodo,avvio,primo,campioni,t_unix,durata_s,tipo,motivo,recuperati,persi,esito"
)
ENV_HEADER = "t_unix,t_nodo_us,nodo,temperatura_C,umidita_pct,pressione_hPa,luce_lux"


@dataclass
class NodeSpec:
    """An organism node and its rows."""

    number: int
    organism: int
    mac: str
    point: str = ""
    unit: str = "uV"
    rows: list[Row] = field(default_factory=list)
    split_at: int | None = None
    """Write the rows in two files, the second from this row index on."""


@dataclass
class EnvSpec:
    """An environmental node and its rows ``(t_unix, t_node_us, values...)``."""

    number: int
    mac: str
    rows: list[
        tuple[float, int, float | None, float | None, float | None, float | None]
    ] = field(default_factory=list)


class SessionBuilder:
    """A consistent revision-1.2 session, to be broken on purpose."""

    def __init__(
        self, folder: Path, name: str = "sessione_2026-11-23_11-45-56"
    ) -> None:
        self.path = folder / name
        self.revision = "1.2"
        self.consolidated = True
        self.closed = True
        self.organisms: list[dict[str, Any]] = []
        self.nodes: dict[int, NodeSpec] = {}
        self.environment: dict[int, EnvSpec] = {}
        self.gaps: list[dict[str, Any]] = []
        self.diary: list[str] = []
        self.extra_files: dict[str, bytes] = {}
        self._manifest_patches: list[Callable[[dict[str, Any]], None]] = []
        self._byte_patches: list[tuple[str, Callable[[bytes], bytes]]] = []
        self.shuffle: dict[int, list[int]] = {}
        self.write_gap_file = True

    # ----------------------------------------------------------- content --

    def organism(
        self,
        reference: int,
        name: str = "Quercia",
        nodes: list[int] | None = None,
        unit: str = "uV",
    ) -> SessionBuilder:
        self.organisms.append(
            {
                "riferimento": reference,
                "nome": name,
                "tipo": "pianta",
                "unita": unit,
                "nodi": nodes if nodes is not None else [reference],
            }
        )
        return self

    def node(
        self,
        number: int,
        organism: int | None = None,
        mac: str | None = None,
        point: str = "",
    ) -> NodeSpec:
        spec = NodeSpec(
            number,
            organism if organism is not None else number,
            mac or f"5A:11:A7:00:00:{number:02X}",
            point,
        )
        self.nodes[number] = spec
        return spec

    def run(
        self,
        node: int,
        boot: int,
        first: int,
        count: int,
        *,
        start_t: float | None = None,
        word: int = DEFAULT_WORD,
        rate: float | None = None,
        quality: int = 0,
        status: int = 64,
        amplitude: float = 4e7,
        offset: int = -50_000_000,
    ) -> None:
        """Append ``count`` consecutive samples numbered from ``first``."""
        spec = self.nodes[node]
        nominal = rate or decode(word).nominal_rate_sps or 20.0
        step = 1.0 / nominal
        if start_t is None:
            start_t = spec.rows[-1].t_unix + step if spec.rows else START_T - 0.2
        clock0 = 20_000_000 + int((first - 1) * step * 1e6)
        for i in range(count):
            number = first + i
            code = (
                int(offset + amplitude * math.sin(number / 50.0))
                + (number * 7919) % 401
            )
            spec.rows.append(
                Row(
                    boot,
                    number,
                    start_t + i * step,
                    clock0 + int(i * step * 1e6),
                    code,
                    status,
                    word,
                    quality,
                )
            )

    def drop(self, node: int, boot: int, first: int, last: int) -> None:
        """Remove samples ``first..last`` of ``boot`` (they become missing)."""
        spec = self.nodes[node]
        spec.rows = [
            r for r in spec.rows if not (r.boot == boot and first <= r.sample <= last)
        ]

    def row(self, node: int, boot: int, sample: int) -> Row:
        return next(
            r for r in self.nodes[node].rows if (r.boot, r.sample) == (boot, sample)
        )

    def flag(self, node: int, boot: int, first: int, last: int, flag: int) -> None:
        for r in self.nodes[node].rows:
            if r.boot == boot and first <= r.sample <= last:
                r.quality |= int(flag)

    def gap(
        self,
        node: int,
        boot: int,
        first: int,
        count: int,
        *,
        kind: str = "perdita",
        reason: str = "",
        recovered: int = 0,
        lost: int | None = None,
        outcome: str = "irrecuperabile",
        t_unix: float | None = None,
    ) -> None:
        """Declare a gap; ``t_unix`` defaults to the sample before it."""
        if lost is None:
            lost = 0 if kind == "pausa" else count - recovered
        if t_unix is None:
            before = [
                r
                for r in self.nodes[node].rows
                if r.boot == boot and r.sample == first - 1
            ]
            t_unix = before[0].t_unix if before else START_T
        self.gaps.append(
            {
                "nodo": node,
                "avvio": boot,
                "primo": first,
                "campioni": count,
                "t_unix": t_unix,
                "durata_s": count / 20.0,
                "tipo": kind,
                "motivo": reason,
                "recuperati": recovered,
                "persi": lost,
                "esito": outcome,
            }
        )

    def env(
        self,
        number: int = 100,
        rows: int = 10,
        start_t: float | None = None,
        period: float = 5.0,
    ) -> EnvSpec:
        spec = EnvSpec(number, f"5A:11:A7:00:00:{number:02X}")
        t0 = START_T + 2.0 if start_t is None else start_t
        for i in range(rows):
            spec.rows.append(
                (
                    t0 + i * period,
                    40_000_000 + int(i * period * 1e6),
                    20.9 + i / 100,
                    48.1,
                    1012.0,
                    300.0 + i,
                )
            )
        self.environment[number] = spec
        return spec

    def patch_manifest(
        self, change: Callable[[dict[str, Any]], None]
    ) -> SessionBuilder:
        self._manifest_patches.append(change)
        return self

    def patch_bytes(
        self, relative: str, change: Callable[[bytes], bytes]
    ) -> SessionBuilder:
        self._byte_patches.append((relative, change))
        return self

    # ------------------------------------------------------------- build --

    @classmethod
    def simple(
        cls,
        folder: Path,
        samples: int = 400,
        first: int = 101,
        environment: bool = True,
    ) -> SessionBuilder:
        """One organism node with ``samples`` samples from ``first``, plus node 100."""
        builder = cls(folder)
        builder.organism(1, "Quercia")
        builder.node(1)
        builder.run(1, 0, first, samples)
        if environment:
            builder.env()
        return builder

    def _node_files(self, spec: NodeSpec) -> list[tuple[str, list[Row]]]:
        rows = list(spec.rows)
        if spec.number in self.shuffle:
            rows = [rows[i] for i in self.shuffle[spec.number]]
        folder = f"nodo_{spec.number:02d}"
        if spec.split_at is None:
            return [(f"{folder}/campioni_2026-11-23.csv", rows)]
        return [
            (f"{folder}/campioni_2026-11-23.csv", rows[: spec.split_at]),
            (f"{folder}/campioni_2026-11-24.csv", rows[spec.split_at :]),
        ]

    def _derive_node(self, spec: NodeSpec, files: list[str]) -> dict[str, Any]:
        rows = sorted(spec.rows, key=lambda r: (r.boot, r.sample))
        unique: dict[tuple[int, int], Row] = {}
        for r in rows:
            unique.setdefault((r.boot, r.sample), r)
        rows = list(unique.values())
        boots: list[dict[str, Any]] = []
        configs: list[dict[str, Any]] = []
        previous: tuple[int, int | None] | None = None
        for r in rows:
            if not boots or boots[-1]["avvio"] != r.boot:
                live = [
                    x
                    for x in rows
                    if x.boot == r.boot and not x.quality & Quality.RECOVERED
                ]
                boots.append(
                    {
                        "avvio": r.boot,
                        "t_unix": live[0].t_unix if live else None,
                        "accensioni": 10 + r.boot,
                        "motivo": "accensione",
                    }
                )
            key = (r.boot, r.word)
            if r.word is not None and key != previous:
                d = decode(r.word)
                configs.append(
                    {
                        "avvio": r.boot,
                        "numero": r.sample,
                        "t_unix": r.t_unix,
                        "parola": r.word,
                        "guadagno": d.gain,
                        "frequenza_sps": d.nominal_rate_sps,
                        "chopper": d.chopper,
                        "filtro": d.filter,
                        "prova_rumore": d.noise_test,
                    }
                )
                previous = key
        mine = [g for g in self.gaps if g["nodo"] == spec.number]
        recovered = sum(1 for r in rows if r.quality & Quality.RECOVERED)
        return {
            "numero": spec.number,
            "ruolo": "organismo",
            "mac": spec.mac,
            "firmware": "pianta 1.2",
            "organismo": spec.organism,
            "punto": spec.point,
            "percorso_cm": None,
            "unita": spec.unit,
            "file": files,
            "avvii": boots,
            "configurazioni": configs,
            "campioni": {
                "righe": len(rows),
                "dal_vivo": len(rows) - recovered,
                "ridondanza": sum(1 for r in rows if r.quality & Quality.REDUNDANCY),
                "recuperati": recovered,
                "persi": sum(g["persi"] for g in mine),
                "in_pausa": sum(
                    g["campioni"] - g["recuperati"] - g["persi"] for g in mine
                ),
                "corrotti": sum(1 for r in rows if r.quality & Quality.CORRUPTED),
            },
            "orologio": {"deriva_ppm": 10.0},
            "memoria_reinvio_blocchi": 1024,
        }

    def build(self) -> Path:
        """Write the folder and return its path."""
        self.path.mkdir(parents=True)
        written: dict[str, bytes] = {}
        nodes: list[dict[str, Any]] = []
        for spec in sorted(self.nodes.values(), key=lambda s: s.number):
            parts = self._node_files(spec)
            for relative, rows in parts:
                written[relative] = (
                    SAMPLE_HEADER + "\n" + "".join(r.csv() + "\n" for r in rows)
                ).encode()
            nodes.append(self._derive_node(spec, [p for p, _ in parts]))
        env_lines = [ENV_HEADER]
        for env in sorted(self.environment.values(), key=lambda s: s.number):
            for t, clock, *values in env.rows:
                cells = ["" if v is None else f"{v}" for v in values]
                env_lines.append(
                    ",".join([f"{t:.6f}", str(clock), str(env.number), *cells])
                )
            nodes.append(
                {
                    "numero": env.number,
                    "ruolo": "ambiente",
                    "mac": env.mac,
                    "firmware": "ambiente 1.1",
                    "sensori": ["BME280", "BH1750"],
                    "avvii": [
                        {
                            "avvio": 0,
                            "t_unix": env.rows[0][0] if env.rows else None,
                            "accensioni": 5,
                            "motivo": "accensione",
                        }
                    ],
                    "pacchetti": {"ricevuti": len(env.rows), "persi": 0},
                }
            )
        if self.environment:
            written["ambiente.csv"] = ("\n".join(env_lines) + "\n").encode()
        if self.write_gap_file:
            written["buchi.csv"] = (
                GAP_HEADER
                + "\n"
                + "".join(
                    ",".join(str(g[c]) for c in GAP_HEADER.split(",")) + "\n"
                    for g in self.gaps
                )
            ).encode()
        written["diario.jsonl"] = "".join(
            line + "\n"
            for line in self.diary
            or [
                json.dumps(
                    {
                        "t_unix": START_T,
                        "ora": "11:45:56",
                        "categoria": "registrazione",
                        "livello": 0,
                        "testo": "registrazione avviata",
                    },
                    ensure_ascii=False,
                )
            ]
        ).encode()
        written.update(self.extra_files)
        manifest: dict[str, Any] = {
            "formato": "usnea-sessione",
            "revisione": self.revision,
            "programma": {"nome": "USNEA", "versione": "1.5"},
            "inizio": {
                "t_unix": START_T,
                "locale": "2026-11-23T11:45:56+01:00",
                "fuso": "CET",
            },
            "fine": (
                {
                    "t_unix": START_T + 3600.0,
                    "locale": "2026-11-23T12:45:56+01:00",
                    "fuso": "CET",
                }
                if self.closed
                else None
            ),
            "sorgente": "test",
            "organismi": self.organisms,
            "nodi": nodes,
            "conversione": None,
            "consolidata": self.consolidated,
            "file": sorted(
                [
                    *(w for w in written if not w.startswith("esportazioni/")),
                    "sessione.json",
                ]
            ),
        }
        for change in self._manifest_patches:
            change(manifest)
        written["sessione.json"] = (
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
        ).encode()
        for relative, edit in self._byte_patches:
            written[relative] = edit(written[relative])
        for relative, data in written.items():
            target = self.path / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return self.path


def node_of(manifest: dict[str, Any], number: int) -> dict[str, Any]:
    """The manifest entry of a node, for patches."""
    return next(n for n in manifest["nodi"] if n["numero"] == number)


def covers(*cases: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Mark a test as covering cases of the format (see test_format_coverage)."""

    def mark(test: Callable[..., Any]) -> Callable[..., Any]:
        return test

    return mark
