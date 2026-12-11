# SPDX-License-Identifier: AGPL-3.0-only
"""What netns-vpn's live tests need from this plugin."""

import os
import signal
from pathlib import Path

from . import _PID_FILE


def break_connection(vpn_dir: Path) -> None:
    """SIGUSR1: OpenVPN closes the connection and its tun device, and reconnects."""
    pid = int((vpn_dir / _PID_FILE).read_text().strip())
    os.kill(pid, signal.SIGUSR1)
