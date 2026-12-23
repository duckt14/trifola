# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stop in each of the ways a node can stop, or finish with a headline."""

import numpy as np

from trifola_sdk import Problem, Scalar

NODE = {
    "id": "tests.basic.problem",
    "name": "Problem",
    "category": "Tests",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {},
    "outputs": {"value": {"type": "Scalar"}},
    "params": {
        "how": {
            "type": "choice",
            "default": "problem",
            "choices": ["problem", "own", "library", "headline"],
        }
    },
}


def run(inputs, params, ctx):
    how = params["how"]
    if how == "problem":
        raise Problem(
            "The series has 46 windows.",
            why="A lag of 24 h needs pairs that far apart.",
            fix="Lower Longest lag fitted below 11 h.",
        )
    if how == "own":
        raise ValueError("the node's own words")
    if how == "library":
        np.zeros(3) + np.zeros(2)  # a ValueError from inside NumPy
    ctx.log("a line that is not the headline")
    ctx.headline("42 things found")
    return {"value": Scalar(42.0)}
