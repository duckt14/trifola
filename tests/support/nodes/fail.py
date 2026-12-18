# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Always fail, to test that a failure stops only what depends on it."""

NODE = {
    "id": "tests.basic.fail",
    "name": "Fail",
    "category": "Tests",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {},
    "outputs": {"value": {"type": "Scalar"}},
}


def run(inputs, params, ctx):
    raise RuntimeError("this node always fails")
