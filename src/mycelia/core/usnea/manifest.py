# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The session manifest, ``sessione.json`` (format, section 5).

The models read the Italian key names of the format through aliases and
expose English attribute names inside MYCELIA, as the conventions require.
Unknown keys are ignored, as a minor revision may add them (section 2).

Validation here is structural only: types and required keys. Whether the
manifest agrees with the files is the business of the checks.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

FORMAT_NAME = "usnea-sessione"


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True, frozen=True)


class Instant(_Model):
    """A moment in the session, absolute and local."""

    t_unix: float
    local: str | None = Field(default=None, alias="locale")
    zone: str | None = Field(default=None, alias="fuso")


class Program(_Model):
    """The program that wrote the session."""

    name: str | None = Field(default=None, alias="nome")
    version: str | None = Field(default=None, alias="versione")


class Boot(_Model):
    """One power-on of a node seen in the recording (``avvii``)."""

    boot: int = Field(alias="avvio", ge=0)
    t_unix: float | None = None
    power_ons: int | None = Field(default=None, alias="accensioni")
    reason: str | None = Field(default=None, alias="motivo")


class Configuration(_Model):
    """A configuration valid from a given sample (``configurazioni``)."""

    boot: int = Field(alias="avvio", ge=0)
    sample: int = Field(alias="numero", ge=0)
    t_unix: float | None = None
    word: int = Field(alias="parola", ge=0, le=0xFFFF)
    gain: int | None = Field(default=None, alias="guadagno")
    rate_sps: float | None = Field(default=None, alias="frequenza_sps")
    chopper: bool | None = None
    filter: str | None = Field(default=None, alias="filtro")
    noise_test: bool | None = Field(default=None, alias="prova_rumore")


class SampleCounts(_Model):
    """The final counts of a node's samples (section 6.2).

    No bounds here: a wrong count is a finding about the session, reported
    by the checks, not a reason to refuse reading it.
    """

    rows: int | None = Field(default=None, alias="righe")
    live: int | None = Field(default=None, alias="dal_vivo")
    redundancy: int | None = Field(default=None, alias="ridondanza")
    recovered: int | None = Field(default=None, alias="recuperati")
    lost: int | None = Field(default=None, alias="persi")
    paused: int | None = Field(default=None, alias="in_pausa")
    corrupted: int | None = Field(default=None, alias="corrotti")


class PacketCounts(_Model):
    """Packets of an environmental node (revision 1.1 onwards)."""

    received: int | None = Field(default=None, alias="ricevuti")
    lost: int | None = Field(default=None, alias="persi")


class Clock(_Model):
    """The node's clock as USNEA measured it."""

    drift_ppm: float | None = Field(default=None, alias="deriva_ppm")


class Node(_Model):
    """A node, organism or environmental."""

    number: int = Field(alias="numero", ge=0)
    role: str = Field(alias="ruolo")
    mac: str | None = None
    firmware: str | None = None
    organism: int | None = Field(default=None, alias="organismo")
    point: str | None = Field(default=None, alias="punto")
    path_cm: float | None = Field(default=None, alias="percorso_cm")
    unit: str | None = Field(default=None, alias="unita")
    files: tuple[str, ...] = Field(default=(), alias="file")
    boots: tuple[Boot, ...] = Field(default=(), alias="avvii")
    legacy_reboots: tuple[Any, ...] | None = Field(default=None, alias="riavvii")
    configurations: tuple[Configuration, ...] = Field(
        default=(), alias="configurazioni"
    )
    clock: Clock | None = Field(default=None, alias="orologio")
    resend_blocks: int | None = Field(default=None, alias="memoria_reinvio_blocchi")
    samples: SampleCounts | None = Field(default=None, alias="campioni")
    sensors: tuple[str, ...] = Field(default=(), alias="sensori")
    packets: PacketCounts | None = Field(default=None, alias="pacchetti")

    @property
    def is_organism(self) -> bool:
        """Whether this is a node on an organism."""
        return self.role == "organismo"

    @property
    def is_environment(self) -> bool:
        """Whether this is an environmental node."""
        return self.role == "ambiente"


class Organism(_Model):
    """An organism and the nodes that measured it in this session (5.1)."""

    reference: int = Field(alias="riferimento")
    name: str = Field(alias="nome")
    kind: str | None = Field(default=None, alias="tipo")
    unit: str | None = Field(default=None, alias="unita")
    nodes: tuple[int, ...] = Field(default=(), alias="nodi")


class Conversion(_Model):
    """How the session was obtained from an older one (section 11)."""

    source_program: str | None = Field(default=None, alias="da")
    source: str | None = Field(default=None, alias="sorgente")
    original_folder: str | None = Field(default=None, alias="cartella_originale")
    date: str | None = Field(default=None, alias="data")
    limits: str | None = Field(default=None, alias="limiti")


class Manifest(_Model):
    """The whole of ``sessione.json``."""

    format: str = Field(alias="formato")
    revision: str = Field(alias="revisione")
    program: Program | None = Field(default=None, alias="programma")
    start: Instant = Field(alias="inizio")
    end: Instant | None = Field(default=None, alias="fine")
    consolidated: bool = Field(default=False, alias="consolidata")
    source: str | None = Field(default=None, alias="sorgente")
    organisms: tuple[Organism, ...] = Field(default=(), alias="organismi")
    nodes: tuple[Node, ...] = Field(default=(), alias="nodi")
    conversion: Conversion | None = Field(default=None, alias="conversione")
    files: tuple[str, ...] | None = Field(default=None, alias="file")

    def node(self, number: int) -> Node | None:
        """The node with this number, if present."""
        return next((n for n in self.nodes if n.number == number), None)

    @property
    def organism_nodes(self) -> tuple[Node, ...]:
        """Nodes on organisms, in manifest order."""
        return tuple(n for n in self.nodes if n.is_organism)

    @property
    def environment_nodes(self) -> tuple[Node, ...]:
        """Environmental nodes, in manifest order."""
        return tuple(n for n in self.nodes if n.is_environment)
