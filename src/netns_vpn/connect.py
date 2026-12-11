# SPDX-License-Identifier: AGPL-3.0-only
"""Open a TCP connection in a VPN's namespace and use it from the caller's own process.

A socket belongs to the namespace it was created in for as long as it exists. A child process
enters the namespace, connects, and passes the connected socket back over a Unix socket pair,
so a long-lived connection, such as an SSH session, goes through the VPN while the caller stays
where it is.

A connection that cannot be opened through the VPN is logged at ERROR to the netns_vpn logger,
with the VPN's name as `vpn`, as call_in_vpn logs a call it cannot make.
"""

import logging
import socket
import subprocess
import sys

from .config import NAMESPACE_PREFIX, validate_name
from .errors import VpnCallError

_log = logging.getLogger(__name__)
# Enough for the longest reason the child sends.
_MESSAGE_SIZE = 4096


def connect_in_vpn(
    name: str, host: str, port: int, timeout: float
) -> socket.socket:
    """A TCP socket connected to host:port through VPN name, in blocking mode.

    Raises OSError, or TimeoutError, as socket.create_connection would when the far end cannot
    be reached, and VpnCallError when the connection cannot be made through the VPN at all.
    """
    validate_name(name)
    parent, child_end = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        try:
            child = subprocess.Popen(
                [
                    sys.executable,
                    '-I',
                    '-m',
                    'netns_vpn._connect',
                    NAMESPACE_PREFIX + name,
                    str(child_end.fileno()),
                    host,
                    str(int(port)),
                    str(float(timeout)),
                ],
                pass_fds=(child_end.fileno(),),
            )
        finally:
            child_end.close()
        # The child's own timeout bounds the connect; this one, a child that never answers.
        parent.settimeout(timeout + 30)
        try:
            message, fds, _flags, _addr = socket.recv_fds(
                parent, _MESSAGE_SIZE, 1
            )
        finally:
            child.wait()
    finally:
        parent.close()
    kind, _, reason = message.decode('utf-8', 'replace').partition(' ')
    if kind == 'ok' and fds:
        return socket.socket(fileno=fds[0])
    for fd in fds:
        socket.socket(fileno=fd).close()
    if kind == 'timeout':
        raise TimeoutError(f'{host}:{port} through VPN {name}: {reason}')
    if kind == 'oserror':
        raise OSError(f'{host}:{port} through VPN {name}: {reason}')
    error = VpnCallError(
        f'Cannot connect to {host}:{port} through VPN {name}: '
        f'{reason or "the child process sent nothing"}'
    )
    _log.error('%s', error, extra={'vpn': name})
    raise error
