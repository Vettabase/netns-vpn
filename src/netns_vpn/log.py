# SPDX-License-Identifier: AGPL-3.0-only
"""The netns_vpn logger's file, set up from the configuration file's [log] group when the
package is imported.

One JSON object per line: time (UTC), level (NOTE, WARNING or ERROR), logger, message, vpn
when the record concerns one VPN, plugin when it concerns one plugin, and exception with its
traceback. A relative path is relative to the configuration file's directory. The file and its
directory are created when the first record is written. The file is rotated by size, and the
old files are renamed <name>-<extension>.00001, the newest, .00002 and so on.
"""

import datetime
import json
import logging
import os
from logging.handlers import RotatingFileHandler

from . import config_file
from .errors import VpnConfigError

_GROUP = 'log'

# netns-vpn logs at the standard levels; NOTE is INFO.
_LEVELS = {
    'NOTE': logging.INFO,
    'WARNING': logging.WARNING,
    'ERROR': logging.ERROR,
}
_LEVEL_NAMES = {number: name for name, number in _LEVELS.items()}

_DEFAULT_FILE = 'log/netns-vpn.err'
_DEFAULT_LEVEL = 'NOTE'
_DEFAULT_MAX_BYTES = 10485760
_DEFAULT_BACKUP_COUNT = 10


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            'time': datetime.datetime.fromtimestamp(
                record.created, datetime.UTC
            ).isoformat(timespec='milliseconds'),
            'level': _LEVEL_NAMES.get(record.levelno, record.levelname),
            'logger': record.name,
            'message': record.getMessage(),
        }
        for key in ('vpn', 'plugin'):
            value = getattr(record, key, None)
            if value is not None:
                entry[key] = value
        if record.exc_info:
            entry['exception'] = self.formatException(record.exc_info)
        return json.dumps(entry)


class _Handler(RotatingFileHandler):
    """Opens the file, creating its directory, when the first record is written: importing the
    package writes nothing.
    """

    def _open(self):
        os.makedirs(os.path.dirname(self.baseFilename), exist_ok=True)
        return super()._open()


def _rotated_name(default_name: str) -> str:
    """netns-vpn.err.1, as the handler names it, becomes netns-vpn-err.00001."""
    base, _, number = default_name.rpartition('.')
    directory, file_name = os.path.split(base)
    stem, dot, extension = file_name.rpartition('.')
    if dot and stem:
        file_name = f'{stem}-{extension}'
    return os.path.join(directory, f'{file_name}.{int(number):05d}')


def configure_log() -> None:
    """Send the netns_vpn logger's records to the file [log] names, replacing its handlers."""
    parser = config_file.read_config_file()
    path = parser.get(_GROUP, 'file', fallback=_DEFAULT_FILE)
    level_name = parser.get(_GROUP, 'level', fallback=_DEFAULT_LEVEL).upper()
    if level_name not in _LEVELS:
        raise VpnConfigError(
            f'{config_file.CONFIG_FILE}: [{_GROUP}] level is one of '
            f'{", ".join(_LEVELS)}, not {level_name!r}'
        )
    try:
        max_bytes = parser.getint(
            _GROUP, 'max_bytes', fallback=_DEFAULT_MAX_BYTES
        )
        backup_count = parser.getint(
            _GROUP, 'backup_count', fallback=_DEFAULT_BACKUP_COUNT
        )
    except ValueError:
        raise VpnConfigError(
            f'{config_file.CONFIG_FILE}: [{_GROUP}] max_bytes and '
            'backup_count are integers'
        ) from None
    if max_bytes < 1 or backup_count < 1:
        raise VpnConfigError(
            f'{config_file.CONFIG_FILE}: [{_GROUP}] max_bytes and '
            'backup_count are positive'
        )

    handler = _Handler(
        config_file.CONFIG_FILE.parent / path,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding='utf-8',
        delay=True,
    )
    handler.namer = _rotated_name
    handler.setFormatter(_JsonFormatter())

    logger = logging.getLogger(__package__)
    for old in list(logger.handlers):
        logger.removeHandler(old)
        old.close()
    logger.addHandler(handler)
    logger.setLevel(_LEVELS[level_name])
    logger.propagate = False
