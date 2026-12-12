# SPDX-License-Identifier: AGPL-3.0-only
"""configure(), VpnConfig, load_vpn_config(), and where messages go.

Needs no VPN, and writes in tmp_path only. Run as root: the files that
load_vpn_config() reads must be owned by root.

    .venv/bin/python -m pytest tests/test_configuration.py
"""

import logging
import os
import subprocess
import sys
import traceback
from pathlib import Path

import pytest

from vpn_bagpipe import (
    VpnConfig,
    VpnConfigError,
    VpnError,
    configure,
    list_plugins,
    load_plugin,
    load_vpn_config,
)
from vpn_bagpipe.plugins import get_vpn_type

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


# load_vpn_config()

_CNF = '[vpn]\ntype = vettabase.openvpn\nping_restart = 30\n'


@pytest.fixture
def cnf(tmp_path) -> Path:
    """Return the configuration file of a VPN, lab."""
    if os.geteuid() != 0:
        pytest.fail('Run as root: the files must be owned by root')
    directory = tmp_path / 'lab'
    directory.mkdir(mode=0o700)
    (directory / 'vpn.cnf').write_text(_CNF)
    (directory / 'lab.ovpn').write_bytes(_OVPN)
    for path in directory.iterdir():
        path.chmod(0o600)
    return directory / 'vpn.cnf'


def test_load_vpn_config(cnf):
    assert load_vpn_config(cnf) == _config()


def test_load_vpn_config_relative_path(cnf, monkeypatch):
    monkeypatch.chdir(cnf.parent)
    assert load_vpn_config('vpn.cnf') == _config()


def _other_file_readable_by_group(cnf):
    (cnf.parent / 'lab.ovpn').chmod(0o640)


def _symbolic_link(cnf):
    (cnf.parent / 'ca.crt').symlink_to(cnf.parent / 'lab.ovpn')


@pytest.mark.parametrize(
    'change',
    [
        lambda cnf: cnf.chmod(0o640),
        lambda cnf: cnf.parent.chmod(0o705),
        _other_file_readable_by_group,
        lambda cnf: os.chown(cnf.parent / 'lab.ovpn', 65534, -1),
        _symbolic_link,
        lambda cnf: (cnf.parent / 'directory').mkdir(mode=0o700),
        lambda cnf: cnf.unlink(),
        lambda cnf: cnf.write_text('[vpn]\nping_restart = 30\n'),
        lambda cnf: cnf.write_text(_CNF + '[other]\nkey = value\n'),
        lambda cnf: cnf.write_text('type = vettabase.openvpn\n'),
        lambda cnf: cnf.write_bytes(b'[vpn]\ntype = \xff\n'),
        lambda cnf: cnf.write_text('[vpn]\ntype = example.none\n'),
        lambda cnf: cnf.write_text(_CNF + 'colour = red\n'),
    ],
    ids=[
        'file readable by group',
        'directory accessible to others',
        'other file readable by group',
        'other file of another user',
        'symbolic link',
        'subdirectory',
        'no file',
        'no type',
        'second group',
        'no group',
        'not text',
        'unknown type',
        'setting the plugin refuses',
    ],
)
def test_load_vpn_config_refused(cnf, change):
    change(cnf)
    with pytest.raises(VpnConfigError):
        load_vpn_config(cnf)


def test_load_vpn_config_names_the_vpn_after_its_directory(cnf):
    directory = cnf.parent.rename(cnf.parent.with_name('office'))
    assert load_vpn_config(directory / 'vpn.cnf').name == 'office'


def test_load_vpn_config_invalid_vpn_name(cnf):
    directory = cnf.parent.rename(cnf.parent.with_name('my office'))
    with pytest.raises(VpnConfigError, match='Invalid VPN name'):
        load_vpn_config(directory / 'vpn.cnf')


def test_load_vpn_config_any_file_name(cnf):
    path = cnf.rename(cnf.with_name('settings.ini'))
    assert load_vpn_config(path) == _config()


@pytest.mark.parametrize(
    'password', ['a%b%%c', 'a;b #c', 'a\'b"c\\d', 'a=b:c', '[a]&b!', 'é€']
)
def test_load_vpn_config_special_characters(cnf, password):
    cnf.write_text(f'{_CNF}username = u\npassword = {password}\n')
    assert load_vpn_config(cnf).settings['password'] == password


@pytest.mark.parametrize(
    'text',
    [
        '[vpn]\ntype = vettabase.openvpn\npassword S3cret\n',
        'password = S3cret\n',
        _CNF + 'password = S3cret\npassword = S3cret\n',
        _CNF + 'password = S3cret\n',
    ],
    ids=['no equals sign', 'no group', 'repeated option', 'no username'],
)
def test_load_vpn_config_error_does_not_show_credentials(cnf, text):
    cnf.write_text(text)
    with pytest.raises(VpnConfigError) as error:
        load_vpn_config(cnf)
    shown = ''.join(traceback.format_exception(error.value))
    assert 'S3cret' not in shown


def test_load_vpn_config_of_a_plugin_not_configured(cnf):
    configure(plugins=[])
    with pytest.raises(VpnConfigError, match='Unknown VPN type'):
        load_vpn_config(cnf)


def test_what_is_in_the_files_reaches_openvpn(cnf):
    """What the VPN plugin writes for OpenVPN, without starting it."""
    cnf.write_text(_CNF + 'username = u\npassword = p\nkey_passphrase = k\n')
    (cnf.parent / 'lab.ovpn').write_bytes(_OVPN + b'ca ca.crt\n')
    (cnf.parent / 'ca.crt').write_bytes(b'certificate')
    (cnf.parent / 'ca.crt').chmod(0o600)

    config = load_vpn_config(cnf)
    vpn_dir = Path('/state/lab')
    files = get_vpn_type(config.type).render(config, vpn_dir)

    assert files['auth'] == b'u\np\n'
    assert files['askpass'] == b'k\n'
    assert files['files/ca.crt'] == b'certificate'
    openvpn = files['openvpn.conf'].decode().splitlines()
    for line in (
        'remote 192.0.2.1 1194',
        'ping-restart 30',
        f'ca {vpn_dir}/files/ca.crt',
        f'auth-user-pass {vpn_dir}/auth',
        f'askpass {vpn_dir}/askpass',
    ):
        assert line in openvpn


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
