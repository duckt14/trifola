# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The worker process: runs nodes for the engine (design, section 7).

The engine starts workers with the Python of the chosen environment::

    python -m trifola_sdk.worker --port 50123 --token <secret> --name w1

The worker connects back to the engine over a local socket and speaks JSON
lines: the engine sends jobs (and cancellations), the worker answers with
progress, log lines, warnings and, at the end, ``done``, ``cancelled`` or
``error``. Data never travels on the socket: inputs are read from, and
outputs written to, the folders named in the job.

One job at a time per worker. A reader thread keeps listening while a node
runs, so a cancellation arrives even in the middle of a long computation.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import platform
import queue
import socket
import sys
import threading
import traceback
from pathlib import Path
from typing import Any

from packaging.requirements import InvalidRequirement, Requirement

from trifola_sdk._version import __version__
from trifola_sdk.context import Cancelled, Context
from trifola_sdk.loader import load_node
from trifola_sdk.values import decode, encode

PROTOCOL = 1
"""Version of the line protocol; the engine refuses a worker that differs."""


def missing_requirements(requires: list[str]) -> list[str]:
    """The requirements of a node not satisfied in this environment."""
    missing: list[str] = []
    for text in requires:
        try:
            requirement = Requirement(text)
        except InvalidRequirement:
            missing.append(f"{text} (not a valid requirement)")
            continue
        try:
            installed = importlib.metadata.version(requirement.name)
        except importlib.metadata.PackageNotFoundError:
            missing.append(text)
            continue
        if requirement.specifier and not requirement.specifier.contains(
            installed, prereleases=True
        ):
            missing.append(f"{text} (installed {installed})")
    return missing


def install_hint(missing: list[str]) -> str:
    """The command that installs missing requirements in this environment."""
    names = " ".join(f'"{m.split(" (")[0]}"' for m in missing)
    return f"{sys.executable} -m pip install {names}"


def headline_of(result: Any) -> str:
    """The outcome of the first verdict a node returned, as its headline."""
    from trifola_sdk.values import Verdict

    if isinstance(result, dict):
        for value in result.values():
            if isinstance(value, Verdict) and value.outcome:
                return str(value.outcome)
    return ""


def with_meaning(result: dict[str, Any], headline: str) -> dict[str, Any]:
    """The outputs, each verdict with what it means said for a person.

    The node's headline says its outcome in a sentence ("The pulses of
    specimen last differently from those of electrodes"); it becomes the
    ``meaning`` of the verdicts it returns, and of the verdicts in its
    report sections, where the short answer ("different") stays beside it.
    """
    from dataclasses import replace

    from trifola_sdk.values import ReportSection, Verdict

    if not headline:
        return result
    meant: dict[str, Any] = {}
    for pin, value in result.items():
        if isinstance(value, Verdict) and not value.meaning:
            value = replace(value, meaning=headline)
        elif isinstance(value, ReportSection) and value.meta.get("verdict"):
            verdict = dict(value.meta["verdict"])
            if not verdict.get("meaning"):
                short = f"{verdict.get('question', '')}: {verdict.get('outcome', '')}."
                verdict["meaning"] = headline
                value = replace(
                    value,
                    text=value.text.replace(short, f"{headline}. ({short[:-1]})"),
                    meta={**value.meta, "verdict": verdict},
                )
        meant[pin] = value
    return meant


def explained(problem: BaseException, node_file: Path) -> dict[str, Any]:
    """What, why and what to do; and whether it is a fault of the node.

    A :class:`~trifola_sdk.problems.Problem` (or a guardrail that blocks) is
    about the data or the settings. So is a ``ValueError`` raised by the
    node's own code (a node written before problems existed): a ``raise``
    written in the node's folder. Anything else (an error inside a
    library, a ``KeyError``, a ``TypeError``) is a fault of the node: the
    person is told it is not their error.
    """
    from trifola_sdk.guardrails import GuardrailBlocked
    from trifola_sdk.problems import Problem

    if isinstance(problem, Problem | GuardrailBlocked):
        return {**problem.parts(), "fault": False}
    text = str(problem) or type(problem).__name__
    if isinstance(problem, ValueError):
        frames = traceback.extract_tb(problem.__traceback__)
        folder = node_file.resolve().parent
        if frames:
            last = Path(frames[-1].filename).resolve()
            # a raise statement written in the node's own folder; not an error
            # of NumPy met on one of its lines (operands that do not broadcast)
            written = (frames[-1].line or "").lstrip().startswith("raise")
            if written and last.is_relative_to(folder):
                return {"what": text, "why": "", "fix": "", "fault": False}
    return {
        "what": "The node stopped because of a fault in its own code, not because "
        "of your data or your settings.",
        "why": f"What it said: {text}",
        "fix": "Copy the technical details and send them to whoever maintains the "
        "node; the other nodes of the patch are not affected.",
        "fault": True,
    }


def run_job(job: dict[str, Any], send: Any, cancel: threading.Event) -> None:
    """Run one job and report its end through ``send``."""
    key = job["job"]

    def tell(message: dict[str, Any]) -> None:
        send({**message, "job": key})

    missing = missing_requirements(list(job.get("requires", [])))
    if missing:
        what = "Some Python packages this node needs are missing: " + ", ".join(missing)
        tell(
            {
                "type": "error",
                "kind": "requirements",
                "message": what,
                "what": what + ".",
                "why": "The node uses them for its computations; the Python "
                "environment chosen for the nodes does not have them.",
                "fix": f"Install them with: {install_hint(missing)} (or choose "
                "another environment in the settings).",
                "fault": False,
                "traceback": "",
            }
        )
        return
    workdir = Path(job["workdir"])
    outdir = Path(job["outdir"])
    workdir.mkdir(parents=True, exist_ok=True)
    outdir.mkdir(parents=True, exist_ok=True)
    ctx = Context(
        workdir,
        int(job["seed"]),
        tell,
        cancel,
        job.get("overrides") or {},
        job.get("missing") or [],
    )
    try:
        module = load_node(Path(job["node"]))
        inputs: dict[str, Any] = {}
        for pin, stored in job["inputs"].items():
            if isinstance(stored, list):
                inputs[pin] = [
                    decode(s["descriptor"], Path(s["folder"])) for s in stored
                ]
            elif stored is None:
                inputs[pin] = None
            else:
                inputs[pin] = decode(stored["descriptor"], Path(stored["folder"]))
        previous = Path.cwd()
        os.chdir(workdir)
        try:
            result = module.run(inputs, dict(job["params"]), ctx)
        finally:
            os.chdir(previous)
        if result is None and ctx.cancelled():
            raise Cancelled
        outputs: dict[str, dict[str, Any]] = {}
        declared: dict[str, dict[str, Any]] = job["outputs"]
        result = result or {}
        if not isinstance(result, dict):
            raise TypeError("run must return a dictionary of outputs")
        unknown = sorted(set(result) - set(declared))
        if unknown:
            raise KeyError(f"run returned undeclared outputs {unknown}")
        result = with_meaning(result, ctx.headline_text)
        for pin, spec in declared.items():
            value = result.get(pin)
            if value is None:
                if not spec.get("optional"):
                    raise KeyError(f"run did not return the output '{pin}'")
                continue
            outputs[pin] = encode(spec["type"], value, outdir, pin)
        (outdir / "outputs.json").write_text(
            json.dumps(outputs, indent=1), encoding="utf-8"
        )
        tell(
            {
                "type": "done",
                "warnings": ctx.warnings,
                "headline": ctx.headline_text or headline_of(result),
            }
        )
    except Cancelled:
        tell({"type": "cancelled"})
    except Exception as problem:
        tell(
            {
                "type": "error",
                "kind": type(problem).__name__,
                "message": str(problem) or type(problem).__name__,
                **explained(problem, Path(job["node"])),
                "traceback": traceback.format_exc(),
            }
        )


def serve(port: int, token: str, name: str) -> int:
    """Connect to the engine and run jobs until told to stop."""
    connection = socket.create_connection(("127.0.0.1", port))
    reader = connection.makefile("r", encoding="utf-8")
    writer = connection.makefile("w", encoding="utf-8")
    lock = threading.Lock()

    def send(message: dict[str, Any]) -> None:
        with lock:
            writer.write(json.dumps(message) + "\n")
            writer.flush()

    send(
        {
            "type": "hello",
            "token": token,
            "name": name,
            "pid": os.getpid(),
            "protocol": PROTOCOL,
            "sdk": __version__,
            "python": platform.python_version(),
            "executable": sys.executable,
        }
    )
    jobs: queue.Queue[dict[str, Any] | None] = queue.Queue()
    cancels: dict[str, threading.Event] = {}

    def listen() -> None:
        for line in reader:
            message = json.loads(line)
            if message.get("type") == "job":
                cancels[message["job"]] = threading.Event()
                jobs.put(message)
            elif message.get("type") == "cancel":
                event = cancels.get(message.get("job", ""))
                if event is not None:
                    event.set()
            elif message.get("type") == "stop":
                break
        jobs.put(None)

    threading.Thread(target=listen, daemon=True).start()
    while (job := jobs.get()) is not None:
        run_job(job, send, cancels[job["job"]])
        cancels.pop(job["job"], None)
    connection.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point of ``python -m trifola_sdk.worker``."""
    parser = argparse.ArgumentParser(prog="trifola_sdk.worker")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--token", required=True)
    parser.add_argument("--name", default="worker")
    arguments = parser.parse_args(argv)
    return serve(arguments.port, arguments.token, arguments.name)


if __name__ == "__main__":
    raise SystemExit(main())
