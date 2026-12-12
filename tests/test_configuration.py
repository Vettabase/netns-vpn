# SPDX-License-Identifier: AGPL-3.0-only
"""configure(), VpnConfig, and where messages go.

Needs no VPN, and writes nothing.

    .venv/bin/python -m pytest tests/test_configuration.py
"""

import logging
import subprocess
import sys

import pytest

from vpn_bagpipe import (
    VpnConfig,
    VpnConfigError,
    VpnError,
    configure,
    list_plugins,
    load_plugin,
)

pytestmark = pytest.mark.usefixtures('fresh_plugins')

_OPENVPN = 'vettabase.openvpn'
_OVPN = b'client\ndev tun\nremote 192.0.2.1 1194\n'

# Prints the files under /etc/vpn-bagpipe that it tries to open.
_AUDITED_USE = """
import sys
def audit(event, args):
    if event == 'open' and 'etc/vpn-bagpipe' in str(args[0]):
        print(args[0])
sys.addaudithook(audit)
import vpn_bagpipe
vpn_bagpipe.list_plugins()
try:
    vpn_bagpipe.load_plugin('example.none')
except vpn_bagpipe.VpnError:
    pass
"""


def _loaded() -> dict[str, bool]:
    return {status.info.id: status.loaded for status in list_plugins()}


def _config(**changes) -> VpnConfig:
    arguments = {
        'name': 'lab',
        'type': _OPENVPN,
        'settings': {'ping_restart': '30'},
        'files': {'lab.ovpn': _OVPN},
    }
    return VpnConfig(**{**arguments, **changes})


# configure()


def test_every_plugin_is_loaded_by_default():
    assert all(_loaded().values())


def test_configure_loads_the_plugins_listed():
    configure(plugins=[_OPENVPN])
    assert [name for name, loaded in _loaded().items() if loaded] == [_OPENVPN]


def test_configure_with_no_plugin():
    configure(plugins=[])
    assert not any(_loaded().values())
    with pytest.raises(VpnConfigError):
        _config()
    load_plugin(_OPENVPN)
    _config()


@pytest.mark.parametrize('plugins', [['example.none'], _OPENVPN, [42]])
def test_configure_refuses(plugins):
    with pytest.raises(VpnConfigError):
        configure(plugins=plugins)
    # Nothing was configured: the default applies.
    assert all(_loaded().values())


def test_configure_after_the_first_use_is_refused():
    list_plugins()
    with pytest.raises(VpnError, match='loaded already'):
        configure(plugins=[])


# VpnConfig


def test_vpn_config():
    config = _config()
    assert config.namespace == 'vpn-lab'


@pytest.mark.parametrize(
    'changes',
    [
        {'name': '../lab'},
        {'name': ''},
        {'type': 'example.none'},
        {'settings': {'colour': 'red'}},
        {'settings': {'ping_restart': 30}},
        {'files': {}},
        {'files': {'../lab.ovpn': _OVPN}},
        {'files': {'lab.ovpn': _OVPN.decode()}},
    ],
)
def test_vpn_config_refused(changes):
    with pytest.raises(VpnConfigError):
        _config(**changes)


# Messages


def test_messages_go_to_the_application(caplog):
    caplog.set_level(logging.INFO, logger='vpn_bagpipe')
    configure(plugins=[_OPENVPN])
    [record] = caplog.records
    assert record.name.startswith('vpn_bagpipe.')
    assert record.plugin == _OPENVPN


def test_no_configuration_or_log_file_is_opened():
    """And nothing is printed when the application sets no log."""
    result = subprocess.run(
        [sys.executable, '-c', _AUDITED_USE], capture_output=True, text=True
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, '', '')
