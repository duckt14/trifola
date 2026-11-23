"""Step 4.2 of the October analysis: the spectrogram of the hours.

Runs ``diagnostics/figura_spettrogramma.py``, unchanged, on the fruiting
body and the shorted input. It answers «does the activity come in waves?»,
with each frequency row divided by its own median in time, logarithmic
grouping and smoothing.

Provisional (see the package): replaced at stage 4.
"""

from typing import Any

from mycelia_sdk import Context

from ._steps import root_arguments, run_step, script

NODE = {
    "id": "mycelia.october.spectrogram",
    "name": "Spectrogram (October)",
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
    },
    "outputs": {"section": {"type": "ReportSection"}},
    "params": {
        "step": {"type": "str", "default": "4.2", "label": "Step"},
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
    "Risponde a «l'attivita' viene a ondate?». Ogni riga di "
    "frequenza e' divisa per la propria mediana nel tempo, con "
    "raggruppamento logaritmico e lisciatura: senza quei due "
    "passaggi ogni cella ha la varianza di un chi quadro a due "
    "gradi di liberta' e il contrasto misurato non distingue il "
    "segnale dal controllo."
)


def run(
    inputs: dict[str, Any], params: dict[str, Any], ctx: Context
) -> dict[str, Any] | None:
    """Run the step's script and return its section (None if cancelled)."""
    base, arguments = root_arguments(inputs, with_electrodes=False)
    section = run_step(
        ctx,
        params["step"],
        "Spettrogramma delle dieci ore",
        EXPLANATION,
        [
            script("figura_spettrogramma"),
            *arguments,
            "--salta-ore",
            float(params["skip_hours"]),
            "--dpi",
            params["dpi"],
        ],
        base,
        summary_name="spettrogramma.json",
        figure_name="4_spettrogramma.png",
    )
    return None if section is None else {"section": section}
