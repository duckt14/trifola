# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Are there separate states, or a continuum? Classes, put to four tests.

Clustering always returns classes, whatever the data: asked for four, it
cuts four pieces out of a single cloud. This node looks for classes of the
windows' feature vectors (from *State features*) with *k* from *Fewest
classes* to *Most classes*, and believes a partition only if it passes
four tests:

1. **separation**: its silhouette beats that of the same features drawn
   from one Gaussian cloud with the same correlations (*Null clouds*): a
   continuum cut into pieces has a silhouette too, and only more counts.
   The p value is the normal tail of the clouds' silhouettes, corrected for
   the number of *k* tried (Bonferroni);
2. **stability**: clustering resampled windows gives the same classes
   (adjusted Rand index over *Resamplings*);
3. **size**: every class holds at least *Smallest class* of the windows;
   below that, a class is a group of outliers (outliers recur everywhere,
   so they pass the other tests);
4. **recurrence**: each class appears through the recording, not in one
   stretch of it: its windows are no more concentrated in time than the
   same labels shuffled. A class that appears only in March is not a state
   of the organism: it is March.

Scores that are too good with unbalanced classes (stability above 0.95,
one class over 80% of the windows) are flagged, not celebrated (guardrail
``state.suspicious``): separating a few extreme points from a dense cloud
is trivially stable and trivially separable.

The features are first turned into normal scores (their ranks mapped onto
a normal curve), so that every feature counts alike in the distance and no
long tail (kurtosis, typically) dominates it. By default the spectral
shape is used (shares and ratios of bands, spectral slope): features
without units, untouched by a changing gain.

Among the partitions that pass, the one that beats a single cloud by the
widest margin is chosen (the raw silhouette favours two classes).

**The answer may be: a continuum.** When no *k* passes, the verdict says
so, and the *State index* is the description to use.

Review of the station's ``state_classes.py`` (v2): the rank transform, the
four validations and the warning on scores too good are its corrections of
its own first version. Added: a null for separation (the station read
silhouettes of 0.32-0.45 without one), and recurrence measured against
shuffled labels rather than read from a table.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, PowerResult, Problem, Table, Verdict
from mycelia_sdk.clusters import adjusted_rand, silhouette_of
from mycelia_sdk.nulls import empirical_p
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._features import feature_columns, features_of, normal_scores

NODE = {
    "id": "mycelia.states.state_classes",
    "name": "State classes",
    "category": "States",
    "summary": {
        "does": (
            "Asks whether the activity falls into separate states or a continuum."
        ),
        "when": "After State features, to look for distinct states.",
        "gives": (
            "Each window's class, what each class looks like, and "
            "whether they are distinct."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "lloyd1982",
            "role": "method",
            "note": "the classes by k-means",
        },
        {
            "key": "rousseeuw1987",
            "role": "method",
            "note": "the silhouette, against one Gaussian cloud",
        },
        {
            "key": "hubert1985",
            "role": "method",
            "note": "the adjusted Rand index of resampled windows",
        },
        {
            "key": "dunn1961",
            "role": "method",
            "note": "the correction across the numbers of classes tried",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "the p value of recurrence against shuffled labels",
        },
    ],
    "inputs": {
        "features": {
            "type": "Table",
            "label": "State features",
            "description": "State features window by window, from State features.",
        }
    },
    "outputs": {
        "classes": {
            "type": "Table",
            "label": "Window by window",
            "description": "One row per window: the class it belongs to.",
        },
        "partitions": {
            "type": "Table",
            "label": "k by k",
            "description": "Every number of classes tried, with the four tests.",
        },
        "profiles": {
            "type": "Table",
            "label": "Class profiles",
            "description": "One row per class: what it looks like on average.",
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": "Whether there are distinct states or a continuum.",
            "answers": {
                "k recurrent states": (
                    "k distinct states, more distinct than random clouds would be."
                ),
                "a continuum, not classes": (
                    "A continuum of states, not distinct classes."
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
        "features": {
            "type": "str",
            "default": "",
            "label": "Features, separated by commas (empty: the spectral shape)",
            "description": (
                "Which features to use, separated by commas; empty: the "
                "shape of the spectrum."
            ),
        },
        "k_min": {
            "type": "int",
            "default": 2,
            "min": 2,
            "max": 20,
            "label": "Fewest classes",
            "description": "The fewest classes tried.",
        },
        "k_max": {
            "type": "int",
            "default": 6,
            "min": 2,
            "max": 20,
            "label": "Most classes",
            "description": "The most classes tried.",
        },
        "min_share": {
            "type": "float",
            "default": 0.05,
            "min": 0.0,
            "max": 0.5,
            "label": "Smallest class",
            "description": "The smallest share of windows a class may hold.",
        },
        "resamplings": {
            "type": "int",
            "default": 30,
            "min": 2,
            "label": "Resamplings",
            "description": (
                "How many resamplings check that the classes stay the same."
            ),
        },
        "null_clouds": {
            "type": "int",
            "default": 30,
            "min": 0,
            "label": "Null clouds",
            "description": "How many random clouds make the chance to beat.",
        },
        "min_stability": {
            "type": "float",
            "default": 0.6,
            "min": 0.0,
            "max": 1.0,
            "label": "Least stability (adjusted Rand)",
            "description": (
                "Classes must come back at least this alike on resampling."
            ),
        },
        "time_blocks": {
            "type": "int",
            "default": 10,
            "min": 2,
            "label": "Stretches of time for recurrence",
            "description": (
                "Into how many stretches of time the windows are cut to "
                "test recurrence."
            ),
        },
        "alpha": {
            "type": "float",
            "default": 0.05,
            "min": 0.0,
            "max": 1.0,
            "label": "Significance",
            "description": (
                "How small the chance must be to call a result real: 0.05"
                " means less than one time in twenty by chance."
            ),
        },
    },
    "guardrails": ["state.suspicious"],
    "power_check": "power",
    "example": "example",
}

SAMPLE = 1500
"""Windows used at most for a silhouette."""


def kmeans(
    x: np.ndarray, k: int, rng: np.random.Generator, starts: int = 5
) -> tuple[np.ndarray, np.ndarray, float]:
    """k-means with k-means++ starts: labels, centres, within-class sum of squares."""
    best: tuple[np.ndarray, np.ndarray, float] | None = None
    for _ in range(starts):
        centres = [x[rng.integers(len(x))]]
        for _ in range(1, k):
            d2 = np.min(
                ((x[:, None, :] - np.array(centres)[None]) ** 2).sum(-1), axis=1
            )
            total = d2.sum()
            pick = (
                rng.choice(len(x), p=d2 / total) if total > 0 else rng.integers(len(x))
            )
            centres.append(x[pick])
        c = np.array(centres)
        labels = np.zeros(len(x), dtype=int)
        for _ in range(100):
            d2 = ((x[:, None, :] - c[None]) ** 2).sum(-1)
            new = np.argmin(d2, axis=1)
            if (new == labels).all() and _ > 0:
                break
            labels = new
            for j in range(k):
                if (labels == j).any():
                    c[j] = x[labels == j].mean(axis=0)
        inertia = float(((x - c[labels]) ** 2).sum())
        if best is None or inertia < best[2]:
            best = (labels.copy(), c.copy(), inertia)
    assert best is not None
    return best


def silhouette(x: np.ndarray, labels: np.ndarray, rng: np.random.Generator) -> float:
    """Mean silhouette, on a sample of windows when there are many."""
    if len(set(labels)) < 2:
        return float("nan")
    pick = (
        rng.choice(len(x), SAMPLE, replace=False)
        if len(x) > SAMPLE
        else np.arange(len(x))
    )
    xs, ls = x[pick], labels[pick]
    distance = np.sqrt(((xs[:, None, :] - xs[None]) ** 2).sum(-1))
    return silhouette_of(distance, ls)


def concentration(labels: np.ndarray, blocks: np.ndarray) -> float:
    """How unevenly the classes spread over stretches of time (0: evenly).

    For each class, the share of its windows in each stretch, compared with
    the share of all windows there (total variation distance), averaged
    over classes weighted by size.
    """
    overall = np.bincount(blocks, minlength=blocks.max() + 1) / len(blocks)
    out = 0.0
    for c in np.unique(labels):
        mine = blocks[labels == c]
        share = np.bincount(mine, minlength=len(overall)) / len(mine)
        out += len(mine) / len(labels) * 0.5 * np.abs(share - overall).sum()
    return float(out)


def separation_p(score: float, null: np.ndarray) -> float:
    """How likely a single cloud reaches the silhouette: normal tail of its nulls.

    The silhouettes of the null clouds are near-normal; their tail gives p
    values finer than the few clouds could count, as the correction across
    several k needs.
    """
    from scipy import stats

    spread = float(np.std(null, ddof=1)) if len(null) > 2 else 0.0
    if spread <= 0:
        return 1.0 if score <= float(np.mean(null)) else 0.0
    return float(stats.norm.sf((score - float(np.mean(null))) / spread))


def null_cloud(x: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """A single Gaussian cloud with the features' correlations: a continuum."""
    covariance = np.cov(x, rowvar=False)
    return np.asarray(rng.multivariate_normal(np.zeros(x.shape[1]), covariance, len(x)))


def examine(
    x: np.ndarray, times: np.ndarray, params: dict[str, Any], rng: np.random.Generator
) -> tuple[pd.DataFrame, dict[int, np.ndarray]]:
    """Every k: separation against null clouds, stability, size, recurrence."""
    order = np.argsort(np.argsort(times))
    blocks = np.minimum(
        order * params["time_blocks"] // len(times), params["time_blocks"] - 1
    )
    rows, labellings = [], {}
    clouds = [null_cloud(x, rng) for _ in range(params["null_clouds"])]
    for k in range(params["k_min"], params["k_max"] + 1):
        if k >= len(x):
            break
        labels, _, _ = kmeans(x, k, rng)
        labellings[k] = labels
        score = silhouette(x, labels, rng)
        null = [silhouette(c, kmeans(c, k, rng, starts=2)[0], rng) for c in clouds]
        stabilities = []
        for _ in range(params["resamplings"]):
            pick = rng.choice(len(x), int(0.8 * len(x)), replace=False)
            _, centres, _ = kmeans(x[pick], k, rng, starts=2)
            relabelled = np.argmin(
                ((x[:, None, :] - centres[None]) ** 2).sum(-1), axis=1
            )
            stabilities.append(adjusted_rand(labels, relabelled))
        shares = np.bincount(labels, minlength=k) / len(labels)
        spread = concentration(labels, blocks)
        shuffled = [concentration(rng.permutation(labels), blocks) for _ in range(200)]
        rows.append(
            {
                "k": k,
                "silhouette": score,
                "null_p95": float(np.percentile(null, 95)) if null else np.nan,
                "separation_p": separation_p(score, np.asarray(null))
                if null
                else np.nan,
                "stability": float(np.median(stabilities)),
                "smallest_share": float(shares.min()),
                "largest_share": float(shares.max()),
                "time_concentration": spread,
                "concentration_p": empirical_p(spread, np.asarray(shuffled)),
            }
        )
    table = pd.DataFrame(rows)
    # several k are tried: their separation is corrected for their number
    table["separated"] = table["separation_p"] < params["alpha"] / len(table)
    table["margin"] = table["silhouette"] - table["null_p95"]
    table["stable"] = table["stability"] >= params["min_stability"]
    table["large_enough"] = table["smallest_share"] >= params["min_share"]
    table["recurrent"] = table["concentration_p"] >= params["alpha"]
    table["valid"] = table[["separated", "stable", "large_enough", "recurrent"]].all(
        axis=1
    )
    table["suspicious"] = (table["stability"] > 0.95) & (table["largest_share"] > 0.8)
    return table, labellings


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Look for classes, and test them."""
    table: Table = inputs["features"]
    frame = features_of(table)
    names = feature_columns(frame, params["features"], table.meta)
    complete = frame.dropna(subset=names).reset_index(drop=True)
    if params["k_max"] < params["k_min"]:
        raise Problem(
            "Most classes is smaller than Fewest classes.",
            why="The node tries every number of classes between the two.",
            fix="Make Most classes at least as large as Fewest classes.",
        )
    if len(complete) < 20 * params["k_max"]:
        raise Problem(
            f"{len(complete)} complete windows are too few to test up to "
            f"{params['k_max']} classes.",
            why="Each class needs about twenty windows to be told from chance.",
            fix="Lower Most classes, or use a longer recording (or shorter windows).",
        )
    x = normal_scores(complete[names].to_numpy(float))
    rng = np.random.default_rng(ctx.seed)
    partitions, labellings = examine(x, complete["t"].to_numpy(float), params, rng)
    for _, row in partitions[partitions["suspicious"]].iterrows():
        ctx.guard(
            "state.suspicious",
            False,
            f"k = {int(row['k'])}: stability {row['stability']:.2f} with one class "
            f"holding {row['largest_share']:.0%}: the small classes are likely "
            "outliers",
        )
    valid = partitions[partitions["valid"] & ~partitions["suspicious"]]
    # the k that beats a single cloud by the widest margin
    best = (
        int(valid.sort_values("margin", ascending=False)["k"].iloc[0])
        if len(valid)
        else 0
    )
    outcome = f"{best} recurrent states" if best else "a continuum, not classes"
    out = (
        complete[["channel", "t", "t_start", "t_end"]].copy()
        if "t_start" in complete
        else complete[["channel", "t"]].copy()
    )
    chosen = best or int(
        partitions.sort_values("silhouette", ascending=False)["k"].iloc[0]
    )
    out["class"] = labellings[chosen]
    profiles = (
        complete.assign(**{"class": labellings[chosen]})
        .groupby("class")[names]
        .median()
        .reset_index()
    )
    profiles.insert(1, "share", np.bincount(labellings[chosen]) / len(complete))
    failed = []
    if not best:
        for _, row in partitions.iterrows():
            reasons = [
                w
                for w, ok in (
                    ("not separated beyond a continuum", row["separated"]),
                    ("unstable", row["stable"]),
                    ("a class too small", row["large_enough"]),
                    ("classes bound to periods of time", row["recurrent"]),
                )
                if not ok
            ]
            failed.append(
                f"k={int(row['k'])}: {', '.join(reasons) or 'too good to be true'}"
            )
    verdict = Verdict(
        test="k-means on normal scores; silhouette against Gaussian clouds, stability, "
        "size, recurrence in time",
        outcome=outcome,
        statistic=float(partitions["silhouette"].max()),
        p=float(valid["separation_p"].min()) if len(valid) else None,
        caveats=tuple(failed),
        power_checked=True,
        correction="",
    )
    paragraphs = [
        say(
            "Classes of {n} windows sought with {low} to {high} classes on "
            "{features}; each partition must be more separated than a single cloud, "
            "stable, without classes under {share:.0%}, and spread through time: "
            "{outcome}.",
            n=len(complete),
            low=params["k_min"],
            high=params["k_max"],
            features=", ".join(names),
            share=params["min_share"],
            outcome=say("{k} recurrent states", k=best)
            if best
            else say("a continuum, not classes"),
        )
    ]
    for _, row in partitions.iterrows():
        paragraphs.append(
            say(
                "k = {k}: silhouette {sil:.2f} (a single cloud gives up to "
                "{null:.2f}), stability {stab:.2f}, smallest class {small:.0%}, "
                "concentration in "
                "time p = {p:.3g}.",
                k=int(row["k"]),
                sil=row["silhouette"],
                null=row["null_p95"],
                stab=row["stability"],
                small=row["smallest_share"],
                p=row["concentration_p"],
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("State classes: {label}", label=table.label),
        subject=table.label,
        paragraphs=paragraphs,
        numbers=[
            number(
                say("States found"),
                say("{k} recurrent states", k=best)
                if best
                else say("a continuum, not classes"),
                key=True,
            )
        ],
        verdict=verdict,
        data={"partitions": partitions.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    ctx.headline(
        f"{best} recurring states, more distinct than random clouds would be"
        if best
        else "A continuum of states, not distinct classes"
    )
    return {
        "classes": Table.of(
            out, {"t": "s"}, label=table.label, k=chosen, valid=bool(best)
        ),
        "partitions": Table.of(partitions, label=table.label),
        "profiles": Table.of(profiles, label=table.label),
        "verdict": verdict,
        "section": section,
    }


def synthetic(kind: str, seed: int, n: int = 400) -> Table:
    """Windows of three features: three recurring states, a continuum, or seasons.

    ``states``: three groups that recur in turn; ``continuum``: one cloud;
    ``seasons``: three groups, each in its own third of the time.
    """
    rng = np.random.default_rng(seed)
    t = 1_764_547_200.0 + 1800 * np.arange(n)
    if kind == "continuum":
        base = rng.normal(0, 1, (n, 1))
        x = np.hstack([base + rng.normal(0, 0.5, (n, 1)) for _ in range(3)])
    else:
        if kind == "states":
            which = (np.arange(n) // 12) % 3
        else:
            which = np.minimum(np.arange(n) * 3 // n, 2)
        centres = np.array([[0, 0, 0], [3, 0, 1], [0, 3, -1]], dtype=float)
        x = centres[which] + rng.normal(0, 0.6, (n, 3))
    frame = pd.DataFrame(
        {
            "channel": "c",
            "t": t,
            "t_start": t - 1800,
            "t_end": t + 1800,
            "frac_a": x[:, 0],
            "frac_b": x[:, 1],
            "spectral_alpha": x[:, 2],
        }
    )
    return Table.of(frame, label=f"synthetic {kind}")


def power(ctx: Context) -> PowerResult:
    """Recurring states are found; a continuum and seasons are not called states."""
    params = {
        "k_min": 2,
        "k_max": 4,
        "min_share": 0.05,
        "resamplings": 8,
        "null_clouds": 12,
        "min_stability": 0.6,
        "time_blocks": 10,
        "alpha": 0.05,
    }
    found = 0
    for seed in range(2):
        rng = np.random.default_rng(seed)
        for kind in ("states", "continuum", "seasons"):
            frame = synthetic(kind, seed).data.to_pandas()
            x = normal_scores(frame[["frac_a", "frac_b", "spectral_alpha"]].to_numpy())
            table, _ = examine(x, frame["t"].to_numpy(), params, rng)
            valid = table[table["valid"] & ~table["suspicious"]]
            if kind == "states":
                found += int(
                    len(valid) > 0
                    and int(valid.sort_values("margin").iloc[-1]["k"]) == 3
                )
            else:
                found += int(len(valid) == 0)
    return ctx.power_result(
        6, found, minimum=5, detail="states, continuum and seasons told apart"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Three states that recur in turn through the recording."""
    return {"features": synthetic("states", 1)}, {
        "resamplings": 10,
        "null_clouds": 10,
        "k_max": 4,
    }
