# MYCELIA

Post-hoc analysis of plant and fungal electrophysiology.

MYCELIA reads sessions recorded by [USNEA](#relationship-with-usnea), and
folders of CSV files from other instruments described by an
[input structure](docs/INPUT_STRUCTURES.md); it checks them, analyses them with typed node patches and produces reproducible tables,
figures and reports — for a single session or for a campaign of months.

> **Status: pre-alpha.** Stages 0 to 3 and 4a–4b are done: reading and
> checking sessions, the engine, the interface, the node editor and the
> library that rebuilds the October analysis with its report. Stage 4c, the
> importers, is under way. See [the development plan](#development-plan).

## What it is for

- **Open sharing.** Recordings leave as an [open package](docs/SHARING.md)
  anyone can read without MYCELIA: microvolts, UTC times, plain tables, a
  Croissant 1.1 description and a SHA-256 for every file; the licence, the
  place's detail and every name and note are the sharer's choice.
- **A catalogue of motifs.** Families of motifs found beyond chance are
  [catalogued](docs/CATALOGUE.md) with their organism, method, prototype and
  provenance, compared only when computed the same way, and shared as open
  packages; later sightings say how far each one holds. The Motif
  catalogue section is where you decide what runs propose and look after
  your catalogues.
- **Discovery packages.** A run with its [claims](docs/DISCOVERY.md),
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
sdk/                  mycelia-sdk, the kit for writing nodes (separate package)
tests/                application tests, including the layer rules
docs/                 conventions, development set-up, decisions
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

## Licence

To be decided before the first public release. Until then, all rights reserved.
