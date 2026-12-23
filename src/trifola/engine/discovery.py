# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The discovery package: claims, with everything needed to check them.

A discovery package is made from one run of a patch: the *container*. In it
are one or more **claims** (positive, negative, or descriptive), each tied
to the verdict or the catalogued entry that supports it, and everything
another person needs to do the same analysis again and see whether they get
the same (``docs/DISCOVERY.md``):

* **the data**: the sessions the patch read, with their review, as an open
  package (:mod:`trifola.engine.sharing`). Inside the discovery when small
  enough (200 MB by default); otherwise written beside it and referred to by
  its fingerprint (the SHA-256 of its ``SHA256SUMS``) and, when published,
  its address;
* **the method**: the patch as it ran, every node's parameters and seed, the
  code of every node used, the copies of the catalogues compared with, and
  the environment (Python, platform, every library with its version; a
  ``Dockerfile`` for those who want one);
* **the results expected**: every verdict, the content fingerprint of every
  output that can be compared, the tables of the claims, the reports;
* **who, when, under which licence**, and the earlier versions.

``ro-crate-metadata.json`` describes all this as a Provenance Run Crate
(RO-Crate 1.1, Workflow Run RO-Crate profiles 0.5), node by node.

A discovery has an id that stays across its versions: a new version (after
a correction) lists the ones before. In the project only a small record of
each version is kept (``discoveries/<id>.json``); the packages are written
where the person chooses, and data that did not change are not written
again when they were referred to.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from trifola import __version__
from trifola.core import fingerprint, revisions
from trifola.core.project import Project
from trifola.core.revisions import Revision
from trifola.engine import sharing
from trifola.engine.patch import Patch
from trifola.engine.runner import FINISHED_OK, RunResult
from trifola.engine.sessions import session_token
from trifola.engine.sharing import (
    CHECKSUMS,
    LICENCES,
    Author,
    Place,
    SharePlan,
    SharingError,
    WrittenFile,
)
from trifola_sdk import __version__ as SDK_VERSION  # noqa: N812
from trifola_sdk.references import BIBLIOGRAPHY, citations_of, formatted, link, short
from trifola_sdk.series import RecordingSet, Tabular
from trifola_sdk.values import Data, Scalar, Table, Verdict

FORMAT_NAME = "trifola-discovery"
LEDGER_FORMAT = "trifola-discovery-ledger"
MARKER = "discovery.json"
CRATE = "ro-crate-metadata.json"
REFERENCE = "data-reference.json"
LEDGER_FOLDER = "discoveries"
EMBED_LIMIT = 200_000_000
"""Data up to this size (bytes) go inside the discovery when ``auto``."""
EMBEDDINGS = ("auto", "always", "never")
KINDS = ("positive", "negative", "descriptive")
KIND_WORDS = {
    "positive": "found",
    "negative": "not found",
    "descriptive": "described",
}
NOT_A_CLAIM = ("not ",)
"""Outcomes that say a test was not made: they are not drafted as claims."""
NEGATIVE = ("no ", "nothing", "none")
UNCOMPARED = frozenset({"Figure", "Report", "ReportSection"})
"""Outputs for people (they carry the moment they were composed): kept,
not fingerprinted."""

PROFILES = {
    "https://w3id.org/ro/wfrun/process/0.5": ("Process Run Crate", "0.5"),
    "https://w3id.org/ro/wfrun/workflow/0.5": ("Workflow Run Crate", "0.5"),
    "https://w3id.org/ro/wfrun/provenance/0.5": ("Provenance Run Crate", "0.5"),
    "https://w3id.org/workflowhub/workflow-ro-crate/1.0": (
        "Workflow RO-Crate",
        "1.0",
    ),
}


class DiscoveryError(ValueError):
    """A discovery that cannot be written or read."""


# ------------------------------------------------------------------ claims --


@dataclass(frozen=True)
class Claim:
    """What a discovery says, and what supports it."""

    id: str
    kind: str
    """``positive``, ``negative`` or ``descriptive``."""
    words: str
    """The claim in a sentence, as a person would say it."""
    node: str = ""
    """The node whose result supports it (its key in the patch)."""
    node_name: str = ""
    pin: str = ""
    test: str = ""
    outcome: str = ""
    statistic: float | None = None
    p: float | None = None
    correction: str = ""
    caveats: tuple[str, ...] = ()
    power_checked: bool = False
    entry: str = ""
    """A catalogued entry it rests on, if any (its id)."""
    catalogue: str = ""

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise DiscoveryError(f"a claim is {', '.join(KINDS)}, not {self.kind!r}")

    def to_json(self) -> dict[str, Any]:
        """The claim as JSON."""
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Claim:
        """Read what :meth:`to_json` wrote."""
        names = set(cls.__dataclass_fields__)
        known = {k: v for k, v in data.items() if k in names}
        known["caveats"] = tuple(known.get("caveats") or ())
        return cls(**known)


def kind_of(outcome: str, p: float | None = None) -> str:
    """The kind a verdict's claim is drafted as; a person may change it.

    ``negative`` when the outcome says nothing was found; ``descriptive``
    when it decides neither way, or no test gave a p; else ``positive``.
    """
    said = outcome.strip().lower()
    if said.startswith(NEGATIVE):
        return "negative"
    if "neither" in said or p is None:
        return "descriptive"
    return "positive"


def drafted_claims(result: RunResult, project: Path | None = None) -> list[Claim]:
    """The claims a run supports: one per verdict, one per entry it catalogued.

    Verdicts of tests that were not made (``not tested``, ``not compared``)
    are left out. Entries come from the proposals of this run that a person
    accepted (:mod:`trifola.engine.catalogue_proposals`).
    """
    claims: list[Claim] = []
    for key in result.plan.order:
        planned = result.plan.nodes[key]
        if result.outcomes[key].state not in FINISHED_OK:
            continue
        for pin, spec in planned.declaration.outputs.items():
            if spec.type != "Verdict":
                continue
            try:
                verdict = result.output(key, pin)
            except LookupError:
                continue
            if not isinstance(verdict, Verdict):
                continue
            if verdict.outcome.strip().lower().startswith(NOT_A_CLAIM):
                continue
            name = planned.declaration.name
            words = verdict.meaning or f"{name}: {verdict.outcome}"
            claims.append(
                Claim(
                    id=f"{key}.{pin}",
                    kind=kind_of(verdict.outcome, verdict.p),
                    words=words,
                    node=key,
                    node_name=name,
                    pin=pin,
                    test=verdict.test,
                    outcome=verdict.outcome,
                    statistic=verdict.statistic,
                    p=verdict.p,
                    correction=verdict.correction,
                    caveats=tuple(verdict.caveats),
                    power_checked=verdict.power_checked,
                )
            )
    if project is not None:
        claims += _catalogued(result, project)
    return claims


def _catalogued(result: RunResult, project: Path) -> list[Claim]:
    from trifola.core import catalogue as catalogues
    from trifola.core.catalogue import CatalogueError
    from trifola.engine import catalogue_proposals

    started = result.started.astimezone(UTC).replace(microsecond=0).isoformat()
    found = []
    try:
        proposals = catalogue_proposals.load(project)
    except CatalogueError:
        return []
    for proposal in proposals:
        planned = result.plan.nodes.get(proposal.node)
        same_run = (
            proposal.fingerprint == getattr(planned, "fingerprint", None)
            if proposal.fingerprint and planned is not None
            else proposal.found_at == started
        )
        if (
            proposal.kind != "entry"
            or proposal.state != "accepted"
            or proposal.patch != result.plan.patch.name
            or not same_run
        ):
            continue
        try:
            catalogue, entry = catalogues.find_entry(proposal.id, catalogues.MINE)
        except CatalogueError:
            continue
        found.append(
            Claim(
                id=f"entry.{entry.id}",
                kind="positive",
                words=f"{entry.title()}: {entry.evidence.outcome}",
                node=proposal.node,
                node_name="Catalogue propose",
                test=entry.evidence.test,
                outcome=entry.evidence.outcome,
                p=entry.evidence.p,
                entry=entry.id,
                catalogue=catalogue.id,
            )
        )
    return found


# ------------------------------------------------------- from a report --


def patch_of_record(
    project: Path, record: dict[str, Any], elsewhere: Callable[[str], Path]
) -> Patch:
    """The patch a report in ``results/`` was made by, with its parameters.

    The project's own patch of that name, else ``elsewhere(name)`` (a
    template of the library); the parameters every node ran with are set
    again, so that the patch is the one that ran, if its links did not
    change (:func:`check_record` says whether it is).
    """
    name = str(record["patch"])
    own = Path(project) / "patches" / f"{name}.json"
    patch = Patch.load(own if own.is_file() else elsewhere(name))
    keys = {node.key for node in patch.nodes}
    for key, node in (record.get("nodes") or {}).items():
        if key in keys and node.get("params"):
            patch = patch.with_params(key, **node["params"])
    return patch


def check_record(plan: Any, record: dict[str, Any]) -> None:
    """Whether a plan is the run a report was made by.

    Raises:
        DiscoveryError: If the report's node would not give the same result
            (the patch, its nodes or its data changed since).
    """
    planned = plan.nodes.get(str(record.get("node", "")))
    if planned is None or planned.fingerprint != record.get("fingerprint"):
        raise DiscoveryError(
            "The patch, its nodes or its data changed since this report was made: "
            "run the patch again in the Patch section, then make the discovery "
            "from the new report."
        )


# -------------------------------------------------------------- the plan --


@dataclass(frozen=True)
class DiscoveryPlan:
    """What to write, and how."""

    title: str
    authors: tuple[Author, ...]
    claims: tuple[Claim, ...]
    licence: str = "cc-by-4.0"
    description: str = ""
    keywords: tuple[str, ...] = ()
    place: Place = field(default_factory=Place)
    texts: dict[str, str] = field(default_factory=dict)
    """Notes to change or remove as they leave, by the key
    :func:`trifola.engine.sharing.shared_texts` gives. Names stay: they are
    in the results."""
    formats: tuple[str, ...] = ("csv",)
    embed: str = "auto"
    """``auto`` (inside up to :data:`EMBED_LIMIT`), ``always`` or ``never``."""
    limit: int = EMBED_LIMIT
    data_url: str = ""
    """Where the data are, or will be, published (a DOI's address, best)."""
    version_of: str = ""
    """The id of the discovery this is a new version of, if it is one."""
    changes: str = ""
    """What changed since the version before, in words."""


@dataclass(frozen=True)
class DiscoveryReport:
    """What :func:`write_discovery` wrote."""

    folder: Path
    id: str
    version: int
    claims: int
    files: tuple[WrittenFile, ...]
    data_embedded: bool
    data_folder: Path | None
    """Where the data package is: inside, beside, or (reused) elsewhere."""
    data_size: int
    data_reused: bool
    fingerprint: str
    warnings: tuple[str, ...] = ()

    @property
    def size(self) -> int:
        """Bytes of the discovery's own files."""
        return sum(f.size for f in self.files)


def sessions_of(result: RunResult) -> list[str]:
    """The sessions the run read, in the order the patch names them."""
    found: list[str] = []
    for key in result.plan.order:
        for session, _token in result.plan.nodes[key].sessions.values():
            if session not in found:
                found.append(session)
    return found


def _share_plan(plan: DiscoveryPlan, sessions: list[str]) -> SharePlan:
    return SharePlan(
        title=f"Data of: {plan.title}",
        authors=plan.authors,
        licence=plan.licence,
        sessions=tuple(sessions),
        description=(
            f"The recordings, with their review, that the discovery '{plan.title}' "
            "was made from."
        ),
        keywords=plan.keywords,
        place=plan.place,
        texts=plan.texts,
        formats=plan.formats,
        url=plan.data_url,
    )


def problems(project: Project, result: RunResult, plan: DiscoveryPlan) -> list[str]:
    """What stops the discovery from being written, in words; empty when ready."""
    found = []
    if not plan.title.strip():
        found.append("The discovery needs a title: what it is about.")
    if not any(a.name.strip() for a in plan.authors):
        found.append("Name at least one author.")
    if plan.licence not in LICENCES:
        found.append(f"Choose a licence: {', '.join(LICENCES)} (not {plan.licence!r}).")
    if not plan.claims:
        found.append("Choose at least one claim: what the run found, or did not find.")
    if plan.embed not in EMBEDDINGS:
        found.append(f"The data go {', '.join(EMBEDDINGS)}, not {plan.embed!r}.")
    failed = [k for k, o in result.outcomes.items() if o.state not in FINISHED_OK]
    if failed:
        found.append(
            f"The run did not finish everywhere ({', '.join(failed)}): a discovery "
            "is made from a run where every node finished, so that it can be done "
            "again as a whole. Mend or remove those nodes and run again."
        )
    for key in result.plan.order:
        planned = result.plan.nodes[key]
        for name, param in planned.declaration.params.items():
            source = param.type == "path" and getattr(param, "source", False)
            if source and planned.params.get(name):
                found.append(
                    f"'{key}' reads a file of your computer ('{name}'), which "
                    "is not in the data: a discovery can only rest on the "
                    "sessions it shares."
                )
    known = {c.id for c in plan.claims}
    if len(known) != len(plan.claims):
        found.append("Two claims have the same id.")
    sessions = sessions_of(result)
    if not sessions:
        found.append("The run read no session: there are no data to share.")
        return found
    share = _share_plan(plan, sessions)
    names = [
        t
        for t in sharing.shared_texts(project, share)
        if t.kind == "name" and plan.texts.get(t.key, t.text).strip() != t.text
    ]
    if names:
        found.append(
            "A discovery keeps the names its analysis used (they are in its "
            f"results): '{names[0].text}' cannot be renamed here. Rename it in the "
            "project and run again, or keep it."
        )
    found += [p for p in sharing.problems(project, share) if "title" not in p]
    return found


# ---------------------------------------------------------------- outputs --


def _hash_frame(digest: Any, frame: pd.DataFrame) -> None:
    digest.update(json.dumps([str(c) for c in frame.columns]).encode())
    digest.update(json.dumps([str(t) for t in frame.dtypes]).encode())
    for column in frame.columns:
        try:
            values = pd.util.hash_pandas_object(frame[column], index=False)
            digest.update(values.to_numpy().tobytes())
        except TypeError:
            digest.update(
                json.dumps(frame[column].tolist(), default=str).encode("utf-8")
            )


PROVENANCE_META = frozenset({"source", "organism"})
"""What a recording's meta says of where it was read from and how its
organism was named (a package names it by its campaign): provenance, not
content. The label nodes use is part of the content."""


def _meta_text(meta: dict[str, Any]) -> bytes:
    kept = {k: v for k, v in meta.items() if k not in PROVENANCE_META}
    return json.dumps(kept, sort_keys=True, default=str).encode()


def content_of(value: Any) -> str | None:
    """The fingerprint of an output's content; ``None`` if it is for people only.

    Tables are fingerprinted by their columns, types, values, units and meta,
    not by the bytes of the file that keeps them (which a library's version
    may change).
    """
    digest = hashlib.sha256()
    if isinstance(value, Table):
        _hash_frame(digest, value.data.to_pandas())
        digest.update(
            json.dumps([value.units, value.meta], sort_keys=True, default=str).encode()
        )
    elif isinstance(value, RecordingSet):
        for recording in value.recordings:
            _hash_frame(digest, recording.data.to_pandas())
            digest.update(_meta_text(recording.meta))
    elif isinstance(value, Tabular):
        _hash_frame(digest, value.data.to_pandas())
        digest.update(_meta_text(value.meta))
    elif isinstance(value, Verdict | Scalar):
        digest.update(json.dumps(asdict(value), sort_keys=True, default=str).encode())
    elif isinstance(value, Data):
        digest.update(json.dumps(value.content, sort_keys=True, default=str).encode())
    else:
        return None
    return "sha256:" + digest.hexdigest()


def _sanitised(params: dict[str, Any], declaration: Any) -> dict[str, Any]:
    """Parameters as they leave: a path keeps only its file's name."""
    shown = {}
    for name, value in params.items():
        param = declaration.params.get(name)
        if param is not None and param.type == "path" and value:
            shown[name] = Path(str(value)).name
        elif (
            isinstance(value, dict)
            and param is not None
            and param.type
            in (
                "session",
                "catalogue",
            )
        ):
            shown[name] = value.get("name") or value.get("choice") or ""
        else:
            shown[name] = value
    return shown


# ----------------------------------------------------------- environment --

PROBE = (
    "import importlib.metadata as m, json, platform, sys\n"
    "names = sorted({(d.metadata['Name'] or '', d.version) for d in m.distributions()"
    " if d.metadata['Name']}, key=lambda p: p[0].lower())\n"
    "print(json.dumps({'python': platform.python_version(),"
    " 'implementation': platform.python_implementation(),"
    " 'system': platform.system(), 'machine': platform.machine(),"
    " 'packages': names}))\n"
)


def environment_of(python: str) -> dict[str, Any]:
    """The Python, platform and libraries of an interpreter (no paths)."""
    try:
        done = subprocess.run(
            [python, "-c", PROBE],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        found = json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as problem:
        raise DiscoveryError(
            f"the environment the nodes ran in could not be described: {problem}"
        ) from None
    return dict(found)


def _computed(outcome: Any) -> dict[str, Any]:
    """How a node's result was computed: when, in how long, by which Python.

    The cache keeps it, even when the run took the result from the cache.
    """
    if outcome.folder is None:
        return {}
    try:
        found = json.loads((Path(outcome.folder) / "run.json").read_text("utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return dict(found) if isinstance(found, dict) else {}


def _environments(result: RunResult, chosen: str) -> list[dict[str, Any]]:
    by_node: dict[str, str] = {}
    for key, outcome in result.outcomes.items():
        by_node[key] = outcome.python or str(_computed(outcome).get("python") or "")
        by_node[key] = by_node[key] or chosen
    found = []
    for python in dict.fromkeys(by_node.values()):
        described = environment_of(python)
        described["nodes"] = sorted(k for k, p in by_node.items() if p == python)
        found.append(described)
    return found


def _requirements(environment: dict[str, Any]) -> str:
    lines = [
        "# The libraries the nodes ran with, as TRIFOLA found them.",
        f"# Python {environment.get('python', '')} "
        f"({environment.get('system', '')}, {environment.get('machine', '')})",
    ]
    for name, version in environment.get("packages", []):
        if name.lower().replace("_", "-") in ("trifola", "trifola-sdk"):
            lines.append(f"# {name}=={version} (TRIFOLA itself: see discovery.json)")
        else:
            lines.append(f"{name}=={version}")
    return "\n".join(lines) + "\n"


def _dockerfile(environment: dict[str, Any]) -> str:
    major_minor = ".".join(str(environment.get("python", "3.12")).split(".")[:2])
    return (
        "# For those who want a container: not needed to check the discovery.\n"
        "# Build next to the folder of this discovery, then run:\n"
        "#   docker build -t discovery -f method/environment/Dockerfile .\n"
        '#   docker run --rm -v "$PWD:/discovery" discovery\n'
        f"FROM python:{major_minor}-slim\n"
        "WORKDIR /discovery\n"
        "COPY method/environment/requirements.txt /tmp/requirements.txt\n"
        "RUN pip install --no-cache-dir -r /tmp/requirements.txt "
        f"&& pip install --no-cache-dir 'trifola=={__version__}'\n"
        'CMD ["trifola", "discovery", "verify", "/discovery"]\n'
    )


# ------------------------------------------------------------------ ledger --


def ledger_path(project: Path, discovery_id: str) -> Path:
    """Where a project keeps the record of a discovery's versions."""
    return Path(project) / LEDGER_FOLDER / f"{discovery_id}.json"


def ledgers(project: Path) -> list[dict[str, Any]]:
    """Every discovery made in a project, with its versions."""
    folder = Path(project) / LEDGER_FOLDER
    found = []
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if document.get("format") == LEDGER_FORMAT:
            found.append(document)
    return found


def find_ledger(project: Path, start: str) -> dict[str, Any]:
    """A discovery of the project, by its id or the start of it."""
    matches = [d for d in ledgers(project) if str(d.get("id", "")).startswith(start)]
    if not matches:
        raise DiscoveryError(f"the project has no discovery {start!r}")
    if len(matches) > 1:
        raise DiscoveryError(f"{start!r} names {len(matches)} discoveries: give more")
    return matches[0]


def _write_json(path: Path, document: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(document, indent=1, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )


# ------------------------------------------------------------------ write --


def package_fingerprint(folder: Path) -> str:
    """What identifies a written package: the SHA-256 of its ``SHA256SUMS``."""
    listing = Path(folder) / CHECKSUMS
    if not listing.is_file():
        raise DiscoveryError(f"{folder} has no {CHECKSUMS}")
    return "sha256:" + sharing.sha256(listing)


def data_key(project: Project, plan: DiscoveryPlan, sessions: list[str]) -> str:
    """What decides the data package: the sessions' content and how they leave."""
    parts = [f"session {s}={session_token(project, s)}" for s in sessions]
    parts.append(
        json.dumps([plan.texts, list(plan.formats), asdict(plan.place)], sort_keys=True)
    )
    return fingerprint.combine(parts)


def write_discovery(
    project: Project,
    result: RunResult,
    plan: DiscoveryPlan,
    folder: Path,
    when: datetime | None = None,
    progress: Callable[[str], None] | None = None,
    python: str | None = None,
) -> DiscoveryReport:
    """Write the discovery into ``folder`` (new or empty), and check it.

    Args:
        project: The project the run was made in.
        result: The run: every node must have finished.
        plan: What to write, and how.
        folder: Where: a new or empty folder (data too large to travel inside
            go beside it, in ``<folder>_data``).
        when: The moment to record; now by default.
        progress: Told, in words, what is being written.
        python: The interpreter nodes run in when the run does not say (its
            nodes all came from the cache); TRIFOLA's own by default.

    Raises:
        DiscoveryError: If :func:`problems` finds anything, the folder is not
            empty, or what was written does not check.
    """
    import sys

    found = problems(project, result, plan)
    if found:
        raise DiscoveryError(" ".join(found))
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise DiscoveryError(f"{folder} is not empty: choose a new or empty folder")
    say = progress or (lambda _text: None)
    moment = (when or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
    sessions = sessions_of(result)
    key = data_key(project, plan, sessions)

    earlier: dict[str, Any] | None = None
    if plan.version_of:
        earlier = find_ledger(project.folder, plan.version_of)
    discovery_id = str(earlier["id"]) if earlier else uuid.uuid4().hex
    versions = list(earlier.get("versions", [])) if earlier else []
    version = (max(int(v["version"]) for v in versions) + 1) if versions else 1

    folder.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []

    # the data
    reused = next(
        (
            v
            for v in reversed(versions)
            if v.get("data_key") == key and not v.get("data_embedded")
        ),
        None,
    )
    data_folder: Path | None
    if reused is not None and plan.embed != "always":
        say("The data did not change: the version before refers to them already")
        reference = dict(reused.get("data", {}))
        if plan.data_url:
            reference["url"] = plan.data_url
        _write_json(folder / REFERENCE, reference)
        embedded, data_size, data_folder = False, int(reference.get("size", 0)), None
        data_fp = str(reference.get("fingerprint", ""))
        recorded_folder = reused.get("data_folder")
        if recorded_folder and Path(recorded_folder).is_dir():
            data_folder = Path(recorded_folder)
    else:
        say("Writing the data")
        staging = folder.parent / f".{folder.name}.data"
        if staging.exists():
            shutil.rmtree(staging)
        try:
            written = sharing.write_package(
                project, _share_plan(plan, sessions), staging, moment
            )
        except SharingError as problem:
            shutil.rmtree(staging, ignore_errors=True)
            raise DiscoveryError(str(problem)) from None
        warnings += list(written.warnings)
        data_size = written.size
        data_fp = package_fingerprint(staging)
        embedded = plan.embed == "always" or (
            plan.embed == "auto" and data_size <= plan.limit
        )
        if embedded:
            data_folder = folder / "data"
            staging.replace(data_folder)
        else:
            data_folder = folder.parent / f"{folder.name}_data"
            if data_folder.exists() and any(data_folder.iterdir()):
                shutil.rmtree(staging)
                raise DiscoveryError(
                    f"{data_folder} is not empty: the data are written beside the "
                    "discovery; choose another folder"
                )
            if data_folder.exists():
                data_folder.rmdir()
            staging.replace(data_folder)
            reference = {
                "fingerprint": data_fp,
                "size": data_size,
                "files": len(written.files),
                "folder_name": data_folder.name,
                "url": plan.data_url,
                "sessions": sessions,
                "words": (
                    "The data are a package of their own, too large to travel "
                    "inside. Get it (from the address, if there is one), then "
                    "check it with: trifola discovery verify <this folder> --data "
                    "<its folder>."
                ),
            }
            _write_json(folder / REFERENCE, reference)

    # the method
    say("Writing the method")
    method = folder / "method"
    _write_json(method / "patch.json", _patch_as_shared(result))
    nodes_written: dict[str, str] = {}
    run_nodes = {}
    works: dict[str, dict[str, Any]] = {}
    for node_key in result.plan.order:
        planned = result.plan.nodes[node_key]
        declaration = planned.declaration
        code = _copy_code(declaration, method / "nodes", nodes_written)
        cited = []
        for citation, work in citations_of(declaration):
            cited.append(
                {"key": citation.key, "role": citation.role, "note": citation.note}
            )
            if work is not None:
                works.setdefault(citation.key, {**work, "id": citation.key})
        outcome = result.outcomes[node_key]
        record = _computed(outcome)
        run_nodes[node_key] = {
            "id": declaration.id,
            "name": declaration.name,
            "version": declaration.version,
            "params": _sanitised(planned.params, declaration),
            "seed": planned.seed,
            "upstream": sorted(planned.upstream),
            "fingerprint": planned.fingerprint,
            "state": outcome.state.value,
            "computed_at": str(record.get("finished_at") or ""),
            "seconds": round(float(record.get("seconds") or outcome.seconds), 3),
            "code": code,
            "references": cited,
            "catalogues": {
                name: {"choice": choice, "token": token}
                for name, (choice, token) in planned.catalogues.items()
            },
        }
        for _name, (_choice, token) in planned.catalogues.items():
            copy = project.folder / "cache" / "catalogues" / token.split(":")[-1]
            target = method / "catalogues" / token.split(":")[-1]
            if copy.is_dir() and not target.exists():
                shutil.copytree(copy, target)
    if works:
        # The bibliography travels with the nodes' code: a node's citations
        # resolve from the nearest references.json above it, here too.
        _write_json(
            method / "nodes" / BIBLIOGRAPHY, [works[key] for key in sorted(works)]
        )
    _write_json(
        method / "run.json",
        {
            "patch": result.plan.patch.name,
            "seed": result.plan.patch.seed,
            "started": result.started.astimezone(UTC).isoformat(),
            "finished": result.finished.astimezone(UTC).isoformat(),
            "order": result.plan.order,
            "nodes": run_nodes,
        },
    )
    say("Describing the environment")
    environments = _environments(result, python or sys.executable)
    _write_json(
        method / "environment" / "environment.json",
        {
            "trifola": __version__,
            "trifola_sdk": SDK_VERSION,
            "environments": environments,
        },
    )
    (method / "environment" / "requirements.txt").write_text(
        _requirements(environments[0]), encoding="utf-8"
    )
    (method / "environment" / "Dockerfile").write_text(
        _dockerfile(environments[0]), encoding="utf-8"
    )

    # the results expected
    say("Writing the results expected")
    expected = folder / "expected"
    fingerprints: dict[str, dict[str, Any]] = {}
    verdicts: dict[str, dict[str, Any]] = {}
    claimed = {c.node for c in plan.claims if c.node}
    for node_key in result.plan.order:
        planned = result.plan.nodes[node_key]
        fingerprints[node_key] = {}
        for pin, spec in planned.declaration.outputs.items():
            try:
                value = result.output(node_key, pin)
            except LookupError:
                continue
            content = None if spec.type in UNCOMPARED else content_of(value)
            fingerprints[node_key][pin] = {"type": spec.type, "content": content}
            if isinstance(value, Verdict):
                verdicts.setdefault(node_key, {})[pin] = asdict(value)
            if node_key in claimed and isinstance(value, Table | Tabular):
                target = expected / "outputs" / node_key / f"{pin}.parquet"
                target.parent.mkdir(parents=True, exist_ok=True)
                value.data.to_pandas().to_parquet(target, index=False)
                _write_json(
                    target.with_suffix(".json"),
                    {
                        "type": spec.type,
                        "units": getattr(value, "units", {}),
                        "meta": value.meta,
                    },
                )
            if spec.type == "Report":
                report = value
                shutil.copytree(
                    report.folder, expected / "reports" / node_key, dirs_exist_ok=True
                )
    _write_json(expected / "fingerprints.json", fingerprints)
    _write_json(expected / "verdicts.json", verdicts)

    # what it says, who, when
    previous = [
        {
            "version": v["version"],
            "written_at": v["written_at"],
            "fingerprint": v["fingerprint"],
            "changes": v.get("changes", ""),
        }
        for v in versions
    ]
    data_record = {
        "embedded": embedded,
        "fingerprint": data_fp,
        "size": data_size,
        "folder": "data" if embedded else (data_folder.name if data_folder else ""),
        "url": plan.data_url,
        "sessions": sessions,
    }
    document = {
        "format": FORMAT_NAME,
        "revision": str(revisions.DISCOVERY),
        "id": discovery_id,
        "version": version,
        "title": plan.title.strip(),
        "description": plan.description.strip(),
        "keywords": list(plan.keywords),
        "written_at": moment.isoformat(),
        "authors": [asdict(a) for a in plan.authors if a.name.strip()],
        "licence": plan.licence,
        "claims": [c.to_json() for c in plan.claims],
        "run": {
            "patch": result.plan.patch.name,
            "started": result.started.astimezone(UTC).isoformat(),
            "finished": result.finished.astimezone(UTC).isoformat(),
            "nodes": len(result.plan.order),
        },
        "data": data_record,
        "previous": previous,
        "changes": plan.changes.strip(),
        "written_by": f"TRIFOLA {__version__}",
    }
    _write_json(folder / MARKER, document)
    chosen = LICENCES[plan.licence]
    (folder / "LICENSE.txt").write_text(
        f"{chosen.title}\n{chosen.url}\n\n{chosen.words}\n", encoding="utf-8"
    )
    (folder / "README.md").write_text(
        _readme(document, run_nodes, works), encoding="utf-8"
    )
    _write_json(folder / CRATE, crate(folder, document, run_nodes, works))
    say("Fingerprinting every file")
    listed = sorted(
        p.relative_to(folder).as_posix()
        for p in folder.rglob("*")
        if p.is_file() and p.name != CHECKSUMS
    )
    files = [
        WrittenFile(name, (folder / name).stat().st_size, sharing.sha256(folder / name))
        for name in listed
    ]
    (folder / CHECKSUMS).write_text(
        "".join(f"{w.sha256}  {w.path}\n" for w in files), encoding="utf-8"
    )
    check = sharing.verify_package(folder)
    if not check.ok:
        raise DiscoveryError(
            f"the discovery written does not check: {sharing.describe(check)}"
        )
    package = package_fingerprint(folder)
    versions.append(
        {
            "version": version,
            "written_at": moment.isoformat(),
            "fingerprint": package,
            "claims": len(plan.claims),
            "patch": result.plan.patch.name,
            "run_started": result.started.astimezone(UTC).isoformat(),
            "data": json.loads((folder / REFERENCE).read_text(encoding="utf-8"))
            if not embedded
            else {k: v for k, v in data_record.items() if k != "folder"},
            "data_key": key,
            "data_embedded": embedded,
            "data_folder": str(data_folder) if data_folder and not embedded else "",
            "folder": str(folder),
            "changes": plan.changes.strip(),
        }
    )
    _write_json(
        ledger_path(project.folder, discovery_id),
        {
            "format": LEDGER_FORMAT,
            "revision": str(revisions.DISCOVERY),
            "id": discovery_id,
            "title": plan.title.strip(),
            "versions": versions,
        },
    )
    return DiscoveryReport(
        folder,
        discovery_id,
        version,
        len(plan.claims),
        tuple(files),
        embedded,
        data_folder,
        data_size,
        reused is not None and plan.embed != "always",
        package,
        tuple(warnings),
    )


def _patch_as_shared(result: RunResult) -> dict[str, Any]:
    """The patch as it ran, its path parameters reduced to a file's name."""
    document = result.plan.patch.to_json()
    for node in document.get("nodes", []):
        planned = result.plan.nodes.get(str(node.get("key")))
        if planned is None:
            continue
        params = node.get("params") or {}
        node["params"] = _sanitised(params, planned.declaration)
    return dict(document)


def _copy_code(declaration: Any, into: Path, written: dict[str, str]) -> str:
    """Copy a node's code once; return where it is, inside ``method/``."""
    path = Path(declaration.path).resolve()
    package = path.parent if (path.parent / "__init__.py").is_file() else None
    source = package or path
    if str(source) in written:
        return (
            f"{written[str(source)]}/{path.name}" if package else written[str(source)]
        )
    safe = declaration.id.replace("/", "_")
    if package is not None:
        name = f"nodes/{package.name}"
        number = 2
        while (into.parent / name).exists():
            name = f"nodes/{package.name}_{number}"
            number += 1
        shutil.copytree(
            package,
            into.parent / name,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".*"),
        )
        written[str(source)] = name
        return f"{name}/{path.name}"
    name = f"nodes/{safe}.py"
    (into.parent / name).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, into.parent / name)
    written[str(source)] = name
    return name


# ----------------------------------------------------------------- README --


def _cited_works(
    nodes: dict[str, Any], works: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """The works the nodes cite, each once, in the order of their short form."""
    keys = {c["key"] for node in nodes.values() for c in node.get("references", ())}
    return sorted((works[k] for k in keys if k in works), key=short)


def _readme(
    document: dict[str, Any],
    nodes: dict[str, Any],
    works: dict[str, dict[str, Any]] | None = None,
) -> str:
    chosen = LICENCES[document["licence"]]
    authors = ", ".join(
        a["name"] + (f" ({a['identifier']})" if a.get("identifier") else "")
        for a in document["authors"]
    )
    data = document["data"]
    lines = [
        f"# {document['title']}",
        "",
        f"A discovery made with TRIFOLA: version {document['version']}, written on "
        f"{document['written_at'][:10]} by {authors}, under {chosen.title}: "
        f"{chosen.words} ({chosen.url})",
        "",
    ]
    if document.get("description"):
        lines += [document["description"], ""]
    lines += ["## What it claims", ""]
    for claim in document["claims"]:
        support = []
        if claim.get("test"):
            support.append(claim["test"])
        if claim.get("p") is not None:
            support.append(f"p = {float(claim['p']):.3g}")
        if claim.get("power_checked"):
            support.append("the test's power was checked")
        lines.append(
            f"- **{KIND_WORDS[claim['kind']].capitalize()}.** {claim['words']}"
            + (f" ({'; '.join(support)})" if support else "")
        )
        for caveat in claim.get("caveats") or ():
            lines.append(f"  - Caution: {caveat}")
    lines += [
        "",
        "## How to check it",
        "",
        "1. Every file is listed with its SHA-256 in `SHA256SUMS`: "
        "`sha256sum -c SHA256SUMS` (or `trifola discovery verify .`).",
        "2. The analysis can be done again with TRIFOLA from `method/`: the patch "
        "as it ran (`patch.json`), every node's parameters and seed (`run.json`), "
        "the code of every node (`nodes/`) and the environment "
        "(`environment/`: Python, libraries, and a `Dockerfile` for those who "
        "want a container).",
        "3. What it should give is in `expected/`: every verdict, the fingerprint "
        "of every output's content, the tables the claims rest on, the reports.",
        "",
        "## The data",
        "",
    ]
    if data["embedded"]:
        lines.append(
            "In `data/`: an open package of the recordings, with their review "
            f"(sessions: {', '.join(data['sessions'])}). Its own README says "
            "what is in it."
        )
    else:
        where = data.get("url") or "the folder written beside this one"
        lines.append(
            f"A package of their own ({data['size'] / 1e6:.0f} MB), too large to "
            f"travel inside: {where}. `{REFERENCE}` gives its fingerprint "
            f"({data['fingerprint']}): the SHA-256 of its `SHA256SUMS`."
        )
    cited = _cited_works(nodes, works or {})
    if cited:
        lines += ["", "## What the method rests on", ""]
        lines += [f"- {formatted(work)}" for work in cited]
    lines += ["", "## The run", ""]
    run = document["run"]
    lines.append(
        f"Patch '{run['patch']}', run on {run['started'][:19].replace('T', ' ')} "
        f"UTC, {run['nodes']} nodes:"
    )
    for key, node in nodes.items():
        lines.append(f"- `{key}`: {node['name']} ({node['id']} {node['version']})")
    if document.get("previous"):
        lines += ["", "## Versions", ""]
        for v in document["previous"]:
            lines.append(
                f"- version {v['version']}, {v['written_at'][:10]}"
                + (f": {v['changes']}" if v.get("changes") else "")
            )
        lines.append(
            f"- version {document['version']}, {document['written_at'][:10]}"
            + (f": {document['changes']}" if document.get("changes") else "")
        )
    lines += ["", f"Written by {document['written_by']}.", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------ crate --


FORMATS = {
    ".json": "application/json",
    ".md": "text/markdown",
    ".py": "text/x-python",
    ".parquet": "application/vnd.apache.parquet",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".html": "text/html",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".pdf": "application/pdf",
    ".jsonld": "application/ld+json",
}


WORK_TYPES = {
    "article-journal": "ScholarlyArticle",
    "paper-conference": "ScholarlyArticle",
    "book": "Book",
    "chapter": "Chapter",
    "report": "Report",
    "thesis": "Thesis",
    "software": "SoftwareSourceCode",
    "dataset": "Dataset",
}
"""The schema.org type of a cited work, by its CSL type."""


def encoding_of(name: str) -> str:
    """The media type of a file, by its name."""
    return FORMATS.get(Path(name).suffix.lower(), "text/plain")


def _one(values: list[Any]) -> Any:
    """A single value alone, several as a list (as RO-Crate prefers)."""
    return values[0] if len(values) == 1 else values


def _moment(text: str) -> str:
    return (
        datetime.fromisoformat(text).astimezone(UTC).replace(microsecond=0).isoformat()
    )


def crate(
    folder: Path,
    document: dict[str, Any],
    nodes: dict[str, Any],
    works: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The discovery as a Provenance Run Crate (RO-Crate 1.1, profiles 0.5).

    The patch is the workflow (its steps the nodes, each with its code as the
    tool); the run is a ``CreateAction`` whose object is the data and whose
    result is what is expected; each node's execution is a ``CreateAction``
    orchestrated by a ``ControlAction``, and TRIFOLA's engine the
    ``OrganizeAction`` that ran them. The works a node's code cites are its
    tool's ``citation``, each a contextual entity of its own.
    """
    works = works or {}
    cited_entities: dict[str, dict[str, Any]] = {}
    chosen = LICENCES[document["licence"]]
    people = []
    for number, author in enumerate(document["authors"], start=1):
        identifier = author.get("identifier") or f"#author-{number}"
        people.append({"@id": identifier, "@type": "Person", "name": author["name"]})
    agent = {"@id": people[0]["@id"]} if people else None
    files = sorted(
        p.relative_to(folder).as_posix()
        for p in folder.rglob("*")
        if p.is_file() and p.name not in (CRATE, CHECKSUMS)
    )
    run = document["run"]
    started, finished = _moment(run["started"]), _moment(run["finished"])
    steps: list[dict[str, Any]] = []
    tools: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    controls: list[dict[str, Any]] = []
    tool_ids: dict[str, str] = {}
    for position, (key, node) in enumerate(nodes.items()):
        tool_id = tool_ids.get(node["code"])
        if tool_id is None:
            tool_id = f"method/{node['code']}"
            tool_ids[node["code"]] = tool_id
            tools.append(
                {
                    "@id": tool_id,
                    "@type": ["File", "SoftwareSourceCode", "SoftwareApplication"],
                    "name": node["name"],
                    "identifier": node["id"],
                    "version": node["version"],
                    "programmingLanguage": "Python",
                    "encodingFormat": "text/x-python",
                }
            )
            citations = []
            for cited in node.get("references", ()):
                work = works.get(cited["key"])
                where = link(work) if work is not None else ""
                if work is None or not where:
                    continue
                citations.append({"@id": where})
                cited_entities.setdefault(
                    where,
                    {
                        "@id": where,
                        "@type": WORK_TYPES.get(str(work.get("type")), "CreativeWork"),
                        "name": str(work.get("title", "")),
                        "description": formatted(work),
                    },
                )
            if citations:
                tools[-1]["citation"] = _one(citations)
        step_id = f"#step-{key}"
        steps.append(
            {
                "@id": step_id,
                "@type": "HowToStep",
                "name": key,
                "position": position,
                "workExample": {"@id": tool_id},
            }
        )
        produced = [
            {"@id": f}
            for f in files
            if f.startswith(f"expected/outputs/{key}/")
            or f.startswith(f"expected/reports/{key}/")
        ]
        action: dict[str, Any] = {
            "@id": f"#run-{key}",
            "@type": "CreateAction",
            "name": f"{node['name']} ({key})",
            "description": "Parameters: "
            + json.dumps(node["params"], ensure_ascii=False, default=str),
            "instrument": {"@id": tool_id},
            "endTime": _moment(node["computed_at"])
            if node.get("computed_at")
            else finished,
            "actionStatus": "http://schema.org/CompletedActionStatus",
        }
        if agent is not None:
            action["agent"] = agent
        if produced:
            action["result"] = _one(produced)
        actions.append(action)
        controls.append(
            {
                "@id": f"#control-{key}",
                "@type": "ControlAction",
                "name": f"orchestrate {key}",
                "instrument": {"@id": step_id},
                "object": {"@id": action["@id"]},
            }
        )
    data_part = {"@id": "data/"} if document["data"]["embedded"] else {"@id": REFERENCE}
    whole_run: dict[str, Any] = {
        "@id": "#run",
        "@type": "CreateAction",
        "name": f"Run of the patch '{run['patch']}'",
        "description": f"TRIFOLA ran the {len(nodes)} nodes of the patch "
        f"'{run['patch']}' on the data; what it gave is in expected/.",
        "instrument": {"@id": "method/patch.json"},
        "startTime": started,
        "endTime": finished,
        "object": data_part,
        "result": _one([{"@id": f} for f in files if f.startswith("expected/")]),
        "actionStatus": "http://schema.org/CompletedActionStatus",
    }
    if agent is not None:
        whole_run["agent"] = agent
    root: dict[str, Any] = {
        "@id": "./",
        "@type": "Dataset",
        "name": document["title"],
        "description": document.get("description")
        or "; ".join(c["words"] for c in document["claims"]),
        "datePublished": _moment(document["written_at"]),
        "license": {"@id": chosen.url},
        "version": str(document["version"]),
        "identifier": f"urn:trifola:discovery:{document['id']}",
        "keywords": ", ".join(document.get("keywords") or ["electrophysiology"]),
        "conformsTo": [{"@id": url} for url in PROFILES],
        "mainEntity": {"@id": "method/patch.json"},
        "mentions": [{"@id": "#run"}, *({"@id": a["@id"]} for a in actions)],
        "hasPart": [{"@id": f} for f in files if not f.startswith("data/")]
        + ([{"@id": "data/"}] if document["data"]["embedded"] else []),
    }
    if people:
        root["author"] = _one([{"@id": p["@id"]} for p in people])
    graph: list[dict[str, Any]] = [
        {
            "@id": CRATE,
            "@type": "CreativeWork",
            "conformsTo": [
                {"@id": "https://w3id.org/ro/crate/1.1"},
                {"@id": "https://w3id.org/workflowhub/workflow-ro-crate/1.0"},
            ],
            "about": {"@id": "./"},
        },
        root,
        *(
            {"@id": url, "@type": "CreativeWork", "name": name, "version": version}
            for url, (name, version) in PROFILES.items()
        ),
        {"@id": chosen.url, "@type": "CreativeWork", "name": chosen.title},
        *people,
        {
            "@id": "#trifola",
            "@type": "SoftwareApplication",
            "name": "TRIFOLA",
            "version": __version__,
        },
        {
            "@id": "#trifola-patch",
            "@type": "ComputerLanguage",
            "name": "TRIFOLA patch",
            "alternateName": "trifola-patch",
            "version": str(revisions.PATCH),
        },
        {
            "@id": "method/patch.json",
            "@type": ["File", "SoftwareSourceCode", "ComputationalWorkflow", "HowTo"],
            "name": run["patch"],
            "version": str(document["version"]),
            "encodingFormat": "application/json",
            "programmingLanguage": {"@id": "#trifola-patch"},
            "hasPart": [{"@id": t["@id"]} for t in tools],
            "step": [{"@id": s["@id"]} for s in steps],
        },
        *tools,
        *steps,
        whole_run,
        {
            "@id": "#orchestration",
            "@type": "OrganizeAction",
            "name": "TRIFOLA's engine running the patch",
            "instrument": {"@id": "#trifola"},
            "result": {"@id": "#run"},
            "object": [{"@id": c["@id"]} for c in controls],
            "startTime": started,
            "endTime": finished,
        },
        *controls,
        *actions,
        *(cited_entities[k] for k in sorted(cited_entities)),
    ]
    if document["data"]["embedded"]:
        graph.append(
            {
                "@id": "data/",
                "@type": "Dataset",
                "name": "The data",
                "description": "An open package of the recordings, with their "
                "review: its own README, croissant.json and SHA256SUMS say what "
                "is in it.",
            }
        )
    covered = {"method/patch.json", *(t["@id"] for t in tools)}
    for name in files:
        if name.startswith("data/") or name in covered:
            continue
        entity: dict[str, Any] = {
            "@id": name,
            "@type": "File",
            "name": Path(name).name,
            "encodingFormat": encoding_of(name),
        }
        if name == "README.md":
            entity["about"] = {"@id": "./"}
        graph.append(entity)
    return {
        "@context": [
            "https://w3id.org/ro/crate/1.1/context",
            "https://w3id.org/ro/terms/workflow-run/context",
        ],
        "@graph": graph,
    }


# ------------------------------------------------------------------ check --


@dataclass(frozen=True)
class DiscoveryCheck:
    """What checking a discovery found."""

    files: sharing.Verification
    data: sharing.Verification | None
    """The data package's own check (inside, or given beside)."""
    data_matches: bool | None
    """Whether the data are the ones the discovery was made from (``None``
    when they were not at hand)."""
    words: str

    @property
    def ok(self) -> bool:
        """Whether everything at hand is as it was written."""
        return (
            self.files.ok
            and (self.data is None or self.data.ok)
            and self.data_matches is not False
        )


def read(folder: Path) -> dict[str, Any]:
    """A discovery's ``discovery.json``.

    Raises:
        DiscoveryError: If it is not a discovery, or of a later revision.
    """
    path = Path(folder) / MARKER
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise DiscoveryError(
            f"{folder} is not a discovery: it has no {MARKER}"
        ) from None
    if document.get("format") != FORMAT_NAME:
        raise DiscoveryError(f"{path} is not a {FORMAT_NAME} file")
    found = Revision.parse(str(document.get("revision")))
    if not revisions.is_readable(found, revisions.DISCOVERY):
        raise DiscoveryError(f"{path} is of revision {found}: update TRIFOLA")
    return dict(document)


def verify_discovery(folder: Path, data: Path | None = None) -> DiscoveryCheck:
    """Check a discovery's files and, when at hand, its data.

    Args:
        folder: The discovery's folder.
        data: The data package, when it travels apart (found beside the
            discovery by its name when not given).
    """
    folder = Path(folder)
    document = read(folder)
    files = sharing.verify_package(folder)
    recorded = document["data"]
    if recorded["embedded"]:
        where: Path | None = folder / "data"
    else:
        where = data or folder.parent / str(recorded.get("folder") or "")
        if not recorded.get("folder") and data is None:
            where = None
    data_check = None
    matches: bool | None = None
    if where is not None and (where / CHECKSUMS).is_file():
        data_check = sharing.verify_package(where)
        matches = package_fingerprint(where) == recorded["fingerprint"]
    parts = [f"the discovery: {sharing.describe(files)}"]
    if data_check is None:
        parts.append(
            "the data are not at hand: give their folder to check them"
            if not recorded["embedded"]
            else "the data are missing"
        )
        if recorded["embedded"]:
            matches = False
    else:
        parts.append(f"the data: {sharing.describe(data_check)}")
        parts.append(
            "they are the data it was made from"
            if matches
            else "they are NOT the data it was made from (another fingerprint)"
        )
    return DiscoveryCheck(files, data_check, matches, "; ".join(parts))


def describe(document: dict[str, Any]) -> str:
    """A discovery in a few lines."""
    authors = ", ".join(a["name"] for a in document["authors"])
    data = document["data"]
    lines = [
        f"{document['title']} — version {document['version']}, "
        f"{document['written_at'][:10]}, by {authors}",
        f"  id        {document['id']}",
        f"  run       patch '{document['run']['patch']}', "
        f"{document['run']['started'][:16].replace('T', ' ')} UTC, "
        f"{document['run']['nodes']} nodes",
        "  data      "
        + (
            f"inside ({data['size'] / 1e6:.1f} MB)"
            if data["embedded"]
            else f"apart ({data['size'] / 1e6:.1f} MB): "
            + (data.get("url") or data.get("folder") or "not published yet")
        ),
        f"  sessions  {', '.join(data['sessions'])}",
        "",
        "Claims",
    ]
    for claim in document["claims"]:
        p = f" (p = {float(claim['p']):.3g})" if claim.get("p") is not None else ""
        lines.append(f"  [{KIND_WORDS[claim['kind']]}] {claim['words']}{p}")
    if document.get("previous"):
        lines += ["", "Versions"]
        for v in document["previous"]:
            lines.append(
                f"  {v['version']}  {v['written_at'][:10]}  {v.get('changes', '')}"
            )
        lines.append(
            f"  {document['version']}  {document['written_at'][:10]}  "
            f"{document.get('changes', '')}"
        )
    return "\n".join(lines)


__all__ = [
    "Claim",
    "DiscoveryCheck",
    "DiscoveryError",
    "DiscoveryPlan",
    "DiscoveryReport",
    "describe",
    "drafted_claims",
    "problems",
    "read",
    "verify_discovery",
    "write_discovery",
]
