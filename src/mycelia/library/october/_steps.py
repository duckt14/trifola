"""Running one October script as one step, exactly as ``analisi_completa`` did.

``analisi_completa.esegui`` ran each script as a separate process, kept its
standard output, filtered deprecation warnings out of the report and wrote a
log file. :func:`run_step` does the same, with two differences that do not
touch any number: it can be cancelled, and it hands everything back as a
:class:`~mycelia_sdk.ReportSection` instead of writing into a shared folder.

The paths of the recordings are passed relative to their common parent, and
the script runs from there, as when ``analisi_completa`` was launched from
the project folder (``--raw-root raw_data``): the summaries then record the
same ``radice`` as the reference.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path
from types import ModuleType
from typing import Any

from mycelia_sdk import Context, Figure, ReportSection

HERE = Path(__file__).resolve().parent
DIAGNOSTICS = HERE / "_scripts" / "diagnostics"
INSPECT = HERE / "_scripts" / "registratore" / "ispeziona.py"

RECORDING_ROLES = ("carpoforo", "cortocircuito", "elettrodi")

_complete: ModuleType | None = None


def analisi_completa() -> ModuleType:
    """The verbatim ``analisi_completa`` module, for its report functions."""
    global _complete
    if _complete is None:
        path = DIAGNOSTICS / "analisi_completa.py"
        spec = importlib.util.spec_from_file_location("_october_analisi_completa", path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _complete = module
    return _complete


def script(name: str) -> Path:
    """The path of a verbatim diagnostics script."""
    return DIAGNOSTICS / f"{name}.py"


def roots(*folders: Any) -> tuple[Path, dict[str, str]]:
    """The common parent of some recording folders, and each one relative to it.

    Args:
        folders: ``mycelia.october.RawFolder`` values, or ``None`` for an
            absent recording.

    Returns:
        The folder to run from, and ``{role: relative path}``.
    """
    present = [f for f in folders if f is not None]
    paths = [Path(f.content["path"]) for f in present]
    if not paths:
        return Path.cwd(), {}
    base = Path(os.path.commonpath([str(p.parent) for p in paths]))
    return base, {
        f.content["name"]: os.path.relpath(p, base)
        for f, p in zip(present, paths, strict=True)
    }


def skipped(step: str, title: str, explanation: str, reason: str) -> ReportSection:
    """A step that was not run, said as such (never silently missing)."""
    return ReportSection(
        title=title,
        text=f"(saltato: {reason})",
        language="it",
        meta={
            "step": step,
            "explanation": explanation,
            "command": [],
            "outcome": "saltato",
            "skip_reason": reason,
            "returncode": None,
            "seconds": 0.0,
            "stderr": "",
            "summary_name": None,
            "summary_json": None,
            "figure": None,
        },
    )


def run_step(
    ctx: Context,
    step: str,
    title: str,
    explanation: str,
    command: list[Any],
    cwd: Path,
    summary_name: str | None = None,
    figure_name: str | None = None,
) -> ReportSection | None:
    """Run one script and return its section, or ``None`` if cancelled.

    Args:
        ctx: The run context; files go in ``ctx.workdir``.
        step: The step's code, for example ``"2.1"``.
        title: The step's title, as in ``analisi_completa``.
        explanation: Why the step is run, as in ``analisi_completa``.
        command: The script and its arguments, without the interpreter and
            without ``--json``/``--uscita``, which are added here.
        cwd: The folder to run from.
        summary_name: File name of the JSON summary, if the script writes one.
        figure_name: File name of the figure, if the script draws one.
    """
    summaries = ctx.workdir / "riepiloghi"
    figures = ctx.workdir / "figure"
    summaries.mkdir(parents=True, exist_ok=True)
    figures.mkdir(parents=True, exist_ok=True)
    full = [sys.executable, *[str(c) for c in command]]
    if figure_name:
        full += ["--uscita", str(figures / figure_name)]
    if summary_name:
        full += ["--json", str(summaries / summary_name)]
    ctx.progress(0.05, title)
    began = time.time()
    process = subprocess.Popen(
        full, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    while True:
        try:
            stdout, stderr = process.communicate(timeout=0.5)
            break
        except subprocess.TimeoutExpired:
            if ctx.cancelled():
                process.kill()
                process.communicate()
                return None
    seconds = time.time() - began
    outcome = "ok" if process.returncode == 0 else "errore"
    shown = _shown_output(stdout or "", stderr or "", outcome)
    summary_text = None
    if summary_name and (summaries / summary_name).is_file():
        summary_text = (summaries / summary_name).read_text()
    figure_list: tuple[Figure, ...] = ()
    if figure_name and (figures / figure_name).is_file():
        figure_list = (Figure(figures / figure_name, title=title),)
    # As shown in the report: files of the step relative to the report folder.
    prefix = str(ctx.workdir) + os.sep
    shown_command = [c.replace(prefix, "") for c in full]
    return ReportSection(
        title=title,
        text=shown,
        figures=figure_list,
        language="it",
        meta={
            "step": step,
            "explanation": explanation,
            "command": shown_command,
            "outcome": outcome,
            "skip_reason": None,
            "returncode": process.returncode,
            "seconds": seconds,
            "stderr": stderr or "",
            "summary_name": summary_name,
            "summary_json": summary_text,
            "figure": f"figure/{figure_name}" if figure_list else None,
        },
    )


def _shown_output(stdout: str, stderr: str, outcome: str) -> str:
    """The output as ``analisi_completa.esegui`` put it in the report."""
    shown = stdout
    rest = analisi_completa().solo_avvisi(stderr)
    if stderr and (outcome == "errore" or rest):
        shown += "\n--- stderr ---\n" + stderr
    elif stderr:
        count = stderr.count("Warning:")
        shown += (
            f"\n({count} avviso di deprecazione, "
            if count == 1
            else f"\n({count} avvisi di deprecazione, "
        )
        shown += (
            "innocuo: output integrale in log/)"
            if count == 1
            else "innocui: output integrale in log/)"
        )
    return shown


def summary(section: ReportSection | None) -> dict[str, Any]:
    """The JSON summary carried by a section; ``{}`` if none, as ``leggi_json``."""
    import json

    if section is None or not section.meta.get("summary_json"):
        return {}
    try:
        return dict(json.loads(section.meta["summary_json"]))
    except (ValueError, TypeError):
        return {}


def root_arguments(
    inputs: dict[str, Any], with_electrodes: bool = True
) -> tuple[Path, list[str]]:
    """The recording arguments of a script, as ``analisi_completa`` built them.

    ``--raw-root``, then ``--corto-root`` and ``--elettrodi-root`` when
    those recordings are given, as ``radici_comuni`` and ``radici_anomalie``.
    """
    fruiting, short, electrodes = (
        inputs.get("fruiting_body"),
        inputs.get("short"),
        inputs.get("electrodes"),
    )
    base, relative = roots(fruiting, short, electrodes if with_electrodes else None)

    def rel(value: Any) -> str:
        return relative[value.content["name"]] if value is not None else ""

    arguments = ["--raw-root", rel(fruiting)]
    if short is not None:
        arguments += ["--corto-root", rel(short)]
    if electrodes is not None and with_electrodes:
        arguments += ["--elettrodi-root", rel(electrodes)]
    return base, arguments
