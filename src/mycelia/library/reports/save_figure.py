# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Save figure: write a figure to a file, as PNG or JPG, at the resolution asked.

The file goes into a folder of the project (``exports/`` unless you choose
another), named as you say. It is one of the few nodes that write outside
their own work folder (with *State index* and *Motif detector export*, when
asked to export), because writing a file is what it is for; the figure is
also handed on, so it shows in the preview and can feed a report.

**Resolution.** A figure node draws at its own resolution (300 dpi unless
set otherwise). Asking for less here reduces the image; asking for more
can only enlarge the pixels already drawn, which adds no detail: the node
says so, and the right way is to raise the figure node's dpi instead.

JPG has no transparency and loses a little detail at every save (quality
95 here): PNG is the better choice for figures with text and thin lines,
JPG for sending a large image by message.

The file is written when the node runs. If you delete it, run the node
again with *Run* (not from the cache) to write it back.
"""

import re
import shutil
from pathlib import Path
from typing import Any

from mycelia_sdk import Context, Figure

NODE = {
    "id": "mycelia.reports.save_figure",
    "name": "Save figure",
    "category": "Reports",
    "summary": {
        "does": "Saves a figure to a file, as PNG or JPG.",
        "when": "When you want a figure outside the program.",
        "gives": "The same figure, also saved as a file.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "figure": {
            "type": "Figure",
            "label": "Figure",
            "description": "The figure to save, from any node that draws one.",
        }
    },
    "outputs": {
        "figure": {
            "type": "Figure",
            "label": "Saved figure",
            "description": "The same figure, now also saved as a file.",
        }
    },
    "params": {
        "format": {
            "type": "choice",
            "default": "png",
            "choices": ["png", "jpg"],
            "label": "Format",
            "description": "PNG keeps every detail; JPG makes smaller files.",
        },
        "dpi": {
            "type": "int",
            "default": 300,
            "min": 30,
            "max": 1200,
            "label": "dpi",
            "description": (
                "Dots per inch of the picture: 300 for print, 100 or 150 "
                "for the screen."
            ),
        },
        "name": {
            "type": "str",
            "default": "",
            "label": "File name (empty: the figure's)",
            "description": "The file's name; empty: the figure's own.",
        },
        "folder": {
            "type": "path",
            "default": "exports",
            "label": "Folder",
            "description": "The folder to write in, inside the project.",
        },
    },
    "requires": ["pillow"],
    "example": "example",
}


def file_name(text: str) -> str:
    """A file name safe on every system."""
    cleaned = re.sub(r"[^\w.-]+", "_", text.strip(), flags=re.UNICODE).strip("._")
    return cleaned or "figure"


def convert(source: Figure, target: Path, fmt: str, dpi: int) -> tuple[int, int, bool]:
    """Write ``source`` to ``target``: (width, height, enlarged)."""
    from PIL import Image

    with Image.open(source.path) as opened:
        image: Image.Image = opened
        original = int(source.dpi or image.info.get("dpi", (dpi, dpi))[0] or dpi)
        enlarged = dpi > original
        if dpi != original:
            factor = dpi / original
            size = (
                max(1, round(image.width * factor)),
                max(1, round(image.height * factor)),
            )
            image = image.resize(size, Image.Resampling.LANCZOS)
        if fmt == "jpg":
            if image.mode in ("RGBA", "LA", "P"):
                flat = Image.new("RGB", image.size, (255, 255, 255))
                rgba = image.convert("RGBA")
                flat.paste(rgba, mask=rgba.split()[-1])
                image = flat
            image.save(target, "JPEG", quality=95, dpi=(dpi, dpi), optimize=True)
        else:
            image.save(target, "PNG", dpi=(dpi, dpi), optimize=True)
        return image.width, image.height, enlarged


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Write the file and hand the figure on."""
    figure: Figure = inputs["figure"]
    fmt, dpi = str(params["format"]), int(params["dpi"])
    stem = file_name(str(params["name"]) or figure.path.stem)
    work = ctx.workdir / f"{stem}.{fmt}"
    width, height, enlarged = convert(figure, work, fmt, dpi)
    if enlarged:
        ctx.warn(
            "figure.enlarged",
            f"drawn at {figure.dpi} dpi and enlarged to {dpi}: no detail is added; "
            "raise the dpi of the figure node instead",
        )
    folder = Path(str(params["folder"] or "exports"))
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy2(work, folder / work.name)
    ctx.log(f"saved {folder / work.name} ({width}x{height} px, {dpi} dpi)")
    ctx.headline(
        f"Saved as {work.name} in the folder {folder.name or folder}, "
        f"{width} by {height} pixels"
    )
    return {
        "figure": Figure(
            work,
            figure.title,
            figure.width_in,
            figure.height_in,
            dpi,
        )
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A small drawing, saved as JPG at half its resolution."""
    from matplotlib.figure import Figure as Drawing

    drawing = Drawing(figsize=(3, 2))
    drawing.add_subplot().plot([0, 1, 2], [0, 1, 0])
    path = ctx.workdir / "source.png"
    drawing.savefig(path, dpi=100)
    folder = ctx.workdir / "saved"
    return {"figure": Figure(path, "Example", 3.0, 2.0, 100)}, {
        "format": "jpg",
        "dpi": 50,
        "folder": str(folder),
    }
