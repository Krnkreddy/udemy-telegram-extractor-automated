"""
tests/test_incremental.py — Tests for incremental scanning architecture and HWM logic
=====================================================================================
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from udemy_scraper.checkpoint_manager import (
    Checkpoint,
    CheckpointPersistenceError,
    _merge_ranges,
    compute_contiguous_hwm,
)
from udemy_scraper.config import S_ERROR, S_INDIRECT, S_SAVED
from udemy_scraper.scanner import _scan_messages, run_incremental


class TestIncrementalLogic:

    def test_new_messages_processed(self):
        cp = Checkpoint(seen_ids={1, 2, 3}, high_water_mark=3, scanned_ranges=[[1, 3]])
        new_ids = [6, 5, 4]
        processed = []
        for msg_id in new_ids:
            if msg_id in cp.seen_ids:
                continue
            processed.append(msg_id)
            cp.seen_ids.add(msg_id)
        assert processed == [6, 5, 4]
        assert cp.seen_ids == {1, 2, 3, 4, 5, 6}

    def test_hwm_advances_on_complete_unlimited_scan(self):
        cp = Checkpoint(high_water_mark=100, scanned_ranges=[[1, 100]])
        new_max = 150
        # Complete unlimited scan
        scan_complete = True
        limit = None
        if scan_complete and limit is None:
            cp.high_water_mark = new_max
            cp.scanned_ranges.append([101, 150])
            cp.scanned_ranges = _merge_ranges(cp.scanned_ranges)

        assert cp.high_water_mark == 150
        assert cp.scanned_ranges == [[1, 150]]

    def test_hwm_does_not_advance_on_limited_scan(self):
        """A limited scan (--limit N) must never advance the HWM as if full scan completed."""
        cp = Checkpoint(high_water_mark=100, scanned_ranges=[[1, 100]])
        old_hwm = cp.high_water_mark
        scan_complete = True
        limit = 10  # User specified limit

        # If scan was limited, HWM must NOT advance
        if scan_complete and limit is None:
            cp.high_water_mark = 120

        assert cp.high_water_mark == old_hwm

    def test_hwm_unchanged_on_interruption(self):
        cp = Checkpoint(high_water_mark=100, scanned_ranges=[[1, 100]])
        original_hwm = cp.high_water_mark
        scan_complete = False  # Interrupted by Ctrl+C
        limit = None

        if scan_complete and limit is None:
            cp.high_water_mark = 150

        assert cp.high_water_mark == original_hwm

    def test_seen_ids_skip_reprocessing(self):
        cp = Checkpoint(seen_ids={101, 102, 103}, high_water_mark=100)
        skipped = []
        for msg_id in [105, 104, 103, 102, 101]:
            if msg_id in cp.seen_ids:
                skipped.append(msg_id)
        assert skipped == [103, 102, 101]

    def test_hwm_does_not_advance_past_historical_gap(self):
        """Scanning new messages above 37810 updates latest_scanned_id but preserves contiguous HWM at 5114."""
        cp = Checkpoint(
            scanned_ranges=[[1, 5114], [32811, 37810]],
            seen_ids=set(range(1, 100)),
        )
        assert cp.high_water_mark == 5114
        assert cp.latest_scanned_id == 37810

        # Simulate incremental scan discovering messages 37811 to 38000
        poll_lower_bound = cp.latest_scanned_id
        assert poll_lower_bound == 37810

        new_ids = set(range(37811, 38001))
        cp.seen_ids.update(new_ids)
        new_max = max(cp.seen_ids)
        scan_complete = True
        limit = None

        if scan_complete and limit is None:
            cp.latest_scanned_id = new_max
            cp.scanned_ranges.append([poll_lower_bound + 1, new_max])
            cp.scanned_ranges = _merge_ranges(cp.scanned_ranges)
            cp.high_water_mark = compute_contiguous_hwm(cp.scanned_ranges)

        assert cp.latest_scanned_id == 38000
        # High-water mark MUST NOT cross the 5115-32810 gap!
        assert cp.high_water_mark == 5114
        assert cp.scanned_ranges == [[1, 5114], [32811, 38000]]

    @pytest.mark.anyio
    async def test_failed_checkpoint_persistence_aborts_scan(self):
        """When periodic checkpoint save fails, _scan_messages must abort immediately by raising CheckpointPersistenceError."""
        cp = Checkpoint()
        stats = {"visited": 0, "saved": 0, "duplicate": 0, "no_link": 0, "indirect": 0, "unresolved": 0, "error": 0}
        pending = []

        # Create mock messages
        class MockMsg:
            def __init__(self, mid):
                self.id = mid
                self.reply_markup = None
                self.message = "No link here"
                self.entities = []

        class MockClient:
            async def iter_messages(self, entity, **kwargs):
                for mid in range(1, 100):
                    yield MockMsg(mid)

        with (
            patch("udemy_scraper.scanner.SAVE_INTERVAL", 2),
            patch("udemy_scraper.scanner.save_checkpoint", return_value=False),
        ):
            with pytest.raises(CheckpointPersistenceError):
                await _scan_messages(
                    MockClient(),
                    "mock_channel",
                    cp,
                    existing_urls=set(),
                    stats=stats,
                    pending=pending,
                    iter_kwargs={},
                    mode_label="test_scan",
                )

        # Visited count should have stopped shortly after SAVE_INTERVAL was reached
        assert stats["visited"] <= 5

    @pytest.mark.anyio
    async def test_incremental_failed_message_between_successful_messages(self, tmp_path, make_msg):
        """When message 102 fails between 101 and 103, HWM stops at 101 and 102 is excluded from ranges."""
        cp = Checkpoint(
            seen_ids=set(range(1, 101)),
            high_water_mark=100,
            latest_scanned_id=100,
            scanned_ranges=[[1, 100]],
        )
        existing_urls = set()

        msg101 = make_msg(msg_id=101, text="Check out https://www.udemy.com/course/course101/?couponCode=FREE")
        msg102 = make_msg(msg_id=102, text="Error message")
        msg103 = make_msg(msg_id=103, text="Check out https://www.udemy.com/course/course103/?couponCode=FREE")

        class MockClient:
            async def get_entity(self, channel):
                return "mock_entity"

            async def iter_messages(self, entity, **kwargs):
                yield msg103
                yield msg102
                yield msg101

            async def disconnect(self):
                pass

        def mock_process(msg, urls):
            if msg.id == 102:
                return (None, None, "error")
            elif msg.id in (101, 103):
                urls.add(f"https://www.udemy.com/course/course{msg.id}/")
                return (f"https://www.udemy.com/course/course{msg.id}/", None, "saved")
            return (None, None, "no_link")

        with (
            patch("udemy_scraper.scanner.connect", AsyncMock(return_value=MockClient())),
            patch("udemy_scraper.scanner.process_message", side_effect=mock_process),
            patch("udemy_scraper.scanner.resolve_pending", AsyncMock()),
            patch("udemy_scraper.scanner.save_checkpoint", return_value=True),
        ):
            res_cp = await run_incremental(cp, existing_urls)

        assert 101 in res_cp.seen_ids
        assert 103 in res_cp.seen_ids
        assert 102 in res_cp.failed_ids
        # Range must exclude 102: [[1, 101], [103, 103]]
        assert res_cp.scanned_ranges == [[1, 101], [103, 103]]
        # Contiguous HWM must NOT cross failed message 102!
        assert res_cp.high_water_mark == 101
        assert res_cp.contiguous_hwm == 101
        assert res_cp.latest_scanned_id == 103

    @pytest.mark.anyio
    async def test_incremental_unresolved_message_prevents_hwm_advance(self, tmp_path, make_msg):
        """When message 101 is an indirect URL that fails Playwright resolution, HWM remains at 100."""
        cp = Checkpoint(
            seen_ids=set(range(1, 101)),
            high_water_mark=100,
            latest_scanned_id=100,
            scanned_ranges=[[1, 100]],
        )
        existing_urls = set()

        msg101 = make_msg(msg_id=101, text="Enroll at https://coursefolder.net/link101")
        msg102 = make_msg(msg_id=102, text="Check out https://www.udemy.com/course/course102/?couponCode=FREE")
        msg103 = make_msg(msg_id=103, text="Check out https://www.udemy.com/course/course103/?couponCode=FREE")

        class MockClient:
            async def get_entity(self, channel):
                return "mock_entity"

            async def iter_messages(self, entity, **kwargs):
                yield msg103
                yield msg102
                yield msg101

            async def disconnect(self):
                pass

        def mock_process(msg, urls):
            if msg.id == 101:
                return (None, "https://coursefolder.net/link101", S_INDIRECT)
            elif msg.id in (102, 103):
                urls.add(f"https://www.udemy.com/course/course{msg.id}/")
                return (f"https://www.udemy.com/course/course{msg.id}/", None, S_SAVED)
            return (None, None, "no_link")

        # Playwright resolution fails to resolve msg 101 (leaves it in failed_ids)
        async def mock_resolve_pending(pending, checkpoint, urls, stats):
            pass

        with (
            patch("udemy_scraper.scanner.connect", AsyncMock(return_value=MockClient())),
            patch("udemy_scraper.scanner.process_message", side_effect=mock_process),
            patch("udemy_scraper.scanner.resolve_pending", side_effect=mock_resolve_pending),
            patch("udemy_scraper.scanner.save_checkpoint", return_value=True),
        ):
            res_cp = await run_incremental(cp, existing_urls)

        assert 101 in res_cp.failed_ids
        assert 102 in res_cp.seen_ids
        assert 103 in res_cp.seen_ids
        # Scanned ranges exclude 101: [[1, 100], [102, 103]]
        assert res_cp.scanned_ranges == [[1, 100], [102, 103]]
        # HWM must NOT cross 101!
        assert res_cp.high_water_mark == 100
        assert res_cp.contiguous_hwm == 100
        assert res_cp.latest_scanned_id == 103

    @pytest.mark.anyio
    async def test_incremental_failed_url_persistence_tracked_as_failure(self, tmp_path, make_msg):
        """When URL file persistence fails, the message is treated as failed and HWM does not advance past it."""
        cp = Checkpoint(
            seen_ids=set(range(1, 101)),
            high_water_mark=100,
            latest_scanned_id=100,
            scanned_ranges=[[1, 100]],
        )
        existing_urls = set()

        msg101 = make_msg(msg_id=101, text="Check out https://www.udemy.com/course/course101/?couponCode=FREE")
        msg102 = make_msg(msg_id=102, text="Check out https://www.udemy.com/course/course102/?couponCode=FREE")

        class MockClient:
            async def get_entity(self, channel):
                return "mock_entity"

            async def iter_messages(self, entity, **kwargs):
                yield msg102
                yield msg101

            async def disconnect(self):
                pass

        def mock_save_url(url, existing, output_file=None):
            if "course101" in url:
                raise OSError("Disk write failed / out of space")
            existing.add(url)
            return True

        with (
            patch("udemy_scraper.scanner.connect", AsyncMock(return_value=MockClient())),
            patch("udemy_scraper.message_processor.save_url", side_effect=mock_save_url),
            patch("udemy_scraper.scanner.resolve_pending", AsyncMock()),
            patch("udemy_scraper.scanner.save_checkpoint", return_value=True),
        ):
            res_cp = await run_incremental(cp, existing_urls)

        # Message 101 raised OSError during save_url, caught as S_ERROR, tracked in failed_ids
        assert 101 in res_cp.failed_ids
        assert 101 not in res_cp.seen_ids
        assert 102 in res_cp.seen_ids
        assert res_cp.high_water_mark == 100
        assert res_cp.scanned_ranges == [[1, 100], [102, 102]]

    @pytest.mark.anyio
    async def test_incremental_failed_candidate_hwm_save_preserves_in_memory_state(self, tmp_path, make_msg):
        """When persisting candidate HWM fails, CheckpointPersistenceError is raised and in-memory state is not mutated."""
        cp = Checkpoint(
            seen_ids=set(range(1, 101)),
            high_water_mark=100,
            latest_scanned_id=100,
            scanned_ranges=[[1, 100]],
        )
        existing_urls = set()

        msg101 = make_msg(msg_id=101, text="Check out https://www.udemy.com/course/course101/?couponCode=FREE")

        class MockClient:
            async def get_entity(self, channel):
                return "mock_entity"

            async def iter_messages(self, entity, **kwargs):
                yield msg101

            async def disconnect(self):
                pass

        # Allow intermediate saves during _scan_messages, but fail when candidate_cp is saved
        def mock_save_checkpoint(checkpoint, seen_file=None):
            if checkpoint.high_water_mark == 101:
                return False  # Candidate save fails!
            return True

        with (
            patch("udemy_scraper.scanner.connect", AsyncMock(return_value=MockClient())),
            patch("udemy_scraper.scanner.resolve_pending", AsyncMock()),
            patch("udemy_scraper.scanner.save_checkpoint", side_effect=mock_save_checkpoint),
        ):
            with pytest.raises(CheckpointPersistenceError):
                await run_incremental(cp, existing_urls)

        # In-memory HWM and scanned_ranges must NOT be mutated to candidate values
        assert cp.high_water_mark == 100
        assert cp.scanned_ranges == [[1, 100]]

    @pytest.mark.anyio
    async def test_incremental_failed_final_save_raises_error(self, tmp_path, make_msg):
        """When the final save_checkpoint fails in run_incremental, CheckpointPersistenceError is raised."""
        cp = Checkpoint(
            seen_ids=set(range(1, 101)),
            high_water_mark=100,
            latest_scanned_id=100,
            scanned_ranges=[[1, 100]],
        )
        existing_urls = set()

        class MockClient:
            async def get_entity(self, channel):
                return "mock_entity"

            async def iter_messages(self, entity, **kwargs):
                if False:
                    yield

            async def disconnect(self):
                pass

        with (
            patch("udemy_scraper.scanner.connect", AsyncMock(return_value=MockClient())),
            patch("udemy_scraper.scanner.resolve_pending", AsyncMock()),
            patch("udemy_scraper.scanner.save_checkpoint", return_value=False),
        ):
            with pytest.raises(CheckpointPersistenceError):
                await run_incremental(cp, existing_urls)

    @pytest.mark.anyio
    async def test_full_scan_persistence_failure_raises_error(self, tmp_path, make_msg):
        """When candidate persistence fails after full scan, CheckpointPersistenceError is raised and in-memory state is intact."""
        from udemy_scraper.scanner import run_full_scan

        cp = Checkpoint()
        existing_urls = set()
        msg = make_msg(msg_id=1, text="Check out https://www.udemy.com/course/test/?couponCode=FREE")

        class MockClient:
            async def get_entity(self, channel):
                return "mock_entity"

            async def iter_messages(self, entity, **kwargs):
                yield msg

            async def disconnect(self):
                pass

        # Fail candidate save when HWM is computed
        def mock_save(checkpoint, seen_file=None):
            if checkpoint.high_water_mark == 1:
                return False
            return True

        with (
            patch("udemy_scraper.scanner.connect", AsyncMock(return_value=MockClient())),
            patch("udemy_scraper.scanner.resolve_pending", AsyncMock()),
            patch("udemy_scraper.scanner.save_checkpoint", side_effect=mock_save),
        ):
            with pytest.raises(CheckpointPersistenceError):
                await run_full_scan(cp, existing_urls)

        # In-memory marks not updated
        assert cp.high_water_mark == 0

    @pytest.mark.anyio
    async def test_cli_main_clears_latest_run_file_before_scan(self, tmp_path):
        """cli.main() clears latest_run_links.txt at the start of execution after auth."""
        from udemy_scraper.cli import main
        from udemy_scraper.config import LATEST_RUN_OUTPUT_FILE

        # Populate with stale URLs from an older execution
        LATEST_RUN_OUTPUT_FILE.write_text("https://udemy.com/stale-url-1/\nhttps://udemy.com/stale-url-2/\n", encoding="utf-8")
        assert LATEST_RUN_OUTPUT_FILE.stat().st_size > 0

        class MockConnectedClient:
            async def disconnect(self):
                pass

        mock_client = MockConnectedClient()

        with (
            patch("udemy_scraper.cli.API_ID", 12345678),
            patch("udemy_scraper.cli.API_HASH", "dummy_hash"),
            patch("udemy_scraper.cli.acquire_lock", return_value=True),
            patch("udemy_scraper.cli.release_lock", return_value=None),
            patch("udemy_scraper.cli.connect", AsyncMock(return_value=mock_client)),
            patch("udemy_scraper.backup_manager.create_timestamped_backup", return_value=tmp_path / "bak"),
            patch("udemy_scraper.backup_manager.verify_backup_integrity", return_value=True),
            patch("udemy_scraper.scanner.run_incremental", AsyncMock()) as mock_scan,
        ):
            await main(["--limit", "5"])

        mock_scan.assert_awaited_once()
        assert mock_scan.call_args.kwargs.get("client") is mock_client
        # File must be cleared to 0 bytes
        assert LATEST_RUN_OUTPUT_FILE.exists()
        assert LATEST_RUN_OUTPUT_FILE.stat().st_size == 0

    @pytest.mark.anyio
    async def test_cli_main_aborted_safety_backup_does_not_leave_stale_latest_run_file(self, tmp_path):
        """After auth succeeds, even if backup aborts, stale latest-run links are already cleared."""
        from udemy_scraper.cli import main
        from udemy_scraper.config import LATEST_RUN_OUTPUT_FILE

        # Populate with stale URLs from an older execution
        LATEST_RUN_OUTPUT_FILE.write_text("https://udemy.com/stale-url-1/\n", encoding="utf-8")
        assert LATEST_RUN_OUTPUT_FILE.stat().st_size > 0

        class MockConnectedClient:
            async def disconnect(self):
                pass

        with (
            patch("udemy_scraper.cli.API_ID", 12345678),
            patch("udemy_scraper.cli.API_HASH", "dummy_hash"),
            patch("udemy_scraper.cli.acquire_lock", return_value=True),
            patch("udemy_scraper.cli.release_lock", return_value=None),
            patch("udemy_scraper.cli.connect", AsyncMock(return_value=MockConnectedClient())),
            patch("udemy_scraper.backup_manager.create_timestamped_backup", side_effect=RuntimeError("Disk failure")),
        ):
            with pytest.raises(SystemExit):
                await main([])

        # Stale results must NOT remain in the file
        assert LATEST_RUN_OUTPUT_FILE.exists()
        assert LATEST_RUN_OUTPUT_FILE.stat().st_size == 0
