#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-only
#
# setup.sh - Create .venv, with this package installed from this checkout and
# the test suite's requirements. Safe to re-run.

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

[[ -x .venv/bin/python ]] || python3 -m venv .venv
.venv/bin/python -m pip install --quiet -e . -r tests/requirements.txt
