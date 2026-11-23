"""The report of the October analysis, as ``analisi_completa`` wrote it.

Collects the sections of the steps and composes ``report.md`` with the
verbatim functions of ``analisi_completa``: the table of steps, the key
numbers taken as they are from the JSON summaries (nothing recomputed), the
figures, and the full output of every step. Next to it, as before:
``riepiloghi/`` the summaries, ``figure/`` the images, ``log/`` the full
output of every command.

Provisional (see the package): replaced at stage 4 by the Report node.
"""

import shutil
from argparse import Namespace
from datetime import datetime
from pathlib import Path
from typing import Any

from mycelia_sdk import Context, Report

from ._steps import analisi_completa

NODE = {
    "id": "mycelia.october.report",
    "name": "Report (October)",
    "category": "October (provisional)",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "sections": {"type": "ReportSection", "multiple": True, "label": "Steps"},
        "recordings": {
            "type": "mycelia.october.RawFolder",
            "multiple": True,
            "label": "Recordings",
        },
    },
    "outputs": {"report": {"type": "Report"}},
    "params": {
        "skip_hours": {
            "type": "float",
            "default": 1.0,
            "min": 0.0,
            "unit": "h",
            "label": "Hours discarded at the start",
        },
    },
}


def _order(code: object) -> tuple[int, ...]:
    return tuple(int(part) for part in str(code).split(".") if part.isdigit())


def run(
    inputs: dict[str, Any], params: dict[str, Any], ctx: Context
) -> dict[str, Any] | None:
    """Compose the report from the sections of the steps."""
    module = analisi_completa()
    folder = ctx.workdir / "report"
    folders = {name: folder / name for name in ("figure", "riepiloghi", "log")}
    for path in folders.values():
        path.mkdir(parents=True, exist_ok=True)

    steps = []
    for section in sorted(inputs["sections"], key=lambda s: _order(s.meta.get("step"))):
        meta = section.meta
        step = module.Passo(
            meta["step"],
            section.title,
            meta.get("command") or [],
            meta.get("explanation", ""),
            figura=meta.get("figure"),
            salta_se=meta.get("skip_reason"),
        )
        step.esito = meta.get("outcome", "ok")
        step.uscita = section.text
        step.errori = meta.get("stderr", "")
        step.codice_ritorno = meta.get("returncode")
        step.secondi = float(meta.get("seconds", 0.0))
        steps.append(step)
        if meta.get("summary_name") and meta.get("summary_json") is not None:
            (folders["riepiloghi"] / meta["summary_name"]).write_text(
                meta["summary_json"]
            )
        for figure in section.figures:
            shutil.copy2(figure.path, folders["figure"] / Path(meta["figure"]).name)
        if step.esito != "saltato":
            name = str(meta["step"]).replace(".", "_")
            (folders["log"] / f"{name}.txt").write_text(
                " ".join(str(c) for c in step.comando)
                + "\n\n"
                + step.uscita
                + ("\n--- stderr ---\n" + step.errori if step.errori else "")
            )

    labels = {
        r.content["name"]: Path(r.content["path"]).name for r in inputs["recordings"]
    }
    arguments = Namespace(
        carpoforo=labels.get("carpoforo"),
        corto=labels.get("cortocircuito"),
        elettrodi=labels.get("elettrodi"),
        salta_ore=float(params["skip_hours"]),
    )
    text = module.scrivi_report(
        steps, arguments, {"json": folders["riepiloghi"]}, datetime.now()
    )
    (folder / "report.md").write_text(text)
    failed = [s.codice for s in steps if s.esito == "errore"]
    if failed:
        ctx.warn("october.steps-failed", f"steps that failed: {', '.join(failed)}")
    return {"report": Report(folder)}
