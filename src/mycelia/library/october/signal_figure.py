"""Step 4.1 of the October analysis: the signal figure.

Runs ``diagnostics/figura_segnale.py``, unchanged: the hours as strips, one
per recording on its own scale, one hour in detail on a common scale, and
the distribution of jumps.

Provisional (see the package): replaced at stage 4.
"""

from typing import Any

from mycelia_sdk import Context

from ._steps import root_arguments, run_step, script

NODE = {
    "id": "mycelia.october.signal_figure",
    "name": "Signal figure (October)",
    "category": "October (provisional)",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "fruiting_body": {
            "type": "mycelia.october.RawFolder",
            "label": "Fruiting body (carpoforo)",
        },
        "short": {
            "type": "mycelia.october.RawFolder",
            "optional": True,
            "label": "Shorted input (cortocircuito)",
        },
        "electrodes": {
            "type": "mycelia.october.RawFolder",
            "optional": True,
            "label": "Electrodes in wet cotton (elettrodi)",
        },
    },
    "outputs": {"section": {"type": "ReportSection"}},
    "params": {
        "step": {"type": "str", "default": "4.1", "label": "Step"},
        "skip_hours": {
            "type": "float",
            "default": 1.0,
            "min": 0.0,
            "unit": "h",
            "label": "Hours discarded at the start",
        },
        "dpi": {"type": "int", "default": 300, "min": 50, "max": 1200, "label": "DPI"},
    },
    "requires": ["numpy", "pandas", "scipy", "matplotlib"],
}

EXPLANATION = (
    "Il segnale guardato invece che misurato: le dieci ore a "
    "strisce, una per registrazione e ciascuna sulla propria "
    "scala, un'ora in dettaglio su scala unica, e la "
    "distribuzione dei salti."
)


def run(
    inputs: dict[str, Any], params: dict[str, Any], ctx: Context
) -> dict[str, Any] | None:
    """Run the step's script and return its section (None if cancelled)."""
    base, arguments = root_arguments(inputs)
    section = run_step(
        ctx,
        params["step"],
        "Figura del segnale",
        EXPLANATION,
        [
            script("figura_segnale"),
            *arguments,
            "--salta-ore",
            str(float(params["skip_hours"])),
            "--dpi",
            params["dpi"],
        ],
        base,
        figure_name="3_segnale.png",
    )
    return None if section is None else {"section": section}
