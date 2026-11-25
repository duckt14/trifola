"""How far the specimen rises above the instrument, scale by scale.

Divides the specimen's deviation by the instrument's (a shorted input) at
every window length both curves have. The ratio at the shortest scale says
how much the specimen adds to the instrument's own noise; at the longest,
how much its slow wandering exceeds the instrument's.
"""

from typing import Any

import pandas as pd

from mycelia_sdk import AllanCurve, Context, Table

NODE = {
    "id": "mycelia.noise.over_instrument",
    "name": "Specimen over instrument",
    "category": "Noise",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "specimen": {"type": "AllanCurve", "label": "Specimen"},
        "instrument": {"type": "AllanCurve", "label": "Instrument (shorted input)"},
    },
    "outputs": {"ratios": {"type": "Table", "label": "Ratios by scale"}},
    "params": {},
    "requires": ["pandas"],
    "guardrails": ["transient.same"],
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """One row per common scale."""
    specimen: AllanCurve = inputs["specimen"]
    instrument: AllanCurve = inputs["instrument"]
    a = dict(zip(specimen.column("tau_s"), specimen.column("adev"), strict=True))
    b = dict(zip(instrument.column("tau_s"), instrument.column("adev"), strict=True))
    common = sorted(set(a) & set(b))
    if not common:
        raise ValueError("the two curves share no window length")
    discarded = (
        specimen.meta.get("discarded_s", 0.0),
        instrument.meta.get("discarded_s", 0.0),
    )
    # a shorted input has no electrode to settle: discarding nothing from it
    # is right, so the rule applies between recordings that both have one
    if "shorted input" not in (specimen.meta.get("role"), instrument.meta.get("role")):
        ctx.guard(
            "transient.same",
            discarded[0] == discarded[1],
            f"{specimen.label} lost {discarded[0] / 3600:.2f} h, "
            f"{instrument.label} {discarded[1] / 3600:.2f} h",
        )
    frame = pd.DataFrame(
        {
            "tau_s": common,
            "specimen_uv": [a[k] for k in common],
            "instrument_uv": [b[k] for k in common],
            "ratio": [a[k] / b[k] for k in common],
        }
    )
    ctx.log(
        f"{specimen.label} over {instrument.label}: "
        f"{a[common[0]] / b[common[0]]:.1f}x at {common[0]:g} s, "
        f"{a[common[-1]] / b[common[-1]]:.1f}x at {common[-1]:g} s"
    )
    return {
        "ratios": Table.of(
            frame, {"tau_s": "s", "specimen_uv": "uV", "instrument_uv": "uV"}
        )
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A specimen ten times the instrument."""
    one = AllanCurve.of({"tau_s": [5.0, 10.0], "adev": [1.0, 0.8]}, label="specimen")
    two = AllanCurve.of(
        {"tau_s": [5.0, 10.0], "adev": [0.1, 0.07]},
        label="shorted",
        role="shorted input",
    )
    return {"specimen": one, "instrument": two}, {}
