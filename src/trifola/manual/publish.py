# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The website and the manual, put together as GitHub Pages serves them.

``python -m trifola.manual.publish OUT`` writes into ``OUT``:

- the pages of the website (``site/*.html``), with their stylesheet of
  fonts, the Inter typeface and the logo, copied from the interface;
- the manual, as Quarto rendered it (``manual/_site``), under ``manual/``;
- ``CNAME``, the site's own domain (:data:`DOMAIN`).

Before writing, it checks that the numbers the landing page shows (nodes,
templates, guardrails, works) are the program's: a page that says 82 nodes
when there are 83 is refused, with the numbers to write.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

from trifola.manual.generate import FONTS, LOGO, RESOURCES, facts

REPOSITORY = Path(__file__).resolve().parents[3]
SITE = REPOSITORY / "site"
MANUAL = REPOSITORY / "manual" / "_site"
DOMAIN = "trifola.org"
"""Where the website and the manual are published."""

FACTS_SHOWN = {
    "nodes": "nodes in the library",
    "templates": "ready-made patches",
    "guardrails": "guardrails",
    "works": "published works",
}
"""What the landing page says after each number, by fact."""


def numbers_shown(page: str) -> dict[str, int]:
    """The numbers of the landing page's facts, by fact."""
    shown: dict[str, int] = {}
    for count, words in re.findall(
        r'<strong data-count="(\d+)">\d+</strong><span>([^<]+)</span>', page
    ):
        for fact, start in FACTS_SHOWN.items():
            if words.startswith(start):
                shown[fact] = int(count)
    return shown


def disagreements(page: str) -> list[str]:
    """Where the landing page and the program disagree, said for a person."""
    found = facts()
    shown = numbers_shown(page)
    said = []
    for fact in FACTS_SHOWN:
        real = getattr(found, fact)
        if shown.get(fact) != real:
            said.append(
                f"the landing page shows {shown.get(fact)} {fact}; there are {real}"
            )
    return said


def publish(out: Path, site: Path = SITE, manual: Path = MANUAL) -> list[Path]:
    """Write the website and the manual into ``out``; return what was written."""
    index = (site / "index.html").read_text(encoding="utf-8")
    wrong = disagreements(index)
    if wrong:
        raise SystemExit("site/index.html must be corrected: " + "; ".join(wrong))
    if not (manual / "index.html").is_file():
        raise SystemExit("the manual is not rendered: run `quarto render manual` first")
    if out.exists():
        shutil.rmtree(out)
    (out / "fonts").mkdir(parents=True)
    written: list[Path] = []
    for page in [*sorted(site.glob("*.html")), site / "fonts.css"]:
        shutil.copyfile(page, out / page.name)
        written.append(out / page.name)
    for name in FONTS:
        shutil.copyfile(RESOURCES / "fonts" / name, out / "fonts" / name)
        written.append(out / "fonts" / name)
    shutil.copyfile(RESOURCES / LOGO, out / LOGO)
    written.append(out / LOGO)
    shutil.copytree(manual, out / "manual")
    written.append(out / "manual")
    (out / "CNAME").write_text(DOMAIN + "\n", encoding="utf-8")
    written.append(out / "CNAME")
    return written


def main(argv: list[str]) -> int:
    """Entry point of ``python -m trifola.manual.publish``."""
    parser = argparse.ArgumentParser(
        prog="python -m trifola.manual.publish",
        description="Put the website and the rendered manual together, for Pages.",
    )
    parser.add_argument("out", type=Path, help="the folder to write (emptied first)")
    arguments = parser.parse_args(argv)
    written = publish(arguments.out.resolve())
    print(f"Website and manual written: {len(written)} entries")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
