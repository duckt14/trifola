# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What a node rests on: the published works it cites, and how.

A node may declare ``references``: a list of citations, each naming a work
and saying what the node owes it. The field is optional (a node that only
moves data has nothing to cite), and a node cites only what it uses.

Each citation is a dictionary::

    {"key": "benjamini1995", "role": "method",
     "note": "the correction across channels"}

* ``key`` names a work in a bibliography (see below), or in ``work``;
* ``role`` says what the node owes it (:data:`ROLES`);
* ``note`` (optional) says it in a few words, for the reader;
* ``work`` (optional) is the work itself, as a CSL-JSON item, for a node
  that travels without a bibliography.

**The bibliography.** Works are described once, in a file named
``references.json`` in CSL-JSON (the format of Zotero, Pandoc and Quarto: a
list of items, each with an ``id``), and nodes refer to them by ``id``. The
bibliography of a node is the nearest ``references.json`` in the node's own
folder or in a folder above it: MYCELIA's library keeps one for all its
nodes, and a folder of someone's nodes can keep its own. A key found nowhere
is said by ``mycelia node check`` and shown as such; it never stops a node.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BIBLIOGRAPHY = "references.json"
"""The file name of a bibliography, in a node's folder or above it."""

ROLES: dict[str, str] = {
    "method": "the node computes what this work describes",
    "adapted": "the node follows this work, with the changes its note says",
    "background": "what the node rests on: evidence, a known pitfall, a reason",
}
"""What a node may owe a work."""

_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]*$")
_CITATION_KEYS = frozenset({"key", "role", "note", "work"})


@dataclass(frozen=True)
class Citation:
    """A node's citation of a work, as declared."""

    key: str
    role: str
    note: str = ""
    work: dict[str, Any] | None = None
    """The work itself, when the node carries it (CSL-JSON)."""


def parse_references(raw: Any, problems: list[str]) -> tuple[Citation, ...]:
    """Check a declaration's ``references`` and build its citations.

    Every problem found is appended to ``problems``; citations that are
    wrong are left out.
    """
    if raw is None:
        return ()
    if not isinstance(raw, list | tuple):
        problems.append("'references' must be a list of citations")
        return ()
    found: list[Citation] = []
    seen: set[str] = set()
    for number, entry in enumerate(raw, start=1):
        where = f"reference {number}"
        if not isinstance(entry, dict):
            problems.append(f"{where} must be a dictionary")
            continue
        extra = sorted(set(entry) - _CITATION_KEYS)
        if extra:
            problems.append(f"{where} has unknown keys {extra}")
        key = entry.get("key")
        if not isinstance(key, str) or not _KEY.match(key):
            problems.append(f"{where} needs a 'key': letters, digits, _ . : -")
            continue
        role = entry.get("role")
        if role not in ROLES:
            problems.append(
                f"reference '{key}' needs a 'role': one of " + ", ".join(ROLES)
            )
            continue
        note = entry.get("note", "")
        if not isinstance(note, str):
            problems.append(f"reference '{key}': 'note' must be text")
            note = ""
        work = entry.get("work")
        if work is not None:
            work_problems = item_problems(work)
            if work_problems:
                problems.extend(f"reference '{key}': {p}" for p in work_problems)
                continue
            work = {**work, "id": key}
        if key in seen:
            problems.append(f"reference '{key}' is cited twice")
            continue
        seen.add(key)
        found.append(Citation(key, str(role), note.strip(), work))
    return tuple(found)


def item_problems(item: Any) -> list[str]:
    """What keeps a CSL-JSON item from being shown as a reference."""
    if not isinstance(item, dict):
        return ["a work must be a dictionary (CSL-JSON)"]
    problems = []
    if not isinstance(item.get("type"), str):
        problems.append("a work needs its 'type' (article-journal, book, …)")
    if not isinstance(item.get("title"), str) or not item["title"].strip():
        problems.append("a work needs its 'title'")
    if not year_of(item):
        problems.append("a work needs its year ('issued')")
    if not (item.get("author") or item.get("editor") or item.get("publisher")):
        problems.append("a work needs its authors (or its publisher)")
    return problems


# ------------------------------------------------------------ bibliography --


class Bibliography:
    """Works by key, read from ``references.json`` files (CSL-JSON)."""

    def __init__(self, items: Iterable[dict[str, Any]] = ()) -> None:
        self.items: dict[str, dict[str, Any]] = {}
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                self.items.setdefault(item["id"], item)

    @classmethod
    def read(cls, path: Path) -> Bibliography:
        """The bibliography in a file; empty when it cannot be read."""
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        return cls(document if isinstance(document, list) else ())

    def get(self, key: str) -> dict[str, Any] | None:
        """The work with this key, if described."""
        return self.items.get(key)

    def __len__(self) -> int:
        return len(self.items)


_READ: dict[tuple[str, int], Bibliography] = {}


def bibliography_for(node_path: Path | None) -> tuple[Bibliography, Path | None]:
    """The nearest bibliography above a node file, and where it is."""
    if node_path is None:
        return Bibliography(), None
    for folder in Path(node_path).resolve().parents:
        candidate = folder / BIBLIOGRAPHY
        if candidate.is_file():
            key = (str(candidate), candidate.stat().st_mtime_ns)
            if key not in _READ:
                _READ[key] = Bibliography.read(candidate)
            return _READ[key], candidate
    return Bibliography(), None


def citations_of(declaration: Any) -> list[tuple[Citation, dict[str, Any] | None]]:
    """A declaration's citations, each with its work (None when not found)."""
    bibliography, _where = bibliography_for(getattr(declaration, "path", None))
    return resolve(getattr(declaration, "references", ()), bibliography)


def resolve(
    citations: Sequence[Citation], bibliography: Bibliography
) -> list[tuple[Citation, dict[str, Any] | None]]:
    """Each citation with its work: its own, the bibliography's, or None."""
    return [(c, c.work or bibliography.get(c.key)) for c in citations]


# --------------------------------------------------------------- wording --


def year_of(item: dict[str, Any]) -> str:
    """The year a work was issued, as text ("" when not said)."""
    issued = item.get("issued")
    if isinstance(issued, dict):
        parts = issued.get("date-parts")
        if (
            isinstance(parts, list)
            and parts
            and isinstance(parts[0], list)
            and parts[0]
        ):
            return str(parts[0][0])
        if isinstance(issued.get("literal"), str):
            return str(issued["literal"])
    return ""


def _initials(given: str) -> str:
    pieces = [p for p in re.split(r"[\s.]+", given) if p]
    out = []
    for piece in pieces:
        # Hyphenated names keep their hyphen: Jean-Pierre -> J.-P.
        out.append("-".join(part[0] + "." for part in piece.split("-") if part))
    return " ".join(out)


def _person(person: dict[str, Any]) -> str:
    if "literal" in person:
        return str(person["literal"])
    family = str(person.get("family", "")).strip()
    particle = str(person.get("non-dropping-particle", "")).strip()
    if particle:
        family = f"{particle} {family}"
    given = _initials(str(person.get("given", "")))
    suffix = str(person.get("suffix", "")).strip()
    name = f"{family}, {given}" if given else family
    return f"{name}, {suffix}" if suffix else name


def _family(person: dict[str, Any]) -> str:
    if "literal" in person:
        return str(person["literal"])
    particle = str(person.get("non-dropping-particle", "")).strip()
    family = str(person.get("family", "")).strip()
    return f"{particle} {family}".strip()


def _people(item: dict[str, Any]) -> list[dict[str, Any]]:
    for role in ("author", "editor"):
        people = item.get(role)
        if isinstance(people, list) and people:
            return [p for p in people if isinstance(p, dict)]
    return []


def authors_text(item: dict[str, Any]) -> str:
    """The authors in full: "Mann, H. B., & Whitney, D. R."."""
    people = [_person(p) for p in _people(item)]
    if not people:
        return str(item.get("publisher", ""))
    if len(people) == 1:
        return people[0]
    return ", ".join(people[:-1]) + ", & " + people[-1]


def short(item: dict[str, Any]) -> str:
    """The short form: "Hampel 1974", "Mann & Whitney 1947", "Ludwig et al. 2009"."""
    people = [_family(p) for p in _people(item)]
    year = year_of(item)
    if not people:
        name = str(item.get("publisher", "")) or str(item.get("title", ""))
    elif len(people) == 1:
        name = people[0]
    elif len(people) == 2:
        name = f"{people[0]} & {people[1]}"
    else:
        name = f"{people[0]} et al."
    return f"{name} {year}".strip()


def link(item: dict[str, Any]) -> str:
    """Where to read the work: its DOI as a link, else its URL ("" if none)."""
    doi = str(item.get("DOI", "")).strip()
    if doi:
        return f"https://doi.org/{doi}"
    return str(item.get("URL", "")).strip()


def formatted(item: dict[str, Any]) -> str:
    """The full reference, author and year first, as plain text.

    "Benjamini, Y., & Hochberg, Y. (1995). Controlling the false discovery
    rate: … *Journal of the Royal Statistical Society: Series B
    (Methodological)*, 57(1), 289-300." (with an en dash) and the link.
    """
    parts = [f"{authors_text(item)} ({year_of(item) or 'n.d.'})."]
    title = str(item.get("title", "")).strip().rstrip(".")
    kind = item.get("type", "")
    container = str(item.get("container-title", "")).strip()
    number = str(item.get("number", "")).strip()
    if kind in ("book", "report", "document", "thesis", "software", "standard"):
        parts.append(f"{title}" + (f" ({number})" if number else "") + ".")
        edition = str(item.get("edition", "")).strip()
        if edition:
            parts.append(f"{edition} edition.")
        publisher = ", ".join(
            str(item[k]).strip()
            for k in ("publisher", "publisher-place")
            if str(item.get(k, "")).strip()
        )
        if publisher and publisher != authors_text(item):
            parts.append(publisher + ".")
        if item.get("ISBN"):
            parts.append(f"ISBN {item['ISBN']}.")
    else:
        parts.append(title + ".")
        if container:
            where = container
            volume = str(item.get("volume", "")).strip()
            issue = str(item.get("issue", "")).strip()
            if volume:
                where += f", {volume}" + (f"({issue})" if issue else "")
            page = str(item.get("page", "")).strip().replace("-", "\u2013")
            if page:
                where += f", {page}"
            parts.append(where + ".")
    where_to = link(item)
    if where_to:
        parts.append(where_to)
    return " ".join(p for p in parts if p.strip(" ."))
