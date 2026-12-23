# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Count the bytes of a file: a node that reads a source outside the cache."""

from pathlib import Path

from trifola_sdk import Scalar

NODE = {
    "id": "tests.basic.read_file",
    "name": "Read file",
    "category": "Tests",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {},
    "outputs": {"size": {"type": "Scalar"}},
    "params": {
        "path": {"type": "path", "required": True, "source": True, "label": "File"}
    },
}


def run(inputs, params, ctx):
    return {"size": Scalar(float(Path(params["path"]).stat().st_size), "B")}
