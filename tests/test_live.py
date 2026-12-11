# SPDX-License-Identifier: AGPL-3.0-only
"""Live test of every VPN up on this host.

VPN_BAGPIPE_TEST_TARGETS names, for each VPN, a host behind it that
answers ping:

    VPN_BAGPIPE_TEST_TARGETS='lab=192.168.150.1,office=10.0.0.1'

The VPNs list_vpns() reports must be exactly those. For each:

- it is running and connected, and reaches its target through
  call_in_vpn();
- the host's own connections do not use its tunnel;
- none of its tunnel's addresses is in another VPN's namespace;
- once its VPN plugin's testing.break_connection() breaks it, it
  reconnects with a new tunnel interface and reaches the target again,
  while the other VPNs' tunnels are untouched.

Those broken connections, one VPN at a time, are the only change the
test makes. Each reconnection is awaited up to RECONNECT_TIMEOUT
seconds.

Run as root, with the interpreter vpn_bagpipe is installed in:

    VPN_BAGPIPE_TEST_TARGETS='<vpn>=<address>,...' tests/run_all.sh -s
"""

import importlib
import ipaddress
import json
import os
import subprocess
import time

import pytest

from vpn_bagpipe import DEFAULT_STATE_DIR, call_in_vpn, list_vpns
from vpn_bagpipe.plugins import get_vpn_type

# The 60 s longest pause between attempts to connect, plus a margin.
RECONNECT_TIMEOUT = 90


def _targets() -> dict[str, str]:
    """Return the VPNs to test and their targets."""
    value = os.environ.get('VPN_BAGPIPE_TEST_TARGETS', '')
    if not value.strip():
        raise pytest.UsageError(
            "Set VPN_BAGPIPE_TEST_TARGETS to '<vpn name>=<address>,...', "
            'a host behind each VPN that answers ping'
        )
    targets = {}
    for item in value.split(','):
        name, separator, address = item.strip().partition('=')
        if not separator or not name or name in targets:
            raise pytest.UsageError(
                f'VPN_BAGPIPE_TEST_TARGETS: invalid or repeated {item!r}'
            )
        try:
            targets[name] = str(ipaddress.ip_address(address))
        except ValueError:
            raise pytest.UsageError(
                f'VPN_BAGPIPE_TEST_TARGETS: {address!r} is not an IP address'
            ) from None
    return targets


def pytest_generate_tests(metafunc):
    if 'name' in metafunc.fixturenames:
        metafunc.parametrize('name', sorted(_targets()))


@pytest.fixture(scope='module', autouse=True)
def _root():
    if os.geteuid() != 0:
        pytest.fail('Run as root: VPNs need it')


def _ip_json(*args: str) -> list[dict]:
    return json.loads(
        subprocess.run(
            ['ip', '-j', *args], capture_output=True, text=True, check=True
        ).stdout
        or '[]'
    )


def _namespace(name: str) -> str:
    return f'vpn-{name}'


def _tunnel(name: str) -> dict | None:
    """Return the VPN's tunnel interface: its namespace's one but lo."""
    links = [
        link
        for link in _ip_json('-n', _namespace(name), 'addr', 'show')
        if link['ifname'] != 'lo'
    ]
    if len(links) > 1:
        pytest.fail(
            f'{_namespace(name)} has more than one interface besides lo: '
            f'{links}'
        )
    return links[0] if links else None


def _addresses(link: dict) -> set[str]:
    return {
        info['local']
        for info in link.get('addr_info', [])
        if info.get('scope') != 'link'
    }


def _status(name: str):
    statuses = [status for status in list_vpns() if status.name == name]
    if not statuses:
        pytest.fail(f'VPN {name} is not up')
    return statuses[0]


def _ping(name: str) -> subprocess.CompletedProcess:
    return call_in_vpn(
        name,
        subprocess.run,
        ['ping', '-c', '2', '-W', '2', _targets()[name]],
        capture_output=True,
        text=True,
        timeout=30,
    )


def _others(name: str) -> list[str]:
    return [status.name for status in list_vpns() if status.name != name]


def _break_connection(vpn_type: str):
    """Return the VPN plugin's break_connection()."""
    module = f'{type(get_vpn_type(vpn_type)).__module__}.testing'
    try:
        return importlib.import_module(module).break_connection
    except (ModuleNotFoundError, AttributeError):
        pytest.fail(
            f'Plugin {vpn_type} has no {module}.break_connection(): the '
            'test cannot break its VPNs'
        )


def test_vpns_up_are_the_ones_named():
    up = {status.name for status in list_vpns()}
    named = set(_targets())
    assert up == named, (
        f'Up without a target: {sorted(up - named)}; '
        f'named but not up: {sorted(named - up)}'
    )


def test_vpn_is_up(name):
    status = _status(name)
    assert status.running, (
        f'VPN {name}: its {status.type} tunnel is not running'
    )
    assert status.connected, f'VPN {name}: its tunnel interface is not up'


def test_reaches_target_through_vpn(name):
    result = _ping(name)
    assert result.returncode == 0, (
        f'VPN {name}: {_targets()[name]} not reached:\n{result.stdout}'
    )


def test_host_connections_bypass_vpn(name):
    tunnel = _tunnel(name)
    assert tunnel is not None, f'{_namespace(name)} has no tunnel interface'
    tunnel_addresses = _addresses(tunnel)
    assert tunnel_addresses, (
        f'{tunnel["ifname"]} in {_namespace(name)} has no address'
    )

    host_addresses = set().union(
        *(_addresses(link) for link in _ip_json('addr', 'show'))
    )
    assert not tunnel_addresses & host_addresses, (
        f'VPN {name}: the tunnel addresses '
        f'{tunnel_addresses & host_addresses} are on the host'
    )

    target = _targets()[name]
    family = '-6' if ipaddress.ip_address(target).version == 6 else '-4'
    routes = _ip_json(family, 'route', 'get', target)
    sources = {route.get('prefsrc') for route in routes}
    assert not sources & tunnel_addresses, (
        f'VPN {name}: the host reaches {target} from a tunnel address: '
        f'{routes}'
    )


def test_vpns_are_separate(name):
    tunnel = _tunnel(name)
    assert tunnel is not None, f'{_namespace(name)} has no tunnel interface'
    tunnel_addresses = _addresses(tunnel)
    for other in _others(name):
        other_addresses = set().union(
            *(
                _addresses(link)
                for link in _ip_json('-n', _namespace(other), 'addr', 'show')
            )
        )
        assert not tunnel_addresses & other_addresses, (
            f'VPN {name}: the tunnel addresses '
            f'{tunnel_addresses & other_addresses} are in '
            f'{_namespace(other)}'
        )


def test_reconnects_after_break(name):
    break_connection = _break_connection(_status(name).type)
    before = _tunnel(name)
    assert before is not None, (
        f'{_namespace(name)} has no tunnel interface to break'
    )
    assert _ping(name).returncode == 0, (
        f'VPN {name} did not work before the break'
    )
    others_before = {other: _tunnel(other) for other in _others(name)}

    break_connection(DEFAULT_STATE_DIR / name)

    start = time.monotonic()
    while True:
        after = _tunnel(name)
        if (
            after is not None
            and after['ifindex'] != before['ifindex']
            and 'UP' in after.get('flags', [])
            and _addresses(after)
        ):
            break
        if time.monotonic() - start > RECONNECT_TIMEOUT:
            pytest.fail(
                f'No new tunnel interface up in {_namespace(name)} within '
                f'{RECONNECT_TIMEOUT} s of the break; last seen: {after}'
            )
        time.sleep(1)
    print(
        f'\nVPN {name} reconnected in {time.monotonic() - start:.0f} s: '
        f'{before["ifname"]} #{before["ifindex"]} replaced by '
        f'{after["ifname"]} #{after["ifindex"]}'
    )

    status = _status(name)
    assert status.running and status.connected, (
        f'VPN {name} after reconnecting: {status}'
    )
    result = _ping(name)
    assert result.returncode == 0, (
        f'VPN {name}: {_targets()[name]} not reached after reconnecting:'
        f'\n{result.stdout}'
    )

    for other, other_before in others_before.items():
        other_after = _tunnel(other)
        assert (
            other_after is not None
            and other_before is not None
            and other_after['ifindex'] == other_before['ifindex']
        ), (
            f"Breaking VPN {name} changed VPN {other}'s tunnel: "
            f'{other_before} -> {other_after}'
        )
