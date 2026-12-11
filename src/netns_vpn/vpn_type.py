# SPDX-License-Identifier: AGPL-3.0-only
"""The interface of a VPN type: one kind of tunnel, with its own software, settings, files and
checks, implemented by a VPN plugin.

The core creates and deletes the namespaces, keeps each VPN's directory and calls the VPN's
type for everything about its tunnel.
"""

from abc import ABC, abstractmethod
from pathlib import Path

from .config import VpnConfig


class VpnType(ABC):
    """One kind of tunnel."""

    @abstractmethod
    def validate(self, config: VpnConfig) -> None:
        """Raise VpnConfigError when config's settings or files are not valid for this type."""

    @abstractmethod
    def render(self, config: VpnConfig, vpn_dir: Path) -> dict[str, bytes]:
        """The files to write in the VPN's directory, by path relative to it; all are written
        private to root. They are everything start() needs, and a change in them restarts the
        VPN.
        """

    @abstractmethod
    def install(self) -> None:
        """Install the software the type needs when it is missing; called before every start."""

    @abstractmethod
    def start(self, vpn_dir: Path, namespace: str) -> None:
        """Start the tunnel from the files render() wrote. namespace exists, with only lo up;
        the tunnel's interface is attached to it with interface.attach() once the tunnel has its
        addresses.
        """

    @abstractmethod
    def running(self, vpn_dir: Path) -> bool:
        """Whether the tunnel started from vpn_dir is still in place."""

    @abstractmethod
    def stop(self, vpn_dir: Path) -> None:
        """Stop the tunnel started from vpn_dir, if any. The core then deletes the namespace,
        and the interface with it, and the directory.
        """
