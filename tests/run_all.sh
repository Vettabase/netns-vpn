#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
#
# run_all.sh - Run the test suite with .venv's interpreter, which setup.sh
# creates. Arguments are passed to pytest. Within VettaCloud, it runs through
# the parent repository's run-tests.sh, which logs everything printed.

set -euo pipefail

TESTS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$TESTS_DIR")"

if [ ! -f "${VC_TEST_LOG:-}" ]; then
    up="$REPO_ROOT"
    while [ "$up" != / ] && [ ! -x "$up/run-tests.sh" ]; do up="$(dirname "$up")"; done
    if [ "$up" != / ]; then
        exec "$up/run-tests.sh" "${BASH_SOURCE[0]}" "$@"
    fi
fi

[ -x "$REPO_ROOT/.venv/bin/python" ] || { echo "No .venv: run setup.sh first." >&2; exit 1; }
exec "$REPO_ROOT/.venv/bin/python" -m pytest "$TESTS_DIR" "$@"
