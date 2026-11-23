"""Step 3.1 of the October analysis: scan of the time scales.

Runs ``diagnostics/eventi_rapidi.py --scansione``, unchanged. The detector
sees well only events as long as its window: every scale is tried, and the
suggested one is passed on to the event search (step 3.2).

Provisional (see the package): replaced at stage 4.
"""

from typing import Any

from mycelia_sdk import Context

from ._steps import roots, run_step, script

NODE = {
    "id": "mycelia.october.scale_scan",
    "name": "Scale scan (October)",
    "category": "October (provisional)",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "fruiting_body": {
            "type": "mycelia.october.RawFolder",
            "label": "Fruiting body (carpoforo)",
        }
    },
    "outputs": {"section": {"type": "ReportSection"}},
    "params": {
        "step": {"type": "str", "default": "3.1", "label": "Step"},
        "skip_hours": {
            "type": "float",
            "default": 1.0,
            "min": 0.0,
            "unit": "h",
            "label": "Hours discarded at the start",
        },
    },
    "requires": ["numpy", "pandas", "matplotlib"],
}

EXPLANATION = (
    "Il rilevatore e' accordato su una durata e vede bene solo gli "
    "eventi che durano quanto la finestra. Si provano tutte le "
    "scale e si guarda dove compaiono gli eventi, invece di "
    "indovinare la scala. La scala suggerita e' quella con piu' "
    "eventi fra quelle a sigma basso."
)


def run(
    inputs: dict[str, Any], params: dict[str, Any], ctx: Context
) -> dict[str, Any] | None:
    """Run the step's script and return its section (None if cancelled)."""
    recording = inputs["fruiting_body"]
    base, relative = roots(recording)
    section = run_step(
        ctx,
        params["step"],
        "Scansione delle scale temporali",
        EXPLANATION,
        [
            script("eventi_rapidi"),
            "--raw-root",
            relative[recording.content["name"]],
            "--salta-ore",
            float(params["skip_hours"]),
            "--scansione",
        ],
        base,
        summary_name="scansione.json",
    )
    return None if section is None else {"section": section}
