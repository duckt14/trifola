"""A recording in the format of October 2026 (before USNEA): a folder of CSV.

The folder holds the ``data_*.csv`` files the old recorder wrote, as the
October scripts expect them. The node reads nothing itself: it names the
folder and the role of the recording, and its content enters the
fingerprint, so any change to the files makes every result downstream stale.

Provisional: stage 4 replaces this node with the session loader.
"""

from pathlib import Path
from typing import Any

from mycelia_sdk import Context, Data

NODE = {
    "id": "mycelia.october.recording_folder",
    "name": "Recording folder (October format)",
    "category": "October (provisional)",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {},
    "outputs": {"folder": {"type": "mycelia.october.RawFolder"}},
    "params": {
        "path": {"type": "path", "required": True, "source": True, "label": "Folder"},
        "role": {
            "type": "choice",
            "default": "carpoforo",
            "choices": ["carpoforo", "cortocircuito", "elettrodi"],
            "label": "Role",
        },
    },
}


def run(
    inputs: dict[str, Any], params: dict[str, Any], ctx: Context
) -> dict[str, Any] | None:
    """Name the folder and its role; nothing is read here."""
    path = Path(params["path"])
    if not path.is_dir():
        raise FileNotFoundError(f"{path} is not a folder")
    files = sorted(path.rglob("data_*.csv"))
    if not files:
        raise FileNotFoundError(f"no data_*.csv files under {path}")
    ctx.log(f"{params['role']}: {len(files)} files under {path}")
    return {
        "folder": Data(
            "mycelia.october.RawFolder",
            {"name": params["role"], "path": str(path), "files": len(files)},
        )
    }
