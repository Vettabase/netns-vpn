# SPDX-License-Identifier: AGPL-3.0-only
"""The child process of connect_in_vpn(): enters the namespace, connects, passes the socket.

    python -I -m netns_vpn._connect <namespace> <unix socket fd> <host> <port> <timeout>

Sends over the Unix socket one message: 'ok' with the connected socket's descriptor;
'timeout <reason>' or 'oserror <reason>', the far end could not be reached; or
'failed <reason>', the namespace could not be entered.
"""

import os
import socket
import sys


def main(argv: list[str]) -> None:
    namespace, unix_fd, host, port, timeout = (
        argv[1],
        int(argv[2]),
        argv[3],
        int(argv[4]),
        float(argv[5]),
    )
    with socket.socket(fileno=unix_fd) as unix:
        try:
            fd = os.open(f'/run/netns/{namespace}', os.O_RDONLY)
        except FileNotFoundError:
            unix.sendall(
                f'failed {namespace} does not exist: the VPN is not up'.encode()
            )
            return
        except OSError as exc:
            unix.sendall(f'failed {exc}'.encode())
            return
        try:
            os.setns(fd, os.CLONE_NEWNET)
        except OSError as exc:
            unix.sendall(f'failed {exc}'.encode())
            return
        finally:
            os.close(fd)
        try:
            connection = socket.create_connection(
                (host, port), timeout=timeout
            )
        except TimeoutError as exc:
            unix.sendall(f'timeout {exc or "timed out"}'.encode())
            return
        except OSError as exc:
            unix.sendall(f'oserror {exc}'.encode())
            return
        with connection:
            connection.settimeout(None)
            socket.send_fds(unix, [b'ok'], [connection.fileno()])


if __name__ == '__main__':
    main(sys.argv)
