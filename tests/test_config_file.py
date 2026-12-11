# SPDX-License-Identifier: AGPL-3.0-only
"""The configuration file: its [log] and [plugins] groups, and what it refuses.

Each test writes its configuration file in its tmp_path, which conftest.py makes CONFIG_FILE;
the log files go there too. Nothing else is written.

    .venv/bin/python -m pytest tests/test_config_file.py
"""

import json
import logging
from logging.handlers import RotatingFileHandler

import pytest

from netns_vpn import VpnConfigError, config_file, list_plugins
from netns_vpn.log import configure_log

_OPENVPN = 'vettabase.openvpn'


def _configure(text: str) -> None:
    config_file.CONFIG_FILE.write_text(text)
    configure_log()


def _handler() -> RotatingFileHandler:
    """The log file's handler; pytest adds its own capture handlers beside it."""
    handlers = [
        handler
        for handler in logging.getLogger('netns_vpn').handlers
        if isinstance(handler, RotatingFileHandler)
    ]
    assert len(handlers) == 1, f'One log file handler expected: {handlers}'
    return handlers[0]


def _lines(path) -> list[dict]:
    return (
        [json.loads(line) for line in path.read_text().splitlines()]
        if path.exists()
        else []
    )


def _log_one_of_each() -> None:
    logger = logging.getLogger('netns_vpn.test')
    logger.info('a note')
    logger.warning('a warning')
    logger.error('an error')


def test_log_defaults(tmp_path):
    handler = _handler()
    assert handler.baseFilename == str(tmp_path / 'log' / 'netns-vpn.err')
    assert handler.maxBytes == 10485760
    assert handler.backupCount == 10
    assert logging.getLogger('netns_vpn').level == logging.INFO
    assert not (tmp_path / 'log').exists(), 'Configuring the log wrote a file'

    _log_one_of_each()
    assert [
        line['level'] for line in _lines(tmp_path / 'log' / 'netns-vpn.err')
    ] == ['NOTE', 'WARNING', 'ERROR']


def test_log_file_relative_to_config_file(tmp_path):
    _configure('[log]\nfile = custom/a.err\n')
    assert _handler().baseFilename == str(tmp_path / 'custom' / 'a.err')


def test_log_file_absolute(tmp_path):
    _configure(f'[log]\nfile = {tmp_path / "elsewhere" / "b.err"}\n')
    assert _handler().baseFilename == str(tmp_path / 'elsewhere' / 'b.err')


@pytest.mark.parametrize(
    'level, written',
    [
        ('NOTE', ['NOTE', 'WARNING', 'ERROR']),
        ('WARNING', ['WARNING', 'ERROR']),
        ('ERROR', ['ERROR']),
        ('warning', ['WARNING', 'ERROR']),
    ],
)
def test_log_level(tmp_path, level, written):
    _configure(f'[log]\nfile = x.err\nlevel = {level}\n')
    _log_one_of_each()
    assert [line['level'] for line in _lines(tmp_path / 'x.err')] == written


def test_log_line(tmp_path):
    _configure('[log]\nfile = x.err\n')
    logger = logging.getLogger('netns_vpn.test')
    logger.info('plain')
    logger.warning('about a VPN', extra={'vpn': 'lab'})
    logger.info('about a plugin', extra={'plugin': _OPENVPN})
    try:
        raise ValueError('boom')
    except ValueError:
        logger.exception('failed')

    plain, vpn, plugin, failure = _lines(tmp_path / 'x.err')
    assert set(plain) == {'time', 'level', 'logger', 'message'}
    assert plain['logger'] == 'netns_vpn.test' and plain['message'] == 'plain'
    assert plain['time'].endswith('+00:00'), f'Not UTC: {plain["time"]}'
    assert vpn['vpn'] == 'lab' and 'plugin' not in vpn
    assert plugin['plugin'] == _OPENVPN and 'vpn' not in plugin
    assert failure['level'] == 'ERROR'
    assert 'ValueError: boom' in failure['exception']


def test_log_rotation(tmp_path):
    _configure('[log]\nfile = x.err\nmax_bytes = 300\nbackup_count = 2\n')
    logger = logging.getLogger('netns_vpn.test')
    for number in range(20):
        logger.warning('line %d', number)
    assert sorted(
        path.name for path in tmp_path.iterdir() if path.name.startswith('x')
    ) == ['x-err.00001', 'x-err.00002', 'x.err']
    newest_old = _lines(tmp_path / 'x-err.00001')
    current = _lines(tmp_path / 'x.err')
    assert current[-1]['message'] == 'line 19'
    assert (
        newest_old[-1]['message']
        == f'line {int(current[0]["message"].split()[1]) - 1}'
    )


@pytest.mark.parametrize(
    'text',
    [
        '[log]\nlevel = INFO\n',
        '[log]\nmax_bytes = 0\n',
        '[log]\nbackup_count = -1\n',
        '[log]\nmax_bytes = many\n',
        '[log]\ncolour = red\n',
        '[logs]\nfile = x.err\n',
        'file = x.err\n',
    ],
)
def test_log_refused(text):
    with pytest.raises(VpnConfigError):
        _configure(text)


@pytest.mark.usefixtures('fresh_plugins')
@pytest.mark.parametrize(
    'text, loaded',
    [
        ('', True),
        ('[plugins]\n', True),
        (f'[plugins]\nload = {_OPENVPN}\n', True),
        (f'[plugins]\nload = , {_OPENVPN} ,\n', True),
        ('[plugins]\nload =\n', False),
    ],
)
def test_plugins_load(text, loaded):
    config_file.CONFIG_FILE.write_text(text)
    statuses = {status.info.id: status.loaded for status in list_plugins()}
    assert statuses[_OPENVPN] is loaded


@pytest.mark.usefixtures('fresh_plugins')
@pytest.mark.parametrize(
    'text',
    [
        '[plugins]\nload = example.none\n',
        '[plugins]\nunload = vettabase.openvpn\n',
    ],
)
def test_plugins_refused(text):
    config_file.CONFIG_FILE.write_text(text)
    with pytest.raises(VpnConfigError):
        list_plugins()
