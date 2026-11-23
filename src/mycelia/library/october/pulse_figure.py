"""Step 4.3 of the October analysis: the pulses compared by eye.

Runs ``diagnostics/figura_impulsi.py``, unchanged: the pulses of the
fruiting body and of the control side by side, the two medians, and the
share of positive pulses with its confidence interval.

Provisional (see the package): replaced at stage 4.
"""

from typing import Any

from mycelia_sdk import Context

from ._steps import root_arguments, run_step, script, skipped

NODE = {
    "id": "mycelia.october.pulse_figure",
    "name": "Pulse figure (October)",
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
        "step": {"type": "str", "default": "4.3", "label": "Step"},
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
    "Gli impulsi del carpoforo e quelli del controllo, disegnati "
    "accanto: sovrapposti, le due mediane a confronto, la quota di "
    "impulsi positivi con l'intervallo di confidenza. Il segno non "
    "viene normalizzato, la banda di ampiezza e' comune e il numero "
    "di tracce e' pareggiato."
)
TITLE = "Confronto visivo degli impulsi"


def run(
    inputs: dict[str, Any], params: dict[str, Any], ctx: Context
) -> dict[str, Any] | None:
    """Run the step's script and return its section (None if cancelled)."""
    if inputs.get("electrodes") is None:
        return {
            "section": skipped(
                params["step"],
                TITLE,
                EXPLANATION,
                "serve la registrazione degli elettrodi (--elettrodi)",
            )
        }
    base, arguments = root_arguments(inputs)
    section = run_step(
        ctx,
        params["step"],
        TITLE,
        EXPLANATION,
        [
            script("figura_impulsi"),
            *arguments,
            "--salta-ore",
            float(params["skip_hours"]),
            "--dpi",
            params["dpi"],
        ],
        base,
        figure_name="5_impulsi.png",
    )
    return None if section is None else {"section": section}
