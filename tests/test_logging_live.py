# SPDX-License-Identifier: AGPL-3.0-only
"""Live test of what call_in_vpn() logs to the netns_vpn logger.

A call through a VPN that is not up is logged at ERROR, with the VPN's name and the exception.
A call that succeeds, and one whose function raises, log nothing: the function's exceptions are
the caller's. The records are captured in memory; nothing is written.

Needs at least one VPN up on this host, and runs as root, with the rest of the suite:

    .venv/bin/python -m pytest tests/test_logging_live.py
"""

import logging
import os
import subprocess

import pytest

from netns_vpn import VpnError, call_in_vpn, list_vpns

_NOT_UP = 'test-not-up'


@pytest.fixture
def records(caplog):
    # The netns_vpn logger does not propagate: caplog's handler is added to it.
    logger = logging.getLogger('netns_vpn')
    logger.addHandler(caplog.handler)
    caplog.set_level(logging.INFO, logger='netns_vpn')
    yield caplog
    logger.removeHandler(caplog.handler)


@pytest.fixture(scope='module')
def vpn_name() -> str:
    if os.geteuid() != 0:
        pytest.fail('Run as root: VPNs need it')
    vpns = list_vpns()
    if not vpns:
        pytest.fail('No VPN is up on this host')
    return vpns[0].name


def _netns_vpn_records(caplog) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.name.startswith('netns_vpn')
    ]


def test_call_to_vpn_not_up_is_logged(records):
    namespaces = subprocess.run(
        ['ip', 'netns', 'list'], capture_output=True, text=True, check=True
    ).stdout.split()
    assert f'vpn-{_NOT_UP}' not in namespaces, f'vpn-{_NOT_UP} must not exist'

    with pytest.raises(VpnError):
        call_in_vpn(_NOT_UP, int, '42', timeout=30)

    logged = _netns_vpn_records(records)
    assert len(logged) == 1, f'One record expected: {logged}'
    record = logged[0]
    assert record.levelno == logging.ERROR
    assert record.vpn == _NOT_UP
    assert record.exc_info and isinstance(record.exc_info[1], VpnError)


def test_successful_call_logs_nothing(records, vpn_name):
    assert call_in_vpn(vpn_name, int, '42', timeout=30) == 42
    assert not _netns_vpn_records(records)


def test_function_exception_logs_nothing(records, vpn_name):
    with pytest.raises(ValueError):
        call_in_vpn(vpn_name, int, 'not a number', timeout=30)
    assert not _netns_vpn_records(records)
