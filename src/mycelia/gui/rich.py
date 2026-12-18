# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Pages of text in the program's own style: one renderer for every view.

Documentation, receipts, previews, the Library's pages, results: everything
people read is turned into HTML here and shown in a :class:`RichView`, with
the theme's colours, the Inter typeface, headings, tables with alternate
rows, boxes for outcomes and warnings, and figures that fit the width of the
view. Markdown written by nodes and reports goes through ``markdown-it-py``
and then through the same styling, so a report looks like the rest of the
program, and nothing it says is left out.

Qt shows a subset of HTML 4 and CSS 2: boxes are therefore one-row tables,
and their colours are attributes, which Qt always honours.
"""

from __future__ import annotations

import hashlib
import html
import re
from collections.abc import Callable, Sequence
from pathlib import Path

from markdown_it import MarkdownIt
from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QImage, QResizeEvent
from PySide6.QtWidgets import QTextBrowser, QWidget

from mycelia.core import settings
from mycelia.gui.theme import Theme
from mycelia_sdk import charts

MAX_IMAGE = 1800
"""Widest copy of a figure made for the screen (the original stays on disk)."""

READING_WIDTH = 1100
"""Widest a figure is drawn, so that it stays readable beside its text."""

KINDS = ("good", "caution", "problem", "info")

_MARKDOWN = MarkdownIt("commonmark", {"html": True, "typographer": False}).enable(
    ["table", "strikethrough"]
)
_DETAILS_START = re.compile(r"^\s*<details>\s*<summary>(.*?)</summary>\s*$", re.M)
_DETAILS_END = re.compile(r"^\s*</details>\s*$", re.M)
_IMAGE_TAG = re.compile(r'(?:<p>)?<img src="([^"]+)" alt="([^"]*)"\s*/?>(?:</p>)?')
_WIDTH_TOKEN = re.compile(r'width="\{\{W:(\d+):(\d+)\}\}"')
_LIVE = re.compile(r"<!--LIVE:(.*?)-->")


def esc(text: object) -> str:
    """Text made safe inside HTML."""
    return html.escape(str(text), quote=True)


# ------------------------------------------------------------------ style --


def stylesheet(theme: Theme) -> str:
    """The default style of every page, from the theme's tokens."""
    t = theme
    return f"""
body {{ color: {t.text}; font-family: "Inter"; font-size: 13px; }}
h1 {{ font-size: 21px; font-weight: 600; margin-top: 2px; margin-bottom: 4px; }}
h2 {{ font-size: 16px; font-weight: 600; margin-top: 20px; margin-bottom: 6px;
      color: {t.text}; }}
h3 {{ font-size: 14px; font-weight: 600; margin-top: 14px; margin-bottom: 4px; }}
h4 {{ font-size: 13px; font-weight: 600; margin-top: 10px; margin-bottom: 2px;
      color: {t.text_muted}; }}
p {{ margin-top: 4px; margin-bottom: 8px; line-height: 145%; }}
li {{ margin-bottom: 3px; line-height: 140%; }}
a {{ color: {t.accent}; text-decoration: none; }}
code {{ font-family: "JetBrains Mono", "Menlo", "DejaVu Sans Mono", monospace;
        font-size: 12px; color: {t.accent}; background-color: {t.accent_tint}; }}
pre {{ font-family: "JetBrains Mono", "Menlo", "DejaVu Sans Mono", monospace;
       font-size: 12px; color: {t.text}; }}
th {{ color: {t.text_muted}; font-weight: 600; text-align: left; }}
td {{ vertical-align: top; }}
.muted {{ color: {t.text_muted}; }}
.faint {{ color: {t.text_faint}; }}
.small {{ font-size: 12px; }}
.label {{ color: {t.text_muted}; }}
.big {{ font-size: 26px; font-weight: 600; }}
.mono {{ font-family: "JetBrains Mono", "Menlo", "DejaVu Sans Mono", monospace;
         font-size: 12px; }}
"""


# ------------------------------------------------------------- building --


class Html:
    """A page under construction, in the theme's style."""

    def __init__(self, theme: Theme) -> None:
        self.theme = theme
        self.parts: list[str] = []

    def raw(self, text: str) -> Html:
        """Add HTML as it is."""
        self.parts.append(text)
        return self

    def heading(self, text: str, level: int = 1, note: str = "") -> Html:
        """A heading, with an optional line under it in a quieter colour."""
        self.parts.append(f"<h{level}>{esc(text)}</h{level}>")
        if note:
            self.parts.append(f'<p class="muted small">{note}</p>')
        return self

    def para(self, text: str, css: str = "", escape: bool = True) -> Html:
        """A paragraph."""
        body = esc(text) if escape else text
        klass = f' class="{css}"' if css else ""
        self.parts.append(f"<p{klass}>{body}</p>")
        return self

    def link(self, href: str, text: str) -> Html:
        """A paragraph holding one link."""
        self.parts.append(f'<p><a href="{esc(href)}">{esc(text)}</a></p>')
        return self

    def markdown(self, text: str, base: Path | None = None) -> Html:
        """Markdown, in the page's style."""
        self.parts.append(markdown_html(text, self.theme, base))
        return self

    def facts(self, rows: Sequence[tuple[str, str]], escape: bool = True) -> Html:
        """Label and value, one per row."""
        if not rows:
            return self
        cells = "".join(
            f'<tr><td width="30%" valign="top" class="label">{esc(a)}</td>'
            f'<td valign="top">{esc(b) if escape else b}</td></tr>'
            for a, b in rows
        )
        self.parts.append(
            f'<table width="100%" cellspacing="0" cellpadding="5">{cells}</table>'
        )
        return self

    def table(
        self,
        headers: Sequence[str],
        rows: Sequence[Sequence[str]],
        right: Sequence[int] = (),
        escape: bool = True,
        widths: Sequence[int] = (),
    ) -> Html:
        """A table with a header and alternate rows (see :func:`grid`)."""
        self.parts.append(grid(self.theme, headers, rows, right, escape, widths))
        return self

    def callout(
        self, kind: str, title: str, body: str = "", escape: bool = True
    ) -> Html:
        """A box for an outcome, a warning or a note."""
        self.parts.append(callout(self.theme, kind, title, body, escape))
        return self

    def card(self, inner: Callable[[Html], object]) -> Html:
        """A raised box holding what ``inner`` adds."""
        page = Html(self.theme)
        inner(page)
        self.parts.append(card(self.theme, page.text()))
        return self

    def code(self, text: str) -> Html:
        """Text that keeps its lines and spaces: a trace, a declaration."""
        self.parts.append(code_block(self.theme, text))
        return self

    def log(self, lines: list[str]) -> Html:
        """A node's log, wrapped to the page's width (see :func:`log_block`)."""
        self.parts.append(log_block(self.theme, lines))
        return self

    def figure(self, path: Path, title: str = "") -> Html:
        """An image that fits the width of the view; a click opens the original."""
        self.parts.append(figure_html(path, title))
        return self

    def text(self) -> str:
        """The HTML so far."""
        return "\n".join(self.parts)


def badge(theme: Theme, text: str, kind: str = "info") -> str:
    """A small coloured word: a state, a type, a grade."""
    colour, tint = _colours(theme, kind)
    return (
        f'<span style="background-color:{tint}; color:{colour}; font-weight:600;">'
        f"&nbsp;{esc(text)}&nbsp;</span>"
    )


def _colours(theme: Theme, kind: str) -> tuple[str, str]:
    return {
        "good": (theme.good, theme.good_tint),
        "caution": (theme.caution, theme.caution_tint),
        "problem": (theme.problem, theme.problem_tint),
        "info": (theme.accent, theme.accent_tint),
        "muted": (theme.text_muted, theme.raised),
    }.get(kind, (theme.accent, theme.accent_tint))


def callout(
    theme: Theme, kind: str, title: str, body: str = "", escape: bool = True
) -> str:
    """A box with a coloured edge, for outcomes, warnings and notes."""
    colour, tint = _colours(theme, kind)
    inner = f'<p style="margin:0;"><b style="color:{colour};">{esc(title)}</b></p>'
    if body:
        text = esc(body).replace("\n", "<br>") if escape else body
        inner += f'<p style="margin-top:4px; margin-bottom:0;">{text}</p>'
    return (
        f'<table width="100%" cellspacing="0" cellpadding="0" '
        f'style="margin-top:6px; margin-bottom:8px;"><tr>'
        f'<td width="4" bgcolor="{colour}"></td>'
        f'<td bgcolor="{tint}" style="padding:9px 12px;">{inner}</td>'
        f"</tr></table>"
    )


def card(theme: Theme, inner: str) -> str:
    """A raised box."""
    return (
        f'<table width="100%" cellspacing="0" cellpadding="12" '
        f'bgcolor="{theme.raised}" '
        f'style="margin-top:6px; margin-bottom:10px;"><tr><td>{inner}</td></tr></table>'
    )


LOG_LINE = re.compile(r"^\[(debug|info|warning|error)\] ?(.*)$", re.S)


def log_block(theme: Theme, lines: list[str]) -> str:
    """A node's log, one entry under the other, wrapped to the page's width.

    Unlike :func:`code_block`, nothing keeps its line: a long entry wraps
    instead of widening the page. Warnings and errors carry their level, in
    its colour; plain information does not need saying.
    """
    colours = {
        "warning": theme.caution,
        "error": theme.problem,
        "debug": theme.text_faint,
    }
    entries = []
    for line in lines:
        found = LOG_LINE.match(line)
        level, text = found.groups() if found else ("info", line)
        mark = (
            f'<span style="color:{colours[level]};">{esc(level)}</span> &nbsp;'
            if level in colours
            else ""
        )
        entries.append(
            f'<p class="mono" style="margin-top:0; margin-bottom:4px;">'
            f"{mark}{esc(text)}</p>"
        )
    return (
        f'<table width="100%" cellspacing="0" cellpadding="10" '
        f'bgcolor="{theme.raised}" '
        f'style="margin-top:4px; margin-bottom:8px;"><tr><td>'
        f"{''.join(entries)}</td></tr></table>"
    )


def code_block(theme: Theme, text: str) -> str:
    """Lines kept as written, in a quiet box."""
    return (
        f'<table width="100%" cellspacing="0" cellpadding="10" '
        f'bgcolor="{theme.raised}" '
        f'style="margin-top:4px; margin-bottom:8px;"><tr><td>'
        f'<pre style="margin:0;">{esc(text)}</pre></td></tr></table>'
    )


def grid(
    theme: Theme,
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    right: Sequence[int] = (),
    escape: bool = True,
    widths: Sequence[int] = (),
) -> str:
    """A table with a header line and alternate rows.

    ``widths`` fixes each column's share of the width, in percent, so that
    tables of the same kind line up whatever their text (the columns of a
    node's inputs, outputs and parameters, the pages of pin types); without
    it the columns follow their contents. Cells start at the top, so rows of
    several lines read across.
    """

    def align(i: int) -> str:
        side = ' align="right"' if i in right else ' align="left"'
        return side + (f' width="{widths[i]}%"' if i < len(widths) else "")

    head = "".join(
        f'<th{align(i)} valign="bottom" style="padding:6px 8px; '
        f'border-bottom:1px solid {theme.line_strong};">{esc(h)}</th>'
        for i, h in enumerate(headers)
    )
    body = []
    for n, row in enumerate(rows):
        shade = f' bgcolor="{theme.raised}"' if n % 2 else ""
        cells = "".join(
            f'<td{align(i)} valign="top" style="padding:5px 8px;">'
            f"{esc(c) if escape else c}</td>"
            for i, c in enumerate(row)
        )
        body.append(f"<tr{shade}>{cells}</tr>")
    head_row = f"<tr>{head}</tr>" if headers else ""
    return (
        f'<table width="100%" cellspacing="0" cellpadding="0" '
        f'style="margin-top:4px; margin-bottom:10px;">{head_row}{"".join(body)}</table>'
    )


# --------------------------------------------------------------- images --


def image_cache() -> Path:
    """Where the screen copies of figures are kept (rebuilt at will)."""
    return settings.settings_path().parent / "cache" / "images"


def fitted(path: Path) -> tuple[Path, int, int]:
    """A copy of a figure no wider than :data:`MAX_IMAGE`, and its size.

    The copy is made once and kept, by the file's path, size and date: a
    figure of 5000 pixels is decoded once, not every time a page is shown.
    Small figures are used as they are.
    """
    try:
        stat = path.stat()
    except OSError:
        return path, READING_WIDTH, READING_WIDTH * 2 // 3
    key = hashlib.sha1(
        f"{path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}".encode()
    ).hexdigest()
    folder = image_cache()
    for found in folder.glob(f"{key}_*x*.png"):
        width, height = (int(v) for v in found.stem.rsplit("_", 1)[1].split("x"))
        return found, width, height
    image = QImage(str(path))
    if image.isNull():
        return path, READING_WIDTH, READING_WIDTH * 2 // 3
    if image.width() <= MAX_IMAGE:
        return path, image.width(), image.height()
    small = image.scaledToWidth(MAX_IMAGE, Qt.TransformationMode.SmoothTransformation)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{key}_{small.width()}x{small.height()}.png"
    small.save(str(target))
    return target, small.width(), small.height()


def figure_html(path: Path, title: str = "") -> str:
    """A figure: its screen copy, as wide as the view allows, linked to the original."""
    shown, width, height = fitted(path)
    url = QUrl.fromLocalFile(str(path.resolve())).toString()
    src = QUrl.fromLocalFile(str(shown.resolve())).toString()
    caption = (
        f'<p class="muted small" align="center" style="margin-top:2px;">'
        f"{esc(title)}</p>"
        if title
        else ""
    )
    return (
        f'<p align="center" style="margin-top:8px; margin-bottom:2px; '
        f'line-height:100%;">'
        f'<a href="{url}"><img src="{src}" width="{{{{W:{width}:{height}}}}}"></a></p>'
        f"{caption}"
    )


# ------------------------------------------------------------- markdown --


def chart_beside(path: Path) -> Path | None:
    """The live chart written beside a figure (``{stem}.npz``), if there is one."""
    return charts.chart_of([path.with_suffix(charts.SUFFIX)])


def markdown_parts(
    text: str, theme: Theme, base: Path | None = None
) -> list[str | Path]:
    """Markdown in the program's style, cut where a figure can be drawn live.

    The pieces are HTML, and between them the image of every figure that
    stands in a paragraph of its own and has its chart beside it: the
    caller draws those live. Every other figure stays in the HTML.
    """
    rendered = markdown_html(text, theme, base, live=True)
    pieces: list[str | Path] = []
    for i, piece in enumerate(_LIVE.split(rendered)):
        if i % 2:
            pieces.append(Path(html.unescape(piece)))
        elif piece.strip():
            pieces.append(piece)
    return pieces


def markdown_html(
    text: str, theme: Theme, base: Path | None = None, live: bool = False
) -> str:
    """Markdown turned into HTML in the program's style.

    Tables get the header line and alternate rows, quotes become boxes,
    ``<details>`` blocks a titled box (Qt cannot fold them), and images the
    fitted figures of :func:`figure_html`, relative to ``base``. With
    ``live``, a figure alone in its paragraph with a chart beside it becomes
    a marker that :func:`markdown_parts` cuts at.
    """
    marked = _DETAILS_START.sub(lambda m: f"\n\nDETAILSSTART{m.group(1)}\n\n", text)
    marked = _DETAILS_END.sub("\n\nDETAILSEND\n\n", marked)
    rendered = _MARKDOWN.render(marked)

    def details(match: re.Match[str]) -> str:
        return (
            f'<table width="100%" cellspacing="0" cellpadding="10" '
            f'bgcolor="{theme.raised}" style="margin-top:6px; margin-bottom:8px;">'
            f'<tr><td><p class="muted small" style="margin-top:0;"><b>'
            f"{match.group(1)}</b></p>"
        )

    rendered = re.sub(r"<p>DETAILSSTART(.*?)</p>", details, rendered)
    rendered = rendered.replace("<p>DETAILSEND</p>", "</td></tr></table>")
    rendered = _tables(rendered, theme)
    colour, tint = theme.accent, theme.accent_tint
    rendered = rendered.replace(
        "<blockquote>",
        f'<table width="100%" cellspacing="0" cellpadding="0" '
        f'style="margin-top:6px; margin-bottom:8px;"><tr>'
        f'<td width="4" bgcolor="{colour}"></td>'
        f'<td bgcolor="{tint}" style="padding:6px 12px;">',
    ).replace("</blockquote>", "</td></tr></table>")

    def image(match: re.Match[str]) -> str:
        source, title = html.unescape(match.group(1)), html.unescape(match.group(2))
        if "://" in source:
            return match.group(0)
        path = Path(source) if base is None else (base / source)
        if not path.is_file():
            return f'<p class="muted">[{esc(title or source)}]</p>'
        whole = match.group(0)
        alone = whole.startswith("<p>") and whole.endswith("</p>")
        if live and alone and chart_beside(path) is not None:
            return f"<!--LIVE:{esc(str(path))}-->"
        return figure_html(path, "")

    rendered = _IMAGE_TAG.sub(image, rendered)
    return rendered


def _tables(rendered: str, theme: Theme) -> str:
    """Give Markdown tables the style of :func:`grid`."""
    out: list[str] = []
    row = 0
    rendered = re.sub(
        r"<thead>\s*<tr>(\s*<th[^>]*>\s*</th>)+\s*</tr>\s*</thead>", "", rendered
    )
    pieces = re.split(
        r"(<table>|</table>|<tr>|<th(?:\s[^>]*)?>|<td(?:\s[^>]*)?>)", rendered
    )
    for piece in pieces:
        if piece == "<table>":
            row = 0
            out.append(
                '<table width="100%" cellspacing="0" cellpadding="0" '
                'style="margin-top:4px; margin-bottom:10px;">'
            )
        elif piece == "<tr>":
            shade = f' bgcolor="{theme.raised}"' if row % 2 == 0 and row > 0 else ""
            row += 1
            out.append(f"<tr{shade}>")
        elif piece.startswith("<th") and not piece.startswith(("<thead", "<tbody")):
            align = ' align="right"' if "right" in piece else ""
            out.append(
                f'<th{align} style="padding:6px 8px; border-bottom:1px solid '
                f'{theme.line_strong};">'
            )
        elif piece.startswith("<td"):
            align = ' align="right"' if "right" in piece else ""
            out.append(f'<td{align} style="padding:5px 8px;">')
        else:
            out.append(piece)
    return "".join(out)


# ----------------------------------------------------------------- view --


class RichView(QTextBrowser):
    """A page in the program's style; its figures follow the view's width.

    Links to files open in the system's viewer (a figure's original, a
    folder), links on the web in the browser, ``#anchors`` in the page;
    ``mycelia:`` links are handed to the page's owner (:attr:`special`).
    """

    special = Signal(str)

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.source_html = ""
        self.rendered_width = 0
        self.setOpenLinks(False)
        self.anchorClicked.connect(self._open)
        self.document().setDocumentMargin(18)
        self._apply_theme()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self._render)

    def _apply_theme(self) -> None:
        self.document().setDefaultStyleSheet(stylesheet(self.theme))

    def set_theme(self, theme: Theme) -> None:
        """Use another theme (the page itself is made again by its owner)."""
        self.theme = theme
        self._apply_theme()
        self._render()

    def show_html(self, body: str, base: Path | None = None) -> None:
        """Show a page made with :class:`Html` (or :func:`markdown_html`)."""
        self.source_html = body
        if base is not None:
            self.document().setBaseUrl(QUrl.fromLocalFile(str(base) + "/"))
        self._render(keep_scroll=False)

    def clear(self) -> None:
        """Show nothing (and nothing again when the view is resized)."""
        self.source_html = ""
        super().clear()

    def show_page(self, page: Html, base: Path | None = None) -> None:
        """Show a page under construction."""
        self.show_html(page.text(), base)

    def show_markdown(self, text: str, base: Path | None = None) -> None:
        """Show Markdown in the program's style."""
        self.show_html(markdown_html(text, self.theme, base), base)

    def available_width(self) -> int:
        """How wide a figure can be drawn."""
        margin = int(self.document().documentMargin() * 2) + 24
        return max(240, min(READING_WIDTH, self.viewport().width() - margin))

    def _render(self, keep_scroll: bool = True) -> None:
        width = self.available_width()
        self.rendered_width = width

        def size(match: re.Match[str]) -> str:
            natural, tall = int(match.group(1)), int(match.group(2))
            shown = min(width, natural)
            return f'width="{shown}" height="{round(tall * shown / max(natural, 1))}"'

        body = _WIDTH_TOKEN.sub(size, self.source_html)
        position = self.verticalScrollBar().value()
        self.setHtml(f"<html><body>{body}</body></html>")
        if keep_scroll:
            self.verticalScrollBar().setValue(position)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt's name
        """Fit the figures again once the width has settled."""
        super().resizeEvent(event)
        if (
            "{{W:" in self.source_html
            and abs(self.available_width() - self.rendered_width) > 24
        ):
            self.timer.start()

    def _open(self, url: QUrl) -> None:
        if url.scheme() == "mycelia":
            self.special.emit(url.path())  # handled by the page's owner
            return
        if url.scheme() in ("", None) and url.fragment():
            self.scrollToAnchor(url.fragment())
            return
        QDesktopServices.openUrl(url)
