"""
The guard that keeps the tests off the network. No test here connects, and none switches a layer off.

Where a socket would be needed, the guard is only told that something happens, as Python itself would do.
"""

import asyncio
import os
import socket
import subprocess
import sys

import pytest

from network_guard import CHILD_REFUSED, GUARD, os_isolation

ADDRESS = ("192.0.2.1", 443)  # reserved for documentation; it belongs to nobody


@pytest.fixture
def refused(network_guard):
    """What was refused. The test must clear it, otherwise it fails."""
    return network_guard.blocked


def test_guard_works():
    assert GUARD.verify() is None


@pytest.mark.parametrize("family", [socket.AF_INET, socket.AF_INET6])
@pytest.mark.parametrize("kind", [socket.SOCK_STREAM, socket.SOCK_DGRAM])
def test_no_socket_for_the_network_can_be_created(refused, family, kind):
    """So nothing can connect, whatever function it would use."""
    with pytest.raises(AssertionError):
        socket.socket(family, kind)
    assert refused == ["socket.__new__"]
    refused.clear()


@pytest.mark.parametrize("event", [
    "socket.connect", "socket.sendto", "socket.sendmsg", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname",
    "socket.gethostbyaddr", "socket.getnameinfo", "socket.not_known_yet",
])
def test_what_python_reports_is_refused(refused, event):
    with pytest.raises(AssertionError):
        sys.audit(event, None, ADDRESS)
    assert refused == [event]
    refused.clear()


def test_connections_of_asyncio_are_refused(refused):
    async def attempt():
        await asyncio.open_connection(*ADDRESS)

    with pytest.raises(AssertionError):
        asyncio.run(attempt())
    assert refused == ["no_network"]
    refused.clear()


@pytest.mark.skipif(sys.platform != "win32", reason="exists only on Windows")
@pytest.mark.parametrize("name", ["connect", "sendto"])
def test_functions_that_windows_does_not_report_are_refused(refused, name):
    """There is no socket in this call, so it could not connect either if it were not refused."""
    from asyncio.windows_events import IocpProactor

    with pytest.raises(AssertionError):
        getattr(IocpProactor, name)(None, None, ADDRESS)
    assert refused == ["no_network"]
    refused.clear()


def test_refused_attempt_that_the_program_hides_still_counts(refused):
    try:
        socket.socket()
    except Exception:
        pass
    assert refused == ["socket.__new__"]
    refused.clear()


def test_asyncio_works_without_the_network():
    """Its own pair of sockets is allowed: on Windows two sockets at 127.0.0.1."""
    async def answer():
        await asyncio.sleep(0)
        return 42

    assert asyncio.run(answer()) == 42
    first, second = socket.socketpair()
    with first, second:
        first.sendall(b"x")
        assert second.recv(1) == b"x"


@pytest.mark.parametrize("code", [
    "import socket; socket.socket()",
    "import socket\ntry: socket.socket()\nexcept BaseException: pass",
    "import sys; sys.audit('socket.getaddrinfo', 'example.invalid', 1)",
])
def test_processes_that_the_tests_start_are_ended_when_they_try(run_python, code):
    status, _, errors = run_python("-c", code)
    assert status == CHILD_REFUSED and b"tried to use the network" in errors


def test_processes_without_the_fixture_are_guarded_too():
    """The tests of the older scripts start Python by themselves."""
    done = subprocess.run([sys.executable, "-c", "import socket; socket.socket()"], capture_output=True, timeout=60)
    assert done.returncode == CHILD_REFUSED


def test_isolation_by_the_system():
    """``UDEMY_TESTS_ISOLATED=1`` says that the run was started without a network. Then that must be true."""
    if os.environ.get("UDEMY_TESTS_ISOLATED") != "1":
        pytest.skip("not run: this run was not started with a network isolation of the system")
    assert os_isolation()
