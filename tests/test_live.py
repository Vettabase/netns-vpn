# SPDX-License-Identifier: AGPL-3.0-only
"""Live test of the one VPN running on this host, brought up by netns_vpn.

The host must have exactly one VPN up, as list_vpns() reports them, and NETNS_VPN_TEST_TARGET
must name a host behind it that answers ping.

The VPN must be running and connected, and reach the target through call_in_vpn(). The host's
own connections must not go through it: none of the tunnel's addresses is on the host, and the
host's route to the target does not use one. Then the connection is broken with the signal that
makes the VPN's type drop it and reconnect, and must come back: a new tunnel interface,
connected, reaching the target again.

The only change the test makes is that broken connection, which the VPN re-establishes by
itself. The longest wait is for the reconnection: at most RECONNECT_TIMEOUT seconds, the 60 s
longest pause between two attempts to connect plus a margin.

Run as root, with the interpreter netns_vpn is installed in: call_in_vpn() starts its child
with it.

    NETNS_VPN_TEST_TARGET=<address> tests/run_all.sh -s
"""
import ipaddress
import json
import os
import signal
import subprocess
import time

import pytest

from netns_vpn import DEFAULT_STATE_DIR, call_in_vpn, list_vpns

RECONNECT_TIMEOUT = 90


def _ip_json(*args: str) -> list[dict]:
    return json.loads(subprocess.run(['ip', '-j', *args], capture_output=True, text=True,
                                     check=True).stdout or '[]')


def _tunnel(namespace: str) -> dict | None:
    """The namespace's tunnel interface, with its addresses: every interface but lo."""
    links = [link for link in _ip_json('-n', namespace, 'addr', 'show')
             if link['ifname'] != 'lo']
    if len(links) > 1:
        pytest.fail(f'{namespace} has more than one interface besides lo: {links}')
    return links[0] if links else None


def _addresses(link: dict) -> set[str]:
    return {info['local'] for info in link.get('addr_info', [])
            if info.get('scope') != 'link'}


def _status(name: str):
    statuses = [status for status in list_vpns() if status.name == name]
    if not statuses:
        pytest.fail(f'VPN {name} is no longer listed by list_vpns()')
    return statuses[0]


def _ping(name: str, target: str) -> subprocess.CompletedProcess:
    return call_in_vpn(name, subprocess.run, ['ping', '-c', '2', '-W', '2', target],
                       capture_output=True, text=True, timeout=30)


def _break_openvpn(name: str) -> None:
    """SIGUSR1: OpenVPN closes the connection and its tun device, and reconnects."""
    pid = int((DEFAULT_STATE_DIR / name / 'openvpn.pid').read_text().strip())
    os.kill(pid, signal.SIGUSR1)


# How to break a VPN's connection, per VPN type.
_BREAK = {'openvpn': _break_openvpn}


@pytest.fixture(scope='module')
def target() -> str:
    address = os.environ.get('NETNS_VPN_TEST_TARGET')
    if not address:
        pytest.fail('Set NETNS_VPN_TEST_TARGET to a host behind the VPN that answers ping')
    return str(ipaddress.ip_address(address))


@pytest.fixture(scope='module')
def vpn():
    if os.geteuid() != 0:
        pytest.fail('Run as root: VPNs need it')
    vpns = list_vpns()
    if len(vpns) != 1:
        pytest.fail(f'Exactly one VPN must be up on this host, {len(vpns)} are')
    return vpns[0]


def _namespace(vpn) -> str:
    return f'vpn-{vpn.name}'


def test_vpn_is_up(vpn):
    assert vpn.running, f'VPN {vpn.name}: its {vpn.type} tunnel is not running'
    assert vpn.connected, f'VPN {vpn.name}: its tunnel interface is not up'


def test_reaches_target_through_vpn(vpn, target):
    result = _ping(vpn.name, target)
    assert result.returncode == 0, f'{target} not reached through the VPN:\n{result.stdout}'


def test_host_connections_bypass_vpn(vpn, target):
    tunnel = _tunnel(_namespace(vpn))
    assert tunnel is not None, f'{_namespace(vpn)} has no tunnel interface'
    tunnel_addresses = _addresses(tunnel)
    assert tunnel_addresses, f'{tunnel["ifname"]} in {_namespace(vpn)} has no address'

    host_addresses = set().union(*(_addresses(link) for link in _ip_json('addr', 'show')))
    assert not tunnel_addresses & host_addresses, \
        f'The tunnel addresses {tunnel_addresses & host_addresses} are on the host'

    family = '-6' if ipaddress.ip_address(target).version == 6 else '-4'
    routes = _ip_json(family, 'route', 'get', target)
    sources = {route.get('prefsrc') for route in routes}
    assert not sources & tunnel_addresses, \
        f'The host reaches {target} from a tunnel address: {routes}'


def test_reconnects_after_break(vpn, target):
    if vpn.type not in _BREAK:
        pytest.fail(f'The test cannot break a VPN of type {vpn.type}')
    namespace = _namespace(vpn)
    before = _tunnel(namespace)
    assert before is not None, f'{namespace} has no tunnel interface to break'
    assert _ping(vpn.name, target).returncode == 0, 'The VPN did not work before the break'

    _BREAK[vpn.type](vpn.name)

    start = time.monotonic()
    while True:
        after = _tunnel(namespace)
        if after is not None and after['ifindex'] != before['ifindex'] \
                and 'UP' in after.get('flags', []) and _addresses(after):
            break
        if time.monotonic() - start > RECONNECT_TIMEOUT:
            pytest.fail(f'No new tunnel interface up in {namespace} within '
                        f'{RECONNECT_TIMEOUT} s of the break; last seen: {after}')
        time.sleep(1)
    print(f'\nReconnected in {time.monotonic() - start:.0f} s: '
          f'{before["ifname"]} #{before["ifindex"]} replaced by '
          f'{after["ifname"]} #{after["ifindex"]}')

    status = _status(vpn.name)
    assert status.running and status.connected, f'After reconnecting: {status}'
    result = _ping(vpn.name, target)
    assert result.returncode == 0, f'{target} not reached after reconnecting:\n{result.stdout}'
