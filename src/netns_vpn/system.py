# SPDX-License-Identifier: AGPL-3.0-only
"""Running the host's commands."""

import shutil
import subprocess

from .errors import VpnError


def executable(name: str) -> str:
    """Return the path of the command; raise VpnError when missing."""
    path = shutil.which(name)
    if path is None:
        raise VpnError(f'{name} is not installed')
    return path


def run(command: list[str]) -> str:
    """Run command without a shell and return its output.

    Raise VpnError when it fails.
    """
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise VpnError(f'{" ".join(command)}: {result.stderr.strip()}')
    return result.stdout
