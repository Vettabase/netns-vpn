# SPDX-License-Identifier: AGPL-3.0-only
"""What VPN Bagpipe's live tests need from this plugin."""

import os
import signal
from pathlib import Path

from . import _PID_FILE


def break_connection(vpn_dir: Path) -> None:
    """Send OpenVPN SIGUSR1, which makes it reconnect.

    OpenVPN closes the connection and its tun device first.
    """
    pid = int((vpn_dir / _PID_FILE).read_text().strip())
    os.kill(pid, signal.SIGUSR1)
