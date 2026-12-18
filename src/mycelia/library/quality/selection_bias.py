# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Does the choice of good blocks depend on the environment?

When blocks are kept or discarded for their quality, a later result about
the environment can be an effect of the choice: if humid hours were
discarded more often, the hours that remain are not a fair sample, and a
coupling found on them may measure which hours survive the filter, not how
the organism answers the weather. Run it before trusting any environmental
result built on selected blocks. (The monitoring station's multi-week
analysis found a coupling with humidity; this was the check that decided
whether it stood.)

Link the blocks of *Block quality* after *Environment at times* (so each
block has its readings). For each reading the node compares good blocks
with discarded ones (Mann-Whitney, no assumption of normality) and gives
the size of the difference as the common-language effect size: the chance
that a good block reads higher than a discarded one (0.5 = no difference).
The p values are corrected for the several readings (Benjamini-Hochberg).
With 100 days a small p can go with a negligible difference: the verdict
needs both a corrected p under 0.05 and an effect at least ``min_effect``
away from 0.5. When nothing is found, it says how large a difference the
blocks could have shown (80% power), so that "no bias" is never claimed
beyond what the data can tell.

It also asks two further questions: do the quality measures
(steps, spread) follow the weather (Spearman), and when did quality change
(the split of the series of log steps that best separates before from
after, with a permutation p)?

Review of the station's ``gating_audit.py``: blocks instead of days;
effect sizes and the correction for several readings kept, a power
statement added; the change point gets a permutation p instead of being
reported bare.
"""

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from mycelia_sdk import Context, PowerResult, Problem, Table, Verdict
from mycelia_sdk import wording as plain
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

NODE = {
    "id": "mycelia.quality.selection_bias",
    "name": "Selection bias",
    "category": "Quality",
    "summary": {
        "does": (
            "Checks whether the blocks kept were recorded in other "
            "conditions than those discarded."
        ),
        "when": (
            "After Block quality, before drawing conclusions from the good blocks only."
        ),
        "gives": "A comparison per reading, and whether the choice is biased.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "mann1947",
            "role": "method",
            "note": "good blocks against discarded ones, without assuming normality",
        },
        {
            "key": "mcgraw1992",
            "role": "method",
            "note": (
                "the common-language effect size: the chance that a good block reads "
                "higher"
            ),
        },
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across the several readings",
        },
        {
            "key": "spearman1904",
            "role": "method",
            "note": "whether the quality measures follow the weather",
        },
        {
            "key": "hinkley1970",
            "role": "adapted",
            "note": "the change point as the split that best separates two means",
        },
        {
            "key": "antoch2001",
            "role": "method",
            "note": "the p value of the change point by permutation",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "permutation p values that count the observed order",
        },
    ],
    "inputs": {
        "blocks": {
            "type": "Table",
            "label": "Blocks with the environment",
            "description": (
                "Blocks from Block quality with the environment beside "
                "them, from Environment at times."
            ),
        },
    },
    "outputs": {
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether the good blocks were recorded in other "
                "conditions than the discarded ones."
            ),
            "answers": {
                "biased on …": (
                    "The blocks kept differ in those "
                    "readings: results may hold only "
                    "for those conditions."
                ),
                "no bias found": "The blocks kept do not differ in their conditions.",
                "not tested": (
                    "Not tested: there was too little "
                    "to test (too few events, cycles or"
                    " windows)."
                ),
            },
        },
        "comparisons": {
            "type": "Table",
            "label": "Good against discarded",
            "description": (
                "One row per variable: good against discarded blocks, and"
                " whether the difference matters."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "min_effect": {
            "type": "float",
            "default": 0.1,
            "min": 0.0,
            "max": 0.5,
            "label": "Smallest difference that matters (away from 0.5)",
            "description": (
                "The smallest difference that matters, as a distance of "
                "the probability from 0.5."
            ),
        },
        "permutations": {
            "type": "int",
            "default": 500,
            "min": 0,
            "label": "Permutations for the change point",
            "description": (
                "How many shuffles test the change point of quality over time."
            ),
        },
    },
    "guardrails": ["power.checked"],
    "power_check": "power",
    "example": "example",
}

READINGS = ("temperature_c", "humidity_pct", "pressure_hpa", "light_lux")
ALPHA = 0.05
POWER = 0.8


def benjamini_hochberg(p: np.ndarray) -> np.ndarray:
    """Benjamini-Hochberg adjusted p values (q), in the order given."""
    p = np.asarray(p, dtype=float)
    n = len(p)
    if n == 0:
        return p
    order = np.argsort(p)
    ranked = p[order] * n / (np.arange(n) + 1)
    adjusted = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.minimum(adjusted, 1.0)
    return out


def detectable_effect(n_good: int, n_bad: int) -> float:
    """The common-language effect the two groups could show with 80% power.

    Normal approximation: a shift of ``(z_alpha/2 + z_power)·√(1/n₁ + 1/n₂)``
    standard deviations, turned into the chance that one reads higher.
    """
    if n_good < 2 or n_bad < 2:
        return float("nan")
    shift = (stats.norm.ppf(1 - ALPHA / 2) + stats.norm.ppf(POWER)) * np.sqrt(
        1 / n_good + 1 / n_bad
    )
    return float(stats.norm.cdf(shift / np.sqrt(2)))


def change_point(
    series: np.ndarray, permutations: int, seed: int
) -> tuple[int | None, float, float]:
    """Where a series best splits in two (index, size of the split, permutation p)."""
    n = len(series)
    if n < 20:
        return None, float("nan"), float("nan")
    lowest = max(5, n // 10)

    def best(values: np.ndarray) -> tuple[int, float]:
        cumulative = np.cumsum(values)
        total = cumulative[-1]
        k = np.arange(lowest, n - lowest)
        before = cumulative[k - 1] / k
        after = (total - cumulative[k - 1]) / (n - k)
        score = np.abs(after - before) * np.sqrt(k * (n - k) / n)
        i = int(np.argmax(score))
        return int(k[i]), float(score[i])

    split, score = best(series)
    if permutations <= 0:
        return split, score, float("nan")
    rng = np.random.default_rng(seed)
    larger = sum(best(rng.permutation(series))[1] >= score for _ in range(permutations))
    return split, score, (larger + 1) / (permutations + 1)


def compare(frame: pd.DataFrame, present: list[str], min_effect: float) -> pd.DataFrame:
    """Good against discarded blocks, reading by reading, BH-corrected."""
    good = frame["good"].astype(bool).to_numpy()
    rows = []
    for column in present:
        values = frame[column].to_numpy(float)
        a, b = values[good & np.isfinite(values)], values[~good & np.isfinite(values)]
        if len(a) < 3 or len(b) < 3:
            rows.append({"reading": column, "good": len(a), "discarded": len(b)})
            continue
        test = stats.mannwhitneyu(a, b, alternative="two-sided")
        rows.append(
            {
                "reading": column,
                "good": len(a),
                "discarded": len(b),
                "median_good": float(np.median(a)),
                "median_discarded": float(np.median(b)),
                "effect": float(test.statistic / (len(a) * len(b))),
                "p": float(test.pvalue),
                "detectable": detectable_effect(len(a), len(b)),
            }
        )
    table = pd.DataFrame(rows)
    for column in ("effect", "p", "q", "detectable", "median_good", "median_discarded"):
        if column not in table:
            table[column] = np.nan
    tested = table["p"].notna()
    if tested.any():
        table.loc[tested, "q"] = benjamini_hochberg(table.loc[tested, "p"].to_numpy())
    table["matters"] = (table["q"] < ALPHA) & (
        (table["effect"] - 0.5).abs() >= min_effect
    )
    return table


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Compare good and discarded blocks on every reading."""
    blocks: Table = inputs["blocks"]
    frame = blocks.data.to_pandas()
    if "good" not in frame:
        raise Problem(
            "These blocks do not come from Block quality.",
            why="The selection is read from the blocks judged good and bad.",
            fix="Link the Blocks output of Block quality.",
        )
    if "complete" in frame:
        frame = frame[frame["complete"]]
    present = [c for c in READINGS if c in frame and np.isfinite(frame[c]).sum() > 4]
    if not present:
        raise Problem(
            "The blocks have no environmental reading.",
            why="The node asks whether the blocks kept differ in their weather "
            "from those discarded.",
            fix="Link the blocks through Environment at times first.",
        )
    good = frame["good"].astype(bool).to_numpy()
    table = compare(frame, present, params["min_effect"])
    # do the quality measures follow the weather?
    links = []
    for measure in ("steps_per_hour", "sigma_ratio"):
        if measure not in frame:
            continue
        for column in present:
            ok = np.isfinite(frame[measure]) & np.isfinite(frame[column])
            varies = ok.sum() > 10 and np.ptp(frame.loc[ok, measure]) > 0
            if varies and np.ptp(frame.loc[ok, column]) > 0:
                rho, p = stats.spearmanr(frame.loc[ok, measure], frame.loc[ok, column])
                links.append(
                    {
                        "measure": measure,
                        "reading": column,
                        "rho": float(rho),
                        "p": float(p),
                    }
                )
    if links:
        q = benjamini_hochberg(np.array([item["p"] for item in links]))
        for item, value in zip(links, q, strict=True):
            item["q"] = float(value)
    # when did quality change?
    ordered = frame.sort_values("t_start")
    split, _score, p_split = change_point(
        np.log10(ordered["steps_per_hour"].to_numpy(float) + 1),
        params["permutations"],
        ctx.seed,
    )
    when = float(ordered["t_start"].iloc[split]) if split is not None else None
    tested = table.dropna(subset=["p"])
    biased = tested[tested["matters"]]
    if len(tested) == 0:
        outcome = "not tested"
    elif len(biased):
        outcome = "biased on " + ", ".join(biased["reading"])
    else:
        outcome = "no bias found"
    detectable = float(tested["detectable"].max()) if len(tested) else float("nan")
    power_ok = bool(len(tested)) and detectable - 0.5 <= params["min_effect"]
    if outcome == "no bias found":
        ctx.guard(
            "power.checked",
            power_ok,
            f"with these blocks only differences of {detectable:.2f} (against 0.5) "
            f"could be seen with 80% power; smaller ones may be there",
        )
    caveats = []
    if outcome == "no bias found" and not power_ok:
        caveats.append("inconclusive below the detectable difference")
    if p_split == p_split and p_split < ALPHA:
        caveats.append("quality changed during the recording")
    verdict = Verdict(
        test="Mann-Whitney, good against discarded blocks, BH-corrected",
        outcome=outcome,
        statistic=float(tested["effect"].sub(0.5).abs().max()) if len(tested) else None,
        p=float(tested["q"].min()) if len(tested) else None,
        caveats=tuple(caveats),
        power_checked=power_ok or bool(len(biased)),
        correction="Benjamini-Hochberg",
    )
    ctx.log(f"{blocks.label}: {outcome}; change point p = {p_split:.3g}")
    ctx.headline(
        "Not tested: too few blocks with readings"
        if len(tested) == 0
        else "The blocks kept differ from those discarded in "
        + plain.listing(plain.reading(r) for r in biased["reading"])
        + ": results may hold only for those conditions"
        if len(biased)
        else "The blocks kept do not differ in their conditions from those discarded"
        + ("" if power_ok else " (small differences could be missed)")
    )
    if len(tested) == 0:
        in_words = say("not tested")
    elif len(biased):
        in_words = say("biased on {readings}", readings=", ".join(biased["reading"]))
    else:
        in_words = say("no bias found")
    paragraphs = [
        say(
            "{good} good and {bad} discarded blocks compared on {readings}: {outcome}.",
            good=int(good.sum()),
            bad=int((~good).sum()),
            readings=", ".join(present),
            outcome=in_words,
        )
    ]
    for _, row in tested.iterrows():
        paragraphs.append(
            say(
                "{reading}: median {a:.4g} in good blocks, {b:.4g} in discarded "
                "ones; a good block reads higher with probability {effect:.2f} "
                "(q = {q:.3g}).",
                reading=row["reading"],
                a=row["median_good"],
                b=row["median_discarded"],
                effect=row["effect"],
                q=row["q"],
            )
        )
    if outcome == "no bias found":
        paragraphs.append(
            say(
                "With these blocks, differences beyond {d:.2f} would have been seen "
                "with 80% power.",
                d=detectable,
            )
        )
    if when is not None:
        paragraphs.append(
            say(
                "The steps change most at {when:.0f} s on the recording's clock "
                "(permutation p = {p:.3g}).",
                when=when,
                p=p_split,
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Selection bias of the quality blocks: {label}", label=blocks.label),
        subject=blocks.label,
        paragraphs=paragraphs,
        numbers=[number(say("Selection bias"), in_words, key=True)],
        verdict=verdict,
        data={"links": links, "change_point_t": when, "change_point_p": p_split},
    )
    return {
        "verdict": verdict,
        "comparisons": Table.of(table, label=blocks.label),
        "section": section,
    }


def blocks_with(bias: float, seed: int, n: int = 300) -> pd.DataFrame:
    """Blocks where the chance of failing grows with humidity by ``bias``."""
    rng = np.random.default_rng(seed)
    humidity = rng.uniform(50, 100, n)
    good = rng.uniform(0, 1, n) > 0.3 + bias * (humidity - 75) / 50
    return pd.DataFrame(
        {
            "t_start": np.arange(n) * 1800.0,
            "good": good,
            "humidity_pct": humidity,
            "temperature_c": rng.normal(8, 3, n),
        }
    )


def power(ctx: Context) -> PowerResult:
    """Ten biased block sets must be found biased; ten fair ones must not."""
    found = 0
    for seed in range(10):
        biased = compare(blocks_with(1.2, seed), ["humidity_pct", "temperature_c"], 0.1)
        found += int(biased["matters"].any())
        fair = compare(
            blocks_with(0.0, 100 + seed), ["humidity_pct", "temperature_c"], 0.1
        )
        found += int(not fair["matters"].any())
    return ctx.power_result(
        20, found, minimum=18, detail="biased sets found, fair ones not"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two hundred blocks where humid blocks fail more often."""
    rng = np.random.default_rng(7)
    n = 200
    humidity = rng.uniform(50, 100, n)
    good = rng.uniform(0, 1, n) > (humidity - 50) / 70
    frame = pd.DataFrame(
        {
            "t_start": np.arange(n) * 1800.0,
            "t_end": np.arange(n) * 1800.0 + 1800,
            "complete": True,
            "good": good,
            "steps_per_hour": np.where(good, 2.0, 60.0) + rng.uniform(0, 1, n),
            "sigma_ratio": rng.uniform(0.5, 2, n),
            "temperature_c": rng.normal(8, 3, n),
            "humidity_pct": humidity,
        }
    )
    return {"blocks": Table.of(frame, label="example")}, {"permutations": 100}
