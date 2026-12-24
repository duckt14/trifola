# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""How TRIFOLA looks: two themes, one accent, one typeface.

The palette is TRIFOLA's own, the colours of the earth truffles grow in.
The light theme is warm paper and umber ink, the dark theme is humus with
pale hyphae for text. A single accent, the violet-black of a ripe black
truffle's flesh (*Tuber melanosporum*), deepened in light and lightened in
dark, marks what can be acted on and what is selected; nothing else in the
chrome is coloured. It is the one hue the earthy colours of pin types never
take, so a selection always stands out. Status colours (good, look at this, problem) are
used only for status, and always next to an icon or a word, never alone.

Everything is made to be read for hours without strain (and checked by
``tests/test_gui_palette.py``): body text at least 11:1 on every background
it sits on, but never pure black on white or white on black; secondary text
at least 6:1, faint text and status colours at least 4.5:1, the edges of
controls at least 3:1; the accent far from every tone of pin types.

Data have their own colours, kept apart from the chrome: the three series
colours validated for colour blindness in the October figures (blue, orange,
aqua), and quiet tints for what lies over a recording (gaps, initial hours,
excluded windows, saturation). The typeface is Inter, bundled, as in the
figures: program, figures and reports read as one thing.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QObject, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QGuiApplication,
    QPainter,
    QPalette,
    QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit

from trifola.core import settings

RESOURCES = Path(__file__).resolve().parent / "resources"
LOGO = RESOURCES / "trifola-logo.svg"
"""The logo, filled: the rhinarium of a truffle dog, its nostrils cut out."""
LOGO_LINE = RESOURCES / "trifola-logo-line.svg"
"""Its light variant, drawn in one line."""
LOGO_FILL = "#623E87"
"""The colour the logo file is filled with, replaced by each theme's accent."""
FONT_FAMILY = "Inter"
FONT_FILES = (
    "Inter-Regular.ttf",
    "Inter-Italic.ttf",
    "Inter-Medium.ttf",
    "Inter-SemiBold.ttf",
)


class Mode(StrEnum):
    """Which theme to use."""

    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


@dataclass(frozen=True)
class Theme:
    """Every colour of one theme, by purpose."""

    name: str
    dark: bool
    # chrome
    window: str
    sidebar: str
    surface: str
    raised: str
    line: str
    line_strong: str
    text: str
    text_muted: str
    text_faint: str
    accent: str
    accent_hover: str
    accent_tint: str
    on_accent: str
    # status
    good: str
    caution: str
    problem: str
    good_tint: str
    caution_tint: str
    problem_tint: str
    # data
    series: tuple[str, str, str]
    plot_background: str
    grid: str
    gap_tint: str
    transient_tint: str
    excluded_tint: str
    saturation_tint: str
    # notes on the canvas: a sheet of paper a shade warmer than the surface
    note: str
    note_line: str


LIGHT = Theme(
    name="light",
    dark=False,
    window="#F6F1E8",
    sidebar="#EDE6DA",
    surface="#FFFFFF",
    raised="#FBF8F2",
    line="#E3DACB",
    line_strong="#978974",
    text="#1F1812",
    text_muted="#5C4D40",
    text_faint="#726453",
    accent="#623E87",
    accent_hover="#522D74",
    accent_tint="#EDE6F6",
    on_accent="#FFFFFF",
    good="#216E47",
    caution="#8A5500",
    problem="#B1332E",
    good_tint="#E5F1EA",
    caution_tint="#F7EDDC",
    problem_tint="#F8E5E3",
    series=("#2a78d6", "#eb6834", "#1baf7a"),
    plot_background="#FFFFFF",
    grid="#EDE6DB",
    gap_tint="#EAE3D7",
    transient_tint="#F5E6C8",
    excluded_tint="#E4E1EC",
    saturation_tint="#F6D9D6",
    note="#FBF6E6",
    note_line="#E3D8B8",
)

DARK = Theme(
    name="dark",
    dark=True,
    window="#16120E",
    sidebar="#1B1612",
    surface="#211B16",
    raised="#2A231C",
    line="#382E25",
    line_strong="#736558",
    text="#E8DFD1",
    text_muted="#B7A895",
    text_faint="#9B8C7B",
    accent="#BC96E7",
    accent_hover="#CFA9FB",
    accent_tint="#2C2138",
    on_accent="#16120E",
    good="#7FC59C",
    caution="#E0B35E",
    problem="#EC8A82",
    good_tint="#1E2E25",
    caution_tint="#332A19",
    problem_tint="#3A2321",
    series=("#5B9BEA", "#F08A5D", "#3CC895"),
    plot_background="#1C1713",
    grid="#2D251E",
    gap_tint="#2E2620",
    transient_tint="#3A3121",
    excluded_tint="#2B2838",
    saturation_tint="#41262A",
    note="#2A231B",
    note_line="#4C4132",
)


def load_fonts() -> str:
    """Register the bundled Inter files; return the family to use."""
    loaded = False
    for name in FONT_FILES:
        path = RESOURCES / "fonts" / name
        if path.is_file() and QFontDatabase.addApplicationFont(str(path)) >= 0:
            loaded = True
    return FONT_FAMILY if loaded else QFont().defaultFamily()


def system_prefers_dark() -> bool:
    """Whether the operating system asks for a dark appearance."""
    hints = QGuiApplication.styleHints()
    return bool(hints.colorScheme() == Qt.ColorScheme.Dark)


def resolve(mode: Mode) -> Theme:
    """The theme for a mode, following the system when asked."""
    if mode is Mode.SYSTEM:
        return DARK if system_prefers_dark() else LIGHT
    return DARK if mode is Mode.DARK else LIGHT


def palette(theme: Theme) -> QPalette:
    """A Qt palette, for the widgets the stylesheet does not reach."""
    p = QPalette()
    roles = {
        QPalette.ColorRole.Window: theme.window,
        QPalette.ColorRole.WindowText: theme.text,
        QPalette.ColorRole.Base: theme.surface,
        QPalette.ColorRole.AlternateBase: theme.raised,
        QPalette.ColorRole.Text: theme.text,
        QPalette.ColorRole.Button: theme.surface,
        QPalette.ColorRole.ButtonText: theme.text,
        QPalette.ColorRole.Highlight: theme.accent,
        QPalette.ColorRole.HighlightedText: theme.on_accent,
        QPalette.ColorRole.ToolTipBase: theme.raised,
        QPalette.ColorRole.ToolTipText: theme.text,
        QPalette.ColorRole.PlaceholderText: theme.text_faint,
        QPalette.ColorRole.Link: theme.accent,
        QPalette.ColorRole.Mid: theme.line,
    }
    for role, colour in roles.items():
        p.setColor(role, QColor(colour))
    for role in (
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
        QPalette.ColorRole.WindowText,
    ):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(theme.text_faint))
    return p


CHEVRONS = {"up": "M2 7.5 L6 3.5 L10 7.5", "down": "M2 4.5 L6 8.5 L10 4.5"}
"""The strokes of the arrows of a number field, on a 12-unit square."""


def logo(theme: Theme, size: int, ratio: float = 1.0) -> QPixmap:
    """The logo in the accent of ``theme``, ``size`` pixels square.

    ``ratio``: the screen's device pixel ratio, so that it stays sharp.
    """
    drawing = LOGO.read_text(encoding="utf-8").replace(LOGO_FILL, theme.accent)
    renderer = QSvgRenderer(QByteArray(drawing.encode("utf-8")))
    side = max(1, round(size * ratio))
    pixmap = QPixmap(side, side)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def mix(a: str, b: str, share: float) -> str:
    """The colour ``share`` of the way from ``a`` to ``b`` (both ``#RRGGBB``)."""
    channels = [
        round(int(a[i : i + 2], 16) * (1 - share) + int(b[i : i + 2], 16) * share)
        for i in (1, 3, 5)
    ]
    return "#" + "".join(f"{c:02X}" for c in channels)


def chevron(direction: str, colour: str) -> str:
    """The file of a small arrow in a colour, for the stylesheet's url().

    Qt draws a styled field's arrows from images only; they are written once
    per colour into the settings' cache, and found there again.
    """
    folder = settings.settings_path().parent / "cache" / "icons"
    path = folder / f"chevron-{direction}-{colour.lstrip('#')}.svg"
    if not path.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" '
            'viewBox="0 0 12 12"><path d="' + CHEVRONS[direction] + '" fill="none" '
            f'stroke="{colour}" stroke-width="1.6" stroke-linecap="round" '
            'stroke-linejoin="round"/></svg>',
            encoding="utf-8",
        )
    return path.as_posix()


def spin_buttons(t: Theme) -> str:
    """The arrows of number fields and lists: inside the field, quiet, clearly arrows.

    They sit within the field's padding, so the rounded border stays whole
    at every corner. Number fields: two halves at the right end, apart from
    the text by one hairline, each with its chevron; the half under the
    pointer takes the accent's tint, the arrow at the end of the range fades.
    Lists that drop down: one chevron, in the same place and colours.
    """
    up, down = chevron("up", t.text_muted), chevron("down", t.text_muted)
    up_hover, down_hover = chevron("up", t.accent), chevron("down", t.accent)
    up_off, down_off = chevron("up", t.line_strong), chevron("down", t.line_strong)
    return f"""
QAbstractSpinBox {{ padding: 4px 26px 4px 6px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
    subcontrol-origin: padding; width: 20px; background: transparent;
    border: none; border-left: 1px solid {t.line}; }}
QAbstractSpinBox::up-button {{ subcontrol-position: top right;
    border-top-right-radius: 5px; margin: 0; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right;
    border-bottom-right-radius: 5px; margin: 0;
    border-top: 1px solid {t.line}; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{
    background: {t.accent_tint}; }}
QAbstractSpinBox::up-button:pressed, QAbstractSpinBox::down-button:pressed {{
    background: {t.line}; }}
QAbstractSpinBox::up-arrow {{ image: url("{up}"); width: 10px; height: 10px; }}
QAbstractSpinBox::down-arrow {{ image: url("{down}"); width: 10px; height: 10px; }}
QAbstractSpinBox::up-arrow:hover {{ image: url("{up_hover}"); }}
QAbstractSpinBox::down-arrow:hover {{ image: url("{down_hover}"); }}
QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::up-arrow:off {{
    image: url("{up_off}"); }}
QAbstractSpinBox::down-arrow:disabled, QAbstractSpinBox::down-arrow:off {{
    image: url("{down_off}"); }}
QComboBox {{ padding: 4px 28px 4px 8px; }}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right; width: 22px;
    border: none; background: transparent; margin-right: 2px; border-radius: 4px; }}
QComboBox::drop-down:hover {{ background: {t.accent_tint}; }}
QComboBox::down-arrow {{ image: url("{down}"); width: 10px; height: 10px; }}
QComboBox::down-arrow:hover, QComboBox::down-arrow:on {{ image: url("{down_hover}"); }}
QComboBox::down-arrow:disabled {{ image: url("{down_off}"); }}
QPushButton#menu {{ padding-right: 26px; }}
QToolButton#help {{ min-width: 22px; max-width: 22px; min-height: 22px; max-height: 22px;
    padding: 0; border: 1px solid {t.line_strong}; border-radius: 11px;
    background: {t.surface}; color: {t.text_muted}; font-weight: 600; }}
QToolButton#help:hover {{ background: {t.accent_tint}; color: {t.accent};
    border-color: {t.accent}; }}
QPushButton::menu-indicator {{ image: url("{down}"); width: 10px; height: 10px;
    subcontrol-origin: padding; subcontrol-position: center right; right: 9px; }}
QPushButton::menu-indicator:disabled {{ image: url("{down_off}"); }}
"""


def stylesheet(t: Theme, family: str) -> str:
    """The stylesheet of the whole program for one theme.

    Hierarchy comes from type (size and weight), not from borders and
    shadows: panels are separated by one hairline, buttons are quiet, and the
    one primary action of a view is the only filled control.
    """
    return f"""
QWidget {{ font-family: "{family}"; font-size: 13px; color: {t.text}; }}
QMainWindow, QWidget#content, QStackedWidget#sections {{ background: {t.window}; }}
QWidget#sidebar {{ background: {t.sidebar}; border-right: 1px solid {t.line}; }}
QLabel#wordmark {{ font-size: 17px; font-weight: 600; letter-spacing: 3px; }}
QLabel#project_name {{ color: {t.text_muted}; font-size: 12px; }}
QListWidget#navigation {{ background: transparent; border: none; outline: none; }}
QListWidget#navigation::item {{ padding: 8px 14px; margin: 1px 8px; border-radius: 6px;
    color: {t.text_muted}; }}
QListWidget#navigation::item:hover {{ color: {t.text}; background: {t.raised}; }}
QListWidget#navigation::item:selected {{ color: {t.accent}; background: {t.accent_tint};
    font-weight: 600; }}

QLabel#title {{ font-size: 22px; font-weight: 600; }}
QLabel#heading {{ font-size: 15px; font-weight: 600; }}
QLabel#subheading {{ font-size: 13px; font-weight: 600; }}
QLabel#muted, QLabel#caption {{ color: {t.text_muted}; }}
QLabel#caption {{ font-size: 12px; }}
QLabel#faint {{ color: {t.text_faint}; font-size: 12px; }}
QLabel#figure {{ font-size: 20px; font-weight: 600; }}
QLabel#panelTitle {{ color: {t.text_muted}; font-size: 12px; font-weight: 600; }}
QFrame#panelHeader {{ background: {t.window}; border: none;
    border-bottom: 1px solid {t.line}; }}
QToolButton#panelButton {{ background: transparent; border: none; border-radius: 4px;
    padding: 0; }}
QToolButton#panelButton:hover {{ background: {t.accent_tint}; }}
QToolButton#panelButton:pressed {{ background: {t.line}; }}
QToolButton#panelButton:disabled {{ background: transparent; }}
QFrame#panelHeader[expanded="true"] {{ background: {t.accent_tint};
    border-bottom: 1px solid {t.accent}; }}
QFrame#panelHeader[expanded="true"] QLabel#panelTitle {{ color: {t.accent}; }}
QToolButton#panelBack {{ background: {t.accent_tint}; color: {t.accent}; font-weight: 600;
    border: 1px solid {t.accent}; border-radius: 5px; padding: 2px 8px 2px 6px; }}
QToolButton#panelBack:hover {{ background: {t.surface}; }}

QFrame#card {{ background: {t.surface}; border: 1px solid {t.line}; border-radius: 8px; }}
QFrame#card[uncertain="true"] {{ border: 1px solid {t.caution}; }}
QFrame#card[manual="true"] {{ border: 1px solid {t.line_strong}; }}
QFrame#rule {{ background: {t.line}; max-height: 1px; min-height: 1px; border: none; }}
QFrame#banner {{ background: {t.caution_tint}; border-radius: 6px; }}
QFrame#banner[kind="problem"] {{ background: {t.problem_tint}; }}
QFrame#banner[kind="good"] {{ background: {t.good_tint}; }}
QFrame#banner[kind="info"] {{ background: {t.accent_tint}; }}
QFrame#banner[kind="idle"] {{ background: {t.raised}; }}
QFrame#banner[kind="idle"] QLabel {{ color: {t.text_muted}; }}

QLabel#badge {{ border-radius: 4px; padding: 1px 6px; font-size: 11px; font-weight: 600;
    background: {t.raised}; color: {t.text_muted}; border: 1px solid {t.line}; }}
QLabel#badge[kind="auto"] {{ color: {t.text_muted}; }}
QLabel#badge[kind="manual"] {{ color: {t.accent}; background: {t.accent_tint};
    border-color: {t.accent_tint}; }}
QLabel#badge[kind="good"] {{ color: {t.good}; background: {t.good_tint}; border-color: {t.good_tint}; }}
QLabel#badge[kind="caution"] {{ color: {t.caution}; background: {t.caution_tint};
    border-color: {t.caution_tint}; }}
QLabel#badge[kind="problem"] {{ color: {t.problem}; background: {t.problem_tint};
    border-color: {t.problem_tint}; }}

QPushButton {{ background: {t.surface}; border: 1px solid {t.line_strong}; border-radius: 6px;
    padding: 5px 12px; }}
QPushButton:hover {{ border-color: {t.text_faint}; background: {t.raised}; }}
QPushButton:pressed {{ background: {t.line}; }}
QPushButton:disabled {{ color: {t.text_faint}; border-color: {t.line}; }}
QPushButton:focus {{ border: 1px solid {t.accent}; }}
QPushButton#primary {{ background: {t.accent}; color: {t.on_accent}; border: 1px solid {t.accent};
    font-weight: 600; }}
QPushButton#primary:hover {{ background: {t.accent_hover}; border-color: {t.accent_hover}; }}
QPushButton#link {{ border: none; background: transparent; color: {t.accent}; padding: 2px 0; }}
QPushButton#link:hover {{ text-decoration: underline; }}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit {{
    background: {t.surface}; border: 1px solid {t.line_strong}; border-radius: 6px;
    padding: 4px 6px; selection-background-color: {t.accent}; selection-color: {t.on_accent}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QPlainTextEdit:focus, QTextEdit:focus {{ border: 1px solid {t.accent}; }}
QComboBox QAbstractItemView {{ background: {t.surface}; border: 1px solid {t.line};
    selection-background-color: {t.accent_tint}; selection-color: {t.text}; }}

QTreeWidget, QTreeView, QListWidget, QTableWidget, QTableView, QTextBrowser {{
    background: {t.surface}; border: 1px solid {t.line}; border-radius: 8px;
    alternate-background-color: {t.raised}; outline: none; }}
QTreeView::item, QListView::item, QTableView::item {{ padding: 4px 4px; }}
QTreeView::item:selected, QListView::item:selected, QTableView::item:selected {{
    background: {t.accent_tint}; color: {t.text}; }}
QHeaderView {{ background: transparent; border: none; }}
QHeaderView::section {{ background: {t.surface}; color: {t.text_muted}; border: none;
    border-bottom: 1px solid {t.line}; padding: 5px 6px; font-weight: 600; }}
QHeaderView::section:horizontal:first, QHeaderView::section:horizontal:only-one {{
    border-top-left-radius: 7px; }}
QHeaderView::section:horizontal:last, QHeaderView::section:horizontal:only-one {{
    border-top-right-radius: 7px; }}
QTableView QTableCornerButton::section {{ background: {t.surface}; border: none;
    border-bottom: 1px solid {t.line}; border-top-left-radius: 7px; }}
QTableView {{ gridline-color: {t.line}; }}

QTabBar::tab {{ background: transparent; color: {t.text_muted}; padding: 6px 12px;
    border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {t.text}; border-bottom: 2px solid {t.accent}; }}
QTabWidget::pane {{ border: none; }}

QStatusBar {{ background: {t.sidebar}; border-top: 1px solid {t.line}; color: {t.text_muted}; }}
QStatusBar QLabel {{ color: {t.text_muted}; padding: 0 8px; }}
QProgressBar {{ border: none; border-radius: 3px; background: {t.line}; max-height: 6px;
    text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 3px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {mix(t.line, t.line_strong, 0.45)};
    border-radius: 4px; min-height: 30px; margin: 2px 3px 2px 3px; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {mix(t.line, t.line_strong, 0.45)};
    border-radius: 4px; min-width: 30px; margin: 3px 2px 3px 2px; }}
QScrollBar::handle:hover, QScrollBar::handle:pressed {{ background: {t.line_strong}; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QSplitter::handle {{ background: {t.line}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}
QSplitter#roomy::handle {{ background: transparent; }}
QSplitter#roomy::handle:horizontal {{ width: 14px; }}
QToolTip {{ background: {t.raised}; color: {t.text}; border: 1px solid {t.line}; padding: 4px; }}
QMenuBar {{ background: {t.window}; }}
QMenu {{ background: {t.surface}; border: 1px solid {t.line}; padding: 4px; }}
QMenu::item {{ padding: 5px 18px; border-radius: 4px; }}
QMenu::item:selected {{ background: {t.accent_tint}; color: {t.text}; }}
QCheckBox, QRadioButton {{ spacing: 7px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 14px; height: 14px; border: 1px solid {t.line_strong}; background: {t.surface}; }}
QCheckBox::indicator {{ border-radius: 3px; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {t.accent}; }}
QCheckBox::indicator:checked {{ background: {t.accent}; border-color: {t.accent}; image: none; }}
QRadioButton::indicator:checked {{ background: {t.surface}; border: 4px solid {t.accent}; width: 8px; height: 8px; }}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{ background: {t.raised}; border-color: {t.line}; }}
""" + spin_buttons(t)


class SpinTextMargin(QObject):
    """Give the text of number fields the same left margin as every other field.

    A number field draws its text in an inner line edit that its stylesheet
    padding does not reach; so each one, as it is first shown, gets the
    margin directly.
    """

    MARGIN = 7

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt's name)
        """Set the margin as a number field is polished; let every event through."""
        if event.type() == QEvent.Type.Polish and isinstance(watched, QAbstractSpinBox):
            inner = watched.findChild(QLineEdit)
            if inner is not None:
                inner.setTextMargins(self.MARGIN, 0, 0, 0)
        return False


class ThemeManager(QObject):
    """The current theme of the application, and its changes."""

    changed = Signal(object)  # the new Theme

    def __init__(
        self, application: QApplication, mode: Mode = Mode.SYSTEM, fields: bool = True
    ) -> None:
        """Load the typeface and resolve the theme.

        ``fields``: also give number fields their text margin (an event
        filter on the whole application, which the manual's window, a web
        view, cannot live with: it runs in a process of its own without it).
        """
        super().__init__(application)
        self.application = application
        self.family = load_fonts()
        self.mode = mode
        self.theme = resolve(mode)
        self.margins = SpinTextMargin(self)
        if fields:
            application.installEventFilter(self.margins)
        hints = QGuiApplication.styleHints()
        hints.colorSchemeChanged.connect(self._system_changed)

    def apply(self, mode: Mode | None = None) -> Theme:
        """Apply a mode (or the current one again) to the whole application."""
        if mode is not None:
            self.mode = mode
        self.theme = resolve(self.mode)
        font = QFont(self.family)
        font.setPointSizeF(10.0)
        font.setPixelSize(13)
        self.application.setFont(font)
        self.application.setPalette(palette(self.theme))
        self.application.setStyleSheet(stylesheet(self.theme, self.family))
        self.changed.emit(self.theme)
        return self.theme

    def _system_changed(self, *_: object) -> None:
        if self.mode is Mode.SYSTEM:
            self.apply()
