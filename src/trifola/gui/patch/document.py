# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The patch being edited, its file, and its history of changes.

Every edit becomes a new immutable :class:`Patch` pushed on an undo stack;
undo and redo are unlimited, parameters included. Consecutive changes of the
same parameter merge into one step, so typing a number is one undo, not one
per digit.
"""

from __future__ import annotations

import zlib
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QUndoCommand, QUndoStack

from trifola.engine.patch import Patch


class _Change(QUndoCommand):
    def __init__(
        self,
        document: PatchDocument,
        before: Patch,
        after: Patch,
        text: str,
        merge: str,
    ) -> None:
        super().__init__(text)
        self.document = document
        self.before = before
        self.after = after
        self.merge = merge

    def id(self) -> int:
        return zlib.crc32(self.merge.encode("utf-8")) & 0x7FFFFFFF if self.merge else -1

    def mergeWith(self, other: QUndoCommand) -> bool:  # noqa: N802 - Qt's name
        if not isinstance(other, _Change) or other.merge != self.merge:
            return False
        self.after = other.after
        return True

    def redo(self) -> None:
        self.document._show(self.after)

    def undo(self) -> None:
        self.document._show(self.before)


class PatchDocument(QObject):
    """The open patch."""

    changed = Signal(object)  # the Patch now shown
    file_changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.patch = Patch("untitled", ())
        self.path: Path | None = None
        self.undo = QUndoStack(self)
        self.undo.cleanChanged.connect(self.file_changed)  # C++ to C++: safe at exit

    @property
    def dirty(self) -> bool:
        """Whether there are changes not saved to the file."""
        return not self.undo.isClean()

    @property
    def title(self) -> str:
        """The patch's name, with a mark when it has unsaved changes."""
        return self.patch.name + (" •" if self.dirty else "")

    def apply(self, patch: Patch, text: str, merge: str = "") -> None:
        """Make a change, as one step of the history."""
        if patch == self.patch:
            return
        self.undo.push(_Change(self, self.patch, patch, text, merge))

    def _show(self, patch: Patch) -> None:
        self.patch = patch
        self.changed.emit(patch)

    def replace(self, patch: Patch, path: Path | None) -> None:
        """Start over with another patch: the history is cleared."""
        self.undo.clear()
        self.path = path
        self._show(patch)
        self.undo.setClean()
        self.file_changed.emit()

    def open(self, path: Path) -> None:
        """Open a patch file.

        Raises:
            trifola.engine.patch.PatchError: If it cannot be read.
        """
        self.replace(Patch.load(path), path)

    def save(self, path: Path | None = None) -> Path:
        """Write the patch to its file (or to ``path``, which becomes its file)."""
        target = path or self.path
        if target is None:
            raise ValueError("the patch has no file yet")
        target.parent.mkdir(parents=True, exist_ok=True)
        self.patch.save(target)
        self.path = target
        self.undo.setClean()
        self.file_changed.emit()
        return target
