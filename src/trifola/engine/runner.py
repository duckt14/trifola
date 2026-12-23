# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Running a plan (design, section 7).

1. Every node's fingerprint is known from the plan; those already in the
   cache are taken from it (*Cached*).
2. Nodes whose inputs are ready go to idle workers, several at once when they
   are independent.
3. Each worker reads its inputs from the result folders and writes its
   outputs into a staging folder; the engine renames it into the cache only
   when the node has finished.
4. Workers report progress, log lines, warnings and the end over the socket.
5. At each end the engine records the outcome and unblocks the nodes
   downstream. A failure stops only the nodes that depend on it (*Blocked*);
   the other branches go on.

Every run leaves a record in the project's ``logs/``: what ran, for how long,
with what outcome.
"""

from __future__ import annotations

import json
import os
import platform
import queue
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from trifola.core import fingerprint as fingerprints
from trifola.engine import environments
from trifola.engine.patch import Patch
from trifola.engine.plan import Plan, build_plan
from trifola.engine.registry import Registry
from trifola.engine.results import ResultCache
from trifola.engine.workers import Worker, WorkerPool, WorkerStartError
from trifola_sdk.values import decode

CANCEL_GRACE_S = 10.0
"""How long a node may take to stop after a cancellation before its worker is killed."""


class State(StrEnum):
    """What a node shows (design, section 7)."""

    IDLE = "Idle"
    STALE = "Stale"
    QUEUED = "Queued"
    RUNNING = "Running"
    CACHED = "Cached"
    DONE = "Done"
    WARNING = "Warning"
    FAILED = "Failed"
    BLOCKED = "Blocked"
    CANCELLED = "Cancelled"


FINISHED_OK = frozenset({State.CACHED, State.DONE, State.WARNING})
FINISHED_BAD = frozenset({State.FAILED, State.BLOCKED, State.CANCELLED})


@dataclass
class NodeOutcome:
    """What happened to one node in one run."""

    key: str
    node_id: str
    version: str
    fingerprint: str
    state: State = State.QUEUED
    folder: Path | None = None
    seconds: float = 0.0
    warnings: list[tuple[str, str]] = field(default_factory=list)
    error: str = ""
    """What happened, in a plain sentence, when the node did not finish."""
    why: str = ""
    """Why it stopped the node (may be empty)."""
    fix: str = ""
    """What the person can do about it (may be empty)."""
    fault: bool = False
    """A fault of the node's own code, not of the data or the settings."""
    traceback: str = ""
    log: list[str] = field(default_factory=list)
    python: str = ""
    note: str = ""
    headline: str = ""
    """The node's result in one line (its verdict's outcome, or its own)."""


@dataclass(frozen=True)
class NodeEvent:
    """A change worth showing: a state, some progress, a log line."""

    key: str
    state: State
    fraction: float | None = None
    phase: str = ""
    text: str = ""


@dataclass
class RunResult:
    """The outcome of a run."""

    plan: Plan
    outcomes: dict[str, NodeOutcome]
    started: datetime
    finished: datetime
    log_path: Path | None = None

    @property
    def ok(self) -> bool:
        """Whether every node finished with a result."""
        return all(o.state in FINISHED_OK for o in self.outcomes.values())

    @property
    def cancelled(self) -> bool:
        """Whether the run was stopped by the user."""
        return any(o.state is State.CANCELLED for o in self.outcomes.values())

    def output(self, key: str, pin: str) -> Any:
        """The value a node produced on an output pin."""
        outcome = self.outcomes[key]
        if outcome.folder is None:
            raise LookupError(f"node '{key}' has no result")
        descriptors = json.loads((outcome.folder / "outputs.json").read_text("utf-8"))
        if pin not in descriptors:
            raise LookupError(f"node '{key}' produced no '{pin}'")
        return decode(descriptors[pin], outcome.folder)


def default_workers() -> int:
    """High-performance cores minus one; on an M1, three."""
    count = os.cpu_count() or 2
    if platform.system() == "Darwin":
        try:
            done = subprocess.run(
                ["sysctl", "-n", "hw.perflevel0.physicalcpu"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            count = int(done.stdout.strip()) or count
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    return max(1, count - 1)


class Engine:
    """Runs patches of one project.

    Args:
        project: The project folder; parameters' relative paths, the cache and
            the logs live there.
        registry: Where nodes are found.
        workers: How many nodes may run at the same time.
        project_environment: The project's interpreter, if it sets one.
        default_environment: The user's general default, if any.
    """

    def __init__(
        self,
        project: Path,
        registry: Registry,
        workers: int | None = None,
        project_environment: str | None = None,
        default_environment: str | None = None,
    ) -> None:
        self.project = project
        self.registry = registry
        self.workers = workers or default_workers()
        self.project_environment = project_environment
        self.default_environment = default_environment
        self.cache = ResultCache(project / "cache")

    def plan(self, patch: Patch, review_versions: dict[str, int] | None = None) -> Plan:
        """Check a patch and compute its fingerprints."""
        return build_plan(patch, self.registry, self.project, review_versions)

    def states(self, plan: Plan) -> dict[str, State]:
        """What each node would show before running: cached or stale."""
        return {
            k: State.CACHED if self.cache.has(n.fingerprint) else State.STALE
            for k, n in plan.nodes.items()
        }

    def remembered(self, plan: Plan) -> dict[str, tuple[str, int]]:
        """What each cached node said when it ran: its headline, its warnings.

        So a node whose result comes from the cache shows that result too,
        not only the word "Cached", when the patch is opened again.
        """
        found: dict[str, tuple[str, int]] = {}
        for key, node in plan.nodes.items():
            if self.cache.has(node.fingerprint):
                record = self.cache.run_record(node.fingerprint)
                found[key] = (
                    str(record.get("headline", "")),
                    len(record.get("warnings", [])),
                )
        return found

    def run(
        self,
        target: Patch | Plan,
        on_event: Callable[[NodeEvent], None] | None = None,
        force: bool = False,
        cancel: threading.Event | None = None,
    ) -> RunResult:
        """Run a patch (or a plan already made) to the end, or until cancelled."""
        plan = target if isinstance(target, Plan) else self.plan(target)
        return _Run(
            self,
            plan,
            on_event or (lambda event: None),
            force,
            cancel or threading.Event(),
        ).execute()


class _Run:
    """The state of one run; used once."""

    def __init__(
        self,
        engine: Engine,
        plan: Plan,
        on_event: Callable[[NodeEvent], None],
        force: bool,
        cancel: threading.Event,
    ) -> None:
        self.engine = engine
        self.plan = plan
        self.emit = on_event
        self.force = force
        self.cancel = cancel
        self.cache = engine.cache
        self.outcomes: dict[str, NodeOutcome] = {}
        self.pending: list[str] = []
        self.running: dict[str, tuple[Worker, Path, Path, float]] = {}
        self.cancel_sent_at: float | None = None

    def set_state(self, key: str, state: State, text: str = "") -> None:
        self.outcomes[key].state = state
        self.emit(NodeEvent(key, state, text=text))

    def execute(self) -> RunResult:
        started = datetime.now(UTC)
        for key in self.plan.order:
            node = self.plan.nodes[key]
            outcome = NodeOutcome(
                key,
                node.declaration.id,
                node.declaration.version,
                node.fingerprint,
                note=node.note,
            )
            self.outcomes[key] = outcome
            if not self.force and self.cache.has(node.fingerprint):
                outcome.folder = self.cache.folder(node.fingerprint)
                record = self.cache.run_record(node.fingerprint)
                outcome.seconds = float(record.get("seconds", 0.0))
                outcome.warnings = [tuple(w) for w in record.get("warnings", [])]
                outcome.headline = str(record.get("headline", ""))
                self.set_state(key, State.CACHED)
            else:
                self.pending.append(key)
                self.set_state(key, State.QUEUED)
        pool = WorkerPool(self.engine.workers, self.engine.project / "cache" / "work")
        try:
            while self.pending or self.running:
                self._handle_cancel(pool)
                self._dispatch(pool)
                if not self.running:
                    if self.pending and not self._any_ready():
                        break  # everything left is blocked or cancelled
                    continue
                try:
                    event = pool.events.get(timeout=0.2)
                except queue.Empty:
                    continue
                self._handle(pool, event.worker, event.message)
        finally:
            pool.close()
        result = RunResult(self.plan, self.outcomes, started, datetime.now(UTC))
        result.log_path = self._write_log(result)
        return result

    # ----------------------------------------------------------- dispatch --

    def _upstream_states(self, key: str) -> set[State]:
        return {self.outcomes[u].state for u in self.plan.nodes[key].upstream}

    def _tolerated(self, key: str, upstream: str) -> bool:
        """Whether every link from ``upstream`` enters ``key`` by a tolerant input."""
        node = self.plan.nodes[key]
        for name, sources in node.inputs.items():
            pin = node.declaration.inputs[name]
            if any(s.node == upstream for s in sources) and not pin.tolerant:
                return False
        return True

    def _readiness(self, key: str) -> str:
        """``"ready"``, ``"wait"`` or ``"blocked"``.

        A failed source blocks a node, unless all its links reach the node
        through tolerant inputs: then the node runs, once every source has
        finished, with what arrived.
        """
        upstream = self.plan.nodes[key].upstream
        failed = [u for u in upstream if self.outcomes[u].state in FINISHED_BAD]
        if any(not self._tolerated(key, u) for u in failed):
            return "blocked"
        finished = all(
            self.outcomes[u].state in FINISHED_OK | FINISHED_BAD for u in upstream
        )
        return "ready" if finished else "wait"

    def _any_ready(self) -> bool:
        return any(self._readiness(k) != "wait" for k in self.pending)

    def _dispatch(self, pool: WorkerPool) -> None:
        for key in list(self.pending):
            readiness = self._readiness(key)
            if readiness == "blocked":
                self.pending.remove(key)
                failed = sorted(
                    u
                    for u in self.plan.nodes[key].upstream
                    if self.outcomes[u].state in FINISHED_BAD
                    and not self._tolerated(key, u)
                )
                outcome = self.outcomes[key]
                outcome.error = f"Not run, because {', '.join(failed)} did not finish."
                outcome.why = (
                    "This node needs the result of "
                    + ("those nodes" if len(failed) > 1 else "that node")
                    + ", and there is none."
                )
                outcome.fix = (
                    "Select "
                    + ("them" if len(failed) > 1 else "it")
                    + " to see what went wrong; once it runs, this one runs too."
                )
                self.set_state(key, State.BLOCKED, outcome.error)
                continue
            if readiness == "wait" or self.cancel.is_set():
                continue
            node = self.plan.nodes[key]
            python = environments.choose(
                node.environment,
                self.engine.project_environment,
                self.engine.default_environment,
            )
            try:
                worker = pool.idle(python)
            except WorkerStartError as problem:
                self.pending.remove(key)
                outcome = self.outcomes[key]
                outcome.error = "The Python environment for the nodes did not start."
                outcome.why = str(problem)
                outcome.fix = (
                    "Check the environment chosen in the settings (Python "
                    "environments), or choose another one."
                )
                self.set_state(key, State.FAILED, outcome.error)
                continue
            if worker is None:
                return
            try:
                job = self._job(key)
            except (LookupError, ValueError, OSError) as problem:
                self.pending.remove(key)
                self.outcomes[key].error = str(problem)
                self.set_state(key, State.FAILED, str(problem))
                continue
            outcome = self.outcomes[key]
            if job["missing"]:
                # a result made without some inputs is not the planned one:
                # it is kept under its own fingerprint, so the next run that
                # has them all does not take it from the cache
                gone = sorted(f"{m['node']}.{m['pin']}" for m in job["missing"])
                outcome.fingerprint = fingerprints.combine(
                    [node.fingerprint, "missing", *gone]
                )
                outcome.warnings.append(
                    (
                        "inputs.missing",
                        "ran without: " + ", ".join(gone),
                    )
                )
            staging, work = self.cache.staging(outcome.fingerprint)
            job.update(workdir=str(work), outdir=str(staging))
            worker.job = key
            worker.send(job)
            self.pending.remove(key)
            self.running[key] = (worker, staging, work, time.monotonic())
            self.outcomes[key].python = python
            self.set_state(key, State.RUNNING)

    def _params(self, node: Any) -> dict[str, Any]:
        """The node's parameters, with its sessions and catalogues made ready."""
        params = dict(node.params)
        if node.catalogues:
            from trifola.engine import catalogue_input

            for name, (choice, token) in node.catalogues.items():
                folder = (self.engine.project / "cache" / "catalogues") / token.split(
                    ":"
                )[-1]
                params[name] = catalogue_input.prepare(
                    choice, catalogue_input.chosen(choice), folder
                )
        if not node.sessions:
            return params
        from trifola.core.project import Project
        from trifola.engine.sessions import prepare

        project = Project.open(self.engine.project)
        for name, (session, token) in node.sessions.items():
            folder = self.engine.project / "cache" / "sessions" / token
            prepare(project, session, folder)
            params[name] = {"name": session, "folder": str(folder)}
        return params

    def _job(self, key: str) -> dict[str, Any]:
        node = self.plan.nodes[key]
        inputs: dict[str, Any] = {}
        missing: list[dict[str, str]] = []
        for name, pin in node.declaration.inputs.items():
            stored: list[dict[str, Any]] = []
            for source in node.inputs.get(name, []):
                upstream = self.outcomes[source.node]
                if pin.tolerant and upstream.state in FINISHED_BAD:
                    missing.append(
                        {
                            "node": source.node,
                            "pin": source.pin,
                            "input": name,
                            # a report says what it misses: what happened
                            # and why (for a fault, what the node said)
                            "error": " ".join(
                                p for p in (upstream.error, upstream.why) if p
                            )
                            or upstream.state.value,
                        }
                    )
                    continue
                folder = upstream.folder
                assert folder is not None
                descriptors = json.loads((folder / "outputs.json").read_text("utf-8"))
                if source.pin not in descriptors:
                    if pin.optional or pin.multiple:
                        continue
                    raise LookupError(
                        f"'{source.node}' produced no '{source.pin}', "
                        f"needed by input '{name}'"
                    )
                stored.append(
                    {"folder": str(folder), "descriptor": descriptors[source.pin]}
                )
            if pin.multiple:
                inputs[name] = stored
            else:
                inputs[name] = stored[0] if stored else None
        return {
            "type": "job",
            "job": key,
            "node": str(node.declaration.path),
            "inputs": inputs,
            "params": self._params(node),
            "overrides": node.overrides,
            "missing": missing,
            "seed": node.seed,
            "requires": list(node.declaration.requires),
            "outputs": {
                n: {"type": p.type, "optional": p.optional}
                for n, p in node.declaration.outputs.items()
            },
        }

    # -------------------------------------------------------------- events --

    def _handle(
        self, pool: WorkerPool, worker: Worker, message: dict[str, Any] | None
    ) -> None:
        key = worker.job
        if key is None or key not in self.running:
            return
        outcome = self.outcomes[key]
        if message is None:
            code = worker.process.returncode
            outcome.why = (
                "The process that runs the nodes ended in the middle of the work: "
                "it may have run out of memory, or a library it uses crashed."
            )
            outcome.fix = (
                "Run it again; if it stops again, try a shorter stretch of the "
                f"recording, and look at what the process wrote in {worker.log_path}."
            )
            outcome.fault = True
            self._finish(
                pool,
                key,
                State.FAILED,
                error=f"The node's process stopped unexpectedly (exit code {code}).",
            )
            return
        kind = message.get("type")
        if kind == "progress":
            self.emit(
                NodeEvent(
                    key,
                    State.RUNNING,
                    float(message.get("fraction", 0)),
                    str(message.get("phase", "")),
                )
            )
        elif kind == "log":
            line = f"[{message.get('level', 'info')}] {message.get('text', '')}"
            outcome.log.append(line)
            self.emit(NodeEvent(key, State.RUNNING, text=line))
        elif kind == "warn":
            outcome.warnings.append(
                (str(message.get("code")), str(message.get("text")))
            )
        elif kind == "done":
            outcome.headline = str(message.get("headline", ""))
            state = State.WARNING if outcome.warnings else State.DONE
            self._finish(pool, key, state)
        elif kind == "cancelled":
            self._finish(pool, key, State.CANCELLED)
        elif kind == "error":
            outcome.why = str(message.get("why", ""))
            outcome.fix = str(message.get("fix", ""))
            outcome.fault = bool(message.get("fault", False))
            self._finish(
                pool,
                key,
                State.FAILED,
                error=str(message.get("what") or message.get("message", "")),
                trace=str(message.get("traceback", "")),
            )

    def _finish(
        self, pool: WorkerPool, key: str, state: State, error: str = "", trace: str = ""
    ) -> None:
        worker, staging, work, began = self.running.pop(key)
        worker.job = None
        outcome = self.outcomes[key]
        outcome.seconds = time.monotonic() - began
        outcome.error, outcome.traceback = error, trace
        node = self.plan.nodes[key]
        if state in (State.DONE, State.WARNING):
            outcome.folder = self.cache.commit(
                outcome.fingerprint,
                staging,
                {
                    "node": node.declaration.id,
                    "version": node.declaration.version,
                    "fingerprint": outcome.fingerprint,
                    "seconds": outcome.seconds,
                    "warnings": outcome.warnings,
                    "headline": outcome.headline,
                    "log": outcome.log[-200:],
                    "python": outcome.python,
                    "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
                },
            )
            ResultCache.discard(work)
        else:
            ResultCache.discard(staging)  # keep the work folder: it helps debugging
            if state is State.FAILED and not worker.alive:
                pool.kill(worker)
        self.set_state(key, state, error)

    def _handle_cancel(self, pool: WorkerPool) -> None:
        if not self.cancel.is_set():
            return
        for key in list(self.pending):
            self.pending.remove(key)
            self.set_state(key, State.CANCELLED)
        if self.cancel_sent_at is None:
            self.cancel_sent_at = time.monotonic()
            for key, (worker, *_rest) in self.running.items():
                worker.send({"type": "cancel", "job": key})
        elif time.monotonic() - self.cancel_sent_at > CANCEL_GRACE_S:
            for key in list(self.running):
                worker = self.running[key][0]
                pool.kill(worker)
                self._finish(
                    pool,
                    key,
                    State.CANCELLED,
                    error="stopped: the node did not end in time",
                )

    # ----------------------------------------------------------------- log --

    def _write_log(self, result: RunResult) -> Path | None:
        folder = self.engine.project / "logs"
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None
        stamp = result.started.astimezone().strftime("%Y-%m-%d_%H%M%S")
        name = "".join(
            c if c.isalnum() or c in "-_" else "_" for c in self.plan.patch.name
        )
        path = folder / f"run_{stamp}_{name or 'patch'}.json"
        count = 2
        while path.exists():  # two runs in the same second keep both records
            path = folder / f"run_{stamp}_{name or 'patch'}_{count}.json"
            count += 1
        record = {
            "patch": self.plan.patch.name,
            "started": result.started.isoformat(timespec="seconds"),
            "finished": result.finished.isoformat(timespec="seconds"),
            "ok": result.ok,
            "notes": self.plan.notes,
            "nodes": [
                {
                    "key": o.key,
                    "node": o.node_id,
                    "version": o.version,
                    "state": o.state.value,
                    "fingerprint": o.fingerprint,
                    "seconds": round(o.seconds, 3),
                    "python": o.python,
                    "warnings": o.warnings,
                    "error": o.error,
                    "why": o.why,
                    "fix": o.fix,
                    "fault": o.fault,
                    "headline": o.headline,
                    "traceback": o.traceback,
                    "log": o.log,
                    "note": o.note,
                }
                for o in result.outcomes.values()
            ],
        }
        path.write_text(
            json.dumps(record, indent=1, ensure_ascii=False), encoding="utf-8"
        )
        return path
