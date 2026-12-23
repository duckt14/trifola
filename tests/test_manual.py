# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The manual: what it takes from the program, and how its pages hold together.

Quarto itself is not needed here; ``scripts/check.sh`` renders the manual
when Quarto is installed, and the Manual workflow always does.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from trifola.cli import main as cli
from trifola.cli.commands import LIBRARY, bundled_patches
from trifola.engine import passive
from trifola.engine.reference import new_node_source
from trifola.engine.registry import Registry
from trifola.manual import Facts, example, facts, find_manual, generate, reference
from trifola.manual.generate import ASSETS, FONTS, LOGO, VARIABLES, main, variables_text
from trifola_sdk.guardrails import RULES
from trifola_sdk.types import TYPES

ROOT = Path(__file__).resolve().parents[1]
MANUAL = ROOT / "manual"


def _config() -> str:
    return (MANUAL / "_quarto.yml").read_text(encoding="utf-8")


def _pages() -> list[Path]:
    return sorted(
        p for p in MANUAL.rglob("*.qmd") if not {"_site", ".quarto"} & set(p.parts)
    )


def test_the_numbers_are_counted_from_the_program() -> None:
    found = facts()
    works = json.loads((LIBRARY / "references.json").read_text(encoding="utf-8"))
    assert found.nodes == len(Registry([LIBRARY]).nodes)
    assert found.templates == len(bundled_patches())
    assert found.guardrails == len(RULES)
    assert found.works == len(works)
    assert found.nodes > 0 and found.templates > 0 and found.works > 0


def test_the_variables_are_plain_yaml_quarto_reads() -> None:
    text = variables_text(Facts("1.2.3", 82, 16, 20, 70))
    assert 'version: "1.2.3"' in text
    assert (
        "library:\n  nodes: 82\n  templates: 16\n  guardrails: 20\n  works: 70" in text
    )
    assert text.endswith("\n")


def test_every_variable_a_page_uses_is_written() -> None:
    told = example.variables(
        {"title": "t", "folder": "f"},
        {
            "session": "s",
            "structure": "",
            "structure_title": "",
            "recordings": [
                {"name": "a", "role": "living specimen", "hours": 1.0},
            ],
        },
    )
    written = (
        {"version"}
        | {f"library.{key}" for key in ("nodes", "templates", "guardrails", "works")}
        | {f"example.{key}" for key in told}
    )
    used = {
        name
        for page in _pages()
        for name in re.findall(
            r"\{\{<\s*var\s+([\w.]+)\s*>\}\}", page.read_text("utf-8")
        )
    }
    assert used, "the manual quotes none of the program's numbers"
    assert used <= written, f"variables never written: {sorted(used - written)}"


def test_generate_writes_variables_typeface_and_logo_once(tmp_path: Path) -> None:
    (tmp_path / "_quarto.yml").write_text("project:\n  type: website\n", "utf-8")
    changed = generate(tmp_path)
    assert (tmp_path / VARIABLES).is_file()
    for name in FONTS:
        assert (tmp_path / ASSETS / "fonts" / name).is_file()
    assert (tmp_path / ASSETS / LOGO).is_file()
    assert (tmp_path / reference.FOLDER / "index.qmd").is_file()
    assert len(changed) > 2 + len(FONTS)
    assert generate(tmp_path) == []  # unchanged files are not rewritten


def test_the_manual_is_found_from_the_repository_and_from_quarto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("QUARTO_PROJECT_DIR", raising=False)
    assert find_manual(ROOT) == MANUAL
    assert find_manual(MANUAL / "theme") == MANUAL
    (tmp_path / "_quarto.yml").write_text("project:\n  type: website\n", "utf-8")
    monkeypatch.setenv("QUARTO_PROJECT_DIR", str(tmp_path))
    assert find_manual(ROOT) == tmp_path


def test_a_folder_without_a_manual_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("QUARTO_PROJECT_DIR", raising=False)
    with pytest.raises(SystemExit):
        main([str(tmp_path)])


def test_quarto_prepares_the_manual_before_every_render() -> None:
    assert re.search(r"pre-render:\s*uv run python -m trifola\.manual", _config())


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """A copy of the manual's sources, prepared as Quarto would prepare it.

    Without pictures of the window: they need Qt, and are tested by
    ``test_gui_screenshots.py``.
    """
    before = os.environ.get("TRIFOLA_MANUAL_PICTURES")
    os.environ["TRIFOLA_MANUAL_PICTURES"] = "off"
    folder = tmp_path_factory.mktemp("manual")
    for path in MANUAL.rglob("*"):
        parts = set(path.relative_to(MANUAL).parts)
        generated = {"_site", ".quarto", "reference", "assets", "example"}
        if path.is_file() and not parts & generated and path.name != "_metadata.yml":
            target = folder / path.relative_to(MANUAL)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())
    descriptor = json.loads((MANUAL / example.DESCRIPTOR).read_text("utf-8"))
    descriptor["source"] = str((MANUAL / descriptor["source"]).resolve())
    (folder / example.DESCRIPTOR).write_text(json.dumps(descriptor), "utf-8")
    try:
        generate(folder)
        yield folder
    finally:
        if before is None:
            os.environ.pop("TRIFOLA_MANUAL_PICTURES", None)
        else:
            os.environ["TRIFOLA_MANUAL_PICTURES"] = before


def _sidebar(config: str) -> tuple[list[str], list[str]]:
    """The pages the sidebar names, and the patterns it lists folders with."""
    pages = re.findall(r"href:\s*([\w./-]+\.qmd)", config)
    patterns = re.findall(r'contents:\s*"([\w./*-]+\.qmd)"', config)
    return pages, patterns


def test_every_page_in_the_navigation_exists(built: Path) -> None:
    pages, patterns = _sidebar(_config())
    assert "index.qmd" in pages
    for page in pages:
        assert (built / page).is_file(), (
            f"the navigation links {page}, which is missing"
        )
    for pattern in patterns:
        assert list(built.glob(pattern)), f"the navigation lists {pattern}: no page"


def test_every_page_is_in_the_navigation(built: Path) -> None:
    pages, patterns = _sidebar(_config())
    for page in sorted(built.rglob("*.qmd")):
        name = page.relative_to(built).as_posix()
        reachable = name in pages or any(Path(name).match(p) for p in patterns)
        assert reachable, f"{name} is not reachable from the sidebar"


def test_generated_files_stay_out_of_git() -> None:
    ignored = (MANUAL / ".gitignore").read_text(encoding="utf-8").split()
    for entry in (
        "/_site/",
        "/.quarto/",
        f"/{VARIABLES}",
        f"/{ASSETS.as_posix()}/",
        f"/{reference.FOLDER}/",
    ):
        assert entry in ignored


def test_the_manual_loads_nothing_from_other_sites() -> None:
    theme = MANUAL / "theme"
    common = (theme / "common.scss").read_text(encoding="utf-8")
    assert "$web-font-path: false;" in common
    for sheet in theme.glob("*.*ss"):
        text = sheet.read_text(encoding="utf-8")
        assert "googleapis" not in text and "@import url(" not in text


# --------------------------------------------------------- the Reference --


def _reference(built: Path) -> dict[str, str]:
    folder = built / reference.FOLDER
    return {
        p.relative_to(folder).as_posix(): p.read_text("utf-8")
        for p in folder.rglob("*.qmd")
    }


def test_every_node_has_its_section_on_its_category_page(built: Path) -> None:
    library = reference.read_library()
    written = _reference(built)
    assert len(library.nodes) == facts().nodes + len(passive.DECLARATIONS)
    for d in library.nodes:
        page = written[library.pages[d.id]]
        assert f"## {d.name} {{#{reference.node_anchor(d.id)} .node}}" in page
        assert f"`{d.id}` · version {d.version}" in page
        for name in (*d.inputs, *d.outputs, *d.params):
            assert f"`{name}`" in page, f"{d.id}: {name} is not on its page"


def test_every_category_is_known_and_described() -> None:
    for category in reference.categories(reference.read_library().nodes):
        assert category in reference.CATEGORY_ORDER, (
            f"{category} has no place in the order"
        )
        assert reference.CATEGORY_WORDS.get(category), f"{category} has no line"


def test_every_guardrail_template_type_and_work_is_written(built: Path) -> None:
    written = _reference(built)
    library = reference.read_library()
    for rule in RULES.values():
        assert (
            f"{{#{reference.rule_anchor(rule.id)} .rule}}" in written["guardrails.qmd"]
        )
    for name, _data in library.templates:
        assert f"`{name}`" in written["templates.qmd"]
    assert len(library.templates) == facts().templates
    for work in library.works:
        assert f"#work-{reference.slug(work['id'])} " in written["bibliography.qmd"]
    for type_name in TYPES:
        assert f"{{#{reference.type_anchor(type_name)} .ptype}}" in written["types.qmd"]
    assert (built / reference.FOLDER / reference.CSL_FILE).is_file()


def test_every_command_is_written(built: Path) -> None:
    page = _reference(built)["command-line.qmd"]

    def walk(parser: argparse.ArgumentParser, path: list[str]) -> None:
        for name, _help, sub in reference._subcommands(parser):
            full = " ".join([*path, name])
            assert f"`{full}` {{#cmd-{reference.slug(full)} .command}}" in page
            walk(sub, [*path, name])

    walk(cli._build_parser(), ["trifola"])


def test_every_argument_of_the_command_explains_itself() -> None:
    # the manual's Command line and --help both say what each argument is for
    missing = []

    def walk(parser: argparse.ArgumentParser, path: list[str]) -> None:
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                helps = {c.dest: c.help for c in action._choices_actions}
                for name, sub in action.choices.items():
                    if not helps.get(name):
                        missing.append(" ".join([*path, name]))
                    walk(sub, [*path, name])
            elif not isinstance(action, argparse._HelpAction) and not action.help:
                missing.append(
                    " ".join(path) + " " + (action.option_strings or [action.dest])[0]
                )

    walk(cli._build_parser(), ["trifola"])
    assert not missing, missing


def test_every_link_inside_the_reference_lands(built: Path) -> None:
    written = _reference(built)
    anchors = {
        page: set(re.findall(r"\{#([\w-]+)", text)) for page, text in written.items()
    }
    for page, text in written.items():
        for target, anchor in re.findall(r"\]\(([\w./-]*?\.html)?#([\w-]+)\)", text):
            goal = (
                (Path(page).parent / target).as_posix().replace(".html", ".qmd")
                if target
                else page
            )
            goal = os.path.normpath(goal)
            assert goal in anchors, f"{page} links {target}, which is not written"
            assert anchor in anchors[goal], (
                f"{page} links {target}#{anchor}: no such place"
            )


def test_nothing_private_is_written(built: Path) -> None:
    home = str(Path.home())
    for text in _reference(built).values():
        assert home not in text
        assert str(ROOT) not in text


# ------------------------------------------------------------ the example --

SESSION = ROOT / "tests" / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"


def test_the_example_is_described_and_found() -> None:
    descriptor = example.read_descriptor(MANUAL)
    assert descriptor["source_path"].exists()
    assert descriptor["licence"] and descriptor["credit"]
    assert re.fullmatch(r"[\w-]+", descriptor["folder"])


def test_the_example_is_offered_imported_and_told(built: Path) -> None:
    folder = built / example.FOLDER
    descriptor = example.read_descriptor(MANUAL)
    with zipfile.ZipFile(folder / f"{descriptor['folder']}.zip") as archive:
        names = archive.namelist()
    assert names and all(n.startswith(descriptor["folder"] + "/") for n in names)
    facts = json.loads((folder / example.FACTS).read_text("utf-8"))
    assert facts["recordings"] and facts["session"] == descriptor["folder"]
    values = (built / VARIABLES).read_text("utf-8")
    assert f'  zip: "{descriptor["folder"]}.zip"' in values
    for recording in facts["recordings"]:
        assert recording["name"] in values
    meta = (built / example.METADATA).read_text("utf-8")
    assert ("csv: true" in meta) == bool(descriptor.get("structure"))


def test_a_usnea_session_shows_its_own_steps(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRIFOLA_MANUAL_PICTURES", "off")
    (tmp_path / example.DESCRIPTOR).write_text(
        json.dumps({"title": "A plant", "source": str(SESSION), "folder": "a-session"}),
        "utf-8",
    )
    values, changed = example.prepare(tmp_path, _write)
    assert values["structure"] == "" and values["count"] == "1"
    assert "usnea: true" in (tmp_path / example.METADATA).read_text("utf-8")
    assert (tmp_path / example.FOLDER / "a-session.zip").is_file()
    assert changed
    again, unchanged = example.prepare(tmp_path, _write)  # not imported twice
    assert again == values and unchanged == []


def _write(path: Path, text: str) -> bool:
    if path.is_file() and path.read_text("utf-8") == text:
        return False
    path.write_text(text, "utf-8")
    return True


def test_a_missing_recording_is_said(tmp_path: Path) -> None:
    (tmp_path / example.DESCRIPTOR).write_text(
        json.dumps({"title": "t", "source": "nowhere", "folder": "f"}), "utf-8"
    )
    with pytest.raises(SystemExit, match="no recording"):
        example.read_descriptor(tmp_path)


# ------------------------------------------------------- Writing nodes --


def test_the_new_node_shown_is_what_new_node_writes() -> None:
    page = (MANUAL / "writing" / "first-node.qmd").read_text("utf-8")
    source = new_node_source("Pulse rate", "My nodes", "First steps")
    assert "```python\n" + source.rstrip("\n") + "\n```" in page


def test_the_changelog_is_taken_from_the_repository(built: Path) -> None:
    page = (built / "about" / "changelog.qmd").read_text("utf-8")
    assert page.startswith("---\n") and "## [Unreleased]" in page
    assert "](docs/" not in page  # links to the repository lead to GitHub
