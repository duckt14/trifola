# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Collect several numbers into a table."""

import pyarrow as pa

NODE = {
    "id": "tests.basic.collect",
    "name": "Collect",
    "category": "Tests",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"values": {"type": "Scalar", "multiple": True}},
    "outputs": {"table": {"type": "Table"}},
}


def run(inputs, params, ctx):
    return {"table": pa.table({"value": [v.value for v in inputs["values"]]})}
