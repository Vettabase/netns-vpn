# SPDX-License-Identifier: AGPL-3.0-only
"""What the execution methods of call_in_vpn() share.

A method is a function, execute(name, namespace_fd, call, deadline). It
has run_call() run the call in a new thread or process which is in the
namespace, and returns what run_call() returned. It returns b'' when
that process ended before it could, and raises TimeoutError at the
deadline, a time.monotonic() value or None.
"""

import io
import os
import pickle
import time
import traceback
import types
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import NAMESPACE_PREFIX
from .errors import VpnCallError, VpnError
from .request import VpnRequest, _current

NAMESPACES_DIR = Path('/run/netns')


@dataclass(frozen=True)
class Call:
    """A pickled function and its arguments.

    modules: the modules that define what is pickled.
    """

    payload: bytes
    modules: tuple[str, ...]


class _Pickler(pickle.Pickler):
    """A Pickler that collects the modules its pickle needs."""

    def __init__(self, file: io.BytesIO):
        super().__init__(file)
        self.modules: set[str] = set()

    def reducer_override(self, obj: Any) -> Any:
        definition = (
            obj
            if isinstance(
                obj, (type, types.FunctionType, types.BuiltinFunctionType)
            )
            else type(obj)
        )
        module = getattr(definition, '__module__', None)
        if isinstance(module, str):
            self.modules.add(module)
        return NotImplemented


def dump_call(func: Callable[..., Any], args: tuple, kwargs: dict) -> Call:
    """Pickle a call, for run_call()."""
    file = io.BytesIO()
    pickler = _Pickler(file)
    pickler.dump((func, args, kwargs))
    if '__main__' in pickler.modules:
        raise VpnCallError(
            'The function, its arguments and their types must be defined in '
            'an importable module, not in the main one'
        )
    return Call(file.getvalue(), tuple(sorted(pickler.modules)))


def run_call(request: VpnRequest, payload: bytes) -> bytes:
    """Run a dump_call() payload as request; return its outcome.

    The caller is in the namespace already: only there may anything of
    the function's be imported. The outcome is pickled, one of:
    ('result', value); ('raised', exception), the function's own;
    ('failed', exception) when the call cannot be made or its outcome
    sent.
    """
    _current.set(request)
    try:
        try:
            func, args, kwargs = pickle.loads(payload)
        except Exception as exc:
            return dump_outcome('failed', exc)
        try:
            return dump_outcome('result', func(*args, **kwargs))
        except Exception as exc:
            return dump_outcome('raised', exc)
        except BaseException as exc:
            # SystemExit: it ends the call, never the application.
            return dump_outcome(
                'failed',
                VpnCallError(f'The function raised {type(exc).__name__}'),
            )
    finally:
        request._end()
        _current.set(None)


def dump_outcome(kind: str, value: Any) -> bytes:
    """Pickle an outcome, or what is known of it."""
    try:
        data = pickle.dumps((kind, value))
        if kind != 'result':
            # An exception may be pickled and yet not unpickled, when
            # its constructor takes other arguments than its args.
            pickle.loads(data)
        return data
    except Exception:
        if kind == 'result':
            kind = 'failed'
            error = VpnCallError(
                f'The result of type {type(value).__name__} cannot be pickled'
            )
        else:
            error = VpnCallError(''.join(traceback.format_exception(value)))
        return pickle.dumps((kind, error))


def namespace_path(name: str) -> Path:
    """Return the file that is VPN name's namespace."""
    return NAMESPACES_DIR / (NAMESPACE_PREFIX + name)


@contextmanager
def open_namespace(name: str) -> Iterator[int]:
    """Yield a descriptor of VPN name's namespace."""
    path = namespace_path(name)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    except FileNotFoundError:
        raise VpnError(
            f'{path.name} does not exist: the VPN is not up'
        ) from None
    except OSError as exc:
        raise VpnError(f'Cannot open {path}: {exc.strerror}') from None
    try:
        yield fd
    finally:
        os.close(fd)


def enter_namespace(namespace_fd: int) -> None:
    """Move the calling thread into the namespace, for good."""
    try:
        os.setns(namespace_fd, os.CLONE_NEWNET)
    except OSError as exc:
        raise VpnError(f"Cannot enter the VPN's namespace: {exc}") from None


def time_left(deadline: float | None) -> float | None:
    """Return the seconds to deadline; raise TimeoutError after it."""
    if deadline is None:
        return None
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError
    return left
