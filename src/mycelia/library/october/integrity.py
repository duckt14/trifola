"""Step 1.4-1.6 of the October analysis: integrity of a recording.

Runs ``diagnostics/integrita_registrazione.py``, unchanged: the sample
counter before sorting, the longest continuous stretch, and whether events
crowd at the edges of gaps (then they are resumptions, not events).

Provisional (see the package): replaced at stage 4.
"""

from typing import Any

from mycelia_sdk import Context

from ._steps import roots, run_step, script

NODE = {
    "id": "mycelia.october.integrity",
    "name": "Recording integrity (October)",
    "category": "October (provisional)",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"recording": {"type": "mycelia.october.RawFolder"}},
    "outputs": {"section": {"type": "ReportSection"}},
    "params": {
        "step": {"type": "str", "default": "1.4", "label": "Step"},
        "skip_hours": {
            "type": "float",
            "default": 1.0,
            "min": 0.0,
            "unit": "h",
            "label": "Hours discarded at the start",
        },
    },
    "requires": ["numpy", "pandas"],
}

EXPLANATION = (
    "Controlla il contatore dei campioni prima di ordinarli, misura "
    "il tratto continuo piu' lungo e verifica se gli eventi si "
    "addensano ai bordi dei buchi: in quel caso non sono eventi, "
    "sono la ripresa dopo un'interruzione."
)


def run(
    inputs: dict[str, Any], params: dict[str, Any], ctx: Context
) -> dict[str, Any] | None:
    """Run the step's script and return its section (None if cancelled)."""
    recording = inputs["recording"]
    name = recording.content["name"]
    base, relative = roots(recording)
    section = run_step(
        ctx,
        params["step"],
        f"Integrita' della registrazione — {name}",
        EXPLANATION,
        [
            script("integrita_registrazione"),
            "--raw-root",
            relative[name],
            "--salta-ore",
            float(params["skip_hours"]),
        ],
        base,
        summary_name=f"integrita_{name}.json",
    )
    return None if section is None else {"section": section}
