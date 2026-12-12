# SPDX-License-Identifier: AGPL-3.0-only
"""Call a Python function in a VPN's namespace.

Every connection the function opens goes through the VPN. An execution
method runs it: in a new process, process_method, or in a new thread,
thread_method. The README says how they differ.

With both, the function, its arguments and its result are pickled: the
function must be importable by name, and importing its module must have
no side effects, as with multiprocessing's spawn. The caller's main
module is never imported.

A call that fails outside the function, or times out, is logged at
ERROR; the function's own exceptions are only raised.
"""

import logging
import pickle
import time
from collections.abc import Callable
from typing import Any

from . import process_method, thread_method
from .config import validate_name
from .errors import VpnCallError
from .execution import dump_call, open_namespace

_log = logging.getLogger(__name__)

_METHODS = {
    'process': process_method.execute,
    'thread': thread_method.execute,
}
EXECUTION_METHODS = tuple(_METHODS)


def call_in_vpn(
    name: str,
    func: Callable[..., Any],
    /,
    *args: Any,
    timeout: float | None = None,
    execution_method: str = 'process',
    **kwargs: Any,
) -> Any:
    """Run func(*args, **kwargs) in the namespace of VPN name.

    Return its result or raise its exception. After timeout seconds,
    raise TimeoutError: with the 'process' execution_method, func is
    killed; with 'thread', it runs on until it ends by itself. func
    learns its timeout from current_request().
    """
    try:
        kind, value = _call(
            name, func, args, kwargs, timeout, execution_method
        )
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
    execution_method: str,
) -> tuple[str, Any]:
    """Run the call with the execution method; return its outcome."""
    validate_name(name)
    if execution_method not in _METHODS:
        raise ValueError(
            f'execution_method is one of {", ".join(EXECUTION_METHODS)}, '
            f'not {execution_method!r}'
        )
    deadline = None if timeout is None else time.monotonic() + timeout
    call = dump_call(func, args, kwargs)
    try:
        with open_namespace(name) as namespace_fd:
            data = _METHODS[execution_method](
                name, namespace_fd, call, deadline
            )
    except TimeoutError:
        raise TimeoutError(
            f'Call through VPN {name} did not end within {timeout} s'
        ) from None
    if not data:
        raise VpnCallError(
            f'Call through VPN {name}: its process ended with no result'
        )
    return pickle.loads(data)
