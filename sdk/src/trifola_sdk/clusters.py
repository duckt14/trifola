# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Measures of a partition shared by the nodes that look for classes (NumPy only).

* :func:`silhouette_of`: how much closer each member is to its own class
  than to the nearest other (from a matrix of distances, so any distance
  can be used);
* :func:`adjusted_rand`: how alike two partitions of the same members are,
  corrected for chance (1: the same; about 0: no more alike than by chance).
"""

from __future__ import annotations

import numpy as np


def silhouette_of(distance: np.ndarray, labels: np.ndarray) -> float:
    """Mean silhouette from a square matrix of distances (members alone score 0)."""
    labels = np.asarray(labels)
    kinds = np.unique(labels)
    if len(kinds) < 2:
        return float("nan")
    scores = np.zeros(len(labels))
    for i in range(len(labels)):
        own = labels == labels[i]
        if own.sum() < 2:
            continue
        a = distance[i, own].sum() / (own.sum() - 1)
        b = min(
            distance[i, labels == other].mean() for other in kinds if other != labels[i]
        )
        top = max(a, b)
        scores[i] = (b - a) / top if top > 0 else 0.0
    return float(scores.mean())


def adjusted_rand(a: np.ndarray, b: np.ndarray) -> float:
    """The adjusted Rand index of two labellings (1: the same partition)."""
    _, ai = np.unique(a, return_inverse=True)
    _, bi = np.unique(b, return_inverse=True)
    table = np.zeros((ai.max() + 1, bi.max() + 1))
    np.add.at(table, (ai, bi), 1)

    def pairs(v: np.ndarray) -> float:
        return float((v * (v - 1) / 2).sum())

    index = pairs(table)
    rows, cols = pairs(table.sum(axis=1)), pairs(table.sum(axis=0))
    n = len(a)
    expected = rows * cols / (n * (n - 1) / 2) if n > 1 else 0.0
    top = (rows + cols) / 2
    return float((index - expected) / (top - expected)) if top != expected else 1.0


__all__ = ["adjusted_rand", "silhouette_of"]
