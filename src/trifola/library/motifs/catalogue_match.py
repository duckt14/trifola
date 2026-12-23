# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""New motifs compared with the catalogue: seen before, or not?

Each family of motifs just found (from *Motif families*, a family of one
included) is compared with the entries of the catalogues chosen in
*Catalogues* (``docs/CATALOGUE.md``). A family that matches an entry is
proposed as a *sighting* of it: the entry is never changed; after the run a
person records the sighting (``trifola catalogue record``), and sightings
add up to say how far the entry holds. Entries found in these same
recordings are left out: a motif is not a sighting of itself.

**What is compared.** Only entries found the same way (the same method:
node, its major version, comparison, series and signature points) and in an
organism of the same kind at least. The closest organisms come first: the
same species, then the same genus, then the same kind.

**The distance** between the family's typical member (its medoid) and the
entry's prototype is that of *Motif families*: dynamic time warping within a
band of a tenth of their length, per point.

**The test.** Two smooth forms are always somewhat alike. The family's
medoid is copied *Surrogates* times with its spectrum and random phases (the
same random forms *Motif families* tests against), and each copy is
compared with the prototype: p is how often a copy comes as close as the
medoid. The p values of every comparison are corrected together
(Benjamini-Hochberg). A family matches an entry when its q is at most
*Significance* and its median duration lies within the entry's durations
widened by *Duration factor* (a form of an hour and one of a day are not the
same phenomenon). Of the entries a family matches, the one of the closest
organism is proposed, then the most significant.
"""

import hashlib
import json
from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, PowerResult, Problem, Recording, Table, Verdict
from trifola_sdk import wording as plain
from trifola_sdk.catalogue import (
    LEVELS,
    load_catalogues,
    method_key,
    shared_level,
    taxon_name,
)
from trifola_sdk.nulls import benjamini_hochberg
from trifola_sdk.report import literal, number, say
from trifola_sdk.report import section as report_section

from .catalogue_propose import origin, signatures_of
from .motif_families import randomised, warping

NODE = {
    "id": "trifola.motifs.catalogue_match",
    "name": "Catalogue match",
    "category": "Motifs",
    "summary": {
        "does": ("Compares new families of motifs with the catalogue, against chance."),
        "when": "After Motif families, to see whether a motif was seen before.",
        "gives": (
            "Every comparison, and the sightings of catalogued motifs, waiting "
            "for a person to record them."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "sakoe1978",
            "role": "method",
            "note": "dynamic time warping within a band, as in Motif families",
        },
        {
            "key": "theiler1992",
            "role": "method",
            "note": "copies of the medoid with its spectrum and random phases",
        },
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across all comparisons",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "the p value from the copies, counting the medoid",
        },
    ],
    "inputs": {
        "families": {
            "type": "Table",
            "label": "Families",
            "description": "Each motif's family, from Motif families.",
        },
        "shapes": {
            "type": "Table",
            "label": "Shapes",
            "multiple": True,
            "description": "The shapes the families were made from.",
        },
        "recordings": {
            "type": "Recording",
            "label": "Recordings",
            "multiple": True,
            "description": "The recordings the motifs were found in: their organism.",
        },
    },
    "outputs": {
        "sightings": {
            "type": "Table",
            "label": "Sightings",
            "description": (
                "One row per family that matches a catalogued entry: the "
                "sighting proposed."
            ),
        },
        "comparisons": {
            "type": "Table",
            "label": "Comparisons",
            "description": "Every family against every comparable entry.",
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": "Whether any family was seen before.",
            "answers": {
                "n families seen before": (
                    "Some families match catalogued entries more closely than chance."
                ),
                "nothing seen before": (
                    "No family matches a catalogued entry beyond chance."
                ),
                "not compared": (
                    "The organism is not described: nothing could be compared."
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
        "catalogues": {
            "type": "catalogue",
            "default": "all",
            "label": "Catalogues",
            "description": (
                "Which catalogues to compare with: all (yours and those "
                "received), yours only, or one by name."
            ),
        },
        "surrogates": {
            "type": "int",
            "default": 199,
            "min": 19,
            "label": "Surrogates",
            "description": (
                "How many random forms with the same spectrum make the chance to beat."
            ),
        },
        "duration_factor": {
            "type": "float",
            "default": 2.0,
            "min": 1.0,
            "label": "Duration factor",
            "description": (
                "How far a family's duration may lie outside the entry's "
                "durations: 2 allows half the shortest to twice the longest."
            ),
        },
        "alpha": {
            "type": "float",
            "default": 0.05,
            "min": 0.0,
            "max": 1.0,
            "label": "Significance",
            "description": (
                "How small the chance must be to call a match real: 0.05"
                " means less than one time in twenty by chance."
            ),
        },
    },
    "power_check": "power",
    "example": "example",
}

COMPARISON_COLUMNS = [
    "family",
    "catalogue",
    "catalogue_name",
    "entry",
    "entry_name",
    "level",
    "distance",
    "p",
    "q",
    "duration_ok",
    "match",
]
SIGHTING_COLUMNS = [
    "sighting",
    "family",
    "catalogue",
    "catalogue_name",
    "entry",
    "entry_name",
    "entry_version",
    "level",
    "distance",
    "p",
    "q",
    "members",
    "sighting_json",
]


def distance(a: np.ndarray, b: np.ndarray) -> float:
    """Warped distance per point between two signatures."""
    return float(warping(np.array([a, b]))[0, 1])


def chance(
    medoid: np.ndarray,
    prototype: np.ndarray,
    mode: str,
    surrogates: int,
    rng: np.random.Generator,
) -> tuple[float, float]:
    """The distance of the medoid to the prototype, and how often chance is as close."""
    seen = distance(medoid, prototype)
    copies = randomised(np.repeat(medoid[None, :], surrogates, axis=0), mode, rng)
    stack = np.vstack([prototype[None, :], copies])
    null = warping(stack)[0, 1:]
    p = (1 + int(np.sum(null <= seen))) / (1 + surrogates)
    return seen, float(p)


def compare(
    families: pd.DataFrame,
    signatures: dict[str, np.ndarray],
    method: dict[str, Any],
    taxon: dict[str, Any],
    catalogues: list[Any],
    params: dict[str, Any],
    rng: np.random.Generator,
    source: tuple[str, list[str]] = ("", []),
) -> tuple[pd.DataFrame, int]:
    """Every family against every comparable entry, with p and q.

    ``source`` (the campaign and sessions of the new motifs) leaves out the
    entries found in those same recordings: a motif is not a sighting of
    itself. Returns the comparisons and how many entries were left out so.
    """
    key = method_key(method)
    campaign, sessions = source
    own: set[str] = set()
    mode = str(method.get("compare") or "shape")
    rows = []
    for _family, part in families.groupby("family"):
        medoid_name = str(part.sort_values("distance_to_medoid")["motif"].iloc[0])
        medoid = signatures[medoid_name]
        median = float(np.median(part["duration_s"].to_numpy(float)))
        for catalogue in catalogues:
            for entry in catalogue.entries:
                if method_key(entry.get("method") or {}) != key:
                    continue
                level = shared_level(taxon, entry.get("taxon") or {})
                if level is None:
                    continue
                found = entry.get("provenance") or {}
                if (
                    campaign
                    and found.get("organism") == campaign
                    and set(found.get("sessions") or ()) & set(sessions)
                ):
                    own.add(str(entry["id"]))
                    continue
                prototype = np.asarray(entry["prototype"]["values"], dtype=float)
                if len(prototype) != len(medoid):
                    continue
                seen, p = chance(medoid, prototype, mode, params["surrogates"], rng)
                shortest, _, longest = entry["prototype"]["duration_s"]
                factor = params["duration_factor"]
                rows.append(
                    {
                        "family": int(part["family"].iloc[0]),
                        "catalogue": catalogue.id,
                        "catalogue_name": catalogue.name,
                        "entry": str(entry["id"]),
                        "entry_name": str(entry.get("name", "")),
                        "entry_version": int(entry.get("version", 1)),
                        "level": level,
                        "distance": seen,
                        "p": p,
                        "duration_ok": shortest / factor <= median <= longest * factor,
                        "members": len(part),
                    }
                )
    frame = pd.DataFrame(rows)
    if not len(frame):
        empty = pd.DataFrame(columns=[*COMPARISON_COLUMNS, "entry_version", "members"])
        return empty, len(own)
    frame["q"] = benjamini_hochberg(frame["p"].to_numpy(float))
    frame["match"] = (frame["q"] <= params["alpha"]) & frame["duration_ok"]
    return frame, len(own)


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Compare each family with the catalogues and propose the sightings."""
    families: Table = inputs["families"]
    shapes = inputs["shapes"]
    shapes = shapes if isinstance(shapes, list) else [shapes]
    recordings = inputs["recordings"]
    recordings = recordings if isinstance(recordings, list) else [recordings]
    method = dict(families.meta.get("method") or {})
    if "family" not in families.data.column_names:
        raise Problem(
            "This table is not the families of motifs.",
            why="The catalogue is compared with families of motifs.",
            fix="Link the Families output of Motif families.",
        )
    if not method:
        raise Problem(
            "The families do not say how their motifs were found.",
            why="Motifs are compared only with entries found the same way; these "
            "families come from an older search, or from searches made in "
            "different ways.",
            fix="Run the search and Motif families again, from one kind of series.",
        )
    taxon, campaign, sessions, needs = origin(recordings)
    if needs:
        return not_compared(families, params, needs, ctx)
    catalogues = load_catalogues(params["catalogues"])
    rng = np.random.default_rng(ctx.seed)
    frame, itself = compare(
        families.data.to_pandas(),
        signatures_of(shapes),
        method,
        taxon,
        catalogues,
        params,
        rng,
        (campaign, sessions),
    )
    sightings = []
    for _family, part in frame[frame["match"]].groupby("family") if len(frame) else []:
        part = part.assign(rank=part["level"].map(LEVELS.index))
        best = part.sort_values(["rank", "q", "distance"]).iloc[0]
        sighting = {
            "entry": best["entry"],
            "catalogue": best["catalogue"],
            "id": "",
            "seen_at": "",
            "taxon": taxon,
            "level": best["level"],
            "distance": round(float(best["distance"]), 6),
            "p": float(best["p"]),
            "provenance": {
                "author": "",
                "sessions": sessions,
                "organism": campaign,
            },
            "entry_version": int(best["entry_version"]),
            "notes": "",
        }
        sighting["id"] = hashlib.blake2b(
            json.dumps(
                [
                    sighting["entry"],
                    sighting["catalogue"],
                    sessions,
                    campaign,
                    int(part["family"].iloc[0]),
                ],
                sort_keys=True,
            ).encode("utf-8"),
            digest_size=16,
        ).hexdigest()
        sightings.append(
            {
                "sighting": sighting["id"],
                "family": int(part["family"].iloc[0]),
                "catalogue": best["catalogue"],
                "catalogue_name": best["catalogue_name"],
                "entry": best["entry"],
                "entry_name": best["entry_name"],
                "entry_version": int(best["entry_version"]),
                "level": best["level"],
                "distance": float(best["distance"]),
                "p": float(best["p"]),
                "q": float(best["q"]),
                "members": int(best["members"]),
                "sighting_json": json.dumps(sighting, sort_keys=True),
            }
        )
    seen = pd.DataFrame(sightings, columns=SIGHTING_COLUMNS)
    entries = sum(len(c.entries) for c in catalogues)
    n = len(seen)
    outcome = f"{n} families seen before" if n else "nothing seen before"
    if not entries:
        caveats: tuple[str, ...] = ("the catalogues chosen hold no entry yet",)
    elif not len(frame):
        caveats = (
            "no catalogued entry was found the same way in an organism of the "
            "same kind",
        )
    else:
        caveats = ()
    if itself:
        caveats = (
            *caveats,
            f"{plain.counted(itself, 'entry', 'entries')} found in these same "
            "recordings left out: a motif is not a sighting of itself",
        )
    verdict = Verdict(
        test="each family's medoid against the catalogue's prototypes (warped "
        "distance), against copies with the same spectrum and random phases",
        outcome=outcome,
        statistic=float(frame["distance"].min()) if len(frame) else None,
        p=float(frame["q"].min()) if len(frame) else None,
        caveats=caveats,
        power_checked=True,
        correction="Benjamini-Hochberg across every comparison",
    )
    label = families.label or "the motifs"
    paragraphs = [
        say(
            "Families compared: {families}, with the entries of the catalogues "
            "chosen ({entries} entries in {catalogues} catalogues), for "
            "{organism} found as {series}: {comparisons} comparisons, each "
            "against {n} random forms with the same spectrum.",
            families=int(families.data.to_pandas()["family"].nunique()),
            entries=entries,
            catalogues=len(catalogues),
            organism=literal(taxon_name(taxon)),
            series=literal(str(method.get("series", ""))),
            comparisons=len(frame),
            n=params["surrogates"],
        )
    ]
    for row in sightings:
        paragraphs.append(
            say(
                "Family {family} matches '{entry}' of {catalogue} (same {level}): "
                "distance {d:.3g}, q = {q:.3g}.",
                family=row["family"],
                entry=literal(row["entry_name"]),
                catalogue=literal(row["catalogue_name"]),
                level=say(row["level"]),
                d=row["distance"],
                q=row["q"],
            )
        )
    for caveat in caveats:
        paragraphs.append(literal(caveat[:1].upper() + caveat[1:] + "."))
    section = report_section(
        ctx,
        NODE,
        params,
        say("Catalogue match: {label}", label=label),
        subject=label,
        paragraphs=paragraphs,
        numbers=[number(say("Seen before"), literal(str(n)), key=True)],
        verdict=verdict,
    )
    ctx.log(outcome)
    ctx.headline(
        f"{plain.counted(n, 'family', 'families')} seen before in the catalogue: "
        "the sightings wait for a person to record them"
        if n
        else "No family matches a catalogued motif beyond chance"
        + ("" if entries else " (the catalogues hold no entry yet)")
    )
    columns = [c for c in COMPARISON_COLUMNS if c in frame] if len(frame) else []
    return {
        "sightings": Table.of(seen, label=label, catalogue="sightings"),
        "comparisons": Table.of(
            frame[columns] if len(frame) else pd.DataFrame(columns=COMPARISON_COLUMNS),
            label=label,
        ),
        "verdict": verdict,
        "section": section,
    }


def not_compared(
    families: Table, params: dict[str, Any], needs: str, ctx: Context
) -> dict[str, Any]:
    """Nothing compared, and why: the organism is not described (or mixed).

    Not knowing the organism is not a fault of the analysis: the rest of
    the patch goes on, and the node says what to do.
    """
    label = families.label or "the motifs"
    verdict = Verdict(
        test="each family's medoid against the catalogue's prototypes; not run",
        outcome="not compared",
        caveats=(needs,),
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Catalogue match: {label}", label=label),
        subject=label,
        paragraphs=[
            say("Not compared with the catalogue: {needs}.", needs=literal(needs))
        ],
        numbers=[number(say("Seen before"), say("not compared"), key=True)],
        verdict=verdict,
    )
    ctx.log("not compared: " + needs)
    ctx.headline("Not compared with the catalogue: " + needs)
    return {
        "sightings": Table.of(
            pd.DataFrame(columns=SIGHTING_COLUMNS), label=label, catalogue="sightings"
        ),
        "comparisons": Table.of(pd.DataFrame(columns=COMPARISON_COLUMNS), label=label),
        "verdict": verdict,
        "section": section,
    }


def _shapes(forms: list[np.ndarray], durations: list[float]) -> pd.DataFrame:
    rows = []
    for i, (form, duration) in enumerate(zip(forms, durations, strict=True)):
        for position, value in enumerate(form):
            rows.append(
                {
                    "channel": "c0",
                    "motif": f"m{i}",
                    "duration_s": duration,
                    "position": position,
                    "value": float(value),
                }
            )
    return pd.DataFrame(rows)


METHOD = {
    "node": "trifola.motifs.motif_search",
    "version": "1",
    "compare": "shape",
    "series": "dispersion (MAD), windows of 600 s",
    "points": 32,
}
TAXON = {
    "kind": "fungus",
    "genus": "Schizophyllum",
    "species": "commune",
    "unidentified": False,
    "description": "",
}


def _standard(form: np.ndarray) -> np.ndarray:
    return np.asarray((form - form.mean()) / form.std(), dtype=float)


def made_up(seed: int, same: bool) -> tuple[pd.DataFrame, dict[str, np.ndarray], Any]:
    """A catalogue of one rise-and-fall, and a new family like it (or not)."""
    from trifola_sdk.catalogue import CatalogueCopy

    rng = np.random.default_rng(seed)
    u = np.linspace(0, 1, 32)
    rise = _standard(
        np.exp(-((u - 0.35) ** 2) / 0.02) - 0.6 * np.exp(-((u - 0.8) ** 2) / 0.01)
    )
    if same:
        new = _standard(
            np.interp(u, u + rng.uniform(-0.03, 0.03), rise) + rng.normal(0, 0.15, 32)
        )
    else:
        new = _standard(np.convolve(rng.normal(0, 1, 48), np.hanning(12), "same")[8:40])
    families = pd.DataFrame(
        {
            "channel": ["c0", "c0"],
            "motif": ["m0", "m1"],
            "duration_s": [7000.0, 7400.0],
            "family": [1, 1],
            "distance_to_medoid": [0.0, 0.1],
        }
    )
    entry = {
        "id": "e1",
        "name": "rise and fall",
        "version": 1,
        "taxon": TAXON,
        "method": METHOD,
        "prototype": {"values": list(rise), "duration_s": [5400.0, 7200.0, 9000.0]},
    }
    catalogue = CatalogueCopy("c1", "made up", False, (entry,))
    return families, {"m0": new, "m1": new}, catalogue


def power(ctx: Context) -> PowerResult:
    """A family like the entry matches; a random form does not."""
    params = {"surrogates": 99, "duration_factor": 2.0, "alpha": 0.05}
    right = 0
    for seed in range(3):
        rng = np.random.default_rng(seed)
        for same in (True, False):
            families, signatures, catalogue = made_up(seed, same)
            frame, _ = compare(
                families, signatures, METHOD, TAXON, [catalogue], params, rng
            )
            matched = bool(frame["match"].any())
            right += int(matched == same)
    return ctx.power_result(6, right, minimum=5, detail="like matches, random does not")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A made-up catalogue of one entry, written in the node's folder."""
    from trifola_sdk.series import recording_from_arrays

    families, signatures, _ = made_up(1, True)
    folder = ctx.workdir / "example-catalogue"
    (folder / "entries").mkdir(parents=True, exist_ok=True)
    (folder / "catalogue.json").write_text(
        json.dumps({"format": "trifola-catalogue", "id": "c1", "name": "made up"}),
        encoding="utf-8",
    )
    u = np.linspace(0, 1, 32)
    rise = _standard(
        np.exp(-((u - 0.35) ** 2) / 0.02) - 0.6 * np.exp(-((u - 0.8) ** 2) / 0.01)
    )
    entry = {
        "id": "e1",
        "name": "rise and fall",
        "version": 1,
        "status": "catalogued",
        "taxon": TAXON,
        "method": METHOD,
        "prototype": {"values": list(rise), "duration_s": [5400.0, 7200.0, 9000.0]},
    }
    (folder / "entries" / "e1.json").write_text(
        json.dumps({"versions": [entry]}), encoding="utf-8"
    )
    shapes = Table.of(
        _shapes(list(signatures.values()), [7000.0, 7400.0]),
        kind="series",
        compare="shape",
        method=METHOD,
    )
    t = np.arange(0, 86400, 60.0)
    recording: Recording = recording_from_arrays(
        t, np.zeros(len(t)), label="c0", session="example", campaign="a", taxon=TAXON
    )
    return {
        "families": Table.of(families, label="example", method=METHOD, kind="series"),
        "shapes": [shapes],
        "recordings": [recording],
    }, {
        "catalogues": {
            "choice": "all",
            "catalogues": [
                {
                    "id": "c1",
                    "name": "made up",
                    "read_only": False,
                    "folder": str(folder),
                }
            ],
        },
        "surrogates": 99,
    }
