# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reading and checking a node's ``NODE`` declaration (design, section 6).

The declaration is read from the source with :mod:`ast`, without importing
the file: the engine can list, check and fingerprint nodes whose packages are
not installed in its own environment, and a broken node cannot run code just
by being looked at.

A declaration is a literal dictionary. Everything in it is checked here once,
so the engine, the interface and the worker can trust its shape.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import Version

from mycelia_sdk._version import __version__
from mycelia_sdk.references import Citation, parse_references
from mycelia_sdk.types import PARAM_TYPES, is_known_type

_ID = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*){2,}$")
_VERSION = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")

REQUIRED_KEYS = ("id", "name", "category", "version", "sdk", "inputs", "outputs")
KNOWN_KEYS = frozenset(
    {
        *REQUIRED_KEYS,
        "params",
        "requires",
        "power_check",
        "example",
        "band",
        "guardrails",
        "summary",
        "references",
    }
)

SUMMARY_KEYS = ("does", "when", "gives")
"""The three plain lines of a node: what it does, when to use it, what you get."""


class DeclarationError(ValueError):
    """A ``NODE`` declaration that cannot be used, with every problem found."""

    def __init__(self, path: Path | None, problems: list[str]) -> None:
        where = f"{path}: " if path else ""
        super().__init__(where + "; ".join(problems))
        self.path = path
        self.problems = problems


@dataclass(frozen=True)
class Pin:
    """An input or an output of a node."""

    name: str
    type: str
    optional: bool = False
    multiple: bool = False
    roles: tuple[str, ...] = ()
    label: str = ""
    tolerant: bool = False
    """A multiple input that runs the node even when some of its sources
    failed: the node gets what arrived, and ``ctx.missing`` says what did
    not (the report's *What is missing*)."""
    description: str = ""
    """What this pin takes or gives, for a person, in a sentence or two;
    see :func:`pin_description` for the pins that share a text."""
    answers: dict[str, str] = field(default_factory=dict)
    """For a ``Verdict`` output: the answers it can give, each with what it
    means for a person ("excess": "A has more events than B, beyond
    chance"). Shown in the node's page."""


@dataclass(frozen=True)
class Param:
    """A parameter of a node.

    Attributes:
        name: The key used in patches and passed to ``run``.
        type: One of :data:`mycelia_sdk.types.PARAM_TYPES`.
        default: The value used when a patch gives none.
        required: Whether a patch must give a value (then there is no default).
        minimum: Lower bound, for numbers.
        maximum: Upper bound, for numbers.
        choices: Allowed values, for ``choice``.
        unit: Unit shown next to the value.
        label: What the interface shows.
        source: For ``path``: the node reads this file or folder, so its
            content enters the node's fingerprint.
        description: What the parameter decides, for a person, in a
            sentence or two: shown under its field and in the node's page.
        fills: For ``choice``: a preset. Choosing a value in the interface
            sets the other parameters it names (``{choice: {param: value}}``);
            they stay editable afterwards, and the node runs with the values
            the parameters hold.
    """

    name: str
    type: str
    default: Any = None
    required: bool = False
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[Any, ...] = ()
    unit: str = ""
    label: str = ""
    source: bool = False
    fills: dict[Any, dict[str, Any]] = field(default_factory=dict)
    description: str = ""


@dataclass(frozen=True)
class Declaration:
    """A node's declaration, checked."""

    id: str
    name: str
    category: str
    version: str
    sdk: str
    inputs: dict[str, Pin]
    outputs: dict[str, Pin]
    params: dict[str, Param] = field(default_factory=dict)
    requires: tuple[str, ...] = ()
    power_check: str | None = None
    example: str | None = None
    band: Any = None
    guardrails: tuple[str, ...] = ()
    doc: str = ""
    path: Path | None = None
    summary: dict[str, str] = field(default_factory=dict)
    """The three plain lines (:data:`SUMMARY_KEYS`); the docstring is the
    method, for whoever wants the science."""
    references: tuple[Citation, ...] = ()
    """The published works the node rests on (:mod:`mycelia_sdk.references`)."""

    @property
    def major(self) -> int:
        """The major part of the node's version."""
        return int(self.version.split(".")[0])

    def supports_sdk(self, version: str = __version__) -> bool:
        """Whether this node declares itself compatible with a kit version."""
        return Version(version) in SpecifierSet(self.sdk, prereleases=True)

    def resolve_params(self, given: dict[str, Any]) -> dict[str, Any]:
        """The full parameter set: given values checked, defaults filled in.

        Raises:
            ValueError: For an unknown parameter or a value out of type,
                bounds or choices.
        """
        unknown = sorted(set(given) - set(self.params))
        if unknown:
            raise ValueError(f"{self.id}: unknown parameters {unknown}")
        resolved: dict[str, Any] = {}
        for name, param in self.params.items():
            if name in given:
                resolved[name] = coerce(param, given[name], self.id)
            elif param.required:
                raise ValueError(f"{self.id}: parameter '{name}' needs a value")
            else:
                resolved[name] = param.default
        return resolved


def coerce(param: Param, value: Any, owner: str = "") -> Any:
    """Check a parameter value and return it in its canonical type."""
    where = f"{owner}: parameter '{param.name}'"
    if value is None:
        if param.required:
            raise ValueError(f"{where} needs a value")
        return None
    if param.type == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{where} must be true or false")
        return value
    if param.type in ("float", "int"):
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"{where} must be a number")
        if param.type == "int":
            if float(value) != int(value):
                raise ValueError(f"{where} must be a whole number")
            value = int(value)
        else:
            value = float(value)
        if param.minimum is not None and value < param.minimum:
            raise ValueError(f"{where} is below its minimum {param.minimum}")
        if param.maximum is not None and value > param.maximum:
            raise ValueError(f"{where} is above its maximum {param.maximum}")
        return value
    if param.type == "choice":
        if value not in param.choices:
            raise ValueError(f"{where} must be one of {list(param.choices)}")
        return value
    if param.type in ("session", "catalogue") and isinstance(value, dict):
        return value  # as the engine prepared it, ready to read
    if not isinstance(value, str):
        raise ValueError(f"{where} must be text")
    return value


# ------------------------------------------------------------------ parse --


def literal_declaration(source: str) -> tuple[dict[str, Any] | None, str]:
    """The literal ``NODE`` dictionary of a source file and its docstring."""
    tree = ast.parse(source)
    doc = ast.get_docstring(tree) or ""
    for statement in tree.body:
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(statement, ast.Assign):
            targets, value = statement.targets, statement.value
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            targets, value = [statement.target], statement.value
        if value is not None and any(
            isinstance(t, ast.Name) and t.id == "NODE" for t in targets
        ):
            try:
                found = ast.literal_eval(value)
            except ValueError:
                raise ValueError("NODE must be a literal dictionary") from None
            if not isinstance(found, dict):
                raise ValueError("NODE must be a dictionary")
            return found, doc
    return None, doc


def read_declaration(path: Path) -> Declaration:
    """Read and check the declaration of the node file at ``path``.

    Raises:
        DeclarationError: With every problem found, not just the first.
    """
    try:
        raw, doc = literal_declaration(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError) as problem:
        raise DeclarationError(path, [str(problem)]) from None
    if raw is None:
        raise DeclarationError(path, ["the file has no NODE declaration"])
    return parse_declaration(raw, doc, path)


def parse_declaration(
    raw: dict[str, Any], doc: str = "", path: Path | None = None
) -> Declaration:
    """Check a declaration dictionary and build a :class:`Declaration`."""
    problems: list[str] = []
    for key in REQUIRED_KEYS:
        if key not in raw:
            problems.append(f"'{key}' is required")
    unknown = sorted(set(raw) - KNOWN_KEYS)
    if unknown:
        problems.append(f"unknown keys {unknown}")
    if problems:
        raise DeclarationError(path, problems)

    if not isinstance(raw["id"], str) or not _ID.match(raw["id"]):
        problems.append("'id' must be dotted lower case, author.category.name")
    for key in ("name", "category"):
        if not isinstance(raw[key], str) or not raw[key].strip():
            problems.append(f"'{key}' must be non-empty text")
    if not isinstance(raw["version"], str) or not _VERSION.match(raw["version"]):
        problems.append("'version' must be major.minor.patch")
    try:
        SpecifierSet(str(raw["sdk"]))
    except InvalidSpecifier:
        problems.append(f"'sdk' is not a version range: {raw['sdk']!r}")

    inputs = _pins(raw.get("inputs"), "inputs", problems)
    outputs = _pins(raw.get("outputs"), "outputs", problems)
    params = _params(raw.get("params", {}), problems)
    requires = raw.get("requires", [])
    if not isinstance(requires, list) or not all(isinstance(r, str) for r in requires):
        problems.append("'requires' must be a list of package requirements")
        requires = []
    guards = raw.get("guardrails", [])
    if not isinstance(guards, list | tuple) or not all(
        isinstance(g, str) for g in guards
    ):
        problems.append("'guardrails' must be a list of guardrail identifiers")
    else:
        from mycelia_sdk.guardrails import RULES

        unknown_rules = sorted(set(guards) - set(RULES))
        if unknown_rules:
            problems.append(f"unknown guardrails {unknown_rules}")
    for key in ("power_check", "example"):
        value = raw.get(key)
        if value is not None and (not isinstance(value, str) or not _NAME.match(value)):
            problems.append(f"'{key}' must name a function of the file")
    summary = raw.get("summary", {})
    if not isinstance(summary, dict) or set(summary) - set(SUMMARY_KEYS):
        problems.append("'summary' must be a dictionary of " + ", ".join(SUMMARY_KEYS))
        summary = {}
    references = parse_references(raw.get("references"), problems)
    if any(p.type == "Verdict" for p in outputs.values()) and not raw.get(
        "power_check"
    ):
        problems.append("a node that produces a Verdict must declare a power_check")
    if problems:
        raise DeclarationError(path, problems)
    return Declaration(
        id=raw["id"],
        name=raw["name"],
        category=raw["category"],
        version=raw["version"],
        sdk=str(raw["sdk"]),
        inputs=inputs,
        outputs=outputs,
        params=params,
        requires=tuple(requires),
        power_check=raw.get("power_check"),
        example=raw.get("example"),
        band=raw.get("band"),
        guardrails=tuple(raw.get("guardrails", ())),
        doc=doc,
        path=path,
        summary={k: str(summary[k]) for k in SUMMARY_KEYS if k in summary},
        references=references,
    )


def _pins(raw: Any, what: str, problems: list[str]) -> dict[str, Pin]:
    if not isinstance(raw, dict):
        problems.append(f"'{what}' must be a dictionary")
        return {}
    pins: dict[str, Pin] = {}
    for name, spec in raw.items():
        where = f"{what}.{name}"
        if not isinstance(name, str) or not _NAME.match(name):
            problems.append(f"{where}: pin names are lower case with underscores")
            continue
        if not isinstance(spec, dict) or "type" not in spec:
            problems.append(f"{where}: a pin needs a 'type'")
            continue
        extra = sorted(set(spec) - {*_PIN_KEYS})
        if extra:
            problems.append(f"{where}: unknown keys {extra}")
        if spec.get("tolerant") and not (what == "inputs" and spec.get("multiple")):
            problems.append(f"{where}: only a multiple input can be tolerant")
        if not is_known_type(str(spec["type"])):
            problems.append(f"{where}: unknown type {spec['type']!r}")
        pins[name] = Pin(
            name=name,
            type=str(spec["type"]),
            optional=bool(spec.get("optional", False)),
            multiple=bool(spec.get("multiple", False)),
            roles=tuple(spec.get("roles", ())),
            label=str(spec.get("label", "")),
            tolerant=bool(spec.get("tolerant", False)),
            description=str(spec.get("description", "")),
            answers={str(k): str(v) for k, v in dict(spec.get("answers", {})).items()},
        )
    return pins


_PIN_KEYS = frozenset(
    {
        "type",
        "optional",
        "multiple",
        "roles",
        "label",
        "tolerant",
        "description",
        "answers",
    }
)

SHARED_PINS: dict[tuple[str, str, str], str] = {
    ("output", "ReportSection", "section"): (
        "What this node adds to a report: its findings in words, with their "
        "numbers and figures. Link it to a Report node."
    ),
    ("input", "Recording", "recording"): (
        "The channel to work on, as a recording: its samples over time, its "
        "role and its gaps."
    ),
    ("input", "RecordingSet", "recordings"): (
        "The channels to work on, together: each one is handled, and the "
        "result covers them all."
    ),
    ("input", "Table", "environment"): (
        "Readings of the surroundings over time, as Load environment gives "
        "them (temperature, humidity, pressure, light)."
    ),
    ("output", "Figure", "figure"): (
        "The figure, to look at in the preview, save with Save figure or "
        "place in a report."
    ),
}
"""Texts of the pins that many nodes have alike, used when a pin says none."""


def pin_description(pin: Pin, output: bool) -> str:
    """What a pin takes or gives: its own text, else the text it shares."""
    direction = "output" if output else "input"
    return pin.description or SHARED_PINS.get((direction, pin.type, pin.name), "")


_PARAM_KEYS = frozenset(
    {
        "type",
        "default",
        "required",
        "min",
        "max",
        "choices",
        "unit",
        "label",
        "source",
        "fills",
        "description",
    }
)


def _params(raw: Any, problems: list[str]) -> dict[str, Param]:
    if not isinstance(raw, dict):
        problems.append("'params' must be a dictionary")
        return {}
    params: dict[str, Param] = {}
    for name, spec in raw.items():
        where = f"params.{name}"
        if not isinstance(name, str) or not _NAME.match(name):
            problems.append(f"{where}: parameter names are lower case with underscores")
            continue
        if not isinstance(spec, dict) or spec.get("type") not in PARAM_TYPES:
            problems.append(f"{where}: 'type' must be one of {sorted(PARAM_TYPES)}")
            continue
        extra = sorted(set(spec) - _PARAM_KEYS)
        if extra:
            problems.append(f"{where}: unknown keys {extra}")
        required = bool(spec.get("required", False))
        if not required and "default" not in spec:
            problems.append(f"{where}: needs a 'default' or 'required': True")
        if spec["type"] == "choice" and not spec.get("choices"):
            problems.append(f"{where}: a choice needs 'choices'")
        if spec.get("source") and spec["type"] != "path":
            problems.append(f"{where}: only a path can be a 'source'")
        fills = spec.get("fills") or {}
        if fills and spec["type"] != "choice":
            problems.append(f"{where}: only a choice can 'fill' other parameters")
        if not isinstance(fills, dict) or not all(
            isinstance(v, dict) for v in fills.values()
        ):
            problems.append(f"{where}: 'fills' maps a choice to {{parameter: value}}")
            fills = {}
        for choice in fills:
            if choice not in spec.get("choices", ()):
                problems.append(f"{where}: 'fills' names {choice!r}, not a choice")
        param = Param(
            name=name,
            type=spec["type"],
            default=spec.get("default"),
            required=required,
            minimum=spec.get("min"),
            maximum=spec.get("max"),
            choices=tuple(spec.get("choices", ())),
            unit=str(spec.get("unit", "")),
            label=str(spec.get("label", "")),
            source=bool(spec.get("source", False)),
            fills={k: dict(v) for k, v in fills.items()},
            description=str(spec.get("description", "")),
        )
        if "default" in spec:
            try:
                coerce(param, spec["default"])
            except ValueError as problem:
                problems.append(f"{where}: default {problem}")
        params[name] = param
    for name, param in params.items():
        for choice, values in param.fills.items():
            for other, value in values.items():
                target = params.get(other)
                if target is None or other == name:
                    problems.append(
                        f"params.{name}: the preset {choice!r} fills '{other}', "
                        "not another parameter of the node"
                    )
                    continue
                try:
                    coerce(target, value)
                except ValueError as problem:
                    problems.append(
                        f"params.{name}: the preset {choice!r} gives {other} {problem}"
                    )
    return params
