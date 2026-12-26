# Conventions

These rules apply to every file in the repository. Where a tool can enforce a
rule, it does: see the last section.

## Language

- **British English everywhere in the repository**: identifiers, comments,
  docstrings, interface text, log messages, documentation, commit messages.
  *colour*, *behaviour*, *analyse*, *organisation*, *licence* (noun).
- The data formats written by USNEA keep their Italian names (`sessione.json`,
  `valore_uV`, `qualita`, …). They are USNEA's contract; TRIFOLA reads them as
  they are and does not rename them in the reader. Names on TRIFOLA's side of
  the boundary are English.

## Python

- **Python 3.12 or later.** Use what 3.12 offers: `type` statements where they
  help, `StrEnum`, `X | Y` unions, `Self`, generics without `TypeVar` boilerplate.
- **Type annotations on every function**, checked by mypy in strict mode.
- `from __future__ import annotations` at the top of every module.
- Prefer `pathlib.Path` to `os.path`; prefer frozen dataclasses for values.
- No global mutable state. The only process-wide object is the Qt application.

## Messages to the person running a node

- A problem with the data or the settings is raised as
  `trifola_sdk.Problem(what, why=..., fix=...)`: three plain sentences, no
  jargon a hobbyist would not know, the names of the controls as the
  interface shows them (*Longest lag fitted*, *Select recordings*). *What*
  says what happened, with the numbers that matter; *why* says why it stops
  the node; *fix* says what to do, as concretely as possible.
- Any other exception is a fault of the node and is shown as such.
- Every node says its result in one sentence with `ctx.headline(...)`: what
  a person most wants to know, about every channel, in plain words (a
  verdict said in full: "The pulses of specimen last differently from those
  of electrodes", not "different"), never a copy of a line of the log, at
  most 140 characters. `trifola_sdk.wording` gives the plurals, durations,
  shares of channels ("2 of 4 channels", "the channel") and the plain names
  of the readings.

## Nodes and parameters

- Every node has a `summary` of three sentences: `does` (what it does),
  `when` (when to use it), `gives` (what you get), each at most 130
  characters, plain words; the science stays in the docstring, the node's
  *Method*.
- Every parameter has a `description` (at most 200 characters): what it
  decides, and the effect of raising or lowering it when that is not plain.
- Every `Verdict` output has `answers`: each answer it can give, written as
  the outcome is (a count as `k`, "k of n channels"), with what it means.
- A node cites, in `references`, every published work it rests on, and only
  those: each with its role (`method`, `adapted`, `background`) and a note
  saying what the node owes it. The works are described once, in
  `src/trifola/library/references.json` (CSL-JSON, sorted by key, keys as
  first author and year: `hampel1974`), each with its DOI, or its URL or
  ISBN, checked against the publisher's record before it is added. Titles
  are in sentence case. A node that rests on no published work leaves the
  field out.

## Pins

- Every pin has a `description`: what it takes or gives, in a sentence or
  two (at most 200 characters), ending with a full stop. Inputs say where
  their value usually comes from ("The pulses of the specimen, from Short
  pulses."); outputs say what their rows or values hold and, when it helps,
  which node uses them next. The pins in `SHARED_PINS` may leave it out.
- The interface names types as people read them (`type_title`: "Recording
  set", "Allan curve", "Number"); the names in the code appear only where a
  person writing nodes needs them.
- A refused link says what each pin carries and, when one of the two nodes
  has a pin that fits, which one to link instead.

## Docstrings and comments

- Docstrings in **Google style**: a one-line summary, a blank line, then
  `Args:`, `Returns:`, `Raises:` where they apply.
- Every module starts with a docstring that says what it is for and, for a
  package, what it may and may not import.
- Comments explain **why**, not what. A non-obvious choice — a correction, a
  guardrail, a rejected alternative — gets a comment that names the problem it
  solves, as the October 2026 scripts did. Those comments are how the method
  survives the people who wrote it.

## Layers

| Package | May import | Must never import |
| --- | --- | --- |
| `trifola.core` | standard library, NumPy, pandas, PyArrow, pydantic | anything else in TRIFOLA, Qt |
| `trifola.engine` | `trifola.core` | `library`, `cli`, `gui`, Qt |
| `trifola.library` | `trifola_sdk`, SciPy, matplotlib | `core`, `engine`, `cli`, `gui`, Qt |
| `trifola.cli` | `core`, `engine` | `gui`, Qt |
| `trifola.gui` | everything above, PySide6, pyqtgraph | — |
| `trifola_sdk` | standard library, NumPy, PyArrow | anything in `trifola`, Qt |

`tests/test_architecture.py` enforces the table. A new subpackage must be
added to it, or the test fails.

## Versions and revisions

- **Application and SDK**: `major.minor.patch`, with `.devN` suffixes before a
  release. The version lives in one place per distribution, `_version.py`.
- **File formats**: `major.minor`, defined in `trifola.core.revisions`. A minor
  increase only adds; a major increase changes a meaning or removes something
  and needs a new reader or, for TRIFOLA's own files, a migration with its test.
- **Nodes**: `major.minor.patch`, declared in each node's `NODE` dictionary.

## Commits

- One change per commit, with a summary line of at most 72 characters in the
  imperative mood (*Add the revision rule*, not *Added*), a blank line, then
  the why.
- The checks pass before every commit: `scripts/check.sh`.

## Licence headers

Every file that can carry a comment starts with two lines (after a `#!`
line, if any):

<!-- REUSE-IgnoreStart -->
```
# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later
```
<!-- REUSE-IgnoreEnd -->

Files that cannot (JSON, Markdown, data, fonts) are covered by `REUSE.toml`;
a new kind of file is added there. `uvx --from "reuse[charset-normalizer]" reuse lint` checks the whole
repository against the REUSE specification; `scripts/check.sh` and the
continuous integration run it.

## What the tools enforce

| Rule | Tool |
| --- | --- |
| Formatting, import order, naming, docstring presence and style, modern syntax | ruff |
| Type annotations and their consistency | mypy, strict |
| Layer boundaries | `tests/test_architecture.py` |
| Licence headers on every source file; REUSE compliance | `tests/test_licence.py`, `reuse lint` |
| Behaviour | pytest, Hypothesis |
| Both platforms | GitHub Actions on macOS Apple Silicon and Linux |
