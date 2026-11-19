# mycelia-sdk

The kit for writing and running nodes for [MYCELIA](../README.md).

A node is a Python file with a literal `NODE` declaration (inputs, outputs,
parameters) and a `run(inputs, params, ctx)` function. This package provides
the pin types, the run context and the worker process that executes nodes.

It is installed into the Python environment you choose for running nodes and
depends only on NumPy and PyArrow.

Status: pre-alpha. The node contract is described in the design document,
section 6, and arrives in code in stage 2 of the development plan.
