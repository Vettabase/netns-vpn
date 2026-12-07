# SPDX-License-Identifier: AGPL-3.0-only
"""Run OpenVPN tunnels in their own Linux network namespaces, and call Python functions through
them."""

from .call import call_in_vpn
from .config import DEFAULT_PING_RESTART, VpnConfig
from .errors import VpnCallError, VpnConfigError, VpnError
from .manager import DEFAULT_STATE_DIR, VpnStatus, down, list_vpns, reconcile, up

__all__ = [
    'DEFAULT_PING_RESTART', 'DEFAULT_STATE_DIR', 'VpnCallError', 'VpnConfig', 'VpnConfigError', 'VpnError', 'VpnStatus',
    'call_in_vpn', 'down', 'list_vpns', 'reconcile', 'up',
]
