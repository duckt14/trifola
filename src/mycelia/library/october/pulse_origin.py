"""Step 3.5 of the October analysis: the origin of the pulses.

Runs ``diagnostics/impulsi_origine.py``, unchanged: whether each control is
comparable, the polarity of the two populations against each other, the
same at equal amplitude, and the durations. From «A differs from B» it does
not follow that «A is the fungus».

Provisional (see the package): replaced at stage 4.
"""

from typing import Any

from mycelia_sdk import Context

from ._steps import root_arguments, run_step, script, skipped

NODE = {
    "id": "mycelia.october.pulse_origin",
    "name": "Pulse origin (October)",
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
        "step": {"type": "str", "default": "3.5", "label": "Step"},
        "skip_hours": {
            "type": "float",
            "default": 1.0,
            "min": 0.0,
            "unit": "h",
            "label": "Hours discarded at the start",
        },
    },
    "requires": ["numpy", "pandas", "scipy"],
}

EXPLANATION = (
    "L'unico passo che guarda la NATURA degli impulsi invece del loro "
    "numero: se ciascun controllo e' davvero confrontabile, la "
    "polarita' delle due popolazioni confrontate fra loro (non contro "
    "il 50%), la stessa cosa a parita' di ampiezza, e le durate. "
    "Ricordando il limite: da «A diverso da B» non segue «A e' il "
    "fungo»."
)
TITLE = "Origine degli impulsi"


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
            script("impulsi_origine"),
            *arguments,
            "--salta-ore",
            float(params["skip_hours"]),
        ],
        base,
        summary_name="origine.json",
    )
    return None if section is None else {"section": section}
