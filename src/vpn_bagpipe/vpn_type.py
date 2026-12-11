# SPDX-License-Identifier: AGPL-3.0-only
"""The interface of a VPN type, which a VPN plugin implements.

The core creates and deletes the namespaces, keeps each VPN's directory
and calls the VPN's type for everything about its tunnel.
"""

from abc import ABC, abstractmethod
from pathlib import Path

from .config import VpnConfig


class VpnType(ABC):
    """One kind of tunnel; see WRITING-VPN-PLUGINS.md."""

    @abstractmethod
    def validate(self, config: VpnConfig) -> None:
        """Raise VpnConfigError for invalid settings or files."""

    @abstractmethod
    def render(self, config: VpnConfig, vpn_dir: Path) -> dict[str, bytes]:
        """Return the files to write in vpn_dir, by relative path.

        They are written private to root, are everything start() needs,
        and a change in them restarts the VPN.
        """

    @abstractmethod
    def install(self) -> None:
        """Install the software if missing, before every start."""

    @abstractmethod
    def start(self, vpn_dir: Path, namespace: str) -> None:
        """Start the tunnel from the files render() wrote.

        namespace exists, with only lo up. Once the tunnel has its
        addresses, the type calls interface.attach().
        """

    @abstractmethod
    def running(self, vpn_dir: Path) -> bool:
        """Return whether the tunnel started from vpn_dir is up."""

    @abstractmethod
    def stop(self, vpn_dir: Path) -> None:
        """Stop the tunnel started from vpn_dir, if any.

        The core then deletes the namespace, its interface and vpn_dir.
        """
