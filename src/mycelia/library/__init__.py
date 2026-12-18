# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The standard library of nodes and presets.

Every node here is written against the node kit (:mod:`mycelia_sdk`) only,
exactly as a user's node would be. If the standard library needed something
the kit does not offer, users would need it too: the kit is extended instead.

Boundary: the library imports :mod:`mycelia_sdk` and scientific packages,
never the core, the engine or the interface.
"""
