# SPDX-License-Identifier: AGPL-3.0-only
"""Fixtures for every suite.

Each test reads the configuration file from its own tmp_path, where there is none unless the
test writes one: the netns_vpn logger writes under tmp_path, and the host's
/etc/netns-vpn is never read or written.
"""

import logging

import pytest

from netns_vpn import config_file, plugins
from netns_vpn.log import configure_log


@pytest.fixture(autouse=True)
def _config_file_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(config_file, 'CONFIG_FILE', tmp_path / 'netns-vpn.cnf')
    configure_log()
    yield
    logger = logging.getLogger('netns_vpn')
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()


@pytest.fixture
def fresh_plugins():
    """No VPN plugin loaded, before and after the test: the next use loads them again, as the
    configuration file then in place says.
    """

    def reset():
        with plugins._lock:
            for loaded in plugins._loaded.values():
                plugins._forget_modules(loaded.module)
            plugins._loaded.clear()
            plugins._started = False

    reset()
    yield
    reset()
