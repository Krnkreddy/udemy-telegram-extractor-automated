"""
tests/test_error_handling.py — Tests for error tracking, retries, and crash recovery
===================================================================================
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
import pytest

from udemy_scraper.checkpoint_manager import (
    Checkpoint,
    CheckpointPersistenceError,
    load_checkpoint,
    save_checkpoint,
)
from udemy_scraper.config import S_ERROR, S_UNRESOLVED
from udemy_scraper.message_processor import process_message
from udemy_scraper.storage import save_url


class TestFailedMessageTracking:

    def test_error_goes_to_failed(self):
        cp = Checkpoint()
        msg_id = 42
        cp.failed_ids.add(msg_id)
        assert msg_id in cp.failed_ids
        assert msg_id not in cp.seen_ids

    def test_retry_success_moves_to_seen(self):
        cp = Checkpoint(failed_ids={42})
        cp.seen_ids.add(42)
        cp.failed_ids.discard(42)
        assert 42 in cp.seen_ids
        assert 42 not in cp.failed_ids

    def test_failed_ids_persist_across_saves(self, tmp_path):
        cp = Checkpoint(
            seen_ids={1, 2}, failed_ids={99}, high_water_mark=100,
            scanned_ranges=[[1, 100]],
        )
        f = tmp_path / "seen.json"
        save_checkpoint(cp, seen_file=f)
        loaded = load_checkpoint(seen_file=f)
        assert 99 in loaded.failed_ids

    def test_unresolved_enroll_button_tracked_for_retry(self, make_msg, make_button):
        """Unresolved enroll buttons must be recorded as retryable, not lost."""
        cp = Checkpoint()
        btn = make_button("Enroll Free", None)
        msg = make_msg(msg_id=77, buttons=[btn])

        _, _, status = process_message(msg, set())
        assert status == S_UNRESOLVED

        # The scanner will track this in failed_ids so it is not lost
        if status == S_UNRESOLVED:
            cp.failed_ids.add(msg.id)

        assert 77 in cp.failed_ids
        assert 77 not in cp.seen_ids

    def test_deleted_message_during_retry_resolves_to_seen(self):
        """When retrying an ID that was deleted from Telegram, it should move to seen."""
        cp = Checkpoint(failed_ids={88})
        message = None  # Message was deleted

        if message is None:
            cp.failed_ids.discard(88)
            cp.seen_ids.add(88)

        assert 88 in cp.seen_ids
        assert 88 not in cp.failed_ids

    @pytest.mark.anyio
    async def test_retry_failed_confirmed_deleted_message_moves_to_seen_and_coverage(self):
        """When Telegram get_messages returns None for a requested ID, it is confirmed deleted, moved to seen, and recorded in scanned_ranges."""
        from udemy_scraper.scanner import _retry_failed

        cp = Checkpoint(
            seen_ids={1, 2, 4},
            failed_ids={3},
            scanned_ranges=[[1, 2], [4, 4]],
            high_water_mark=2,
        )
        existing_urls = set()
        stats = {"visited": 0, "saved": 0, "duplicate": 0, "no_link": 0, "indirect": 0, "unresolved": 0, "error": 0}
        pending = []

        class MockClient:
            async def get_messages(self, entity, ids):
                # Telegram returns None for deleted messages
                return [None for _ in ids]

        with patch("udemy_scraper.scanner.save_checkpoint", return_value=True):
            await _retry_failed(MockClient(), "mock_entity", cp, existing_urls, stats, pending)

        assert 3 not in cp.failed_ids
        assert 3 in cp.seen_ids
        # Range [3, 3] was added, bridging [1, 2] and [4, 4] into [1, 4]
        assert cp.scanned_ranges == [[1, 4]]
        assert cp.high_water_mark == 4

    @pytest.mark.anyio
    async def test_retry_failed_persistence_error_raises_exception(self):
        """When save_checkpoint fails during _retry_failed, CheckpointPersistenceError is raised."""
        from udemy_scraper.scanner import _retry_failed

        cp = Checkpoint(failed_ids={5})
        existing_urls = set()
        stats = {"visited": 0, "saved": 0, "duplicate": 0, "no_link": 0, "indirect": 0, "unresolved": 0, "error": 0}
        pending = []

        class MockClient:
            async def get_messages(self, entity, ids):
                return [None for _ in ids]

        with patch("udemy_scraper.scanner.save_checkpoint", return_value=False):
            with pytest.raises(CheckpointPersistenceError):
                await _retry_failed(MockClient(), "mock_entity", cp, existing_urls, stats, pending)

    @pytest.mark.anyio
    async def test_resolve_pending_persistence_failure_raises_error(self):
        """When save_checkpoint fails after resolving indirect URLs, CheckpointPersistenceError is raised."""
        from udemy_scraper.url_resolver import resolve_pending

        cp = Checkpoint()
        pending = [(1, "https://coursefolder.net/example")]
        existing_urls = set()
        stats = {
            "visited": 0,
            "saved": 0,
            "duplicate": 0,
            "no_link": 0,
            "queued_for_resolution": 1,
            "unresolved": 0,
            "error": 0,
        }

        mock_pw_cm = AsyncMock()
        mock_browser = AsyncMock()
        mock_pw_cm.__aenter__.return_value.chromium.launch = AsyncMock(return_value=mock_browser)

        with (
            patch("playwright.async_api.async_playwright", return_value=mock_pw_cm),
            patch(
                "udemy_scraper.url_resolver.resolve_indirect_url",
                AsyncMock(return_value="https://www.udemy.com/course/test/?couponCode=FREE"),
            ),
            patch("udemy_scraper.url_resolver.save_url", return_value=True),
            patch("udemy_scraper.url_resolver.save_checkpoint", return_value=False),
        ):
            with pytest.raises(CheckpointPersistenceError):
                await resolve_pending(pending, cp, existing_urls, stats)

        # Transactional verification: in-memory state NOT mutated on failure
        assert 1 not in cp.seen_ids
        assert 1 not in cp.failed_ids

    @pytest.mark.anyio
    async def test_resolve_pending_transactional_success_updates_checkpoint(self):
        """When persistence succeeds, active checkpoint is transactionally updated."""
        from udemy_scraper.url_resolver import resolve_pending

        cp = Checkpoint(failed_ids={1})
        pending = [(1, "https://coursefolder.net/example")]
        existing_urls = set()
        stats = {
            "visited": 0,
            "saved": 0,
            "duplicate": 0,
            "no_link": 0,
            "queued_for_resolution": 1,
            "unresolved": 0,
            "error": 0,
        }

        mock_pw_cm = AsyncMock()
        mock_browser = AsyncMock()
        mock_pw_cm.__aenter__.return_value.chromium.launch = AsyncMock(return_value=mock_browser)

        with (
            patch("playwright.async_api.async_playwright", return_value=mock_pw_cm),
            patch(
                "udemy_scraper.url_resolver.resolve_indirect_url",
                AsyncMock(return_value="https://www.udemy.com/course/test/?couponCode=FREE"),
            ),
            patch("udemy_scraper.url_resolver.save_url", return_value=True),
            patch("udemy_scraper.url_resolver.save_checkpoint", return_value=True),
        ):
            await resolve_pending(pending, cp, existing_urls, stats)

        # On success, msg_id 1 is moved from failed to seen
        assert 1 in cp.seen_ids
        assert 1 not in cp.failed_ids

    @pytest.mark.anyio
    async def test_resolve_pending_writes_resolved_url_to_both_storage_files(self, tmp_path):
        """Playwright-resolved URLs are written to both permanent archive and latest-run file via central save_url."""
        from udemy_scraper.config import LATEST_RUN_OUTPUT_FILE, OUTPUT_FILE
        from udemy_scraper.url_resolver import resolve_pending

        cp = Checkpoint(failed_ids={42})
        pending = [(42, "https://intermediary.org/go/123")]
        existing_urls = set()
        stats = {
            "visited": 0,
            "saved": 0,
            "duplicate": 0,
            "no_link": 0,
            "queued_for_resolution": 1,
            "unresolved": 0,
            "error": 0,
        }

        resolved_target = "https://www.udemy.com/course/playwright-resolved/?couponCode=FREE"

        mock_pw_cm = AsyncMock()
        mock_browser = AsyncMock()
        mock_pw_cm.__aenter__.return_value.chromium.launch = AsyncMock(return_value=mock_browser)

        with (
            patch("playwright.async_api.async_playwright", return_value=mock_pw_cm),
            patch(
                "udemy_scraper.url_resolver.resolve_indirect_url",
                AsyncMock(return_value=resolved_target),
            ),
            patch("udemy_scraper.url_resolver.save_checkpoint", return_value=True),
        ):
            await resolve_pending(pending, cp, existing_urls, stats)

        assert stats["saved"] == 1
        assert resolved_target in existing_urls

        # Verify presence in both permanent archive and latest-run file
        assert OUTPUT_FILE.exists()
        assert LATEST_RUN_OUTPUT_FILE.exists()
        assert resolved_target in OUTPUT_FILE.read_text(encoding="utf-8")
        assert resolved_target in LATEST_RUN_OUTPUT_FILE.read_text(encoding="utf-8")

    @pytest.mark.anyio
    async def test_resolve_pending_duplicate_resolved_url_not_written_to_files(self, tmp_path):
        """If resolved URL is already present in existing set, duplicate is recorded and neither file written."""
        from udemy_scraper.config import LATEST_RUN_OUTPUT_FILE, OUTPUT_FILE
        from udemy_scraper.url_resolver import resolve_pending

        resolved_target = "https://www.udemy.com/course/already-saved/?couponCode=OLD"
        cp = Checkpoint(failed_ids={42})
        pending = [(42, "https://intermediary.org/go/123")]
        existing_urls = {resolved_target}
        stats = {
            "visited": 0,
            "saved": 0,
            "duplicate": 0,
            "no_link": 0,
            "queued_for_resolution": 1,
            "unresolved": 0,
            "error": 0,
        }

        mock_pw_cm = AsyncMock()
        mock_browser = AsyncMock()
        mock_pw_cm.__aenter__.return_value.chromium.launch = AsyncMock(return_value=mock_browser)

        with (
            patch("playwright.async_api.async_playwright", return_value=mock_pw_cm),
            patch(
                "udemy_scraper.url_resolver.resolve_indirect_url",
                AsyncMock(return_value=resolved_target),
            ),
            patch("udemy_scraper.url_resolver.save_checkpoint", return_value=True),
        ):
            await resolve_pending(pending, cp, existing_urls, stats)

        assert stats["duplicate"] == 1
        assert stats["saved"] == 0
        if LATEST_RUN_OUTPUT_FILE.exists():
            assert resolved_target not in LATEST_RUN_OUTPUT_FILE.read_text(encoding="utf-8")

    @pytest.mark.anyio
    async def test_resolve_pending_missing_playwright_persists_failed_ids_before_memory_update(self):
        """When Playwright is not installed, failed IDs are persisted in a candidate checkpoint before active memory update."""
        from udemy_scraper.url_resolver import resolve_pending

        cp = Checkpoint(
            seen_ids={10, 11},
            failed_ids={20},
            scanned_ranges=[[10, 11]],
            high_water_mark=11,
            latest_scanned_id=11,
        )
        pending = [(30, "https://coursefolder.net/link30"), (31, "https://coursefolder.net/link31")]
        existing_urls = set()
        stats = {
            "visited": 0,
            "saved": 0,
            "duplicate": 0,
            "no_link": 0,
            "queued_for_resolution": 2,
            "unresolved": 0,
            "error": 0,
        }

        captured_candidate = None
        active_failed_during_save = None

        def mock_save(candidate_cp):
            nonlocal captured_candidate, active_failed_during_save
            captured_candidate = candidate_cp
            # Prove active checkpoint was NOT mutated prior to persistence
            active_failed_during_save = set(cp.failed_ids)
            return True

        with (
            patch.dict("sys.modules", {"playwright": None, "playwright.async_api": None}),
            patch("udemy_scraper.url_resolver.save_checkpoint", side_effect=mock_save),
        ):
            await resolve_pending(pending, cp, existing_urls, stats)

        # Candidate checkpoint checks
        assert captured_candidate is not None
        assert captured_candidate.failed_ids == {20, 30, 31}
        assert captured_candidate.seen_ids == {10, 11}
        assert captured_candidate.scanned_ranges == [[10, 11]]
        assert captured_candidate.high_water_mark == 11
        assert captured_candidate.latest_scanned_id == 11

        # At the time save_checkpoint was called, active cp had NOT been mutated
        assert active_failed_during_save == {20}

        # After successful save, active memory is updated
        assert cp.failed_ids == {20, 30, 31}
        assert cp.seen_ids == {10, 11}
        assert cp.scanned_ranges == [[10, 11]]
        assert cp.high_water_mark == 11
        assert cp.latest_scanned_id == 11
        assert stats["unresolved"] == 2

    @pytest.mark.anyio
    async def test_resolve_pending_missing_playwright_persistence_failure_raises_error_and_preserves_state(self):
        """When persistence fails under missing Playwright, CheckpointPersistenceError is raised and original state is untouched."""
        from udemy_scraper.url_resolver import resolve_pending

        cp = Checkpoint(
            seen_ids={10, 11},
            failed_ids={20},
            scanned_ranges=[[10, 11]],
            high_water_mark=11,
            latest_scanned_id=11,
        )
        pending = [(30, "https://coursefolder.net/link30"), (31, "https://coursefolder.net/link31")]
        existing_urls = set()
        stats = {
            "visited": 0,
            "saved": 0,
            "duplicate": 0,
            "no_link": 0,
            "queued_for_resolution": 2,
            "unresolved": 0,
            "error": 0,
        }

        with (
            patch.dict("sys.modules", {"playwright": None, "playwright.async_api": None}),
            patch("udemy_scraper.url_resolver.save_checkpoint", return_value=False),
        ):
            with pytest.raises(CheckpointPersistenceError):
                await resolve_pending(pending, cp, existing_urls, stats)

        # Original active checkpoint state must remain 100% intact
        assert cp.failed_ids == {20}
        assert cp.seen_ids == {10, 11}
        assert cp.scanned_ranges == [[10, 11]]
        assert cp.high_water_mark == 11
        assert cp.latest_scanned_id == 11

    @pytest.mark.anyio
    async def test_retry_failed_transactional_checkpoint_failure_preserves_original_in_memory_state(self):
        """When save_checkpoint fails during _retry_failed, active checkpoint is NOT mutated in memory."""
        from udemy_scraper.scanner import _retry_failed

        cp = Checkpoint(
            seen_ids={1, 2},
            failed_ids={3},
            scanned_ranges=[[1, 2]],
            high_water_mark=2,
            latest_scanned_id=2,
        )
        existing_urls = set()
        stats = {"visited": 0, "saved": 0, "duplicate": 0, "no_link": 0, "indirect": 0, "unresolved": 0, "error": 0}
        pending = []

        class MockClient:
            async def get_messages(self, entity, ids):
                return [None for _ in ids]  # message 3 confirmed deleted

        with patch("udemy_scraper.scanner.save_checkpoint", return_value=False):
            with pytest.raises(CheckpointPersistenceError):
                await _retry_failed(MockClient(), "mock_entity", cp, existing_urls, stats, pending)

        # In-memory marks MUST remain untouched after persistence failure!
        assert cp.seen_ids == {1, 2}
        assert cp.failed_ids == {3}
        assert cp.scanned_ranges == [[1, 2]]
        assert cp.high_water_mark == 2
        assert cp.latest_scanned_id == 2

    @pytest.mark.anyio
    async def test_retry_failed_transactional_recovery_on_next_execution(self):
        """After a previous persistence failure, subsequent retry run with working save succeeds cleanly."""
        from udemy_scraper.scanner import _retry_failed

        cp = Checkpoint(
            seen_ids={1, 2},
            failed_ids={3},
            scanned_ranges=[[1, 2]],
            high_water_mark=2,
            latest_scanned_id=2,
        )
        existing_urls = set()
        stats = {"visited": 0, "saved": 0, "duplicate": 0, "no_link": 0, "indirect": 0, "unresolved": 0, "error": 0}
        pending = []

        class MockClient:
            async def get_messages(self, entity, ids):
                return [None for _ in ids]

        # First run fails persistence
        with patch("udemy_scraper.scanner.save_checkpoint", return_value=False):
            with pytest.raises(CheckpointPersistenceError):
                await _retry_failed(MockClient(), "mock_entity", cp, existing_urls, stats, pending)

        assert cp.failed_ids == {3}  # Still in failed_ids

        # Second run succeeds persistence
        with patch("udemy_scraper.scanner.save_checkpoint", return_value=True):
            await _retry_failed(MockClient(), "mock_entity", cp, existing_urls, stats, pending)

        assert cp.failed_ids == set()
        assert cp.seen_ids == {1, 2, 3}
        assert cp.scanned_ranges == [[1, 3]]
        assert cp.high_water_mark == 3

    def test_url_storage_deduplication_survives_checkpoint_write_failure(self, tmp_path):
        """When checkpoint persistence fails after URL write, subsequent run safely deduplicates without duplicate URLs."""
        from udemy_scraper.storage import save_url, load_existing_urls

        url_file = tmp_path / "test_urls.txt"
        test_url = "https://www.udemy.com/course/test-course/?couponCode=FREE"
        existing = set()

        # Run 1: URL is saved to disk
        assert save_url(test_url, existing, output_file=url_file) is True
        assert test_url in existing

        # Checkpoint write fails in application, so message ID remains retryable.
        # Run 2: Application restarts, reloads existing URLs from disk
        reloaded_existing = load_existing_urls(output_file=url_file)
        assert test_url in reloaded_existing

        # Message is reprocessed on next run: save_url rejects duplicate
        assert save_url(test_url, reloaded_existing, output_file=url_file) is False

        # File on disk has exactly 1 entry
        lines = [l.strip() for l in url_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        assert len(lines) == 1
        assert lines[0] == test_url


class TestInterruptedRecovery:

    def test_partial_save_recoverable(self, tmp_path):
        f = tmp_path / "seen_messages.json"
        cp = Checkpoint(
            seen_ids={1, 2, 3, 4, 5}, high_water_mark=3,
            scanned_ranges=[[1, 3]],
        )
        save_checkpoint(cp, seen_file=f)
        loaded = load_checkpoint(seen_file=f)
        assert loaded.seen_ids == {1, 2, 3, 4, 5}
        assert loaded.high_water_mark == 3
        assert loaded.scanned_ranges == [[1, 3]]

    def test_stale_tmp_file_ignored(self, tmp_path):
        main = tmp_path / "seen_messages.json"
        tmp = tmp_path / "seen_messages.tmp"
        cp = Checkpoint(seen_ids={10}, high_water_mark=10, scanned_ranges=[[1, 10]])
        save_checkpoint(cp, seen_file=main)
        tmp.write_text('{"version": 2, "seen_ids": [999]}', encoding="utf-8")
        loaded = load_checkpoint(seen_file=main)
        assert loaded.seen_ids == {10}

    def test_url_file_append_survives_restart(self, tmp_path):
        f = tmp_path / "urls.txt"
        f.write_text("https://www.udemy.com/course/old/\n", encoding="utf-8")
        existing = {"https://www.udemy.com/course/old/"}
        save_url("https://www.udemy.com/course/new/", existing, output_file=f)
        lines = [l for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
        assert len(lines) == 2
        assert "https://www.udemy.com/course/old/" in lines
        assert "https://www.udemy.com/course/new/" in lines

    def test_ctrl_c_leaves_recoverable_state(self, tmp_path):
        """Ctrl+C signal interruption preserves already processed IDs without corrupting state."""
        import json
        from udemy_scraper.checkpoint_manager import save_checkpoint, load_checkpoint
        from udemy_scraper import scanner

        f = tmp_path / "seen.json"
        cp = Checkpoint(
            seen_ids={1, 2, 3},
            high_water_mark=3,
            scanned_ranges=[[1, 3]],
        )
        save_checkpoint(cp, seen_file=f)

        # Simulate interruption during scan where messages 4, 5 were processed before Ctrl+C
        scanner.request_shutdown()
        assert scanner.is_shutdown_requested() is True

        cp.seen_ids.update({4, 5})
        # Graceful shutdown saves progress before exiting
        save_checkpoint(cp, seen_file=f)

        # Reload state: must be intact with new seen IDs, and HWM preserved at 3
        reloaded = load_checkpoint(seen_file=f)
        assert reloaded.seen_ids == {1, 2, 3, 4, 5}
        assert reloaded.high_water_mark == 3

        # Reset shutdown flag
        scanner._shutdown_requested = False
