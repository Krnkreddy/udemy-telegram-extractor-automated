"""
tests/test_phase7_3_component2_1_auth_guard.py — Component 2.1 Auth Guard & Single-Client Handoff Tests
========================================================================================================

Verifies offline-first Component 2.1 guarantees using mocked Telethon clients and
isolated temporary paths:
1.  --non-interactive argument parsing & CLI flag compatibility.
2.  Missing API credentials exit cleanly with code 10.
3.  Invalid API credentials and Telethon ApiIdInvalidError exit with code 10 (without leaking secrets).
4.  Unauthorized / expired / revoked sessions in --non-interactive mode exit with code 11.
5.  Zero interactive prompts or stdin reads in non-interactive mode (plus fast fail on closed stdin).
6.  Auth failure prevents clear_latest_run_urls().
7.  Auth failure prevents create_timestamped_backup(label="pre_run").
8.  latest_run_links.txt stays byte-for-byte unchanged across all auth/connect failures.
9.  Zero scanner operations begin after authentication failure.
10. Single authenticated client created once and handed to incremental, full, and fill-gaps scans.
11. Scanner skips internal connect() when handed a caller-owned client.
12. CLI-owned client is disconnected exactly once on normal, backup-failure, and error paths.
13. Caller-owned client is never disconnected unexpectedly by scanner entry points.
14. Exclusive lock acquired/released cleanly across every success and failure path.
15. Network failures are not misclassified as exit 10 or exit 11 (exit 1 with backoff).
16. Existing direct scanner-call compatibility (client=None) preserved.
17. Scanner exceptions still perform single disconnect and lock release cleanup.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from telethon.errors import (
    ApiIdInvalidError,
    AuthKeyDuplicatedError,
    AuthKeyUnregisteredError,
    FloodWaitError,
    SessionRevokedError,
    UserDeactivatedBanError,
)

from udemy_scraper import cli, file_lock, scanner, storage, telegram_client
from udemy_scraper.checkpoint_manager import Checkpoint
from udemy_scraper.config import TelegramConfigurationError
from udemy_scraper.telegram_client import (
    TelegramAuthenticationRequiredError,
    connect,
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().upper()


def _isolated_latest_file(tmp_path: Path) -> Path:
    """Return isolated latest-run file strictly under tmp_path, never production data/."""
    target = storage.LATEST_RUN_OUTPUT_FILE
    assert target.parent == tmp_path, f"Expected isolated latest-run path under {tmp_path}, got {target}"
    return target


class _FakeAsyncClient:
    """Deterministic fake Telethon client recording lifecycle calls."""

    def __init__(
        self,
        *,
        authorized: bool = True,
        connect_error: Exception | None = None,
        is_auth_error: Exception | None = None,
        start_error: Exception | None = None,
        connect_sequence: list[Exception | None] | None = None,
        messages: list[object] | None = None,
        entity_error: Exception | None = None,
    ) -> None:
        self.authorized = authorized
        self.connect_error = connect_error
        self.is_auth_error = is_auth_error
        self.start_error = start_error
        self.connect_sequence = list(connect_sequence) if connect_sequence is not None else None
        self.messages = list(messages or [])
        self.entity_error = entity_error
        self.connect_calls = 0
        self.is_authorized_calls = 0
        self.start_calls = 0
        self.disconnect_calls = 0
        self.get_entity_calls = 0

    async def connect(self) -> None:
        self.connect_calls += 1
        if self.connect_sequence is not None and self.connect_sequence:
            nxt = self.connect_sequence.pop(0)
            if nxt is not None:
                raise nxt
            return
        if self.connect_error is not None:
            raise self.connect_error

    async def is_user_authorized(self) -> bool:
        self.is_authorized_calls += 1
        if self.is_auth_error is not None:
            raise self.is_auth_error
        return self.authorized

    async def start(self):
        self.start_calls += 1
        if self.start_error is not None:
            raise self.start_error
        return self

    async def disconnect(self) -> None:
        self.disconnect_calls += 1

    async def get_entity(self, target):
        self.get_entity_calls += 1
        if self.entity_error is not None:
            raise self.entity_error
        return SimpleNamespace(id=1, title=str(target))

    async def iter_messages(self, entity, **kwargs):
        for msg in self.messages:
            yield msg


class TestCliArgumentParsingAndExitConstants:
    """1. Argument parsing and exit-code constant verification."""

    def test_parse_args_non_interactive_flag(self):
        default_ns = cli.parse_args([])
        assert default_ns.non_interactive is False
        assert default_ns.full is False
        assert default_ns.fill_gaps is False
        assert default_ns.test is False

        ni_ns = cli.parse_args(["--non-interactive", "--full", "--limit", "25"])
        assert ni_ns.non_interactive is True
        assert ni_ns.full is True
        assert ni_ns.limit == 25

        gap_ns = cli.parse_args(["--fill-gaps", "--non-interactive"])
        assert gap_ns.non_interactive is True
        assert gap_ns.fill_gaps is True

    def test_exit_code_constants(self):
        assert cli.EXIT_SUCCESS == 0
        assert cli.EXIT_GENERAL_ERROR == 1
        assert cli.EXIT_INVALID_CREDENTIALS == 10
        assert cli.EXIT_AUTH_REQUIRED == 11


class TestTelegramConnectGuard:
    """2–5, 12, 15. Unit tests for connect(..., non_interactive=...) and error classification."""

    @pytest.mark.anyio
    async def test_connect_unauthorized_non_interactive_never_prompts_and_disconnects(self, tmp_path):
        fake = _FakeAsyncClient(authorized=False)
        session_stem = str(tmp_path / "sessions" / "udemy_session")

        class _BadStdin:
            closed = False

            def read(self, *_args, **_kwargs):
                raise AssertionError("stdin must never be read in non-interactive mode")

        with (
            patch("udemy_scraper.telegram_client.TelegramClient", return_value=fake),
            patch.object(sys, "stdin", _BadStdin()),
        ):
            with pytest.raises(TelegramAuthenticationRequiredError):
                await connect(session_stem, 12345678, "valid_test_hash_value", non_interactive=True)

        assert fake.connect_calls == 1
        assert fake.is_authorized_calls == 1
        assert fake.start_calls == 0
        assert fake.disconnect_calls == 1

    @pytest.mark.anyio
    async def test_connect_unauthorized_interactive_default_preserves_start(self, tmp_path):
        fake = _FakeAsyncClient(authorized=False)
        session_stem = str(tmp_path / "sessions" / "udemy_session")

        with patch("udemy_scraper.telegram_client.TelegramClient", return_value=fake):
            returned = await connect(session_stem, 12345678, "valid_test_hash_value")

        assert returned is fake
        assert fake.connect_calls == 1
        assert fake.is_authorized_calls == 1
        assert fake.start_calls == 1
        assert fake.disconnect_calls == 0

    @pytest.mark.anyio
    async def test_connect_api_id_invalid_error_raises_config_error_and_redacts_secrets(self, tmp_path, caplog):
        fake = _FakeAsyncClient(connect_error=ApiIdInvalidError(request=None))
        session_stem = str(tmp_path / "sessions" / "udemy_session")
        fake_hash = "supersecret_dummy_hash_value_999"

        with patch("udemy_scraper.telegram_client.TelegramClient", return_value=fake):
            with pytest.raises(TelegramConfigurationError) as exc_info:
                await connect(session_stem, 98765432, fake_hash, non_interactive=True)

        assert "98765432" not in str(exc_info.value)
        assert fake_hash not in str(exc_info.value)
        assert "98765432" not in caplog.text
        assert fake_hash not in caplog.text
        assert fake.start_calls == 0
        assert fake.disconnect_calls == 1

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "exc_factory",
        [
            lambda: AuthKeyUnregisteredError(request=None),
            lambda: SessionRevokedError(request=None),
            lambda: UserDeactivatedBanError(request=None),
            lambda: AuthKeyDuplicatedError(request=None),
        ],
    )
    async def test_connect_revoked_or_expired_session_raises_auth_required_and_disconnects(self, tmp_path, exc_factory):
        fake = _FakeAsyncClient(connect_error=exc_factory())
        session_stem = str(tmp_path / "sessions" / "udemy_session")

        with patch("udemy_scraper.telegram_client.TelegramClient", return_value=fake):
            with pytest.raises(TelegramAuthenticationRequiredError):
                await connect(session_stem, 12345678, "valid_test_hash_value", non_interactive=True)

        assert fake.start_calls == 0
        assert fake.disconnect_calls == 1

    @pytest.mark.anyio
    async def test_connect_interactive_eof_fails_fast_without_backoff_retries(self, tmp_path):
        fake = _FakeAsyncClient(authorized=False, start_error=EOFError("EOF when reading line"))
        session_stem = str(tmp_path / "sessions" / "udemy_session")

        with (
            patch("udemy_scraper.telegram_client.TelegramClient", return_value=fake),
            patch("udemy_scraper.telegram_client.asyncio.sleep", AsyncMock()) as mock_sleep,
        ):
            with pytest.raises(TelegramAuthenticationRequiredError):
                await connect(session_stem, 12345678, "valid_test_hash_value", non_interactive=False)

        assert fake.connect_calls == 1
        assert fake.start_calls == 1
        assert fake.disconnect_calls == 1
        mock_sleep.assert_not_awaited()

    @pytest.mark.anyio
    async def test_connect_network_failure_retries_and_is_not_misclassified(self, tmp_path):
        fake = _FakeAsyncClient(
            connect_sequence=[
                ConnectionError("DNS temporary failure"),
                OSError("socket reset"),
                asyncio.TimeoutError("timed out"),
            ]
        )
        session_stem = str(tmp_path / "sessions" / "udemy_session")

        with (
            patch("udemy_scraper.telegram_client.TelegramClient", return_value=fake),
            patch("udemy_scraper.telegram_client.CONNECT_RETRIES", 3),
            patch("udemy_scraper.telegram_client.asyncio.sleep", AsyncMock()) as mock_sleep,
        ):
            with pytest.raises(asyncio.TimeoutError):
                await connect(session_stem, 12345678, "valid_test_hash_value", non_interactive=True)

        assert fake.connect_calls == 3
        assert mock_sleep.await_count == 2
        # Disconnects once after attempt 1, once after attempt 2, once in finally on attempt 3
        assert fake.disconnect_calls == 3


class TestCliAuthBeforePreparationAndLifecycle:
    """2–4, 6–15, 17. CLI non-destructive failure preservation, exit codes, handoff & lock release."""

    @pytest.mark.anyio
    async def test_missing_credentials_exit_10_preserves_files_and_skips_lock_and_logs(self, tmp_path, capsys):
        latest_file = _isolated_latest_file(tmp_path)
        stale_content = b"https://www.udemy.com/course/preserved-1/?couponCode=KEEP1\n"
        latest_file.write_bytes(stale_content)
        before_hash = _sha256_bytes(latest_file.read_bytes())
        backups_dir = tmp_path / "isolated_scraper_backups"

        with (
            patch("udemy_scraper.cli.API_ID", 0),
            patch("udemy_scraper.cli.API_HASH", ""),
            patch("udemy_scraper.cli.API_ID_ERROR", "missing"),
            patch("udemy_scraper.cli.API_HASH_ERROR", "missing"),
            patch("udemy_scraper.cli.ENV_FILE", tmp_path / "missing.env"),
            patch("udemy_scraper.cli.LOCK_FILE", tmp_path / "lock.lock"),
            patch("udemy_scraper.cli.acquire_lock", return_value=True) as mock_acq,
            patch("udemy_scraper.cli.release_lock", return_value=None) as mock_rel,
            patch("udemy_scraper.cli.connect", AsyncMock()) as mock_conn,
        ):
            with pytest.raises(SystemExit) as exc_info:
                await cli.main(["--non-interactive"])

        assert exc_info.value.code == 10
        assert latest_file.read_bytes() == stale_content
        assert _sha256_bytes(latest_file.read_bytes()) == before_hash
        assert not backups_dir.exists()
        mock_acq.assert_not_called()
        mock_rel.assert_not_called()
        mock_conn.assert_not_called()
        assert "TELEGRAM_API_ID" in capsys.readouterr().err

    @pytest.mark.anyio
    async def test_api_id_invalid_exit_10_preserves_latest_run_creates_no_backup_releases_lock(self, tmp_path):
        latest_file = _isolated_latest_file(tmp_path)
        stale_content = b"https://www.udemy.com/course/preserved-api-err/?couponCode=KEEP2\n"
        latest_file.write_bytes(stale_content)
        backups_dir = tmp_path / "isolated_scraper_backups"
        fake = _FakeAsyncClient(connect_error=ApiIdInvalidError(request=None))

        with (
            patch("udemy_scraper.cli.API_ID", 12345678),
            patch("udemy_scraper.cli.API_HASH", "valid_test_hash_value"),
            patch("udemy_scraper.cli.SESSION_NAME", str(tmp_path / "sessions" / "s")),
            patch("udemy_scraper.cli.LOCK_FILE", tmp_path / "lock.lock"),
            patch("udemy_scraper.cli.acquire_lock", return_value=True) as mock_acq,
            patch("udemy_scraper.cli.release_lock", return_value=None) as mock_rel,
            patch("udemy_scraper.telegram_client.TelegramClient", return_value=fake),
            patch("udemy_scraper.scanner.run_incremental", AsyncMock()) as mock_scan,
        ):
            with pytest.raises(SystemExit) as exc_info:
                await cli.main(["--non-interactive"])

        assert exc_info.value.code == 10
        assert latest_file.read_bytes() == stale_content
        assert not backups_dir.exists()
        mock_scan.assert_not_called()
        mock_acq.assert_called_once()
        mock_rel.assert_called_once()
        assert fake.disconnect_calls == 1

    @pytest.mark.anyio
    async def test_unauthorized_session_non_interactive_exit_11_preserves_latest_run_and_no_backup(self, tmp_path):
        latest_file = _isolated_latest_file(tmp_path)
        stale_content = b"https://www.udemy.com/course/preserved-auth-err/?couponCode=KEEP3\n"
        latest_file.write_bytes(stale_content)
        before_hash = _sha256_bytes(latest_file.read_bytes())
        backups_dir = tmp_path / "isolated_scraper_backups"
        fake = _FakeAsyncClient(authorized=False)

        with (
            patch("udemy_scraper.cli.API_ID", 12345678),
            patch("udemy_scraper.cli.API_HASH", "valid_test_hash_value"),
            patch("udemy_scraper.cli.SESSION_NAME", str(tmp_path / "sessions" / "s")),
            patch("udemy_scraper.cli.LOCK_FILE", tmp_path / "lock.lock"),
            patch("udemy_scraper.cli.acquire_lock", return_value=True) as mock_acq,
            patch("udemy_scraper.cli.release_lock", return_value=None) as mock_rel,
            patch("udemy_scraper.telegram_client.TelegramClient", return_value=fake),
            patch("udemy_scraper.scanner.run_incremental", AsyncMock()) as mock_scan,
            patch("udemy_scraper.scanner.run_full_scan", AsyncMock()) as mock_full,
            patch("udemy_scraper.scanner.run_fill_gaps", AsyncMock()) as mock_gaps,
        ):
            with pytest.raises(SystemExit) as exc_info:
                await cli.main(["--non-interactive"])

        assert exc_info.value.code == 11
        assert _sha256_bytes(latest_file.read_bytes()) == before_hash
        assert not backups_dir.exists()
        mock_scan.assert_not_called()
        mock_full.assert_not_called()
        mock_gaps.assert_not_called()
        mock_acq.assert_called_once()
        mock_rel.assert_called_once()
        assert fake.start_calls == 0
        assert fake.disconnect_calls == 1

    @pytest.mark.anyio
    async def test_network_error_exit_1_not_misclassified_preserves_latest_run_and_no_backup(self, tmp_path):
        latest_file = _isolated_latest_file(tmp_path)
        stale_content = b"https://www.udemy.com/course/preserved-net-err/?couponCode=KEEP4\n"
        latest_file.write_bytes(stale_content)
        backups_dir = tmp_path / "isolated_scraper_backups"

        with (
            patch("udemy_scraper.cli.API_ID", 12345678),
            patch("udemy_scraper.cli.API_HASH", "valid_test_hash_value"),
            patch("udemy_scraper.cli.SESSION_NAME", str(tmp_path / "sessions" / "s")),
            patch("udemy_scraper.cli.LOCK_FILE", tmp_path / "lock.lock"),
            patch("udemy_scraper.cli.acquire_lock", return_value=True) as mock_acq,
            patch("udemy_scraper.cli.release_lock", return_value=None) as mock_rel,
            patch("udemy_scraper.cli.connect", AsyncMock(side_effect=ConnectionError("Connection refused"))),
            patch("udemy_scraper.scanner.run_incremental", AsyncMock()) as mock_scan,
        ):
            with pytest.raises(SystemExit) as exc_info:
                await cli.main(["--non-interactive"])

        assert exc_info.value.code == 1
        assert exc_info.value.code not in (10, 11)
        assert latest_file.read_bytes() == stale_content
        assert not backups_dir.exists()
        mock_scan.assert_not_called()
        mock_acq.assert_called_once()
        mock_rel.assert_called_once()

    @pytest.mark.anyio
    async def test_lock_held_exits_1_without_connecting_or_releasing_foreign_lock(self, tmp_path):
        latest_file = _isolated_latest_file(tmp_path)
        stale_content = b"https://www.udemy.com/course/lock-held/?couponCode=LOCK1\n"
        latest_file.write_bytes(stale_content)

        with (
            patch("udemy_scraper.cli.API_ID", 12345678),
            patch("udemy_scraper.cli.API_HASH", "valid_test_hash_value"),
            patch("udemy_scraper.cli.LOCK_FILE", tmp_path / "lock.lock"),
            patch("udemy_scraper.cli.acquire_lock", return_value=False) as mock_acq,
            patch("udemy_scraper.cli.release_lock", return_value=None) as mock_rel,
            patch("udemy_scraper.cli.connect", AsyncMock()) as mock_conn,
        ):
            with pytest.raises(SystemExit) as exc_info:
                await cli.main(["--non-interactive"])

        assert exc_info.value.code == 1
        assert latest_file.read_bytes() == stale_content
        mock_acq.assert_called_once()
        mock_rel.assert_not_called()
        mock_conn.assert_not_called()

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "argv, mode_name",
        [
            (["--non-interactive", "--limit", "5"], "incremental"),
            (["--non-interactive", "--full", "--limit", "5"], "full"),
            (["--non-interactive", "--fill-gaps"], "fill_gaps"),
        ],
    )
    async def test_single_client_handoff_to_each_scanner_and_single_disconnect(self, tmp_path, argv, mode_name):
        fake = _FakeAsyncClient(authorized=True, messages=[])

        async def _fake_load_cp():
            return Checkpoint()

        with (
            patch("udemy_scraper.cli.API_ID", 12345678),
            patch("udemy_scraper.cli.API_HASH", "valid_test_hash_value"),
            patch("udemy_scraper.cli.SESSION_NAME", str(tmp_path / "sessions" / "s")),
            patch("udemy_scraper.cli.LOCK_FILE", tmp_path / "lock.lock"),
            patch("udemy_scraper.cli.acquire_lock", return_value=True) as mock_acq,
            patch("udemy_scraper.cli.release_lock", return_value=None) as mock_rel,
            patch("udemy_scraper.telegram_client.TelegramClient", return_value=fake),
            patch("udemy_scraper.scanner.connect", AsyncMock(side_effect=AssertionError("scanner must not reconnect"))),
            patch("udemy_scraper.backup_manager.create_timestamped_backup", return_value=tmp_path / "bak"),
            patch("udemy_scraper.backup_manager.verify_backup_integrity", return_value=True),
            patch("udemy_scraper.cli.load_checkpoint", return_value=Checkpoint(scanned_ranges=[[1, 10]], high_water_mark=10)),
            patch("udemy_scraper.cli.load_existing_urls", return_value=set()),
            patch("udemy_scraper.scanner.save_checkpoint", return_value=True),
        ):
            await cli.main(argv)

        assert fake.connect_calls == 1
        assert fake.is_authorized_calls == 1
        assert fake.disconnect_calls == 1
        if mode_name in ("incremental", "full"):
            assert fake.get_entity_calls == 1
        mock_acq.assert_called_once()
        mock_rel.assert_called_once()

    @pytest.mark.anyio
    async def test_scanner_exception_still_disconnects_cli_client_once_and_releases_lock(self, tmp_path):
        fake = _FakeAsyncClient(authorized=True)

        with (
            patch("udemy_scraper.cli.API_ID", 12345678),
            patch("udemy_scraper.cli.API_HASH", "valid_test_hash_value"),
            patch("udemy_scraper.cli.SESSION_NAME", str(tmp_path / "sessions" / "s")),
            patch("udemy_scraper.cli.LOCK_FILE", tmp_path / "lock.lock"),
            patch("udemy_scraper.cli.acquire_lock", return_value=True),
            patch("udemy_scraper.cli.release_lock", return_value=None) as mock_rel,
            patch("udemy_scraper.telegram_client.TelegramClient", return_value=fake),
            patch("udemy_scraper.backup_manager.create_timestamped_backup", return_value=tmp_path / "bak"),
            patch("udemy_scraper.backup_manager.verify_backup_integrity", return_value=True),
            patch("udemy_scraper.cli.load_checkpoint", return_value=Checkpoint()),
            patch("udemy_scraper.cli.load_existing_urls", return_value=set()),
            patch("udemy_scraper.scanner.run_incremental", AsyncMock(side_effect=RuntimeError("Boom"))),
        ):
            with pytest.raises(RuntimeError, match="Boom"):
                await cli.main(["--non-interactive"])

        assert fake.disconnect_calls == 1
        mock_rel.assert_called_once()

    @pytest.mark.anyio
    async def test_backup_failure_after_auth_disconnects_client_once_and_releases_lock(self, tmp_path):
        fake = _FakeAsyncClient(authorized=True)

        with (
            patch("udemy_scraper.cli.API_ID", 12345678),
            patch("udemy_scraper.cli.API_HASH", "valid_test_hash_value"),
            patch("udemy_scraper.cli.SESSION_NAME", str(tmp_path / "sessions" / "s")),
            patch("udemy_scraper.cli.LOCK_FILE", tmp_path / "lock.lock"),
            patch("udemy_scraper.cli.acquire_lock", return_value=True),
            patch("udemy_scraper.cli.release_lock", return_value=None) as mock_rel,
            patch("udemy_scraper.telegram_client.TelegramClient", return_value=fake),
            patch("udemy_scraper.backup_manager.create_timestamped_backup", side_effect=OSError("disk full")),
        ):
            with pytest.raises(SystemExit) as exc_info:
                await cli.main(["--non-interactive"])

        assert exc_info.value.code == 1
        assert fake.disconnect_calls == 1
        mock_rel.assert_called_once()

    @pytest.mark.anyio
    async def test_real_os_lock_released_after_non_interactive_auth_failure(self, tmp_path):
        lock_target = tmp_path / ".extractor.lock"
        fake = _FakeAsyncClient(authorized=False)

        with (
            patch("udemy_scraper.cli.API_ID", 12345678),
            patch("udemy_scraper.cli.API_HASH", "valid_test_hash_value"),
            patch("udemy_scraper.cli.SESSION_NAME", str(tmp_path / "sessions" / "s")),
            patch("udemy_scraper.cli.LOCK_FILE", lock_target),
            patch("udemy_scraper.file_lock.LOCK_FILE", lock_target),
            patch("udemy_scraper.telegram_client.TelegramClient", return_value=fake),
        ):
            with pytest.raises(SystemExit) as exc_info:
                await cli.main(["--non-interactive"])

        assert exc_info.value.code == 11
        # Lock must be fully released and re-acquirable immediately
        assert file_lock.acquire_lock() is True
        file_lock.release_lock()


class TestScannerOwnershipContract:
    """11, 13, 16. Caller-owned client vs self-owned direct scanner calls."""

    @pytest.mark.anyio
    async def test_caller_owned_client_is_never_disconnected_by_scanner(self, tmp_path):
        caller_client = _FakeAsyncClient(authorized=True)
        err_client = _FakeAsyncClient(authorized=True, entity_error=FloodWaitError(request=None, capture=0))

        with (
            patch("udemy_scraper.scanner.connect", AsyncMock(side_effect=AssertionError("must not call connect"))),
            patch("udemy_scraper.scanner.LATEST_RUN_OUTPUT_FILE", tmp_path / "isolated_latest_run_links.txt"),
            patch("udemy_scraper.scanner.save_checkpoint", return_value=True),
        ):
            await scanner.run_incremental(Checkpoint(), set(), limit=5, client=caller_client)
            await scanner.run_full_scan(Checkpoint(), set(), limit=5, client=caller_client)
            await scanner.run_fill_gaps(
                Checkpoint(seen_ids={1, 2000}, scanned_ranges=[[1, 1], [2000, 2000]], high_water_mark=1),
                set(),
                client=caller_client,
            )
            with patch("udemy_scraper.scanner.asyncio.sleep", AsyncMock()):
                await scanner.run_incremental(Checkpoint(), set(), limit=5, client=err_client)

        assert caller_client.disconnect_calls == 0
        assert err_client.disconnect_calls == 0

    @pytest.mark.anyio
    async def test_direct_scanner_call_without_client_connects_and_disconnects_once(self, tmp_path):
        owned_inc = _FakeAsyncClient(authorized=True)
        owned_full = _FakeAsyncClient(authorized=True)
        owned_gaps = _FakeAsyncClient(authorized=True)

        with (
            patch("udemy_scraper.scanner.connect", AsyncMock(side_effect=[owned_inc, owned_full, owned_gaps])) as mock_conn,
            patch("udemy_scraper.scanner.LATEST_RUN_OUTPUT_FILE", tmp_path / "isolated_latest_run_links.txt"),
            patch("udemy_scraper.scanner.save_checkpoint", return_value=True),
        ):
            await scanner.run_incremental(Checkpoint(), set(), limit=5)
            await scanner.run_full_scan(Checkpoint(), set(), limit=5)
            await scanner.run_fill_gaps(
                Checkpoint(seen_ids={1, 2000}, scanned_ranges=[[1, 1], [2000, 2000]], high_water_mark=1),
                set(),
            )

        assert mock_conn.await_count == 3
        assert owned_inc.disconnect_calls == 1
        assert owned_full.disconnect_calls == 1
        assert owned_gaps.disconnect_calls == 1


class TestSubprocessCliAndDispatchIntegration:
    """End-to-end exit code propagation through main.py and Component 1 entry_dispatch."""

    def test_main_and_run_scraper_missing_creds_exit_10_without_touching_data(self, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent
        data_root = tmp_path / "isolated_root"
        urls_dir = data_root / "data" / "urls"
        urls_dir.mkdir(parents=True)
        latest_file = urls_dir / "latest_run_links.txt"
        sentinel = b"https://www.udemy.com/course/preserved-subproc/?couponCode=ABC123\n"
        latest_file.write_bytes(sentinel)
        (data_root / ".env").write_text(
            "TELEGRAM_API_ID=your_telegram_api_id_here\nTELEGRAM_API_HASH=your_telegram_api_hash_here\n",
            encoding="utf-8",
        )

        env = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "UDEMY_DATA_DIR": str(data_root),
            "PYTHONUTF8": "1",
        }

        proc_cli = subprocess.run(
            [sys.executable, str(repo_root / "main.py"), "--non-interactive"],
            cwd=str(tmp_path),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_cli.returncode == 10, f"stdout={proc_cli.stdout}\nstderr={proc_cli.stderr}"
        assert latest_file.read_bytes() == sentinel
        assert not (data_root / "backups").exists()

        proc_dispatch = subprocess.run(
            [sys.executable, str(repo_root / "open_link_manager.py"), "--run-scraper", "--non-interactive"],
            cwd=str(tmp_path),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc_dispatch.returncode == 10, f"stdout={proc_dispatch.stdout}\nstderr={proc_dispatch.stderr}"
        assert latest_file.read_bytes() == sentinel
        assert not (data_root / "backups").exists()

    def test_run_scraper_dispatch_propagates_exit_11_without_pyside6_or_data_loss(self, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent
        data_root = tmp_path / "isolated_exit11_root"
        urls_dir = data_root / "data" / "urls"
        urls_dir.mkdir(parents=True)
        latest_file = urls_dir / "latest_run_links.txt"
        sentinel = b"https://www.udemy.com/course/preserved-exit11/?couponCode=EX11\n"
        latest_file.write_bytes(sentinel)

        env = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "UDEMY_DATA_DIR": str(data_root),
            "TELEGRAM_API_ID": "12345678",
            "TELEGRAM_API_HASH": "valid_test_hash_value",
            "PYTHONUTF8": "1",
        }
        script = (
            "import sys\n"
            f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
            f"sys.path.insert(0, {str(repo_root)!r})\n"
            "import telethon\n"
            "class _StubClient:\n"
            "    def __init__(self, *a, **kw): self.disc = 0\n"
            "    async def connect(self): pass\n"
            "    async def is_user_authorized(self): return False\n"
            "    async def start(self): raise AssertionError('must not call start')\n"
            "    async def disconnect(self): self.disc += 1\n"
            "import udemy_scraper.telegram_client as tc\n"
            "tc.TelegramClient = _StubClient\n"
            "from udemy_common.entry_dispatch import dispatch_scraper_cli\n"
            "assert 'PySide6' not in sys.modules\n"
            "rc = dispatch_scraper_cli(['exe', '--run-scraper', '--non-interactive'], app_root=None, frozen=False)\n"
            "assert 'PySide6' not in sys.modules\n"
            "raise SystemExit(rc)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(tmp_path),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 11, f"stdout={proc.stdout}\nstderr={proc.stderr}"
        assert latest_file.read_bytes() == sentinel
        assert not (data_root / "backups").exists()
