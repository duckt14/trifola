"""Provisional nodes: the October 2026 analysis, unchanged, as a patch.

Stage 2 of the development plan proves the engine by re-running
``analisi_completa.py`` as a patch with identical numbers. These nodes do
exactly what that script did: each one runs one of the October scripts,
copied verbatim in ``_scripts/``, as a separate process with the same
arguments, and hands on its printed output, its JSON summary and its figure.
Nothing in the calculations is rewritten, so the numbers cannot differ.

They are provisional. Stage 4 replaces them with proper library nodes,
written against the kit with their power checks, which must reproduce the
same reference numbers; then this package is removed.
"""
