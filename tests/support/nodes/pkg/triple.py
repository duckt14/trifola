# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Multiply a number by a factor kept in a helper module."""

from mycelia_sdk import Scalar

from ._helper import FACTOR

NODE = {
    "id": "tests.basic.triple",
    "name": "Triple",
    "category": "Tests",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"value": {"type": "Scalar"}},
    "outputs": {"value": {"type": "Scalar"}},
}


def run(inputs, params, ctx):
    return {"value": Scalar(inputs["value"].value * FACTOR, inputs["value"].unit)}
