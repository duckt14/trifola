# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""``trifola discovery``: claims, with everything needed to check them.

``claims`` runs a patch (from the cache when nothing changed) and lists the
claims its run supports; ``create`` writes a discovery package from that run
(``docs/DISCOVERY.md``); ``list`` shows a project's discoveries and their
versions; ``show`` and ``verify`` read a discovery package, wherever it came
from. ``rerun`` does a discovery again in a new project and writes the
receipt of the reproduction; ``receipt`` reads one; ``record`` keeps it in
the catalogue of motifs, beside the sightings.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from trifola.cli.commands import find_patch, parse_setting, registry_for
from trifola.core.project import Project, ProjectError
from trifola.engine import discovery, environments, sharing
from trifola.engine.discovery import (
    EMBED_LIMIT,
    EMBEDDINGS,
    KIND_WORDS,
    KINDS,
    Claim,
    DiscoveryError,
    DiscoveryPlan,
)
from trifola.engine.patch import Patch, PatchError
from trifola.engine.plan import PlanError
from trifola.engine.reproduction import ReproductionError
from trifola.engine.runner import Engine, RunResult
from trifola.engine.sharing import LICENCES, Author, SharingError

EXIT_OK = 0
EXIT_REFUSED = 3


def add_parser(commands: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    """Add ``discovery`` and its actions to the command line."""
    found = commands.add_parser(
        "discovery",
        help="Discovery packages: claims, with everything needed to check them.",
    )
    actions = found.add_subparsers(
        dest="discovery_command", metavar="action", required=True
    )

    def run_arguments(parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--project", type=Path, required=True, help="the project folder"
        )
        parser.add_argument(
            "--patch",
            required=True,
            help="a patch of the project (by name), a patch file, or a bundled one",
        )
        parser.add_argument(
            "--set",
            action="append",
            default=[],
            metavar="KEY.PARAM=VALUE",
            help="a parameter as it was run (repeat)",
        )

    claims = actions.add_parser(
        "claims",
        help="Run a patch (from the cache if nothing changed) and list its claims.",
    )
    run_arguments(claims)

    create = actions.add_parser(
        "create",
        help="Write a discovery package from a run of a patch.",
        description=(
            "Run the patch (from the cache when nothing changed) and write a "
            "discovery: its claims, the data it read, the method (patch, "
            "parameters, nodes' code, environment) and the results expected."
        ),
    )
    run_arguments(create)
    create.add_argument("--out", type=Path, required=True, help="a new or empty folder")
    create.add_argument("--title", required=True, help="what the discovery is about")
    create.add_argument(
        "--author",
        action="append",
        default=[],
        required=True,
        help='"Name" or "Name <https://orcid.org/...>"; repeat for several',
    )
    create.add_argument(
        "--licence",
        choices=list(LICENCES),
        default="cc-by-4.0",
        help="cc-by-4.0: users must credit you (default); cc0-1.0: no condition",
    )
    create.add_argument(
        "--description", default="", help="what the discovery shows, in a few sentences"
    )
    create.add_argument(
        "--keyword", action="append", default=[], help="a keyword (repeat for several)"
    )
    create.add_argument(
        "--claim",
        action="append",
        default=[],
        metavar="ID[=KIND]",
        help="a claim to keep (all by default), as 'claims' lists it; =positive, "
        "=negative or =descriptive changes its kind",
    )
    create.add_argument(
        "--say",
        action="append",
        default=[],
        metavar="TEXT",
        help="a descriptive claim in your own words (repeat)",
    )
    create.add_argument(
        "--words",
        action="append",
        default=[],
        metavar="ID=TEXT",
        help="say a claim in your own words",
    )
    create.add_argument(
        "--embed",
        choices=EMBEDDINGS,
        default="auto",
        help=f"the data inside: auto (up to --limit-mb), always, never "
        f"(default auto, {EMBED_LIMIT // 1_000_000} MB)",
    )
    create.add_argument(
        "--limit-mb",
        type=float,
        default=EMBED_LIMIT / 1e6,
        help="the most data, in MB, that --embed auto puts inside",
    )
    create.add_argument(
        "--data-url", default="", help="where the data are, or will be, published"
    )
    create.add_argument(
        "--texts",
        type=Path,
        help="notes to change or remove as they leave (as 'trifola share texts' "
        "writes them); names stay",
    )
    create.add_argument(
        "--format",
        choices=["csv", "parquet", "both"],
        default="csv",
        help="how to write the data inside (default csv, which opens anywhere)",
    )
    create.add_argument(
        "--version-of", default="", metavar="ID", help="a new version of this discovery"
    )
    create.add_argument("--changes", default="", help="what changed, for a new version")
    create.add_argument("--zip", action="store_true", help="also write it as a .zip")

    listing = actions.add_parser("list", help="The discoveries of a project.")
    listing.add_argument(
        "--project", type=Path, required=True, help="the project folder"
    )

    shown = actions.add_parser("show", help="What a discovery package claims.")
    shown.add_argument("folder", type=Path, help="the discovery (its folder)")

    verify = actions.add_parser(
        "verify", help="Check a discovery package's files and, if at hand, its data."
    )
    verify.add_argument("folder", type=Path, help="the discovery (its folder)")
    verify.add_argument(
        "--data", type=Path, help="the data package, when it travels apart"
    )

    again = actions.add_parser(
        "rerun",
        help="Do a discovery again in a new project, and say how close it came.",
        description=(
            "Check the discovery, import its data into a new project, run its "
            "patch with the discovery's own nodes, compare with what it expected "
            "(identical, equivalent, conclusions confirmed, different) and write "
            "the receipt, reproduction.json."
        ),
    )
    again.add_argument("folder", type=Path, help="the discovery (its folder)")
    again.add_argument(
        "--into", type=Path, required=True, help="a new or empty folder for the project"
    )
    again.add_argument("--data", type=Path, help="the data package, when apart")
    again.add_argument(
        "--author", default="", help='who does it again: "Name <https://orcid.org/...>"'
    )
    again.add_argument(
        "--rebuild-environment",
        action="store_true",
        help="rebuild the discovery's environment (its libraries at their "
        "versions; needs the network) instead of running in this TRIFOLA's",
    )

    receipt = actions.add_parser(
        "receipt", help="Read a receipt of reproduction, its seal checked."
    )
    receipt.add_argument("path", type=Path, help="reproduction.json, or its folder")

    record = actions.add_parser(
        "record",
        help="Keep a receipt's reproductions in your catalogue of motifs.",
    )
    record.add_argument("path", type=Path, help="reproduction.json, or its folder")
    record.add_argument("--notes", default="", help="a note kept with them")


def run(arguments: argparse.Namespace) -> int:
    """Carry out a ``discovery`` action."""
    action = arguments.discovery_command
    try:
        if action == "show":
            print(discovery.describe(discovery.read(arguments.folder)))
            return EXIT_OK
        if action == "verify":
            check = discovery.verify_discovery(arguments.folder, arguments.data)
            print(check.words[:1].upper() + check.words[1:] + ".")
            return EXIT_OK if check.ok else EXIT_REFUSED
        if action == "list":
            return _list(arguments.project)
        if action in ("rerun", "receipt", "record"):
            return _reproduce(action, arguments)
        project = Project.open(arguments.project)
        result = ran(project, arguments.patch, arguments.set)
        if action == "claims":
            return _claims(project, result)
        return _create(project, result, arguments)
    except (
        DiscoveryError,
        SharingError,
        ProjectError,
        PatchError,
        PlanError,
        ReproductionError,
        OSError,
        ValueError,
    ) as problem:
        print(f"trifola discovery: {problem}", file=sys.stderr)
        return EXIT_REFUSED


def patch_of(project: Project, text: str) -> Patch:
    """A patch of the project by name, else a patch file or a bundled patch."""
    own = project.folder / "patches" / f"{text}.json"
    return Patch.load(own if own.is_file() else find_patch(text))


def ran(project: Project, text: str, settings: list[str]) -> RunResult:
    """Run a patch in the project: from the cache when nothing changed."""
    patch = patch_of(project, text)
    for setting in settings:
        key, param, value = parse_setting(setting)
        patch = patch.with_params(key, **{param: value})
    engine = Engine(
        project.folder,
        registry_for(project.folder),
        None,
        project.manifest.get("environment"),
        environments.default_environment(),
    )
    print(f"Running '{patch.name}' (from the cache when nothing changed)…", flush=True)
    result = engine.run(engine.plan(patch))
    failed = [k for k, o in result.outcomes.items() if o.state.value in ("Failed",)]
    if failed:
        print(f"  did not finish: {', '.join(failed)}", flush=True)
    return result


def _claims(project: Project, result: RunResult) -> int:
    claims = discovery.drafted_claims(result, project.folder)
    if not claims:
        print("This run supports no claim: no test was made.")
        return EXIT_OK
    for claim in claims:
        p = f" (p = {claim.p:.3g})" if claim.p is not None else ""
        print(f"{claim.id}  [{KIND_WORDS[claim.kind]}]")
        print(f"    {claim.words}{p}")
    print(
        "\nKeep some with --claim ID (all by default), change a kind with "
        "--claim ID=negative, say one in your words with --words ID=TEXT."
    )
    return EXIT_OK


def chosen_claims(
    drafted: list[Claim], keep: list[str], words: list[str], said: list[str]
) -> tuple[Claim, ...]:
    """The claims a person chose, with their kinds and words."""
    by_id = {c.id: c for c in drafted}
    picked: list[Claim] = []
    for text in keep:
        name, _, kind = text.partition("=")
        if name not in by_id:
            raise DiscoveryError(
                f"no claim {name!r}: 'trifola discovery claims' lists them"
            )
        if kind and kind not in KINDS:
            raise DiscoveryError(f"a claim is {', '.join(KINDS)}, not {kind!r}")
        picked.append(replace(by_id[name], kind=kind or by_id[name].kind))
    if not keep:
        picked = list(drafted)
    for text in words:
        name, _, sentence = text.partition("=")
        positions = [i for i, c in enumerate(picked) if c.id == name]
        if not positions or not sentence.strip():
            raise DiscoveryError(
                f"--words needs a chosen claim and a sentence: {text!r}"
            )
        picked[positions[0]] = replace(picked[positions[0]], words=sentence.strip())
    for number, sentence in enumerate(said, start=1):
        picked.append(Claim(f"statement-{number}", "descriptive", sentence.strip()))
    return tuple(picked)


def _create(project: Project, result: RunResult, arguments: argparse.Namespace) -> int:
    texts = {}
    if arguments.texts is not None:
        texts = json.loads(arguments.texts.read_text(encoding="utf-8"))
        if not isinstance(texts, dict):
            raise SharingError(f"{arguments.texts} must hold an object {{key: text}}")
    claims = chosen_claims(
        discovery.drafted_claims(result, project.folder),
        arguments.claim,
        arguments.words,
        arguments.say,
    )
    plan = DiscoveryPlan(
        title=arguments.title,
        authors=tuple(Author.parse(a) for a in arguments.author),
        claims=claims,
        licence=arguments.licence,
        description=arguments.description,
        keywords=tuple(arguments.keyword),
        texts={str(k): str(v) for k, v in texts.items()},
        formats=("csv", "parquet")
        if arguments.format == "both"
        else (arguments.format,),
        embed=arguments.embed,
        limit=int(arguments.limit_mb * 1e6),
        data_url=arguments.data_url,
        version_of=arguments.version_of,
        changes=arguments.changes,
    )
    found = discovery.problems(project, result, plan)
    if found:
        print("The discovery cannot be written yet:", file=sys.stderr)
        for problem in found:
            print(f"  - {problem}", file=sys.stderr)
        return EXIT_REFUSED
    report = discovery.write_discovery(
        project, result, plan, arguments.out, progress=lambda t: print(f"  {t}…")
    )
    where = (
        "inside"
        if report.data_embedded
        else (
            f"referred to (as for the version before): {report.data_folder}"
            if report.data_reused
            else f"beside it, too large to travel inside: {report.data_folder}"
        )
    )
    print(
        f"Written: discovery {report.id[:8]}, version {report.version}, "
        f"{report.claims} claim(s), {len(report.files)} files, in {report.folder}. "
        f"The data ({report.data_size / 1e6:.1f} MB) are {where}. Every file "
        "checks against its SHA-256."
    )
    for warning in report.warnings:
        print(f"Note: {warning}")
    if arguments.zip:
        print(f"Also as one file: {sharing.zip_package(report.folder)}")
        apart = report.data_folder is not None and not report.data_embedded
        if apart and not report.data_reused and report.data_folder is not None:
            print(f"And the data: {sharing.zip_package(report.data_folder)}")
    return EXIT_OK


def _list(folder: Path) -> int:
    project = Project.open(folder)
    found = discovery.ledgers(project.folder)
    if not found:
        print("No discovery yet: trifola discovery create writes one from a run.")
        return EXIT_OK
    for ledger in found:
        print(f"{str(ledger['id'])[:8]}  {ledger['title']}")
        for version in ledger.get("versions", []):
            changes = f": {version['changes']}" if version.get("changes") else ""
            print(
                f"          version {version['version']}, "
                f"{str(version['written_at'])[:10]}, patch '{version['patch']}', "
                f"{version['claims']} claim(s){changes}"
            )
    return EXIT_OK


def _reproduce(action: str, arguments: argparse.Namespace) -> int:
    from trifola.engine import reproduction

    if action == "receipt":
        print(reproduction.describe_receipt(reproduction.read_receipt(arguments.path)))
        print("\nThe seal holds: the receipt is as it was written.")
        return EXIT_OK
    if action == "record":
        recorded = reproduction.record_receipt(arguments.path, arguments.notes)
        held = sum(1 for r in recorded if r.held)
        print(
            f"Recorded {len(recorded)} reproduction(s) in your catalogue: the claim "
            f"held in {held}. trifola catalogue show <entry> shows them."
        )
        return EXIT_OK
    author = Author.parse(arguments.author) if arguments.author.strip() else None
    done = reproduction.rerun(
        arguments.folder,
        arguments.into,
        arguments.data,
        author,
        arguments.rebuild_environment,
        progress=lambda text: print(f"  {text}…", flush=True),
        installed=registry_for,
    )
    print()
    print(reproduction.describe_receipt(reproduction.read_receipt(done.receipt)))
    print(
        f"\nThe receipt: {done.receipt}. Send it to the discovery's authors: "
        "'trifola discovery record' keeps it in their catalogue."
    )
    return EXIT_OK if done.comparison.level != "different" else EXIT_REFUSED
