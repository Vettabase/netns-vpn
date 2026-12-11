# SPDX-License-Identifier: AGPL-3.0-only
"""OpenVPN's up hook: attaches the tun device to the VPN's namespace.

Run by OpenVPN, as root, each time it opens the tun device:

    python -I -m vpn_bagpipe.plugin.vpn.openvpn._hook NAMESPACE IP

IP is the path of the ip command. OpenVPN appends its own arguments,
which are ignored: the values come from the environment OpenVPN sets.
Each is validated; anything unexpected exits non-zero, stopping OpenVPN.
"""

import ipaddress
import os
import sys

from vpn_bagpipe.interface import InterfaceAddress, attach


def main(argv: list[str]) -> int:
    namespace, ip = argv[1], argv[2]
    if not os.path.isabs(ip):
        raise ValueError(f'{ip!r} is not an absolute path')

    env = os.environ
    addresses = []
    if env.get('ifconfig_local'):
        local = env['ifconfig_local']
        if env.get('ifconfig_netmask'):
            addresses.append(
                InterfaceAddress(
                    ipaddress.IPv4Interface(
                        f'{local}/{env["ifconfig_netmask"]}'
                    )
                )
            )
        elif env.get('ifconfig_remote'):
            addresses.append(
                InterfaceAddress(
                    ipaddress.IPv4Interface(f'{local}/32'),
                    peer=ipaddress.IPv4Address(env['ifconfig_remote']),
                )
            )
        else:
            addresses.append(
                InterfaceAddress(ipaddress.IPv4Interface(f'{local}/32'))
            )
    if env.get('ifconfig_ipv6_local'):
        netbits = int(env['ifconfig_ipv6_netbits'])
        if not 0 <= netbits <= 128:
            raise ValueError(f'invalid IPv6 prefix length {netbits}')
        addresses.append(
            InterfaceAddress(
                ipaddress.IPv6Interface(
                    f'{env["ifconfig_ipv6_local"]}/{netbits}'
                )
            )
        )
    if not addresses:
        raise ValueError('the server pushed no address')

    attach(
        ip, namespace, env['dev'], mtu=int(env['tun_mtu']), addresses=addresses
    )
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv))
    except Exception as exc:
        print(f'vpn_bagpipe OpenVPN up hook: {exc}', file=sys.stderr)
        sys.exit(1)
