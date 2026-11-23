# Development set-up

Two ways to work on MYCELIA. Both end in the same place; the first is the one
the continuous integration uses and the one that guarantees identical
versions of every dependency.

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
uv run mycelia info         # versions, formats, environment
uv run mycelia-gui          # the (still empty) window
```

`uv sync` installs the application and `mycelia-sdk` in editable mode: a change
to the source is live at the next run, without reinstalling.

## 2. With conda or micromamba

```
conda create -n mycelia python=3.12
conda activate mycelia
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
uv run mycelia info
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

## Checking a USNEA session

```
uv run mycelia import path/to/sessione_2026-11-23_11-45-56
uv run mycelia import path/to/sessione_2026-11-23_11-45-56 --project ~/MYCELIA/Monstera
```

The first command only reads and checks: it writes nothing. The second links
the session to a project (created if the folder is empty or absent), caches
its samples and proposes a review sheet and a campaign for each recording.
`--all-notices` also lists the informational notices.

## Running a patch

```
uv run mycelia run analisi_completa --project ~/MYCELIA/ottobre
uv run mycelia run analisi_completa --project ~/MYCELIA/ottobre \
    --set carpoforo.path=/path/to/raw_data --set scan.skip_hours=1.5
```

`analisi_completa` is the bundled October patch; a patch file can be given
instead. Paths in parameters are relative to the project. Results already
computed are reused from `cache/`; reports are copied into `results/`, and a
record of the run goes into `logs/`. Ctrl-C stops the running nodes cleanly.

```
uv run mycelia node check path/to/node.py
uv run mycelia env list
uv run mycelia env check /path/to/python
```

The October regression test (`tests/test_october.py`) takes about two
minutes. It needs `tests/regression/october/recordings.tar.xz`; without it,
it is skipped.

## Testing a case of the USNEA format

Each case of the format document is listed in `tests/test_format_coverage.py`.
A new case needs an entry there and a test marked `@covers("<case>")`, usually
built with `tests/support/usnea.py`: a session consistent by default, broken
on purpose in one place.

## The interface on Linux without a display

The tests use Qt's offscreen platform automatically. To open the window on a
headless machine for a quick look, set `QT_QPA_PLATFORM=offscreen` yourself.
