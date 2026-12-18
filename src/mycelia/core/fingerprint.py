# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Fingerprints: what identifies a file or a computation (design, section 7).

A fingerprint is a BLAKE2b digest written as ``"blake2b:<hex>"``. Files are
hashed by content, never by name or date, so a session moved to another disk
keeps its fingerprints and a file edited in place does not.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path

PREFIX = "blake2b:"
_DIGEST_BYTES = 16
_CHUNK = 1 << 20


def _new() -> hashlib.blake2b:
    return hashlib.blake2b(digest_size=_DIGEST_BYTES)


def of_file(path: Path) -> str:
    """The fingerprint of a file's content."""
    digest = _new()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK):
            digest.update(chunk)
    return PREFIX + digest.hexdigest()


def combine(parts: Iterable[str]) -> str:
    """One fingerprint for an ordered list of labelled parts.

    Each part is length-prefixed, so ``["ab", "c"]`` and ``["a", "bc"]`` give
    different fingerprints.
    """
    digest = _new()
    for part in parts:
        data = part.encode("utf-8")
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return PREFIX + digest.hexdigest()
