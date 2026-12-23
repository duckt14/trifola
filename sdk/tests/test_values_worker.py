# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Values on disk, the context, the loader, the worker and the node check."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

from trifola_sdk import (
    Cancelled,
    Context,
    Data,
    Figure,
    Report,
    ReportSection,
    Scalar,
    Table,
    Verdict,
)
from trifola_sdk.check import check_node
from trifola_sdk.loader import load_node
from trifola_sdk.values import StorageError, check, decode, encode, is_storable
from trifola_sdk.worker import PROTOCOL, missing_requirements, run_job

NODE_HEADER = '''"""{doc}"""

from trifola_sdk import Scalar

NODE = {{
    "id": "tests.sdk.{name}",
    "name": "{name}",
    "category": "Tests",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {inputs},
    "outputs": {{"value": {{"type": "Scalar"}}}},
    "params": {{"k": {{"type": "float", "default": 2.0, "label": "K"}}}},
    {extra}
}}
'''


def write_node(
    folder: Path,
    name: str,
    body: str,
    inputs: str = "{}",
    extra: str = "",
    doc: str = "A test node.",
) -> Path:
    path = folder / f"{name}.py"
    path.write_text(
        NODE_HEADER.format(doc=doc, name=name, inputs=inputs, extra=extra) + body
    )
    return path


# ----------------------------------------------------------------- values --


def roundtrip(declared: str, value: Any, folder: Path) -> Any:
    descriptor = encode(declared, value, folder, "out")
    json.dumps(descriptor)  # descriptors are plain JSON
    return decode(descriptor, folder)


def test_every_value_type_survives_the_disk(tmp_path: Path) -> None:
    store = tmp_path / "store"
    store.mkdir()
    figure_file = tmp_path / "f.png"
    figure_file.write_bytes(b"\x89PNG")
    report_folder = tmp_path / "rep"
    report_folder.mkdir()
    (report_folder / "report.md").write_text("# R")
    assert roundtrip("Scalar", Scalar(1.5, "uV", 0.1), store) == Scalar(1.5, "uV", 0.1)
    verdict = Verdict("polarity", "different", 3.2, 1e-7, ("small n",), True, "none")
    assert roundtrip("Verdict", verdict, store) == verdict
    table = roundtrip("Table", Table.of(pa.table({"a": [1, 2]}), {"a": "s"}), store)
    assert table.data.to_pydict() == {"a": [1, 2]} and table.units == {"a": "s"}
    assert table.meta == {} and table.label == ""
    labelled = Table.of(pa.table({"a": [1]}), label="A", spread=float("nan"))
    other = tmp_path / "other"
    other.mkdir()
    back_table = roundtrip("Table", labelled, other)
    assert back_table.label == "A" and back_table.meta == {"label": "A", "spread": None}
    vector = tmp_path / "f.svg"
    vector.write_text("<svg/>")
    figure = roundtrip(
        "Figure", Figure(figure_file, "F", 4.0, 3.0, 300, (vector,)), store
    )
    assert figure.path.read_bytes() == b"\x89PNG" and figure.dpi == 300
    assert figure.alternates[0].read_text() == "<svg/>"
    assert figure.alternates[0].parent == store
    section = ReportSection(
        "T",
        "text",
        (("a", "1"),),
        (Figure(figure_file),),
        {"x": [1, 2], "nan": float("nan")},
        "it",
        {"m": 1},
    )
    back = roundtrip("ReportSection", section, store)
    assert back.key_numbers == (("a", "1"),) and back.data == {"x": [1, 2], "nan": None}
    assert back.figures[0].path.is_file()
    report = roundtrip("Report", Report(report_folder), store)
    assert (report.folder / "report.md").read_text() == "# R"
    data = roundtrip("someone.Thing", Data("someone.Thing", {"k": "v"}), store)
    assert data == Data("someone.Thing", {"k": "v"})


def test_values_must_match_their_pin(tmp_path: Path) -> None:
    with pytest.raises(StorageError, match="expected a value of type Scalar"):
        check("Scalar", 3.0)
    with pytest.raises(StorageError, match="figure file not found"):
        encode("Figure", Figure(tmp_path / "absent.png"), tmp_path, "x")
    present = tmp_path / "present.png"
    present.write_bytes(b"\x89PNG")
    with pytest.raises(StorageError, match="figure file not found"):
        encode(
            "Figure",
            Figure(present, alternates=(tmp_path / "absent.svg",)),
            tmp_path,
            "y",
        )
    with pytest.raises(StorageError, match="report file not found"):
        encode("Report", Report(tmp_path), tmp_path, "x")
    pandas = pytest.importorskip("pandas")
    assert isinstance(check("Table", pandas.DataFrame({"a": [1]})), Table)
    assert is_storable("Scalar") and is_storable("a.b.Thing")
    assert is_storable("Recording") and is_storable("RecordingSet")
    assert not is_storable("Motifs")  # arrives with its nodes


# ---------------------------------------------------------------- context --


def test_the_context_reports_through_its_sender(tmp_path: Path) -> None:
    sent: list[dict[str, Any]] = []
    cancel = threading.Event()
    ctx = Context(tmp_path, 7, sent.append, cancel)
    ctx.progress(1.5, "phase")
    ctx.log("hello", "loud")
    ctx.warn("code", "text")
    assert [m["type"] for m in sent] == ["progress", "log", "warn"]
    assert sent[0]["fraction"] == 1.0 and sent[1]["level"] == "info"
    assert ctx.warnings == [("code", "text")] and ctx.seed == 7
    assert not ctx.cancelled()
    cancel.set()
    assert ctx.cancelled()
    with pytest.raises(Cancelled):
        ctx.check_cancelled()
    result = ctx.power_result(expected=30, found=29)
    assert not result.passed and ctx.power_result(30, 29, minimum=28).passed


# ----------------------------------------------------------------- loader --


def test_a_node_package_may_import_its_helpers(tmp_path: Path) -> None:
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "_helper.py").write_text("VALUE = 41\n")
    node = write_node(
        package,
        "uses",
        "from ._helper import VALUE\n\n"
        "def run(inputs, params, ctx):\n    return {'value': Scalar(VALUE)}\n",
    )
    first, second = load_node(node), load_node(node)
    assert first is not second  # every load is fresh
    assert first.run({}, {}, None)["value"].value == 41


# ----------------------------------------------------------------- worker --


def test_missing_requirements() -> None:
    assert missing_requirements(["pyarrow"]) == []
    assert missing_requirements(["surely-not-installed-pkg"]) == [
        "surely-not-installed-pkg"
    ]
    assert "installed" in missing_requirements(["pyarrow<1"])[0]
    assert "not a valid" in missing_requirements(["!!"])[0]


def job(node: Path, tmp_path: Path, **changes: Any) -> dict[str, Any]:
    base = {
        "type": "job",
        "job": "k",
        "node": str(node),
        "inputs": {},
        "params": {"k": 2.0},
        "seed": 1,
        "requires": [],
        "outputs": {"value": {"type": "Scalar", "optional": False}},
        "workdir": str(tmp_path / "work"),
        "outdir": str(tmp_path / "out"),
    }
    base.update(changes)
    return base


def run_one(job_message: dict[str, Any]) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []
    run_job(job_message, sent.append, threading.Event())
    return sent


def test_a_job_writes_its_outputs(tmp_path: Path) -> None:
    node = write_node(
        tmp_path,
        "double",
        "def run(inputs, params, ctx):\n"
        "    ctx.warn('w', 'careful')\n"
        "    return {'value': Scalar(params['k'] * 2)}\n",
    )
    sent = run_one(job(node, tmp_path))
    assert sent[-1]["type"] == "done"
    assert sent[-1]["warnings"] == [("w", "careful")]
    outputs = json.loads((tmp_path / "out" / "outputs.json").read_text())
    assert decode(outputs["value"], tmp_path / "out") == Scalar(4.0)


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ("def run(inputs, params, ctx):\n    raise ValueError('bad')\n", "bad"),
        ("def run(inputs, params, ctx):\n    return {}\n", "did not return"),
        ("def run(inputs, params, ctx):\n    return {'other': 1}\n", "undeclared"),
        ("def run(inputs, params, ctx):\n    return 3\n", "dictionary"),
        ("def run(inputs, params, ctx):\n    return {'value': 3.0}\n", "Scalar"),
    ],
)
def test_job_errors_are_reported(tmp_path: Path, body: str, fragment: str) -> None:
    node = write_node(tmp_path, "broken", body)
    end = run_one(job(node, tmp_path))[-1]
    assert end["type"] == "error" and fragment in end["message"]
    assert end["traceback"]


def test_missing_packages_are_named_with_the_command(tmp_path: Path) -> None:
    node = write_node(tmp_path, "needs", "def run(inputs, params, ctx):\n    pass\n")
    end = run_one(job(node, tmp_path, requires=["surely-not-installed-pkg>=1"]))[-1]
    assert end["kind"] == "requirements" and "pip install" in end["fix"]


def test_a_cancelled_job(tmp_path: Path) -> None:
    node = write_node(
        tmp_path,
        "stops",
        "def run(inputs, params, ctx):\n"
        "    return None if ctx.cancelled() else {'value': Scalar(1)}\n",
    )
    sent: list[dict[str, Any]] = []
    cancel = threading.Event()
    cancel.set()
    run_job(job(node, tmp_path), sent.append, cancel)
    assert sent[-1]["type"] == "cancelled"


def test_the_worker_process_speaks_the_protocol(tmp_path: Path) -> None:
    node = write_node(
        tmp_path,
        "double",
        "def run(inputs, params, ctx):\n"
        "    ctx.progress(0.5, 'half')\n"
        "    return {'value': Scalar(params['k'] * 2)}\n",
    )
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "trifola_sdk.worker",
            "--port",
            str(server.getsockname()[1]),
            "--token",
            "t",
            "--name",
            "w",
        ]
    )
    try:
        server.settimeout(30)
        connection, _ = server.accept()
        reader = connection.makefile("r")
        writer = connection.makefile("w")
        hello = json.loads(reader.readline())
        assert hello["token"] == "t" and hello["protocol"] == PROTOCOL
        writer.write(json.dumps(job(node, tmp_path)) + "\n")
        writer.flush()
        messages: list[dict[str, Any]] = []
        while not messages or messages[-1]["type"] not in ("done", "error"):
            messages.append(json.loads(reader.readline()))
        assert [m["type"] for m in messages] == ["progress", "done"]
        writer.write(json.dumps({"type": "stop"}) + "\n")
        writer.flush()
        assert process.wait(timeout=30) == 0
        reader.close()
        writer.close()
        connection.close()
    finally:
        if process.poll() is None:
            process.kill()
        server.close()


# ------------------------------------------------------------------ check --


def test_a_good_node_passes_its_check(tmp_path: Path) -> None:
    node = write_node(
        tmp_path,
        "good",
        "def run(inputs, params, ctx):\n    return {'value': Scalar(params['k'])}\n\n"
        "def example(ctx):\n    return {}, {'k': 3.0}\n\n"
        "def power(ctx):\n    return ctx.power_result(expected=10, found=10)\n",
        extra='"example": "example", "power_check": "power",',
    )
    report = check_node(node)
    assert report.passed, report.errors
    assert report.example == "ran" and report.power.startswith("passed")


@pytest.mark.parametrize(
    ("body", "extra", "doc", "fragment"),
    [
        ("", "", "A node.", "no run"),
        (
            "def run(inputs, params, ctx):\n    return {}\n",
            '"example": "ex",',
            "A node.",
            "example function",
        ),
        (
            "def run(inputs, params, ctx):\n    return {}\n\n"
            "def ex(ctx):\n    return {}, {}\n",
            '"example": "ex",',
            "A node.",
            "did not produce",
        ),
        (
            "def run(inputs, params, ctx):\n    return {}\n\ndef pc(ctx):\n"
            "    return ctx.power_result(5, 2)\n",
            '"power_check": "pc",',
            "A node.",
            "does not pass",
        ),
        (
            "def run(inputs, params, ctx):\n    return {}\n\n"
            "def pc(ctx):\n    return 5\n",
            '"power_check": "pc",',
            "A node.",
            "must return",
        ),
        ("def run(inputs, params, ctx):\n    return {}\n", "", "", "docstring"),
        ("raise ImportError('x')\n", "", "A node.", "cannot be loaded"),
    ],
)
def test_node_check_problems(
    tmp_path: Path, body: str, extra: str, doc: str, fragment: str
) -> None:
    node = write_node(tmp_path, "bad", body, extra=extra, doc=doc)
    report = check_node(node)
    assert not report.passed
    assert any(fragment in e for e in report.errors), report.errors


def test_node_check_command(tmp_path: Path) -> None:
    node = write_node(
        tmp_path,
        "good",
        "def run(inputs, params, ctx):\n    return {'value': Scalar(1)}\n",
    )
    done = subprocess.run(
        [sys.executable, "-m", "trifola_sdk.check", str(node), "--json"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0 and json.loads(done.stdout)["passed"]
    broken = tmp_path / "broken.py"
    broken.write_text("x = 1\n")
    done = subprocess.run(
        [sys.executable, "-m", "trifola_sdk.check", str(broken)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 1
