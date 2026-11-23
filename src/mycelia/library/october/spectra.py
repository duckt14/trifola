"""Step 2.2 of the October analysis: spectra and hour-by-hour stability.

Runs ``diagnostics/figura_spettri.py``, unchanged: the noise seen in
frequency, in µV/√Hz, as a cross-check of the slope read in time, and
whether the specimen is stationary hour by hour.

Provisional (see the package): replaced at stage 4.
"""

from typing import Any

from mycelia_sdk import Context

from ._steps import root_arguments, run_step, script

NODE = {
    "id": "mycelia.october.spectra",
    "name": "Spectra and stability (October)",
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
        "step": {"type": "str", "default": "2.2", "label": "Step"},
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
    "La stessa misura vista in frequenza, in uV/sqrt(Hz), cioe' "
    "l'unita' del datasheet. Serve anche da controllo incrociato: "
    "se la pendenza letta nel tempo e quella letta in frequenza "
    "non concordano, una delle due misure e' sbagliata. Il "
    "pannello B dice se il preparato e' stazionario."
)


def run(
    inputs: dict[str, Any], params: dict[str, Any], ctx: Context
) -> dict[str, Any] | None:
    """Run the step's script and return its section (None if cancelled)."""
    base, arguments = root_arguments(inputs)
    section = run_step(
        ctx,
        params["step"],
        "Spettri e stabilita' ora per ora",
        EXPLANATION,
        [
            script("figura_spettri"),
            *arguments,
            "--salta-ore",
            str(float(params["skip_hours"])),
            "--dpi",
            params["dpi"],
        ],
        base,
        summary_name="spettri.json",
        figure_name="2_spettri.png",
    )
    return None if section is None else {"section": section}
