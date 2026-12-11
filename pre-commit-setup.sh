#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
#
# pre-commit-setup.sh - Install the static checks that run before each commit:
# Ruff for Python, warning only, and ShellCheck for Bash, which blocks a commit
# with findings. Installs pre-commit
# into .venv, which setup.sh creates, registers git's pre-commit hook and
# installs the checks. Run once per clone; safe to re-run.

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

[[ -x .venv/bin/python ]] || { echo "No .venv: run setup.sh first." >&2; exit 1; }
.venv/bin/python -m pip install --quiet --upgrade pre-commit
# The hook it registers runs with .venv's interpreter, activated or not.
.venv/bin/pre-commit install --install-hooks
echo "Ruff (warning only) and ShellCheck (blocking) will run before each commit."
