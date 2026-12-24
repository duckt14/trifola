# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reports fixed in a project's ``results/``: where they come from, and how runs differ.

Every report a run produces is copied into ``results/<patch>_<time>/<node>/``
with, beside it, ``result.json``: the run that made it (patch, time, node,
the report's fingerprint), every parameter of every node as it ran, the
sessions it read, and the names people know the nodes and parameters by.

Two things follow from that record:

- **an identical run replaces its result.** The fingerprint of the report
  says exactly what produced it (patch, parameters, sessions and their
  sheets, node versions): running the same patch the same way gives the same
  fingerprint, and the new copy takes the place of the old one instead of
  standing beside it;
- **different runs say how they differ**: from the previous run of the same
  patch, which parameters changed, which sessions.

Reports fixed before these records existed have no ``result.json``; they
are still listed, and two of them are recognised as the same when their
text (but for the line saying when it was composed) and their figures are
identical.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trifola.core.project import Project, ProjectError
from trifola.engine.runner import RunResult, State
from trifola.engine.sessions import session_content

RECORD = "result.json"
FORMAT_NAME = "trifola-result"
REVISION = "1.1"
"""1.1 adds ``session_contents``: what each session read was, as read."""
COMPOSED = re.compile(r"^(Composed on|Composto il) .*$", re.MULTILINE)
"""The line of a report that says when it was composed (it differs between
identical runs made from the cache at different moments)."""


@dataclass(frozen=True)
class Change:
    """One difference between a run and the one before it."""

    node: str
    node_name: str
    what: str
    """The parameter's label, or ``session``."""
    before: Any
    after: Any

    def words(self) -> str:
        """The change in a few words: 'Short pulses · threshold 4 → 5'."""
        before, after = shown(self.before), shown(self.after)
        return f"{self.node_name} · {self.what} {before} → {after}"


@dataclass(frozen=True)
class Entry:
    """A report in ``results/``, with its record when it has one."""

    path: Path
    """The report's main file."""
    record: dict[str, Any] | None
    run_time: datetime | None
    changes: tuple[Change, ...] = ()
    first: bool = False
    """Whether no earlier run of the same patch and node is in ``results/``."""
    identity: str = field(default="", compare=False)

    @property
    def folder(self) -> Path:
        """The report's folder (its figures sit in it)."""
        return self.path.parent

    @property
    def patch(self) -> str:
        """The patch's name, from the record or the folder."""
        if self.record:
            return str(self.record.get("patch", ""))
        return self.path.parent.parent.name.rsplit("_", 2)[0]

    @property
    def node(self) -> str:
        """The key of the node that wrote the report."""
        if self.record:
            return str(self.record.get("node", ""))
        return self.path.parent.name

    @property
    def title(self) -> str:
        """The report's first heading, or its file name."""
        try:
            with self.path.open(encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    if line.startswith("# "):
                        return line[2:].strip()
        except OSError:
            pass
        return self.path.stem

    def summary(self, limit: int = 2) -> str:
        """How the run differs from the one before, in one line."""
        if self.record is None:
            return ""
        if self.first:
            return "first run of this patch"
        if not self.changes:
            return "same settings as the run before"
        shown = [c.words() for c in self.changes[:limit]]
        more = len(self.changes) - limit
        return "; ".join(shown) + (f"; and {more} more" if more > 0 else "")


def shown(value: Any) -> str:
    """A value in a few characters, for lists and tables."""
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, str) and ("/" in value or "\\" in value):
        return Path(value).name or value
    text = (
        json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    )
    return text if len(text) <= 40 else text[:37] + "…"


# ------------------------------------------------------------- writing --


def record_of(result: RunResult, key: str, fingerprint: str) -> dict[str, Any]:
    """What ``result.json`` says of the report node ``key`` in this run."""
    plan = result.plan
    nodes: dict[str, Any] = {}
    for node_key, planned in plan.nodes.items():
        declaration = planned.declaration
        nodes[node_key] = {
            "id": declaration.id,
            "version": declaration.version,
            "name": declaration.name,
            "params": planned.params,
            "labels": {
                name: (param.label or name)
                for name, param in declaration.params.items()
            },
            "defaults": {
                name: param.default for name, param in declaration.params.items()
            },
            "sessions": {
                name: session for name, (session, _token) in planned.sessions.items()
            },
            "session_tokens": {
                name: token for name, (_session, token) in planned.sessions.items()
            },
        }
    return {
        "format": FORMAT_NAME,
        "revision": REVISION,
        "patch": plan.patch.name,
        "node": key,
        "node_name": plan.nodes[key].declaration.name,
        "fingerprint": fingerprint,
        "run": result.started.astimezone(UTC).isoformat(),
        "finished": result.finished.astimezone(UTC).isoformat(),
        "nodes": nodes,
    }


@dataclass(frozen=True)
class Exported:
    """A report fixed in ``results/`` by a run."""

    path: Path
    replaced: Path | None
    """The identical result it took the place of, if any."""


def export_reports(result: RunResult, project: Path) -> list[Exported]:
    """Fix every report the run produced in the project's ``results/``.

    An identical result already there (same patch, node and fingerprint) is
    replaced by the new copy.
    """
    stamp = result.started.astimezone().strftime("%Y-%m-%d_%H%M%S")
    root = project / "results"
    exported: list[Exported] = []
    for key, planned in result.plan.nodes.items():
        outcome = result.outcomes[key]
        if outcome.state not in (State.DONE, State.WARNING, State.CACHED):
            continue
        for pin, spec in planned.declaration.outputs.items():
            if spec.type != "Report":
                continue
            try:
                report = result.output(key, pin)
            except LookupError:
                continue
            record = record_of(result, key, outcome.fingerprint)
            record["session_contents"] = _contents(project, record)
            replaced = _identical(root, record)
            target = root / f"{result.plan.patch.name}_{stamp}" / key
            if replaced is not None and replaced == target:
                replaced = None  # the same run exported twice: just rewrite it
            number = 2
            while (
                target.exists()
                and target != replaced
                and replaced is None
                and (
                    (_read_record(target) or {}).get("fingerprint")
                    != record["fingerprint"]
                )
            ):
                # another run of the same patch in the same second
                target = root / f"{result.plan.patch.name}_{stamp}-{number}" / key
                number += 1
            if replaced is not None and replaced == target:
                replaced = None
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(report.folder, target)
            (target / RECORD).write_text(
                json.dumps(record, indent=1, ensure_ascii=False, default=str) + "\n",
                encoding="utf-8",
            )
            if replaced is not None:
                remove(replaced)
            exported.append(Exported(target / report.main, replaced))
    return exported


def _contents(project: Path, record: dict[str, Any]) -> dict[str, str]:
    """What each session the run read was, as read (see :func:`outdated`)."""
    names = sorted(
        {
            str(s)
            for node in record.get("nodes", {}).values()
            for s in node.get("sessions", {}).values()
            if s
        }
    )
    if not names:
        return {}
    try:
        opened = Project.open(project)
    except (ProjectError, OSError, ValueError):
        return {}
    found: dict[str, str] = {}
    for name in names:
        content = session_content(opened, name)
        if content is not None:
            found[name] = content
    return found


def outdated(
    record: dict[str, Any] | None, current: Callable[[str], str | None]
) -> tuple[str, ...]:
    """The sessions a result read that have been read differently since.

    ``current`` gives a session's content as it is now (``None`` if it is no
    longer in the project: then nothing is said of it). A result made before
    TRIFOLA recorded what its sessions were says nothing either.
    """
    if record is None:
        return ()
    return tuple(
        sorted(
            name
            for name, content in record.get("session_contents", {}).items()
            if (now := current(name)) is not None and now != content
        )
    )


def _identical(root: Path, record: dict[str, Any]) -> Path | None:
    """The report folder of an earlier identical result, if any."""
    if not root.is_dir():
        return None
    for path in root.glob(f"*/*/{RECORD}"):
        other = _read_record(path.parent)
        if (
            other is not None
            and other.get("patch") == record["patch"]
            and other.get("node") == record["node"]
            and other.get("fingerprint") == record["fingerprint"]
        ):
            return path.parent
    return None


def remove(folder: Path) -> None:
    """Delete a report's folder, and its run's folder when nothing is left in it."""
    shutil.rmtree(folder, ignore_errors=True)
    parent = folder.parent
    try:
        if parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
    except OSError:
        pass


# ------------------------------------------------------------- reading --


def _read_record(folder: Path) -> dict[str, Any] | None:
    try:
        found = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(found, dict) or found.get("format") != FORMAT_NAME:
        return None
    return found


def _time(record: dict[str, Any] | None, path: Path) -> datetime | None:
    if record and record.get("run"):
        try:
            return datetime.fromisoformat(str(record["run"]))
        except ValueError:
            pass
    stamp = re.search(r"_(\d{4}-\d{2}-\d{2})_(\d{6})$", path.parent.parent.name)
    if stamp:
        try:
            return datetime.strptime(
                f"{stamp.group(1)} {stamp.group(2)}", "%Y-%m-%d %H%M%S"
            ).astimezone()
        except ValueError:
            return None
    return None


def node_names(record: dict[str, Any]) -> dict[str, str]:
    """What to call each node: its name, with its key when the name repeats."""
    nodes = record.get("nodes", {})
    counts: dict[str, int] = {}
    for key, node in nodes.items():
        name = str(node.get("name", key))
        counts[name] = counts.get(name, 0) + 1
    return {
        key: (
            f"{node.get('name', key)} ({key})"
            if counts[str(node.get("name", key))] > 1
            else str(node.get("name", key))
        )
        for key, node in nodes.items()
    }


def changes_between(before: dict[str, Any], after: dict[str, Any]) -> list[Change]:
    """What differs between two records of runs of the same patch."""
    found: list[Change] = []
    old_nodes, new_nodes = before.get("nodes", {}), after.get("nodes", {})
    names = node_names({"nodes": {**old_nodes, **new_nodes}})
    for key, node in new_nodes.items():
        name = names.get(key, key)
        old = old_nodes.get(key)
        if old is None:
            found.append(Change(key, name, "node", None, "added"))
            continue
        if node.get("version") != old.get("version") or node.get("id") != old.get("id"):
            found.append(
                Change(
                    key,
                    name,
                    "version",
                    f"{old.get('id')} {old.get('version')}",
                    f"{node.get('id')} {node.get('version')}",
                )
            )
        labels = node.get("labels", {})
        new_params, old_params = node.get("params", {}), old.get("params", {})
        for param in sorted(set(new_params) | set(old_params)):
            if new_params.get(param) != old_params.get(param):
                found.append(
                    Change(
                        key,
                        name,
                        labels.get(param, param),
                        old_params.get(param),
                        new_params.get(param),
                    )
                )
        new_sessions, old_sessions = node.get("sessions", {}), old.get("sessions", {})
        for param in sorted(set(new_sessions) | set(old_sessions)):
            if new_sessions.get(param) != old_sessions.get(param):
                found.append(
                    Change(
                        key,
                        name,
                        "session",
                        old_sessions.get(param),
                        new_sessions.get(param),
                    )
                )
            elif node.get("session_tokens", {}).get(param) != old.get(
                "session_tokens", {}
            ).get(param):
                found.append(
                    Change(
                        key,
                        name,
                        "data or review sheets of the session",
                        new_sessions.get(param),
                        "changed",
                    )
                )
    for key in old_nodes:
        if key not in new_nodes:
            found.append(Change(key, names.get(key, key), "node", "present", None))
    return found


def content_identity(path: Path) -> str:
    """What a report says and shows, but for when it was composed."""
    digest = hashlib.sha256()
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    digest.update(COMPOSED.sub("", text).encode("utf-8"))
    for figure in sorted(path.parent.rglob("*")):
        if figure.is_file() and figure.suffix.lower() in (".png", ".svg", ".jpg"):
            digest.update(figure.relative_to(path.parent).as_posix().encode())
            digest.update(figure.read_bytes())
    return digest.hexdigest()


def entries(project: Path) -> list[Entry]:
    """Every report in ``results/``, newest run first, each with its differences."""
    root = project / "results"
    found: list[tuple[Path, dict[str, Any] | None, datetime | None]] = []
    if root.is_dir():
        for path in root.rglob("*.md"):
            hidden = any(p.startswith(".") for p in path.relative_to(root).parts)
            if not path.is_file() or hidden:
                continue
            record = _read_record(path.parent)
            found.append((path, record, _time(record, path)))
    epoch = datetime.min.replace(tzinfo=UTC)
    found.sort(key=lambda item: (item[2] or epoch, str(item[0])))
    previous: dict[tuple[str, str], dict[str, Any]] = {}
    built: list[Entry] = []
    for path, record, when in found:
        if record is None:
            built.append(Entry(path, None, when))
            continue
        group = (str(record.get("patch")), str(record.get("node")))
        before = previous.get(group)
        changes = tuple(changes_between(before, record)) if before else ()
        built.append(
            Entry(
                path,
                record,
                when,
                changes,
                first=before is None,
                identity=str(record.get("fingerprint", "")),
            )
        )
        previous[group] = record
    built.reverse()
    return built


def duplicates(found: list[Entry]) -> list[list[Entry]]:
    """Groups of identical results (newest first in each), of two or more."""
    groups: dict[tuple[str, str, str], list[Entry]] = {}
    for entry in found:
        # what the report says and shows: it also matches a recorded result
        # with one fixed before records existed
        identity = content_identity(entry.path)
        groups.setdefault((entry.patch, entry.node, identity), []).append(entry)
    return [group for group in groups.values() if len(group) > 1]


def remove_duplicates(project: Path) -> list[Path]:
    """Delete every result identical to a newer one; the folders removed."""
    removed = []
    for group in duplicates(entries(project)):
        for older in group[1:]:
            remove(older.folder)
            removed.append(older.folder)
    return removed


# ------------------------------------------------------------- export --

IMAGE = re.compile(r"(!\[[^\]]*\]\()([^)\s]+)(\))")


def export_markdown(entry_path: Path, target: Path) -> Path:
    """Write a report as ``target`` (.md) with its figures in ``<stem>_figures/``.

    The links to the figures are rewritten to point to the new folder; the
    run's record is not copied (it describes the project's copy).
    """
    if target.suffix.lower() != ".md":
        target = target.with_suffix(".md")
    source = entry_path.parent
    figures = target.parent / f"{target.stem}_figures"
    text = entry_path.read_text(encoding="utf-8", errors="replace")
    copied: dict[str, str] = {}

    def relink(match: re.Match[str]) -> str:
        link = match.group(2)
        if "://" in link or link.startswith("/"):
            return match.group(0)
        original = (source / link).resolve()
        if not original.is_file():
            return match.group(0)
        if link not in copied:
            figures.mkdir(parents=True, exist_ok=True)
            name = original.name
            shutil.copy2(original, figures / name)
            for other in original.parent.glob(f"{original.stem}.*"):
                if other != original and other.suffix.lower() in (".svg", ".png"):
                    shutil.copy2(other, figures / other.name)
            copied[link] = f"{figures.name}/{name}"
        return f"{match.group(1)}{copied[link]}{match.group(3)}"

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(IMAGE.sub(relink, text), encoding="utf-8")
    return target
