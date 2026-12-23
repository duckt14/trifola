# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""A node's reference page, and the file a new node starts from.

The reference is generated from the ``NODE`` declaration and the node's
docstring only (design, section 16): it cannot fall behind the code, because
it *is* the code, read differently.
"""

from __future__ import annotations

import re

from trifola_sdk.declaration import Declaration, Param, Pin

_ID_PART = re.compile(r"[^a-z0-9_]+")


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _pin_rows(pins: dict[str, Pin]) -> list[str]:
    rows = ["| Pin | Type | Notes |", "| --- | --- | --- |"]
    for name, pin in pins.items():
        notes = [pin.label] if pin.label else []
        if pin.optional:
            notes.append("optional")
        if pin.multiple:
            notes.append("takes several links")
        if pin.roles:
            notes.append("roles: " + ", ".join(pin.roles))
        rows.append(f"| `{name}` | {pin.type} | {_cell('; '.join(notes))} |")
    return rows


def _param_value(param: Param) -> str:
    if param.required:
        return "required"
    return f"`{param.default!r}`" if param.default is not None else "none"


def _param_rows(params: dict[str, Param]) -> list[str]:
    rows = [
        "| Parameter | Type | Default | Range | Notes |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name, param in params.items():
        bounds = ""
        if param.minimum is not None or param.maximum is not None:
            low = "" if param.minimum is None else f"{param.minimum:g}"
            high = "" if param.maximum is None else f"{param.maximum:g}"
            bounds = f"{low} … {high}"
        if param.choices:
            bounds = ", ".join(f"`{c}`" for c in param.choices)
        notes = [param.label] if param.label else []
        if param.unit:
            notes.append(f"in {param.unit}")
        if param.source:
            notes.append("its content enters the fingerprint")
        rows.append(
            f"| `{name}` | {param.type} | {_param_value(param)} | {_cell(bounds)} | "
            f"{_cell('; '.join(notes))} |"
        )
    return rows


def node_reference(declaration: Declaration) -> str:
    """The reference page of a node, in Markdown."""
    d = declaration
    lines = [f"# {d.name}", "", f"`{d.id}` · version {d.version} · {d.category}", ""]
    if d.doc.strip():
        lines += [d.doc.strip(), ""]
    lines += ["## Inputs", ""]
    lines += _pin_rows(d.inputs) if d.inputs else ["None: this node starts a patch."]
    lines += ["", "## Outputs", ""]
    lines += _pin_rows(d.outputs) if d.outputs else ["None."]
    if d.params:
        lines += ["", "## Parameters", "", *_param_rows(d.params)]
    facts = []
    if d.band is not None:
        facts.append(f"Declared band: `{d.band}`.")
    facts.append(
        "Power check: " + (f"`{d.power_check}`." if d.power_check else "not declared.")
    )
    facts.append("Example: " + (f"`{d.example}`." if d.example else "not declared."))
    if d.requires:
        facts.append("Needs: " + ", ".join(f"`{r}`" for r in d.requires) + ".")
    facts.append(f"Kit: `{d.sdk}`.")
    lines += ["", "## Checks and needs", ""] + [f"- {f}" for f in facts]
    if d.path is not None:
        lines += ["", f"File: `{d.path}`"]
    return "\n".join(lines) + "\n"


def module_name(name: str) -> str:
    """A file name for a node called ``name``: ``Pulse rate`` → ``pulse_rate``."""
    cleaned = _ID_PART.sub("_", name.strip().lower()).strip("_")
    if not cleaned or not cleaned[0].isalpha():
        cleaned = "node_" + cleaned
    return cleaned


def new_node_source(name: str, category: str, owner: str = "project") -> str:
    """The source of a new node: a working example to change, with every key.

    Args:
        name: What people call the node.
        category: Where the Library lists it.
        owner: The middle part of its identifier (``project.<owner>.<name>``
            would be too long; it becomes ``<owner>.nodes.<module>``).
    """
    module = module_name(name)
    owner_part = module_name(owner)
    return f'''"""{name}: one line saying what it computes.

Say here, for the people who will use it, what the node does, what it
assumes about its input, and how to read its output. This text becomes the
node's page in the Library.
"""

from trifola_sdk import Scalar

NODE = {{
    "id": "{owner_part}.nodes.{module}",
    "name": "{name}",
    "category": "{category}",
    "version": "0.1.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {{
        "value": {{"type": "Scalar", "label": "A number"}},
    }},
    "outputs": {{
        "result": {{"type": "Scalar"}},
    }},
    "params": {{
        "factor": {{"type": "float", "default": 2.0, "min": 0.0, "label": "Factor"}},
    }},
    "example": "example",
}}


def run(inputs, params, ctx):
    """Compute the outputs from the inputs and the parameters."""
    value = inputs["value"]
    ctx.progress(0.5, "multiplying")
    return {{"result": Scalar(value.value * params["factor"], value.unit)}}


def example(ctx):
    """Inputs and parameters on which the node can be tried."""
    return {{"value": Scalar(3.0, "uV")}}, {{"factor": 2.0}}
'''
