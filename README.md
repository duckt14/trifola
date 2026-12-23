# MYCELIA

Post-hoc analysis of plant and fungal electrophysiology.

MYCELIA reads sessions recorded by [USNEA](#relationship-with-usnea), and
folders of CSV files from other instruments described by an
[input structure](https://duckt14.github.io/mycelia/manual/using/input-structures.html); it checks them, analyses them with typed node patches and produces reproducible tables,
figures and reports — for a single session or for a campaign of months.

> **Status: pre-alpha.** Stages 0 to 6 are done: reading and checking
> sessions, the engine, the interface, the node editor, the reports and the
> reviewed library, with the website and the manual. Stage 7, the installers,
> is next. See [the development plan](#development-plan).

**Website:** <https://duckt14.github.io/mycelia/> ·
**Manual:** <https://duckt14.github.io/mycelia/manual/>

## What it is for

- **Open sharing.** Recordings leave as an [open package](https://duckt14.github.io/mycelia/manual/using/sharing.html)
  anyone can read without MYCELIA: microvolts, UTC times, plain tables, a
  Croissant 1.1 description and a SHA-256 for every file; the licence, the
  place's detail and every name and note are the sharer's choice.
- **A catalogue of motifs.** Families of motifs found beyond chance are
  [catalogued](https://duckt14.github.io/mycelia/manual/using/catalogue.html) with their organism, method, prototype and
  provenance, compared only when computed the same way, and shared as open
  packages; later sightings say how far each one holds. The Motif
  catalogue section is where you decide what runs propose and look after
  your catalogues.
- **Discovery packages.** A run with its [claims](https://duckt14.github.io/mycelia/manual/using/discovery.html),
  positive or negative, and everything needed to check them: the data, the
  patch, the nodes' code, the environment and the results expected.
  Whoever receives one checks it and does it again, from Results or the
  command line; the receipt of a reproduction goes back to the catalogue.
- **Import and review.** An automatic check of every session proposes a review
  sheet; a person confirms or corrects it before results count as reviewed.
- **Node patches.** Analyses are graphs of nodes with typed pins. Pins of
  different types cannot be linked, and methodological guardrails stop known
  mistakes — counts compared at different thresholds, negative tests without a
  power check, rhythms judged against white noise — before they produce a number.
- **Reproducibility.** Every result carries a receipt: node, version, parameters,
  input fingerprints. Unchanged parts of a patch are never recomputed.
- **Your own nodes.** A node is a Python file. It runs in the Python environment
  you choose: conda, micromamba, pyenv or a virtual environment.

## Platforms

macOS on Apple Silicon and Linux, Python 3.12 or later.

## Relationship with USNEA

USNEA acquires the data, monitors it live and drives sound through OSC.
MYCELIA analyses it afterwards. MYCELIA reads USNEA sessions as they are,
following the *USNEA session format, revision 1.0*, and never writes into them.

## Repository layout

```
src/mycelia/          the application
  core/               data model, USNEA reader, CSV importer, format revisions
  engine/             graph, fingerprints, cache, worker processes
  library/            standard nodes, bundled patches and input structures
  cli/                the `mycelia` command
  gui/                the graphical interface (PySide6)
  manual/             what the manual takes from the program
sdk/                  mycelia-sdk, the kit for writing nodes (separate package)
tests/                application tests, including the layer rules
docs/                 conventions, development set-up, decisions
manual/               the manual (Quarto)
```

## Development plan

| Stage | Content | Exit criterion |
| --- | --- | --- |
| **0** | **Foundations** | **checks green on macOS Apple Silicon and Linux** |
| 1 | USNEA reader, sessions and campaigns, import | every case of the format covered by a test |
| 2 | Engine without interface, `mycelia run` | the October analysis rebuilt as a patch, identical numbers |
| 3 | First interface: Project, Data, Results | import, review and view a session without a terminal |
| 4 | Node editor and base library | every node with its power check |
| 5 | Reports, presets, exports | the October report rebuilt from the interface |
| 6 | Station library, reviewed script by script | every node reviewed, with power and null checks |
| 7 | Distribution | clean install on a Mac and a Linux machine never used before |

## Getting started

See [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). In short, with
[uv](https://docs.astral.sh/uv/):

```
uv sync --all-extras
scripts/check.sh
uv run mycelia info
uv run mycelia-gui
```

## The website and the manual

The website is in [`site/`](site/) (three pages: the landing page, the story
and the roadmap); the manual is in [`manual/`](manual/), built with
[Quarto](https://quarto.org). Both are published together on GitHub Pages at
<https://duckt14.github.io/mycelia/>, by the *Pages* workflow, at every push
to `main`. How to build them: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#the-manual).

## Licence

MYCELIA is free software: you can redistribute it and/or modify it under the
terms of the [GNU General Public License](LICENSE) as published by the Free
Software Foundation, either version 3 of the License, or (at your option) any
later version. The same holds for the kit for writing nodes, `mycelia-sdk`.
MYCELIA is distributed in the hope that it will be useful, but without any
warranty; see the licence for the details.

| What | Licence |
| --- | --- |
| The program, the kit for nodes, the templates, the tests' code | GPL-3.0-or-later |
| The writing: documentation, manual, these notes | CC-BY-4.0 |
| The recordings and results the tests use | CC-BY-4.0 |
| The Inter typeface carried by the interface | OFL-1.1 |

Each file says which applies, following the [REUSE](https://reuse.software)
specification: two SPDX lines at the top, or, for files that cannot carry
them, [REUSE.toml](REUSE.toml); the full texts are in [LICENSES](LICENSES).
To cite MYCELIA, see [CITATION.cff](CITATION.cff).
