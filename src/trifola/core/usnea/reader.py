# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reading a whole USNEA session (format, section 13).

:func:`read_session` is the only entry point. It refuses what the format says
must be refused (another format, an unknown major revision, a manifest that
cannot be parsed) by raising :class:`SessionReadError`; everything else is
read as far as it can be, and every departure from the format is recorded as
a notice on the returned :class:`~trifola.core.model.Session`.
"""

from __future__ import annotations

import json
from pathlib import Path, PurePosixPath

import pandas as pd
from pydantic import ValidationError

from trifola.core import revisions
from trifola.core.model import EnvironmentSeries, Gap, Recording, Session
from trifola.core.notices import Notices
from trifola.core.revisions import Readability, Revision, RevisionError
from trifola.core.usnea import contract
from trifola.core.usnea.files import (
    read_diary,
    read_environment,
    read_gaps,
    read_samples,
)
from trifola.core.usnea.manifest import FORMAT_NAME, Manifest, Node
from trifola.core.usnea.policy import Policy
from trifola.core.usnea.segments import build_segments

READER_VERSION = "1.0"
"""Version of this reader. It enters every fingerprint: a change in how a
session is read must invalidate whatever was computed from the old reading.
Raise it whenever the output of :func:`read_session` can change."""

MANIFEST = "sessione.json"
GAPS = "buchi.csv"
ENVIRONMENT = "ambiente.csv"
DIARY = "diario.jsonl"
EXPORTS = "esportazioni"


class SessionReadError(Exception):
    """A session that must not be read at all."""


def read_session(path: str | Path) -> Session:
    """Read a USNEA session folder.

    Args:
        path: The session folder, the one that contains ``sessione.json``.

    Returns:
        The session, with its organism recordings, environmental series,
        diary and every notice reading produced.

    Raises:
        SessionReadError: If the folder has no readable manifest, declares
            another format, or a major revision this build does not know.
    """
    folder = Path(path)
    notices = Notices()
    manifest, revision = _load_manifest(folder, notices)
    policy = Policy.for_revision(revision)

    if manifest.end is None:
        notices.warning(
            "session.open",
            "'fine' is null: the session is still open or was interrupted. "
            "It is read as far as its files go.",
            rule="5",
        )
    if manifest.conversion is not None:
        conversion = manifest.conversion
        origin = conversion.source_program or "an older USNEA"
        source = conversion.source or "an unstated source"
        limits = conversion.limits or "none stated"
        notices.info(
            "session.converted",
            f"The session was converted from {origin} using {source}; "
            f"limits: {limits}.",
            rule="11",
        )
    _check_file_list(folder, manifest, policy, notices)
    _check_organisms(manifest, policy, notices)

    gaps = _read_gaps(folder, manifest, policy, notices)
    recordings: dict[int, Recording] = {}
    for node in manifest.organism_nodes:
        recording = _read_recording(
            folder, manifest, node, gaps.get(node.number, []), policy, notices
        )
        if recording is not None:
            recordings[node.number] = recording

    environment = _read_environment(folder, manifest, policy, notices)
    diary_path = folder / DIARY
    if diary_path.is_file():
        diary = tuple(read_diary(diary_path, notices))
    else:
        diary = ()
        notices.warning("files.missing", f"{DIARY} is missing.", file=DIARY, rule="3")

    return Session(
        path=folder,
        manifest=manifest,
        revision=revision,
        recordings=recordings,
        environment=environment,
        diary=diary,
        notices=notices,
    )


# --------------------------------------------------------------- manifest --


def _load_manifest(folder: Path, notices: Notices) -> tuple[Manifest, Revision]:
    path = folder / MANIFEST
    if not path.is_file():
        raise SessionReadError(
            f"{folder} has no {MANIFEST}: it is not a USNEA session."
        )
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        notices.warning(
            "file.bom",
            "The file starts with a byte-order mark, which the format excludes; "
            "it was ignored.",
            file=MANIFEST,
            rule="4",
        )
        raw = raw[3:]
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as problem:
        raise SessionReadError(
            f"{MANIFEST} is not valid UTF-8 JSON: {problem}"
        ) from None
    if not isinstance(document, dict):
        raise SessionReadError(f"{MANIFEST} does not contain a JSON object.")
    if document.get("formato") != FORMAT_NAME:
        raise SessionReadError(
            f"{MANIFEST} declares format {document.get('formato')!r}, "
            f"not {FORMAT_NAME!r}."
        )
    try:
        revision = Revision.parse(str(document.get("revisione")))
    except RevisionError as problem:
        raise SessionReadError(f"{MANIFEST}: {problem}") from None
    known = revisions.USNEA_SESSION
    standing = revisions.readability(revision, known)
    if standing is Readability.UNKNOWN_MAJOR:
        raise SessionReadError(
            f"The session is revision {revision}; this build reads major revision "
            f"{known.major} only. A different major may change meanings, so it is "
            "refused rather than misread (format, section 2)."
        )
    if standing is Readability.NEWER_MINOR:
        notices.info(
            "revision.newer-minor",
            f"The session is revision {revision}, newer than {known}: what this "
            "build does not know is ignored.",
            file=MANIFEST,
            rule="2",
        )
    elif standing is Readability.OLDER_MINOR:
        notices.info(
            "revision.older-minor",
            f"The session is revision {revision}: it is read with the allowances "
            "the format lists for it.",
            file=MANIFEST,
            rule="2",
        )
    try:
        manifest = Manifest.model_validate(document)
    except ValidationError as problem:
        raise SessionReadError(
            f"{MANIFEST} does not have the expected structure: {problem}"
        ) from None
    return manifest, revision


def _inside(folder: Path, relative: str) -> Path | None:
    """The file a manifest path names, or ``None`` if it leaves the folder."""
    pure = PurePosixPath(relative)
    if pure.is_absolute() or ".." in pure.parts:
        return None
    return folder.joinpath(*pure.parts)


def _check_file_list(
    folder: Path, manifest: Manifest, policy: Policy, notices: Notices
) -> None:
    if manifest.files is None:
        if policy.has_file_list:
            notices.warning(
                "files.no-list",
                "The manifest has no 'file' list.",
                file=MANIFEST,
                rule="5",
            )
        return
    on_disk = {
        p.relative_to(folder).as_posix()
        for p in folder.rglob("*")
        if p.is_file() and p.relative_to(folder).parts[0] != EXPORTS
    }
    listed = set(manifest.files)
    escaping = sorted(f for f in listed if _inside(folder, f) is None)
    if escaping:
        notices.error(
            "files.outside-session",
            "The manifest names files outside the session folder, ignored: "
            f"{escaping}.",
            file=MANIFEST,
            rule="5",
        )
    missing = sorted(listed - on_disk - set(escaping))
    if missing:
        notices.warning(
            "files.listed-missing",
            f"Files in the manifest's list are missing: {', '.join(missing)}.",
            file=MANIFEST,
            rule="5",
        )
    unlisted = sorted(on_disk - listed)
    if unlisted:
        notices.info(
            "files.unlisted",
            f"Files not in the manifest's list: {', '.join(unlisted)}.",
            file=MANIFEST,
            rule="5",
        )
    if list(manifest.files) != sorted(manifest.files):
        notices.info(
            "files.list-order",
            "The manifest's 'file' list is not in alphabetical order.",
            file=MANIFEST,
            rule="5",
        )


def _check_organisms(manifest: Manifest, policy: Policy, notices: Notices) -> None:
    """Section 5.1: the organism is the nodes that were heard in the session."""
    organism_nodes = {n.number: n for n in manifest.organism_nodes}
    references = {o.reference: o for o in manifest.organisms}
    if len(references) != len(manifest.organisms):
        notices.warning(
            "organisms.duplicate-reference",
            "Two organisms share the same 'riferimento'.",
            rule="5.1",
        )
    for node in organism_nodes.values():
        if node.organism not in references:
            notices.warning(
                "organisms.unknown",
                f"Node {node.number} belongs to organism {node.organism}, which "
                "'organismi' does not list.",
                node=node.number,
                rule="5.1",
            )
    for organism in manifest.organisms:
        members = sorted(
            n.number
            for n in organism_nodes.values()
            if n.organism == organism.reference
        )
        listed = sorted(organism.nodes)
        absent = [n for n in listed if n not in organism_nodes]
        if absent:
            policy.report(
                notices,
                policy.organisms_may_list_absent,
                "organisms.absent-node",
                f"Organism '{organism.name}' lists nodes not in the session: {absent}.",
                rule="5.1",
            )
        if members != [n for n in listed if n in organism_nodes]:
            policy.report(
                notices,
                policy.organisms_may_list_absent,
                "organisms.members",
                f"Organism '{organism.name}' lists nodes {listed}, but the nodes "
                f"that belong to it are {members}.",
                rule="5.1",
            )
        if listed and organism.reference not in listed:
            notices.warning(
                "organisms.reference",
                f"Organism '{organism.name}': the reference node "
                f"{organism.reference} is not among its nodes {listed}.",
                rule="5.1",
            )
        if len(members) == 1:
            single = organism_nodes[members[0]]
            if single.point or single.path_cm is not None:
                notices.warning(
                    "organisms.single-node-position",
                    f"Node {single.number} is the whole organism, yet has a "
                    "'punto' or 'percorso_cm'.",
                    node=single.number,
                    rule="5",
                )


# ------------------------------------------------------------------- gaps --


def _read_gaps(
    folder: Path, manifest: Manifest, policy: Policy, notices: Notices
) -> dict[int, list[Gap]]:
    path = folder / GAPS
    if not path.is_file():
        notices.warning("files.missing", f"{GAPS} is missing.", file=GAPS, rule="7")
        return {}
    by_node: dict[int, list[Gap]] = {}
    for gap in read_gaps(path, notices):
        node = manifest.node(gap.node)
        if node is None:
            notices.warning(
                "gaps.unknown-node",
                f"buchi.csv has a row for node {gap.node}, which the manifest "
                "does not list.",
                node=gap.node,
                file=GAPS,
                rule="7",
            )
            continue
        if not node.is_organism:
            if policy.gaps_only_for_organisms:
                notices.warning(
                    "gaps.environment-node",
                    f"buchi.csv has a row for environmental node {gap.node}; from "
                    "revision 1.1 it covers organism nodes only. The row is ignored.",
                    node=gap.node,
                    file=GAPS,
                    rule="7",
                )
            continue
        by_node.setdefault(gap.node, []).append(gap)
    return by_node


# ------------------------------------------------------------- recordings --


def _sample_files(folder: Path, node: Node, notices: Notices) -> list[tuple[Path, str]]:
    listed = list(node.files)
    if not listed:
        pattern = f"nodo_{node.number:02d}/campioni_*.csv"
        listed = sorted(p.relative_to(folder).as_posix() for p in folder.glob(pattern))
        notices.warning(
            "samples.no-file-list",
            f"The manifest lists no samples files for node {node.number}; "
            f"{len(listed)} found on disk were used.",
            node=node.number,
            rule="5",
        )
    found: list[tuple[Path, str]] = []
    for relative in listed:
        path = _inside(folder, relative)
        if path is None:
            continue  # reported by the file-list check
        if not path.is_file():
            notices.error(
                "samples.missing-file",
                f"The samples file {relative} is missing.",
                node=node.number,
                file=relative,
                rule="6",
            )
            continue
        found.append((path, relative))
    return found


def _read_recording(
    folder: Path,
    manifest: Manifest,
    node: Node,
    gaps: list[Gap],
    policy: Policy,
    notices: Notices,
) -> Recording | None:
    number = node.number
    tables = [
        table
        for path, relative in _sample_files(folder, node, notices)
        if (table := read_samples(path, relative, number, notices)) is not None
    ]
    if not tables:
        notices.error(
            "samples.none",
            f"Node {number} has no readable samples; it is left out.",
            node=number,
            rule="6",
        )
        return None
    table = pd.concat(tables, ignore_index=True) if len(tables) > 1 else tables[0]
    table = contract.put_in_order(table, manifest.consolidated, number, notices)
    table = contract.compute_values(table, number, notices)
    contract.check_time(
        table,
        manifest.start.t_unix,
        manifest.end.t_unix if manifest.end else None,
        number,
        notices,
    )
    kept = contract.check_gaps(table, gaps, policy, number, notices)
    contract.check_counts(table, kept, node, policy, notices)
    contract.check_boots(table, node, policy, notices)
    contract.check_configurations(table, node, policy, notices)
    return _recording(manifest, node, contract.finish(table), kept)


def _recording(
    manifest: Manifest, node: Node, samples: pd.DataFrame, kept: list[Gap]
) -> Recording:
    organism = next(
        (o for o in manifest.organisms if o.reference == node.organism), None
    )
    return Recording(
        node=node.number,
        organism=organism.name if organism else None,
        organism_reference=node.organism,
        mac=node.mac,
        point=node.point or "",
        display_unit=node.unit or (organism.unit if organism else None),
        samples=samples,
        segments=build_segments(samples, kept),
        gaps=tuple(kept),
        files=tuple(node.files),
    )


def reopen_session(path: str | Path, samples: dict[int, pd.DataFrame]) -> Session:
    """A session already read once, with its samples from the project's cache.

    Reading the samples files is by far the longest part of reading a session;
    once a recording's table is in the cache it need not be parsed again. The
    small files (manifest, ``buchi.csv``, ``ambiente.csv``, ``diario.jsonl``)
    are read as usual, and segments and gaps are rebuilt exactly as
    :func:`read_session` builds them.

    The caller is responsible for knowing that the cached tables still match
    the files (the project compares fingerprints). The notices of this second
    reading are not the import's: they cover only the small files.

    Args:
        path: The session folder.
        samples: Each organism node's sample table, as the cache returned it.

    Raises:
        SessionReadError: As :func:`read_session`.
    """
    folder = Path(path)
    notices = Notices()
    manifest, revision = _load_manifest(folder, notices)
    policy = Policy.for_revision(revision)
    gaps = _read_gaps(folder, manifest, policy, notices)
    recordings: dict[int, Recording] = {}
    for node in manifest.organism_nodes:
        table = samples.get(node.number)
        if table is None:
            continue
        kept = contract.check_gaps(
            table, gaps.get(node.number, []), policy, node.number, Notices()
        )
        recordings[node.number] = _recording(manifest, node, table, kept)
    environment = _read_environment(folder, manifest, policy, notices)
    diary_path = folder / DIARY
    diary = tuple(read_diary(diary_path, notices)) if diary_path.is_file() else ()
    return Session(
        path=folder,
        manifest=manifest,
        revision=revision,
        recordings=recordings,
        environment=environment,
        diary=diary,
        notices=notices,
    )


# ------------------------------------------------------------ environment --


def _read_environment(
    folder: Path, manifest: Manifest, policy: Policy, notices: Notices
) -> dict[int, EnvironmentSeries]:
    declared = {n.number: n for n in manifest.environment_nodes}
    path = folder / ENVIRONMENT
    if not path.is_file():
        if declared:
            notices.warning(
                "files.missing",
                f"{ENVIRONMENT} is missing.",
                file=ENVIRONMENT,
                rule="8",
            )
        return {}
    table = read_environment(path, notices)
    if table is None:
        return {}
    series: dict[int, EnvironmentSeries] = {}
    nodes = table["node"]
    for number in sorted(int(n) for n in nodes.dropna().unique()):
        if number not in declared:
            notices.warning(
                "environment.undeclared-node",
                f"ambiente.csv has rows for node {number}, which the manifest does "
                "not list as environmental; they are ignored.",
                node=number,
                file=ENVIRONMENT,
                rule="8",
            )
    for number, node in declared.items():
        rows = table[nodes == number].drop(columns="node").reset_index(drop=True)
        _check_environment_node(node, rows, policy, notices)
        series[number] = EnvironmentSeries(
            node=number, sensors=tuple(node.sensors), data=rows
        )
    return series


def _check_environment_node(
    node: Node, rows: pd.DataFrame, policy: Policy, notices: Notices
) -> None:
    number = node.number
    if rows.empty:
        notices.info(
            "environment.no-rows",
            f"Environmental node {number} has no rows in ambiente.csv.",
            node=number,
            file=ENVIRONMENT,
            rule="8",
        )
    if node.packets is None:
        policy.report(
            notices,
            policy.legacy_environment,
            "environment.no-packets",
            f"Environmental node {number} has no 'pacchetti'.",
            node=number,
            rule="5",
        )
    elif node.packets.received is not None and node.packets.received != len(rows):
        policy.report(
            notices,
            policy.counts_may_include_monitoring and node.packets.received > len(rows),
            "environment.packets",
            f"'pacchetti.ricevuti' is {node.packets.received}; ambiente.csv has "
            f"{len(rows)} rows for node {number}.",
            node=number,
            rule="5",
        )
    if not node.boots:
        policy.report(
            notices,
            policy.legacy_environment and node.legacy_reboots is not None,
            "environment.no-boots",
            f"Environmental node {number} has no 'avvii'.",
            node=number,
            rule="5",
        )
    elif not rows.empty:
        first = node.boots[0]
        first_row = float(rows["t_unix"].iloc[0])
        if (
            first.t_unix is None
            or abs(first.t_unix - first_row) > contract.TIME_TOLERANCE_S
        ):
            policy.report(
                notices,
                policy.counts_may_include_monitoring,
                "environment.boot-time",
                f"The first boot of node {number} is at {first.t_unix}; the first "
                f"row of ambiente.csv is at {first_row:.6f}.",
                node=number,
                rule="5",
            )
    if not rows.empty and bool((rows["t_unix"].diff() < 0).any()):
        notices.warning(
            "environment.time-backwards",
            f"Rows of node {number} go back in 't_unix'.",
            node=number,
            file=ENVIRONMENT,
            rule="8",
        )
