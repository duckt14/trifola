# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""``trifola run``, ``trifola node check`` and ``trifola env``.

The engine without the interface (design, section 7): the same patches, the
same cache, the same results as the interface will produce, from a terminal.
Useful for long analyses, for automation and to prove the engine on its own.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import trifola.library
from trifola.core.project import Project, ProjectError
from trifola.engine import environments, reports
from trifola.engine.patch import Patch, PatchError
from trifola.engine.plan import PlanError
from trifola.engine.registry import Registry
from trifola.engine.runner import Engine, NodeEvent, RunResult, State

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_REFUSED = 3
EXIT_CANCELLED = 130

LIBRARY = Path(trifola.library.__file__).resolve().parent
"""The standard library of nodes and its bundled patches."""


def registry_for(project: Path) -> Registry:
    """The standard library plus the project's own ``nodes/``."""
    return Registry([LIBRARY, project / "nodes"])


def bundled_patches() -> dict[str, Path]:
    """Patches shipped with the library, by name."""
    found: dict[str, Path] = {}
    for path in sorted(LIBRARY.rglob("*.json")):
        if any(part.startswith("_") for part in path.relative_to(LIBRARY).parts):
            continue
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(document, dict) and document.get("format") == "trifola-patch":
            found[path.stem] = path
    return found


def find_patch(text: str) -> Path:
    """A patch file, or the name of a bundled patch."""
    path = Path(text)
    if path.is_file():
        return path
    bundled = bundled_patches()
    if text in bundled:
        return bundled[text]
    known = ", ".join(sorted(bundled)) or "none"
    raise PatchError(
        f"no patch file '{text}', and no bundled patch of that name (bundled: {known})"
    )


def parse_setting(text: str) -> tuple[str, str, Any]:
    """``key.param=value``: the value is read as JSON when it can be."""
    target, sep, raw = text.partition("=")
    key, dot, param = target.partition(".")
    if not sep or not dot or not key or not param:
        raise PatchError(f"--set needs node.param=value, got '{text}'")
    try:
        value: Any = json.loads(raw)
    except json.JSONDecodeError:
        value = raw
    return key, param, value


def _printer(quiet: bool) -> Any:
    shown = {
        State.RUNNING,
        State.DONE,
        State.WARNING,
        State.FAILED,
        State.BLOCKED,
        State.CANCELLED,
        State.CACHED,
    }

    def show(event: NodeEvent) -> None:
        if quiet or event.fraction is not None or event.state not in shown:
            return
        if event.state is State.RUNNING and event.text:
            return
        extra = f"  {event.text.splitlines()[0][:100]}" if event.text else ""
        print(f"  {event.state.value:<9} {event.key}{extra}", flush=True)

    return show


def run_patch(
    patch_text: str,
    project_folder: Path,
    settings: list[str],
    workers: int | None,
    force: bool,
    quiet: bool,
) -> int:
    """``trifola run``."""
    try:
        created = not (project_folder / "project.json").is_file()
        project = Project.open_or_create(project_folder, adopt=True)
        if created:
            print(f"Created a TRIFOLA project in {project.folder}")
        patch = Patch.load(find_patch(patch_text))
        for setting in settings:
            key, param, value = parse_setting(setting)
            patch = patch.with_params(key, **{param: value})
        engine = Engine(
            project.folder,
            registry_for(project.folder),
            workers,
            project.manifest.get("environment"),
            environments.default_environment(),
        )
        plan = engine.plan(patch)
    except (ProjectError, PatchError, PlanError) as problem:
        print(f"trifola run: {problem}", file=sys.stderr)
        return EXIT_REFUSED
    for note in plan.notes:
        print(f"  note      {note}")
    print(
        f"Running '{patch.name}': {len(plan.order)} nodes, "
        f"{engine.workers} at a time, in {project.folder}"
    )
    cancel = threading.Event()
    outcome: list[RunResult] = []
    thread = threading.Thread(
        target=lambda: outcome.append(engine.run(plan, _printer(quiet), force, cancel)),
        daemon=True,
    )
    thread.start()
    try:
        while thread.is_alive():
            thread.join(0.2)
    except KeyboardInterrupt:
        print("\nStopping: the running nodes are asked to end…", flush=True)
        cancel.set()
        thread.join()
    if not outcome:
        print("trifola run: the engine stopped without a result", file=sys.stderr)
        return EXIT_FAILED
    result = outcome[0]
    print(summary(result))
    exported = export_reports(result, project.folder)
    for path in exported:
        print(f"Report: {path}")
    from trifola.engine import catalogue_proposals

    proposed = catalogue_proposals.collect(result, project.folder)
    if proposed:
        print(
            f"Catalogue: {len(proposed)} new proposal(s), waiting for you: "
            f"trifola catalogue proposals --project {project.folder}"
        )
    if result.cancelled:
        return EXIT_CANCELLED
    return EXIT_OK if result.ok else EXIT_FAILED


def summary(result: RunResult) -> str:
    """One line per node with its result, then the problems explained.

    A problem says what happened, why and what to do; a fault of a node says
    so. Python's own account of a failure stays in the run's record.
    """
    lines = ["", f"{'node':<24} {'state':<9} {'time':>8}  result"]
    for o in result.outcomes.values():
        lines.append(
            f"{o.key:<24} {o.state.value:<9} {o.seconds:7.1f}s  {o.headline}".rstrip()
        )
    traced = False
    for o in result.outcomes.values():
        for code, text in o.warnings:
            lines.append(f"warning   {o.key}: {code}: {text}")
        if o.error:
            head = "fault in" if o.fault else o.state.value.lower()
            lines.append(f"{head:<9} {o.key}: {o.error}")
            if o.why:
                lines.append(f"{'':<9} why: {o.why}")
            if o.fix:
                lines.append(f"{'':<9} what to do: {o.fix}")
        traced = traced or bool(o.traceback)
    total = (result.finished - result.started).total_seconds()
    lines.append(
        f"\n{'ok' if result.ok else 'not complete'} in {total:.1f} s; "
        f"record in {result.log_path}"
    )
    if traced:
        lines.append("technical details of the failures: in the record")
    return "\n".join(lines)


def export_reports(result: RunResult, project: Path) -> list[Path]:
    """Fix every report the run produced in the project's ``results/``.

    An identical earlier result is replaced (:mod:`trifola.engine.reports`).
    """
    return [e.path for e in reports.export_reports(result, project)]


# ------------------------------------------------------------------ nodes --


def check_node_file(path: Path, python: str | None) -> int:
    """``trifola node check``."""
    if python and Path(python).resolve() != Path(sys.executable).resolve():
        done = subprocess.run(
            [python, "-m", "trifola_sdk.check", str(path), "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            report = json.loads(done.stdout.strip().splitlines()[-1])
        except (json.JSONDecodeError, IndexError):
            print(
                f"trifola node check: {python} could not check the node "
                f"(is trifola-sdk installed there?)\n{done.stderr[-2000:]}",
                file=sys.stderr,
            )
            return EXIT_REFUSED
    else:
        from trifola_sdk.check import check_node

        report = check_node(path).to_json()
    print(f"Node      {report['node_id'] or '(unreadable)'}  [{report['path']}]")
    print(f"Example   {report['example']}")
    print(f"Power     {report['power']}")
    for warning in report["warnings"]:
        print(f"warning   {warning}")
    for error in report["errors"]:
        print(f"error     {error}")
    print("passed" if report["passed"] else "not passed")
    return EXIT_OK if report["passed"] else EXIT_FAILED


def node_references(node_id: str | None, project: Path | None, csl: bool) -> int:
    """``trifola node references``: what one node, or every node, cites."""
    from trifola_sdk.references import citations_of, formatted, short

    registry = registry_for(project) if project is not None else Registry([LIBRARY])
    latest = {
        key: versions[max(versions, key=lambda v: tuple(map(int, v.split("."))))]
        for key, versions in registry.nodes.items()
    }
    if node_id is not None:
        declaration = latest.get(node_id)
        if declaration is None:
            print(f"trifola node references: no node '{node_id}'", file=sys.stderr)
            return EXIT_REFUSED
        chosen = {node_id: declaration}
    else:
        chosen = latest
    works: dict[str, dict[str, Any]] = {}
    citing: dict[str, list[str]] = {}
    missing: list[str] = []
    for key in sorted(chosen):
        declaration = chosen[key]
        for citation, work in citations_of(declaration):
            if work is None:
                missing.append(f"{declaration.name}: {citation.key}")
                continue
            works.setdefault(citation.key, {**work, "id": citation.key})
            citing.setdefault(citation.key, []).append(
                f"{declaration.name} ({citation.role})"
            )
    if csl:
        print(
            json.dumps([works[k] for k in sorted(works)], ensure_ascii=False, indent=2)
        )
        return EXIT_OK
    if node_id is not None and not works and not missing:
        print(f"{chosen[node_id].name} cites no published work.")
        return EXIT_OK
    for key in sorted(works, key=lambda k: short(works[k])):
        print(formatted(works[key]))
        print("    cited by: " + ", ".join(citing[key]))
    for line in missing:
        print(f"not found in any bibliography: {line}")
    return EXIT_OK


# ----------------------------------------------------------- environments --


def list_environments(project: Path | None) -> int:
    """``trifola env list``."""
    default = environments.default_environment()
    project_env = None
    if project is not None and (project / "project.json").is_file():
        project_env = Project.open(project).manifest.get("environment")
    for env in environments.discover(project):
        marks = []
        if default and Path(env.python) == Path(default):
            marks.append("default")
        if project_env and Path(env.python) == Path(project_env):
            marks.append("project")
        if env.usable:
            state = f"kit {env.sdk}"
        elif env.sdk:
            state = f"kit {env.sdk}, not compatible"
        elif env.problem:
            state = f"cannot be used: {env.problem}"
        else:
            state = "no kit"
        mark = f" ({', '.join(marks)})" if marks else ""
        version = env.version or "?"
        print(f"{env.kind:<10} {env.name:<24} Python {version:<8} {state}{mark}")
        print(f"{'':<10} {env.python}")
    return EXIT_OK


def check_environment(python: str) -> int:
    """``trifola env check``: can this interpreter run nodes?"""
    env = environments.probe(python)
    if env.problem:
        print(f"{python}: cannot be used: {env.problem}")
        return EXIT_FAILED
    print(f"{python}: Python {env.version}, kit {env.sdk or 'not installed'}")
    if env.usable:
        print("It can run nodes.")
        return EXIT_OK
    command = " ".join(
        f'"{c}"' if " " in c else c for c in environments.sdk_install_command(python)
    )
    print("It cannot run nodes yet. To install the kit in it, run:")
    print(f"  {command}")
    return EXIT_FAILED


def set_default(python: str | None) -> int:
    """``trifola env default``."""
    if python is not None:
        env = environments.probe(python)
        if not env.usable:
            print(
                f"{python} has no compatible kit; see 'trifola env check {python}'.",
                file=sys.stderr,
            )
            return EXIT_FAILED
    path = environments.set_default_environment(python)
    print(f"Default environment {'set to ' + python if python else 'cleared'} ({path})")
    return EXIT_OK
