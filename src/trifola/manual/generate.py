# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Write the manual's generated files: variables, assets and the Reference."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from trifola.cli.commands import LIBRARY, bundled_patches
from trifola.engine.registry import Registry
from trifola.licence import version_of
from trifola.manual import example, reference
from trifola_sdk.guardrails import RULES
from trifola_sdk.references import BIBLIOGRAPHY

SOURCE = "https://github.com/duckt14/trifola/blob/main/"
"""Where a file of the repository can be read."""

REPOSITORY = Path(__file__).resolve().parents[3]
"""The repository: where the changelog is."""

RESOURCES = Path(__file__).resolve().parents[1] / "gui" / "resources"
"""Where the interface keeps the typeface and the logo the manual shares."""

FONTS = (
    "Inter-Regular.ttf",
    "Inter-Italic.ttf",
    "Inter-Medium.ttf",
    "Inter-SemiBold.ttf",
    "OFL.txt",
)
LOGO = "trifola-logo.svg"
LOGO_DARK = "trifola-logo-dark.svg"
"""The logo for the manual's dark theme, written from ``LOGO``."""
LOGO_FILL = "#623E87"
LOGO_FILL_DARK = "#BC96E7"
"""The accents of the light and dark themes (``trifola.gui.theme``)."""
VARIABLES = "_variables.yml"
ASSETS = Path("theme") / "assets"


@dataclass(frozen=True)
class Facts:
    """The numbers the manual quotes, counted from the program itself."""

    version: str
    nodes: int
    templates: int
    guardrails: int
    works: int


def facts() -> Facts:
    """Count the library as installed: nodes, templates, rules, works."""
    registry = Registry([LIBRARY])
    if registry.problems:
        listed = "; ".join(str(problem) for problem in registry.problems)
        raise SystemExit(f"the library has declarations that cannot be read: {listed}")
    works = json.loads((LIBRARY / BIBLIOGRAPHY).read_text(encoding="utf-8"))
    return Facts(
        version=version_of("trifola") or "unknown",
        nodes=len(registry.nodes),
        templates=len(bundled_patches()),
        guardrails=len(RULES),
        works=len(works),
    )


def variables_text(found: Facts, example: list[str] | None = None) -> str:
    """``_variables.yml``, in the plain YAML Quarto reads."""
    return "\n".join(
        [
            "# Written by `python -m trifola.manual` before every render.",
            "# Do not edit: the numbers are counted from the program.",
            f'version: "{found.version}"',
            "library:",
            f"  nodes: {found.nodes}",
            f"  templates: {found.templates}",
            f"  guardrails: {found.guardrails}",
            f"  works: {found.works}",
            *(example or []),
            "",
        ]
    )


def find_manual(start: Path | None = None) -> Path:
    """The manual's folder: the one holding ``_quarto.yml``.

    Quarto says where it is (``QUARTO_PROJECT_DIR``) when it runs the
    pre-render step; otherwise the folder is looked for from ``start`` (the
    current folder) upwards, as ``manual/`` or as the folder itself.
    """
    project = os.environ.get("QUARTO_PROJECT_DIR")
    if project and (Path(project) / "_quarto.yml").is_file():
        return Path(project)
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        for candidate in (folder, folder / "manual"):
            if (candidate / "_quarto.yml").is_file():
                return candidate
    raise SystemExit(
        "no manual found: run this from the repository, or give the manual's "
        "folder (the one with _quarto.yml)"
    )


def _write_if_changed(path: Path, text: str) -> bool:
    """Write only when the content differs, so Quarto's preview stays calm."""
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.write_text(text, encoding="utf-8")
    return True


def _copy_if_changed(source: Path, target: Path) -> bool:
    if target.is_file() and target.read_bytes() == source.read_bytes():
        return False
    shutil.copyfile(source, target)
    return True


def generate(manual: Path) -> list[Path]:
    """Write the generated files into ``manual``; return those that changed."""
    changed: list[Path] = []
    told: list[str] = []
    if (manual / example.DESCRIPTOR).is_file():
        values, made = example.prepare(manual, _write_if_changed)
        told, changed = example.variables_yaml(values), made
    variables = manual / VARIABLES
    if _write_if_changed(variables, variables_text(facts(), told)):
        changed.append(variables)
    assets = manual / ASSETS
    (assets / "fonts").mkdir(parents=True, exist_ok=True)
    for name in FONTS:
        target = assets / "fonts" / name
        if _copy_if_changed(RESOURCES / "fonts" / name, target):
            changed.append(target)
    logo = assets / LOGO
    if _copy_if_changed(RESOURCES / LOGO, logo):
        changed.append(logo)
    dark = assets / LOGO_DARK
    if _write_if_changed(dark, dark_logo((RESOURCES / LOGO).read_text("utf-8"))):
        changed.append(dark)
    changed += reference.write(manual, _write_if_changed)
    for target, text in pages_from_the_program(manual).items():
        if _write_if_changed(manual / target, text):
            changed.append(manual / target)
    return changed


CHANGES = Path("about") / "changelog.qmd"


def pages_from_the_program(manual: Path) -> dict[Path, str]:
    """Pages taken whole from the repository: the changelog, for now."""
    pieces: dict[Path, str] = {}
    changelog = REPOSITORY / "CHANGELOG.md"
    if (manual / CHANGES.parent).is_dir() and changelog.is_file():
        text = changelog.read_text(encoding="utf-8")
        start = text.find("\n## ")  # the title and the opening lines stay out
        # links to files of the repository lead to them on GitHub
        text = re.sub(
            r"\]\((?!https?:|#|mailto:)([^)\s]+)\)",
            lambda m: f"]({SOURCE}{m.group(1).removeprefix('./')})",
            text,
        )
        pieces[CHANGES] = (
            "---\n"
            "# Written by `python -m trifola.manual` from CHANGELOG.md: do not edit.\n"
            'title: "Changelog"\n'
            'subtitle: "Every notable change, newest first."\n'
            "toc-depth: 3\n"
            "toc-expand: 1\n"
            "repo-actions: false\n"
            "---\n\n" + (text[start + 1 :] if start >= 0 else text)
        )
    return pieces


def main(argv: list[str]) -> int:
    """Entry point of ``python -m trifola.manual``."""
    parser = argparse.ArgumentParser(
        prog="python -m trifola.manual",
        description=(
            "Write what the manual takes from the program (its numbers, the "
            "typeface, the logo) before Quarto renders it."
        ),
    )
    parser.add_argument(
        "manual",
        nargs="?",
        type=Path,
        help="the manual's folder (default: found from the current folder)",
    )
    arguments = parser.parse_args(argv)
    manual = arguments.manual.resolve() if arguments.manual else find_manual()
    if not (manual / "_quarto.yml").is_file():
        parser.error(f"{manual} has no _quarto.yml")
    changed = generate(manual)
    print(
        f"Manual prepared: {len(changed)} file(s) updated"
        if changed
        else "Manual prepared: already up to date"
    )
    return 0


def dark_logo(drawing: str) -> str:
    """The logo filled with the dark theme's accent."""
    return drawing.replace(LOGO_FILL, LOGO_FILL_DARK)
