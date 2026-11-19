# Changelog

All notable changes to MYCELIA are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
semantic versioning.

## [Unreleased]

### Fixed

- CI on macOS: the `macos-14` image was retired by GitHub on 2 November 2026;
  both jobs now run on `macos-15` (Apple Silicon).
- CI annotations: `actions/checkout` moved to v5 and `actions/setup-python` to
  v6, which run on Node.js 24; the previous majors ran on the deprecated
  Node.js 20.

### Added — stage 0, foundations

- Repository with two distributions: the application (`mycelia`) and the node
  kit (`mycelia-sdk`), in one uv workspace with a lock file covering macOS on
  Apple Silicon and Linux.
- Package layout `core`, `engine`, `library`, `cli`, `gui`, each with its
  responsibility and import boundary stated in its docstring.
- Layer rules enforced by `tests/test_architecture.py`, with a power check
  showing the checker detects violations.
- `mycelia.core.revisions`: the `major.minor` revision rule of the file
  formats, shared with the USNEA session format.
- `mycelia` command with `--version` and `info`; `import`, `run` and `node`
  reserved, each stating the stage in which it arrives.
- `mycelia-gui`: an empty main window, opened and closed by a smoke test on
  both platforms.
- Checks: ruff (lint and formatting), mypy in strict mode, pytest with
  Hypothesis and coverage; `scripts/check.sh` runs them all.
- Continuous integration on GitHub Actions: macOS 15 (Apple Silicon) and
  Ubuntu 24.04, Python 3.12 and 3.13, with every extra; plus a headless job on
  both platforms that installs no interface and checks that tests and the
  command line still run.
- `gui-test` extra: `pytest-qt` travels with PySide6, because without a Qt
  binding it stops the whole test session.
- Documentation for contributors: conventions, development set-up, decisions.
