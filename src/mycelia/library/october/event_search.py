"""Step 3.2 of the October analysis: the event search, at the scanned scale.

Runs ``diagnostics/eventi_rapidi.py``, unchanged, with the window the scan
of step 3.1 suggested (or the one given here). As ``analisi_completa`` did,
it says so when the window is a fallback or rests on a weak suggestion.

Provisional (see the package): replaced at stage 4.
"""

from typing import Any

from mycelia_sdk import Context

from ._steps import roots, run_step, script, summary

NODE = {
    "id": "mycelia.october.event_search",
    "name": "Event search (October)",
    "category": "October (provisional)",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "fruiting_body": {
            "type": "mycelia.october.RawFolder",
            "label": "Fruiting body (carpoforo)",
        },
        "scan": {
            "type": "ReportSection",
            "optional": True,
            "label": "Scale scan (step 3.1)",
        },
    },
    "outputs": {"section": {"type": "ReportSection"}},
    "params": {
        "step": {"type": "str", "default": "3.2", "label": "Step"},
        "skip_hours": {
            "type": "float",
            "default": 1.0,
            "min": 0.0,
            "unit": "h",
            "label": "Hours discarded at the start",
        },
        "window_s": {
            "type": "float",
            "default": None,
            "min": 0.1,
            "unit": "s",
            "label": "Window (empty: from the scan)",
        },
    },
    "requires": ["numpy", "pandas", "matplotlib"],
}

EXPLANATION = (
    "Confronta le mediane di due finestre adiacenti, dopo aver tolto "
    "la deriva e stimato la dispersione dal primo quartile dei "
    "residui: senza queste due precauzioni la deriva gonfia la soglia "
    "e gli eventi veri spariscono. Dice anche se il segnale torna alla "
    "linea di base, che e' cio' che separa un impulso da uno "
    "spostamento del contatto."
)


def run(
    inputs: dict[str, Any], params: dict[str, Any], ctx: Context
) -> dict[str, Any] | None:
    """Run the step's script and return its section (None if cancelled)."""
    scanned = summary(inputs.get("scan"))
    window = params["window_s"] or scanned.get("finestra_consigliata_s")
    from_scan = (
        params["window_s"] is None and scanned.get("finestra_consigliata_s") is not None
    )
    if window is None:
        window = 30.0
    explanation = (
        EXPLANATION
        + (
            ""
            if from_scan
            else "  ATTENZIONE: la finestra non viene dalla scansione ma e' un "
            "valore di comodo, perche' la scansione non ha suggerito nulla."
        )
        + (
            "  ATTENZIONE: la scansione ha suggerito questa scala, ma su "
            "conteggi troppo piccoli perche' risulti migliore delle altre "
            "credibili: e' un punto di partenza, non una scelta "
            "dimostrata."
            if from_scan and scanned.get("suggerimento_debole")
            else ""
        )
    )
    recording = inputs["fruiting_body"]
    base, relative = roots(recording)
    work = ctx.workdir / "lavoro"
    section = run_step(
        ctx,
        params["step"],
        f"Ricerca degli eventi su finestre di {window:.0f} s",
        explanation,
        [
            script("eventi_rapidi"),
            "--raw-root",
            relative[recording.content["name"]],
            "--salta-ore",
            float(params["skip_hours"]),
            "--finestra-s",
            window,
            "--out-root",
            work,
        ],
        base,
        summary_name="eventi.json",
    )
    return None if section is None else {"section": section}
