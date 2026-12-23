# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The engine: runs a patch as a build system runs a project.

It orders the graph, checks links and guardrails, computes fingerprints,
reuses cached results and sends nodes to worker processes.

Boundary: the engine may use :mod:`trifola.core`, never the interface. The
interface observes the engine; the engine does not know it is observed.
"""
