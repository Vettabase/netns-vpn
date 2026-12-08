# SPDX-License-Identifier: AGPL-3.0-only
"""Bring VPNs up and down: one network namespace each, the tunnel run by the VPN's type.

Each VPN has a directory, private to root, under the state directory: its type, the files the
type rendered from the configuration, and their fingerprint. A VPN is managed by this package
when it has both that directory and its namespace.
"""

import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from ._system import executable, run
from .config import NAMESPACE_PREFIX, VpnConfig, validate_name
from .errors import VpnError
from .vpn_types import VpnType, get_vpn_type

DEFAULT_STATE_DIR = Path('/run/netns-vpn')

# Files of the core in each VPN's directory; the type's files go beside them.
_TYPE_FILE = 'type'
_FINGERPRINT_FILE = 'fingerprint'


@dataclass(frozen=True)
class VpnStatus:
    """name: the VPN's name. type: its VPN type. running: its type reports the tunnel in
    place. connected: the tunnel's interface is up in the namespace."""

    name: str
    type: str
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
        vpn_type = _recorded_type(vpn_dir)
        vpns.append(VpnStatus(name=name, type=vpn_type.name, running=vpn_type.running(vpn_dir),
                              connected=_tunnel_up(NAMESPACE_PREFIX + name)))
    return vpns


def up(config: VpnConfig, state_dir: Path = DEFAULT_STATE_DIR) -> None:
    """Create the VPN's namespace and start its tunnel. The tunnel is up once it connects:
    see list_vpns()."""
    if config.namespace in _namespaces():
        raise VpnError(f'VPN {config.name} is already up')
    ip = executable('ip')
    vpn_type = get_vpn_type(config.type)
    vpn_type.install()
    vpn_dir = state_dir / config.name
    files = vpn_type.render(config, vpn_dir)
    # Whatever a failed start or a crash left behind.
    _stop(config.name, state_dir)

    try:
        state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        vpn_dir.mkdir(mode=0o700)
        # First, so that whatever is left behind can be stopped.
        _write_private(vpn_dir / _TYPE_FILE, vpn_type.name.encode())
        for relative_path, content in files.items():
            path = vpn_dir / relative_path
            if path.name in (_TYPE_FILE, _FINGERPRINT_FILE) and path.parent == vpn_dir:
                raise VpnError(f'VPN type {vpn_type.name} renders {relative_path}, '
                               "the core's own file")
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            _write_private(path, content)
        _write_private(vpn_dir / _FINGERPRINT_FILE,
                       _fingerprint(vpn_type.name, files).encode())

        run([ip, 'netns', 'add', config.namespace])
        run([ip, '-n', config.namespace, 'link', 'set', 'dev', 'lo', 'up'])
        vpn_type.start(vpn_dir, config.namespace)
    except BaseException:
        _stop(config.name, state_dir)
        raise


def down(name: str, state_dir: Path = DEFAULT_STATE_DIR) -> None:
    """Stop the VPN's tunnel and delete its namespace, its interface and its directory."""
    validate_name(name)
    _stop(name, state_dir)


def reconcile(configs: list[VpnConfig], state_dir: Path = DEFAULT_STATE_DIR) -> None:
    """Make the VPNs on this host the ones in configs: bring up those that are missing or whose
    tunnel stopped, restart those whose configuration changed, take down the others."""
    wanted = {config.name: config for config in configs}
    if len(wanted) != len(configs):
        raise VpnError('Two VPNs have the same name')
    current = {status.name: status for status in list_vpns(state_dir)}

    for name in current.keys() - wanted.keys():
        down(name, state_dir)

    for name, config in wanted.items():
        status = current.get(name)
        if status is not None and status.running:
            vpn_type = get_vpn_type(config.type)
            fingerprint_file = state_dir / name / _FINGERPRINT_FILE
            if fingerprint_file.is_file() and fingerprint_file.read_text() == _fingerprint(
                    vpn_type.name, vpn_type.render(config, state_dir / name)):
                continue
        down(name, state_dir)
        up(config, state_dir)


def _stop(name: str, state_dir: Path) -> None:
    vpn_dir = state_dir / name
    if vpn_dir.is_dir():
        _recorded_type(vpn_dir).stop(vpn_dir)
    namespace = NAMESPACE_PREFIX + name
    if namespace in _namespaces():
        run([executable('ip'), 'netns', 'delete', namespace])
    shutil.rmtree(vpn_dir, ignore_errors=True)


def _recorded_type(vpn_dir: Path) -> VpnType:
    """The type of the VPN whose directory is vpn_dir."""
    try:
        name = (vpn_dir / _TYPE_FILE).read_text()
    except FileNotFoundError:
        raise VpnError(f'{vpn_dir} records no VPN type: stop its tunnel and delete its '
                       'namespace and the directory by hand') from None
    return get_vpn_type(name)


def _namespaces() -> set[str]:
    output = run([executable('ip'), '-j', 'netns', 'list']).strip()
    return {entry['name'] for entry in json.loads(output or '[]')}


def _tunnel_up(namespace: str) -> bool:
    output = run([executable('ip'), '-n', namespace, '-j', 'link', 'show']).strip()
    return any(link['ifname'] != 'lo' and 'UP' in link.get('flags', [])
               for link in json.loads(output or '[]'))


def _fingerprint(type_name: str, files: dict[str, bytes]) -> str:
    digest = hashlib.sha256(type_name.encode())
    for relative_path in sorted(files):
        digest.update(b'\0' + relative_path.encode() + b'\0' + files[relative_path])
    return digest.hexdigest()


def _write_private(path: Path, content: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as file:
        file.write(content)
