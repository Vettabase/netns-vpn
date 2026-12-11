# SPDX-License-Identifier: AGPL-3.0-only
"""Attaching a tunnel's network interface to a VPN's namespace.

Whatever creates the interface, the VPN type calls attach() once the tunnel has its addresses:
the interface is moved into the namespace, configured there, and every destination is routed
through it. Each value is validated, and commands run without a shell.
"""

import ipaddress
import re
from dataclasses import dataclass

from .config import validate_namespace
from .errors import VpnError
from .system import run

_IFNAME_RE = re.compile(r'^[A-Za-z0-9_.-]{1,15}$')


@dataclass(frozen=True)
class InterfaceAddress:
    """An address of the interface: local with its prefix, or local and the peer at the other
    end of a point-to-point link.
    """

    local: ipaddress.IPv4Interface | ipaddress.IPv6Interface
    peer: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None

    def __post_init__(self):
        if self.peer is not None and self.peer.version != self.local.version:
            raise VpnError(
                f'{self.local} and its peer {self.peer} are of different families'
            )


def attach(
    ip: str,
    namespace: str,
    interface: str,
    *,
    mtu: int,
    addresses: list[InterfaceAddress],
) -> None:
    """Move interface into namespace, set its MTU and addresses, bring it up and add a default
    route through it for each address family it has.

    ip: the path of the ip command.
    """
    validate_namespace(namespace)
    if not _IFNAME_RE.match(interface):
        raise VpnError(f'Invalid interface name {interface!r}')
    if type(mtu) is not int or not 68 <= mtu <= 65535:
        raise VpnError(f'Invalid MTU {mtu!r}')
    if not addresses:
        raise VpnError(f'{interface} has no address')

    commands = [
        [ip, 'link', 'set', 'dev', interface, 'netns', namespace],
        [
            ip,
            '-n',
            namespace,
            'link',
            'set',
            'dev',
            interface,
            'mtu',
            str(mtu),
            'up',
        ],
    ]
    families = []
    for address in addresses:
        family = ['-6'] if address.local.version == 6 else []
        if address.peer is not None:
            local = [str(address.local.ip), 'peer', str(address.peer)]
        else:
            local = [str(address.local)]
        # Duplicate address detection has nothing to detect at the end of a tunnel.
        options = ['nodad'] if address.local.version == 6 else []
        commands.append(
            [
                ip,
                '-n',
                namespace,
                *family,
                'addr',
                'add',
                *local,
                'dev',
                interface,
                *options,
            ]
        )
        if family not in families:
            families.append(family)
    for family in families:
        commands.append(
            [
                ip,
                '-n',
                namespace,
                *family,
                'route',
                'add',
                'default',
                'dev',
                interface,
            ]
        )

    for command in commands:
        run(command)
