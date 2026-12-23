# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Work that must not freeze the interface (design, section 10).

The interface never computes: reading a session, importing it, hashing its
files, loading a cache table all run on a pool of threads, and come back to
the interface as signals. No click may block the window for more than
100 milliseconds.
"""

from __future__ import annotations

import contextlib
import traceback
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QCoreApplication, QObject, QRunnable, QThreadPool, Signal


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str, str)


class _Job(QRunnable):
    def __init__(self, function: Callable[[], Any], signals: _Signals) -> None:
        super().__init__()
        self.function = function
        self.signals = signals
        self.setAutoDelete(True)

    def run(self) -> None:
        try:
            result = self.function()
        except Exception as problem:
            outcome: tuple[Any, ...] = (
                self.signals.failed,
                str(problem) or type(problem).__name__,
                traceback.format_exc(),
            )
        else:
            outcome = (self.signals.done, result)
        # the window may have closed while the task ran: then nobody is waiting
        with contextlib.suppress(RuntimeError):
            outcome[0].emit(*outcome[1:])


class Tasks(QObject):
    """Runs functions in the background and calls back on the interface thread."""

    started = Signal(str)
    finished = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pool = QThreadPool.globalInstance()
        self._alive: set[_Signals] = set()

    @property
    def busy(self) -> int:
        """How many tasks are running."""
        return len(self._alive)

    def run(
        self,
        label: str,
        function: Callable[[], Any],
        done: Callable[[Any], None] | None = None,
        failed: Callable[[str, str], None] | None = None,
    ) -> None:
        """Run ``function`` in the background.

        Args:
            label: What is being done, for the status bar.
            function: Called on a worker thread; it must not touch widgets.
            done: Called on the interface thread with the result.
            failed: Called on the interface thread with a message and the
                traceback, if ``function`` raised.
        """
        signals = _Signals(self)  # deleted with Tasks, and its pending deliveries too
        self._alive.add(signals)

        def finish() -> None:
            self._alive.discard(signals)
            signals.deleteLater()
            self.finished.emit(label)

        if done is not None:
            signals.done.connect(done)
        if failed is not None:
            signals.failed.connect(failed)
        signals.done.connect(lambda _result: finish())
        signals.failed.connect(lambda _message, _trace: finish())
        self.started.emit(label)
        self.pool.start(_Job(function, signals))

    def wait(self, milliseconds: int = 30000) -> bool:
        """Wait for every task (for tests and for closing the window).

        The results still on their way to the interface are delivered too.
        """
        done = self.pool.waitForDone(milliseconds)
        QCoreApplication.processEvents()
        return done
