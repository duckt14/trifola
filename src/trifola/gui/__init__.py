# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The graphical interface, built with PySide6.

The interface draws and never computes: every analysis runs in the engine's
worker processes, so the window stays responsive during hours of work.

This is the only package allowed to import Qt.
"""
