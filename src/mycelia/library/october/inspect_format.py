"""Step 1.1-1.3 of the October analysis: inspect the format of a recording.

Runs ``registratore/ispeziona.py``, unchanged. It reads the raw files and
recognises their unit from the data themselves: a file read in the wrong
unit shifts everything by a factor of a million.

Provisional (see the package): replaced at stage 4.
"""

from typing import Any

from mycelia_sdk import Context

from ._steps import INSPECT, roots, run_step

NODE = {
    "id": "mycelia.october.inspect_format",
    "name": "Inspect format (October)",
    "category": "October (provisional)",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"recording": {"type": "mycelia.october.RawFolder"}},
    "outputs": {"section": {"type": "ReportSection"}},
    "params": {"step": {"type": "str", "default": "1.1", "label": "Step"}},
    "requires": ["numpy", "pandas"],
}

EXPLANATION = (
    "Legge i file grezzi e riconosce l'unita' di misura dai dati "
    "stessi. Un file interpretato nell'unita' sbagliata sposta "
    "tutto di un fattore un milione, e nessuna analisi successiva "
    "se ne accorge."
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
        f"Ispezione del formato — {name}",
        EXPLANATION,
        [INSPECT, "--radice", relative[name]],
        base,
        summary_name=f"ispeziona_{name}.json",
    )
    return None if section is None else {"section": section}
