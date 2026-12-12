# SPDX-License-Identifier: AGPL-3.0-only
"""The thread execution method: a new thread for each call.

A network namespace is a thread's own, so the application's other
threads stay in theirs. The thread ends with its call and never serves
another.
"""

import os
import threading
from collections.abc import Callable

from .execution import Call, enter_namespace, run_call, time_left
from .request import VpnRequest


def execute(
    name: str, namespace_fd: int, call: Call, deadline: float | None
) -> bytes:
    """Run call in a new thread; see execution."""
    request = VpnRequest(name, deadline)
    try:
        return run_in_namespace(
            namespace_fd, lambda: run_call(request, call.payload), deadline
        )
    except BaseException:
        # The thread cannot be stopped: interrupt its connections.
        request._end()
        raise


def run_in_namespace[Result](
    namespace_fd: int, func: Callable[[], Result], deadline: float | None
) -> Result:
    """Return what func returns in a new thread in the namespace.

    At the deadline, raise TimeoutError: func's result will be dropped.
    """
    outcome: list[tuple[Result | None, BaseException | None]] = []
    done = threading.Event()
    # The caller closes its own, maybe before the thread uses it.
    fd = os.dup(namespace_fd)

    def body() -> None:
        try:
            try:
                enter_namespace(fd)
            finally:
                os.close(fd)
            outcome.append((func(), None))
        except BaseException as exc:
            outcome.append((None, exc))
        finally:
            done.set()

    thread = threading.Thread(target=body, name='vpn-bagpipe', daemon=True)
    try:
        thread.start()
    except BaseException:
        os.close(fd)
        raise
    if not done.wait(time_left(deadline)):
        raise TimeoutError
    result, error = outcome[0]
    if error is not None:
        raise error
    return result
