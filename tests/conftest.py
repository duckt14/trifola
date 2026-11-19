"""Shared test set-up."""

from __future__ import annotations

import os

# Qt needs no display when it draws offscreen. Set before any Qt import, and
# only if the caller has not chosen a platform already.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
