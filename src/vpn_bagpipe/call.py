# SPDX-License-Identifier: AGPL-3.0-only
"""Call a Python function in a VPN's namespace.

Every connection the function opens goes through the VPN. It runs in a
child process, vpn_bagpipe._child, which enters the namespace before
importing anything of the caller's. The function, its arguments and its
result are pickled: the function must be importable by name, and
importing its module must have no side effects, as with
multiprocessing's spawn. The caller's main module is never imported.

A call that fails outside the function, or times out, is logged at
ERROR; the function's own exceptions are only raised.
"""

import logging
import os
import pickle
import subprocess
import sys
import threading
from collections.abc import Callable
from typing import Any

from .config import NAMESPACE_PREFIX, validate_name
from .errors import VpnCallError

_log = logging.getLogger(__name__)


def call_in_vpn(
    name: str,
    func: Callable[..., Any],
    /,
    *args: Any,
    timeout: float | None = None,
    **kwargs: Any,
) -> Any:
    """Run func(*args, **kwargs) in the namespace of VPN name.

    Return its result or raise its exception. After timeout seconds, the
    child process is killed and TimeoutError raised.
    """
    try:
        kind, value = _call(name, func, args, kwargs, timeout)
    except Exception:
        _log.exception(
            'VPN %s: cannot call %s',
            name,
            _qualname(func),
            extra={'vpn': name},
        )
        raise
    if kind == 'result':
        return value
    if kind == 'failed':
        _log.error(
            'VPN %s: cannot call %s',
            name,
            _qualname(func),
            exc_info=value,
            extra={'vpn': name},
        )
    raise value


def _qualname(func: Callable[..., Any]) -> str:
    module = getattr(func, '__module__', '?')
    return f'{module}.{getattr(func, "__qualname__", repr(func))}'


def _call(
    name: str,
    func: Callable[..., Any],
    args: tuple,
    kwargs: dict,
    timeout: float | None,
) -> tuple[str, Any]:
    """Run the call in vpn_bagpipe._child; return the outcome it sends."""
    validate_name(name)
    payload = pickle.dumps(list(sys.path)) + pickle.dumps((func, args, kwargs))

    result_read, result_write = os.pipe()
    try:
        child = subprocess.Popen(
            [
                sys.executable,
                '-I',
                '-m',
                'vpn_bagpipe._child',
                NAMESPACE_PREFIX + name,
                str(result_write),
            ],
            stdin=subprocess.PIPE,
            pass_fds=(result_write,),
        )
    finally:
        os.close(result_write)

    timed_out = threading.Event()

    def _kill():
        timed_out.set()
        child.kill()

    timer = threading.Timer(timeout, _kill) if timeout is not None else None
    if timer is not None:
        timer.start()
    try:
        try:
            child.stdin.write(payload)
            child.stdin.close()
        except BrokenPipeError:
            # The child exited early; its result says why.
            pass
        with os.fdopen(result_read, 'rb') as result_file:
            data = result_file.read()
        returncode = child.wait()
    finally:
        if timer is not None:
            timer.cancel()

    if timed_out.is_set():
        raise TimeoutError(
            f'Call through VPN {name} did not end within {timeout} s'
        )
    if not data:
        raise VpnCallError(
            f'Call through VPN {name}: the child process exited with '
            f'{returncode} and no result'
        )
    return pickle.loads(data)
