# SPDX-License-Identifier: AGPL-3.0-only
"""Open a TCP connection through a VPN, for the caller's own process.

A socket stays in the namespace it was created in, so a child process,
vpn_bagpipe._connect, connects in the VPN's namespace and passes the
socket back. A long-lived connection, such as an SSH session, then goes
through the VPN while the caller stays in its own namespace.

A connection that cannot be opened through the VPN is logged at ERROR.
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
    """Return a TCP socket connected to host:port through VPN name.

    The socket is in blocking mode. Raise OSError or TimeoutError, as
    socket.create_connection() does, when the far end cannot be reached,
    and VpnCallError when the VPN cannot be used.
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
                    'vpn_bagpipe._connect',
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
        # The child's timeout bounds the connect; this one, a child
        # that never answers.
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
