# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Add two numbers, logging and warning along the way."""

from mycelia_sdk import Scalar

NODE = {
    "id": "tests.basic.add",
    "name": "Add",
    "category": "Tests",
    "version": "1.2.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"a": {"type": "Scalar"}, "b": {"type": "Scalar", "optional": True}},
    "outputs": {"total": {"type": "Scalar"}},
    "params": {"warn": {"type": "bool", "default": False, "label": "Warn"}},
}


def run(inputs, params, ctx):
    b = inputs["b"].value if inputs["b"] is not None else 0.0
    ctx.log(f"adding {inputs['a'].value} and {b}")
    if params["warn"]:
        ctx.warn("tests.warned", "asked to warn")
    return {"total": Scalar(inputs["a"].value + b, inputs["a"].unit)}
