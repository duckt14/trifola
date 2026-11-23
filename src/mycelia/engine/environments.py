"""Python environments that can run nodes (design, section 8).

MYCELIA finds the environments already on the computer: conda and
micromamba (from their own JSON lists, or from ``~/.conda/environments.txt``),
pyenv versions, virtual environments inside the project, and the system
Python. One can always be added by giving its interpreter's path.

Three levels choose the environment of a node, the most specific first: the
node's own (in the patch), the project's (``project.json``), the general
default (the user's settings). Without any of them, nodes run in MYCELIA's
own interpreter.

An environment can run nodes only if it has a compatible ``mycelia-sdk``;
MYCELIA says so and shows the command that installs it, and never installs
anything without being asked.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from mycelia_sdk import __version__ as SDK_VERSION  # noqa: N812

PROBE = (
    "import json, platform, sys\n"
    "try:\n"
    "    import mycelia_sdk\n"
    "    sdk = mycelia_sdk.__version__\n"
    "except Exception:\n"
    "    sdk = None\n"
    "print(json.dumps({'python': platform.python_version(), 'sdk': sdk,"
    " 'executable': sys.executable}))\n"
)
PROBE_TIMEOUT_S = 20.0


@dataclass(frozen=True)
class Environment:
    """A Python interpreter that may run nodes.

    Attributes:
        kind: ``own``, ``conda``, ``micromamba``, ``pyenv``, ``venv``,
            ``system`` or ``manual``.
        name: How people call it.
        python: Path to the interpreter.
        version: Python version, once probed.
        sdk: The kit version installed in it, ``None`` if absent.
        problem: Why it could not be probed, if it could not.
    """

    kind: str
    name: str
    python: str
    version: str | None = None
    sdk: str | None = None
    problem: str = ""

    @property
    def usable(self) -> bool:
        """Whether it has a kit compatible with this MYCELIA."""
        return self.sdk is not None and compatible_sdk(self.sdk)


def compatible_sdk(version: str) -> bool:
    """Same major and minor as the engine's kit: the worker protocol matches."""
    return version.split(".")[:2] == SDK_VERSION.split(".")[:2]


def _bin(prefix: Path) -> Path:
    if platform.system() == "Windows":  # pragma: no cover - not a target platform
        return prefix / "python.exe"
    return prefix / "bin" / "python"


def own() -> Environment:
    """MYCELIA's own interpreter."""
    return Environment(
        "own", "MYCELIA", sys.executable, platform.python_version(), SDK_VERSION
    )


def probe(python: str, kind: str = "manual", name: str = "") -> Environment:
    """Ask an interpreter its version and whether it has the kit."""
    label = name or python
    try:
        done = subprocess.run(
            [python, "-c", PROBE],
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as problem:
        return Environment(kind, label, python, problem=str(problem))
    if done.returncode != 0:
        return Environment(
            kind,
            label,
            python,
            problem=(done.stderr.strip().splitlines() or ["failed"])[-1],
        )
    try:
        found = json.loads(done.stdout.strip().splitlines()[-1])
    except (json.JSONDecodeError, IndexError):
        return Environment(kind, label, python, problem="unexpected answer")
    return Environment(kind, label, python, found.get("python"), found.get("sdk"))


def _conda_like(tool: str, env_var: str) -> list[tuple[str, str]]:
    executable = os.environ.get(env_var) or shutil.which(tool)
    if not executable:
        return []
    try:
        done = subprocess.run(
            [executable, "env", "list", "--json"],
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT_S,
            check=False,
        )
        prefixes = json.loads(done.stdout).get("envs", [])
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError, AttributeError):
        return []
    return [(Path(p).name, str(_bin(Path(p)))) for p in prefixes]


def candidates(
    project: Path | None = None, home: Path | None = None
) -> list[Environment]:
    """Every environment found, not yet probed, without duplicates."""
    home = home or Path.home()
    found: list[tuple[str, str, str]] = []
    found += [("conda", n, p) for n, p in _conda_like("conda", "CONDA_EXE")]
    found += [("micromamba", n, p) for n, p in _conda_like("micromamba", "MAMBA_EXE")]
    listed = home / ".conda" / "environments.txt"
    if listed.is_file():
        for line in listed.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip():
                found.append(
                    ("conda", Path(line.strip()).name, str(_bin(Path(line.strip()))))
                )
    pyenv = Path(os.environ.get("PYENV_ROOT", home / ".pyenv")) / "versions"
    if pyenv.is_dir():
        found += [("pyenv", v.name, str(_bin(v))) for v in sorted(pyenv.iterdir())]
    if project is not None and project.is_dir():
        for child in sorted(project.iterdir()):
            if (child / "pyvenv.cfg").is_file():
                found.append(("venv", child.name, str(_bin(child))))
    for path in (
        "/usr/bin/python3",
        "/usr/local/bin/python3",
        "/opt/homebrew/bin/python3",
        shutil.which("python3") or "",
    ):
        if path:
            found.append(("system", path, path))
    seen: set[str] = {str(Path(sys.executable).resolve())}
    result = [own()]
    for kind, name, python in found:
        if not Path(python).is_file():
            continue
        real = str(Path(python).resolve())
        if real in seen:
            continue
        seen.add(real)
        result.append(Environment(kind, name, python))
    return result


def discover(project: Path | None = None) -> list[Environment]:
    """Every environment found, probed."""
    return [
        e if e.kind == "own" else probe(e.python, e.kind, e.name)
        for e in candidates(project)
    ]


def settings_path() -> Path:
    """Where the user's general settings live."""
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


def default_environment() -> str | None:
    """The general default interpreter from the user's settings, if any."""
    try:
        settings = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    value = settings.get("environment") if isinstance(settings, dict) else None
    return str(value) if value else None


def set_default_environment(python: str | None) -> Path:
    """Store (or clear, with ``None``) the general default interpreter."""
    path = settings_path()
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(settings, dict):
            settings = {}
    except (OSError, json.JSONDecodeError):
        settings = {}
    settings["environment"] = python
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    return path


def choose(node: str | None, project: str | None, default: str | None) -> str:
    """The interpreter for a node: its own, else the project's, else the default."""
    return node or project or default or sys.executable


def sdk_install_command(python: str) -> list[str]:
    """The command that installs this MYCELIA's kit into an environment."""
    import mycelia_sdk

    source = Path(mycelia_sdk.__file__).resolve().parents[2]
    target = (
        str(source)
        if (source / "pyproject.toml").is_file()
        else (f"mycelia-sdk=={SDK_VERSION}")
    )
    return [python, "-m", "pip", "install", target]
