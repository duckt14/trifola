# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The manual: what it takes from the program, and how its pages hold together.

Quarto itself is not needed here; ``scripts/check.sh`` renders the manual
when Quarto is installed, and the Manual workflow always does.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from mycelia.cli.commands import LIBRARY, bundled_patches
from mycelia.engine.registry import Registry
from mycelia.manual import Facts, facts, find_manual, generate
from mycelia.manual.generate import ASSETS, FONTS, LOGO, VARIABLES, main, variables_text
from mycelia_sdk.guardrails import RULES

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
    written = {"version"} | {
        f"library.{key}" for key in ("nodes", "templates", "guardrails", "works")
    }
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
    assert len(changed) == 2 + len(FONTS)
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
    assert re.search(r"pre-render:\s*uv run python -m mycelia\.manual", _config())


def test_every_page_in_the_navigation_exists() -> None:
    linked = re.findall(r"href:\s*([\w./-]+\.qmd)", _config())
    assert "index.qmd" in linked
    for page in linked:
        assert (MANUAL / page).is_file(), (
            f"the navigation links {page}, which is missing"
        )


def test_every_page_is_in_the_navigation() -> None:
    linked = set(re.findall(r"href:\s*([\w./-]+\.qmd)", _config()))
    for page in _pages():
        name = page.relative_to(MANUAL).as_posix()
        assert name in linked, f"{name} is not reachable from the sidebar"


def test_generated_files_stay_out_of_git() -> None:
    ignored = (MANUAL / ".gitignore").read_text(encoding="utf-8").split()
    for entry in ("/_site/", "/.quarto/", f"/{VARIABLES}", f"/{ASSETS.as_posix()}/"):
        assert entry in ignored


def test_the_manual_loads_nothing_from_other_sites() -> None:
    theme = MANUAL / "theme"
    common = (theme / "common.scss").read_text(encoding="utf-8")
    assert "$web-font-path: false;" in common
    for sheet in theme.glob("*.*ss"):
        text = sheet.read_text(encoding="utf-8")
        assert "googleapis" not in text and "@import url(" not in text
