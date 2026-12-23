# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Worker processes and the channel to them (design, section 7).

The pool starts workers on demand, with the Python of the environment each
node needs, up to a fixed number at the same time. Workers connect back to a
socket on the loopback interface and prove who they are with a token; from
then on each one speaks JSON lines, read by a thread of its own that turns
every line, and the end of the connection, into an event on one queue. The
engine consumes that queue: it never blocks on a single worker.

A worker that dies, whatever the reason, ends its connection; the event that
follows says so, with the exit code, and the engine fails only the job that
worker was running.
"""

from __future__ import annotations

import contextlib
import json
import os
import queue
import secrets
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

from trifola_sdk.worker import PROTOCOL

STARTUP_TIMEOUT_S = 60.0


class WorkerStartError(RuntimeError):
    """A worker that could not be started in an environment."""


@dataclass(eq=False)
class Worker:
    """One worker process."""

    name: str
    python: str
    process: subprocess.Popen[bytes]
    connection: socket.socket
    writer: TextIO
    log_path: Path
    job: str | None = None
    hello: dict[str, Any] = field(default_factory=dict)
    alive: bool = True
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def send(self, message: dict[str, Any]) -> None:
        """Send one message; a dead worker is ignored."""
        with self._lock:
            try:
                self.writer.write(json.dumps(message) + "\n")
                self.writer.flush()
            except (OSError, ValueError):
                self.alive = False


@dataclass(frozen=True)
class WorkerEvent:
    """A message from a worker, or ``None`` when its connection ended."""

    worker: Worker
    message: dict[str, Any] | None


class WorkerPool:
    """Up to ``size`` workers, started on demand, per Python interpreter."""

    def __init__(self, size: int, log_folder: Path) -> None:
        self.size = max(1, size)
        self.log_folder = log_folder
        self.events: queue.Queue[WorkerEvent] = queue.Queue()
        self.workers: list[Worker] = []
        self._token = secrets.token_hex(16)
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(16)
        self._counter = 0

    @property
    def port(self) -> int:
        """The port workers connect to."""
        return int(self._server.getsockname()[1])

    def idle(self, python: str) -> Worker | None:
        """An idle worker for ``python``, started if there is room; else ``None``.

        Raises:
            WorkerStartError: If a worker had to be started and could not be.
        """
        for worker in self.workers:
            if worker.alive and worker.job is None and worker.python == python:
                return worker
        if sum(1 for w in self.workers if w.alive) >= self.size:
            spare = next((w for w in self.workers if w.alive and w.job is None), None)
            if spare is None:
                return None
            self.retire(spare)  # make room for an environment that has none
        return self._spawn(python)

    def busy(self) -> int:
        """How many workers are running a job."""
        return sum(1 for w in self.workers if w.alive and w.job is not None)

    def _spawn(self, python: str) -> Worker:
        self._counter += 1
        name = f"w{self._counter}"
        self.log_folder.mkdir(parents=True, exist_ok=True)
        log_path = self.log_folder / f"worker-{name}.log"
        log = log_path.open("wb")
        environment = {**os.environ, "PYTHONUNBUFFERED": "1", "MPLBACKEND": "Agg"}
        try:
            process = subprocess.Popen(
                [
                    python,
                    "-m",
                    "trifola_sdk.worker",
                    "--port",
                    str(self.port),
                    "--token",
                    self._token,
                    "--name",
                    name,
                ],
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=environment,
            )
        except OSError as problem:
            log.close()
            raise WorkerStartError(f"cannot start {python}: {problem}") from None
        log.close()
        connection, hello, reader = self._accept(process, name, log_path, python)
        worker = Worker(
            name,
            python,
            process,
            connection,
            connection.makefile("w", encoding="utf-8"),
            log_path,
            hello=hello,
        )
        self.workers.append(worker)
        threading.Thread(
            target=self._listen, args=(worker, reader), daemon=True
        ).start()
        return worker

    def _accept(
        self, process: subprocess.Popen[bytes], name: str, log_path: Path, python: str
    ) -> tuple[socket.socket, dict[str, Any], TextIO]:
        deadline = time.monotonic() + STARTUP_TIMEOUT_S
        self._server.settimeout(0.2)
        while time.monotonic() < deadline:
            if process.poll() is not None:
                tail = log_path.read_text(errors="replace")[-2000:]
                raise WorkerStartError(
                    f"the worker in {python} stopped before starting (exit code "
                    f"{process.returncode}). Is trifola-sdk installed there?\n{tail}"
                )
            try:
                connection, _ = self._server.accept()
            except TimeoutError:
                continue
            connection.settimeout(STARTUP_TIMEOUT_S)
            reader = connection.makefile("r", encoding="utf-8")
            try:
                hello = json.loads(reader.readline() or "{}")
            except (OSError, json.JSONDecodeError):
                reader.close()
                connection.close()
                continue
            if hello.get("token") != self._token or hello.get("name") != name:
                reader.close()
                connection.close()
                continue
            if hello.get("protocol") != PROTOCOL:
                reader.close()
                connection.close()
                process.kill()
                raise WorkerStartError(
                    f"the kit in {python} speaks protocol {hello.get('protocol')}, "
                    f"this engine {PROTOCOL}: install the same trifola-sdk version"
                )
            connection.settimeout(None)
            return connection, hello, reader
        process.kill()
        raise WorkerStartError(f"the worker in {python} did not connect in time")

    def _listen(self, worker: Worker, reader: TextIO) -> None:
        try:
            for line in reader:
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                self.events.put(WorkerEvent(worker, message))
        except (OSError, ValueError):
            pass
        finally:
            reader.close()
        worker.alive = False
        try:
            worker.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            worker.process.kill()
        self.events.put(WorkerEvent(worker, None))

    def retire(self, worker: Worker) -> None:
        """Ask one worker to stop."""
        worker.send({"type": "stop"})
        worker.alive = False

    def kill(self, worker: Worker) -> None:
        """Stop one worker at once."""
        worker.alive = False
        if worker.process.poll() is None:
            worker.process.kill()

    def close(self) -> None:
        """Stop every worker and the socket."""
        for worker in self.workers:
            worker.send({"type": "stop"})
        deadline = time.monotonic() + 5
        for worker in self.workers:
            remaining = max(0.1, deadline - time.monotonic())
            try:
                worker.process.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                worker.process.kill()
            for closable in (worker.writer, worker.connection):
                with contextlib.suppress(OSError):
                    closable.close()
        self._server.close()
