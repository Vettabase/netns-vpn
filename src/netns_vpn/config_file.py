# SPDX-License-Identifier: AGPL-3.0-only
"""netns-vpn's configuration file, CONFIG_FILE: the [plugins] and [log] groups.

Without the file, a group or an option, the defaults apply. Any other group or option is
refused.
"""

import configparser
from pathlib import Path

from .errors import VpnConfigError

CONFIG_FILE = Path('/etc/netns-vpn/netns-vpn.cnf')

_OPTIONS = {
    'plugins': {'load'},
    'log': {'file', 'level', 'max_bytes', 'backup_count'},
}


def read_config_file() -> configparser.ConfigParser:
    """CONFIG_FILE's groups and options; none when it does not exist."""
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with CONFIG_FILE.open() as file:
            parser.read_file(file)
    except FileNotFoundError:
        return parser
    except configparser.Error as exc:
        raise VpnConfigError(f'{CONFIG_FILE}: {exc}') from None
    for group in parser.sections():
        if group not in _OPTIONS:
            raise VpnConfigError(f'{CONFIG_FILE}: unknown group [{group}]')
        unknown = set(parser[group]) - _OPTIONS[group]
        if unknown:
            raise VpnConfigError(
                f'{CONFIG_FILE}: unknown [{group}] options: '
                f'{", ".join(sorted(unknown))}'
            )
    return parser
