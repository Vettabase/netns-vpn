# SPDX-License-Identifier: AGPL-3.0-only
"""call_in_vpn()'s execution methods, the request, connect_in_vpn().

Needs no VPN: local_vpns creates temporary network namespaces, in which
a server has the same address. No VPN of the host is touched, and files
are written in tmp_path only. Run as root: namespaces need it.

    .venv/bin/python -m pytest tests/test_execution_methods.py
"""

import os
import select
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
import vpn_functions
from local_vpns import ADDRESS, LocalVpns

from vpn_bagpipe import (
    EXECUTION_METHODS,
    VpnCallError,
    VpnError,
    call_in_vpn,
    connect_in_vpn,
    current_request,
    down,
    execution,
    process_method,
)

# A and B are up in every test.
A, B = 'test-a', 'test-b'
_WAIT = 15

# An application that waits for a call until it is killed.
_APPLICATION = """
import sys
from pathlib import Path
import vpn_functions
from vpn_bagpipe import call_in_vpn, execution, process_method
execution.NAMESPACES_DIR = Path(sys.argv[1])
call_in_vpn('test-a', vpn_functions.echo, 1)
print(process_method._helpers['test-a'].process.pid, flush=True)
call_in_vpn('test-a', vpn_functions.wait_on_registered, *sys.argv[2:], False)
"""

# Importing it never ends, in a helper only.
_STUCK_MODULE = """
import sys, time
if sys.argv[0].endswith('_helper.py'):
    time.sleep(600)
def function():
    pass
"""


@pytest.fixture(scope='module', autouse=True)
def _root():
    if os.geteuid() != 0:
        pytest.fail('Run as root: network namespaces need it')


@pytest.fixture(autouse=True)
def vpns(tmp_path, monkeypatch):
    directory = tmp_path / 'netns'
    directory.mkdir()
    monkeypatch.setattr(execution, 'NAMESPACES_DIR', directory)
    local_vpns = LocalVpns(directory)
    local_vpns.add(A, B)
    yield local_vpns
    for name in list(process_method._helpers):
        process_method.end_helper(name)
    for helper in process_method._ending:
        helper.process.wait(_WAIT)
    local_vpns.close()


@pytest.fixture(params=EXECUTION_METHODS)
def method(request) -> str:
    return request.param


@pytest.fixture
def call(method):
    """Return call_in_vpn() with the execution method."""

    def call(name, func, *args, **kwargs):
        return call_in_vpn(
            name, func, *args, execution_method=method, **kwargs
        )

    return call


def _helper(name: str) -> subprocess.Popen:
    return process_method._helpers[name].process


def _wait_until(condition, what: str):
    deadline = time.monotonic() + _WAIT
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail(f'Not within {_WAIT} s: {what}')
        time.sleep(0.02)


def _ended(pid: int, timeout: float) -> bool:
    """Return whether the process ends within timeout seconds."""
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        return True
    try:
        return bool(select.select([fd], [], [], timeout)[0])
    finally:
        os.close(fd)


# Calls


def test_each_call_uses_its_own_vpn(call):
    names = [A, B, A, B]
    assert [call(name, vpn_functions.fetch) for name in names] == names


def test_simultaneous_calls_use_their_own_vpn(call):
    names = [A, B] * 15
    with ThreadPoolExecutor(len(names)) as pool:
        answers = list(
            pool.map(lambda name: call(name, vpn_functions.fetch, 50), names)
        )
    assert answers == names


def test_application_stays_in_its_namespace(call):
    path = f'/proc/self/task/{threading.get_native_id()}/ns/net'
    before = os.readlink(path)
    call(A, vpn_functions.fetch)
    assert os.readlink(path) == before


def test_arguments_and_result(call):
    assert call(A, vpn_functions.add, 1, 2, c=3) == 6


def test_large_arguments_and_result(call):
    value = os.urandom(5_000_000)
    assert call(A, vpn_functions.echo, value, timeout=_WAIT) == value


def test_arguments_are_copied(call):
    value = [1]
    result = call(A, vpn_functions.echo, value)
    assert result == value
    assert result is not value


def test_current_directory_and_environment(call, tmp_path, monkeypatch):
    call(A, vpn_functions.echo, 1)  # The helper starts before the change.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('VPN_BAGPIPE_TEST', 'set')
    assert call(
        A, vpn_functions.directory_and_variable, 'VPN_BAGPIPE_TEST'
    ) == (str(tmp_path), 'set')


# Failures


def test_function_exception_is_raised(call):
    with pytest.raises(LookupError, match='of the function'):
        call(A, vpn_functions.raise_lookup_error)


def test_unpicklable_exception(call):
    with pytest.raises(VpnCallError, match='UnpicklableError'):
        call(A, vpn_functions.raise_unpicklable)


def test_exception_that_cannot_be_unpickled(call):
    with pytest.raises(VpnCallError, match='TwoArgumentsError: host: 5'):
        call(A, vpn_functions.raise_two_arguments)


def test_unpicklable_result(call):
    with pytest.raises(VpnCallError, match='cannot be pickled'):
        call(A, vpn_functions.return_unpicklable)


def test_system_exit_does_not_end_the_application(call):
    with pytest.raises(VpnCallError, match='SystemExit'):
        call(A, vpn_functions.exit_python)


def test_main_module_is_refused(call, monkeypatch):
    monkeypatch.setattr(vpn_functions.echo, '__module__', '__main__')
    monkeypatch.setattr(
        sys.modules['__main__'], 'echo', vpn_functions.echo, raising=False
    )
    with pytest.raises(VpnCallError, match='importable module'):
        call(A, vpn_functions.echo, 1)


def test_vpn_not_up(call):
    with pytest.raises(VpnError, match='not up'):
        call('test-not-up', vpn_functions.fetch)


def test_unknown_method_is_refused():
    with pytest.raises(ValueError, match='process, thread'):
        call_in_vpn(A, vpn_functions.fetch, execution_method='other')


# Timeout and request


def test_request(call):
    vpn, remaining = call(
        B, vpn_functions.request_vpn_and_remaining, timeout=_WAIT
    )
    assert vpn == B
    assert 0 < remaining <= _WAIT


def test_request_without_timeout(call):
    assert call(A, vpn_functions.request_vpn_and_remaining) == (A, None)


def test_no_request_outside_a_call():
    assert current_request() is None


@pytest.mark.parametrize('move', [False, True], ids=['same', 'moved'])
def test_timeout(call, method, tmp_path, move):
    """The worker is killed; the thread's connection is interrupted."""
    call(A, vpn_functions.echo, 1)  # Not timing the helper's start.
    started, ended = tmp_path / 'started', tmp_path / 'ended'
    start = time.monotonic()
    with pytest.raises(TimeoutError, match='within 1 s'):
        call(
            A,
            vpn_functions.wait_on_registered,
            str(started),
            str(ended),
            move,
            timeout=1,
        )
    assert 1 <= time.monotonic() - start < 2

    if method == 'process':
        assert _ended(int(started.read_text()), _WAIT)
        assert not ended.exists()
    else:
        _wait_until(
            lambda: ended.exists() and ended.read_text(),
            'the connection is interrupted',
        )
        assert ended.read_text() == "b'' True"


def test_connection_registered_after_timeout_is_refused(tmp_path):
    ended = tmp_path / 'ended'
    with pytest.raises(TimeoutError):
        call_in_vpn(
            A,
            vpn_functions.register_late,
            str(ended),
            timeout=0.3,
            execution_method='thread',
        )
    _wait_until(
        lambda: ended.exists() and ended.read_text(),
        'the connection is refused',
    )


def test_registered_connection_is_unusable_by_a_later_call(call, method):
    call(A, vpn_functions.keep_connection)
    if method == 'process':
        assert call(B, vpn_functions.use_kept_connection) == 'none kept'
    else:
        with pytest.raises(BrokenPipeError):
            call(B, vpn_functions.use_kept_connection)


def test_only_the_registered_connection_is_shut_down():
    """Another one has its descriptor, since it was closed."""
    assert call_in_vpn(
        A,
        vpn_functions.keep_connection_with_descriptor_of_a_registered_one,
        execution_method='thread',
    ), 'The descriptor was not reused: the test proves nothing'
    assert (
        call_in_vpn(
            A, vpn_functions.use_kept_connection, execution_method='thread'
        )
        == 'sent'
    )


# Helpers


def test_modules_are_imported_once():
    """Two workers find the module imported, by their helper."""
    calls = [
        call_in_vpn(A, vpn_functions.imported_and_run_by) for _ in range(2)
    ]
    helper = _helper(A).pid
    assert [imported_by for imported_by, _ in calls] == [helper, helper]
    workers = {run_by for _, run_by in calls}
    assert len(workers) == 2
    assert not workers & {helper, os.getpid()}


def test_thread_method_starts_no_process():
    assert call_in_vpn(
        A, vpn_functions.imported_and_run_by, execution_method='thread'
    ) == (os.getpid(), os.getpid())
    assert not process_method._helpers


def test_worker_crash_does_not_end_the_helper():
    with pytest.raises(VpnCallError, match='no result'):
        call_in_vpn(A, vpn_functions.crash_python)
    helper = _helper(A)
    assert call_in_vpn(A, vpn_functions.fetch) == A
    assert _helper(A) is helper


def test_dead_helper_is_replaced():
    call_in_vpn(A, vpn_functions.fetch)
    helper = _helper(A)
    helper.kill()
    assert _ended(helper.pid, _WAIT)
    assert call_in_vpn(A, vpn_functions.fetch) == A
    assert _helper(A) is not helper


def test_recreated_vpn(call, method, vpns):
    """Calls use the new namespace, and the old helper ends."""
    call(A, vpn_functions.fetch)
    helper = _helper(A) if method == 'process' else None
    old = os.stat(execution.namespace_path(A)).st_ino
    vpns.add(A)
    assert os.stat(execution.namespace_path(A)).st_ino != old
    assert call(A, os.stat, '/proc/thread-self/ns/net').st_ino != old
    if helper is not None:
        assert helper.wait(_WAIT) == 0


def test_down_ends_the_helper(tmp_path):
    call_in_vpn(A, vpn_functions.fetch)
    helper = _helper(A)
    down(A, state_dir=tmp_path / 'state')
    assert helper.wait(_WAIT) == 0


def test_helper_ends_when_its_namespace_is_deleted(vpns):
    """As when another process takes the VPN down."""
    call_in_vpn(A, vpn_functions.fetch)
    helper = _helper(A)
    vpns.remove(A)
    assert helper.wait(_WAIT) == 0


def test_stuck_helper_is_replaced(tmp_path, monkeypatch):
    """A call waiting behind the one that is stuck still runs."""
    (tmp_path / 'stuck_module.py').write_text(_STUCK_MODULE)
    monkeypatch.syspath_prepend(tmp_path)
    monkeypatch.setattr(process_method, '_STUCK_AFTER', 1)
    import stuck_module

    with ThreadPoolExecutor(1) as pool:
        stuck = pool.submit(call_in_vpn, A, stuck_module.function, timeout=2)
        _wait_until(
            lambda: (
                A in process_method._helpers
                and process_method._helpers[A].waiting_since is not None
            ),
            'the helper has the first call',
        )
        assert call_in_vpn(A, vpn_functions.fetch, timeout=_WAIT) == A
        with pytest.raises(TimeoutError):
            stuck.result()


def test_helper_and_worker_end_with_the_application(tmp_path):
    started = tmp_path / 'started'
    with subprocess.Popen(
        [
            sys.executable,
            '-c',
            _APPLICATION,
            str(execution.NAMESPACES_DIR),
            str(started),
            str(tmp_path / 'ended'),
        ],
        stdout=subprocess.PIPE,
        text=True,
        env={**os.environ, 'PYTHONPATH': os.path.dirname(__file__)},
    ) as application:
        try:
            helper = int(application.stdout.readline())
            _wait_until(
                lambda: started.exists() and started.read_text(),
                'the worker runs',
            )
            worker = int(started.read_text())
            assert not _ended(helper, 0)
            assert not _ended(worker, 0)
        finally:
            application.kill()
    assert _ended(helper, _WAIT)
    assert _ended(worker, _WAIT)


# connect_in_vpn()


def test_connect_uses_its_vpn():
    for name in (A, B):
        with connect_in_vpn(name, *ADDRESS, timeout=_WAIT) as connection:
            assert connection.gettimeout() is None
            connection.sendall(b'GET /0 HTTP/1.1\r\n\r\n')
            data = b''
            while chunk := connection.recv(65536):
                data += chunk
        assert f'"vpn": "{name}"'.encode() in data


def test_connect_refused():
    with pytest.raises(OSError, match='refused'):
        connect_in_vpn(A, ADDRESS[0], 1, timeout=_WAIT)


def test_connect_vpn_not_up():
    with pytest.raises(VpnCallError, match='not up'):
        connect_in_vpn('test-not-up', *ADDRESS, timeout=_WAIT)
