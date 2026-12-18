# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The user's general settings: one small JSON file, outside any project.

What belongs to a person rather than to a project lives here: the general
default Python environment, the theme of the interface, the projects opened
recently. Reading never fails: a missing or damaged file is an empty one.
"""

from __future__ import annotations

import json
import os
import platform
from pathlib import Path
from typing import Any

RECENT_LIMIT = 10


def settings_path() -> Path:
    """Where the user's general settings live.

    ``MYCELIA_SETTINGS`` names another file, for tests and for people who keep
    two configurations.
    """
    chosen = os.environ.get("MYCELIA_SETTINGS")
    if chosen:
        return Path(chosen)
    if platform.system() == "Darwin":
        return (
            Path.home()
            / "Library"
            / "Application Support"
            / "MYCELIA"
            / "settings.json"
        )
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "mycelia" / "settings.json"


def load() -> dict[str, Any]:
    """All settings; empty if there are none yet or the file is unreadable."""
    try:
        settings = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return settings if isinstance(settings, dict) else {}


def get(key: str, default: Any = None) -> Any:
    """One setting."""
    return load().get(key, default)


def put(key: str, value: Any) -> Path:
    """Change one setting and write the file atomically."""
    settings = load()
    settings[key] = value
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    temporary.replace(path)
    return path


def recent_projects() -> list[Path]:
    """Projects opened recently, newest first, those that still exist."""
    found = [Path(p) for p in get("recent_projects", []) if isinstance(p, str)]
    return [p for p in found if (p / "project.json").is_file()]


def add_recent_project(folder: Path) -> None:
    """Put a project at the top of the recent list."""
    text = str(folder.resolve())
    current = [p for p in get("recent_projects", []) if p != text]
    put("recent_projects", [text, *current][:RECENT_LIMIT])
