# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Produce a constant number: the simplest source node, for tests."""

NODE = {
    "id": "tests.basic.constant",
    "name": "Constant",
    "category": "Tests",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {},
    "outputs": {"value": {"type": "Scalar"}},
    "params": {"value": {"type": "float", "default": 1.0, "label": "Value"}},
    "example": "example",
}


def run(inputs, params, ctx):
    ctx.progress(0.5, "choosing")
    return {"value": __import__("mycelia_sdk").Scalar(params["value"], "uV")}


def example(ctx):
    return {}, {"value": 2.0}
