"""Steps 3.3 and 3.4 of the October analysis: counting pulses.

Runs ``diagnostics/anomalie.py --soglia-locale``, unchanged. In ``local``
mode each recording has its own threshold (step 3.3). In ``common`` mode
(step 3.4) every recording gets the same threshold in microvolts: the one
step 3.3 suggested, linked here, or the one given. Comparing counts made at
different thresholds is the mistake that once reversed a conclusion.

Provisional (see the package): replaced at stage 4.
"""

from typing import Any

from mycelia_sdk import Context

from ._steps import root_arguments, run_step, script, skipped, summary

NODE = {
    "id": "mycelia.october.pulse_count",
    "name": "Pulse count (October)",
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
        "local_count": {
            "type": "ReportSection",
            "optional": True,
            "label": "Count with local threshold (step 3.3)",
        },
    },
    "outputs": {"section": {"type": "ReportSection"}},
    "params": {
        "step": {"type": "str", "default": "3.3", "label": "Step"},
        "mode": {
            "type": "choice",
            "default": "local",
            "choices": ["local", "common"],
            "label": "Threshold",
        },
        "skip_hours": {
            "type": "float",
            "default": 1.0,
            "min": 0.0,
            "unit": "h",
            "label": "Hours discarded at the start",
        },
        "threshold_uv": {
            "type": "float",
            "default": None,
            "min": 0.0,
            "unit": "uV",
            "label": "Common threshold (empty: from step 3.3)",
        },
        "clean": {
            "type": "bool",
            "default": False,
            "label": "Also write copies without pulses",
        },
    },
    "requires": ["numpy", "pandas", "scipy"],
}

LOCAL = (
    "Conta gli impulsi nelle tre registrazioni e li confronta. La "
    "soglia segue la dispersione dei dieci minuti attorno a ogni "
    "punto: con una soglia unica per tutta la registrazione, dove la "
    "deriva e' episodica il test conta la deriva come impulsi. Fa due "
    "passate, una sugli impulsi brevi e una sugli eventi lenti, perche' "
    "la mediana mobile insegue gli eventi lenti e da sola non li "
    "vedrebbe."
)

COMMON = (
    "Rifa' il confronto imponendo a tutte le registrazioni la stessa "
    "soglia in microvolt, quella del carpoforo. Confrontare conteggi "
    "ottenuti a soglie diverse e' l'errore che in questo progetto ha "
    "gia' invertito una conclusione una volta."
)


def run(
    inputs: dict[str, Any], params: dict[str, Any], ctx: Context
) -> dict[str, Any] | None:
    """Run the step's script and return its section (None if cancelled)."""
    base, arguments = root_arguments(inputs)
    command = [
        script("anomalie"),
        *arguments,
        "--salta-ore",
        float(params["skip_hours"]),
        "--soglia-locale",
    ]
    if params["mode"] == "local":
        section = run_step(
            ctx,
            params["step"],
            "Conteggio a confronto, con soglia locale",
            LOCAL,
            command,
            base,
            summary_name="anomalie.json",
        )
        return None if section is None else {"section": section}
    threshold = params["threshold_uv"] or summary(inputs.get("local_count")).get(
        "soglia_comune_suggerita_uV"
    )
    title = "Conteggio alla stessa ampiezza" + (
        f" ({threshold:.2f} uV)" if threshold else ""
    )
    if not threshold:
        return {
            "section": skipped(
                params["step"],
                title,
                COMMON,
                "il passo 3.3 non ha prodotto una soglia da imporre",
            )
        }
    command += ["--soglia-uv", threshold]
    if params["clean"]:
        command.append("--pulisci")
    section = run_step(
        ctx,
        params["step"],
        title,
        COMMON,
        command,
        base,
        summary_name="anomalie_scala_comune.json",
    )
    return None if section is None else {"section": section}
