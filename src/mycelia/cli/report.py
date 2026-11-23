"""Plain-text reports for the command line.

The same facts the interface will show in the *Data* section, laid out for a
terminal: one block per recording, one line per check, then the notices.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from mycelia.core.checks import RecordingChecks, Status
from mycelia.core.model import Session
from mycelia.core.notices import Severity
from mycelia.core.project import ImportReport

_MARK = {
    Status.PASSED: "ok  ",
    Status.WARNING: "WARN",
    Status.FAILED: "FAIL",
    Status.NOT_APPLICABLE: " -- ",
}


def _when(t: float | None) -> str:
    if t is None:
        return "open"
    return datetime.fromtimestamp(t, UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def session_report(
    session: Session, checks: dict[int, RecordingChecks], all_notices: bool = False
) -> str:
    """The session, its checks and its notices, as text."""
    program = session.manifest.program
    made_by = f", {program.name} {program.version}" if program and program.name else ""
    lines = [
        f"Session   {session.name}  (revision {session.revision}{made_by})",
        f"From      {_when(session.start_t)}",
        f"To        {_when(session.end_t)}",
        f"Nodes     {_plural(len(session.recordings), 'organism recording')}, "
        f"{_plural(len(session.environment), 'environmental node')}",
    ]
    for number, recording in sorted(session.recordings.items()):
        result = checks.get(number)
        lines += [
            "",
            f"Node {number} · {recording.organism or 'unknown organism'} · "
            f"{_plural(recording.rows, 'sample')} · "
            f"{_plural(len(recording.segments), 'continuous segment')}",
        ]
        if result is None:
            continue
        width = max(len(r.title) for r in result.results)
        lines += [
            f"  {_MARK[r.status]}  {r.title:<{width}}  {r.summary}"
            for r in result.results
        ]
    shown = [
        n for n in session.notices if all_notices or n.severity is not Severity.INFO
    ]
    hidden = len(session.notices) - len(shown)
    lines += ["", "Notices" if shown else "Notices   none above information level"]
    for notice in shown:
        where = []
        if notice.node is not None:
            where.append(f"node {notice.node}")
        if notice.file:
            where.append(notice.file)
        if notice.rule:
            where.append(f"format §{notice.rule}")
        suffix = f"  [{', '.join(where)}]" if where else ""
        lines.append(
            f"  {notice.severity.value:<7}  {notice.code}: {notice.message}{suffix}"
        )
    if hidden:
        lines.append(
            f"  ({_plural(hidden, 'informational notice')} hidden; "
            "--all-notices shows them)"
        )
    return "\n".join(lines)


def import_report(
    report: ImportReport, project: Path, all_notices: bool = False
) -> str:
    """The session report followed by what was done in the project."""
    checks = {r.node: r.checks for r in report.recordings}
    lines = [
        session_report(report.session, checks, all_notices),
        "",
        f"Project   {project}",
    ]
    if report.changed_files:
        lines.append(
            "  Files changed since the last import: " + ", ".join(report.changed_files)
        )
    for item in report.recordings:
        fields = item.sheet.current.fields
        hours = float(fields["transient_s"].value) / 3600
        lines.append(
            f"  Node {item.node}: review sheet {item.sheet_state.value} "
            f"(version {item.sheet.version}, "
            f"{'reviewed' if item.sheet.reviewed else 'unreviewed'}); "
            f"role {fields['role'].value}, discard {hours:.1f} h"
            + (
                f"; to look at: {', '.join(item.sheet.pending)}"
                if item.sheet.pending
                else ""
            )
        )
    for match in report.campaign_matches:
        target = (
            f"new campaign '{match.organism}'"
            if match.campaign is None
            else f"campaign '{match.campaign}' ({match.basis.value})"
        )
        lines.append(f"  Node {match.member.node}: proposed for {target}, to confirm")
    return "\n".join(lines)
