# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Polish R1: results that know which run made them, without duplicates.

A patch with a Report node is run from the command line, as a person would:
the same run twice leaves one result; a run with a setting changed leaves a
second one that says what changed; results fixed before records existed are
recognised by their content; a report is exported with its figures.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from mycelia.cli.main import EXIT_OK, main
from mycelia.engine import reports


def report_patch(tmp_path: Path) -> Path:
    patch = {
        "format": "mycelia-patch",
        "revision": "1.0",
        "name": "summary",
        "nodes": [
            {
                "key": "report",
                "node": "mycelia.reports.report",
                "version": "1.0.0",
                "params": {"title": "First look"},
            }
        ],
        "links": [],
    }
    path = tmp_path / "summary.json"
    path.write_text(json.dumps(patch))
    return path


def run(patch: Path, project: Path, *settings: str) -> None:
    extra = [item for s in settings for item in ("--set", s)]
    assert (
        main(["run", str(patch), "--project", str(project), "--quiet", *extra])
        == EXIT_OK
    )


def test_identical_runs_replace_and_changed_runs_say_how(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project, patch = tmp_path / "project", report_patch(tmp_path)
    run(patch, project)
    first = reports.entries(project)
    assert len(first) == 1 and first[0].first
    assert first[0].summary() == "first run of this patch"
    record = first[0].record
    assert record is not None and record["patch"] == "summary"
    assert record["nodes"]["report"]["params"]["title"] == "First look"
    assert record["nodes"]["report"]["labels"]["title"] == "Title"
    # the same run again: one result, newer
    run(patch, project)
    again = reports.entries(project)
    assert len(again) == 1  # in place of the first (or rewritten in the same second)
    assert len(list((project / "results").glob("*/report"))) == 1
    # a setting changed: a second result, which says what changed
    run(patch, project, "report.title=Second look", "report.language=it")
    found = reports.entries(project)
    assert [e.title for e in found] == ["Second look", "First look"]
    newest = found[0]
    assert not newest.first
    assert {(c.what, c.before, c.after) for c in newest.changes} == {
        ("Title", "First look", "Second look"),
        ("Language", "en", "it"),
    }
    assert "Report · " in newest.summary() and "→" in newest.summary()
    assert reports.duplicates(found) == []
    capsys.readouterr()


def test_results_fixed_before_records_are_matched_by_content(tmp_path: Path) -> None:
    project, patch = tmp_path / "project", report_patch(tmp_path)
    run(patch, project)
    [entry] = reports.entries(project)
    # an old copy: no record, another time, the same text and figures
    old = project / "results" / "summary_2026-11-20_101010" / "report"
    shutil.copytree(entry.folder, old)
    (old / reports.RECORD).unlink()
    text = (old / "report.md").read_text()
    (old / "report.md").write_text(
        text.replace("Composed on", "Composed on 2026-11-20 instead of", 1)
    )
    found = reports.entries(project)
    assert len(found) == 2 and found[1].record is None
    assert found[1].summary() == "" and found[1].patch == "summary"
    groups = reports.duplicates(found)
    assert len(groups) == 1 and groups[0][0].record is not None
    removed = reports.remove_duplicates(project)
    assert removed == [old] and not old.parent.exists()
    assert len(reports.entries(project)) == 1


def test_changes_between_records() -> None:
    def record(**params: object) -> dict[str, object]:
        return {
            "nodes": {
                "scan": {
                    "id": "mycelia.events.scale_scan",
                    "version": "1.0.0",
                    "name": "Scale scan",
                    "params": dict(params),
                    "labels": {"factor": "Threshold factor"},
                    "sessions": {"session": "october"},
                    "session_tokens": {"session": "a"},
                },
                "other": {"name": "Scale scan", "params": {}, "version": "1"},
            }
        }

    before, after = record(factor=4), record(factor=5)
    after["nodes"]["scan"]["session_tokens"] = {"session": "b"}  # type: ignore[index]
    after["nodes"]["scan"]["version"] = "1.1.0"  # type: ignore[index]
    del after["nodes"]["other"]  # type: ignore[attr-defined]
    words = [c.words() for c in reports.changes_between(before, after)]
    assert "Scale scan (scan) · version mycelia.events.scale_scan 1.0.0 → " in words[0]
    assert "Scale scan (scan) · Threshold factor 4 → 5" in words
    assert (
        "Scale scan (scan) · data or review sheets of the session october → changed"
        in words
    )
    assert "Scale scan (other) · node present → —" in words
    assert reports.shown("/somewhere/deep/file.csv") == "file.csv"
    assert reports.shown(0.5) == "0.5" and reports.shown("x" * 50).endswith("…")


def test_a_report_is_exported_with_its_figures(tmp_path: Path) -> None:
    folder = tmp_path / "results" / "run" / "report"
    (folder / "figures").mkdir(parents=True)
    (folder / "figures" / "01_noise.png").write_bytes(b"png")
    (folder / "figures" / "01_noise.svg").write_text("<svg/>")
    (folder / "report.md").write_text(
        "# R\n\n![Noise](figures/01_noise.png)\n\n![Web](https://x.org/a.png)\n"
        "\n![Gone](figures/missing.png)\n"
    )
    written = reports.export_markdown(folder / "report.md", tmp_path / "out" / "mine")
    assert written == tmp_path / "out" / "mine.md"
    text = written.read_text()
    assert "![Noise](mine_figures/01_noise.png)" in text
    assert "https://x.org/a.png" in text and "figures/missing.png" in text
    copied = sorted(p.name for p in (tmp_path / "out" / "mine_figures").iterdir())
    assert copied == ["01_noise.png", "01_noise.svg"]
