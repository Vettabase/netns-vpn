# SPDX-License-Identifier: AGPL-3.0-only
"""The process execution method: a new process for each call.

Each VPN has a helper, a process started at the first call through it.
The helper, _helper, is in the VPN's namespace and keeps the modules its
calls need imported. It forks a worker for each call, which runs it and
exits.

The helper gets, over its control socket, the worker's end of a socket
pair made for the call, with what to import. The worker sends one byte
and a pidfd of its own, reads the call and sends the outcome. A worker
is killed at its call's timeout. Helpers end with this process.
"""

import contextlib
import logging
import os
import pickle
import select
import signal
import socket
import subprocess
import sys
import threading
import time

from .errors import VpnCallError
from .execution import Call, namespace_path, time_left

_log = logging.getLogger(__name__)

# The longest message a helper takes: sys.path and module names.
MESSAGE_SIZE = 65536
# Tells a helper to end once its workers have.
END = b'end'

# A call is tried again only when no worker started: it never ran.
_ATTEMPTS = 3
# A helper that starts no worker for this long, in seconds, is stuck
# importing a module.
_STUCK_AFTER = 30


class _Helper:
    def __init__(self, name: str, namespace_fd: int):
        self.namespace = _identity(namespace_fd)
        # Since when a call has been waiting for its worker.
        self.waiting_since: float | None = None
        self.control, theirs = socket.socketpair(
            socket.AF_UNIX, socket.SOCK_SEQPACKET
        )
        self.control.setblocking(False)
        with theirs:
            self.process = subprocess.Popen(
                [
                    sys.executable,
                    '-I',
                    '-m',
                    'vpn_bagpipe._helper',
                    str(theirs.fileno()),
                    str(namespace_fd),
                    str(namespace_path(name)),
                ],
                stdin=subprocess.DEVNULL,
                pass_fds=(theirs.fileno(), namespace_fd),
            )


_lock = threading.Lock()
_helpers: dict[str, _Helper] = {}
# Those told to end, kept until they have.
_ending: list[_Helper] = []


def execute(
    name: str, namespace_fd: int, call: Call, deadline: float | None
) -> bytes:
    """Run call in a worker of name's helper; see execution."""
    message = pickle.dumps((list(sys.path), call.modules))
    if len(message) > MESSAGE_SIZE:
        raise VpnCallError('sys.path is too long to send')
    try:
        directory = os.getcwd()
    except FileNotFoundError:
        directory = None
    request = pickle.dumps(
        (directory, dict(os.environ), name, deadline, call.payload)
    )
    for _ in range(_ATTEMPTS):
        helper = _get_helper(name, namespace_fd)
        outcome = _run(name, helper, message, request, deadline)
        if outcome is not None:
            return outcome
        _end(name, helper)
    raise VpnCallError(f'VPN {name}: its helper process does not start')


def end_helper(name: str) -> None:
    """End name's helper, if any, once its workers have ended.

    A process in a namespace keeps it, and what is in it, in existence.
    """
    with _lock:
        helper = _helpers.get(name)
    if helper is not None:
        _end(name, helper)


def _get_helper(name: str, namespace_fd: int) -> _Helper:
    """Return name's helper, a new one if its VPN was recreated."""
    while True:
        with _lock:
            helper = _helpers.get(name)
            if helper is None:
                _ending[:] = [
                    ending for ending in _ending if not _ended(ending)
                ]
                helper = _helpers[name] = _Helper(name, namespace_fd)
                return helper
            if helper.process.poll() is None and helper.namespace == _identity(
                namespace_fd
            ):
                return helper
        _end(name, helper)


def _run(
    name: str,
    helper: _Helper,
    message: bytes,
    request: bytes,
    deadline: float | None,
) -> bytes | None:
    """Return the outcome; None when the helper started no worker."""
    ours, theirs = socket.socketpair()
    with ours:
        with theirs:
            if not _send(helper, message, theirs, deadline):
                return None
        try:
            ours.settimeout(time_left(deadline))
            start, fds, _flags, _address = socket.recv_fds(
                ours, 1, 1, socket.MSG_CMSG_CLOEXEC
            )
        except TimeoutError:
            _kill_if_stuck(name, helper)
            raise
        if not start:
            return None
        helper.waiting_since = None
        if not fds:
            # The helper could not start a worker: the outcome says why.
            return _receive(ours, deadline)
        [worker] = fds
        try:
            # When the worker ended early, its outcome is missing.
            with contextlib.suppress(BrokenPipeError):
                ours.settimeout(time_left(deadline))
                ours.sendall(request)
                ours.shutdown(socket.SHUT_WR)
            return _receive(ours, deadline)
        except BaseException:
            with contextlib.suppress(ProcessLookupError):
                signal.pidfd_send_signal(worker, signal.SIGKILL)
            raise
        finally:
            os.close(worker)


def _send(
    helper: _Helper,
    message: bytes,
    connection: socket.socket,
    deadline: float | None,
) -> bool:
    """Send the helper a call; return False when it has ended."""
    if helper.waiting_since is None:
        helper.waiting_since = time.monotonic()
    while True:
        try:
            socket.send_fds(helper.control, [message], [connection.fileno()])
            return True
        except BlockingIOError:
            left = time_left(deadline)
            poll = select.poll()
            poll.register(helper.control, select.POLLOUT)
            poll.poll(None if left is None else left * 1000)
        except OSError:
            return False


def _receive(connection: socket.socket, deadline: float | None) -> bytes:
    """Read until the other end closes."""
    data = bytearray()
    while True:
        connection.settimeout(time_left(deadline))
        try:
            chunk = connection.recv(65536)
        except ConnectionResetError:
            return b''
        if not chunk:
            return bytes(data)
        data += chunk


def _kill_if_stuck(name: str, helper: _Helper) -> None:
    """Kill a helper stuck in an import: new calls start another.

    Its other waiting calls never ran and are tried again.
    """
    since = helper.waiting_since
    if since is None or time.monotonic() - since < _STUCK_AFTER:
        return
    _log.warning(
        'VPN %s: its helper process is stuck importing a module; killed',
        name,
        extra={'vpn': name},
    )
    helper.process.kill()
    _end(name, helper)


def _end(name: str, helper: _Helper) -> None:
    with _lock:
        if _helpers.get(name) is helper:
            del _helpers[name]
            _ending.append(helper)
            with contextlib.suppress(OSError):
                helper.control.send(END)


def _ended(helper: _Helper) -> bool:
    if helper.process.poll() is None:
        return False
    helper.control.close()
    return True


def _identity(namespace_fd: int) -> tuple[int, int]:
    """Tell a namespace from a later one of the same name."""
    status = os.fstat(namespace_fd)
    return status.st_dev, status.st_ino


def _forget_helpers() -> None:
    """Leave the helpers to the process this one was forked from."""
    global _lock
    _lock = threading.Lock()
    for helper in (*_helpers.values(), *_ending):
        helper.control.close()
        # Not this process's child: nothing to wait for.
        helper.process.returncode = 0
    _helpers.clear()
    _ending.clear()


os.register_at_fork(after_in_child=_forget_helpers)
