# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Motifs as detectors for a device: templates, thresholds, a JSON file.

The motifs found by *Motif search* (or *Event sequence motifs*) can be
recognised as they happen, on a microcontroller beside the organism: each
becomes a *detector*, a template with a threshold. This node writes them in
a table and in a JSON file (format ``mycelia-motif-detector``) that a
firmware can read; with *Families* linked it keeps one detector per family
(the motif closest to the others of its family) instead of every motif.

**What a device must do** (written in the file too): keep the last
``length`` values (windows of ``step_s`` seconds of the same quantity the
motif was found in; for intervals, the last ``length`` intervals between
events, in logarithm base 10); bring them to the template's terms (on their
mean, and in shape mode also divided by their spread, or by ``floor`` if
the spread is smaller); compute the Euclidean distance to the template; a
distance up to ``threshold`` is a detection; after a detection, wait
``length`` values before the next.

**The check.** With a *Signal* or an *Activity* linked (the series the
motifs were found in, or a new recording of the same kind), the node runs
the detectors exactly as a device would and counts their detections, per
day: a detector that fires all the time, or never, on new data is a
detector to rethink before it controls anything.

The JSON file is always written in the node's own folder and, with *Export
folder*, also there as *Export name*.json: this node is one of the few that
write outside their folder, and only when asked.

Review of the station's ``train_micro_motif_model.py`` (known by its name and
its place in the pipeline: the script was not at hand). Written from the
method: the detector is the motif itself, with the threshold the search
used, rather than a model trained on the motifs; what a device needs is
written out in full.
"""

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Problem, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.activity import coarser, series_of
from mycelia_sdk.report import say
from mycelia_sdk.report import section as report_section

NODE = {
    "id": "mycelia.motifs.motif_detector_export",
    "name": "Motif detector export",
    "category": "Motifs",
    "summary": {
        "does": "Turns motifs into detectors a small device can run.",
        "when": "When you want a device to recognise motifs as they happen.",
        "gives": (
            "Templates and thresholds as a table and a JSON file, and"
            " a check on a recording."
        ),
    },
    "version": "1.0.1",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "motifs": {
            "type": "Table",
            "label": "Motifs",
            "multiple": True,
            "description": (
                "Motifs to turn into detectors, from Motif search or "
                "Event sequence motifs."
            ),
        },
        "families": {
            "type": "Table",
            "label": "Families",
            "optional": True,
            "description": (
                "Families of motifs, from Motif families: one detector per family."
            ),
        },
        "activity": {
            "type": "Table",
            "label": "Activity to check",
            "optional": True,
            "description": "Activity to try the detectors on, as a check.",
        },
        "recording": {
            "type": "Recording",
            "label": "Signal to check",
            "optional": True,
            "description": "A recording to try the detectors on, as a check.",
        },
    },
    "outputs": {
        "detectors": {
            "type": "Table",
            "label": "Detectors",
            "description": (
                "One row per detector: template, threshold, step, ready for a device."
            ),
        },
        "check": {
            "type": "Table",
            "label": "Check",
            "description": "How often each detector fires on the recording checked.",
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "export_folder": {
            "type": "path",
            "default": "",
            "label": "Export folder (empty: only the node's own folder)",
            "description": (
                "Where to write the file for a device; empty: only the "
                "node's own folder."
            ),
        },
        "export_name": {
            "type": "str",
            "default": "motif_detector",
            "label": "Export name",
            "description": "The name of the file written, without extension.",
        },
    },
    "example": "example",
}

ALGORITHM = (
    "keep the last `length` values (intervals: log10 of the last `length` "
    "intervals between events); subtract their mean unless compare is 'raw'; "
    "if compare is 'shape', divide by their standard deviation or by `floor`, "
    "whichever is larger; Euclidean distance to `template`; a distance up to "
    "`threshold` is a detection; then skip `length` values"
)


def detectors_of(
    motifs: list[Table], families: Table | None
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """One row per detector, and what the device must know of them all."""
    kinds = {t.meta.get("kind", "") for t in motifs}
    compares = {t.meta.get("compare", "") for t in motifs}
    if len(kinds) > 1 or len(compares) > 1:
        raise Problem(
            "These motifs are of different kinds, or were compared in different ways.",
            why="A device runs one kind of detector, compared one way.",
            fix="Export them separately, one node for each.",
        )
    frame = pd.concat([t.data.to_pandas() for t in motifs], ignore_index=True)
    needed = {"motif", "length", "template", "radius", "floor"}
    if not needed <= set(frame.columns):
        raise Problem(
            "These motifs carry no template.",
            why="They come from an older version of the search, or the table "
            "is not of motifs.",
            fix="Run Motif search (or Event sequence motifs) again and link "
            "its Motifs.",
        )
    if not len(frame):
        raise Problem(
            "There is no motif to export: the search found none.",
            why="A detector is made from a motif.",
            fix="Look at the verdict of the search, and widen it if needed "
            "(lengths, channels, a longer recording).",
        )
    frame["family"] = np.nan
    if families is not None:
        chosen = families.data.to_pandas()
        if not {"motif", "family", "distance_to_medoid"} <= set(chosen.columns):
            raise Problem(
                "The table linked to Families is not the table of Motif families.",
                why="One detector is kept per family, read from that table.",
                fix="Link the Families output of Motif families.",
            )
        if not families.meta.get("valid", True) and not families.meta.get("alone"):
            raise Problem(
                "The families were not confirmed.",
                why="Motif families found a continuum of forms, not families: one "
                "detector per family would rest on nothing.",
                fix="Unlink Families and export the motifs themselves.",
            )
        chosen = chosen[chosen["motif"].isin(frame["motif"])]
        best = chosen.sort_values("distance_to_medoid").groupby("family").head(1)
        frame = frame.merge(
            best[["motif", "family"]], on="motif", how="inner", suffixes=("_", "")
        )
        frame = frame.drop(columns=["family_"])
        if not len(frame):
            raise Problem(
                "None of these motifs belongs to the families linked.",
                why="The families were found among other motifs.",
                fix="Link the families made from these same motifs.",
            )
    rows = []
    for _, row in frame.iterrows():
        template = [float(v) for v in str(row["template"]).split(",")]
        rows.append(
            {
                "name": row["motif"],
                "family": None if pd.isna(row["family"]) else int(row["family"]),
                "channel": row.get("channel", ""),
                "length": int(row["length"]),
                "step_s": float(row["step_s"])
                if "step_s" in row and pd.notna(row.get("step_s"))
                else None,
                "threshold": float(row["radius"]),
                "floor": float(row["floor"]),
                "occurrences": int(row["occurrences"])
                if "occurrences" in row
                else None,
                "template": template,
            }
        )
    meta = {
        "kind": next(iter(kinds)) or "series",
        "compare": next(iter(compares)) or "shape",
    }
    return pd.DataFrame(rows), meta


def detect(values: np.ndarray, detector: dict[str, Any], compare: str) -> list[int]:
    """Where a device would fire: starts of detections, refractory one length."""
    m = detector["length"]
    template = np.asarray(detector["template"], dtype=float)
    hits: list[int] = []
    i = 0
    n = len(values)
    while i + m <= n:
        window = values[i : i + m]
        if not np.isfinite(window).all():
            i += 1
            continue
        x = window - window.mean() if compare != "raw" else window.copy()
        if compare == "shape":
            x = x / max(float(window.std()), detector["floor"], 1e-300)
        if float(np.linalg.norm(x - template)) <= detector["threshold"]:
            hits.append(i)
            i += m
        else:
            i += 1
    return hits


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Write the detectors and, with a series, check them as a device would."""
    motifs = inputs["motifs"]
    motifs = motifs if isinstance(motifs, list) else [motifs]
    table, meta = detectors_of(motifs, inputs.get("families"))
    export = {
        "format": "mycelia-motif-detector",
        "version": 1,
        "kind": meta["kind"],
        "compare": meta["compare"],
        "algorithm": ALGORITHM,
        "detectors": table.replace({np.nan: None}).to_dict("records"),
    }
    text = json.dumps(export, indent=2)
    (ctx.workdir / "motif_detector.json").write_text(text, encoding="utf-8")
    if str(params["export_folder"]).strip():
        folder = Path(str(params["export_folder"]))
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{params['export_name'] or 'motif_detector'}.json"
        target.write_text(text, encoding="utf-8")
        ctx.log(f"written {target}")
    checks = []
    if inputs.get("activity") is not None or inputs.get("recording") is not None:
        if meta["kind"] != "series":
            raise Problem(
                "Detectors of intervals cannot be checked on a series.",
                why="They read the intervals between events, not values in time.",
                fix="Unlink the series.",
            )
        for one in series_of(inputs.get("activity"), None, inputs.get("recording")):
            for _, d in table.iterrows():
                step = float(d["step_s"]) if pd.notna(d["step_s"]) else one.step
                series = coarser(one, max(round(step / one.step), 1))
                if abs(series.step - step) > 0.01 * step:
                    raise Problem(
                        f"{one.channel} has windows of {one.step:g} s; the detector "
                        f"needs {step:g} s.",
                        why="A detector is checked on windows of the length it "
                        "was made on: these cannot be combined into it.",
                        fix="Check it on the series the motifs were found in, or "
                        "on one made the same way.",
                    )
                values = np.where(series.segment >= 0, series.values, np.nan)
                hits = detect(
                    values, {str(k): v for k, v in d.items()}, meta["compare"]
                )
                days = max(series.span_s / 86400, 1e-9)
                checks.append(
                    {
                        "detector": d["name"],
                        "checked_on": one.channel,
                        "detections": len(hits),
                        "per_day": len(hits) / days,
                        "found_in_search": d["occurrences"],
                    }
                )
    check = pd.DataFrame(
        checks,
        columns=["detector", "checked_on", "detections", "per_day", "found_in_search"],
    )
    paragraphs = [
        say(
            "{n} detectors written for a device (format mycelia-motif-detector), "
            "{kind}, compared by {compare}.",
            n=len(table),
            kind=say("on a series")
            if meta["kind"] == "series"
            else say("on intervals"),
            compare={
                "shape": say("shape only"),
                "centred": say("shape and size"),
                "raw": say("values as they are"),
            }.get(meta["compare"], meta["compare"]),
        )
    ]
    for _, row in check.iterrows():
        paragraphs.append(
            say(
                "{detector} on {series}: {count} detections, {rate:.2f} a day.",
                detector=row["detector"],
                series=row["checked_on"],
                count=int(row["detections"]),
                rate=row["per_day"],
            )
        )
    label = motifs[0].label if len(motifs) == 1 else f"{len(motifs)} tables of motifs"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Motif detector export: {label}", label=label),
        subject=label,
        paragraphs=paragraphs,
        data={"detectors": len(table)},
    )
    ctx.headline(
        f"{plain.counted(len(table), 'detector')} ready for a device"
        + (
            f"; on the check recording they fired "
            f"{plain.counted(int(check['detections'].sum()), 'time')}"
            if len(check)
            else ""
        )
    )
    shown = table.assign(
        template=table["template"].map(lambda v: ", ".join(f"{x:.4g}" for x in v))
    )
    return {
        "detectors": Table.of(shown, {"step_s": "s"}, label=label, export=export),
        "check": Table.of(check, label=label),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two detectors of a series, checked on the series."""
    from .motif_search import synthetic

    template = np.sin(np.linspace(0, 2 * np.pi, 12))
    template = (template - template.mean()) / template.std()
    motifs = pd.DataFrame(
        {
            "channel": ["c", "c"],
            "motif": ["c:1", "c:2"],
            "length": [12, 12],
            "occurrences": [14, 9],
            "step_s": [1800.0, 1800.0],
            "template": [", ".join(f"{v:.6g}" for v in template)] * 2,
            "radius": [1.5, 0.5],
            "floor": [0.3, 0.3],
        }
    )
    return {
        "motifs": [Table.of(motifs, label="example", kind="series", compare="shape")],
        "activity": synthetic(True, 1),
    }, {}
