# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Families of motifs proposed for the catalogue; a person decides.

*Motif families* tells whether the motifs found fall into families beyond
chance. This node turns each such family into a proposed entry of the
catalogue of motifs (``docs/CATALOGUE.md``): its organism, the method it was
found with, its prototype and how much its members vary, the test that told
it from chance, and the sessions it comes from. Nothing is catalogued here:
after the run the proposals wait in the project, and a person accepts them
(with a name of their own) or declines them, with ``mycelia catalogue
accept`` or ``decline``.

**What is proposed.** Only families found beyond chance (the partition of
*Motif families* passed its tests) with at least *Fewest members* motifs.
A continuum of forms, or motifs too few to test, gives no proposal: there is
no family to catalogue, and the node says so.

**The prototype** is the family's medoid (the member closest on average to
the others), as its signature was compared; its *spread*, point by point, is
the root mean square of the members' distance from it there. The durations
are the shortest, median and longest member; the occurrences are counted
when the occurrences with families are linked.

**The organism** comes from the recordings linked: their campaign and its
description (*Organism* in the Data section). A proposal from recordings of
organisms not described, or of different organisms, is made but cannot be
accepted until that is put right.
"""

import hashlib
import json
from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Events, Problem, Recording, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.catalogue import method_key, taxon_name
from mycelia_sdk.report import literal, number, say
from mycelia_sdk.report import section as report_section

NODE = {
    "id": "mycelia.motifs.catalogue_propose",
    "name": "Catalogue propose",
    "category": "Motifs",
    "summary": {
        "does": (
            "Proposes the families of motifs found beyond chance as entries of "
            "the catalogue."
        ),
        "when": "After Motif families, to keep what was found for later comparison.",
        "gives": (
            "One proposed entry per family, waiting for a person to accept "
            "or decline it."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "kaufman1990",
            "role": "method",
            "note": (
                "the medoid: the member closest on average to the others, as the "
                "prototype"
            ),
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
            "description": (
                "The shapes the families were made from (Motif search or Event "
                "sequence motifs)."
            ),
        },
        "recordings": {
            "type": "Recording",
            "label": "Recordings",
            "multiple": True,
            "description": (
                "The recordings the motifs were found in: their organism and "
                "sessions go with the proposal."
            ),
        },
        "occurrences": {
            "type": "Events",
            "label": "Occurrences",
            "optional": True,
            "description": "The occurrences with families, to count them.",
        },
    },
    "outputs": {
        "proposals": {
            "type": "Table",
            "label": "Proposals",
            "description": (
                "One row per family proposed, with whether it can be accepted as it is."
            ),
        },
        "prototypes": {
            "type": "Table",
            "label": "Prototypes",
            "description": "Each proposed family's prototype, point by point.",
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "least_members": {
            "type": "int",
            "default": 2,
            "min": 2,
            "label": "Fewest members",
            "description": "A family needs at least this many motifs to be proposed.",
        },
    },
    "example": "example",
}

PROPOSAL_COLUMNS = [
    "proposal",
    "family",
    "name",
    "motif",
    "organism",
    "ready",
    "needs",
    "members",
    "occurrences",
    "shortest_s",
    "median_s",
    "longest_s",
    "p",
    "method",
    "entry",
]


def identity(*parts: Any) -> str:
    """An id that is the same whenever the same thing is proposed again."""
    text = json.dumps(parts, sort_keys=True, default=str)
    return hashlib.blake2b(text.encode("utf-8"), digest_size=16).hexdigest()


def origin(recordings: list[Recording]) -> tuple[dict[str, Any], str, list[str], str]:
    """The organism (taxon), campaign and sessions of the recordings.

    Returns:
        The taxon, the campaign, the sessions and, if they cannot make a
        proposal acceptable, why (empty otherwise).
    """
    taxa = [dict(r.meta.get("taxon") or {}) for r in recordings]
    campaigns = sorted({str(r.meta.get("campaign") or "") for r in recordings})
    sessions: list[str] = []
    for r in recordings:
        named = r.meta.get("sessions") or [r.meta.get("session")]
        for session in named:
            if session and str(session) not in sessions:
                sessions.append(str(session))
    needs = ""
    if not taxa or not all(t.get("kind") for t in taxa):
        needs = (
            "describe the organism of the campaign first (Organism in the Data "
            "section, or mycelia organism set)"
        )
    elif any(t != taxa[0] for t in taxa) or len(campaigns) > 1:
        needs = (
            "the recordings come from different organisms: propose the families "
            "of one organism at a time"
        )
    return (
        (taxa[0] if taxa and not needs else {}),
        ", ".join(campaigns),
        sessions,
        needs,
    )


def signatures_of(shapes: list[Table]) -> dict[str, np.ndarray]:
    """Each motif's signature, by its name."""
    frame = pd.concat([t.data.to_pandas() for t in shapes], ignore_index=True)
    frame = frame.sort_values(["motif", "position"])
    return {
        str(name): part["value"].to_numpy(float)
        for name, part in frame.groupby("motif", sort=False)
    }


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Turn each family found beyond chance into a proposed entry."""
    families: Table = inputs["families"]
    shapes = inputs["shapes"]
    shapes = shapes if isinstance(shapes, list) else [shapes]
    recordings = inputs["recordings"]
    recordings = recordings if isinstance(recordings, list) else [recordings]
    method = dict(families.meta.get("method") or {})
    kind = str(families.meta.get("kind") or "")
    if "family" not in families.data.column_names:
        raise Problem(
            "This table is not the families of motifs.",
            why="Proposals are made from the families Motif families found.",
            fix="Link the Families output of Motif families.",
        )
    if not method:
        raise Problem(
            "The families do not say how their motifs were found.",
            why="An entry of the catalogue records its method, so that it is "
            "compared only with motifs found the same way; these families come "
            "from an older search, or from searches made in different ways.",
            fix="Run the search and Motif families again, from one kind of series.",
        )
    taxon, campaign, sessions, needs = origin(recordings)
    members = families.data.to_pandas()
    signatures = signatures_of(shapes)
    counts: dict[int, int] = {}
    occurrences: Events | None = inputs.get("occurrences")
    if occurrences is not None:
        spots = occurrences.data.to_pandas()
        if "family" in spots:
            counts = {
                int(f): int(n)
                for f, n in spots["family"].dropna().value_counts().items()
            }
    evidence = dict(families.meta.get("evidence") or {})
    valid = bool(families.meta.get("valid"))
    label = families.label or "the motifs"
    rows, points = [], []
    if valid:
        for family, part in members.groupby("family"):
            if len(part) < params["least_members"]:
                continue
            names = [str(m) for m in part["motif"]]
            missing = [m for m in names if m not in signatures]
            if missing:
                raise Problem(
                    f"The shapes of {len(missing)} motifs of family {family} are "
                    "not linked.",
                    why="The prototype is made from the members' signatures.",
                    fix="Link the same Shapes that Motif families was given.",
                )
            stack = np.array([signatures[m] for m in names])
            medoid_name = str(part.sort_values("distance_to_medoid")["motif"].iloc[0])
            medoid = signatures[medoid_name]
            spread = np.sqrt(np.mean((stack - medoid) ** 2, axis=0))
            durations = part["duration_s"].to_numpy(float)
            shortest, median, longest = (
                float(durations.min()),
                float(np.median(durations)),
                float(durations.max()),
            )
            occurring = counts.get(int(family), len(part))
            proposal = identity(method, list(map(float, medoid)), sessions, campaign)
            name = f"Family {int(family)} of {label}"
            entry = {
                "id": proposal,
                "name": name,
                "motif": "shape" if kind == "series" else "rhythm",
                "taxon": taxon,
                "method": method,
                "prototype": {
                    "values": [round(float(v), 6) for v in medoid],
                    "spread": [round(float(v), 6) for v in spread],
                    "duration_s": [shortest, median, longest],
                    "members": len(part),
                    "occurrences": occurring,
                },
                "evidence": {
                    "test": str(evidence.get("test", "")),
                    "outcome": str(evidence.get("outcome", "")),
                    "p": evidence.get("p"),
                    "surrogates": int(evidence.get("surrogates") or 0),
                    "words": "",
                },
                "provenance": {
                    "author": "",
                    "sessions": sessions,
                    "organism": campaign,
                },
                "context": "",
                "detector": {},
                "status": "catalogued",
                "version": 1,
                "changed_because": "found",
            }
            rows.append(
                {
                    "proposal": proposal,
                    "family": int(family),
                    "name": name,
                    "motif": entry["motif"],
                    "organism": taxon_name(taxon) if taxon else "",
                    "ready": not needs,
                    "needs": needs,
                    "members": len(part),
                    "occurrences": occurring,
                    "shortest_s": shortest,
                    "median_s": median,
                    "longest_s": longest,
                    "p": evidence.get("p"),
                    "method": method_key(method),
                    "entry": json.dumps(entry, sort_keys=True),
                }
            )
            for position, (value, width) in enumerate(zip(medoid, spread, strict=True)):
                points.append(
                    {
                        "proposal": proposal,
                        "family": int(family),
                        "position": position,
                        "value": float(value),
                        "spread": float(width),
                    }
                )
    proposals = pd.DataFrame(rows, columns=PROPOSAL_COLUMNS)
    prototypes = pd.DataFrame(
        points, columns=["proposal", "family", "position", "value", "spread"]
    )
    if not valid:
        why = say(
            "No family to propose: {outcome}.",
            outcome=literal(str(evidence.get("outcome") or "families not tested")),
        )
        headline = (
            "No family to propose for the catalogue: none was found beyond chance"
        )
    elif not rows:
        why = say(
            "No family has at least {least} motifs.", least=params["least_members"]
        )
        headline = "No family large enough to propose for the catalogue"
    else:
        why = say(
            "Families proposed for the catalogue: {n}; a person accepts or "
            "declines each.",
            n=len(rows),
        )
        headline = (
            f"{plain.counted(len(rows), 'family', 'families')} proposed for the "
            "catalogue, waiting for a person to accept or decline them"
        )
    paragraphs = [why]
    if rows and needs:
        paragraphs.append(
            say("They cannot be accepted yet: {needs}.", needs=literal(needs))
        )
    if rows:
        paragraphs.append(
            say(
                "Organism: {organism}; method: {method}.",
                organism=literal(taxon_name(taxon) if taxon else "not described"),
                method=literal(str(method.get("series", ""))),
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Catalogue proposals: {label}", label=label),
        subject=label,
        paragraphs=paragraphs,
        numbers=[number(say("Proposals"), literal(str(len(rows))), key=True)],
    )
    ctx.log(f"{len(rows)} proposals")
    ctx.headline(headline)
    return {
        "proposals": Table.of(
            proposals,
            {"shortest_s": "s", "median_s": "s", "longest_s": "s"},
            label=label,
            catalogue="proposals",
        ),
        "prototypes": Table.of(prototypes, label=label),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Three families of forms, from a described fungus."""
    from mycelia_sdk.series import recording_from_arrays

    from .motif_families import run as families_run
    from .motif_families import synthetic

    shapes = synthetic("families", 1)
    shapes = Table(
        shapes.data,
        shapes.units,
        {
            **shapes.meta,
            "method": {
                "node": "mycelia.motifs.motif_search",
                "version": "1",
                "compare": "shape",
                "series": "dispersion (MAD), windows of 600 s",
                "points": 32,
            },
        },
    )
    found = families_run(
        {"shapes": [shapes]},
        {
            "duration_weight": 0.5,
            "k_min": 2,
            "k_max": 6,
            "null_clouds": 15,
            "resamplings": 8,
            "min_stability": 0.6,
            "alpha": 0.05,
        },
        ctx,
    )
    t = np.arange(0, 86400, 60.0)
    recording = recording_from_arrays(
        t,
        np.zeros(len(t)),
        None,
        None,
        label="c0",
        session="example",
        campaign="example fungus",
        taxon={
            "kind": "fungus",
            "genus": "Schizophyllum",
            "species": "commune",
            "unidentified": False,
            "description": "",
        },
    )
    return {
        "families": found["families"],
        "shapes": [shapes],
        "recordings": [recording],
    }, {}
