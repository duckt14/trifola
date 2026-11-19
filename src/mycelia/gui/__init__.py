"""The graphical interface, built with PySide6.

The interface draws and never computes: every analysis runs in the engine's
worker processes, so the window stays responsive during hours of work.

This is the only package allowed to import Qt.
"""
