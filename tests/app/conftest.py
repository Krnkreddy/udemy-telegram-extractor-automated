"""Everything here runs in temporary folders. The real data folder is never used."""

import asyncio
import os
import socket
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKER = Path(__file__).with_name("app_worker.py")
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests" / "guard")]
sys.dont_write_bytecode = True

from network_guard import FOLDER, GUARD  # noqa: E402
from udemy_app.services.discovery import FoundLink, Method, Source, SourceMessage, record_message  # noqa: E402
from udemy_app.services.queue import JobQueue  # noqa: E402
from udemy_app.storage.database import Database  # noqa: E402

GUARD.install()  # again, for the case that pytest was started in this folder and did not load ../conftest.py


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.fixture(autouse=True)
def isolated_folders(tmp_path, monkeypatch):
    """Even a mistake in a test cannot reach the real user folders."""
    home = tmp_path / "home"
    home.mkdir()
    for name in ("HOME", "USERPROFILE", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(home))
    monkeypatch.delenv("UDEMY_TELEGRAM_DATA_DIR", raising=False)


@pytest.fixture(autouse=True)
def no_network():
    """
    One more layer, see ``network_guard.py``: the functions that connect are replaced too.

    It does not use the ``monkeypatch`` of the test, because a test that calls ``undo`` would remove it.
    """
    def refuse(*_arguments, **_options):
        GUARD.refuse("no_network")

    with pytest.MonkeyPatch.context() as patch:
        if sys.platform == "win32":  # Python does not report these two
            for name in ("connect", "sendto"):
                patch.setattr(f"asyncio.windows_events.IocpProactor.{name}", refuse)
        for name in ("getaddrinfo", "create_connection"):
            patch.setattr(socket, name, refuse)
            patch.setattr(asyncio.BaseEventLoop, name, refuse)
        if "telethon.network.connection.connection" in sys.modules:
            patch.setattr("telethon.network.connection.connection.Connection.connect", refuse)
        yield


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def path(tmp_path):
    return tmp_path / "data.sqlite3"


@pytest.fixture
def database(path, clock):
    with Database.initialize(path, clock=clock) as opened:
        yield opened


@pytest.fixture
def queue(database, clock):
    return JobQueue(database, clock=clock)


@pytest.fixture
def add_links(database, clock):
    def add(count=1, message_id=1, prefix="page"):
        links = [
            FoundLink(f"https://example.com/{prefix}{n}", Method.ENROLL_NOW, Source.TEXT, n) for n in range(count)
        ]
        return record_message(database, SourceMessage(-100, message_id), links, clock=clock)

    return add


@pytest.fixture
def start_python():
    """Start a separate Python process that can import the application."""
    started = []

    def start(*arguments, **options):
        folders = os.pathsep.join((FOLDER, str(ROOT / "src")))  # the first one keeps the process off the network
        environment = {**os.environ, "PYTHONPATH": folders, "PYTHONDONTWRITEBYTECODE": "1"}
        environment.update(options.pop("env", {}))
        process = subprocess.Popen(
            [sys.executable, *map(str, arguments)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=environment, **options,
        )
        started.append(process)
        return process

    yield start
    for process in started:
        if process.poll() is None:
            process.kill()
        process.communicate()


@pytest.fixture
def run_together(start_python):
    """Run the same worker in several processes that begin at the same moment. Returns their outputs."""
    def run(number, *arguments):
        workers = [start_python(*arguments, stdin=subprocess.PIPE) for _ in range(number)]
        for worker in workers:
            assert worker.stdout.readline().strip() == b"ready"
        for worker in workers:
            worker.stdin.write(b"go\n")
            worker.stdin.flush()
        outputs = []
        for worker in workers:
            output, errors = worker.communicate(timeout=120)
            assert worker.returncode == 0, errors
            outputs.append(output)
        return outputs

    return run


@pytest.fixture
def run_python(start_python):
    def run(*arguments, **options):
        process = start_python(*arguments, **options)
        output, errors = process.communicate(timeout=60)
        return process.returncode, output, errors

    return run


@pytest.fixture
def crash_at_every_statement(run_python):
    """Repeat an operation in new processes that die before statement 1, 2, 3, ... until one finishes."""
    def run(mode, path, prepare, check):
        for number in range(1, 60):
            prepare()
            code, _output, errors = run_python(WORKER, mode, path, number)
            assert code in (0, 9), errors
            check(finished=code == 0)
            if code == 0:
                return number - 1
        raise AssertionError("the operation never finished")

    return run
