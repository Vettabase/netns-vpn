# SPDX-License-Identifier: AGPL-3.0-only
"""The configuration of a VPN, whatever its type, given as a VpnConfig or read from the VPN
directory.

The core knows only a VPN's name and type. Its settings and files are the type's: the VPN
type validates them and turns them into what it runs.

The VPN directory, DEFAULT_VPN_DIR unless another is given, holds one directory per VPN, named
after the VPN:

    <vpn>/vpn.cnf    a [vpn] group: type, the VPN type, required; the other options are the
                     type's settings
    <vpn>/<file>     the type's files

Everything in it must be owned by root and closed to group and others, and no entry may be a
symbolic link: the configuration is refused otherwise.
"""

import configparser
import os
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .errors import VpnConfigError

DEFAULT_STATE_DIR = Path('/run/netns-vpn')

DEFAULT_VPN_DIR = Path('/etc/netns-vpn/vpn')

_SETTINGS_FILE = 'vpn.cnf'

NAMESPACE_PREFIX = 'vpn-'

# The namespace is named NAMESPACE_PREFIX + name; a UUID fits.
_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$')
_FILE_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$')


@dataclass(frozen=True)
class VpnConfig:
    """A VPN, as the caller configures it.

    name: names the namespace, vpn-<name>.
    type: the VPN type, which runs the tunnel: the id of a loaded VPN plugin.
    settings: the type's settings, by name.
    files: the type's files, keyed by file name.
    """

    name: str
    type: str
    settings: Mapping[str, str] = field(default_factory=dict)
    files: Mapping[str, bytes] = field(default_factory=dict)

    def __post_init__(self):
        validate_name(self.name)
        for key, value in self.settings.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise VpnConfigError(
                    f'VPN {self.name}: settings are strings, by name'
                )
        for file_name, content in self.files.items():
            if not isinstance(file_name, str) or not _FILE_NAME_RE.match(
                file_name
            ):
                raise VpnConfigError(
                    f'VPN {self.name}: invalid file name {file_name!r}'
                )
            if not isinstance(content, bytes):
                raise VpnConfigError(
                    f'VPN {self.name}: {file_name} is not bytes'
                )
        # Imported here: the VPN plugins import this module.
        from .plugins import get_vpn_type

        get_vpn_type(self.type).validate(self)

    @property
    def namespace(self) -> str:
        return NAMESPACE_PREFIX + self.name


def validate_name(name: str) -> None:
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise VpnConfigError(f'Invalid VPN name: {name!r}')


def validate_namespace(namespace: str) -> None:
    """Refuse a namespace that is not a VPN's."""
    if not namespace.startswith(NAMESPACE_PREFIX):
        raise VpnConfigError(f'Invalid namespace {namespace!r}')
    validate_name(namespace[len(NAMESPACE_PREFIX) :])


def load_vpn_configs(vpn_dir: Path = DEFAULT_VPN_DIR) -> list[VpnConfig]:
    """The VPNs configured in vpn_dir; none when it does not exist."""
    if not vpn_dir.exists():
        return []
    _check_private(vpn_dir, directory=True)
    configs = []
    for vpn_path in sorted(vpn_dir.iterdir()):
        _check_private(vpn_path, directory=True)
        files = {}
        settings = None
        for path in sorted(vpn_path.iterdir()):
            _check_private(path, directory=False)
            if path.name == _SETTINGS_FILE:
                settings = _read_settings(path)
            else:
                files[path.name] = path.read_bytes()
        if settings is None:
            raise VpnConfigError(f'{vpn_path}: no {_SETTINGS_FILE}')
        vpn_type = settings.pop('type', None)
        if not vpn_type:
            raise VpnConfigError(f'{vpn_path / _SETTINGS_FILE}: no type')
        configs.append(
            VpnConfig(
                name=vpn_path.name,
                type=vpn_type,
                settings=settings,
                files=files,
            )
        )
    return configs


def _read_settings(path: Path) -> dict[str, str]:
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(path.read_text(), source=str(path))
    except configparser.Error as exc:
        raise VpnConfigError(f'{path}: {exc}') from None
    if parser.sections() != ['vpn']:
        raise VpnConfigError(f'{path}: needs a [vpn] group and nothing else')
    return dict(parser['vpn'])


def _check_private(path: Path, *, directory: bool) -> None:
    mode = os.lstat(path)
    if not (
        stat.S_ISDIR(mode.st_mode) if directory else stat.S_ISREG(mode.st_mode)
    ):
        raise VpnConfigError(
            f'{path}: not a {"directory" if directory else "regular file"}'
        )
    if mode.st_uid != 0 or mode.st_mode & 0o077:
        raise VpnConfigError(
            f'{path}: must be owned by root and closed to group and others'
        )
