# SPDX-License-Identifier: AGPL-3.0-only
"""Run VPN tunnels in their own Linux network namespaces.

Python functions are called, and TCP connections opened, through them.
Each VPN type, implemented by a VPN plugin, runs its own kind of tunnel.
"""

import logging

from .call import EXECUTION_METHODS, call_in_vpn
from .config import DEFAULT_STATE_DIR, VpnConfig, load_vpn_config
from .connect import connect_in_vpn
from .errors import VpnCallError, VpnConfigError, VpnError
from .manager import VpnStatus, down, list_vpns, reconcile, up
from .plugins import (
    MATURITIES,
    PluginInfo,
    PluginStatus,
    configure,
    list_plugins,
    load_plugin,
    unload_plugin,
)
from .request import VpnRequest, current_request
from .vpn_type import VpnType

# The application decides where the messages go.
logging.getLogger(__name__).addHandler(logging.NullHandler())

__all__ = [
    'DEFAULT_STATE_DIR',
    'EXECUTION_METHODS',
    'MATURITIES',
    'PluginInfo',
    'PluginStatus',
    'VpnCallError',
    'VpnConfig',
    'VpnConfigError',
    'VpnError',
    'VpnRequest',
    'VpnStatus',
    'VpnType',
    'call_in_vpn',
    'configure',
    'connect_in_vpn',
    'current_request',
    'down',
    'list_plugins',
    'list_vpns',
    'load_plugin',
    'load_vpn_config',
    'reconcile',
    'unload_plugin',
    'up',
]
