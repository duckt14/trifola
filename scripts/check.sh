#!/usr/bin/env bash
# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

# Run every check the continuous integration runs, in the same order.
# Usage: scripts/check.sh            (from the repository root)
set -euo pipefail
cd "$(dirname "$0")/.."

export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-offscreen}"

step() { printf '\n== %s\n' "$1"; }

step "Lint";        uv run ruff check .
step "Formatting";  uv run ruff format --check .
step "Types";       uv run mypy
step "Licences";    uvx --from "reuse[charset-normalizer]" reuse lint
step "Tests";       uv run pytest --cov
step "Build";       uv build --package trifola && uv build --package trifola-sdk
step "Manual"
if command -v quarto > /dev/null; then
  quarto render manual --quiet
else
  echo "Quarto is not installed: the manual is not rendered (docs/DEVELOPMENT.md says how)."
fi

printf '\nAll checks passed.\n'
