# SPDX-License-Identifier: AGPL-3.0-only
"""The functions that the tests call through VPNs.

They are in a module of their own because a worker imports it.
"""

import http.client
import json
import os
import socket
import sys
import time
from pathlib import Path

from local_vpns import ADDRESS

from vpn_bagpipe import current_request

IMPORTED_BY = os.getpid()
_REQUEST = b'GET /%d HTTP/1.1\r\n\r\n'
_kept = []


class UnpicklableError(Exception):
    def __init__(self):
        super().__init__('unpicklable')
        self.function = lambda: None


class TwoArgumentsError(Exception):
    """Pickled, but not unpickled: args has one argument only."""

    def __init__(self, host, code):
        super().__init__(f'{host}: {code}')


def add(a, b, *, c=0):
    return a + b + c


def echo(value):
    return value


def fetch(delay_ms=0):
    """Return the name of the VPN whose server answers."""
    connection = http.client.HTTPConnection(*ADDRESS, timeout=30)
    try:
        connection.request('GET', f'/{delay_ms}')
        return json.loads(connection.getresponse().read())['vpn']
    finally:
        connection.close()


def raise_lookup_error():
    raise LookupError('of the function')


def raise_unpicklable():
    raise UnpicklableError


def raise_two_arguments():
    raise TwoArgumentsError('host', 5)


def return_unpicklable():
    return lambda: None


def exit_python():
    sys.exit(3)


def crash_python():
    os._exit(3)


def imported_and_run_by():
    return IMPORTED_BY, os.getpid()


def directory_and_variable(variable):
    return os.getcwd(), os.environ.get(variable)


def request_vpn_and_remaining():
    request = current_request()
    return request.vpn, request.remaining()


def wait_on_registered(started, ended, move):
    """Wait for an answer that comes long after the timeout.

    move: hand the connection to another object, as TLS does.
    """
    request = current_request()
    connection = request.connect(*ADDRESS)
    if move:
        connection = socket.socket(fileno=connection.detach())
    connection.settimeout(None)
    connection.sendall(_REQUEST % 60_000)
    Path(started).write_text(str(os.getpid()))
    data = connection.recv(1)
    Path(ended).write_text(f'{data!r} {request.timed_out}')


def register_late(ended):
    request = current_request()
    connection = socket.create_connection(ADDRESS)
    while not request.timed_out:
        time.sleep(0.01)
    try:
        request.register(connection)
    except TimeoutError:
        Path(ended).write_text('refused')


def keep_connection():
    _kept.append(current_request().connect(*ADDRESS))


def keep_connection_with_descriptor_of_a_registered_one():
    """Return whether the descriptor of the closed one was reused."""
    registered = current_request().connect(*ADDRESS)
    descriptor = registered.fileno()
    registered.close()
    _kept.append(socket.create_connection(ADDRESS))
    return _kept[-1].fileno() == descriptor


def use_kept_connection():
    if not _kept:
        return 'none kept'
    _kept.pop().sendall(_REQUEST % 0)
    return 'sent'
