# SPDX-License-Identifier: AGPL-3.0-only
"""The request a function called through a VPN belongs to.

The function gets it from current_request(), whichever the execution
method. With it, the function learns the time it has left and registers
its connections, which are shut down at the timeout or when it ends.
"""

import contextlib
import os
import socket
import stat
import threading
import time
from contextvars import ContextVar

_current: ContextVar['VpnRequest | None'] = ContextVar(
    'vpn_bagpipe_request', default=None
)


class VpnRequest:
    """One call through a VPN. vpn is the VPN's name."""

    def __init__(self, vpn: str, deadline: float | None):
        """Set deadline: a time.monotonic() value, None for none."""
        self.vpn = vpn
        self._deadline = deadline
        self._over = False
        self._lock = threading.Lock()
        # Each registered connection's descriptor and inode. The inode
        # tells whether the descriptor still is that connection: TLS
        # moves it to another object, and a closed one's is reused.
        self._connections: dict[int, int] = {}

    @property
    def timed_out(self) -> bool:
        """Whether the timeout was exceeded, or the caller gave up."""
        return self._over or (
            self._deadline is not None and time.monotonic() >= self._deadline
        )

    def remaining(self) -> float | None:
        """Return the seconds left, None when the call has no timeout.

        The value suits socket.settimeout(). Raise TimeoutError when
        timed_out.
        """
        if not self._over:
            if self._deadline is None:
                return None
            left = self._deadline - time.monotonic()
            if left > 0:
                return left
        raise TimeoutError(f'The call through VPN {self.vpn} timed out')

    def register[Connection](self, connection: Connection) -> Connection:
        """Register a connected socket and return it.

        It is shut down at the timeout, which interrupts whatever waits
        on it, or when the function ends. When timed_out, it is shut
        down now and TimeoutError raised. TLS may be started on it
        later.
        """
        fd = connection.fileno()
        status = os.fstat(fd)
        if not stat.S_ISSOCK(status.st_mode):
            raise ValueError(f'{connection!r} is not a socket')
        with self._lock:
            if not self.timed_out:
                self._connections[fd] = status.st_ino
                return connection
        _shut_down(fd, status.st_ino)
        raise TimeoutError(f'The call through VPN {self.vpn} timed out')

    def connect(self, host: str, port: int) -> socket.socket:
        """Return a registered TCP socket connected to host:port.

        The time left is its timeout, for connecting and afterwards.
        """
        return self.register(
            socket.create_connection((host, port), timeout=self.remaining())
        )

    def _end(self) -> None:
        """Shut down the registered connections; accept no other."""
        with self._lock:
            self._over = True
            connections, self._connections = self._connections, {}
        for fd, inode in connections.items():
            _shut_down(fd, inode)


def current_request() -> VpnRequest | None:
    """Return the request the running function belongs to.

    None outside a call through a VPN, and in threads the function
    starts: pass the request to them.
    """
    return _current.get()


def _shut_down(fd: int, inode: int) -> None:
    """Shut down the socket fd was, unless it is closed already."""
    # An OSError: closed, or no longer connected.
    with contextlib.suppress(OSError):
        # A descriptor of its own, which no other thread can close.
        own = os.dup(fd)
        try:
            if os.fstat(own).st_ino != inode:
                return
            # Not through the registered object: SSLSocket.shutdown()
            # first stops encrypting, while a thread may be sending.
            with socket.socket(fileno=os.dup(own)) as duplicate:
                duplicate.shutdown(socket.SHUT_RDWR)
        finally:
            os.close(own)
