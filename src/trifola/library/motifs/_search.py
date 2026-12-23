# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The search shared by the motif nodes: profile, null, correction, occurrences.

At each length, the stretches whose k-th nearest neighbour is closest are
the candidate motifs, ranked (k is *Fewest occurrences* minus one). The same
search runs on copies of the series that keep what the null must keep (a
spectrum, an order of values within blocks) and lose the recurrences
themselves; the best candidate of the series is compared with the best of
each copy, the second with the second, and so on. Comparing with copies
searched the same way is what makes the test honest: the closest neighbours
of any series are close, and a template chosen as the best of the data
would always look rare elsewhere. The p values (how often a copy came as
close) are corrected together across lengths and ranks
(Benjamini-Hochberg): with many lengths and ranks, many copies are needed
for a p small enough to survive.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context
from trifola_sdk import wording as plain
from trifola_sdk.nulls import benjamini_hochberg

from ._profile import (
    lower_p,
    normalised,
    occurrences,
    overlap,
    prepare,
    profile,
    signature,
    top_motifs,
)

Surrogate = Callable[[np.random.Generator, int], np.ndarray]


def search(
    values: np.ndarray,
    piece: np.ndarray,
    lengths: list[int],
    mode: str,
    params: dict[str, Any],
    copy: Surrogate,
    rng: np.random.Generator,
    ctx: Context | None = None,
    label: str = "",
) -> list[dict[str, Any]]:
    """Every candidate motif with its p, q and, if significant, its occurrences."""
    found: list[dict[str, Any]] = []
    per_length = params["motifs_per_length"]
    k = max(params["fewest"] - 1, 1)
    for step, m in enumerate(lengths):
        if ctx is not None:
            ctx.check_cancelled()
            ctx.progress(step / len(lengths), f"{label}: length {m}")
        prepared = prepare(values, piece, m, mode)
        if prepared.valid.sum() < 4 * m:
            continue
        scores = profile(prepared, m, k)
        chosen = top_motifs(prepared, scores, m, k, per_length)
        if not chosen:
            continue
        null = np.full((params["surrogates"], per_length), np.nan)
        for s in range(params["surrogates"]):
            other = prepare(copy(rng, m), piece, m, mode)
            drawn = top_motifs(other, profile(other, m, k), m, k, per_length)
            for r, (_, _, d) in enumerate(drawn):
                null[s, r] = d
        for r, (i, members, d) in enumerate(chosen):
            found.append(
                {
                    "length": m,
                    "rank": r + 1,
                    "first": i,
                    "members": members,
                    "distance": d,
                    "distance_per_point": d / np.sqrt(m),
                    "null_median": float(np.nanmedian(null[:, r])),
                    "p": lower_p(d, null[:, r]),
                    "_prepared": prepared,
                }
            )
    if not found:
        return []
    p = np.array([f["p"] for f in found], dtype=float)
    q = np.full(len(p), np.nan)
    tested = np.isfinite(p)
    q[tested] = benjamini_hochberg(p[tested])
    for f, value in zip(found, q, strict=True):
        f["q"] = float(value)
        f["significant"] = bool(np.isfinite(value) and value <= params["alpha"])
    accepted: list[dict[str, Any]] = []
    order = sorted(
        (f for f in found if f["significant"]), key=lambda f: (f["q"], -f["length"])
    )
    for f in order:
        prepared = f["_prepared"]
        m = f["length"]
        # the template's k-th neighbour lies at its score: the radius reaches
        # at least as far, so that every member found is an occurrence; and
        # at least a twentieth of what chance gives, so that a motif repeated
        # exactly does not shrink it to rounding errors
        radius = max(
            params["radius"] * f["distance"],
            0.05 * f["null_median"],
            f["distance"] * (1 + 1e-9),
        )
        spots = occurrences(prepared, f["first"], radius, m)
        spans = [(k, k + m) for k, _ in spots]
        duplicate = False
        for kept in accepted:
            theirs = [(k, k + kept["length"]) for k, _ in kept["occurrences"]]
            shared = sum(
                any(overlap(a, b) * 2 >= min(a[1] - a[0], b[1] - b[0]) for b in theirs)
                for a in spans
            )
            if shared * 2 >= len(spans):
                duplicate = True
                f["duplicate_of"] = kept["motif"]
                break
        if duplicate:
            continue
        f["motif"] = len(accepted) + 1
        f["occurrences"] = spots
        f["signature"] = signature(
            prepared.x[f["first"] : f["first"] + m], mode
        ).tolist()
        f["template"] = prepared.x[f["first"] : f["first"] + m].tolist()
        f["normalised"] = normalised(prepared, f["first"]).tolist()
        f["radius"] = float(radius)
        f["floor"] = float(prepared.floor)
        accepted.append(f)
    for f in found:
        f.pop("_prepared", None)
    return found


def motifs_found(
    motifs: pd.DataFrame, channels: int, kind: str = "shape", kinds: str = ""
) -> str:
    """The headline of a search: how many motifs, where, how often they return."""
    if not len(motifs):
        return f"No {kind} recurs more often than chance would give"
    where = motifs["channel"].nunique()
    most = int(motifs["occurrences"].max())
    found = plain.counted(len(motifs), f"recurring {kind}", f"recurring {kinds}")
    return (
        f"{found} beyond chance in {plain.share(where, channels, 'channel')}; "
        + ("it" if len(motifs) == 1 else "the most frequent")
        + f" returns {plain.counted(most, 'time')}"
    )
