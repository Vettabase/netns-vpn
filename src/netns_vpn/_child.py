# SPDX-License-Identifier: AGPL-3.0-only
"""The child process of call_in_vpn(): enters the namespace, then runs the call.

    python -I -m netns_vpn._child <namespace> <result fd>

Reads from stdin the caller's sys.path, then the function and its arguments, all pickled, and
writes (True, result) or (False, exception), pickled, to the result file descriptor.
"""

import os
import pickle
import sys
import traceback

from .errors import VpnCallError, VpnError


def main(argv: list[str]) -> None:
    namespace, result_fd = argv[1], int(argv[2])
    with os.fdopen(result_fd, 'wb') as result_file:
        try:
            try:
                fd = os.open(f'/run/netns/{namespace}', os.O_RDONLY)
            except FileNotFoundError:
                raise VpnError(f'{namespace} does not exist: the VPN is not up') from None
            try:
                os.setns(fd, os.CLONE_NEWNET)
            finally:
                os.close(fd)
            # Only now may anything of the caller's be imported.
            stdin = sys.stdin.buffer
            sys.path[:] = pickle.load(stdin)
            func, args, kwargs = pickle.load(stdin)
            outcome = (True, func(*args, **kwargs))
        except Exception as exc:
            outcome = (False, exc)
        try:
            data = pickle.dumps(outcome)
        except Exception:
            # The result or the exception cannot be pickled: send what can be told of it.
            data = pickle.dumps((False, VpnCallError(
                ''.join(traceback.format_exception(outcome[1])) if not outcome[0]
                else f'The result of type {type(outcome[1]).__name__} cannot be pickled')))
        result_file.write(data)


if __name__ == '__main__':
    main(sys.argv)
