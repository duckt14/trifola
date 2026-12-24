# Development set-up

Two ways to work on TRIFOLA. Both end in the same place; the first is the one
the continuous integration uses and the one that guarantees identical
versions of every dependency.

## Repository layout

```
src/trifola/          the application
  core/               data model, readers, CSV importer, format revisions
  engine/             graph, fingerprints, cache, worker processes
  library/            standard nodes, bundled patches and input structures
  cli/                the `trifola` command
  gui/                the graphical interface (PySide6)
  manual/             what the manual takes from the program, and publishing
sdk/                  trifola-sdk, the kit for writing nodes (separate package)
tests/                application tests, including the layer rules
docs/                 conventions, development set-up, decisions, pictures
manual/               the manual (Quarto)
site/                 the website: landing page, story, roadmap
```

## 1. With uv (recommended)

[uv](https://docs.astral.sh/uv/) reads `uv.lock`, which pins every dependency
for macOS on Apple Silicon and for Linux in a single file.

Install uv once:

```
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Then, from the repository root:

```
uv sync --all-extras        # creates .venv with Python 3.12+, installs both packages
scripts/check.sh            # every check the CI runs
uv run trifola info         # versions, formats, environment
uv run trifola-gui          # the interface
```

`uv sync` installs the application and `trifola-sdk` in editable mode: a change
to the source is live at the next run, without reinstalling.

## 2. With conda or micromamba

```
conda create -n trifola python=3.12
conda activate trifola
pip install -e sdk -e ".[gui,gui-test,dev]"
```

The checks are the same commands without `uv run`:

```
ruff check . && ruff format --check . && mypy && pytest --cov
```

This route resolves dependencies afresh, so versions may differ from the lock
file. If something works with conda and fails in CI, compare with
`uv sync --all-extras` first.

## Without the interface

The engine and the command line run without Qt, for servers and headless
machines:

```
uv sync --extra dev
uv run pytest               # the interface smoke test is skipped
uv run trifola info
```

Type checking (`mypy`) needs every extra, because it reads the interface code
too: run it after `uv sync --all-extras`. The `gui-test` extra carries
`pytest-qt` together with PySide6, because `pytest-qt` without a Qt binding
stops the whole test session.

## Adding or updating a dependency

1. Add it to `pyproject.toml` (or `sdk/pyproject.toml`) with a lower bound only.
2. Run `uv lock` and commit the new `uv.lock` together with the change.
3. Check that it belongs to the right layer (see `docs/CONVENTIONS.md`):
   a scientific package for nodes goes to the application, never to the SDK
   unless every node needs it.

## Running a single test

```
uv run pytest tests/test_revisions.py -k parse
```

## Checking a session

```
uv run trifola import path/to/sessione_2026-11-23_11-45-56
uv run trifola import path/to/sessione_2026-11-23_11-45-56 --project ~/TRIFOLA/Monstera
```

The first command only reads and checks: it writes nothing. The second links
the session to a project (created if the folder is empty or absent), caches
its samples and proposes a review sheet and a campaign for each recording.
`--all-notices` also lists the informational notices.

A folder of CSV files written by another instrument is read with an input
structure ([INPUT_STRUCTURES.md](INPUT_STRUCTURES.md)):

```
uv run trifola structure list
uv run trifola import path/to/folder --structure october_2026_recorder --project ~/TRIFOLA/ottobre --name october
```

## Patch templates

The templates in `src/trifola/library/patches/` are written by
`tests/support/templates.py`: each answers one question, its steps in comment
frames whose text says what the nodes do and why, and `view["template"]` is
its card in the gallery (title, theme, question, what it needs and gives,
the roles it starts from, and the parameters the gallery fills in, in
`slots`). After changing the builder:

```
cd tests && uv run python -m support.templates
```

`tests/test_templates.py` checks that the files match, that every link fits,
and that each template runs: on the October session, on the station's
reference day (propagation, four electrodes on one clock), on two
made-up station weeks with a daily rhythm and the environment, on three
made-up days a sample a second with trains of pulses, or on the two weeks
as two sessions of one campaign (`support/station.py`).

## Running a patch

```
uv run trifola run noise_and_instrument --project ~/TRIFOLA/ottobre --set load.session=october
```

`noise_and_instrument` is one of the bundled templates (the gallery in the
Patch section shows them all); a patch file can be given instead, such as
`tests/support/patches/full_analysis.json`, the whole October analysis on
library nodes, kept with the tests. Paths in parameters are relative to the project. Results already
computed are reused from `cache/`; reports are copied into `results/`, and a
record of the run goes into `logs/`. Ctrl-C stops the running nodes cleanly.

```
uv run trifola node check path/to/node.py
uv run trifola env list
uv run trifola env check /path/to/python
```

The October regression tests (`tests/test_library_*.py`,
`tests/test_full_analysis.py`, `tests/test_tables.py`) import the October
recordings with the bundled input structure and compare every number with
the October scripts, kept verbatim in `tests/regression/october/scripts/`.
They need `tests/regression/october/recordings.tar.xz`; without it, they are
skipped.

## Testing a case of the USNEA format

Each case of the format document is listed in `tests/test_format_coverage.py`.
A new case needs an entry there and a test marked `@covers("<case>")`, usually
built with `tests/support/usnea.py`: a session consistent by default, broken
on purpose in one place.

## Using the interface

`uv run trifola-gui` opens the window. A first look, with the session the
tests use:

1. *Project → New project…*, choose an empty folder.
2. *Import session…* (Ctrl+I), choose a USNEA session folder, for example
   `tests/fixtures/sessions/sessione_2026-11-23_11-45-56` (copy it elsewhere
   first if you want to try moving it later).
3. In *Data*, the recording opens by itself: the signal, the environment and
   the diary on one time axis; the checks, notices, diary and segments under
   it; the review sheet on the right.
4. Look at each field marked *To look at* (or correct it), then *Confirm
   sheet* (Ctrl+Return). Drag the orange line to change the initial hours;
   *Add window* (Ctrl+E) adds an excluded window to drag.
5. *Results* lists the reports of `trifola run` (see above), and of the
   runs started in *Patch*.

To try the editor on the October analysis:

1. Extract the October recordings into a folder of their own:
   `mkdir -p ~/TRIFOLA/october-data && tar -xf tests/regression/october/recordings.tar.xz -C ~/TRIFOLA/october-data`
2. In a project, *Data → Import CSV files…* (Ctrl+Shift+I), choose
   `~/TRIFOLA/october-data`: the bundled structure *October 2026 recorder*
   is offered; write `october` as the session's name and *Import*.
3. In *Data*, look at and confirm each review sheet.
4. *Patch → From a template…*: choose a card (for example *Noise and the
   instrument*), then the session `october`; the patch opens filled in.
5. *Run* (Ctrl+R). Select a node to see its output under the canvas and its
   receipt in the inspector; the report goes to *Results*.

F1 lists every shortcut. The theme, the patch editor (shape of the links,
magnetic or free grid) and the default Python environment are in *Settings*;
they are saved, with the layout of the panels, in `~/Library/Application Support/TRIFOLA/settings.json`
on macOS and `~/.config/trifola/settings.json` on Linux (the variable
`TRIFOLA_SETTINGS` names another file; the tests use it to never touch yours).

## Translating the interface

The interface is written in British English and every text goes through Qt's
translation system; `src/trifola/gui/translations/README.md` says how to add a
language.

## The interface on Linux without a display

The tests use Qt's offscreen platform automatically. To open the window on a
headless machine for a quick look, set `QT_QPA_PLATFORM=offscreen` yourself.

## The manual

The manual is in `manual/`, written in Quarto (`.qmd` pages, Markdown with a
few additions). To build it you need [Quarto](https://quarto.org/docs/get-started/),
version 1.11 or later, besides TRIFOLA installed as above.

```
quarto preview manual      # a live preview in the browser while you write
quarto render manual       # the finished site, in manual/_site/
```

Before every render Quarto runs `uv run python -m trifola.manual`, which
writes what the manual takes from the program: `manual/_variables.yml` (the
version and the size of the library, quoted in the text as
`{{< var library.nodes >}}`) and `manual/theme/assets/` (the Inter typeface
and the logo, copied from the interface) and `manual/reference/`, the whole
Reference: a page per category of nodes, the patch templates, the pin types,
the guardrails, the command line and the bibliography, written from the
declarations, the rules, the parser and `references.json`
(`src/trifola/manual/reference.py`). None of these files is kept in git;
never type a number of nodes, templates, guardrails or works by hand, and
never edit a page of the Reference: change the program, and the page follows.

The recording of *Your first session* is named in `manual/example.json`: an
archive or a folder, the name of the folder readers get, and the input
structure that reads it (`null` for a USNEA session). Before each render it
is offered for download (`manual/example/`) and imported into a scratch
project, and what the import gives (the session, each recording's name,
role and hours) becomes `{{< var example.… >}}` in the text, with
`start/_metadata.yml` choosing the steps for CSV files or for a USNEA
session. The import is done again only when the recording, the descriptor or
TRIFOLA's version change. To use another recording, change the descriptor:
the page follows.

When the window is installed, the generator also pictures it going through
that first session (`python -m trifola.gui.screenshots`, offscreen, in a
scratch project with scratch settings) into `manual/images/window/`, again
only when the recording or the window's code change. Without PySide6 the
manual is built without pictures, and says so; the Manual workflow sets
`TRIFOLA_MANUAL_PICTURES=required`, so that a picture that cannot be made
stops it. The changelog page is taken from `CHANGELOG.md` at each render.
Every argument of the command line needs its `help`, or a test fails.

A new page must also be added to the sidebar in `manual/_quarto.yml`: a test
fails if a page is unreachable or the sidebar links a page that is missing.
`scripts/check.sh` renders the manual when Quarto is installed, and the
Manual workflow renders it on every change.

## The website

The website is three hand-written pages in `site/` (`index.html`, the landing
page; `story.html`; `roadmap.html`), each one file with its own styles and
script, plus `site/fonts.css`. Open them straight in a browser to see them;
the links to the manual (`manual/…`) work once the two are put together:

```
quarto render manual
uv run python -m trifola.manual.publish _pages
python -m http.server --directory _pages 8000   # then open http://localhost:8000
```

`trifola.manual.publish` copies the pages, the Inter typeface and the logo
(from the interface) and the rendered manual, under `manual/`, into the
folder it is given. The landing page shows four numbers (nodes, templates,
guardrails, works) written in its HTML: when the program changes them,
`publish` refuses, says the numbers to write, and so does a test.

The *Pages* workflow (`.github/workflows/pages.yml`) does the same at every
push to `main` and publishes the result on GitHub Pages, at
<https://trifola.org/>. It needs, once, in the repository's *Settings →
Pages*: *Source: GitHub Actions*, and *Custom domain: trifola.org*. The
domain's DNS points to GitHub Pages (four `A` records for `trifola.org`,
185.199.108.153 to 185.199.111.153, and a `CNAME` record for `www` to
`duckt14.github.io`), and the domain is verified in the account's *Settings →
Pages*. `publish` also writes a `CNAME` file with the domain
(`trifola.manual.publish.DOMAIN`).

## The logo

`src/trifola/gui/resources/trifola-logo.svg` is the only drawing of the logo:
the program (`theme.logo()`), the manual (which writes a dark copy,
`generate.dark_logo`), the website's favicon and the README all read it. It
is filled with the light theme's accent, `#623E87`, which they replace with
the accent of the theme they show; if that accent changes, change the file,
`theme.LOGO_FILL` and `generate.LOGO_FILL` together (`tests/test_gui_logo.py`
holds them to it). The marks in the website's bar and footer are the same
path, filled with `var(--accent)`. `trifola-logo-line.svg` is the light
variant, in one line.

## The pictures in the README

`docs/images/window-patch-light.png` and `window-patch-dark.png` are the
window's Patch section in the two themes, taken from the manual's first
session. To take them again (after a change to the window or the palette):

```
mkdir -p /tmp/trifola-example
tar -xJf tests/regression/october/recordings.tar.xz -C /tmp/trifola-example
for theme in light dark; do
  uv run python -m trifola.gui.screenshots "/tmp/shots-$theme" \
    --example /tmp/trifola-example --session trifola-example \
    --structure october_2026_recorder --theme "$theme"
  cp "/tmp/shots-$theme/patch.png" "docs/images/window-patch-$theme.png"
done
```

## The manual inside the program

**Help → Manual** (<kbd>F1</kbd>) and the **?** of a node in the Inspector open
the manual in a window of TRIFOLA (`trifola.gui.manual_viewer`), served from
`127.0.0.1` so that its search works offline. The window is a web view and
runs in a process of its own: a fault in the web engine cannot take the open
project with it, and the main process may keep event filters on the whole
application, which a web view in the same process does not survive
(PySide6 6.12).

The manual is looked for, in order, in the folder named by `TRIFOLA_MANUAL`,
in `src/trifola/gui/resources/manual/` (where the installers put
`manual/_site`, git-ignored), and in `manual/_site` (after
`quarto render manual`, when running from the source). Without any, the
window shows the manual online and says so. `reference/nodes.json`, written
with the Reference, tells the **?** where each node's section is.
