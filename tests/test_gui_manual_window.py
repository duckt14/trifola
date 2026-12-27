# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The manual inside TRIFOLA: found, served to this computer only, shown."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")


from trifola.gui import manual_window
from trifola.gui.manual_window import (
    ONLINE,
    LocalServer,
    Manual,
    find_manual,
    node_page,
)


def rendered(folder: Path) -> Path:
    (folder / "reference").mkdir(parents=True)
    (folder / "index.html").write_text("<html><body>Welcome</body></html>")
    pages = {"trifola.events.pulses": "nodes/03-events.html#node-trifola-events-pulses"}
    (folder / "reference" / "nodes.json").write_text(json.dumps(pages))
    return folder


def test_the_copy_named_by_the_environment_is_found_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = rendered(tmp_path / "site")
    monkeypatch.setenv(manual_window.ENVIRONMENT, str(folder))
    assert find_manual() == folder


def test_without_a_copy_the_manual_is_the_one_online(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(manual_window.ENVIRONMENT, str(tmp_path / "nothing"))
    monkeypatch.setattr(manual_window, "RESOURCES", tmp_path / "none")
    monkeypatch.setattr(manual_window, "REPOSITORY_COPY", tmp_path / "none")
    assert find_manual() is None
    manual = Manual()
    assert not manual.offline
    assert "--online" in manual.command("")


def test_a_node_leads_to_its_section_of_the_reference(tmp_path: Path) -> None:
    folder = rendered(tmp_path / "site")
    assert node_page(folder, "trifola.events.pulses") == (
        "reference/nodes/03-events.html#node-trifola-events-pulses"
    )
    assert node_page(folder, "my.own.node") is None
    assert node_page(None, "trifola.events.pulses") is None


def test_the_copy_is_served_to_this_computer_only(tmp_path: Path) -> None:
    folder = rendered(tmp_path / "site")
    server = LocalServer(folder)
    try:
        assert server.base.startswith("http://127.0.0.1:")
        with urllib.request.urlopen(server.base + "index.html", timeout=10) as answer:
            assert b"Welcome" in answer.read()
    finally:
        server.stop()


def test_the_window_runs_in_a_process_of_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = rendered(tmp_path / "site")
    monkeypatch.setenv(manual_window.ENVIRONMENT, str(folder))
    manual = Manual("dark")
    command = manual.command("reference/index.html")
    assert command[1:3] == ["-m", "trifola.gui.manual_viewer"]
    assert command[3:5] == ["--folder", str(folder)]
    assert command[-4:] == ["--theme", "dark", "--page", "reference/index.html"]


def test_the_window_opens_follows_its_input_and_closes_with_it(
    tmp_path: Path,
) -> None:
    # the real window, in its own process, as TRIFOLA starts it
    folder = rendered(tmp_path / "site")
    environment = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    viewer = subprocess.Popen(
        [sys.executable, "-m", "trifola.gui.manual_viewer", "--folder", str(folder)],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=environment,
    )
    assert viewer.stdin is not None
    try:
        time.sleep(4)
        viewer.stdin.write(b"page reference/nodes.json\ntheme dark\n")
        viewer.stdin.flush()
        time.sleep(2)
        assert viewer.poll() is None  # still open, still well
        viewer.stdin.close()  # TRIFOLA quits: the manual goes with it
        assert viewer.wait(timeout=60) == 0
    finally:
        if viewer.poll() is None:  # never left behind for the next test
            viewer.kill()
            viewer.wait()


def test_links_that_leave_the_manual_open_in_the_browser() -> None:
    from PySide6.QtCore import QUrl

    from trifola.gui.manual_viewer import outside

    base = "http://127.0.0.1:5000/"
    assert outside(QUrl("https://trifola.org/story.html"), base)
    assert outside(QUrl("https://doi.org/10.1000/x"), base)
    assert not outside(QUrl(base + "reference/index.html"), base)
    assert not outside(QUrl(ONLINE + "start/installing.html"), ONLINE)
