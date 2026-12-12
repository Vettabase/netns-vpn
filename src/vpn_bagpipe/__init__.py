# SPDX-License-Identifier: AGPL-3.0-only
"""Run VPN tunnels in their own Linux network namespaces.

Python functions are called, and TCP connections opened, through them.
Each VPN type, implemented by a VPN plugin, runs its own kind of tunnel.
"""

from .call import EXECUTION_METHODS, call_in_vpn
from .config import (
    DEFAULT_STATE_DIR,
    DEFAULT_VPN_DIR,
    VpnConfig,
    load_vpn_configs,
)
from .config_file import CONFIG_FILE
from .connect import connect_in_vpn
from .errors import VpnCallError, VpnConfigError, VpnError
from .log import configure_log
from .manager import VpnStatus, down, list_vpns, reconcile, up
from .plugins import (
    MATURITIES,
    PluginInfo,
    PluginStatus,
    list_plugins,
    load_plugin,
    unload_plugin,
)
from .request import VpnRequest, current_request
from .vpn_type import VpnType

configure_log()

__all__ = [
    'CONFIG_FILE',
    'DEFAULT_STATE_DIR',
    'DEFAULT_VPN_DIR',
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
    'connect_in_vpn',
    'current_request',
    'down',
    'list_plugins',
    'list_vpns',
    'load_plugin',
    'load_vpn_configs',
    'reconcile',
    'unload_plugin',
    'up',
]
