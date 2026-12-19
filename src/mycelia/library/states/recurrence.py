# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Does the system come back along the same paths? Recurrence quantification.

Instead of imposing classes (*State classes* says when there are none), this
node asks whether the state returns to regions it has visited before, and
above all whether it *retraces* whole stretches of a path. Each moment is
compared with every other; two are *recurrent* when they are among the
closest pairs (*Recurrence rate*, a share fixed in advance, so that series
of any scale compare). Isolated recurrences say little: two moments may be
alike by chance. What counts are lines:

* **determinism**: the share of recurrences on diagonal lines of at least
  *Shortest line* points, that is, sequences lived again;
* **mean diagonal**: how long those sequences are (noise does not lengthen
  them);
* **laminarity** and **trapping time**: recurrences on vertical lines, the
  system lingering in one region, and for how long;
* **entropy** of the diagonal lengths: few distinct paths (a repertoire) or
  many (a continuum).

The state is rebuilt from one series by delays: the delay is the first
minimum of the mutual information, the dimension the one at which false
neighbours fall under 5%, never longer than the pieces can hold. A point
never straddles a gap, and a line never steps across one: from (i, j) to
(i + 1, j + 1) only if both i, i + 1 and j, j + 1 are consecutive windows of
one segment. Retracing in May a path first taken in December is exactly
what is sought; a line that jumps a gap is not. Pairs of moments closer in
time than the series' memory (the lag at which its autocorrelation falls
below 1/e) are left out (a Theiler window): their likeness is persistence,
not return. Long recordings are averaged into blocks of whole windows until
at most *Most points* remain, so the grid stays regular.

**The control that makes the test honest.** A correlated series is close to
itself a little later, and any rhythm recurs by definition. The measures are
compared with *Surrogates* copies with the same spectrum and the same
distribution of values, phases drawn once across the gaps (iterated
amplitude adjustment): the answer is *recurrent trajectories* only if
determinism and mean diagonal both exceed the copies (one-sided, at
*Significance*). With *Remove period* the analysis is repeated without a
rhythm of that period and its first harmonic, and the verdict is taken
there: a daily cycle recurs and says nothing new; what recurs without it
does.

Review of the station's ``recurrence_states.py``: the same measures, the
same delay and dimension, the same rule for lines across gaps, the same two
analyses with and without the daily rhythm. Changed: the surrogates are
drawn across the gaps with the values' distribution kept (the station drew
them piece by piece on short pieces, found them too smooth, and needed
effect thresholds of 1.5 and 1.25 to keep red noise out); a Theiler window;
blocks of whole windows instead of thinning points, which broke the lines.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, PowerResult, Problem, Table, Verdict
from mycelia_sdk import wording as plain
from mycelia_sdk.activity import Activity, series_of
from mycelia_sdk.nulls import empirical_p
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._grid import coarser, ranked_surrogate, without_rhythm

NODE = {
    "id": "mycelia.states.recurrence",
    "name": "Recurrence",
    "category": "States",
    "summary": {
        "does": "Checks whether the activity comes back along the same paths.",
        "when": "To look for structure beyond simple correlation.",
        "gives": "Measures of recurrence, against copies with the same correlations.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "eckmann1987",
            "role": "method",
            "note": "the recurrence plot: every moment compared with every other",
        },
        {
            "key": "marwan2007",
            "role": "method",
            "note": (
                "determinism, laminarity, trapping time and the entropy of the lines"
            ),
        },
        {
            "key": "takens1981",
            "role": "background",
            "note": "a state rebuilt from one series by delays",
        },
        {
            "key": "fraser1986",
            "role": "method",
            "note": "the delay at the first minimum of the mutual information",
        },
        {
            "key": "kennel1992",
            "role": "method",
            "note": "the dimension at which false neighbours become few",
        },
        {
            "key": "theiler1986",
            "role": "method",
            "note": "pairs closer in time than the series' memory left out",
        },
        {
            "key": "schreiber1996",
            "role": "method",
            "note": "surrogates with the same spectrum and the same values",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "p values from the surrogates, counting the observed series",
        },
    ],
    "inputs": {
        "activity": {
            "type": "Table",
            "label": "Activity (or index)",
            "optional": True,
            "description": (
                "How active the signal is, window by window, as Activity "
                "index gives it (State index works too). Link this, or "
                "the signal itself."
            ),
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "Signals",
            "optional": True,
            "description": (
                "Several channels to work on together; link this or Signal."
            ),
        },
        "recording": {
            "type": "Recording",
            "label": "Signal",
            "optional": True,
            "description": (
                "One channel to work on, if you have no activity table; "
                "link this or Signals."
            ),
        },
    },
    "outputs": {
        "measures": {
            "type": "Table",
            "label": "Measures",
            "description": (
                "One row per measure of recurrence, against copies with "
                "the same correlations."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether the activity comes back along the same paths "
                "beyond its correlations."
            ),
            "answers": {
                "recurrent trajectories": (
                    "The activity comes back along the "
                    "same paths beyond its "
                    "correlations."
                ),
                "no recurrence beyond correlation": (
                    "No return along the same paths beyond what correlation gives."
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
        "remove_period_h": {
            "type": "float",
            "default": 24.0,
            "min": 0.0,
            "unit": "h",
            "label": "Remove period (0: none)",
            "description": "Take out a rhythm of this period first; 0: none.",
        },
        "rate": {
            "type": "float",
            "default": 0.05,
            "min": 0.001,
            "max": 0.5,
            "label": "Recurrence rate",
            "description": "The share of pairs of moments counted as close.",
        },
        "shortest_line": {
            "type": "int",
            "default": 3,
            "min": 2,
            "label": "Shortest line",
            "description": "The fewest steps a shared path must last.",
        },
        "max_points": {
            "type": "int",
            "default": 1200,
            "min": 100,
            "max": 4000,
            "label": "Most points",
            "description": "Longer series are thinned to this many points first.",
        },
        "surrogates": {
            "type": "int",
            "default": 99,
            "min": 19,
            "label": "Surrogates",
            "description": (
                "How many shuffled copies of the data make the chance to "
                "beat. More: a finer p value, a longer run."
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
    "guardrails": ["segments.declared"],
    "power_check": "power",
    "example": "example",
}

MEASURES = ("determinism", "mean_diagonal", "laminarity", "trapping_time", "entropy")
FALSE_NEIGHBOURS = 0.05
LEAST_POINTS = 100


# -------------------------------------------------------------- embedding --


def pieces_of(values: np.ndarray, segment: np.ndarray) -> list[np.ndarray]:
    """Runs of filled windows of one segment."""
    copy = Activity("", np.arange(len(values), dtype=float), values, segment, 1.0)
    return copy.pieces()


def mutual_information_delay(
    values: np.ndarray, pieces: list[np.ndarray], longest: int, bins: int = 16
) -> int:
    """First minimum of the mutual information between x(t) and x(t + d)."""
    finite = values[np.isfinite(values)]
    if len(finite) < 50:
        return 1
    edges = np.quantile(finite, np.linspace(0, 1, bins + 1))
    edges[-1] += 1e-12
    scores = []
    for d in range(1, longest + 1):
        a = np.concatenate([values[p[:-d]] for p in pieces if len(p) > d] or [[]])
        b = np.concatenate([values[p[d:]] for p in pieces if len(p) > d] or [[]])
        if len(a) < 50:
            break
        joint, _, _ = np.histogram2d(a, b, bins=[edges, edges])
        joint = joint / joint.sum()
        outer = joint.sum(axis=1, keepdims=True) * joint.sum(axis=0, keepdims=True)
        with np.errstate(divide="ignore", invalid="ignore"):
            scores.append(float(np.nansum(joint * np.log(joint / outer))))
    for i in range(1, len(scores) - 1):
        if scores[i] < scores[i - 1] and scores[i] <= scores[i + 1]:
            return i + 1
    return int(np.argmin(scores)) + 1 if scores else 1


def embed(
    values: np.ndarray, pieces: list[np.ndarray], dimension: int, delay: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Delay vectors inside pieces; their grid position and piece."""
    span = (dimension - 1) * delay
    points, where, piece = [], [], []
    for k, p in enumerate(pieces):
        if len(p) <= span:
            continue
        m = len(p) - span
        points.append(
            np.column_stack(
                [values[p[i * delay : i * delay + m]] for i in range(dimension)]
            )
        )
        where.append(p[span : span + m])
        piece.append(np.full(m, k))
    if not points:
        return np.empty((0, dimension)), np.empty(0, int), np.empty(0, int)
    return np.vstack(points), np.concatenate(where), np.concatenate(piece)


def false_neighbour_dimension(
    values: np.ndarray,
    pieces: list[np.ndarray],
    delay: int,
    cap: int,
    tolerance: float = 10.0,
) -> int:
    """The smallest dimension with under 5% false nearest neighbours."""
    rng = np.random.default_rng(0)
    for dimension in range(1, cap + 1):
        points, _, _ = embed(values, pieces, dimension + 1, delay)
        if len(points) < 50:
            return max(dimension, 1)
        base, extra = points[:, :dimension], points[:, dimension]
        picks = rng.choice(len(base), min(400, len(base)), replace=False)
        false = total = 0
        for i in picks:
            distances = np.sqrt(np.sum((base - base[i]) ** 2, axis=1))
            distances[i] = np.inf
            j = int(np.argmin(distances))
            if distances[j] <= 1e-12:
                continue
            total += 1
            false += int(abs(extra[i] - extra[j]) / distances[j] > tolerance)
        if total and false / total < FALSE_NEIGHBOURS:
            return dimension
    return cap


def memory(values: np.ndarray, pieces: list[np.ndarray], longest: int) -> int:
    """Lag at which the autocorrelation within pieces falls below 1/e."""
    finite = values[np.isfinite(values)]
    mean, variance = float(finite.mean()), float(finite.var())
    if variance <= 0:
        return 1
    for d in range(1, longest + 1):
        a = np.concatenate([values[p[:-d]] for p in pieces if len(p) > d] or [[]])
        b = np.concatenate([values[p[d:]] for p in pieces if len(p) > d] or [[]])
        if len(a) < 30:
            return d
        if np.mean((a - mean) * (b - mean)) / variance < np.exp(-1):
            return d
    return longest


# ------------------------------------------------------------- the matrix --


def recurrences(
    points: np.ndarray, where: np.ndarray, theiler: int, rate: float
) -> np.ndarray:
    """Boolean matrix: pairs among the ``rate`` closest, outside the Theiler window."""
    squares = np.sum(points**2, axis=1)
    distances = np.sqrt(
        np.maximum(squares[:, None] + squares[None, :] - 2 * points @ points.T, 0)
    )
    allowed = np.abs(where[:, None] - where[None, :]) >= theiler
    upper = np.triu(allowed, 1)
    threshold = float(np.quantile(distances[upper], rate))
    return np.asarray((distances <= threshold) & allowed, dtype=bool)


def quantify(
    matrix: np.ndarray, where: np.ndarray, piece: np.ndarray, shortest: int
) -> dict[str, float]:
    """Determinism, mean diagonal, laminarity, trapping time and entropy."""
    n = len(matrix)
    link = np.zeros(n, dtype=bool)
    link[:-1] = (piece[:-1] == piece[1:]) & (where[1:] - where[:-1] == 1)
    upper = np.triu(matrix, 1)
    # diagonal runs: R[i, j] = R[i-1, j-1] + 1 where the step is allowed
    run = np.zeros((n, n), dtype=np.int32)
    run[0] = upper[0]
    for i in range(1, n):
        carry = np.zeros(n, dtype=np.int32)
        carry[1:] = np.where(link[i - 1] & link[:-1], run[i - 1, :-1], 0)
        run[i] = np.where(upper[i], carry + 1, 0)
    ends = upper.copy()
    following = np.zeros((n, n), dtype=bool)
    following[:-1, :-1] = upper[1:, 1:] & link[:-1, None] & link[None, :-1]
    ends &= ~following
    diagonals = run[ends]
    # vertical runs down each column
    vertical = np.zeros((n, n), dtype=np.int32)
    vertical[0] = matrix[0]
    for i in range(1, n):
        vertical[i] = np.where(
            matrix[i], np.where(link[i - 1], vertical[i - 1], 0) + 1, 0
        )
    below = np.zeros((n, n), dtype=bool)
    below[:-1] = matrix[1:] & link[:-1, None]
    verticals = vertical[matrix & ~below]
    total_upper = int(upper.sum())
    total = int(matrix.sum())
    long_d = diagonals[diagonals >= shortest]
    long_v = verticals[verticals >= shortest]
    entropy = 0.0
    if len(long_d) > 1:
        _, counts = np.unique(long_d, return_counts=True)
        share = counts / counts.sum()
        entropy = float(-np.sum(share * np.log(share)))
    return {
        "determinism": float(long_d.sum() / total_upper) if total_upper else 0.0,
        "mean_diagonal": float(long_d.mean()) if len(long_d) else 0.0,
        "laminarity": float(long_v.sum() / total) if total else 0.0,
        "trapping_time": float(long_v.mean()) if len(long_v) else 0.0,
        "entropy": entropy,
    }


def measure(
    values: np.ndarray,
    segment: np.ndarray,
    dimension: int,
    delay: int,
    theiler: int,
    params: dict[str, Any],
) -> dict[str, float] | None:
    """The five measures of one series with a fixed embedding."""
    pieces = pieces_of(values, segment)
    points, where, piece = embed(values, pieces, dimension, delay)
    if len(points) < LEAST_POINTS:
        return None
    matrix = recurrences(points, where, theiler, params["rate"])
    return quantify(matrix, where, piece, params["shortest_line"])


def analyse(
    series: Activity,
    values: np.ndarray,
    params: dict[str, Any],
    rng: np.random.Generator,
) -> dict[str, Any] | None:
    """Embedding, measures and their surrogates for one series of values."""
    segment = np.where(np.isfinite(values), series.segment, -1)
    pieces = pieces_of(values, segment)
    if not pieces:
        return None
    lengths = np.array([len(p) for p in pieces])
    usable = int(np.median(lengths))
    delay = mutual_information_delay(values, pieces, max(min(usable // 4, 50), 1))
    cap = max(2, (usable - params["shortest_line"]) // max(delay, 1))
    dimension = min(false_neighbour_dimension(values, pieces, delay, min(cap, 8)), cap)
    dimension = max(dimension, 2)
    theiler = max(memory(values, pieces, max(usable, 2)), (dimension - 1) * delay + 1)
    found = measure(values, segment, dimension, delay, theiler, params)
    if found is None:
        return None
    null: dict[str, list[float]] = {name: [] for name in MEASURES}
    for _ in range(params["surrogates"]):
        copy = ranked_surrogate(values, rng)
        other = measure(copy, segment, dimension, delay, theiler, params)
        if other is None:
            continue
        for name in MEASURES:
            null[name].append(other[name])
    rows = []
    for name in MEASURES:
        drawn = np.asarray(null[name])
        median = float(np.median(drawn)) if len(drawn) else np.nan
        rows.append(
            {
                "measure": name,
                "observed": found[name],
                "null_median": median,
                "null_p95": float(np.percentile(drawn, 95)) if len(drawn) else np.nan,
                "ratio": found[name] / median
                if median and np.isfinite(median)
                else np.nan,
                "p": empirical_p(found[name], drawn) if len(drawn) else np.nan,
            }
        )
    table = pd.DataFrame(rows)
    p = table.set_index("measure")["p"]
    return {
        "table": table,
        "delay": delay,
        "dimension": dimension,
        "theiler": theiler,
        "step_h": series.step / 3600,
        "points": int(sum(max(len(q) - (dimension - 1) * delay, 0) for q in pieces)),
        "recurrent": bool(
            p["determinism"] <= params["alpha"]
            and p["mean_diagonal"] <= params["alpha"]
        ),
    }


def examine(
    series: Activity, params: dict[str, Any], rng: np.random.Generator
) -> list[tuple[str, dict[str, Any] | None]]:
    """The whole series and, with a period, the series without its rhythm."""
    observed = int(np.isfinite(series.values).sum())
    factor = int(np.ceil(observed / params["max_points"]))
    series = coarser(series, factor)
    out = [("whole", analyse(series, series.values, params, rng))]
    if params["remove_period_h"] > 0:
        rest = without_rhythm(series, params["remove_period_h"])
        out.append(("without the rhythm", analyse(series, rest, params, rng)))
    return out


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Recurrence of every channel, with and without its rhythm."""
    series = series_of(
        inputs.get("activity"), inputs.get("recordings"), inputs.get("recording")
    )
    rng = np.random.default_rng(ctx.seed)
    tables, cells = [], []
    for k, one in enumerate(series):
        ctx.progress(k / len(series), one.channel)
        ctx.check_cancelled()
        for target, result in examine(one, params, rng):
            if result is None:
                ctx.log(
                    f"{one.channel}, {target}: too few points in pieces long enough"
                )
                continue
            tables.append(
                result["table"].assign(channel=one.channel, target=target)[
                    [
                        "channel",
                        "target",
                        "measure",
                        "observed",
                        "null_median",
                        "null_p95",
                        "ratio",
                        "p",
                    ]
                ]
            )
            cells.append(
                {
                    "channel": one.channel,
                    "target": target,
                    "delay": result["delay"],
                    "dimension": result["dimension"],
                    "theiler": result["theiler"],
                    "points": result["points"],
                    "recurrent": result["recurrent"],
                    "step_h": result["step_h"],
                }
            )
    if not cells:
        raise Problem(
            f"No series has the {LEAST_POINTS} delay vectors the measures need.",
            why="The pieces between gaps are too short to rebuild the trajectory.",
            fix="Use a longer recording, or close the gaps (Good stretches).",
        )
    measures = pd.concat(tables, ignore_index=True)
    judged_target = "without the rhythm" if params["remove_period_h"] > 0 else "whole"
    judged = [c for c in cells if c["target"] == judged_target]
    recurrent = [c["channel"] for c in judged if c["recurrent"]]
    if len(series) == 1:
        outcome = (
            "recurrent trajectories"
            if recurrent
            else "no recurrence beyond correlation"
        )
    else:
        outcome = (
            f"recurrent trajectories in {len(recurrent)} of {len(judged)} channels"
            if recurrent
            else "no recurrence beyond correlation"
        )
    words = {
        "recurrent trajectories": say("recurrent trajectories"),
        "no recurrence beyond correlation": say("no recurrence beyond correlation"),
    }.get(
        outcome,
        say(
            "recurrent trajectories in {k} of {n} channels",
            k=len(recurrent),
            n=len(judged),
        ),
    )
    chosen = measures[
        (measures["target"] == judged_target) & (measures["measure"] == "determinism")
    ]
    verdict = Verdict(
        test="determinism and mean diagonal of the recurrence plot against copies with "
        "the same spectrum and values",
        outcome=outcome,
        statistic=float(chosen["ratio"].max()) if len(chosen) else None,
        p=float(chosen["p"].min()) if len(chosen) else None,
        caveats=(),
        power_checked=True,
        correction="",
    )
    paragraphs = [
        say(
            "Recurrences among the closest {rate:.0%} of pairs, lines of {line} points "
            "or more, against {n} copies with the same spectrum and values; "
            "judged {target}: {outcome}.",
            rate=params["rate"],
            line=params["shortest_line"],
            n=params["surrogates"],
            target=say("without the rhythm")
            if judged_target == "without the rhythm"
            else say("on the whole series"),
            outcome=words,
        )
    ]
    for cell in cells:
        rows = measures[
            (measures["channel"] == cell["channel"])
            & (measures["target"] == cell["target"])
        ].set_index("measure")
        paragraphs.append(
            say(
                "{channel}, {target}: delay {delay} and dimension {dim} (step "
                "{step:.3g} h); determinism {det:.3f} ({detr:.2f} times the copies, "
                "p = {detp:.3g}), mean diagonal {diag:.2f} ({diagr:.2f} times, "
                "p = {diagp:.3g}), laminarity {lam:.3f}, entropy {ent:.2f}.",
                channel=cell["channel"],
                target=say("without the rhythm")
                if cell["target"] == "without the rhythm"
                else say("whole"),
                delay=cell["delay"],
                dim=cell["dimension"],
                step=cell["step_h"],
                det=rows.loc["determinism", "observed"],
                detr=rows.loc["determinism", "ratio"],
                detp=rows.loc["determinism", "p"],
                diag=rows.loc["mean_diagonal", "observed"],
                diagr=rows.loc["mean_diagonal", "ratio"],
                diagp=rows.loc["mean_diagonal", "p"],
                lam=rows.loc["laminarity", "observed"],
                ent=rows.loc["entropy", "observed"],
            )
        )
    label = series[0].channel if len(series) == 1 else f"{len(series)} channels"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Recurrence: {label}", label=label),
        subject=label,
        paragraphs=paragraphs,
        numbers=[number(say("Recurrence"), words, key=True)],
        verdict=verdict,
        data={"embedding": cells},
    )
    ctx.log(outcome)
    ctx.headline(
        "The activity comes back along the same paths in "
        f"{plain.share(len(recurrent), len(judged), 'channel')}, more than its "
        "correlations alone explain"
        if recurrent
        else "The activity does not come back along the same paths beyond what its "
        "correlations explain"
    )
    return {
        "measures": Table.of(measures, label=label, embedding=cells),
        "verdict": verdict,
        "section": section,
    }


def synthetic(kind: str, seed: int, days: int = 30, step: float = 1800.0) -> Table:
    """A daily cycle over red noise (``noise``) or over a repertoire of episodes.

    ``episodes``: three stereotyped shapes of six hours, each returning in turn
    many times, separated by quiet stretches of random length.
    """
    rng = np.random.default_rng(seed)
    n = int(days * 86400 / step)
    t = 1_764_547_200.0 + step / 2 + step * np.arange(n)
    hours = (t - t[0]) / 3600
    phi = np.exp(-step / (4 * 3600))
    x = np.zeros(n)
    shocks = rng.normal(0, np.sqrt(1 - phi**2), n)
    for i in range(1, n):
        x[i] = phi * x[i - 1] + shocks[i]
    values = 0.6 * np.sin(2 * np.pi * hours / 24)
    if kind == "noise":
        values = values + x
    else:
        length = int(6 * 3600 / step)
        u = np.linspace(0, 1, length)
        shapes = [
            2.5 * np.sin(np.pi * u),
            2.5 * np.sin(2 * np.pi * u),
            2.5 * (1 - 2 * np.abs(u - 0.5)) * np.sign(np.sin(3 * np.pi * u)),
        ]
        signal = np.zeros(n)
        i, k = 0, 0
        while i + length < n:
            signal[i : i + length] = shapes[k % 3]
            i += length + int(rng.integers(2, 10))
            k += 1
        values = values + signal + 0.35 * x
    segment = np.zeros(n, dtype=np.int64)
    gap = (hours >= 15 * 24) & (hours < 15.5 * 24)
    values[gap] = np.nan
    segment[gap] = -1
    segment[hours >= 15.5 * 24] = 1
    frame = pd.DataFrame(
        {"t": t, "activity": values, "segment": segment, "channel": "c"}
    )
    return Table.of(frame, label=f"synthetic {kind}", step_s=step)


def power(ctx: Context) -> PowerResult:
    """A repertoire of episodes recurs; red noise with the same cycle does not."""
    params = {
        "remove_period_h": 24.0,
        "rate": 0.05,
        "shortest_line": 3,
        "max_points": 800,
        "surrogates": 19,
        "alpha": 0.05,
    }
    found = 0
    for seed in range(3):
        rng = np.random.default_rng(seed)
        for kind in ("episodes", "noise"):
            series = series_of(synthetic(kind, seed))[0]
            result = examine(series, params, rng)[-1][1]
            recurrent = bool(result and result["recurrent"])
            found += int(recurrent == (kind == "episodes"))
    return ctx.power_result(
        6, found, minimum=5, detail="episodes recur, red noise does not"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A month of three kinds of episode returning in turn, with a daily cycle."""
    return {"activity": synthetic("episodes", 1)}, {"surrogates": 39}
