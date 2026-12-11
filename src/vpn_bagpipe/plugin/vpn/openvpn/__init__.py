# SPDX-License-Identifier: AGPL-3.0-only
"""The vettabase.openvpn VPN plugin: OpenVPN tunnels.

OpenVPN runs in the host's namespace; only its tun device is moved into
the VPN's namespace, by the plugin's up hook, _hook. README.md lists the
settings and files.
"""

import logging
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from vpn_bagpipe.config import VpnConfig
from vpn_bagpipe.errors import VpnError
from vpn_bagpipe.system import executable, run
from vpn_bagpipe.vpn_type import VpnType

from ._config import parse_settings, render

_CONFIG_FILE = 'openvpn.conf'
_PID_FILE = 'openvpn.pid'
_LOG_FILE = 'openvpn.log'

_STOP_TIMEOUT = 10

_log = logging.getLogger(__name__)


class OpenVpn(VpnType):
    """The OpenVPN VPN type."""

    def validate(self, config: VpnConfig) -> None:
        """Check the settings and the .ovpn file."""
        parse_settings(config)

    def render(self, config: VpnConfig, vpn_dir: Path) -> dict[str, bytes]:
        """Return OpenVPN's configuration and the files it uses."""
        text, files = render(
            config,
            vpn_dir=vpn_dir,
            up_command=[
                sys.executable,
                '-I',
                '-m',
                f'{__name__}._hook',
                config.namespace,
                executable('ip'),
            ],
            pid_file=vpn_dir / _PID_FILE,
            log_file=vpn_dir / _LOG_FILE,
        )
        return {**files, _CONFIG_FILE: text.encode()}

    def install(self) -> None:
        """Install OpenVPN when it is missing or too old."""
        script = Path(__file__).with_name('install.sh')
        result = subprocess.run(
            [executable('bash'), str(script)], capture_output=True, text=True
        )
        if result.returncode:
            raise VpnError(f'Cannot install OpenVPN: {result.stderr.strip()}')

    def start(self, vpn_dir: Path, namespace: str) -> None:
        """Start OpenVPN.

        As a daemon, it returns once it has read its configuration.
        """
        run([executable('openvpn'), '--config', str(vpn_dir / _CONFIG_FILE)])

    def running(self, vpn_dir: Path) -> bool:
        """Return whether OpenVPN runs this VPN's configuration."""
        return _pid(vpn_dir) is not None

    def stop(self, vpn_dir: Path) -> None:
        """Send OpenVPN SIGTERM, then SIGKILL after _STOP_TIMEOUT s."""
        pid = _pid(vpn_dir)
        if pid is None:
            return
        os.kill(pid, signal.SIGTERM)
        deadline = time.monotonic() + _STOP_TIMEOUT
        while _pid(vpn_dir) == pid and time.monotonic() < deadline:
            time.sleep(0.1)
        if _pid(vpn_dir) == pid:
            _log.warning(
                'VPN %s: OpenVPN did not stop within %d s of SIGTERM; killed',
                vpn_dir.name,
                _STOP_TIMEOUT,
                extra={'vpn': vpn_dir.name},
            )
            os.kill(pid, signal.SIGKILL)


VPN_TYPE = OpenVpn()


def _pid(vpn_dir: Path) -> int | None:
    """Return the PID of the OpenVPN running vpn_dir's configuration."""
    try:
        pid = int((vpn_dir / _PID_FILE).read_text().strip())
        cmdline = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
    except (OSError, ValueError):
        return None
    if str(vpn_dir / _CONFIG_FILE).encode() not in cmdline:
        return None
    return pid
