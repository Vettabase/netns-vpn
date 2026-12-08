#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
#
# run_all.sh - Run the test suite with .venv's interpreter, which setup.sh
# creates. Arguments are passed to pytest.

set -euo pipefail

TESTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$TESTS_DIR")"

[ -x "$REPO_ROOT/.venv/bin/python" ] || { echo "No .venv: run setup.sh first." >&2; exit 1; }
exec "$REPO_ROOT/.venv/bin/python" -m pytest "$TESTS_DIR" "$@"
