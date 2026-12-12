# SPDX-License-Identifier: AGPL-3.0-only
"""The configuration of a VPN, whatever its type.

It is a VpnConfig, which load_vpn_config() can read from a file. The
core knows only a VPN's name and type: its settings and files are the
type's, which validates them.
"""

import configparser
import os
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .errors import VpnConfigError

DEFAULT_STATE_DIR = Path('/run/vpn-bagpipe')

NAMESPACE_PREFIX = 'vpn-'

# The namespace is named NAMESPACE_PREFIX + name; a UUID fits.
_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$')
_FILE_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$')


@dataclass(frozen=True)
class VpnConfig:
    """A VPN, as the caller configures it.

    name: names the namespace, vpn-<name>.
    type: the VPN type: a loaded VPN plugin's id.
    settings: the type's settings, by name.
    files: the type's files, keyed by file name.
    """

    name: str
    type: str
    settings: Mapping[str, str] = field(default_factory=dict)
    files: Mapping[str, bytes] = field(default_factory=dict)

    def __post_init__(self):
        """Validate the fields, then have the VPN type validate them."""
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
        """The VPN's network namespace."""
        return NAMESPACE_PREFIX + self.name


def validate_name(name: str) -> None:
    """Refuse a name that is not a valid VPN name."""
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise VpnConfigError(f'Invalid VPN name: {name!r}')


def validate_namespace(namespace: str) -> None:
    """Refuse a namespace that is not a VPN's."""
    if not namespace.startswith(NAMESPACE_PREFIX):
        raise VpnConfigError(f'Invalid namespace {namespace!r}')
    validate_name(namespace[len(NAMESPACE_PREFIX) :])


def load_vpn_config(path: str | os.PathLike[str]) -> VpnConfig:
    """Return the VpnConfig of the VPN configured in the file path.

    Its [vpn] group has type, and the type's settings. The VPN is named
    after the file's directory, whose other files are the type's. The
    directory and its files must be owned by root, closed to group and
    others, and not symbolic links.
    """
    path = Path(path).absolute()
    directory = path.parent
    try:
        _check_private(directory, directory=True)
        _check_private(path, directory=False)
        settings = _read_settings(path)
        files = {}
        for other in sorted(directory.iterdir()):
            if other != path:
                _check_private(other, directory=False)
                files[other.name] = other.read_bytes()
    except OSError as exc:
        raise VpnConfigError(f'Cannot read {path}: {exc}') from None
    vpn_type = settings.pop('type', None)
    if not vpn_type:
        raise VpnConfigError(f'{path}: no type')
    return VpnConfig(
        name=directory.name, type=vpn_type, settings=settings, files=files
    )


def _read_settings(path: Path) -> dict[str, str]:
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read_string(path.read_text(), source=str(path))
    except configparser.Error as exc:
        # Its message may quote the line, and so a password.
        errors = getattr(exc, 'errors', None)
        line = errors[0][0] if errors else getattr(exc, 'lineno', '?')
        raise VpnConfigError(
            f'{path}, line {line}: {type(exc).__name__}'
        ) from None
    except UnicodeDecodeError:
        raise VpnConfigError(f'{path}: not UTF-8 text') from None
    if parser.sections() != ['vpn']:
        raise VpnConfigError(f'{path}: needs a [vpn] group and nothing else')
    return dict(parser['vpn'])


def _check_private(path: Path, *, directory: bool) -> None:
    status = os.lstat(path)
    is_kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not is_kind(status.st_mode):
        raise VpnConfigError(
            f'{path}: not a {"directory" if directory else "regular file"}'
        )
    if status.st_uid != 0 or status.st_mode & 0o077:
        raise VpnConfigError(
            f'{path}: must be owned by root and closed to group and others'
        )
