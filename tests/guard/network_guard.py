"""
Keeps the tests, and every Python process that they start, off the network.

It works in layers, and a test passes only if none of them had to refuse something:

1. No socket for another computer can be created at all. So it does not matter which function would connect it.
   asyncio on Windows, for example, connects in a way that Python does not report.
2. Connections, messages and searches for an address are refused when Python reports them.
3. ``tests/app/conftest.py`` replaces the functions of asyncio and Telethon that connect.
4. If the system itself keeps this process off the network, ``os_isolation`` says how. Only then a test lets the
   real Telethon try to connect.

What is not known is refused. There are two exceptions, and neither sends anything to another computer: the pair of
sockets that asyncio needs for itself, and a check of urllib3 that reserves a port at ::1 when it is imported.

Never switch off a layer to test another one: if that one fails, the test reaches the network.
This file must not import ``socket`` or ``asyncio``, because one test checks that the collector does not need them.
"""

import os
import sys
from pathlib import Path

FOLDER = str(Path(__file__).parent)
AF_UNIX = 1  # a connection inside the computer
HARMLESS = ("socket.gethostname",)
CHILD_REFUSED = 86  # the exit code of a process that the tests started and that tried to use the network
REFUSED = "a test tried to use the network"


class NetworkGuard:
    def __init__(self):
        self.blocked = []
        self.child = False
        self._installed = False

    def install(self, *, child=False):
        """Python has no way to remove an audit hook again, so no test can switch this off."""
        self.child = child
        if not self._installed:
            self._installed = True
            sys.addaudithook(self._check)

    def _check(self, event, arguments):
        if not event.startswith("socket.") or event in HARMLESS:
            return
        if event == "socket.__new__" and arguments[1] == AF_UNIX:
            return
        if event in ("socket.connect", "socket.bind", "socket.sendto") and isinstance(arguments[1], (str, bytes)):
            return  # the name of a local socket
        if _inside_socketpair() or _inside_check_of_urllib3(event, arguments):
            return
        self.refuse(event)

    def refuse(self, event):
        self.blocked.append(event)
        if self.child:  # the program could catch an error and go on
            sys.stderr.write(f"{REFUSED}: {event}\n")
            sys.stderr.flush()
            os._exit(CHILD_REFUSED)
        raise AssertionError(REFUSED)

    def verify(self):
        """The reason why this guard does not work, or None. It creates a socket at most, and never connects it."""
        import socket

        before = list(self.blocked)
        try:
            for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
                for family in (socket.AF_INET, socket.AF_INET6):
                    try:
                        socket.socket(family, kind).close()
                    except AssertionError:
                        continue
                    return "a socket for the network could be created"
            for event in ("socket.connect", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo", "socket.new_one"):
                try:
                    sys.audit(event, None, ("192.0.2.1", 9))  # only reports it, nothing is sent
                except AssertionError:
                    continue
                return f"{event} was not refused"
            return None
        finally:
            self.blocked[:] = before


def _inside_socketpair():
    """Whether Python's own ``socket.socketpair`` is at work. On Windows it connects two sockets at 127.0.0.1."""
    module = sys.modules.get("socket")
    if module is None:
        return False
    own_file, frame = module.socket.__init__.__code__.co_filename, sys._getframe(2)
    while frame is not None:
        code = frame.f_code
        if code.co_name in ("socketpair", "_fallback_socketpair") and code.co_filename == own_file:
            return True
        frame = frame.f_back
    return False


def _inside_check_of_urllib3(event, arguments):
    """``_has_ipv6`` creates one socket and binds it to ::1. Anything else is refused there too."""
    code = sys._getframe(2).f_code
    if event == "socket.__new__":  # reported from the constructor in socket.py
        code = sys._getframe(3).f_code
    elif event != "socket.bind" or arguments[1][:1] != ("::1",):
        return False
    return code.co_name == "_has_ipv6" and Path(code.co_filename).parts[-3:] == ("urllib3", "util", "connection.py")


def os_isolation():
    """How the operating system keeps this process off the network, or None. It sends nothing."""
    if sys.platform == "linux":
        lines = Path("/proc/self/net/dev").read_text().splitlines()[2:]
        if {line.split(":")[0].strip() for line in lines} <= {"lo"}:
            return "a network namespace of Linux without a connection to the outside"
    if sys.platform == "win32" and _in_app_container_without_network():
        return "an AppContainer of Windows without a right to use the network"
    return None


def _in_app_container_without_network():
    import ctypes
    from ctypes import wintypes

    is_app_container, capabilities = 29, 30  # TokenIsAppContainer, TokenCapabilities
    kernel, security = ctypes.WinDLL("kernel32"), ctypes.WinDLL("advapi32")
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    security.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
    security.GetTokenInformation.argtypes = (
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    )
    token = wintypes.HANDLE()
    if not security.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token)):  # 8 is TOKEN_QUERY
        return False
    try:
        def first_number(kind):
            buffer, size = ctypes.create_string_buffer(4096), wintypes.DWORD()
            if not security.GetTokenInformation(token, kind, buffer, len(buffer), ctypes.byref(size)):
                return None
            return int.from_bytes(buffer.raw[:4], "little")

        return first_number(is_app_container) == 1 and first_number(capabilities) == 0
    finally:
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.CloseHandle(token)


GUARD = NetworkGuard()
