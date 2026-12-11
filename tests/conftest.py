# SPDX-License-Identifier: AGPL-3.0-only
"""Fixtures for every suite.

CONFIG_FILE is in each test's tmp_path, absent unless the test writes
it, so the log goes there too and /etc/vpn-bagpipe is never touched.
"""

import logging

import pytest

from vpn_bagpipe import config_file, plugins
from vpn_bagpipe.log import configure_log


@pytest.fixture(autouse=True)
def _config_file_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(
        config_file, 'CONFIG_FILE', tmp_path / 'vpn-bagpipe.cnf'
    )
    configure_log()
    yield
    logger = logging.getLogger('vpn_bagpipe')
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()


@pytest.fixture
def fresh_plugins():
    """Unload every VPN plugin before and after the test.

    The next use loads them again, as CONFIG_FILE then says.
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
