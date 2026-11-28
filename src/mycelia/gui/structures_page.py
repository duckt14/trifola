"""The Library's page of input structures: see, change, copy, share them.

Structures live in three places (the project, the user's own folder, those
that come with MYCELIA); the list shows them by place, the first of each
name winning, as when a session is imported. MYCELIA's own cannot be
changed: they are duplicated first. Deleting or editing a structure never
changes a session already imported with it, which keeps its own copy; the
page says so where it matters.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMenu,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mycelia.core import structure
from mycelia.core.structure import Found, Place, StructureError
from mycelia.gui import icons
from mycelia.gui.panels import Panel, PanelGroup
from mycelia.gui.rich import RichView
from mycelia.gui.state import AppState
from mycelia.gui.structure_dialog import PLACES, StructureDialog
from mycelia.gui.tasks import Tasks
from mycelia.gui.theme import ThemeManager
from mycelia.gui.widgets import Banner, button, label

ROLE = Qt.ItemDataRole.UserRole


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("StructuresPage", text)


def describe(found: Found) -> str:
    """A page about a structure, in Markdown."""
    s = found.structure
    where = PLACES[found.place]
    lines = [
        f"# {s.label}",
        "",
        f"`{s.name}` · {tr('revision')} {s.revision} · {where}",
        "",
    ]
    if s.description:
        lines += [s.description, ""]
    t = s.time
    time = {
        "unix": tr("seconds since 1970 in '{c}' ({u})"),
        "elapsed": tr("counted by the instrument in '{c}' ({u})"),
        "datetime": tr("dates and times in '{c}'"),
        "rate": tr("no column: {r} samples per second"),
    }[t.kind].format(c=t.column, u=t.unit, r=f"{t.rate_sps:g}" if t.rate_sps else "")
    if t.wall_clock is not None:
        time += tr("; the date from '{c}'").format(c=t.wall_clock.column)
    if t.zone:
        time += tr("; time zone {z}").format(z=t.zone)
    signal = ", ".join(s.signal.columns) or s.signal.pattern or ""
    rows = [
        (
            tr("Files"),
            f"`{s.files.pattern}`"
            + (tr(", in subfolders too") if s.files.recursive else ""),
        ),
        (
            tr("Written"),
            tr("separator {d}, decimal {m}, {e}").format(
                d=repr(s.files.delimiter), m=repr(s.files.decimal), e=s.files.encoding
            ),
        ),
        (tr("Time"), time),
        (
            tr("Signal"),
            tr("{c} in {u}").format(
                c=signal, u="µV" if s.signal.unit == "uV" else s.signal.unit
            )
            + (
                tr(", times {k:g}").format(k=s.signal.scale)
                if s.signal.scale != 1
                else ""
            )
            + {
                "separate": "",
                "mean": tr(", their mean"),
                "difference": tr(", first minus second"),
            }[s.signal.combine],
        ),
        (
            tr("Recordings"),
            {
                "folder": tr("the whole folder"),
                "subfolder": tr("one per subfolder"),
                "file": tr("one per file"),
            }[s.recordings.split],
        ),
    ]
    readings = s.environment.readings()
    if readings:
        rows.append(
            (
                tr("Environment"),
                ", ".join(
                    f"{k} ← '{r.column}' ({r.unit})" for k, r in readings.items()
                ),
            )
        )
    if s.instrument:
        rows.append(
            (tr("Instrument"), ", ".join(f"{k} = {v}" for k, v in s.instrument.items()))
        )
    lines += [f"| {tr('Part')} | {tr('How')} |", "|---|---|"]
    lines += [f"| {a} | {b.replace('|', '/')} |" for a, b in rows]
    if s.recordings.names or s.recordings.roles:
        lines += ["", f"## {tr('Names and roles')}", ""]
        for key in sorted(set(s.recordings.names) | set(s.recordings.roles)):
            role = s.recordings.roles.get(key)
            lines.append(
                f"- `{key or tr('(the folder)')}`: "
                f"{s.recordings.names.get(key, '')} {f'({role})' if role else ''}"
            )
    if found.path is not None:
        lines += ["", f"`{found.path}`"]
    return "\n".join(lines)


class StructuresPage(QWidget):
    """Every input structure, and what can be done with each."""

    def __init__(
        self,
        state: AppState,
        tasks: Tasks,
        themes: ThemeManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.state = state
        self.tasks = tasks
        self.themes = themes
        self.current: Found | None = None
        self.dialog: StructureDialog | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split)
        self.panels = PanelGroup("structures", self, themes.theme)

        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(12, 12, 6, 12)
        head = QHBoxLayout()
        head.addWidget(label(tr("Input structures"), "title"))
        head.addStretch(1)
        head.addWidget(button(tr("Reload"), clicked=self.refresh))
        side_layout.addLayout(head)
        side_head = head
        side_layout.addWidget(
            label(
                tr("How to read folders of CSV files from other instruments."),
                "caption",
                wrap=True,
            )
        )
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setAccessibleName(tr("Input structures by place"))
        self.tree.currentItemChanged.connect(self._selected)
        self.tree.itemActivated.connect(lambda *_: self.edit_current())
        side_layout.addWidget(self.tree, 1)
        row = QHBoxLayout()
        row.addWidget(button(tr("New from a folder…"), clicked=self.choose_new))
        row.addWidget(button(tr("Import a file…"), clicked=self.choose_import))
        row.addStretch(1)
        side_layout.addLayout(row)
        listing = Panel(self.panels, "structures", tr("Structures"), side, False)
        side_head.addWidget(listing.controls)
        split.addWidget(listing)

        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(16, 12, 16, 12)
        actions = QHBoxLayout()
        self.edit_button = button(tr("Edit…"), primary=True, clicked=self.edit_current)
        self.duplicate_button = button(tr("Duplicate…"), clicked=self._duplicate_menu)
        self.rename_button = button(tr("Rename…"), clicked=self.choose_rename)
        self.delete_button = button(tr("Delete"), clicked=self.ask_delete)
        self.export_button = button(tr("Export…"), clicked=self.choose_export)
        for widget in (
            self.edit_button,
            self.duplicate_button,
            self.rename_button,
            self.delete_button,
            self.export_button,
        ):
            actions.addWidget(widget)
        actions.addStretch(1)
        page_layout.addLayout(actions)
        self.banner = Banner()
        page_layout.addWidget(self.banner)
        self.page = RichView(themes.theme)
        page_layout.addWidget(self.page, 1)
        split.addWidget(page)
        split.setStretchFactor(1, 1)
        split.setSizes([320, 880])
        self.panels.splitter("main", split)
        self.panels.ready()

        state.project_changed.connect(self.refresh)
        themes.changed.connect(self._theme_changed)
        self.refresh()

    def _theme_changed(self, theme: object) -> None:
        self.panels.set_theme(self.themes.theme)
        self.page.set_theme(self.themes.theme)
        self.refresh()

    # ------------------------------------------------------------ list --

    @property
    def project(self) -> Path | None:
        """The open project's folder."""
        return self.state.project.folder if self.state.project is not None else None

    def refresh(self) -> None:
        """List every structure again, keeping the selection."""
        keep = (
            (self.current.place, self.current.structure.name) if self.current else None
        )
        found, problems = structure.available(self.project)
        self.tree.blockSignals(True)
        self.tree.clear()
        roots: dict[Place, QTreeWidgetItem] = {}
        chosen: QTreeWidgetItem | None = None
        titles = {
            Place.PROJECT: tr("This project"),
            Place.USER: tr("Your structures"),
            Place.BUNDLED: tr("With MYCELIA"),
        }
        for place in (Place.PROJECT, Place.USER, Place.BUNDLED):
            root = QTreeWidgetItem([titles[place]])
            root.setFlags(Qt.ItemFlag.ItemIsEnabled)
            roots[place] = root
        for item in found:
            entry = QTreeWidgetItem([item.structure.label])
            entry.setData(0, ROLE, item)
            entry.setToolTip(0, item.structure.name)
            roots[item.place].addChild(entry)
            if keep == (item.place, item.structure.name):
                chosen = entry
        for place, root in roots.items():
            if root.childCount() or place is not Place.PROJECT or self.project:
                self.tree.addTopLevelItem(root)
        if problems:
            root = QTreeWidgetItem([tr("Cannot be used ({n})").format(n=len(problems))])
            root.setIcon(0, icons.icon("problem", self.themes.theme))
            root.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for problem in problems:
                broken = QTreeWidgetItem([problem])
                broken.setToolTip(0, problem)
                broken.setIcon(0, icons.icon("problem", self.themes.theme))
                root.addChild(broken)
            self.tree.addTopLevelItem(root)
        self.tree.expandAll()
        self.tree.blockSignals(False)
        if chosen is not None:
            self.tree.setCurrentItem(chosen)
        else:
            self._show(None)

    def select(self, name: str, place: Place | None = None) -> bool:
        """Select a structure by name (and place)."""
        for i in range(self.tree.topLevelItemCount()):
            root = self.tree.topLevelItem(i)
            for j in range(root.childCount() if root else 0):
                child = root.child(j) if root else None
                value = child.data(0, ROLE) if child else None
                if (
                    child is not None
                    and isinstance(value, Found)
                    and value.structure.name == name
                    and (place is None or value.place is place)
                ):
                    self.tree.setCurrentItem(child)
                    return True
        return False

    def _selected(self, item: QTreeWidgetItem | None, *_: object) -> None:
        value = item.data(0, ROLE) if item is not None else None
        self._show(value if isinstance(value, Found) else None)

    def _show(self, found: Found | None) -> None:
        self.current = found
        self.banner.hide()
        writable = found is not None and found.place in (Place.PROJECT, Place.USER)
        self.edit_button.setEnabled(found is not None)
        self.edit_button.setText(
            tr("Edit…") if writable or found is None else tr("View and copy…")
        )
        self.duplicate_button.setEnabled(found is not None)
        self.rename_button.setEnabled(writable)
        self.delete_button.setEnabled(writable)
        self.export_button.setEnabled(found is not None)
        if found is None:
            self.page.show_markdown(
                "# "
                + tr("Input structures")
                + "\n\n"
                + tr(
                    "A structure says how to read a folder of CSV files: which files, "
                    "which column is the time, which the signal and in what unit, how "
                    "files make recordings. Choose one on the left, or make one from a "
                    "folder. Imported sessions keep their own copy: changing a "
                    "structure here never changes them."
                )
            )
            return
        self.page.show_markdown(describe(found))

    # --------------------------------------------------------- actions --

    def _open_dialog(self, folder: Path | None, start: Found | None) -> StructureDialog:
        dialog = StructureDialog(
            self.tasks,
            self.themes.theme,
            self.project,
            folder,
            start=start,
            importing=False,
            parent=self,
        )
        if start is not None and start.place is Place.BUNDLED:
            dialog.banner.show_message(
                tr(
                    "The structures of MYCELIA cannot be changed: saving makes a copy "
                    "in the project or in your structures."
                ),
                "info",
            )
        self.dialog = dialog

        def saved() -> None:
            if dialog.outcome is not None:
                self.refresh()
                self.select(
                    dialog.outcome.found.structure.name, dialog.outcome.found.place
                )
                self.banner.show_message(tr("Saved."), "good")

        dialog.accepted.connect(saved)
        dialog.open()
        return dialog

    def edit_current(self) -> StructureDialog | None:
        """Open the selected structure in the editor (a folder gives a preview)."""
        if self.current is None:
            return None
        return self._open_dialog(None, self.current)

    def choose_new(self) -> None:
        """Make a structure from a folder of CSV files."""
        folder = QFileDialog.getExistingDirectory(
            self, tr("Choose a folder of CSV files")
        )
        if folder:
            self.new_from(Path(folder))

    def new_from(self, folder: Path) -> StructureDialog:
        """Open the editor on what MYCELIA proposes for a folder."""
        return self._open_dialog(folder, None)

    def _duplicate_menu(self) -> None:
        menu = QMenu(self)
        if self.project is not None:
            menu.addAction(
                tr("Into this project"), lambda: self.duplicate(Place.PROJECT)
            )
        menu.addAction(tr("Into your structures"), lambda: self.duplicate(Place.USER))
        menu.exec(
            self.duplicate_button.mapToGlobal(self.duplicate_button.rect().bottomLeft())
        )

    def duplicate(self, place: Place) -> Found | None:
        """Copy the selected structure into the project or the user's own."""
        return self._act(
            lambda found: structure.duplicate(found, place, self.project),
            tr("Copied as “{name}”."),
        )

    def choose_rename(self) -> None:
        """Ask a new name for the selected structure."""
        if self.current is None:
            return
        name, ok = QInputDialog.getText(
            self,
            tr("Rename"),
            tr("New name (lower-case letters, digits, _ and -)"),
            QLineEdit.EchoMode.Normal,
            self.current.structure.name,
        )
        if ok and name.strip():
            self.rename_to(name.strip())

    def rename_to(self, name: str) -> Found | None:
        """Rename the selected structure."""
        return self._act(
            lambda found: structure.rename(found, name), tr("Renamed “{name}”.")
        )

    def ask_delete(self) -> None:
        """Ask, in the banner, before deleting the selected structure."""
        if self.current is None:
            return
        self.banner.show_message(
            tr(
                "Delete “{title}”? Sessions imported with it keep their own copy and "
                "read as before."
            ).format(title=self.current.structure.label),
            "caution",
            tr("Delete"),
            self.delete_current,
        )

    def delete_current(self) -> None:
        """Delete the selected structure (MYCELIA's cannot be deleted)."""
        found = self.current
        if found is None:
            return
        try:
            structure.remove(found)
        except StructureError as problem:
            self.banner.show_message(str(problem), "problem")
            return
        self.current = None
        self.refresh()
        self.banner.show_message(
            tr("“{title}” deleted.").format(title=found.structure.label), "good"
        )

    def choose_export(self) -> None:
        """Write the selected structure to a file, to share it."""
        if self.current is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("Export input structure"),
            f"{self.current.structure.name}.json",
            tr("Input structures (*.json)"),
        )
        if path:
            structure.export(self.current, Path(path))
            self.banner.show_message(tr("Written to {path}.").format(path=path), "good")

    def choose_import(self) -> None:
        """Add a structure from a file, into the project (or the user's own)."""
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Import input structure"), "", tr("Input structures (*.json)")
        )
        if path:
            self.import_file(Path(path))

    def import_file(self, path: Path, place: Place | None = None) -> Found | None:
        """Add a structure from a file."""
        target = place or (Place.PROJECT if self.project is not None else Place.USER)
        try:
            loaded = structure.load(path)
            found = structure.store(loaded.structure, target, self.project)
        except StructureError as problem:
            self.banner.show_message(str(problem), "problem")
            return None
        self.refresh()
        self.select(found.structure.name, found.place)
        self.banner.show_message(
            tr("“{title}” added to {place}.").format(
                title=found.structure.label, place=PLACES[found.place]
            ),
            "good",
        )
        return found

    def _act(self, change: Callable[[Found], Found], words: str) -> Found | None:
        found = self.current
        if found is None:
            return None
        try:
            done = change(found)
        except StructureError as problem:
            self.banner.show_message(str(problem), "problem")
            return None
        self.refresh()
        self.select(done.structure.name, done.place)
        self.banner.show_message(words.format(name=done.structure.name), "good")
        return done
