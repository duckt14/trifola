# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Wait until cancelled (or until the time runs out), checking often."""

import time

from trifola_sdk import Scalar

NODE = {
    "id": "tests.basic.slow",
    "name": "Slow",
    "category": "Tests",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {},
    "outputs": {"value": {"type": "Scalar"}},
    "params": {
        "seconds": {"type": "float", "default": 30.0, "min": 0.0, "label": "Seconds"},
        "ignore_cancel": {"type": "bool", "default": False, "label": "Ignore cancel"},
    },
}


def run(inputs, params, ctx):
    end = time.monotonic() + params["seconds"]
    while time.monotonic() < end:
        if ctx.cancelled() and not params["ignore_cancel"]:
            return None
        time.sleep(0.05)
    return {"value": Scalar(params["seconds"], "s")}
