# SPDX-License-Identifier: AGPL-3.0-only
"""The configuration of a VPN, whatever its type.

The core knows only a VPN's name and type. Its settings and files are the type's: the VPN
type validates them and turns them into what it runs.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from .errors import VpnConfigError

NAMESPACE_PREFIX = 'vpn-'

# The namespace is named NAMESPACE_PREFIX + name; a UUID fits.
_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$')
_FILE_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$')


@dataclass(frozen=True)
class VpnConfig:
    """A VPN, as the caller configures it.

    name: names the namespace, vpn-<name>.
    type: the VPN type, which runs the tunnel: one of VPN_TYPES.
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
                raise VpnConfigError(f'VPN {self.name}: settings are strings, by name')
        for file_name, content in self.files.items():
            if not isinstance(file_name, str) or not _FILE_NAME_RE.match(file_name):
                raise VpnConfigError(f'VPN {self.name}: invalid file name {file_name!r}')
            if not isinstance(content, bytes):
                raise VpnConfigError(f'VPN {self.name}: {file_name} is not bytes')
        # Imported here: the VPN types import this module.
        from .vpn_types import get_vpn_type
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
    validate_name(namespace[len(NAMESPACE_PREFIX):])
