"""
tests/test_phase7_3_component2_2_3_b_auth_service.py
====================================================

Component 2.2.3-B: read-only session inspection, per-operation session lock,
single-client lifecycle, direct-RPC health checks, and safe logout.

Everything is synthetic: session databases are built under ``tmp_path``, clients
are fakes, and an autouse fixture makes any real Telegram connection fail.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from telethon import TelegramClient, errors
from telethon.sessions import SQLiteSession
from telethon.tl.functions.auth import LogOutRequest
from telethon.tl.functions.updates import GetStateRequest
from telethon.tl.types.auth import LoggedOut

from udemy_common import telegram_auth_service as auth
from udemy_common.telegram_auth_service import (
    AuthStatus,
    LogoutStatus,
    SessionLockError,
    SessionLockTimeoutError,
    SessionOperationLock,
    SessionState,
    TelegramAuthService,
    TelegramAuthServiceError,
    inspect_session,
)
from udemy_common.paths import resolve_runtime_paths
from udemy_link_manager.services.scraper_runner import check_external_scraper_lock
from udemy_scraper import cli, file_lock, scanner
from udemy_scraper.checkpoint_manager import Checkpoint

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SYNTHETIC_ID = 12345678
_SYNTHETIC_HASH = "valid_test_hash_value"
_KEY_MARKER = b"SYNTHKEY"
_SYNTHETIC_KEY = _KEY_MARKER * 32  # 256 bytes, like a real key
_SERVER_MARKER = "synthetic-server.invalid"
_SECRETS = (_KEY_MARKER.decode(), _KEY_MARKER.hex(), _SERVER_MARKER, str(_SYNTHETIC_ID), _SYNTHETIC_HASH)


# ── synthetic fixtures ────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def forbid_real_telegram(monkeypatch):
    """No test in this module may open a Telegram connection."""

    async def refuse(*_args, **_kwargs):
        raise AssertionError("a test tried to open a real Telegram connection")

    monkeypatch.setattr("telethon.network.connection.connection.Connection.connect", refuse)


def _make_session(stem, version=8, *, key=_SYNTHETIC_KEY, rows=1, dc=2, port=443):
    """Create a synthetic session database with the layout Telethon had at ``version``."""
    path = Path(str(stem) + ".session")
    path.parent.mkdir(parents=True, exist_ok=True)
    session_columns = "dc_id integer primary key, server_address text, port integer, auth_key blob"
    values = [dc, _SERVER_MARKER, port, key]
    if version >= 5:
        session_columns += ", takeout_id integer"
        values.append(None)
    if version >= 8:
        session_columns += ", tmp_auth_key blob"
        values.append(b"")
    entity_columns = "id integer primary key, hash integer not null, username text, phone integer, name text"
    if version >= 7:
        entity_columns += ", date integer"

    db = sqlite3.connect(path)
    db.execute("create table version (version integer primary key)")
    db.execute("insert into version values (?)", (version,))
    db.execute(f"create table sessions ({session_columns})")
    db.execute(f"create table entities ({entity_columns})")
    if version == 2:
        db.execute("create table sent_files (md5_digest blob, file_size integer, file_id integer)")
    elif version >= 3:
        db.execute(
            "create table sent_files (md5_digest blob, file_size integer, type integer,"
            " id integer, hash integer, primary key(md5_digest, file_size, type))"
        )
    if version >= 4:
        db.execute(
            "create table update_state (id integer primary key, pts integer, qts integer,"
            " date integer, seq integer)"
        )
    for offset in range(rows):
        row = [dc + offset if isinstance(dc, int) else dc] + values[1:]
        db.execute(f"insert into sessions values ({','.join('?' * len(row))})", row)
    db.commit()
    db.close()
    return path


def _snapshot(folder: Path) -> dict:
    return {
        p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in sorted(folder.iterdir()) if p.is_file()
    }


def _edit(path: Path, *statements: str) -> None:
    db = sqlite3.connect(path)
    for statement in statements:
        db.execute(statement)
    db.commit()
    db.close()


@pytest.fixture
def stem(tmp_path):
    return tmp_path / "sessions" / "udemy_session"


@pytest.fixture
def lock_path(tmp_path):
    return tmp_path / "root" / ".extractor.lock"


class _FakeClient:
    """Telethon stand-in: records calls, holds no file, and talks to nobody."""

    def __init__(self, *, connect_error=None, rpc=None, disconnect_error=None, stuck=False):
        self.connect_error = connect_error
        self.rpc = rpc or {}
        self.disconnect_error = disconnect_error
        self.stuck = stuck
        self.flood_sleep_threshold = 60
        self.requests = []
        self.thresholds = []
        self.connect_calls = 0
        self.disconnect_calls = 0
        self._connected = False

    async def connect(self):
        self.connect_calls += 1
        if self.connect_error == "hang":
            await asyncio.sleep(3600)
        if self.connect_error is not None:
            raise self.connect_error
        self._connected = True

    def is_connected(self):
        return self._connected

    async def disconnect(self):
        self.disconnect_calls += 1
        if self.disconnect_error == "hang":
            await asyncio.sleep(3600)
        if self.disconnect_error is not None:
            raise self.disconnect_error
        self._connected = self.stuck

    async def __call__(self, request):
        self.requests.append(type(request))
        self.thresholds.append(self.flood_sleep_threshold)
        outcome = self.rpc.get(type(request))
        if outcome == "hang":
            await asyncio.sleep(3600)
        if isinstance(outcome, BaseException):
            raise outcome
        if outcome is not None:
            return outcome
        return LoggedOut() if isinstance(request, LogOutRequest) else SimpleNamespace(pts=1)

    async def log_out(self):
        raise AssertionError("client.log_out() deletes the session itself and must not be used")

    async def start(self, *_args, **_kwargs):
        raise AssertionError("the service must never sign in or prompt")


@pytest.fixture
def make_service(stem, lock_path):
    """Build a service whose factory hands out ``client`` and counts constructions."""

    def build(client=None, **options):
        created = []

        def factory(session, api_id, api_hash):
            # The lock must already be held whenever a client comes into being.
            assert check_external_scraper_lock(lock_path) is True
            created.append((session, api_id, api_hash))
            return client

        options.setdefault("client_factory", factory)
        options.setdefault("credential_resolver", lambda: (_SYNTHETIC_ID, _SYNTHETIC_HASH))
        options.setdefault("lock_timeout_seconds", 0.0)
        service = TelegramAuthService(session_stem=stem, lock_file=lock_path, **options)
        service.created = created
        return service

    return build


def _assert_lock_free(lock_path):
    assert not lock_path.exists()
    with SessionOperationLock(lock_path):
        pass


async def _until(condition, task):
    """Wait for ``condition``, but not beyond the end of ``task``."""
    while not condition() and not task.done():
        await asyncio.sleep(0.01)


def _assert_secret_free(*texts):
    for text in texts:
        for secret in _SECRETS:
            assert secret not in text


# ── B1: read-only session inspection ──────────────────────────────────────


class TestSessionInspection:
    @pytest.mark.parametrize("version", range(1, 9))
    def test_supported_versions_are_recognised_and_left_untouched(self, stem, version):
        path = _make_session(stem, version)
        before = _snapshot(path.parent)

        result = inspect_session(stem)

        assert result.state is SessionState.LOCAL_VALID
        assert result.schema_version == version
        assert result.needs_schema_upgrade is (version < 8)
        assert result.auth_key_present is True
        assert result.sidecars_present == ()
        assert _snapshot(path.parent) == before

    @pytest.mark.parametrize("version", range(1, 9))
    def test_upgrade_supported_matches_what_telethon_really_does(self, stem, version):
        path = _make_session(stem, version)
        predicted = inspect_session(stem)
        try:
            session = SQLiteSession(str(path))
        except sqlite3.OperationalError:
            opened = False
        else:
            opened = True
            session.close()
        assert predicted.usable is opened
        assert opened is (version != 1)

    def test_database_written_by_telethon_itself_is_recognised(self, stem):
        stem.parent.mkdir(parents=True)
        session = SQLiteSession(str(stem))
        session.save()
        session.close()
        result = inspect_session(stem)
        assert (result.state, result.reason) == (SessionState.UNINITIALIZED, "no_authorization_key")
        assert result.schema_version == auth.MAX_SESSION_SCHEMA_VERSION

    def test_installed_telethon_schema_is_the_newest_supported(self):
        from telethon.sessions import sqlite as telethon_sqlite

        assert telethon_sqlite.CURRENT_VERSION == auth.MAX_SESSION_SCHEMA_VERSION
        assert telethon_sqlite.EXTENSION == auth.SESSION_EXTENSION

    def test_missing_session_creates_neither_file_nor_folder(self, stem):
        assert inspect_session(stem).state is SessionState.MISSING
        assert not stem.parent.exists()
        stem.parent.mkdir()
        assert inspect_session(stem).state is SessionState.MISSING
        assert list(stem.parent.iterdir()) == []

    def test_file_name_rule_matches_telethon(self, tmp_path):
        assert auth.session_file_path(tmp_path / "a.b") == tmp_path / "a.b.session"
        assert auth.session_file_path(tmp_path / "a.session") == tmp_path / "a.session"

    def test_connection_is_read_only_and_query_only(self, stem):
        _make_session(stem)
        seen = []
        real_schema_check = auth._inspect_schema

        def check(connection):
            assert connection.execute("PRAGMA query_only").fetchone() == (1,)
            with pytest.raises(sqlite3.OperationalError):
                connection.execute("delete from sessions")
            # mode=ro alone also refuses the write.
            connection.execute("PRAGMA query_only = OFF")
            with pytest.raises(sqlite3.OperationalError, match="readonly"):
                connection.execute("delete from sessions")
            connection.execute("PRAGMA query_only = ON")
            seen.append(True)
            return real_schema_check(connection)

        with patch.object(auth, "_inspect_schema", check):
            assert inspect_session(stem).state is SessionState.LOCAL_VALID
        assert seen == [True]

    def test_refuses_to_continue_without_query_only(self, stem):
        path = _make_session(stem)
        db = sqlite3.connect(path)
        try:
            assert auth._inspect_schema(db)["reason"] == "query_only_unavailable"
        finally:
            db.close()

    def test_key_never_leaves_sqlite(self, stem):
        _make_session(stem)
        rows, statements = [], []

        class SpyCursor(sqlite3.Cursor):
            def fetchone(self):
                row = super().fetchone()
                rows.append(row)
                return row

            def fetchall(self):
                fetched = super().fetchall()
                rows.extend(fetched)
                return fetched

            def __next__(self):
                row = super().__next__()
                rows.append(row)
                return row

        class SpyConnection(sqlite3.Connection):
            def execute(self, *arguments):
                return self.cursor(SpyCursor).execute(*arguments)

        real_connect = sqlite3.connect

        def connect(*args, **kwargs):
            connection = real_connect(*args, factory=SpyConnection, **kwargs)
            connection.set_trace_callback(statements.append)
            return connection

        with patch.object(auth.sqlite3, "connect", connect):
            result = inspect_session(stem)

        assert result.auth_key_present is True
        assert (1, 1, 256) in rows  # the spy does see what is fetched
        assert not any(isinstance(value, bytes) for row in rows if row for value in row)
        _assert_secret_free(repr(rows), repr(result), json.dumps(result.to_dict()))
        key_reads = [s for s in statements if "auth_key" in s]
        assert key_reads and all("length(auth_key)" in s for s in key_reads)
        assert not any("*" in s.replace("count(*)", "") for s in statements)

    @pytest.mark.parametrize("version", [0, -3, 9, 99])
    def test_unsupported_version(self, stem, version):
        path = _make_session(stem)
        _edit(path, f"update version set version = {version}")
        before = _snapshot(path.parent)
        result = inspect_session(stem)
        assert (result.state, result.schema_version) == (SessionState.INCOMPATIBLE, version)
        assert not result.usable
        assert _snapshot(path.parent) == before

    @pytest.mark.parametrize(
        "statements, reason",
        [
            (["drop table version"], "version_table_invalid"),
            (["delete from version"], "version_value_invalid"),
            (["insert into version values (7)"], "version_value_invalid"),
            (
                ["drop table version", "create table version (version)", "insert into version values ('SYNTHKEY')"],
                "version_value_invalid",
            ),
            (["drop table sessions"], "schema_incomplete"),
            (["drop table sessions", "create view sessions as select 1 as dc_id"], "schema_incomplete"),
            (["alter table sessions add column extra text"], "schema_incomplete"),
            (["alter table sessions rename column auth_key to other"], "schema_incomplete"),
            (["drop table entities"], "schema_incomplete"),
            (["drop table sent_files"], "schema_incomplete"),
            (["drop table update_state"], "schema_incomplete"),
            (["update version set version = 7"], "schema_incomplete"),
            (["update sessions set auth_key = x'0102'"], "authorization_key_malformed"),
            (["update sessions set auth_key = 'SYNTHKEY'"], "authorization_key_malformed"),
            (["update sessions set dc_id = 0"], "server_details_malformed"),
            (["update sessions set server_address = ''"], "server_details_malformed"),
            (["update sessions set port = 70000"], "server_details_malformed"),
        ],
    )
    def test_malformed_schema_or_content(self, stem, statements, reason):
        path = _make_session(stem)
        _edit(path, *statements)
        before = _snapshot(path.parent)
        result = inspect_session(stem)
        assert (result.state, result.reason) == (SessionState.CORRUPT, reason)
        assert not result.usable
        _assert_secret_free(repr(result))
        assert _snapshot(path.parent) == before

    def test_several_session_rows(self, stem):
        _make_session(stem, rows=2)
        assert inspect_session(stem).reason == "multiple_session_rows"

    @pytest.mark.parametrize(
        "options, reason",
        [({"key": b""}, "no_authorization_key"), ({"key": None}, "no_authorization_key"), ({"rows": 0}, "no_session_row")],
    )
    def test_uninitialized(self, stem, options, reason):
        _make_session(stem, **options)
        result = inspect_session(stem)
        assert (result.state, result.reason) == (SessionState.UNINITIALIZED, reason)
        assert result.auth_key_present is False

    @pytest.mark.parametrize(
        "content, reason",
        [(b"", "empty_file"), (b"SYNTHKEY", "not_a_sqlite_database"), (b"SYNTHKEY" * 900, "not_a_sqlite_database")],
    )
    def test_not_a_database(self, stem, content, reason):
        path = Path(f"{stem}.session")
        path.parent.mkdir()
        path.write_bytes(content)
        before = _snapshot(path.parent)
        result = inspect_session(stem)
        assert (result.state, result.reason) == (SessionState.CORRUPT, reason)
        assert _snapshot(path.parent) == before

    def test_truncated_and_damaged_databases(self, stem):
        path = _make_session(stem)
        good = path.read_bytes()
        for damaged in (good[: len(good) // 2], good[:100] + b"\xff" * (len(good) - 100)):
            path.write_bytes(damaged)
            before = _snapshot(path.parent)
            assert inspect_session(stem).state is SessionState.CORRUPT
            assert _snapshot(path.parent) == before

    def test_folder_in_place_of_the_file(self, stem):
        Path(f"{stem}.session").mkdir(parents=True)
        assert inspect_session(stem).reason == "not_a_regular_file"

    def test_unreadable_file(self, stem):
        _make_session(stem)
        with patch.object(auth, "_read_header", side_effect=PermissionError("SYNTHKEY")):
            result = inspect_session(stem)
        assert (result.state, result.reason) == (SessionState.INACCESSIBLE, "file_unavailable")

    def test_wal_database_is_not_opened(self, stem):
        # Even a mode=ro connection would create -wal and -shm files here.
        path = _make_session(stem)
        _edit(path, "PRAGMA journal_mode = wal")
        before = _snapshot(path.parent)
        assert list(before) == [path.name]
        assert inspect_session(stem).reason == "wal_mode_not_supported"
        assert _snapshot(path.parent) == before

    def test_interrupted_write_is_reported_and_not_rolled_back(self, stem, tmp_path):
        path = _make_session(stem)
        writer = sqlite3.connect(path)
        writer.execute("PRAGMA cache_size = 1")
        writer.execute("begin")
        writer.executemany("insert into entities values (?,1,?,1,'x',1)", [(i, "u" * 400) for i in range(300)])
        crashed = tmp_path / "crashed"
        crashed.mkdir()
        for name in (path.name, path.name + "-journal"):
            (crashed / name).write_bytes((path.parent / name).read_bytes())
        writer.rollback()
        writer.close()

        before = _snapshot(crashed)
        result = inspect_session(crashed / stem.name)
        assert (result.state, result.reason) == (SessionState.INACCESSIBLE, "recovery_required")
        assert result.sidecars_present == ("-journal",)
        assert _snapshot(crashed) == before

    def test_exclusively_locked_database_reports_busy(self, stem):
        path = _make_session(stem)
        writer = sqlite3.connect(path, isolation_level=None)
        try:
            writer.execute("begin exclusive")
            # POSIX only: closing the header read would drop this process's own lock.
            with patch.object(auth, "_read_header", return_value=b"SQLite format 3\x00" + b"\x10\x00\x01\x01"):
                result = inspect_session(stem, busy_timeout_seconds=0)
        finally:
            writer.close()
        assert (result.state, result.reason) == (SessionState.INACCESSIBLE, "database_busy")

    def test_special_characters_cannot_drop_read_only_mode(self, tmp_path):
        folder = tmp_path / "we ird#100%41&mode=rwc"
        stem = folder / "s#%3f"
        _make_session(stem)
        before = _snapshot(folder)
        assert inspect_session(stem).state is SessionState.LOCAL_VALID
        assert _snapshot(folder) == before

    def test_read_only_uri_forms(self):
        from pathlib import PureWindowsPath

        assert auth._read_only_uri(PureWindowsPath(r"D:\a b\s.session")) == "file:///D:/a%20b/s.session?mode=ro"
        assert auth._read_only_uri(PureWindowsPath(r"\\host\share\s")) == "file:////host/share/s?mode=ro"

    def test_module_import_needs_neither_telethon_nor_qt(self):
        code = (
            "import sys, udemy_common.telegram_auth_service\n"
            "bad = [m for m in sys.modules if m.split('.')[0] in ('telethon', 'PySide6', 'udemy_scraper', 'config')]\n"
            "assert not bad, bad\n"
        )
        run = subprocess.run(
            [sys.executable, "-c", code], cwd=_REPO_ROOT / "src", capture_output=True, text=True, timeout=60
        )
        assert run.returncode == 0, run.stderr


# ── B2: session lock ──────────────────────────────────────────────────────

_HOLDER = """
import sys, pathlib
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/src"]
from udemy_scraper import file_lock
assert file_lock.acquire_lock(pathlib.Path(sys.argv[2]))
print("held", flush=True)
sys.stdin.readline()
file_lock.release_lock(pathlib.Path(sys.argv[2]))
print("released", flush=True)
"""


class TestSessionOperationLock:
    def test_lifecycle(self, lock_path):
        lock = SessionOperationLock(lock_path)
        with lock:
            assert lock.held
            if sys.platform != "win32":  # Windows denies reading the locked byte
                assert lock_path.read_text() == str(os.getpid())
            with pytest.raises(SessionLockError):
                lock.try_acquire()  # not reentrant
            assert lock.held
        assert not lock.held
        lock.release()  # idempotent
        _assert_lock_free(lock_path)

    def test_released_when_the_body_raises(self, lock_path):
        with pytest.raises(KeyError):
            with SessionOperationLock(lock_path):
                raise KeyError("synthetic")
        _assert_lock_free(lock_path)

    def test_excludes_scraper_lock_and_is_visible_to_the_link_manager(self, lock_path):
        with SessionOperationLock(lock_path):
            assert file_lock.acquire_lock(lock_path) is False
            assert file_lock._lock_handle is None
            assert check_external_scraper_lock(lock_path) is True
        assert check_external_scraper_lock(lock_path) is False

    def test_is_excluded_by_scraper_lock_and_leaves_it_intact(self, lock_path):
        assert file_lock.acquire_lock(lock_path) is True
        try:
            handle = file_lock._lock_handle
            size = lock_path.stat().st_size
            other = SessionOperationLock(lock_path)
            assert other.try_acquire() is False
            with pytest.raises(SessionLockTimeoutError):
                other.acquire(0.1)
            other.release()
            assert file_lock._lock_handle is handle
            assert lock_path.stat().st_size == size > 0  # not truncated
            assert check_external_scraper_lock(lock_path) is True
        finally:
            file_lock.release_lock(lock_path)
        _assert_lock_free(lock_path)

    def test_interoperates_with_a_scraper_in_another_process(self, lock_path):
        holder = subprocess.Popen(
            [sys.executable, "-c", _HOLDER, str(_REPO_ROOT), str(lock_path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        try:
            assert holder.stdout.readline().strip() == "held"
            lock = SessionOperationLock(lock_path)
            assert lock.try_acquire() is False
            holder.stdin.write("\n")
            holder.stdin.flush()
            lock.acquire(30)
            assert holder.stdout.readline().strip() == "released"
            assert check_external_scraper_lock(lock_path) is True
            lock.release()
        finally:
            holder.stdin.close()
            holder.stdout.close()
            holder.wait(timeout=30)
        _assert_lock_free(lock_path)

    def test_stale_lock_file_of_a_dead_process_does_not_block(self, lock_path):
        lock_path.parent.mkdir(parents=True)
        lock_path.write_text("999999999")
        with SessionOperationLock(lock_path):
            pass
        _assert_lock_free(lock_path)

    @pytest.mark.anyio
    async def test_waiting_does_not_block_the_event_loop(self, lock_path):
        first, second = SessionOperationLock(lock_path), SessionOperationLock(lock_path)
        first.acquire()

        async def release_soon():
            await asyncio.sleep(0.15)
            first.release()

        task = asyncio.create_task(release_soon())
        await second.acquire_async(10)
        assert second.held and task.done()
        second.release()

    @pytest.mark.anyio
    async def test_cancelled_wait_leaves_nothing_behind(self, lock_path):
        with SessionOperationLock(lock_path):
            waiting = SessionOperationLock(lock_path)
            task = asyncio.create_task(waiting.acquire_async(60))
            await asyncio.sleep(0.05)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert not waiting.held
        _assert_lock_free(lock_path)

    def test_unusable_lock_path_is_not_reported_as_contention(self, tmp_path):
        blocker = tmp_path / "file"
        blocker.write_text("x")
        with pytest.raises(SessionLockError) as info:
            SessionOperationLock(blocker / "sub" / ".extractor.lock").acquire()
        assert not isinstance(info.value, SessionLockTimeoutError)

    def test_failed_pid_write_releases_the_os_lock(self, lock_path):
        lock = SessionOperationLock(lock_path)
        real_open = lock._open

        class BrokenWrite:
            def __init__(self, handle):
                self._handle = handle

            def write(self, _data):
                raise OSError("synthetic disk full")

            def __getattr__(self, name):
                return getattr(self._handle, name)

        with patch.object(lock, "_open", lambda: BrokenWrite(real_open())):
            with pytest.raises(SessionLockError):
                lock.try_acquire()
        assert not lock.held
        with SessionOperationLock(lock_path):
            pass

    def test_lock_on_an_already_unlinked_file_is_not_ownership(self, lock_path):
        lock = SessionOperationLock(lock_path)
        if sys.platform == "win32":
            # The race cannot happen: Windows refuses to delete an open lock file.
            with lock, pytest.raises(PermissionError):
                lock_path.unlink()
            return
        real_lock_byte = SessionOperationLock._lock_byte

        def holder_unlinks_first(handle):
            lock_path.unlink()
            return real_lock_byte(handle)

        with patch.object(lock, "_lock_byte", holder_unlinks_first):
            assert lock.try_acquire() is False
        assert lock.try_acquire() is True
        lock.release()

    def test_windows_code_path(self, lock_path, monkeypatch):
        """Real on Windows; elsewhere ``msvcrt.locking`` is emulated with flock."""
        if sys.platform != "win32":
            import fcntl

            def locking(fd, mode, size):
                assert (os.lseek(fd, 0, os.SEEK_CUR), size) == (0, 1)
                fcntl.flock(fd, fcntl.LOCK_UN if mode == 0 else fcntl.LOCK_EX | fcntl.LOCK_NB)

            fake = SimpleNamespace(LK_UNLCK=0, LK_NBLCK=2, locking=locking)
            monkeypatch.setitem(sys.modules, "msvcrt", fake)
            monkeypatch.setattr(auth, "sys", SimpleNamespace(platform="win32"))
        first, second = SessionOperationLock(lock_path), SessionOperationLock(lock_path)
        with first:
            assert second.try_acquire() is False
            assert lock_path.exists()
        assert not lock_path.exists()
        # A file that is being deleted right now is contention, not a failure.
        with patch.object(auth.os, "open", side_effect=PermissionError("synthetic")):
            assert second.try_acquire() is False
        with second:
            pass
        assert not lock_path.exists()


# ── B3: single-client lifecycle ───────────────────────────────────────────


class TestAuthenticatedClient:
    pytestmark = pytest.mark.anyio

    async def test_one_client_connected_probed_and_disconnected_under_the_lock(
        self, stem, lock_path, make_service
    ):
        _make_session(stem)
        client = _FakeClient()
        service = make_service(client)
        async with service.authenticated_client() as lease:
            assert lease.client is client
            assert lease.report.ok and lease.client_disconnected is None
            assert check_external_scraper_lock(lock_path) is True
            assert client.disconnect_calls == 0
            _assert_secret_free(repr(lease), json.dumps(lease.report.to_dict()))
        assert lease.client_disconnected is True
        assert service.created == [(str(stem), _SYNTHETIC_ID, _SYNTHETIC_HASH)]
        assert (client.connect_calls, client.disconnect_calls) == (1, 1)
        assert client.requests == [GetStateRequest]
        assert client.thresholds == [0] and client.flood_sleep_threshold == 60
        _assert_lock_free(lock_path)

    async def test_body_exception_propagates_after_cleanup(self, stem, lock_path, make_service):
        _make_session(stem)
        client = _FakeClient()
        error = ConnectionError("raised by the caller")
        with pytest.raises(ConnectionError) as info:
            async with make_service(client).authenticated_client():
                raise error
        assert info.value is error
        assert client.disconnect_calls == 1
        _assert_lock_free(lock_path)

    async def test_cancellation_disconnects_and_unlocks(self, stem, lock_path, make_service):
        _make_session(stem)
        client = _FakeClient()
        entered = asyncio.Event()

        async def work():
            async with make_service(client).authenticated_client():
                entered.set()
                await asyncio.sleep(3600)

        task = asyncio.create_task(work())
        await _until(entered.is_set, task)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert client.disconnect_calls == 1
        _assert_lock_free(lock_path)

    async def test_cancellation_while_connecting(self, stem, lock_path, make_service):
        _make_session(stem)
        client = _FakeClient(connect_error="hang")
        task = asyncio.create_task(make_service(client).check_health())
        await _until(lambda: client.connect_calls, task)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert client.disconnect_calls == 1
        _assert_lock_free(lock_path)

    @pytest.mark.parametrize("problem", [RuntimeError("SYNTHKEY"), "hang"])
    async def test_failed_disconnect_is_reported_and_still_unlocks(
        self, stem, lock_path, make_service, caplog, problem
    ):
        _make_session(stem)
        client = _FakeClient(disconnect_error=problem)
        with caplog.at_level(logging.DEBUG):
            async with make_service(client, disconnect_timeout_seconds=0.05).authenticated_client() as lease:
                pass
        assert lease.client_disconnected is False
        assert client.disconnect_calls == 1
        assert "did not disconnect cleanly" in caplog.text
        _assert_secret_free(caplog.text)
        _assert_lock_free(lock_path)

    async def test_no_client_is_created_without_a_usable_session(self, stem, lock_path, make_service):
        service = make_service(_FakeClient())
        for prepare, status in (
            (lambda: None, AuthStatus.SESSION_MISSING),
            (lambda: _make_session(stem, key=b""), AuthStatus.SESSION_NOT_SIGNED_IN),
            (lambda: Path(f"{stem}.session").write_bytes(b"junk"), AuthStatus.SESSION_UNUSABLE),
            (lambda: (Path(f"{stem}.session").unlink(), _make_session(stem, 1)), AuthStatus.SESSION_UNUSABLE),
        ):
            prepare()
            with pytest.raises(TelegramAuthServiceError) as info:
                async with service.authenticated_client():
                    pytest.fail("no client may be provided")
            assert info.value.report.status is status
            assert info.value.report.session is not None
            _assert_lock_free(lock_path)
        assert service.created == []

    async def test_missing_session_stays_missing(self, stem, make_service):
        assert (await make_service().check_health()).status is AuthStatus.SESSION_MISSING
        assert not stem.parent.exists()

    async def test_contention_with_a_running_scraper(self, stem, lock_path, make_service):
        _make_session(stem)
        service = make_service(_FakeClient(), lock_timeout_seconds=0.05)
        assert file_lock.acquire_lock(lock_path)
        try:
            assert (await service.check_health()).status is AuthStatus.LOCK_BUSY
            assert service.created == []
            assert check_external_scraper_lock(lock_path) is True
        finally:
            file_lock.release_lock(lock_path)
        assert (await service.check_health()).ok

    async def test_second_operation_is_refused_instead_of_deadlocking(self, stem, make_service):
        _make_session(stem)
        client = _FakeClient()
        service = make_service(client)
        async with service.authenticated_client() as lease:
            assert (await service.check_health()).status is AuthStatus.LOCK_BUSY
            assert (await service.logout(confirmed=True)).failure.status is AuthStatus.LOCK_BUSY
            # The supported way: reuse the client this operation already has.
            assert (await service.check_health(client=lease.client)).ok
        assert len(service.created) == 1
        assert LogOutRequest not in client.requests

    async def test_unusable_lock_file(self, stem, make_service, tmp_path):
        _make_session(stem)
        (tmp_path / "root").write_text("a file where the folder should be")
        assert (await make_service(_FakeClient()).check_health()).status is AuthStatus.LOCK_UNAVAILABLE

    async def test_client_constructor_failure(self, stem, lock_path, make_service):
        _make_session(stem)

        def broken(*_args):
            raise sqlite3.OperationalError("SYNTHKEY")

        report = await make_service(client_factory=broken).check_health()
        assert report.status is AuthStatus.SESSION_UNUSABLE
        assert report.client_disconnected is None
        _assert_secret_free(json.dumps(report.to_dict()))
        _assert_lock_free(lock_path)

    async def test_lease_client_works_with_the_component_2_1_scanner_handoff(self, stem, make_service, tmp_path):
        _make_session(stem)

        class ScanClient(_FakeClient):
            async def get_entity(self, target):
                return SimpleNamespace(id=1, title=str(target))

            async def iter_messages(self, _entity, **_kwargs):
                for message in ():
                    yield message

        client = ScanClient()
        with (
            patch("udemy_scraper.scanner.connect", AsyncMock(side_effect=AssertionError("no second client"))),
            patch("udemy_scraper.scanner.LATEST_RUN_OUTPUT_FILE", tmp_path / "latest.txt"),
            patch("udemy_scraper.scanner.save_checkpoint", return_value=True),
        ):
            async with make_service(client).authenticated_client() as lease:
                await scanner.run_incremental(Checkpoint(), set(), limit=5, client=lease.client)
                assert client.disconnect_calls == 0
        assert client.disconnect_calls == 1

    async def test_cli_is_refused_while_the_service_holds_the_session(self, stem, lock_path, make_service):
        _make_session(stem)
        async with make_service(_FakeClient()).authenticated_client():
            with (
                patch("udemy_scraper.cli.API_ID", _SYNTHETIC_ID),
                patch("udemy_scraper.cli.API_HASH", _SYNTHETIC_HASH),
                patch("udemy_scraper.file_lock.LOCK_FILE", lock_path),
                patch("udemy_scraper.cli.connect", AsyncMock()) as cli_connect,
            ):
                with pytest.raises(SystemExit) as info:
                    await cli.main(["--non-interactive"])
            assert info.value.code == cli.EXIT_GENERAL_ERROR
            cli_connect.assert_not_called()


class TestCredentialPrecedence:
    """The service must use the C2.2.2 order: OS environment, DPAPI, .env."""

    def _service(self, tmp_path):
        paths = resolve_runtime_paths(environ={"UDEMY_DATA_DIR": str(tmp_path / "root")})
        paths.data_root.mkdir(parents=True, exist_ok=True)
        return TelegramAuthService(runtime_paths=paths), paths

    def test_order(self, tmp_path, monkeypatch):
        service, paths = self._service(tmp_path)
        assert paths.credentials_file.parent == tmp_path / "root"
        with pytest.raises(Exception, match="not configured"):
            service._resolve_credentials()

        paths.env_file.write_text("TELEGRAM_API_ID=333\nTELEGRAM_API_HASH=synthetic_from_dotenv\n")
        assert service._resolve_credentials() == (333, "synthetic_from_dotenv")

        store = SimpleNamespace(api_id=222, api_hash="synthetic_store")
        with patch("udemy_common.env_config._inspect_protected_store", return_value=("valid", store, None)) as probe:
            assert service._resolve_credentials() == (222, "synthetic_store")
            assert probe.call_args.kwargs["credentials_file"] == paths.credentials_file
            monkeypatch.setenv("TELEGRAM_API_ID", "111")
            monkeypatch.setenv("TELEGRAM_API_HASH", "synthetic_from_os_env")
            assert service._resolve_credentials() == (111, "synthetic_from_os_env")

    @pytest.mark.anyio
    async def test_broken_store_does_not_fall_back_to_dotenv(self, tmp_path):
        service, paths = self._service(tmp_path)
        paths.env_file.write_text("TELEGRAM_API_ID=333\nTELEGRAM_API_HASH=synthetic_from_dotenv\n")
        paths.credentials_file.write_bytes(b"not an envelope")
        _make_session(paths.session_file_stem)
        with patch.object(service, "_client_factory", side_effect=AssertionError("no client")):
            report = await service.check_health()
        assert report.status is AuthStatus.CREDENTIALS_UNAVAILABLE
        assert paths.credentials_file.read_bytes() == b"not an envelope"
        assert not paths.scraper_lock_file.exists()

    def test_default_paths_are_the_runtime_paths(self, tmp_path):
        service, paths = self._service(tmp_path)
        assert service._stem() == paths.session_file_stem
        assert service._paths().scraper_lock_file.name == ".extractor.lock"


# ── B4: health check ──────────────────────────────────────────────────────

_FAILURES = [
    # (exception, status, connected, authorized)
    (ConnectionError("SYNTHKEY"), AuthStatus.CONNECTION_FAILED, False, None),
    (OSError("SYNTHKEY"), AuthStatus.CONNECTION_FAILED, False, None),
    (asyncio.TimeoutError(), AuthStatus.TIMEOUT, None, None),
    (errors.ApiIdInvalidError(request=None), AuthStatus.INVALID_CREDENTIALS, True, None),
    (errors.AuthKeyUnregisteredError(request=None), AuthStatus.UNAUTHORIZED, True, False),
    (errors.SessionPasswordNeededError(request=None), AuthStatus.UNAUTHORIZED, True, False),
    (errors.SessionRevokedError(request=None), AuthStatus.REVOKED_OR_EXPIRED, True, False),
    (errors.SessionExpiredError(request=None), AuthStatus.REVOKED_OR_EXPIRED, True, False),
    (errors.AuthKeyDuplicatedError(request=None), AuthStatus.REVOKED_OR_EXPIRED, True, False),
    (errors.UserDeactivatedBanError(request=None), AuthStatus.REVOKED_OR_EXPIRED, True, False),
    (errors.AuthKeyNotFound(), AuthStatus.REVOKED_OR_EXPIRED, True, False),
    (errors.FloodWaitError(request=None, capture=42), AuthStatus.RATE_LIMITED, True, None),
    (errors.ServerError(request=None, message="SYNTHKEY"), AuthStatus.RPC_ERROR, True, None),
    (ValueError("Request was unsuccessful SYNTHKEY"), AuthStatus.RPC_ERROR, True, None),
    (RuntimeError("SYNTHKEY"), AuthStatus.INTERNAL_ERROR, None, None),
]
_FAILURE_IDS = [type(case[0]).__name__ for case in _FAILURES]


class TestHealthCheck:
    pytestmark = pytest.mark.anyio

    @pytest.mark.parametrize("stage", ["connect", "request"])
    @pytest.mark.parametrize("error, status, connected, authorized", _FAILURES, ids=_FAILURE_IDS)
    async def test_failures_are_distinguished_and_secret_free(
        self, stem, lock_path, make_service, caplog, stage, error, status, connected, authorized
    ):
        path = _make_session(stem)
        before = _snapshot(path.parent)
        client = _FakeClient(connect_error=error) if stage == "connect" else _FakeClient(rpc={GetStateRequest: error})
        with caplog.at_level(logging.DEBUG):
            service = make_service(client)
            report = await service.check_health()
            with pytest.raises(TelegramAuthServiceError) as info:
                async with service.authenticated_client():
                    pytest.fail("no client may be provided")

        assert (report.status, report.connected, report.authorized) == (status, connected, authorized)
        assert not report.ok
        assert report.error_type == type(error).__name__
        assert report.retry_after_seconds == (42 if status is AuthStatus.RATE_LIMITED else None)
        assert report.client_disconnected is True
        assert info.value.report.status is status
        assert info.value.report.client_disconnected is True
        # The original exception, whose text may hold secrets, is not attached.
        assert info.value.__cause__ is None and info.value.__context__ is None
        _assert_secret_free(caplog.text, str(info.value), repr(report), json.dumps(report.to_dict()))
        assert client.disconnect_calls == client.connect_calls == 2
        assert _snapshot(path.parent) == before
        _assert_lock_free(lock_path)

    @pytest.mark.parametrize("options", [{"connect_error": "hang"}, {"rpc": {GetStateRequest: "hang"}}])
    async def test_timeouts(self, stem, lock_path, make_service, options):
        _make_session(stem)
        client = _FakeClient(**options)
        service = make_service(client, connect_timeout_seconds=0.05, rpc_timeout_seconds=0.05)
        report = await service.check_health()
        assert report.status is AuthStatus.TIMEOUT
        assert report.client_disconnected is True
        _assert_lock_free(lock_path)

    async def test_healthy_session(self, stem, make_service):
        _make_session(stem)
        report = await make_service(_FakeClient()).check_health()
        assert report.ok and report.connected and report.authorized and report.client_disconnected
        json.dumps(report.to_dict())

    async def test_caller_client_is_used_but_not_owned(self, make_service, lock_path):
        client = _FakeClient()
        service = make_service()
        disconnected = await service.check_health(client=client)
        assert (disconnected.status, disconnected.connected) == (AuthStatus.CONNECTION_FAILED, False)
        assert client.connect_calls == 0 and client.requests == []

        await client.connect()
        # The CLI holds the scraper lock itself; probing its client must still work.
        assert file_lock.acquire_lock(lock_path)
        try:
            report = await service.check_health(client=client)
        finally:
            file_lock.release_lock(lock_path)
        assert report.ok and report.client_disconnected is None
        assert client.requests == [GetStateRequest]
        assert (client.connect_calls, client.disconnect_calls) == (1, 0)
        assert service.created == []

    async def test_every_status_has_a_message(self):
        assert set(auth._STATUS_MESSAGES) == set(AuthStatus)


# ── safe logout ───────────────────────────────────────────────────────────


class TestLogout:
    pytestmark = pytest.mark.anyio

    @pytest.fixture
    def session(self, stem):
        """A signed-in synthetic session plus leftover sidecars and a neighbour file."""
        path = _make_session(stem)
        Path(f"{path}-journal").write_bytes(b"")
        Path(f"{path}-shm").write_bytes(b"synthetic")
        (path.parent / "other.session").write_bytes(b"unrelated")
        return path

    @pytest.mark.parametrize("arguments", [{}, {"confirmed": False}, {"confirmed": "yes"}, {"confirmed": 1}])
    async def test_requires_explicit_confirmation(self, session, make_service, lock_path, arguments):
        before = _snapshot(session.parent)
        service = make_service(_FakeClient())
        assert (await service.logout(**arguments)).status is LogoutStatus.NOT_CONFIRMED
        assert service.created == [] and not lock_path.exists()
        assert _snapshot(session.parent) == before

    async def test_success_removes_only_this_session(self, session, make_service, lock_path):
        client = _FakeClient()
        order = []
        real_disconnect, real_unlink = client.disconnect, Path.unlink

        async def disconnect():
            order.append("disconnect")
            assert session.exists()
            await real_disconnect()

        def unlink(path, *args, **kwargs):
            if path.parent == session.parent:
                order.append("unlink")
                assert check_external_scraper_lock(lock_path) is True
            return real_unlink(path, *args, **kwargs)

        client.disconnect = disconnect
        service = make_service(client)
        with patch.object(Path, "unlink", unlink):
            result = await service.logout(confirmed=True)

        assert result.ok and result.status is LogoutStatus.LOGGED_OUT
        assert (result.server_logged_out, result.client_disconnected, result.local_files_removed) == (True, True, True)
        assert result.remaining_files == () and result.failure is None
        assert client.requests == [LogOutRequest] and client.thresholds == [0]
        assert order[0] == "disconnect" and set(order[1:]) == {"unlink"}
        assert [p.name for p in session.parent.iterdir()] == ["other.session"]
        _assert_lock_free(lock_path)

        again = await service.logout(confirmed=True)
        assert again.ok and again.status is LogoutStatus.NO_LOCAL_SESSION
        assert len(service.created) == 1

    @pytest.mark.parametrize(
        "error, server_logged_out",
        [
            (errors.AuthKeyUnregisteredError(request=None), False),
            (errors.SessionRevokedError(request=None), False),
            (errors.FloodWaitError(request=None, capture=9), False),
            (errors.ServerError(request=None, message="SYNTHKEY"), None),
            (ConnectionError("SYNTHKEY"), None),
            ("hang", None),
            (RuntimeError("SYNTHKEY"), None),
            (SimpleNamespace(), None),  # an answer that is no confirmation
        ],
        ids=lambda value: type(value).__name__,
    )
    async def test_unconfirmed_server_logout_preserves_every_file(
        self, session, make_service, lock_path, caplog, error, server_logged_out
    ):
        before = _snapshot(session.parent)
        client = _FakeClient(rpc={LogOutRequest: error})
        with caplog.at_level(logging.DEBUG):
            result = await make_service(client, rpc_timeout_seconds=0.05).logout(confirmed=True)
        assert result.status is LogoutStatus.FAILED and not result.ok
        assert result.server_logged_out is server_logged_out
        assert result.failure is not None and result.local_files_removed is False
        assert result.client_disconnected is True and client.disconnect_calls == 1
        assert _snapshot(session.parent) == before
        _assert_secret_free(caplog.text, repr(result), json.dumps(result.to_dict()))
        _assert_lock_free(lock_path)

    async def test_connection_failure_never_sends_the_request(self, session, make_service):
        before = _snapshot(session.parent)
        client = _FakeClient(connect_error=ConnectionError("synthetic"))
        result = await make_service(client).logout(confirmed=True)
        assert result.status is LogoutStatus.FAILED and result.server_logged_out is False
        assert result.failure.status is AuthStatus.CONNECTION_FAILED
        assert client.requests == [] and _snapshot(session.parent) == before

    @pytest.mark.parametrize(
        "options", [{"disconnect_error": OSError("SYNTHKEY")}, {"disconnect_error": "hang"}, {"stuck": True}]
    )
    async def test_failed_disconnect_preserves_every_file(self, session, make_service, lock_path, options):
        before = _snapshot(session.parent)
        result = await make_service(_FakeClient(**options), disconnect_timeout_seconds=0.05).logout(confirmed=True)
        assert result.status is LogoutStatus.LOGGED_OUT_DISCONNECT_FAILED and not result.ok
        assert (result.server_logged_out, result.client_disconnected) == (True, False)
        assert session.name in result.remaining_files
        assert _snapshot(session.parent) == before
        _assert_lock_free(lock_path)

    async def test_cancellation_preserves_every_file(self, session, make_service, lock_path):
        before = _snapshot(session.parent)
        client = _FakeClient(rpc={LogOutRequest: "hang"})
        task = asyncio.create_task(make_service(client).logout(confirmed=True))
        await _until(lambda: client.requests, task)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert client.disconnect_calls == 1
        assert _snapshot(session.parent) == before
        _assert_lock_free(lock_path)

    @staticmethod
    def _unlink_failing_for(name):
        real_unlink = Path.unlink

        def unlink(path, *args, **kwargs):
            if path.name == name:
                raise PermissionError("synthetic: file in use")
            return real_unlink(path, *args, **kwargs)

        return patch.object(Path, "unlink", unlink)

    @pytest.mark.parametrize("suffix", ["", "-shm"])
    async def test_incomplete_removal_is_finished_by_a_second_call(self, session, make_service, lock_path, suffix):
        client = _FakeClient()
        service = make_service(client)
        with self._unlink_failing_for(session.name + suffix):
            first = await service.logout(confirmed=True)
        assert first.status is LogoutStatus.LOGGED_OUT_CLEANUP_INCOMPLETE and not first.ok
        assert first.server_logged_out is True and first.local_files_removed is False
        assert session.name + suffix in first.remaining_files

        assert file_lock.acquire_lock(lock_path)
        try:
            blocked = await service.logout(confirmed=True)
        finally:
            file_lock.release_lock(lock_path)
        assert blocked.failure.status is AuthStatus.LOCK_BUSY and blocked.server_logged_out is True

        second = await service.logout(confirmed=True)
        assert second.status is LogoutStatus.LOGGED_OUT
        assert client.requests == [LogOutRequest]  # not sent twice
        assert [p.name for p in session.parent.iterdir()] == ["other.session"]
        _assert_lock_free(lock_path)

    @pytest.mark.parametrize("suffix", ["", "-shm"])
    async def test_pending_removal_never_deletes_a_newer_session(self, session, stem, make_service, suffix):
        client = _FakeClient()
        service = make_service(client)
        with self._unlink_failing_for(session.name + suffix):
            await service.logout(confirmed=True)
        # The user signs in again before retrying.
        session.unlink(missing_ok=True)
        _make_session(stem)
        client.rpc = {LogOutRequest: errors.FloodWaitError(request=None, capture=1)}
        result = await service.logout(confirmed=True)
        assert result.status is LogoutStatus.FAILED
        assert client.requests == [LogOutRequest] * 2  # treated as a new logout
        assert session.exists()

    async def test_not_signed_in_or_unusable_sessions_are_kept(self, stem, make_service):
        service = make_service(_FakeClient())
        path = _make_session(stem, key=b"")
        result = await service.logout(confirmed=True)
        assert result.failure.status is AuthStatus.SESSION_NOT_SIGNED_IN and path.exists()
        path.write_bytes(b"junk")
        result = await service.logout(confirmed=True)
        assert result.failure.status is AuthStatus.SESSION_UNUSABLE and path.read_bytes() == b"junk"
        assert service.created == []


# ── real Telethon client object, transport replaced ───────────────────────


class TestWithRealTelethonClient:
    """
    Uses Telethon's real client and SQLite session on a synthetic file. Only the
    network layer is replaced, so session handling and disconnect are Telethon's own.
    """

    pytestmark = pytest.mark.anyio

    @pytest.fixture
    def service(self, stem, lock_path, monkeypatch):
        self.sent = []
        self.answer = None
        test = self

        async def connect(client):
            client._loop = asyncio.get_running_loop()
            client._synthetic_connected = True

        async def call(_client, _sender, request, ordered=False, flood_sleep_threshold=None):
            test.sent.append(type(request))
            if isinstance(test.answer, Exception):
                raise test.answer
            return LoggedOut() if isinstance(request, LogOutRequest) else SimpleNamespace(pts=1)

        real_disconnect = TelegramClient._disconnect

        async def disconnect(client):
            await real_disconnect(client)
            client._synthetic_connected = False

        monkeypatch.setattr(TelegramClient, "connect", connect)
        monkeypatch.setattr(TelegramClient, "_call", call)
        monkeypatch.setattr(TelegramClient, "_disconnect", disconnect)
        monkeypatch.setattr(TelegramClient, "is_connected", lambda client: client._synthetic_connected)
        return TelegramAuthService(
            session_stem=stem,
            lock_file=lock_path,
            credential_resolver=lambda: (_SYNTHETIC_ID, _SYNTHETIC_HASH),
        )

    async def test_health_check_keeps_the_key(self, stem, service):
        _make_session(stem)
        report = await service.check_health()
        assert report.ok and report.client_disconnected
        assert self.sent == [GetStateRequest]
        assert inspect_session(stem).state is SessionState.LOCAL_VALID

    async def test_logout_success_and_failure(self, stem, service):
        path = _make_session(stem)
        self.answer = errors.AuthKeyUnregisteredError(request=None)
        assert (await service.logout(confirmed=True)).status is LogoutStatus.FAILED
        assert inspect_session(stem).state is SessionState.LOCAL_VALID
        self.answer = None
        result = await service.logout(confirmed=True)
        assert result.status is LogoutStatus.LOGGED_OUT
        assert not path.exists()
