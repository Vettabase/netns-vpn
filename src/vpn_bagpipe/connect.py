# SPDX-License-Identifier: AGPL-3.0-only
"""Open a TCP connection through a VPN, for the caller's own process.

A socket stays in the namespace it was created in, so a new thread
connects in the VPN's namespace. A long-lived connection, such as an SSH
session, then goes through the VPN while the caller stays in its own
namespace. There is no choice of execution method: nothing of the
caller's runs in the thread.

A connection that cannot be opened through the VPN is logged at ERROR.
"""

import logging
import socket
import time

from .config import validate_name
from .errors import VpnCallError, VpnError
from .execution import open_namespace
from .thread_method import run_in_namespace

_log = logging.getLogger(__name__)


def connect_in_vpn(
    name: str, host: str, port: int, timeout: float
) -> socket.socket:
    """Return a TCP socket connected to host:port through VPN name.

    The socket is in blocking mode. Raise OSError or TimeoutError, as
    socket.create_connection() does, when the far end cannot be reached,
    and VpnCallError when the VPN cannot be used.
    """
    validate_name(name)
    port, timeout = int(port), float(timeout)
    deadline = time.monotonic() + timeout
    try:
        with open_namespace(name) as namespace_fd:
            connection = run_in_namespace(
                namespace_fd,
                lambda: socket.create_connection(
                    (host, port), timeout=timeout
                ),
                deadline,
            )
    except TimeoutError as exc:
        raise TimeoutError(
            f'{host}:{port} through VPN {name}: {exc or "timed out"}'
        ) from None
    except OSError as exc:
        raise OSError(f'{host}:{port} through VPN {name}: {exc}') from None
    except VpnError as exc:
        error = VpnCallError(
            f'Cannot connect to {host}:{port} through VPN {name}: {exc}'
        )
        _log.error('%s', error, extra={'vpn': name})
        raise error from None
    connection.settimeout(None)
    return connection
