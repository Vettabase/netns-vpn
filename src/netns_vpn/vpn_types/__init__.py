# SPDX-License-Identifier: AGPL-3.0-only
"""VPN types: each runs one kind of tunnel, with its own software, settings, files and checks.

The core creates and deletes the namespaces, keeps each VPN's directory and calls the VPN's
type for everything about its tunnel. A type is added in a module of its own and registered in
VPN_TYPES; it changes nothing for the others.
"""

from abc import ABC, abstractmethod
from pathlib import Path

from ..config import VpnConfig
from ..errors import VpnConfigError


class VpnType(ABC):
    """One kind of tunnel."""

    name: str

    @abstractmethod
    def validate(self, config: VpnConfig) -> None:
        """Raise VpnConfigError when config's settings or files are not valid for this type."""

    @abstractmethod
    def render(self, config: VpnConfig, vpn_dir: Path) -> dict[str, bytes]:
        """The files to write in the VPN's directory, by path relative to it; all are written
        private to root. They are everything start() needs, and a change in them restarts the
        VPN."""

    @abstractmethod
    def install(self) -> None:
        """Install the software the type needs when it is missing; called before every start."""

    @abstractmethod
    def start(self, vpn_dir: Path, namespace: str) -> None:
        """Start the tunnel from the files render() wrote. namespace exists, with only lo up;
        the tunnel's interface is attached to it with interface.attach() once the tunnel has its
        addresses."""

    @abstractmethod
    def running(self, vpn_dir: Path) -> bool:
        """Whether the tunnel started from vpn_dir is still in place."""

    @abstractmethod
    def stop(self, vpn_dir: Path) -> None:
        """Stop the tunnel started from vpn_dir, if any. The core then deletes the namespace,
        and the interface with it, and the directory."""


def _registry() -> dict[str, VpnType]:
    from .openvpn import OpenVpn
    return {vpn_type.name: vpn_type for vpn_type in (OpenVpn(),)}


VPN_TYPES: dict[str, VpnType] = _registry()


def get_vpn_type(name: str) -> VpnType:
    try:
        return VPN_TYPES[name]
    except (KeyError, TypeError):
        raise VpnConfigError(f'Unknown VPN type {name!r}; known: '
                             f'{", ".join(sorted(VPN_TYPES))}') from None
