# SPDX-License-Identifier: AGPL-3.0-only
"""Exceptions raised by vpn_bagpipe."""


class VpnError(Exception):
    """A VPN cannot be brought up, taken down or used."""


class VpnConfigError(VpnError):
    """The configuration passed for a VPN is not valid."""


class VpnCallError(VpnError):
    """A call through a VPN failed outside the called function.

    Also raised when the function's exception cannot be sent back.
    """
