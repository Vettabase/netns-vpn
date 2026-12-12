# SPDX-License-Identifier: AGPL-3.0-only
"""Network namespaces that stand for VPNs, for tests that need none up.

LocalVpns has a child process, this file run as a script, create them.
They have no name on the host and cease to exist with that process. In
each, an HTTP server listens on ADDRESS, the same in all. A GET of
/<milliseconds> is answered after that delay, in JSON, with the name of
the VPN.
"""

import asyncio
import json
import os
import socket
import subprocess
import sys
from pathlib import Path

ADDRESS = ('127.0.0.1', 9000)


class LocalVpns:
    """VPNs whose namespaces are found in directory."""

    def __init__(self, directory: Path):
        self._directory = directory
        self._servers: list[subprocess.Popen] = []

    def add(self, *names: str) -> None:
        """Create VPNs, or recreate those that exist."""
        server = subprocess.Popen(
            [sys.executable, __file__, *names],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        self._servers.append(server)
        for name, fd in json.loads(server.stdout.readline()).items():
            self.remove(name)
            self._file(name).symlink_to(f'/proc/{server.pid}/fd/{fd}')

    def remove(self, name: str) -> None:
        self._file(name).unlink(missing_ok=True)

    def close(self) -> None:
        for server in self._servers:
            server.communicate()

    def _file(self, name: str) -> Path:
        return self._directory / f'vpn-{name}'


def _create_namespace() -> tuple[int, socket.socket]:
    """Return a new namespace's descriptor and its server's socket."""
    os.unshare(os.CLONE_NEWNET)
    subprocess.run(['ip', 'link', 'set', 'dev', 'lo', 'up'], check=True)
    listener = socket.create_server(ADDRESS, backlog=512)
    return os.open('/proc/self/ns/net', os.O_RDONLY), listener


async def _serve(listeners: dict[str, socket.socket]) -> None:
    """Serve until the standard input is closed."""

    def handler(name: str):
        body = json.dumps({'vpn': name}).encode()

        async def handle(reader, writer):
            try:
                request = await reader.readuntil(b'\r\n\r\n')
                await asyncio.sleep(int(request.split()[1][1:]) / 1000)
                writer.write(
                    b'HTTP/1.1 200 OK\r\nConnection: close\r\n'
                    b'Content-Length: %d\r\n\r\n%s' % (len(body), body)
                )
                await writer.drain()
            except (asyncio.IncompleteReadError, ConnectionError):
                pass  # The client closed the connection.
            finally:
                writer.close()

        return handle

    servers = [
        await asyncio.start_server(handler(name), sock=listener)
        for name, listener in listeners.items()
    ]
    await asyncio.get_running_loop().run_in_executor(None, sys.stdin.read)
    for server in servers:
        server.close()


def _main(names: list[str]) -> None:
    namespaces = {name: _create_namespace() for name in names}
    print(json.dumps({name: fd for name, (fd, _) in namespaces.items()}))
    sys.stdout.flush()
    asyncio.run(
        _serve({name: listener for name, (_, listener) in namespaces.items()})
    )
    # Not waiting for the answers still delayed.
    os._exit(0)


if __name__ == '__main__':
    _main(sys.argv[1:])
