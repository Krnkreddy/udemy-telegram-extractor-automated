"""
tests/test_gap_recovery.py — Tests for historical gap detection and range merging
=================================================================================
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch
import pytest

from udemy_scraper.checkpoint_manager import (
    Checkpoint,
    CheckpointPersistenceError,
    _cluster_ids_to_ranges,
    _merge_ranges,
)
from udemy_scraper.gap_recovery import detect_gaps
from udemy_scraper.scanner import run_fill_gaps


class TestGapDetection:
    """Tests for detecting unscanned ranges between scanned blocks."""

    def test_single_gap(self):
        cp = Checkpoint(scanned_ranges=[[1, 100], [500, 600]], high_water_mark=600)
        assert detect_gaps(cp) == [(101, 499)]

    def test_no_gaps(self):
        cp = Checkpoint(scanned_ranges=[[1, 1000]], high_water_mark=1000)
        assert detect_gaps(cp) == []

    def test_gap_at_start(self):
        cp = Checkpoint(scanned_ranges=[[500, 1000]], high_water_mark=1000)
        assert detect_gaps(cp) == [(1, 499)]

    def test_multiple_gaps(self):
        cp = Checkpoint(
            scanned_ranges=[[1, 100], [200, 300], [500, 600]],
            high_water_mark=600,
        )
        assert detect_gaps(cp) == [(101, 199), (301, 499)]

    def test_empty_checkpoint_no_gaps(self):
        assert detect_gaps(Checkpoint()) == []

    def test_hwm_with_no_ranges(self):
        cp = Checkpoint(high_water_mark=100)
        assert detect_gaps(cp) == [(1, 100)]

    def test_real_project_gap(self):
        cp = Checkpoint(
            scanned_ranges=[[1, 5114], [32811, 37810]],
            high_water_mark=37810,
        )
        gaps = detect_gaps(cp)
        assert len(gaps) == 1
        assert gaps[0] == (5115, 32810)


class TestRangeMerging:

    def test_overlapping(self):
        assert _merge_ranges([[1, 5], [3, 8]]) == [[1, 8]]

    def test_adjacent(self):
        assert _merge_ranges([[1, 5], [6, 10]]) == [[1, 10]]

    def test_disjoint(self):
        assert _merge_ranges([[1, 5], [10, 15]]) == [[1, 5], [10, 15]]

    def test_unsorted_input(self):
        assert _merge_ranges([[10, 15], [1, 5]]) == [[1, 5], [10, 15]]

    def test_empty(self):
        assert _merge_ranges([]) == []

    def test_single(self):
        assert _merge_ranges([[1, 100]]) == [[1, 100]]

    def test_complex_merge(self):
        ranges = [[1, 5], [3, 8], [10, 15], [14, 20], [25, 30]]
        assert _merge_ranges(ranges) == [[1, 8], [10, 20], [25, 30]]


class TestIdClustering:

    def test_two_blocks(self):
        ids = set(range(1, 101)) | set(range(10000, 10101))
        ranges = _cluster_ids_to_ranges(ids, gap_threshold=500)
        assert len(ranges) == 2
        assert ranges[0] == [1, 100]
        assert ranges[1] == [10000, 10100]

    def test_single_block(self):
        ids = set(range(1, 501))
        ranges = _cluster_ids_to_ranges(ids, gap_threshold=500)
        assert len(ranges) == 1
        assert ranges[0] == [1, 500]

    def test_sparse_ids_within_threshold(self):
        ids = {1, 100, 200, 300, 400}
        ranges = _cluster_ids_to_ranges(ids, gap_threshold=500)
        assert len(ranges) == 1
        assert ranges[0] == [1, 400]

    def test_empty(self):
        assert _cluster_ids_to_ranges(set()) == []


class TestDeletedMessageGaps:

    def test_gap_in_seen_ids_is_normal(self):
        ids = set(range(1, 101)) - {15, 48, 72}
        ranges = _cluster_ids_to_ranges(ids, gap_threshold=500)
        assert len(ranges) == 1
        assert ranges[0] == [1, 100]

    def test_gap_detection_ignores_deleted_within_scanned(self):
        cp = Checkpoint(
            seen_ids=set(range(1, 101)) - {15, 48},
            scanned_ranges=[[1, 100]],
            high_water_mark=100,
        )
        assert detect_gaps(cp) == []


class TestInterruptedGapRecovery:
    """Tests that interrupted gap recovery never prematurely marks gaps as complete."""

    def test_interrupted_gap_recovery_preserves_gap(self):
        cp = Checkpoint(
            scanned_ranges=[[1, 5114], [32811, 37810]],
            high_water_mark=5114,
            latest_scanned_id=37810,
        )
        gaps_before = detect_gaps(cp)
        assert gaps_before == [(5115, 32810)]

        # Simulate partial scan of gap: 100 messages processed before interruption
        partial_ids = set(range(5115, 5215))
        cp.seen_ids.update(partial_ids)

        # Because scan was interrupted, scanned_ranges is NOT updated with [5115, 32810]
        gap_complete = False
        if gap_complete:
            cp.scanned_ranges.append([5115, 32810])

        gaps_after = detect_gaps(cp)
        # Gap is still detected so subsequent run can resume
        assert gaps_after == [(5115, 32810)]
        # But processed IDs are safely kept
        assert partial_ids.issubset(cp.seen_ids)

    def test_unresolved_failure_in_gap_prevents_range_completion(self):
        cp = Checkpoint(
            scanned_ranges=[[1, 5114], [32811, 37810]],
            high_water_mark=5114,
            latest_scanned_id=37810,
        )
        gap_start, gap_end = 5115, 32810

        # Simulate message 6000 failing or having unresolved button
        cp.failed_ids.add(6000)
        gap_complete = True
        shutdown = False

        has_failures = any(gap_start <= fid <= gap_end for fid in cp.failed_ids)
        assert has_failures is True

        # Gap must NOT be marked complete when failures exist in that range
        if gap_complete and not shutdown and not has_failures:
            cp.scanned_ranges.append([gap_start, gap_end])

        assert cp.scanned_ranges == [[1, 5114], [32811, 37810]]
        assert detect_gaps(cp) == [(5115, 32810)]

    @pytest.mark.anyio
    async def test_run_fill_gaps_success_bridges_gap_and_advances_hwm(self, tmp_path, make_msg):
        """When a gap is fully recovered, scanned_ranges merges and contiguous HWM advances."""
        cp = Checkpoint(
            seen_ids=set(range(1, 11)) | set(range(21, 31)),
            high_water_mark=10,
            latest_scanned_id=30,
            scanned_ranges=[[1, 10], [21, 30]],
        )
        existing_urls = set()

        gap_msgs = [make_msg(msg_id=i, text="No link here") for i in range(11, 21)]

        class MockClient:
            async def get_entity(self, channel):
                return "mock_entity"

            async def iter_messages(self, entity, **kwargs):
                for m in gap_msgs:
                    yield m

            async def disconnect(self):
                pass

        with (
            patch("udemy_scraper.scanner.connect", AsyncMock(return_value=MockClient())),
            patch("udemy_scraper.scanner.resolve_pending", AsyncMock()),
            patch("udemy_scraper.scanner.save_checkpoint", return_value=True),
        ):
            res_cp = await run_fill_gaps(cp, existing_urls)

        assert res_cp.scanned_ranges == [[1, 30]]
        assert res_cp.high_water_mark == 30
        assert detect_gaps(res_cp) == []

    @pytest.mark.anyio
    async def test_run_fill_gaps_interrupted_does_not_mark_complete(self, tmp_path, make_msg):
        """When gap recovery is interrupted, the uncompleted gap range is not added to scanned_ranges."""
        cp = Checkpoint(
            seen_ids=set(range(1, 11)) | set(range(21, 31)),
            high_water_mark=10,
            latest_scanned_id=30,
            scanned_ranges=[[1, 10], [21, 30]],
        )
        existing_urls = set()

        from udemy_scraper import scanner
        scanner.request_shutdown()

        class MockClient:
            async def get_entity(self, channel):
                return "mock_entity"

            async def iter_messages(self, entity, **kwargs):
                yield make_msg(msg_id=11, text="No link")

            async def disconnect(self):
                pass

        try:
            with (
                patch("udemy_scraper.scanner.connect", AsyncMock(return_value=MockClient())),
                patch("udemy_scraper.scanner.resolve_pending", AsyncMock()),
                patch("udemy_scraper.scanner.save_checkpoint", return_value=True),
            ):
                res_cp = await run_fill_gaps(cp, existing_urls)

            # Gap must still be present!
            assert res_cp.scanned_ranges == [[1, 10], [21, 30]]
            assert res_cp.high_water_mark == 10
            assert detect_gaps(res_cp) == [(11, 20)]
        finally:
            scanner._shutdown_requested = False

    @pytest.mark.anyio
    async def test_run_fill_gaps_excludes_failed_ids(self, tmp_path, make_msg):
        """When message 15 in gap 11–20 fails, 15 is excluded from completed coverage."""
        cp = Checkpoint(
            seen_ids=set(range(1, 11)) | set(range(21, 31)),
            high_water_mark=10,
            latest_scanned_id=30,
            scanned_ranges=[[1, 10], [21, 30]],
        )
        existing_urls = set()

        gap_msgs = [make_msg(msg_id=i, text="No link here") for i in range(11, 21)]

        class MockClient:
            async def get_entity(self, channel):
                return "mock_entity"

            async def iter_messages(self, entity, **kwargs):
                for m in gap_msgs:
                    yield m

            async def disconnect(self):
                pass

        def mock_process(msg, urls):
            if msg.id == 15:
                return (None, None, "error")
            return (None, None, "no_link")

        with (
            patch("udemy_scraper.scanner.connect", AsyncMock(return_value=MockClient())),
            patch("udemy_scraper.scanner.process_message", side_effect=mock_process),
            patch("udemy_scraper.scanner.resolve_pending", AsyncMock()),
            patch("udemy_scraper.scanner.save_checkpoint", return_value=True),
        ):
            res_cp = await run_fill_gaps(cp, existing_urls)

        assert 15 in res_cp.failed_ids
        # Gap 11-20 completed excluding 15: [[11, 14], [16, 20]]
        # Merged with [[1, 10], [21, 30]]: [[1, 14], [16, 30]]
        assert res_cp.scanned_ranges == [[1, 14], [16, 30]]
        assert res_cp.high_water_mark == 14  # Contiguous HWM stops at 14 because 15 failed!
        assert detect_gaps(res_cp) == [(15, 15)]  # Gap 15 is still detected for recovery!

    @pytest.mark.anyio
    async def test_run_fill_gaps_failed_persistence_raises_error(self, tmp_path, make_msg):
        """When save_checkpoint fails after gap recovery, CheckpointPersistenceError is raised."""
        cp = Checkpoint(
            seen_ids=set(range(1, 11)) | set(range(21, 31)),
            high_water_mark=10,
            latest_scanned_id=30,
            scanned_ranges=[[1, 10], [21, 30]],
        )
        existing_urls = set()
        gap_msgs = [make_msg(msg_id=i, text="No link here") for i in range(11, 21)]

        class MockClient:
            async def get_entity(self, channel):
                return "mock_entity"

            async def iter_messages(self, entity, **kwargs):
                for m in gap_msgs:
                    yield m

            async def disconnect(self):
                pass

        # Fail the candidate gap save
        def mock_save(checkpoint, seen_file=None):
            if [1, 30] in checkpoint.scanned_ranges or len(checkpoint.scanned_ranges) == 1:
                return False
            return True

        with (
            patch("udemy_scraper.scanner.connect", AsyncMock(return_value=MockClient())),
            patch("udemy_scraper.scanner.resolve_pending", AsyncMock()),
            patch("udemy_scraper.scanner.save_checkpoint", side_effect=mock_save),
        ):
            with pytest.raises(CheckpointPersistenceError):
                await run_fill_gaps(cp, existing_urls)

        # In-memory ranges not updated to candidate ranges
        assert cp.high_water_mark == 10
        assert cp.scanned_ranges == [[1, 10], [21, 30]]
