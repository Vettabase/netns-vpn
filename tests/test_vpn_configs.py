# SPDX-License-Identifier: AGPL-3.0-only
"""load_vpn_configs(): the VPNs configured in a VPN directory, each with its vpn.cnf and its
[vpn] group, and what it refuses.

Each test builds its VPN directory in its tmp_path; nothing else is written. Run as root: the
directory must be owned by root.

    .venv/bin/python -m pytest tests/test_vpn_configs.py
"""

import os
from pathlib import Path

import pytest

from netns_vpn import VpnConfigError, load_vpn_configs

_OVPN = b'client\ndev tun\nremote 192.0.2.1 1194\n'
_CNF = '[vpn]\ntype = vettabase.openvpn\nping_restart = 30\n'


@pytest.fixture(scope='module', autouse=True)
def _root():
    if os.geteuid() != 0:
        pytest.fail('Run as root: the VPN directory must be owned by root')


@pytest.fixture
def vpn_dir(tmp_path) -> Path:
    """A VPN directory with one VPN, lab: its vpn.cnf and its .ovpn file, all private."""
    root = tmp_path / 'vpn'
    lab = root / 'lab'
    lab.mkdir(parents=True)
    root.chmod(0o700)
    lab.chmod(0o700)
    (lab / 'vpn.cnf').write_text(_CNF)
    (lab / 'lab.ovpn').write_bytes(_OVPN)
    for path in lab.iterdir():
        path.chmod(0o600)
    return root


def test_reads_a_vpn(vpn_dir):
    [config] = load_vpn_configs(vpn_dir)
    assert config.name == 'lab'
    assert config.type == 'vettabase.openvpn'
    assert dict(config.settings) == {'ping_restart': '30'}
    assert dict(config.files) == {'lab.ovpn': _OVPN}


def test_missing_directory_has_no_vpn(tmp_path):
    assert load_vpn_configs(tmp_path / 'none') == []


def test_empty_directory_has_no_vpn(tmp_path):
    root = tmp_path / 'vpn'
    root.mkdir(mode=0o700)
    assert load_vpn_configs(root) == []


def _group_readable_file(vpn_dir):
    (vpn_dir / 'lab' / 'vpn.cnf').chmod(0o640)


def _other_readable_directory(vpn_dir):
    (vpn_dir / 'lab').chmod(0o705)


def _open_vpn_directory(vpn_dir):
    vpn_dir.chmod(0o750)


def _not_owned_by_root(vpn_dir):
    os.chown(vpn_dir / 'lab' / 'lab.ovpn', 65534, -1)


def _symbolic_link(vpn_dir):
    (vpn_dir / 'lab' / 'extra.ovpn').symlink_to(vpn_dir / 'lab' / 'lab.ovpn')


def _file_beside_the_vpns(vpn_dir):
    path = vpn_dir / 'stray'
    path.write_text('')
    path.chmod(0o600)


def _no_vpn_cnf(vpn_dir):
    (vpn_dir / 'lab' / 'vpn.cnf').unlink()


def _no_type(vpn_dir):
    (vpn_dir / 'lab' / 'vpn.cnf').write_text('[vpn]\nping_restart = 30\n')


def _second_group(vpn_dir):
    (vpn_dir / 'lab' / 'vpn.cnf').write_text(_CNF + '[other]\nkey = value\n')


def _not_an_ini_file(vpn_dir):
    (vpn_dir / 'lab' / 'vpn.cnf').write_text('type = vettabase.openvpn\n')


def _unknown_type(vpn_dir):
    (vpn_dir / 'lab' / 'vpn.cnf').write_text('[vpn]\ntype = example.none\n')


def _setting_the_plugin_refuses(vpn_dir):
    (vpn_dir / 'lab' / 'vpn.cnf').write_text(_CNF + 'colour = red\n')


@pytest.mark.parametrize(
    'change',
    [
        _group_readable_file,
        _other_readable_directory,
        _open_vpn_directory,
        _not_owned_by_root,
        _symbolic_link,
        _file_beside_the_vpns,
        _no_vpn_cnf,
        _no_type,
        _second_group,
        _not_an_ini_file,
        _unknown_type,
        _setting_the_plugin_refuses,
    ],
    ids=lambda change: change.__name__.lstrip('_'),
)
def test_refused(vpn_dir, change):
    change(vpn_dir)
    with pytest.raises(VpnConfigError):
        load_vpn_configs(vpn_dir)
