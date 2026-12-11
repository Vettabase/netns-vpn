# SPDX-License-Identifier: AGPL-3.0-only
"""VPN plugins: their metadata, the checks a VPN plugin's files must pass, and loading and
unloading at runtime, while VPNs of the VPN plugin's type are being brought up or have a
directory.

The state directory and the VPN plugin directories the tests build are in each test's tmp_path; the
only command run is `ip netns list`, which reads. Nothing else is written, and no VPN of the
host is touched. Run as root: a test changes a file's owner.

    .venv/bin/python -m pytest tests/test_plugins.py
"""

import json
import os
import subprocess
import sys
import threading
import time
import tomllib
import uuid
from pathlib import Path

import pytest

from netns_vpn import (
    MATURITIES,
    VpnConfig,
    VpnConfigError,
    VpnError,
    list_plugins,
    load_plugin,
    plugins,
    reconcile,
    unload_plugin,
    up,
)
from netns_vpn.plugins import vpn_type_to_bring_up

pytestmark = pytest.mark.usefixtures('fresh_plugins')

_OPENVPN = 'vettabase.openvpn'
_OVPN = b'client\ndev tun\nremote 192.0.2.1 1194\n'
_WAIT = 10


@pytest.fixture(scope='module', autouse=True)
def _root():
    if os.geteuid() != 0:
        pytest.fail("Run as root: a test changes a file's owner")


def _status(plugin_id: str):
    [status] = [
        status for status in list_plugins() if status.info.id == plugin_id
    ]
    return status


def _config(name: str = 'lab') -> VpnConfig:
    return VpnConfig(name=name, type=_OPENVPN, files={f'{name}.ovpn': _OVPN})


def _log_messages(tmp_path: Path) -> list[str]:
    path = tmp_path / 'log' / 'netns-vpn.err'
    return [
        json.loads(line)['message'] for line in path.read_text().splitlines()
    ]


def _wait_for(condition, what: str) -> None:
    deadline = time.monotonic() + _WAIT
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail(f'Not within {_WAIT} s: {what}')
        time.sleep(0.05)


def _namespaces() -> list[str]:
    return subprocess.run(
        ['ip', 'netns', 'list'], capture_output=True, text=True, check=True
    ).stdout.split()


# Metadata


def test_lists_the_metadata_of_the_bundled_plugin():
    status = _status(_OPENVPN)
    assert status.loaded
    info = status.info
    with (info.directory / 'plugin.toml').open('rb') as file:
        expected = tomllib.load(file)
    for key in (
        'id',
        'name',
        'description',
        'version',
        'author',
        'license',
        'maturity',
    ):
        assert getattr(info, key) == expected[key], key
    assert dict(info.links) == expected['links']
    assert info.maturity in MATURITIES


def _plugin_dir(tmp_path: Path, toml: str | None) -> Path:
    directory = tmp_path / 'example'
    directory.mkdir(mode=0o755)
    if toml is not None:
        (directory / 'plugin.toml').write_text(toml)
    return directory


def test_metadata_only_id_required(tmp_path):
    info = plugins._read_metadata(
        _plugin_dir(tmp_path, 'id = "example.min"\n')
    )
    assert info.id == 'example.min'
    assert (
        info.name,
        info.description,
        info.version,
        info.author,
        info.license,
        info.maturity,
    ) == ('', '', '', '', '', '')
    assert dict(info.links) == {}


@pytest.mark.parametrize('maturity', MATURITIES)
def test_metadata_maturities(tmp_path, maturity):
    info = plugins._read_metadata(
        _plugin_dir(tmp_path, f'id = "example.x"\nmaturity = "{maturity}"\n')
    )
    assert info.maturity == maturity


@pytest.mark.parametrize(
    'toml',
    [
        None,
        'name = "no id"\n',
        'id = "has a space"\n',
        'id = 42\n',
        'id = "example.x"\nmaturity = "beta"\n',
        'id = "example.x"\nversion = 1\n',
        'id = "example.x"\nlinks = "https://example.com"\n',
        'id = "example.x"\n[links]\nsource = 1\n',
        'id = "example.x"\nhomepage = "https://example.com"\n',
        'id = "example.x\n',
    ],
    ids=[
        'no plugin.toml',
        'no id',
        'invalid id',
        'id not a string',
        'unknown maturity',
        'version not a string',
        'links not a table',
        'link not a string',
        'unknown key',
        'not TOML',
    ],
)
def test_metadata_refused(tmp_path, toml):
    with pytest.raises(VpnError):
        plugins._read_metadata(_plugin_dir(tmp_path, toml))


# The checks before a VPN plugin's code is loaded


@pytest.fixture
def trusted_plugin(tmp_path) -> Path:
    """A VPN plugin directory that passes the checks: a subdirectory, files, nothing writable by
    group or others.
    """
    directory = tmp_path / 'example'
    (directory / 'sub').mkdir(parents=True)
    for path in (directory, directory / 'sub'):
        path.chmod(0o755)
    for path in (directory / '__init__.py', directory / 'sub' / 'module.py'):
        path.write_text('')
        path.chmod(0o644)
    return directory


def test_trusted_plugin_passes(trusted_plugin):
    plugins._check_trusted(trusted_plugin)


@pytest.mark.parametrize(
    'change',
    [
        lambda d: (d / '__init__.py').chmod(0o664),
        lambda d: (d / 'sub' / 'module.py').chmod(0o646),
        lambda d: (d / 'sub').chmod(0o775),
        lambda d: d.chmod(0o757),
        lambda d: os.chown(d / 'sub' / 'module.py', 65534, -1),
        lambda d: (d / 'sub' / 'link.py').symlink_to(d / '__init__.py'),
        lambda d: (d / 'linked').symlink_to(d / 'sub'),
    ],
    ids=[
        'group-writable file',
        'other-writable file',
        'group-writable directory',
        'other-writable plugin directory',
        'owned by another user',
        'symbolic link to a file',
        'symbolic link to a directory',
    ],
)
def test_untrusted_plugin_refused(trusted_plugin, change):
    change(trusted_plugin)
    with pytest.raises(VpnError):
        plugins._check_trusted(trusted_plugin)


# Loading and unloading


def test_unload_and_load_again(tmp_path):
    module = type(plugins.get_vpn_type(_OPENVPN)).__module__
    unload_plugin(_OPENVPN, tmp_path / 'state')
    assert not _status(_OPENVPN).loaded
    assert module not in sys.modules
    with pytest.raises(VpnConfigError):
        _config()

    load_plugin(_OPENVPN)
    assert _status(_OPENVPN).loaded
    _config()
    assert _log_messages(tmp_path)[-2:] == [
        f'Plugin {_OPENVPN}: unloaded',
        f'Plugin {_OPENVPN}: loaded, version {_status(_OPENVPN).info.version}, from '
        f'{_status(_OPENVPN).info.directory}',
    ]


def test_load_and_unload_twice(tmp_path):
    load_plugin(_OPENVPN)
    assert _status(_OPENVPN).loaded
    unload_plugin(_OPENVPN, tmp_path / 'state')
    unload_plugin(_OPENVPN, tmp_path / 'state')
    assert not _status(_OPENVPN).loaded
    assert _log_messages(tmp_path)[-1] == f'Plugin {_OPENVPN}: not loaded'


def test_unknown_plugin_refused(tmp_path):
    with pytest.raises(VpnError):
        load_plugin('example.none')
    with pytest.raises(VpnError):
        unload_plugin('example.none', tmp_path / 'state')


def test_unloading_waits_for_vpns_being_brought_up_and_skips_new_ones(
    tmp_path,
):
    state_dir = tmp_path / 'state'
    held, release = threading.Event(), threading.Event()

    def bring_up():
        with vpn_type_to_bring_up(_OPENVPN) as vpn_type:
            assert vpn_type is not None
            held.set()
            release.wait(_WAIT)

    bringing_up = threading.Thread(target=bring_up)
    bringing_up.start()
    try:
        assert held.wait(_WAIT), 'The VPN type was not given to bring a VPN up'
        unloading = threading.Thread(
            target=unload_plugin, args=(_OPENVPN, state_dir)
        )
        unloading.start()
        _wait_for(
            lambda: _OPENVPN in plugins._unloading, 'the unloading started'
        )
        time.sleep(0.2)
        assert unloading.is_alive(), (
            'Unloading did not wait for the VPN being brought up'
        )
        assert _status(_OPENVPN).loaded

        with vpn_type_to_bring_up(_OPENVPN) as vpn_type:
            assert vpn_type is None
        up(_config(), state_dir)
        reconcile([_config()], state_dir)
        assert not state_dir.exists(), (
            'A VPN was brought up while its plugin was unloading'
        )
    finally:
        release.set()
        bringing_up.join(_WAIT)
    unloading.join(_WAIT)
    assert not unloading.is_alive()
    assert not _status(_OPENVPN).loaded

    messages = _log_messages(tmp_path)
    assert (
        f'VPN lab: not brought up, since plugin {_OPENVPN} is being unloaded'
        in messages
    )
    assert (
        f'VPN lab: not reconciled, since plugin {_OPENVPN} is being unloaded'
        in messages
    )
    assert messages[-1] == f'Plugin {_OPENVPN}: unloaded'


def test_unloading_takes_down_the_vpns_of_its_type(tmp_path):
    """Two VPN directories, with no namespace and no tunnel: one of the VPN plugin's type, taken
    down, and one of another type, kept.
    """
    name = f'test-{uuid.uuid4().hex[:12]}'
    assert f'vpn-{name}' not in _namespaces(), f'vpn-{name} must not exist'
    state_dir = tmp_path / 'state'
    for vpn, vpn_type in ((name, _OPENVPN), ('other', 'example.other')):
        (state_dir / vpn).mkdir(parents=True)
        (state_dir / vpn / 'type').write_text(vpn_type)

    unload_plugin(_OPENVPN, state_dir)

    assert not (state_dir / name).exists()
    assert (state_dir / 'other').is_dir()
    assert not _status(_OPENVPN).loaded
    assert _log_messages(tmp_path)[-2:] == [
        f'VPN {name}: down, since plugin {_OPENVPN} is being unloaded',
        f'Plugin {_OPENVPN}: unloaded',
    ]
