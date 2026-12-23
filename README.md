<p align="center">
  <img src="src/trifola/gui/resources/trifola-logo.svg" width="88" alt="">
</p>

<h1 align="center">TRIFOLA</h1>

<p align="center">
  <b>The quiet electrical life of plants and fungi, read carefully.</b>
</p>

<p align="center">
  <a href="https://trifola.org/">Website</a> ·
  <a href="https://trifola.org/manual/">Manual</a> ·
  <a href="https://trifola.org/story.html">Story</a> ·
  <a href="https://trifola.org/roadmap.html">Roadmap</a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/licence-GPL--3.0--or--later-623E87" alt="Licence: GPL-3.0-or-later">
  <img src="https://img.shields.io/badge/python-3.12%2B-5C4D40" alt="Python 3.12 or later">
  <img src="https://img.shields.io/badge/macOS%20%C2%B7%20Linux-5C4D40" alt="macOS and Linux">
  <img src="https://img.shields.io/badge/status-pre--alpha-8A5500" alt="Status: pre-alpha">
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/window-patch-dark.png">
    <img src="docs/images/window-patch-light.png" width="860"
         alt="The TRIFOLA window: a patch of nodes, linked by typed pins, that reads a recording, checks it and writes a report.">
  </picture>
</p>

TRIFOLA is a free program for analysing electrophysiological recordings of
plants and fungi. It takes you from a single night to a campaign of months,
and every number it gives you can be traced back to where it came from.

*Trifola* is Piedmontese for truffle: a fungus that lives underground, bound
to the roots of trees, found with patience by those who know where to look.

**82 nodes · 16 ready-made patches · 20 guardrails · 70 published works**

## What you can do with it

- **Check your recordings.** Every session is checked when it comes in:
  gaps, sampling rate, saturated sensors. You get a review sheet, and you
  decide what counts.
- **Build an analysis from nodes.** Link nodes into a patch, like a modular
  synth for data. Pins have types, so things that should not connect, don't.
- **Look for structure.** Events and pulses, rhythms, responses to the
  environment, recurring motifs, states that come and go.
- **Share and be checked.** Send your recordings as an open package, or a
  whole result with everything needed to reproduce it.

## How it works

1. **Bring in your data.** Recordings from whatever equipment you use, as
   folders of CSV files: describe them once
   ([input structures](https://trifola.org/manual/using/input-structures.html)),
   and TRIFOLA reads them from then on.
2. **Review it.** An automatic check proposes; a person confirms or corrects.
3. **Patch it.** Start from a ready-made patch (a first look, rhythms,
   states, motifs) or build your own from the library's nodes.
4. **Run it.** Each result carries a receipt: node, version, parameters and
   the fingerprints of its inputs. Parts that have not changed are never
   computed twice.
5. **Report and share it.** Tables, figures and a report, ready to read;
   packages ready to send.

The same patches give the same results and the same receipts in the window
and from the terminal, with the `trifola` command.

**Guardrails.** Each of the 20 rules was written after a real mistake in a
real analysis: counts compared at different thresholds, gaps crossed in
silence, negative tests without a power check. Some only warn; others stop
the run until you give a reason in writing, and the reason stays in the
patch. [All the rules, in the manual](https://trifola.org/manual/reference/guardrails.html).

**The science underneath.** Every node says what it rests on, from
Shannon's information theory to the matrix profile and surrogate data, and
the references travel with every result you share.
[The bibliography](https://trifola.org/manual/reference/bibliography.html).

## Open, all the way down

- **Free software.** The program and its kit for writing nodes,
  `trifola-sdk`, are under the GPL, version 3 or later.
- **Packages anyone can open.** Recordings leave as an
  [open package](https://trifola.org/manual/using/sharing.html): plain
  tables in microvolts and UTC times, a Croissant 1.1 description and a
  SHA-256 checksum for every file. The licence, the place's detail and every
  name and note are your choice.
- **Results others can redo.** A
  [discovery package](https://trifola.org/manual/using/discovery.html) holds
  the claims of a run, positive or negative, with the data, the patch, the
  nodes' code and the results expected.
- **A shared catalogue of motifs.** Motif families found beyond chance are
  [catalogued](https://trifola.org/manual/using/catalogue.html) with their
  organism, method and provenance, and compared only when they were computed
  the same way.
- **Your own nodes.** A node is a Python file, run in the environment you
  choose: a virtual environment, conda, micromamba or pyenv.

## Try it

TRIFOLA runs on macOS (Apple Silicon) and Linux, with Python 3.12 or later.
Installers are on their way; for now it is installed from this repository
with [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/duckt14/trifola.git
cd trifola
uv sync --extra gui
uv run trifola-gui
```

`uv run trifola --help` lists the commands of the terminal. Step by step,
with a real recording to follow along:
[Installing](https://trifola.org/manual/start/installing.html) and
[A first session](https://trifola.org/manual/start/first-session.html).

## The manual

| Part | What is in it |
| --- | --- |
| [Start here](https://trifola.org/manual/start/installing.html) | Installing, a first session with a real recording, the ideas behind TRIFOLA |
| [Using TRIFOLA](https://trifola.org/manual/using/data.html) | Data, reviewing, patches, results, sharing, the catalogue, the terminal |
| [Writing nodes](https://trifola.org/manual/writing/first-node.html) | Your own node, from the first file to its checks |
| [Reference](https://trifola.org/manual/reference/) | Every node, template, pin type and guardrail, and the bibliography |
| [About](https://trifola.org/manual/about/licence.html) | Licence, how to cite, glossary, changes |

## Where it stands

TRIFOLA is **pre-alpha**: it works, and it is still growing.

| Stage | What | State |
| --- | --- | --- |
| 0 | Foundations: checks on macOS and Linux | done |
| 1 | Reading recordings: sessions, campaigns, import | done |
| 2 | The engine, without the window: `trifola run` | done |
| 3 | The first window: Project, Data, Results | done |
| 4 | The node editor and the base library | done |
| 5 | Reports, presets, exports | done |
| 6 | The reviewed library, the website and the manual | done |
| 7 | Installers for macOS and Linux | under way |

What comes next: [the roadmap](https://trifola.org/roadmap.html).

## Citing, reporting, contributing

- **Citing.** If TRIFOLA helps your work, cite it as
  [CITATION.cff](CITATION.cff) says (GitHub offers it under *Cite this
  repository*); see [How to cite](https://trifola.org/manual/about/citing.html).
- **Reporting a problem.** Open an
  [issue](https://github.com/duckt14/trifola/issues): what you did, what you
  expected, what happened, and the version (`uv run trifola info`).
- **Working on TRIFOLA.** The repository's layout, the checks and how the
  website and the manual are built: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).
  The decisions taken so far, with their reasons:
  [docs/DECISIONS.md](docs/DECISIONS.md).

## Licence

TRIFOLA is free software: you can redistribute it and/or modify it under the
terms of the [GNU General Public License](LICENSE) as published by the Free
Software Foundation, either version 3 of the License, or (at your option) any
later version. TRIFOLA is distributed in the hope that it will be useful, but
without any warranty; see the licence for the details.

| What | Licence |
| --- | --- |
| The program, the kit for nodes, the templates, the tests' code | GPL-3.0-or-later |
| The writing: documentation, manual, website, pictures of the window | CC-BY-4.0 |
| The recordings and results the tests use | CC-BY-4.0 |
| The Inter typeface carried by the interface | OFL-1.1 |

Each file says which applies, following the [REUSE](https://reuse.software)
specification: two SPDX lines at the top or, for files that cannot carry
them, [REUSE.toml](REUSE.toml); the full texts are in [LICENSES](LICENSES).

<p align="center"><sub>Made with AI by a human, for humans.</sub></p>
