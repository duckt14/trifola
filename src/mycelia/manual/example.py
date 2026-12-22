# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The recording of the manual's first session, and what the manual says of it.

``manual/example.json`` names the recording: an archive (``.tar.xz``,
``.tar.gz``, ``.zip``) or a folder, the name of the folder a reader gets,
and the input structure that reads it (none for a USNEA session). From it,
before every render:

- the recording is offered for download as ``example/<folder>.zip``;
- the window is pictured going through the first session with it
  (``images/window/``, by :mod:`mycelia.gui.screenshots`), when the window
  is installed;
- it is imported into a scratch project, exactly as a reader will import it,
  and what the import gives (the session, each recording with its name,
  proposed role, hours and segments) becomes variables of the text
  (``{{< var example.first >}}``) and the metadata that shows the steps for
  CSV files or for a USNEA session (``start/_metadata.yml``).

The import is done again only when the recording, the descriptor or
MYCELIA's version change: its facts are kept in ``example/facts.json``.
Nothing written here is kept in git.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from mycelia.core import structure
from mycelia.core.project import Project
from mycelia.engine.sessions import to_kit
from mycelia.licence import version_of

DESCRIPTOR = "example.json"
FOLDER = "example"
FACTS = "facts.json"
METADATA = Path("start") / "_metadata.yml"
PARTS = ("start", "using", "writing")
"""The parts of the manual whose pages show pictures of the window."""
PICTURES = Path("images") / "window"
"""Where the pictures of the window go, inside the manual."""
GUI = Path(__file__).resolve().parents[1] / "gui"
"""The window's code: when it changes, the pictures are made again."""


def read_descriptor(manual: Path) -> dict[str, Any]:
    """``example.json``, with its source made absolute."""
    found: dict[str, Any] = json.loads((manual / DESCRIPTOR).read_text("utf-8"))
    for key in ("title", "source", "folder"):
        if not found.get(key):
            raise SystemExit(f"{DESCRIPTOR} says nothing of '{key}'")
    found["source_path"] = (manual / found["source"]).resolve()
    if not found["source_path"].exists():
        raise SystemExit(f"{DESCRIPTOR}: no recording at {found['source']}")
    return found


def fingerprint(descriptor: dict[str, Any]) -> str:
    """What the facts depend on: the recording's bytes, the descriptor, MYCELIA."""
    digest = hashlib.sha256()
    source: Path = descriptor["source_path"]
    files = (
        sorted(p for p in source.rglob("*") if p.is_file())
        if source.is_dir()
        else [source]
    )
    for path in files:
        digest.update(path.name.encode())
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
    public = {k: v for k, v in descriptor.items() if k != "source_path"}
    digest.update(json.dumps(public, sort_keys=True).encode())
    digest.update((version_of("mycelia") or "").encode())
    return digest.hexdigest()


def unpack(source: Path, into: Path) -> Path:
    """The recording's files in ``into``, whatever form they came in."""
    into.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, into, dirs_exist_ok=True)
    elif zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as archive:
            archive.extractall(into)
    else:
        with tarfile.open(source) as archive:
            archive.extractall(into, filter="data")
    return into


def pack(folder: Path, target: Path, name: str) -> None:
    """``folder`` as a .zip whose files sit in a folder called ``name``."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".partial")
    with zipfile.ZipFile(
        partial, "w", zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            archive.write(path, (Path(name) / path.relative_to(folder)).as_posix())
    partial.replace(target)


def import_facts(
    folder: Path, descriptor: dict[str, Any], scratch: Path
) -> dict[str, Any]:
    """Import the recording as a reader would, and say what came of it."""
    name = descriptor["folder"]
    project = Project.create(scratch / "project", "Example")
    found = (
        structure.find(descriptor["structure"]) if descriptor.get("structure") else None
    )
    project.import_session(folder, structure=found, name=name)
    recordings = []
    for recording in to_kit(project, name).recordings:
        t, _values = recording.arrays()
        recordings.append(
            {
                "name": recording.label,
                "role": recording.role,
                "hours": round(float(t[-1] - t[0]) / 3600, 1) if len(t) > 1 else 0.0,
                "segments": len(recording.segments),
                "rate": round(float(recording.meta.get("rate_sps") or 0.0), 2),
            }
        )
    return {
        "session": name,
        "structure": descriptor.get("structure") or "",
        "structure_title": found.structure.title if found is not None else "",
        "recordings": recordings,
    }


def _names(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def variables(descriptor: dict[str, Any], facts: dict[str, Any]) -> dict[str, str]:
    """What the text says of the example: ``{{< var example.KEY >}}``."""
    recordings = facts["recordings"]
    living = [r for r in recordings if r["role"] == "living specimen"]
    first = (living or recordings)[0]
    controls = [r for r in recordings if r is not first]
    return {
        "title": descriptor["title"],
        "description": descriptor.get("description", ""),
        "folder": descriptor["folder"],
        "zip": f"{descriptor['folder']}.zip",
        "session": facts["session"],
        "structure": facts["structure"],
        "structure_title": facts["structure_title"],
        "count": str(len(recordings)),
        "names": _names([r["name"] for r in recordings]),
        "first": first["name"],
        "first_role": first["role"],
        "first_hours": f"{first['hours']:g}",
        "controls": _names([r["name"] for r in controls]),
        "hours": f"{max((r['hours'] for r in recordings), default=0):g}",
        "licence": descriptor.get("licence", ""),
        "credit": descriptor.get("credit", ""),
    }


def variables_yaml(values: dict[str, str]) -> list[str]:
    """The ``example:`` block of ``_variables.yml``."""
    return ["example:"] + [
        f"  {key}: {json.dumps(value, ensure_ascii=False)}"
        for key, value in values.items()
    ]


def metadata_text(facts: dict[str, Any], pictures: bool = False) -> str:
    """``_metadata.yml`` of a part of the manual.

    It says which steps the first session shows, and whether the pictures of
    the window are there to show.
    """
    csv = bool(facts["structure"])
    return (
        "# Written by `python -m mycelia.manual`: do not edit.\n"
        f"pictures: {'true' if pictures else 'false'}\n"
        "example:\n"
        f"  csv: {'true' if csv else 'false'}\n"
        f"  usnea: {'false' if csv else 'true'}\n"
    )


def _gui_digest() -> str:
    digest = hashlib.sha256()
    for path in sorted(GUI.rglob("*.py")):
        digest.update(path.relative_to(GUI).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def pictures(
    manual: Path, descriptor: dict[str, Any], key: str
) -> tuple[bool, list[Path]]:
    """Pictures of the window through the first session, made when needed.

    They need the window (PySide6); without it the manual is built without
    them. They are made again when the recording, the descriptor, MYCELIA's
    version or the window's code change. A failure leaves the manual without
    pictures and says so, unless ``MYCELIA_MANUAL_PICTURES=required`` (as on
    the Manual workflow), when it stops the build; ``off`` skips them.
    """
    wish = os.environ.get("MYCELIA_MANUAL_PICTURES", "")
    required = wish == "required"
    if wish == "off":  # the tests, which check the rest without a window
        return False, []
    if importlib.util.find_spec("PySide6") is None:
        if required:
            raise SystemExit(
                "pictures of the window are required, and PySide6 is missing"
            )
        print("The window is not installed: the manual is built without its pictures.")
        return False, []
    folder = manual / PICTURES
    stamp = folder / "key.txt"
    wanted = hashlib.sha256((key + _gui_digest()).encode()).hexdigest()
    if stamp.is_file() and stamp.read_text("utf-8").strip() == wanted:
        return True, []
    with tempfile.TemporaryDirectory(prefix="mycelia-example-") as scratch:
        files = unpack(descriptor["source_path"], Path(scratch) / descriptor["folder"])
        command = [
            sys.executable,
            "-m",
            "mycelia.gui.screenshots",
            str(folder),
            "--example",
            str(files),
            "--session",
            descriptor["folder"],
        ]
        if descriptor.get("structure"):
            command += ["--structure", descriptor["structure"]]
        print("Picturing the window through the first session…")
        environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
        done = subprocess.run(command, env=environment, capture_output=True, text=True)
    if done.returncode != 0:
        message = (
            "the pictures of the window could not be made:\n" + done.stderr[-2000:]
        )
        if required:
            raise SystemExit(message)
        print(message + "\nThe manual is built without them.")
        return False, []
    stamp.write_text(wanted + "\n", "utf-8")
    return True, sorted(folder.glob("*.png"))


def prepare(manual: Path, write_text: Any) -> tuple[dict[str, str], list[Path]]:
    """Make the download and the facts; return the variables and what changed."""
    descriptor = read_descriptor(manual)
    folder = manual / FOLDER
    folder.mkdir(exist_ok=True)
    key = fingerprint(descriptor)
    facts_path = folder / FACTS
    download = folder / f"{descriptor['folder']}.zip"
    changed: list[Path] = []
    facts: dict[str, Any] | None = None
    if facts_path.is_file() and download.is_file():
        kept = json.loads(facts_path.read_text("utf-8"))
        if kept.get("fingerprint") == key:
            facts = kept
    if facts is None:
        with tempfile.TemporaryDirectory(prefix="mycelia-example-") as scratch:
            files = unpack(
                descriptor["source_path"], Path(scratch) / descriptor["folder"]
            )
            facts = import_facts(files, descriptor, Path(scratch))
            for old in folder.glob("*.zip"):
                old.unlink()
            pack(files, download, descriptor["folder"])
        facts["fingerprint"] = key
        facts_path.write_text(
            json.dumps(facts, indent=2, ensure_ascii=False) + "\n", "utf-8"
        )
        changed += [facts_path, download]
    shown, made = pictures(manual, descriptor, key)
    changed += made
    for part in PARTS:
        if part != METADATA.parent.name and not (manual / part).is_dir():
            continue  # the first session's part is always written
        metadata = manual / part / "_metadata.yml"
        metadata.parent.mkdir(parents=True, exist_ok=True)
        if write_text(metadata, metadata_text(facts, shown)):
            changed.append(metadata)
    return variables(descriptor, facts), changed
