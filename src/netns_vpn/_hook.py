# SPDX-License-Identifier: AGPL-3.0-only
"""OpenVPN's up hook: moves the tun device into the VPN's namespace and configures it there.

Run by OpenVPN, as root, each time it opens the tun device:

    python -I -m netns_vpn._hook <namespace> <path of ip>

OpenVPN appends its own arguments, which are ignored: the values come from the environment
OpenVPN sets. Each is validated, and anything unexpected exits non-zero, which stops OpenVPN.
Commands run without a shell.
"""

import ipaddress
import os
import re
import subprocess
import sys

from .config import NAMESPACE_PREFIX, validate_name

_IFNAME_RE = re.compile(r'^[A-Za-z0-9_.-]{1,15}$')


def main(argv: list[str]) -> int:
    namespace, ip = argv[1], argv[2]
    if not namespace.startswith(NAMESPACE_PREFIX):
        raise ValueError(f'invalid namespace {namespace!r}')
    validate_name(namespace[len(NAMESPACE_PREFIX):])
    if not os.path.isabs(ip):
        raise ValueError(f'{ip!r} is not an absolute path')

    env = os.environ
    dev = env['dev']
    if not _IFNAME_RE.match(dev):
        raise ValueError(f'invalid device name {dev!r}')
    mtu = int(env['tun_mtu'])
    if not 68 <= mtu <= 65535:
        raise ValueError(f'invalid MTU {mtu}')

    commands = [
        [ip, 'link', 'set', 'dev', dev, 'netns', namespace],
        [ip, '-n', namespace, 'link', 'set', 'dev', dev, 'mtu', str(mtu), 'up'],
    ]

    if env.get('ifconfig_local'):
        local = ipaddress.IPv4Address(env['ifconfig_local'])
        if env.get('ifconfig_netmask'):
            prefix = ipaddress.IPv4Network(f'0.0.0.0/{env["ifconfig_netmask"]}').prefixlen
            address = [f'{local}/{prefix}']
        elif env.get('ifconfig_remote'):
            address = [str(local), 'peer', str(ipaddress.IPv4Address(env['ifconfig_remote']))]
        else:
            address = [f'{local}/32']
        commands += [
            [ip, '-n', namespace, 'addr', 'add', *address, 'dev', dev],
            [ip, '-n', namespace, 'route', 'add', 'default', 'dev', dev],
        ]

    if env.get('ifconfig_ipv6_local'):
        local6 = ipaddress.IPv6Address(env['ifconfig_ipv6_local'])
        netbits = int(env['ifconfig_ipv6_netbits'])
        if not 0 <= netbits <= 128:
            raise ValueError(f'invalid IPv6 prefix length {netbits}')
        commands += [
            [ip, '-n', namespace, '-6', 'addr', 'add', f'{local6}/{netbits}', 'dev', dev,
             'nodad'],
            [ip, '-n', namespace, '-6', 'route', 'add', 'default', 'dev', dev],
        ]

    if len(commands) == 2:
        raise ValueError('the server pushed no address')

    for command in commands:
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(f'{" ".join(command)}: {result.stderr.strip()}')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv))
    except Exception as exc:
        print(f'netns_vpn up hook: {exc}', file=sys.stderr)
        sys.exit(1)
