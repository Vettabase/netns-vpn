# SPDX-License-Identifier: AGPL-3.0-only
"""Bring VPNs up and down: one network namespace each, OpenVPN running in the host's namespace.

Each VPN has a directory, private to root, under the state directory: the generated OpenVPN
configuration, the files it uses, OpenVPN's PID and log, and the fingerprint of the
configuration it runs. A VPN is managed by this package when it has both that directory and
its namespace.
"""

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .config import NAMESPACE_PREFIX, RenderedConfig, VpnConfig, render, validate_name
from .errors import VpnError

DEFAULT_STATE_DIR = Path('/run/netns-vpn')

_STOP_TIMEOUT = 10


@dataclass(frozen=True)
class VpnStatus:
    """name: the VPN's name. running: OpenVPN runs. connected: the tun device is up in the
    namespace."""

    name: str
    running: bool
    connected: bool


def list_vpns(state_dir: Path = DEFAULT_STATE_DIR) -> list[VpnStatus]:
    """The VPNs managed on this host."""
    namespaces = _namespaces()
    if not state_dir.is_dir():
        return []
    vpns = []
    for vpn_dir in sorted(state_dir.iterdir()):
        name = vpn_dir.name
        if NAMESPACE_PREFIX + name not in namespaces:
            continue
        vpns.append(VpnStatus(name=name, running=_openvpn_pid(vpn_dir) is not None,
                              connected=_tunnel_up(NAMESPACE_PREFIX + name)))
    return vpns


def up(config: VpnConfig, state_dir: Path = DEFAULT_STATE_DIR) -> None:
    """Create the VPN's namespace and start OpenVPN. The tunnel is up once OpenVPN connects:
    see list_vpns()."""
    if config.namespace in _namespaces():
        raise VpnError(f'VPN {config.name} is already up')
    ip = _executable('ip')
    openvpn = _install_openvpn()
    vpn_dir = state_dir / config.name
    rendered = _render(config, state_dir)
    # Whatever a failed start or a crash left behind.
    _stop(config.name, state_dir)

    try:
        state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        vpn_dir.mkdir(mode=0o700)
        (vpn_dir / 'files').mkdir(mode=0o700)
        for relative_path, content in rendered.files.items():
            _write_private(vpn_dir / relative_path, content)
        _write_private(vpn_dir / 'openvpn.conf', rendered.text.encode())
        _write_private(vpn_dir / 'fingerprint', _fingerprint(rendered).encode())

        _run([ip, 'netns', 'add', config.namespace])
        _run([ip, '-n', config.namespace, 'link', 'set', 'dev', 'lo', 'up'])
        # With 'daemon' in the configuration, OpenVPN returns once it has read it.
        _run([openvpn, '--config', str(vpn_dir / 'openvpn.conf')])
    except BaseException:
        _stop(config.name, state_dir)
        raise


def down(name: str, state_dir: Path = DEFAULT_STATE_DIR) -> None:
    """Stop OpenVPN and delete the VPN's namespace, its tun device and its directory."""
    validate_name(name)
    _stop(name, state_dir)


def reconcile(configs: list[VpnConfig], state_dir: Path = DEFAULT_STATE_DIR) -> None:
    """Make the VPNs on this host the ones in configs: bring up those that are missing or whose
    OpenVPN stopped, restart those whose configuration changed, take down the others."""
    wanted = {config.name: config for config in configs}
    if len(wanted) != len(configs):
        raise VpnError('Two VPNs have the same name')
    current = {status.name: status for status in list_vpns(state_dir)}

    for name in current.keys() - wanted.keys():
        down(name, state_dir)

    for name, config in wanted.items():
        status = current.get(name)
        if status is not None and status.running:
            fingerprint_file = state_dir / name / 'fingerprint'
            if fingerprint_file.is_file() and \
                    fingerprint_file.read_text() == _fingerprint(_render(config, state_dir)):
                continue
        down(name, state_dir)
        up(config, state_dir)


def _render(config: VpnConfig, state_dir: Path) -> RenderedConfig:
    vpn_dir = state_dir / config.name
    return render(
        config,
        vpn_dir=vpn_dir,
        up_command=[sys.executable, '-I', '-m', 'netns_vpn._hook', config.namespace,
                    _executable('ip')],
        pid_file=vpn_dir / 'openvpn.pid',
        log_file=vpn_dir / 'openvpn.log',
    )


def _stop(name: str, state_dir: Path) -> None:
    vpn_dir = state_dir / name
    pid = _openvpn_pid(vpn_dir)
    if pid is not None:
        os.kill(pid, signal.SIGTERM)
        deadline = time.monotonic() + _STOP_TIMEOUT
        while _openvpn_pid(vpn_dir) == pid and time.monotonic() < deadline:
            time.sleep(0.1)
        if _openvpn_pid(vpn_dir) == pid:
            os.kill(pid, signal.SIGKILL)
    namespace = NAMESPACE_PREFIX + name
    if namespace in _namespaces():
        _run([_executable('ip'), 'netns', 'delete', namespace])
    shutil.rmtree(vpn_dir, ignore_errors=True)


def _openvpn_pid(vpn_dir: Path) -> int | None:
    """The PID of the OpenVPN running this VPN's configuration, if it runs."""
    try:
        pid = int((vpn_dir / 'openvpn.pid').read_text().strip())
        cmdline = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
    except (OSError, ValueError):
        return None
    if str(vpn_dir / 'openvpn.conf').encode() not in cmdline:
        return None
    return pid


def _namespaces() -> set[str]:
    output = _run([_executable('ip'), '-j', 'netns', 'list']).strip()
    return {entry['name'] for entry in json.loads(output or '[]')}


def _tunnel_up(namespace: str) -> bool:
    output = _run([_executable('ip'), '-n', namespace, '-j', 'link', 'show']).strip()
    return any(link['ifname'] != 'lo' and 'UP' in link.get('flags', [])
               for link in json.loads(output or '[]'))


def _fingerprint(rendered: RenderedConfig) -> str:
    digest = hashlib.sha256(rendered.text.encode())
    for relative_path in sorted(rendered.files):
        digest.update(b'\0' + relative_path.encode() + b'\0' + rendered.files[relative_path])
    return digest.hexdigest()


def _write_private(path: Path, content: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as file:
        file.write(content)


def _install_openvpn() -> str:
    """Install OpenVPN when it is missing or too old, and return its path."""
    script = Path(__file__).with_name('openvpn-install.sh')
    result = subprocess.run([_executable('bash'), str(script)], capture_output=True, text=True)
    if result.returncode:
        raise VpnError(f'Cannot install OpenVPN: {result.stderr.strip()}')
    return _executable('openvpn')


def _executable(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise VpnError(f'{name} is not installed')
    return path


def _run(command: list[str]) -> str:
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise VpnError(f'{" ".join(command)}: {result.stderr.strip()}')
    return result.stdout
