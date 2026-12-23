# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Delays between channels: does activity travel across the organism?

When several electrodes record one organism, the same activity can reach
them at the same instant (an electrical coupling: interference, a moving
reference, crosstalk) or one after the other (something travelling through
the tissue). This node measures, for every pair of channels filtered to a
band, the cross-correlation as a function of the delay, and reports:

* **the delay of its peak** (``lag_s``, positive when the second channel
  follows the first) and the correlation there, against the correlation at
  zero delay;
* **whether the peak is more than chance**: the second channel is replaced
  by surrogates with its own power spectrum and random phases, segment by
  segment, and the largest correlation they reach at any delay is the null
  (empirical p, corrected over the pairs: guardrail ``fdr.default``). Slow
  signals correlate by chance far more than fast ones, and this null knows
  it;
* **its asymmetry**: an instantaneous common part gives a cross-correlation
  symmetric about zero; something travelling makes it lean to one side;
* **day after day** (with two days or more), whether the order of the
  channels stays the same (Spearman correlation between the days' orders);
* **the speed**, when the electrodes' positions are given (``positions``,
  in cm, one ``x,y`` per channel in their order, separated by ``;``).

A delay of zero, or below one sample, says coupling; a delay of minutes in
a coherent order says propagation. Removing the instantaneous common part
first (*Remove common mode*) leaves what travels: if the delays survive it,
they are not an artefact of the shared component.

Channels must share their sample times (recorded together), evenly spaced;
every step is taken inside segments.

Review of the station's ``propagation_analysis.py``: the measures are its
three (delay of the peak, asymmetry, coherence of the order over days),
with the band and the maximum delay as parameters; the null is a
phase-randomised surrogate made before filtering (the script shifted the
filtered channel circularly, across gaps: on slow signals that null is too
lenient, and its filter transients fell in the wrong places), the p values
are corrected over the pairs, and the speed comes from positions given by
the user.
"""

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from trifola_sdk import (
    Context,
    PowerResult,
    Problem,
    Recording,
    RecordingSet,
    Table,
    Verdict,
)
from trifola_sdk import wording as plain
from trifola_sdk.filters import bandpass, even_rate, segments_of
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import recording_from_arrays

NODE = {
    "id": "trifola.events.propagation",
    "name": "Propagation",
    "category": "Events",
    "summary": {
        "does": (
            "Measures delays between channels in a band: does "
            "activity travel through the organism?"
        ),
        "when": "With several electrodes on one organism.",
        "gives": (
            "A row per pair of channels with the delay, and whether it beats chance."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "knapp1976",
            "role": "background",
            "note": (
                "the delay between two sensors as the peak of their cross-correlation"
            ),
        },
        {
            "key": "butterworth1930",
            "role": "method",
            "note": "the band filter",
        },
        {
            "key": "kormylo1974",
            "role": "method",
            "note": (
                "the band filter applied forwards and backwards, without shifting "
                "the phase"
            ),
        },
        {
            "key": "theiler1992",
            "role": "method",
            "note": "surrogates with the second channel's spectrum and random phases",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "the p value from the surrogates, counting the observed pair",
        },
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across pairs of channels",
        },
        {
            "key": "spearman1904",
            "role": "method",
            "note": "whether the order of the channels stays the same from day to day",
        },
    ],
    "inputs": {"recordings": {"type": "RecordingSet", "label": "Channels"}},
    "outputs": {
        "pairs": {
            "type": "Table",
            "label": "Pair by pair",
            "description": (
                "One row per pair of channels: the delay between them, "
                "how strongly they are linked, and the speed if distances"
                " are known."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether activity reaches one channel after another, with"
                " a delay beyond chance."
            ),
            "answers": {
                "delayed coupling in k of n pairs": (
                    "Activity reaches one channel after"
                    " the other, with a delay beyond "
                    "chance."
                ),
                "instantaneous coupling in k of n pairs": (
                    "Channels move together, without a delay."
                ),
                "no coupling beyond chance": (
                    "No link between channels beyond chance."
                ),
            },
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "preset": {
            "type": "choice",
            "default": "custom",
            "choices": [
                "custom",
                "S. commune, fast (Adamatzky 2023)",
                "S. commune, slow (Adamatzky 2023)",
                "S. commune, very slow (Adamatzky 2023)",
            ],
            "fills": {
                "S. commune, fast (Adamatzky 2023)": {
                    "f_low_hz": 0.0033333333333333335,
                    "f_high_hz": 0.1,
                },
                "S. commune, slow (Adamatzky 2023)": {
                    "f_low_hz": 0.0001388888888888889,
                    "f_high_hz": 0.008333333333333333,
                },
                "S. commune, very slow (Adamatzky 2023)": {
                    "f_low_hz": 1.1574074074074073e-05,
                    "f_high_hz": 0.0005555555555555556,
                },
            },
            "label": "Band preset",
            "description": (
                "Bands known for an organism; choosing one fills in the "
                "band. Custom: set it yourself."
            ),
        },
        "f_low_hz": {
            "type": "float",
            "default": 0.0001388888888888889,
            "min": 0.0,
            "unit": "Hz",
            "label": "Band: lowest frequency",
            "description": (
                "The slowest frequency of the band, in hertz (one cycle "
                "every 1/f seconds)."
            ),
        },
        "f_high_hz": {
            "type": "float",
            "default": 0.008333333333333333,
            "min": 0.0,
            "unit": "Hz",
            "label": "Band: highest frequency",
            "description": "The fastest frequency of the band, in hertz.",
        },
        "max_lag_s": {
            "type": "float",
            "default": 1800.0,
            "min": 0.0,
            "unit": "s",
            "label": "Longest delay looked at",
            "description": "The longest delay between channels looked at.",
        },
        "permutations": {
            "type": "int",
            "default": 200,
            "min": 10,
            "label": "Surrogates for the null",
            "description": (
                "How many shuffled versions of the data make the chance "
                "to beat. More: a finer p value, a longer run."
            ),
        },
        "alpha": {
            "type": "float",
            "default": 0.05,
            "min": 0.0,
            "max": 1.0,
            "label": "Significance (after correction)",
            "description": (
                "How small the chance must be to call a result real: 0.05"
                " means less than one time in twenty by chance."
            ),
        },
        "fdr": {
            "type": "bool",
            "default": True,
            "label": "Correct for several pairs (Benjamini-Hochberg)",
            "description": (
                "With several tests at once, keep the share of false "
                "findings under the significance (Benjamini-Hochberg). "
                "Leave it on."
            ),
        },
        "positions": {
            "type": "str",
            "default": "",
            "label": "Electrode positions, cm (x,y; x,y; …)",
            "description": (
                "Where each electrode is, in cm, as x,y; x,y… in the "
                "order of the channels: gives the speed."
            ),
        },
    },
    "guardrails": ["fdr.default", "segments.declared"],
    "power_check": "power",
    "example": "example",
}


def ccf(
    x: np.ndarray, y: np.ndarray, pieces: list[np.ndarray], max_lag: int
) -> np.ndarray:
    """Normalised cross-correlation at lags -max_lag..max_lag, pooled over segments.

    At lag k it correlates x(t) with y(t + k): a positive peak lag means
    y follows x.
    """
    total = np.zeros(2 * max_lag + 1)
    weight = np.zeros(2 * max_lag + 1)
    for piece in pieces:
        a, b = x[piece], y[piece]
        keep = np.isfinite(a) & np.isfinite(b)
        if keep.sum() < 2 * max_lag + 10 or not keep.all():
            continue
        a = (a - a.mean()) / (a.std() or 1.0)
        b = (b - b.mean()) / (b.std() or 1.0)
        n = len(a)
        size = 1 << int(np.ceil(np.log2(2 * n)))
        full = np.fft.irfft(np.conj(np.fft.rfft(a, size)) * np.fft.rfft(b, size), size)
        lags = np.arange(-max_lag, max_lag + 1)
        values = full[lags % size]
        counts = n - np.abs(lags)
        total += values
        weight += counts
    return np.divide(total, weight, out=np.full_like(total, np.nan), where=weight > 0)


def phase_randomised(
    y: np.ndarray, pieces: list[np.ndarray], rng: np.random.Generator
) -> np.ndarray:
    """``y`` with each segment's power spectrum and random phases."""
    out = np.array(y, dtype=float)
    for piece in pieces:
        x = y[piece]
        if len(x) < 4 or not np.isfinite(x).all():
            continue
        spectrum = np.fft.rfft(x)
        phases = rng.uniform(0, 2 * np.pi, len(spectrum))
        phases[0] = np.angle(spectrum[0])
        if len(x) % 2 == 0:
            phases[-1] = np.angle(spectrum[-1])
        out[piece] = np.fft.irfft(np.abs(spectrum) * np.exp(1j * phases), n=len(x))
    return out


def pair(
    x: np.ndarray,
    y_raw: np.ndarray,
    band: Any,
    pieces: list[np.ndarray],
    max_lag: int,
    rate: float,
    permutations: int,
    rng: np.random.Generator,
) -> dict[str, float]:
    """One pair: delay of the peak, its significance, the asymmetry.

    ``x`` is the first channel filtered; ``y_raw`` the second as recorded,
    filtered by ``band`` here. The null replaces the second channel by
    surrogates with its power spectrum and random phases (Ebisuzaki 1997),
    made from the *raw* signal and filtered like it: slow, strongly
    autocorrelated signals correlate by chance far more than white noise,
    and a circular shift explores too few independent stretches of them;
    filtering after the surrogate keeps the filter's transients at the
    edges of the segments, which fall at the same instants on every
    channel.
    """
    curve = ccf(x, band(y_raw), pieces, max_lag)
    if not np.isfinite(curve).any():
        return {
            "lag_s": np.nan,
            "r_peak": np.nan,
            "r_zero": np.nan,
            "p": np.nan,
            "asymmetry": np.nan,
        }
    peak = int(np.nanargmax(np.abs(curve)))
    null = np.array(
        [
            np.nanmax(
                np.abs(
                    ccf(x, band(phase_randomised(y_raw, pieces, rng)), pieces, max_lag)
                )
            )
            for _ in range(permutations)
        ]
    )
    squared = np.nan_to_num(curve) ** 2
    after, before = squared[max_lag + 1 :].sum(), squared[:max_lag].sum()
    return {
        "lag_s": (peak - max_lag) / rate,
        "r_peak": float(curve[peak]),
        "r_zero": float(curve[max_lag]),
        "p": float((np.sum(null >= abs(curve[peak])) + 1) / (permutations + 1)),
        "asymmetry": float((after - before) / (after + before))
        if after + before
        else np.nan,
    }


def positions_of(text: str, count: int) -> np.ndarray | None:
    """Electrode positions (cm) from ``x,y; x,y; …``, one per channel."""
    if not text.strip():
        return None
    points = [p for p in text.split(";") if p.strip()]
    if len(points) != count:
        raise Problem(
            f"{len(points)} positions are given for {count} channels.",
            why="Each channel needs its position on the specimen, in the order "
            "of the channels.",
            fix="Give one position per channel.",
        )
    try:
        return np.array([[float(v) for v in p.split(",")] for p in points])
    except ValueError:
        raise Problem(
            f"The positions '{text}' cannot be read.",
            why="They are written as x,y pairs in centimetres, separated by "
            "semicolons.",
            fix="Write them like 0,0; 2,0; 4,1.",
        ) from None


def day_orders(
    channels: list[np.ndarray],
    t: np.ndarray,
    pieces: list[np.ndarray],
    max_lag: int,
    rate: float,
) -> tuple[int, float]:
    """Days with an order of the channels, and the mean Spearman between days."""
    day = np.floor((t - t[0]) / 86400).astype(int)
    orders = []
    for d in np.unique(day):
        inside = [p[day[p] == d] for p in pieces]
        inside = [p for p in inside if len(p) > 2 * max_lag + 10]
        if not inside:
            continue
        lags = [0.0]
        for other in channels[1:]:
            curve = ccf(channels[0], other, inside, max_lag)
            if not np.isfinite(curve).any():
                break
            lags.append((int(np.nanargmax(np.abs(curve))) - max_lag) / rate)
        if len(lags) == len(channels):
            orders.append(stats.rankdata(lags))
    if len(orders) < 2 or len(channels) < 3:
        return len(orders), float("nan")
    rhos = [
        stats.spearmanr(orders[i], orders[j])[0]
        for i in range(len(orders))
        for j in range(i + 1, len(orders))
    ]
    return len(orders), float(np.nanmean(rhos))


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Measure the delays of every pair of channels."""
    channels: list[Recording] = list(inputs["recordings"].recordings)
    if len(channels) < 2:
        raise Problem(
            "Fewer than two channels are linked.",
            why="A propagation is a delay from one place to another.",
            fix="Link at least two channels (Gather recordings).",
        )
    t = channels[0].column("t")
    for other in channels[1:]:
        if not np.array_equal(other.column("t"), t):
            raise Problem(
                f"{other.label} and {channels[0].label} do not share their "
                "sample times.",
                why="Delays between channels are measured sample by sample: only "
                "channels recorded together can be compared.",
                fix="Link channels of one session, sampled together.",
            )
    pairs_count = len(channels) * (len(channels) - 1) // 2
    ctx.guard(
        "fdr.default",
        params["fdr"] or pairs_count == 1,
        f"{pairs_count} pairs tested without correcting for their number",
    )
    rate = even_rate(t)
    pieces = segments_of(channels[0])
    max_lag = max(1, int(params["max_lag_s"] * rate))

    def band(values: np.ndarray) -> np.ndarray:
        return bandpass(values, rate, params["f_low_hz"], params["f_high_hz"], pieces)

    raw = [c.column("value_uv") for c in channels]
    filtered = [band(v) for v in raw]
    places = positions_of(params["positions"], len(channels))
    rng = np.random.default_rng(ctx.seed)
    rows: list[dict[str, Any]] = []
    for i in range(len(channels)):
        for j in range(i + 1, len(channels)):
            ctx.progress(
                len(rows) / pairs_count, f"{channels[i].label} and {channels[j].label}"
            )
            result = pair(
                filtered[i],
                raw[j],
                band,
                pieces,
                max_lag,
                rate,
                params["permutations"],
                rng,
            )
            distance = (
                float(np.linalg.norm(places[i] - places[j]))
                if places is not None
                else np.nan
            )
            rows.append(
                {
                    "first": channels[i].label,
                    "second": channels[j].label,
                    **result,
                    "distance_cm": distance,
                }
            )
    table = pd.DataFrame(rows)
    tested = table["p"].notna()
    table["q"] = np.nan
    if tested.any():
        p = table.loc[tested, "p"].to_numpy()
        table.loc[tested, "q"] = _bh(p) if params["fdr"] else p
    step = 1.0 / rate
    table["coupled"] = table["q"] < params["alpha"]
    table["delayed"] = table["coupled"] & (table["lag_s"].abs() > step)
    table["speed_cm_min"] = np.where(
        table["delayed"] & table["distance_cm"].notna(),
        table["distance_cm"] / (table["lag_s"].abs() / 60),
        np.nan,
    )
    days, order_rho = day_orders(filtered, t, pieces, max_lag, rate)
    delayed, coupled = int(table["delayed"].sum()), int(table["coupled"].sum())
    outcome = (
        f"delayed coupling in {delayed} of {len(table)} pair(s)"
        if delayed
        else f"instantaneous coupling in {coupled} of {len(table)} pair(s)"
        if coupled
        else "no coupling beyond chance"
    )
    in_words = (
        say(
            "delayed coupling in {count} of {pairs} pair(s)",
            count=delayed,
            pairs=len(table),
        )
        if delayed
        else say(
            "instantaneous coupling in {count} of {pairs} pair(s)",
            count=coupled,
            pairs=len(table),
        )
        if coupled
        else say("no coupling beyond chance")
    )
    verdict = Verdict(
        test="peak of the cross-correlation against phase-randomised surrogates",
        outcome=outcome,
        statistic=float(table["r_peak"].abs().max()) if tested.any() else None,
        p=float(table["q"].min()) if tested.any() else None,
        caveats=(),
        power_checked=True,
        correction="Benjamini-Hochberg" if params["fdr"] else "",
    )
    ctx.log(f"{outcome}; order over {days} day(s), Spearman {order_rho:.2f}")
    lag = float(table.loc[table["delayed"], "lag_s"].abs().median()) if delayed else 0
    ctx.headline(
        f"Activity reaches one channel after the other in {delayed} of "
        f"{plain.counted(len(table), 'pair')}, typically {plain.duration(lag)} apart"
        if delayed
        else f"Channels move together without delay in {coupled} of "
        f"{plain.counted(len(table), 'pair')}"
        if coupled
        else "No coupling between channels beyond chance "
        f"({plain.counted(len(table), 'pair')})"
    )
    paragraphs = [
        say(
            "Cross-correlation between {low:.3g} and {high:.3g} Hz, delays up to "
            "{lag:g} s, against {n} phase-randomised surrogates: {outcome}.",
            low=params["f_low_hz"],
            high=params["f_high_hz"],
            lag=params["max_lag_s"],
            n=params["permutations"],
            outcome=in_words,
        )
    ]
    for _, row in table.iterrows():
        paragraphs.append(
            say(
                "{first} and {second}: peak {r:.2f} at {lag:.4g} s (at zero {r0:.2f}; "
                "q = {q:.3g}); asymmetry {asym:.2f}.",
                first=row["first"],
                second=row["second"],
                r=row["r_peak"],
                lag=row["lag_s"],
                r0=row["r_zero"],
                q=row["q"],
                asym=row["asymmetry"],
            )
        )
    if np.isfinite(order_rho):
        paragraphs.append(
            say(
                "Over {days} days the order of the channels agrees from day to day "
                "with a mean Spearman correlation of {rho:.2f}.",
                days=days,
                rho=order_rho,
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Propagation between channels"),
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Propagation: pairs with a delay"),
                say("{delayed} of {pairs}", delayed=delayed, pairs=len(table)),
            )
        ],
        verdict=verdict,
        data={"days": days, "order_rho": order_rho},
    )
    return {
        "pairs": Table.of(
            table,
            {"lag_s": "s", "distance_cm": "cm", "speed_cm_min": "cm/min"},
            label="propagation",
        ),
        "verdict": verdict,
        "section": section,
    }


def _bh(p: np.ndarray) -> np.ndarray:
    n = len(p)
    order = np.argsort(p)
    ranked = p[order] * n / (np.arange(n) + 1)
    adjusted = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.clip(adjusted, 0, 1)
    return out


def travelling(
    delay_s: float, seed: int, hours: float = 12.0, shared: bool = True
) -> RecordingSet:
    """Three channels at one sample a second: one slow activity reaching each later."""
    rng = np.random.default_rng(seed)
    n = int(hours * 3600)
    t = np.arange(n, dtype=np.float64)
    source = (
        np.convolve(rng.normal(0, 1, n + 4000), np.ones(300) / 300, mode="same") * 40
    )
    channels = []
    for k in range(3):
        if shared:
            shift = int(k * delay_s)
            base = source[2000 - shift : 2000 - shift + n]
        else:
            base = (
                np.convolve(rng.normal(0, 1, n), np.ones(300) / 300, mode="same") * 40
            )
        channels.append(
            recording_from_arrays(t, base + rng.normal(0, 1, n), label=f"ch{k}")
        )
    return RecordingSet(tuple(channels))


def power(ctx: Context) -> PowerResult:
    """Five-minute delays found with their sign; independent channels left alone.

    At a 5% level one independent pair in twenty couples by chance: seven of
    the eight cases are required.
    """
    rng = np.random.default_rng(0)
    found = 0
    for seed in range(4):
        for shared in (True, False):
            channels = travelling(300.0, seed, 6.0, shared).recordings
            pieces = segments_of(channels[0])

            def band(
                values: np.ndarray, pieces: list[np.ndarray] = pieces
            ) -> np.ndarray:
                return bandpass(values, 1.0, 1 / 7200, 1 / 120, pieces)

            x = band(channels[0].column("value_uv"))
            result = pair(
                x, channels[1].column("value_uv"), band, pieces, 900, 1.0, 50, rng
            )
            if shared:
                found += int(result["p"] < 0.05 and abs(result["lag_s"] - 300) <= 5)
            else:
                found += int(result["p"] >= 0.05)
    return ctx.power_result(
        8, found, minimum=7, detail="a delay found with its sign, no coupling in noise"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Three channels in a row, 3 cm apart, the activity five minutes later at each."""
    return {"recordings": travelling(300.0, 1)}, {
        "permutations": 50,
        "positions": "0,0; 3,0; 6,0",
    }
