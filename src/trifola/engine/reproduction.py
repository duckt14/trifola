# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Doing a discovery again, and saying how close it came.

A discovery package (:mod:`trifola.engine.discovery`) holds a run's claims,
its data, its method and what it gave. Doing it again (``docs/DISCOVERY.md``):

1. the discovery is checked (every file against its SHA-256; the data are
   the ones it was made from);
2. a new project is made, the data package imported into it with its review
   (excluded windows, roles, settling, notes, organisms), and the
   discovery's method copied beside;
3. the patch runs with **the code of the nodes in the discovery**, not the
   library installed here (a difference is noted), with the copies of the
   catalogues it compared with, in this TRIFOLA's environment or in one
   rebuilt from the discovery's list of libraries;
4. what it gives is compared with what the discovery expected, and said at
   one of four levels, the same for everybody:

   * **identical**: every output has the same content fingerprint;
   * **equivalent**: every verdict has the same outcome, and every number of
     the verdicts and of the claims' tables agrees to a millionth (as when
     another numpy or another processor rounds differently);
   * **confirmed**: every verdict has the same outcome, though numbers
     differ more (as when a library draws other random numbers);
   * **different**: at least one verdict changed its outcome, or a node did
     not finish; what changed is listed.

The result is a **receipt** (``reproduction.json``, ``trifola-reproduction``
1.0): which discovery, at which level, each claim held or not, the
differences, the environment, who and when, sealed with the SHA-256 of its
content. Sent back to the discovery's authors, it can be recorded in their
catalogue beside the sightings (:func:`record_receipt`).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from trifola import __version__
from trifola.core import revisions
from trifola.core.project import Project, ProjectError
from trifola.core.revisions import Revision
from trifola.engine import discovery
from trifola.engine.catalogue_input import COPY
from trifola.engine.discovery import DiscoveryError, content_of
from trifola.engine.patch import Patch
from trifola.engine.registry import Registry, RegistryError
from trifola.engine.runner import FINISHED_OK, Engine, RunResult
from trifola.engine.sharing import Author

FORMAT_NAME = "trifola-reproduction"
RECEIPT = "reproduction.json"
LEVELS = ("identical", "equivalent", "confirmed", "different")
LEVEL_WORDS = {
    "identical": "identical: every output has the same content",
    "equivalent": "equivalent: the same verdicts, and every number agrees to a "
    "millionth",
    "confirmed": "conclusions confirmed: the same verdicts, though some numbers "
    "differ more",
    "different": "different: at least one verdict changed",
}
RTOL = 1e-6
"""How far two numbers may differ, in proportion, and still agree."""
ATOL = 1e-12
"""How far two numbers near zero may differ and still agree."""
FOLDER = "discovery"
"""Where, in the project made to do it again, the discovery's method is."""
NOT_FOR_NODES = (
    "pyside6",
    "shiboken6",
    "pyqtgraph",
    "pytest",
    "mypy",
    "ruff",
    "coverage",
    "types-",
    "pre-commit",
)
"""Libraries of TRIFOLA's window and of its development, not of the nodes:
left out when an environment is rebuilt."""


class ReproductionError(ValueError):
    """A discovery that cannot be done again, or a receipt that cannot be read."""


# --------------------------------------------------------------- prepare --


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def prepare(
    folder: Path,
    into: Path,
    data: Path | None = None,
    when: datetime | None = None,
) -> tuple[Project, dict[str, Any]]:
    """Check the discovery, and make the project it will be done again in.

    Raises:
        ReproductionError: If a file changed, the data are not at hand or are
            not the ones it was made from, or ``into`` is not new or empty.
    """
    folder, into = Path(folder).resolve(), Path(into).resolve()
    data = Path(data).resolve() if data is not None else None
    try:
        document = discovery.read(folder)
        check = discovery.verify_discovery(folder, data)
    except DiscoveryError as problem:
        raise ReproductionError(str(problem)) from None
    if not check.files.ok:
        raise ReproductionError(
            f"the discovery changed since it was written: {check.words}"
        )
    if check.data is None:
        raise ReproductionError(
            "the data are not at hand: get the data package (see data-reference."
            "json) and give its folder with --data"
        )
    if not check.ok:
        raise ReproductionError(f"the data cannot be used: {check.words}")
    if into.exists() and any(into.iterdir()):
        raise ReproductionError(f"{into} is not empty: choose a new or empty folder")
    data_folder = (
        folder / "data"
        if document["data"]["embedded"]
        else (data or folder.parent / str(document["data"]["folder"]))
    )
    try:
        project = Project.create(
            into, f"Reproduction of {document['title']}", when=when
        )
        project.import_package(data_folder, when=when)
    except ProjectError as problem:
        raise ReproductionError(str(problem)) from None
    target = into / FOLDER
    shutil.copytree(
        folder,
        target,
        ignore=lambda path, names: ["data"] if Path(path) == folder else [],
    )
    return project, document


def patch_for(project: Project) -> Patch:
    """The discovery's patch, made to run here.

    A path parameter (a folder to export to) points into the project's
    ``exports/``; a catalogue parameter to the copies the discovery was made
    with.
    """
    method = project.folder / FOLDER / "method"
    patch = Patch.load(method / "patch.json")
    run = json.loads((method / "run.json").read_text(encoding="utf-8"))
    registry = Registry([method / "nodes"])
    for key, node in run["nodes"].items():
        try:
            declaration = registry.resolve(node["id"], node["version"]).declaration
        except RegistryError as problem:
            raise ReproductionError(str(problem)) from None
        changes: dict[str, Any] = {}
        for name, param in declaration.params.items():
            value = node["params"].get(name)
            if param.type == "path" and value:
                changes[name] = str(project.folder / "exports" / Path(str(value)).name)
            elif param.type == "catalogue":
                token = str((node.get("catalogues") or {}).get(name, {}).get("token"))
                copies = method / "catalogues" / token.split(":")[-1]
                changes[name] = f"{COPY}{copies}" if copies.is_dir() else value
        if changes:
            patch = patch.with_params(key, **changes)
    return patch


# ------------------------------------------------------------ environment --


def _wanted(line: str) -> bool:
    name = line.strip().lower()
    return (
        bool(name) and not name.startswith("#") and not name.startswith(NOT_FOR_NODES)
    )


def rebuild_environment(
    folder: Path,
    target: Path,
    progress: Callable[[str], None] | None = None,
) -> str:
    """Rebuild the discovery's environment in ``target``; its interpreter.

    With ``uv`` (when installed) the very version of Python is fetched;
    without it, this TRIFOLA's Python makes the environment. The libraries
    of the discovery's list are installed at their versions (those of
    TRIFOLA's window and development left out), then TRIFOLA's kit.

    Raises:
        ReproductionError: If an installation fails (often: no network).
    """
    from trifola.engine.environments import sdk_install_command

    say = progress or (lambda _text: None)
    environment = folder / "method" / "environment"
    described = json.loads((environment / "environment.json").read_text("utf-8"))
    python_version = str(described["environments"][0].get("python", ""))
    major_minor = ".".join(python_version.split(".")[:2])
    lines = (environment / "requirements.txt").read_text("utf-8").splitlines()
    wanted = target.parent / f"{target.name}-requirements.txt"
    wanted.write_text("\n".join(line for line in lines if _wanted(line)) + "\n")
    uv = shutil.which("uv")
    python = str(
        target / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    )

    def run(command: list[str], what: str) -> None:
        say(what)
        done = subprocess.run(command, capture_output=True, text=True)
        if done.returncode != 0:
            raise ReproductionError(
                f"{what} failed: {(done.stderr or done.stdout).strip()[-600:]}"
            )

    if uv:
        run(
            [uv, "venv", "--python", major_minor or "3", str(target)],
            f"Making an environment with Python {major_minor}",
        )
        run(
            [uv, "pip", "install", "--python", python, "-r", str(wanted)],
            "Installing the discovery's libraries",
        )
        kit = sdk_install_command(python)[-1]
        run([uv, "pip", "install", "--python", python, kit], "Installing TRIFOLA's kit")
    else:
        run([sys.executable, "-m", "venv", str(target)], "Making an environment")
        run(
            [python, "-m", "pip", "install", "-r", str(wanted)],
            "Installing the discovery's libraries",
        )
        run(sdk_install_command(python), "Installing TRIFOLA's kit")
    return python


# --------------------------------------------------------------- compare --


@dataclass(frozen=True)
class Comparison:
    """How close a run came to what a discovery expected."""

    level: str
    claims: tuple[dict[str, Any], ...]
    differences: tuple[str, ...]
    obtained: dict[str, dict[str, str | None]]
    """The content fingerprint of every output obtained."""
    other_content: tuple[str, ...] = ()
    """Outputs whose content is not exactly the one expected (``node.pin``)."""

    @property
    def words(self) -> str:
        """The level, in words."""
        return LEVEL_WORDS[self.level]


def _close(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    try:
        return bool(
            np.isclose(float(a), float(b), rtol=RTOL, atol=ATOL, equal_nan=True)
        )
    except (TypeError, ValueError):
        return bool(a == b)


def frames_agree(expected: pd.DataFrame, obtained: pd.DataFrame) -> str:
    """Why two tables do not agree to a millionth; empty when they do."""
    if list(expected.columns) != list(obtained.columns):
        return "its columns differ"
    if len(expected) != len(obtained):
        return f"{len(expected)} rows were expected, {len(obtained)} came"
    for column in expected.columns:
        left, right = expected[column], obtained[column]
        if pd.api.types.is_numeric_dtype(left) and pd.api.types.is_numeric_dtype(right):
            a = left.to_numpy(dtype=float, na_value=np.nan)
            b = right.to_numpy(dtype=float, na_value=np.nan)
            if not np.allclose(a, b, rtol=RTOL, atol=ATOL, equal_nan=True):
                worst = np.nanmax(np.abs(a - b)) if len(a) else 0.0
                return f"'{column}' differs (by up to {worst:.3g})"
        elif not left.astype(str).equals(right.astype(str)):
            return f"'{column}' differs"
    return ""


def compare(folder: Path, result: RunResult) -> Comparison:
    """Compare a run with what the discovery in ``folder`` expected."""
    document = discovery.read(folder)
    expected = json.loads((folder / "expected" / "fingerprints.json").read_text())
    verdicts = json.loads((folder / "expected" / "verdicts.json").read_text())
    differences: list[str] = []
    other_content: list[str] = []
    obtained: dict[str, dict[str, str | None]] = {}
    same_content = True
    for key, pins in expected.items():
        outcome = result.outcomes.get(key)
        if outcome is None or outcome.state not in FINISHED_OK:
            differences.append(f"'{key}' did not finish")
            same_content = False
            continue
        obtained[key] = {}
        for pin, recorded in pins.items():
            try:
                value = result.output(key, pin)
            except LookupError:
                differences.append(f"'{key}' gave no '{pin}'")
                same_content = False
                continue
            content = None if recorded["content"] is None else content_of(value)
            obtained[key][pin] = content
            if content != recorded["content"]:
                same_content = False
                other_content.append(f"{key}.{pin}")
    outcomes_held = True
    numbers_agree = True
    found_verdicts: dict[str, dict[str, Any]] = {}
    for key, pins in verdicts.items():
        for pin, was in pins.items():
            try:
                now = result.output(key, pin)
            except LookupError:
                outcomes_held = False
                continue
            found_verdicts.setdefault(key, {})[pin] = now
            if now.outcome != was["outcome"]:
                outcomes_held = False
                differences.append(
                    f"'{key}': '{was['outcome']}' was expected, '{now.outcome}' came"
                )
            elif not (
                _close(now.p, was.get("p"))
                and _close(now.statistic, was.get("statistic"))
            ):
                numbers_agree = False
                differences.append(
                    f"'{key}': the same outcome, with p {_number(now.p)} instead of "
                    f"{_number(was.get('p'))}"
                )
    tables = folder / "expected" / "outputs"
    for path in sorted(tables.glob("*/*.parquet")) if tables.is_dir() else []:
        key, pin = path.parent.name, path.stem
        try:
            now = result.output(key, pin)
        except LookupError:
            numbers_agree = False
            continue
        why = frames_agree(pd.read_parquet(path), now.data.to_pandas())
        if why:
            numbers_agree = False
            differences.append(f"'{key}' '{pin}': {why}")
    claims = []
    for claim in document["claims"]:
        held: bool | None
        got = ""
        if claim.get("entry"):
            proposals = _proposals_of(result, claim.get("node", ""))
            held = claim["entry"] in proposals
            got = "proposed again" if held else "not proposed again"
        elif claim.get("node") and claim.get("pin"):
            verdict = found_verdicts.get(claim["node"], {}).get(claim["pin"])
            got = verdict.outcome if verdict is not None else "no verdict"
            held = verdict is not None and verdict.outcome == claim.get("outcome")
        else:
            held = None
            got = "not tested: a description"
        claims.append(
            {
                "id": claim["id"],
                "kind": claim["kind"],
                "words": claim["words"],
                "entry": claim.get("entry", ""),
                "catalogue": claim.get("catalogue", ""),
                "expected": claim.get("outcome", ""),
                "obtained": got,
                "held": held,
            }
        )
    unfinished = any("did not finish" in d for d in differences)
    if same_content and not unfinished:
        level = "identical"
    elif outcomes_held and numbers_agree and not unfinished:
        level = "equivalent"
    elif outcomes_held and not unfinished:
        level = "confirmed"
    else:
        level = "different"
    return Comparison(
        level, tuple(claims), tuple(differences), obtained, tuple(other_content)
    )


def _number(value: Any) -> str:
    return "—" if value is None else f"{float(value):.3g}"


def _proposals_of(result: RunResult, key: str) -> set[str]:
    try:
        table = result.output(key, "proposals")
    except LookupError:
        return set()
    return {str(p) for p in table.data.to_pandas().get("proposal", [])}


def code_differences(project: Project, here: Registry) -> list[str]:
    """Nodes whose code in the discovery differs from the nodes installed here."""
    method = project.folder / FOLDER / "method"
    run = json.loads((method / "run.json").read_text(encoding="utf-8"))
    notes = []
    for key, node in run["nodes"].items():
        theirs = method / node["code"]
        try:
            path = here.resolve(node["id"], node["version"]).declaration.path
            ours = Path(path) if path is not None else theirs
        except RegistryError:
            notes.append(
                f"'{key}' ({node['id']} {node['version']}) is not installed here"
            )
            continue
        if not theirs.is_file() or theirs.read_bytes() != ours.read_bytes():
            notes.append(
                f"'{key}': the code of {node['id']} {node['version']} differs from "
                "this TRIFOLA's library; the discovery's own was used"
            )
    return notes


# ---------------------------------------------------------------- receipt --


def seal_of(document: dict[str, Any]) -> str:
    """The SHA-256 of a receipt's content, its seal left out."""
    content = {k: v for k, v in document.items() if k != "seal"}
    text = json.dumps(content, sort_keys=True, ensure_ascii=False, default=str)
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_receipt(path: Path) -> dict[str, Any]:
    """A receipt, its seal checked.

    Raises:
        ReproductionError: If it is not a receipt, is of a later revision, or
            its content changed since it was sealed.
    """
    path = Path(path)
    if path.is_dir():
        path = path / RECEIPT
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise ReproductionError(f"{path} is not a receipt of reproduction") from None
    if document.get("format") != FORMAT_NAME:
        raise ReproductionError(f"{path} is not a {FORMAT_NAME} file")
    found = Revision.parse(str(document.get("revision")))
    if not revisions.is_readable(found, revisions.DISCOVERY):
        raise ReproductionError(f"{path} is of revision {found}: update TRIFOLA")
    if document.get("seal") != seal_of(document):
        raise ReproductionError(
            f"{path} changed since it was sealed: it cannot be trusted"
        )
    return dict(document)


@dataclass(frozen=True)
class Reproduced:
    """What :func:`rerun` did."""

    project: Project
    comparison: Comparison
    receipt: Path
    notes: tuple[str, ...]


def rerun(
    folder: Path,
    into: Path,
    data: Path | None = None,
    author: Author | None = None,
    rebuild: bool = False,
    progress: Callable[[str], None] | None = None,
    workers: int | None = None,
    installed: Callable[[Path], Registry] | None = None,
) -> Reproduced:
    """Do a discovery again in a new project ``into``, and write the receipt.

    Args:
        folder: The discovery.
        into: A new or empty folder for the project made to do it again.
        data: The data package, when it travels apart.
        author: Who did it again (for the receipt).
        rebuild: Rebuild the discovery's environment (needs the network)
            instead of running in this TRIFOLA's.
        progress: Told, in words, what is being done.
        workers: How many nodes may run at once.
        installed: The nodes installed here, for a project's folder: their
            code is compared with the discovery's (a difference is noted).

    Raises:
        ReproductionError: If it cannot be done again (see :func:`prepare`).
    """
    say = progress or (lambda _text: None)
    folder = Path(folder).resolve()
    say("Checking the discovery and importing its data")
    project, document = prepare(folder, into, data)
    notes = code_differences(project, installed(project.folder)) if installed else []
    python = None
    if rebuild:
        python = rebuild_environment(folder, project.folder / "environment", say)
    patch = patch_for(project)
    registry = Registry([project.folder / FOLDER / "method" / "nodes"])
    engine = Engine(project.folder, registry, workers, python, None)
    say(f"Running the patch '{patch.name}' with the discovery's nodes")
    try:
        result = engine.run(engine.plan(patch))
    except Exception as problem:
        raise ReproductionError(f"the patch could not run: {problem}") from None
    planned = json.loads(
        (project.folder / FOLDER / "method" / "run.json").read_text("utf-8")
    )["nodes"]
    for key, node in planned.items():
        mine = result.plan.nodes.get(key)
        if mine is not None and mine.seed != node["seed"]:
            notes.append(
                f"'{key}' ran with another seed ({mine.seed}, not {node['seed']})"
            )
    say("Comparing with what the discovery expected")
    comparison = compare(folder, result)
    environment = discovery.environment_of(python or sys.executable)
    who = author or Author("")
    receipt = {
        "format": FORMAT_NAME,
        "revision": str(revisions.DISCOVERY),
        "discovery": {
            "id": document["id"],
            "version": document["version"],
            "title": document["title"],
            "fingerprint": discovery.package_fingerprint(folder),
            "data_fingerprint": document["data"]["fingerprint"],
            "authors": [a["name"] for a in document["authors"]],
        },
        "level": comparison.level,
        "words": comparison.words,
        "claims": list(comparison.claims),
        "differences": list(comparison.differences),
        "other_content": list(comparison.other_content),
        "notes": notes,
        "environment": {
            "python": environment.get("python"),
            "system": environment.get("system"),
            "machine": environment.get("machine"),
            "rebuilt": rebuild,
            "packages": environment.get("packages"),
        },
        "obtained": comparison.obtained,
        "by": {"name": who.name, "identifier": who.identifier},
        "at": _now().isoformat(),
        "written_by": f"TRIFOLA {__version__}",
    }
    receipt["seal"] = seal_of(receipt)
    path = project.folder / RECEIPT
    path.write_text(
        json.dumps(receipt, indent=1, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    return Reproduced(project, comparison, path, tuple(notes))


def describe_receipt(document: dict[str, Any]) -> str:
    """A receipt in a few lines."""
    found = document["discovery"]
    by = document["by"].get("name") or "someone not named"
    lines = [
        f"Reproduction of '{found['title']}' (version {found['version']}, "
        f"{found['id'][:8]}), by {by}, {document['at'][:10]}",
        f"  {document['words'][:1].upper()}{document['words'][1:]}.",
        "",
        "Claims",
    ]
    for claim in document["claims"]:
        state = {True: "held", False: "did NOT hold", None: "not tested"}[claim["held"]]
        lines.append(f"  [{state}] {claim['words']}")
        if claim["held"] is False:
            lines.append(
                f"      expected: {claim['expected']}; came: {claim['obtained']}"
            )
    if document["differences"]:
        lines += ["", "Differences"] + [f"  - {d}" for d in document["differences"]]
    if document["notes"]:
        lines += ["", "Notes"] + [f"  - {n}" for n in document["notes"]]
    env = document["environment"]
    lines += [
        "",
        f"Python {env['python']} on {env['system']} ({env['machine']})"
        + (", environment rebuilt from the discovery's list" if env["rebuilt"] else ""),
    ]
    return "\n".join(lines)


def record_receipt(path: Path, notes: str = "") -> list[Any]:
    """Record a receipt's reproductions in the user's catalogue.

    One reproduction per claim that rests on a catalogued entry (claims that
    do not are kept in the receipt only).

    Raises:
        ReproductionError: If the receipt cannot be trusted, or has no claim
            resting on a catalogued entry.
    """
    from trifola.core import catalogue as catalogues
    from trifola.core.catalogue import CatalogueError, Reproduction

    document = read_receipt(path)
    resting = [c for c in document["claims"] if c.get("entry")]
    if not resting:
        raise ReproductionError(
            "no claim of this discovery rests on a catalogued entry: keep the "
            "receipt with the discovery"
        )
    own = catalogues.mine()
    recorded = []
    for claim in resting:
        identity = hashlib.blake2b(
            f"{document['seal']}|{claim['entry']}".encode(), digest_size=16
        ).hexdigest()
        try:
            recorded.append(
                own.record_reproduction(
                    Reproduction(
                        entry=claim["entry"],
                        catalogue=claim.get("catalogue", ""),
                        id=identity,
                        at=document["at"],
                        level=document["level"],
                        held=bool(claim["held"]),
                        discovery=document["discovery"]["id"],
                        discovery_version=int(document["discovery"]["version"]),
                        author=document["by"].get("name") or "someone not named",
                        author_identifier=document["by"].get("identifier", ""),
                        notes=notes,
                    )
                )
            )
        except CatalogueError as problem:
            raise ReproductionError(str(problem)) from None
    return recorded


__all__ = [
    "LEVELS",
    "Comparison",
    "Reproduced",
    "ReproductionError",
    "compare",
    "describe_receipt",
    "read_receipt",
    "record_receipt",
    "rerun",
]
