# SPDX-License-Identifier: AGPL-3.0-only
"""Fixtures for several suites."""

import pytest

from vpn_bagpipe import plugins


@pytest.fixture
def fresh_plugins():
    """Unload every VPN plugin before and after the test.

    The next use, or configure(), loads them again.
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
