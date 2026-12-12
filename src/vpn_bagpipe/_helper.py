# SPDX-License-Identifier: AGPL-3.0-only
"""A VPN's helper process: see process_method.

    python -I -m vpn_bagpipe._helper CONTROL_FD NAMESPACE_FD NAMESPACE

It ends when told to, or when the file NAMESPACE no longer is the
namespace it is in, once its workers have ended. When the application
exits, it kills them and ends.
"""

import contextlib
import gc
import importlib
import os
import pickle
import signal
import socket
import sys
import traceback

from .errors import VpnCallError, VpnError
from .execution import dump_outcome, enter_namespace, run_call
from .process_method import END, MESSAGE_SIZE
from .request import VpnRequest

# How often, in seconds, an idle helper checks its namespace.
_CHECK_INTERVAL = 5


def main(argv: list[str]) -> None:
    control = socket.socket(fileno=int(argv[1]))
    namespace_fd, namespace_path = int(argv[2]), argv[3]
    # Ctrl-C is the application's to handle.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    namespace = os.fstat(namespace_fd)
    error = None
    try:
        enter_namespace(namespace_fd)
    except VpnError as exc:
        error = exc
    os.close(namespace_fd)

    control.settimeout(_CHECK_INTERVAL)
    workers: set[int] = set()
    ending = False
    while True:
        _reap(workers)
        if ending and not workers:
            return
        try:
            message, fds, _flags, _address = socket.recv_fds(
                control, MESSAGE_SIZE, 1, socket.MSG_CMSG_CLOEXEC
            )
        except TimeoutError:
            ending = ending or not _is_at(namespace, namespace_path)
            continue
        except ConnectionResetError:
            message = b''
        if not message:
            for pid in workers:
                os.kill(pid, signal.SIGKILL)
            return
        if message == END:
            ending = True
            control.settimeout(1)
            continue
        with socket.socket(fileno=fds[0]) as connection:
            # Closed without an answer, the call goes to a new helper.
            if ending:
                continue
            if error is not None:
                _fail(connection, error)
                continue
            _import(*pickle.loads(message))
            try:
                pid = os.fork()
            except OSError as exc:
                _fail(
                    connection, VpnCallError(f'Cannot start a worker: {exc}')
                )
                continue
            if pid == 0:
                control.close()
                _work(connection)
            workers.add(pid)


def _import(path: list[str], modules: tuple[str, ...]) -> None:
    """Import what a call needs, for its worker and later ones."""
    sys.path[:] = path
    missing = [module for module in modules if module not in sys.modules]
    for module in missing:
        # The worker fails at the same import, and reports it.
        with contextlib.suppress(Exception, SystemExit):
            importlib.import_module(module)
    if missing:
        # Keep the garbage collector from writing to, and so copying,
        # the memory the workers share.
        gc.collect()
        gc.freeze()


def _work(connection: socket.socket) -> None:
    """Run one call in this process, a worker, and exit."""
    status = 1
    try:
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        worker = os.pidfd_open(os.getpid())
        try:
            socket.send_fds(connection, [b'w'], [worker])
        except BrokenPipeError:
            # The call timed out before it started.
            return
        finally:
            os.close(worker)
        with connection.makefile('rb') as file:
            directory, environment, name, deadline, payload = pickle.load(file)
        if directory is not None:
            with contextlib.suppress(OSError):
                os.chdir(directory)
        os.environ.clear()
        os.environ.update(environment)
        connection.sendall(run_call(VpnRequest(name, deadline), payload))
        status = 0
    except BaseException:
        traceback.print_exc()
    finally:
        # Not sys.exit(): the rest of the stack is the helper's.
        with contextlib.suppress(Exception):
            sys.stdout.flush()
            sys.stderr.flush()
        os._exit(status)


def _fail(connection: socket.socket, error: Exception) -> None:
    with contextlib.suppress(OSError):
        connection.sendall(b'f' + dump_outcome('failed', error))


def _reap(workers: set[int]) -> None:
    for pid in list(workers):
        if os.waitpid(pid, os.WNOHANG)[0]:
            workers.discard(pid)


def _is_at(namespace: os.stat_result, path: str) -> bool:
    try:
        return os.path.samestat(namespace, os.stat(path))
    except FileNotFoundError:
        return False


if __name__ == '__main__':
    main(sys.argv)
