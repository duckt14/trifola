# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Running a patch from the interface, without ever blocking it.

Planning (which hashes the source files) and running happen on a thread of
their own; the engine's events come back to the interface as Qt signals.
The engine is the same one ``trifola run`` uses: same plan, same cache, same
logs, same reports in ``results/``.
"""

from __future__ import annotations

import threading
import traceback
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from trifola.engine import editing, environments
from trifola.engine.patch import Patch
from trifola.engine.plan import Plan, PlanError
from trifola.engine.registry import Registry
from trifola.engine.reports import export_reports
from trifola.engine.runner import Engine, NodeEvent, RunResult, State


class RunController(QObject):
    """Plans and runs the patches of one project."""

    planned = Signal(object, object)  # the Plan (or None), the problems (list[str])
    states = Signal(object)  # dict[str, State] before running: cached or stale
    node_event = Signal(object)  # a NodeEvent
    started = Signal(object)  # the Plan being run
    finished = Signal(object, object)  # the RunResult, the reports exported
    failed = Signal(str, str)  # message, traceback
    busy_changed = Signal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.project: Path | None = None
        self.project_environment: str | None = None
        self.cancel = threading.Event()
        self.worker: threading.Thread | None = None
        self.last_plan: Plan | None = None
        self.last_result: RunResult | None = None
        self.last_proposals: list[Any] = []
        """What the last run newly proposed for the motif catalogue."""
        self.remembered: dict[str, tuple[str, int]] = {}
        """For each cached node of the last plan: its headline and warnings."""
        self.workers: int | None = None
        self._probe_serial = 0
        self.closed = False
        self.probes: list[threading.Thread] = []
        self._running = False
        # the end of a run reaches this thread after the run's last events and
        # its outcome, in order: busy holds until then, not only while the
        # worker thread lives
        self.busy_changed.connect(self._set_running)

    def _emit(self, signal: Any, *values: Any) -> None:
        """Emit from a worker thread, unless the window is gone."""
        if self.closed:
            return
        try:
            signal.emit(*values)
        except RuntimeError:  # the object was deleted while the thread ran
            self.closed = True

    def close(self) -> None:
        """Before the window goes: stop the run, wait for every thread."""
        self.cancel.set()
        for thread in [*self.probes, self.worker]:
            if thread is not None:
                thread.join(30)
        self.closed = True

    @property
    def busy(self) -> bool:
        """Whether a run is under way, as the window sees it.

        True from the start of a run until its end has been delivered, after
        its last event and its outcome: a slot that a late event reaches still
        sees the run under way.
        """
        return self._running

    def _set_running(self, running: bool) -> None:
        self._running = running

    def set_project(self, project: Path | None, environment: str | None = None) -> None:
        """Run in another project."""
        self.project = project
        self.project_environment = environment
        self.last_plan = None
        self.last_result = None
        self.remembered = {}

    def engine(self, registry: Registry) -> Engine:
        """The engine of the open project."""
        assert self.project is not None
        return Engine(
            self.project,
            registry,
            self.workers,
            self.project_environment,
            environments.default_environment(),
        )

    # ------------------------------------------------------------ probe --

    def probe(self, patch: Patch, registry: Registry) -> None:
        """Plan in the background: problems, fingerprints, cached or stale."""
        if self.project is None:
            return
        self._probe_serial += 1
        serial = self._probe_serial
        engine = self.engine(registry)

        def work() -> None:
            try:
                plan = engine.plan(patch)
            except PlanError as problem:
                if serial == self._probe_serial:
                    self._emit(self.planned, None, list(problem.problems))
                return
            except Exception as problem:  # a plan must never take the window down
                if serial == self._probe_serial:
                    self._emit(self.planned, None, [str(problem)])
                return
            if serial != self._probe_serial or self.busy:
                return
            self.last_plan = plan
            self.remembered = engine.remembered(plan)
            self._emit(self.planned, plan, [])
            self._emit(self.states, engine.states(plan))

        self.probes = [t for t in self.probes if t.is_alive()]
        thread = threading.Thread(target=work, daemon=True, name="trifola-plan")
        self.probes.append(thread)
        thread.start()

    # -------------------------------------------------------------- run --

    def run(
        self,
        patch: Patch,
        registry: Registry,
        target: str | None = None,
        force: bool = False,
    ) -> bool:
        """Run the patch (or what ``target`` needs); ``False`` if one is running."""
        if self.project is None or self.busy:
            return False
        self._probe_serial += 1  # a plan still on its way is now out of date
        part = editing.up_to(patch, target) if target else patch
        engine = self.engine(registry)
        project = self.project
        self.cancel = threading.Event()
        cancel = self.cancel

        def whole(plan: Plan) -> Plan:
            if not target:
                return plan
            try:
                return engine.plan(patch)
            except Exception:  # another branch cannot run yet: the part will do
                return plan

        def work() -> None:
            try:
                plan = engine.plan(part)
            except PlanError as problem:
                self._emit(self.failed, "\n".join(problem.problems), "")
                self._done()
                return
            except Exception as problem:
                self._emit(self.failed, str(problem), traceback.format_exc())
                self._done()
                return
            # Run to here runs a part, but the patch is still the whole: the
            # nodes outside the part keep their results (and their viewers
            # do not fade), judged by the plan of the whole patch
            self.last_plan = whole(plan)
            self._emit(self.started, plan)
            try:
                result = engine.run(
                    plan,
                    lambda event: self._emit(self.node_event, event),
                    force,
                    cancel,
                )
                self.last_proposals = []
                reports = export_reports(result, project)
                from trifola.engine import catalogue_proposals

                self.last_proposals = catalogue_proposals.collect(result, project)
            except Exception as problem:
                self._emit(self.failed, str(problem), traceback.format_exc())
                self._done()
                return
            self.last_result = result
            # a plan made while the run went on would show its stored results
            # as Cached over the run's own outcome: it is out of date now
            self._probe_serial += 1
            self._emit(self.finished, result, reports)
            self._done()

        self.worker = threading.Thread(target=work, daemon=True, name="trifola-run")
        self.busy_changed.emit(True)
        self.worker.start()
        return True

    def _done(self) -> None:
        self._emit(self.busy_changed, False)

    def stop(self) -> None:
        """Ask the running nodes to end; the engine waits, then stops them."""
        self.cancel.set()

    def wait(self, seconds: float = 60.0) -> bool:
        """Wait for the run's thread to end (for closing the window)."""
        if self.worker is not None:
            self.worker.join(seconds)
        return self.worker is None or not self.worker.is_alive()

    # ---------------------------------------------------------- results --

    def output_folder(self, key: str) -> Path | None:
        """Where the latest result of a node is, if it has one."""
        result = self.last_result
        if result is not None and key in result.outcomes:
            folder = result.outcomes[key].folder
            if folder is not None and (folder / "outputs.json").is_file():
                return folder
        plan = self.last_plan
        if plan is not None and key in plan.nodes and self.project is not None:
            from trifola.engine.results import ResultCache

            cache = ResultCache(self.project / "cache")
            fingerprint = plan.nodes[key].fingerprint
            if cache.has(fingerprint):
                return cache.folder(fingerprint)
        return None

    def fresh_folder(self, key: str) -> Path | None:
        """The result of a node for the patch as it is now, if it is cached."""
        plan = self.last_plan
        if plan is None or key not in plan.nodes or self.project is None:
            return None
        from trifola.engine.results import ResultCache

        cache = ResultCache(self.project / "cache")
        fingerprint = plan.nodes[key].fingerprint
        return cache.folder(fingerprint) if cache.has(fingerprint) else None

    def outcome(self, key: str) -> Any:
        """The latest outcome of a node, if it ran."""
        result = self.last_result
        return result.outcomes.get(key) if result is not None else None


__all__ = ["NodeEvent", "RunController", "State"]
