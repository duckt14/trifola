"""Kill its own worker process, to test that the engine survives it."""

import os

NODE = {
    "id": "tests.basic.crash",
    "name": "Crash",
    "category": "Tests",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {},
    "outputs": {"value": {"type": "Scalar"}},
}


def run(inputs, params, ctx):
    os._exit(3)
