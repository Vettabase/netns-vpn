# SPDX-License-Identifier: AGPL-3.0-only
"""Run VPN tunnels in their own Linux network namespaces, and call Python functions through
them. Each VPN type runs its own kind of tunnel."""

from .call import call_in_vpn
from .config import VpnConfig
from .errors import VpnCallError, VpnConfigError, VpnError
from .manager import DEFAULT_STATE_DIR, VpnStatus, down, list_vpns, reconcile, up
from .vpn_types import VPN_TYPES

__all__ = [
    'DEFAULT_STATE_DIR', 'VPN_TYPES', 'VpnCallError', 'VpnConfig', 'VpnConfigError', 'VpnError',
    'VpnStatus', 'call_in_vpn', 'down', 'list_vpns', 'reconcile', 'up',
]
