"""Step 2.1 of the October analysis: the noise figure (Allan deviation).

Runs ``diagnostics/figura_rumore.py``, unchanged. The slope of the Allan
curve says what kind of noise it is; from here come the instrument's noise
per sample and the ratio of specimen to instrument at each scale.

Provisional (see the package): replaced at stage 4.
"""

from typing import Any

from mycelia_sdk import Context

from ._steps import root_arguments, run_step, script

NODE = {
    "id": "mycelia.october.noise_figure",
    "name": "Noise figure (October)",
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
        "step": {"type": "str", "default": "2.1", "label": "Step"},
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
    "Misura come si riduce il rumore mediando su finestre sempre "
    "piu' lunghe. La pendenza di quella curva dice che tipo di "
    "rumore e': -0.5 bianco, 0 flicker 1/f, +0.5 cammino casuale. "
    "Da qui escono il rumore per campione dello strumento e il "
    "rapporto fra preparato e strumento alle varie scale."
)


def run(
    inputs: dict[str, Any], params: dict[str, Any], ctx: Context
) -> dict[str, Any] | None:
    """Run the step's script and return its section (None if cancelled)."""
    base, arguments = root_arguments(inputs)
    section = run_step(
        ctx,
        params["step"],
        "Figura del rumore (deviazione di Allan)",
        EXPLANATION,
        [
            script("figura_rumore"),
            *arguments,
            "--salta-ore",
            str(float(params["skip_hours"])),
            "--dpi",
            params["dpi"],
        ],
        base,
        summary_name="rumore.json",
        figure_name="1_rumore.png",
    )
    return None if section is None else {"section": section}
