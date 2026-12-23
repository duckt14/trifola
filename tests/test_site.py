# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The website: its numbers, its links and how it is put together with the manual."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from trifola.manual import facts
from trifola.manual import publish as publishing
from trifola.manual.generate import FONTS, LOGO

SITE = publishing.SITE
PAGES = sorted(SITE.glob("*.html"))
MANUAL_SOURCES = publishing.REPOSITORY / "manual"


def test_the_site_has_its_three_pages() -> None:
    assert [page.name for page in PAGES] == ["index.html", "roadmap.html", "story.html"]


def test_the_landing_page_shows_the_programs_numbers() -> None:
    found = facts()
    shown = publishing.numbers_shown((SITE / "index.html").read_text(encoding="utf-8"))
    assert shown == {
        "nodes": found.nodes,
        "templates": found.templates,
        "guardrails": found.guardrails,
        "works": found.works,
    }, "change the numbers in site/index.html (data-count and the text)"


def test_a_wrong_number_is_named() -> None:
    page = (SITE / "index.html").read_text(encoding="utf-8")
    wrong = re.sub(
        r'data-count="\d+">\d+</strong><span>nodes',
        'data-count="1">1</strong><span>nodes',
        page,
    )
    said = f"the landing page shows 1 nodes; there are {facts().nodes}"
    assert publishing.disagreements(wrong) == [said]


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_a_page_loads_nothing_from_other_sites(page: Path) -> None:
    text = page.read_text(encoding="utf-8")
    loaded = re.findall(r'<(?:link|script|img)[^>]+(?:href|src)="(https?:[^"]+)"', text)
    assert loaded == []
    assert "@import" not in text


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_every_link_inside_the_site_leads_somewhere(page: Path) -> None:
    text = page.read_text(encoding="utf-8")
    for target in re.findall(r'href="([^"#:]+)(?:#[^"]*)?"', text):
        if target.startswith("manual/"):
            rest = target.removeprefix("manual/") or "index.html"
            source = MANUAL_SOURCES / Path(rest).with_suffix(".qmd")
            generated = rest.startswith("reference/")
            assert generated or source.is_file(), f"{page.name} links {target}"
        elif target != LOGO:  # the logo is copied from the interface by publish
            assert (SITE / target).is_file(), f"{page.name} links {target}"


def test_the_typeface_the_site_asks_for_is_served() -> None:
    css = (SITE / "fonts.css").read_text(encoding="utf-8")
    served = sorted(name for name in FONTS if name.endswith(".ttf"))
    assert sorted(re.findall(r'url\("fonts/([^"]+)"\)', css)) == served


def test_publish_puts_the_site_and_the_manual_together(tmp_path: Path) -> None:
    manual = tmp_path / "rendered"
    (manual / "start").mkdir(parents=True)
    (manual / "index.html").write_text("<html></html>", encoding="utf-8")
    (manual / "start" / "installing.html").write_text("<html></html>", encoding="utf-8")
    out = tmp_path / "pages"
    (out / "stale").mkdir(parents=True)
    publishing.publish(out, manual=manual)
    names = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    assert names == {
        "index.html",
        "story.html",
        "roadmap.html",
        "fonts.css",
        LOGO,
        *(f"fonts/{name}" for name in FONTS),
        "manual/index.html",
        "manual/start/installing.html",
        "CNAME",
    }
    assert (out / "CNAME").read_text(encoding="utf-8") == "trifola.org\n"


def test_the_domain_is_the_one_everything_names() -> None:
    root = publishing.REPOSITORY
    quarto = (root / "manual" / "_quarto.yml").read_text(encoding="utf-8")
    assert f"site-url: https://{publishing.DOMAIN}/manual/" in quarto
    for name in ("pyproject.toml", "CITATION.cff", "README.md"):
        assert f"https://{publishing.DOMAIN}/" in (root / name).read_text(
            encoding="utf-8"
        )


def test_publish_wants_the_manual_rendered_first(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="quarto render manual"):
        publishing.publish(tmp_path / "pages", manual=tmp_path / "nothing")


def test_publish_refuses_a_landing_page_with_old_numbers(tmp_path: Path) -> None:
    site = tmp_path / "site"
    site.mkdir()
    page = (SITE / "index.html").read_text(encoding="utf-8")
    page = re.sub(
        r'data-count="\d+">\d+</strong><span>ready',
        'data-count="2">2</strong><span>ready',
        page,
    )
    (site / "index.html").write_text(page, encoding="utf-8")
    with pytest.raises(SystemExit, match="shows 2 templates"):
        publishing.publish(tmp_path / "pages", site=site, manual=tmp_path)


def test_the_pages_workflow_renders_and_publishes() -> None:
    workflows = publishing.REPOSITORY / ".github" / "workflows"
    workflow = (workflows / "pages.yml").read_text(encoding="utf-8")
    for step in (
        "quarto render manual",
        "TRIFOLA_MANUAL_PICTURES: required",
        "python -m trifola.manual.publish _pages",
        "actions/upload-pages-artifact",
        "actions/deploy-pages",
        "pages: write",
        "id-token: write",
    ):
        assert step in workflow


def test_the_readme_shows_the_programs_numbers_and_pictures() -> None:
    root = publishing.REPOSITORY
    readme = (root / "README.md").read_text(encoding="utf-8")
    found = facts()
    line = (
        f"**{found.nodes} nodes · {found.templates} ready-made patches · "
        f"{found.guardrails} guardrails · {found.works} published works**"
    )
    assert line in readme, "change the numbers in README.md"
    for picture in re.findall(r'(?:src|srcset)="(docs/images/[^"]+)"', readme):
        assert (root / picture).is_file(), picture
    assert "USNEA" not in readme
