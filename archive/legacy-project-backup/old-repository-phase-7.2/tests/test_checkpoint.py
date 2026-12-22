"""
tests/test_checkpoint.py — Tests for checkpoint model, persistence, and atomic saves
===================================================================================
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from udemy_scraper.checkpoint_manager import (
    Checkpoint,
    HISTORICAL_CHECKPOINT_FINGERPRINT,
    _is_verified_historical_checkpoint,
    compute_ids_fingerprint,
    load_checkpoint,
    save_checkpoint,
)


class TestCheckpoint:
    """Tests for Checkpoint loading, saving, migration, and round-trips."""

    def test_v2_round_trip(self, tmp_path):
        cp = Checkpoint(
            seen_ids={10, 20, 30}, failed_ids={99},
            high_water_mark=100, scanned_ranges=[[1, 100]],
        )
        f = tmp_path / "seen.json"
        assert save_checkpoint(cp, seen_file=f) is True
        loaded = load_checkpoint(seen_file=f)
        assert loaded.version == 2
        assert loaded.seen_ids == {10, 20, 30}
        assert loaded.failed_ids == {99}
        assert loaded.high_water_mark == 100
        assert loaded.scanned_ranges == [[1, 100]]

    def test_v1_dict_migration(self, tmp_path):
        f = tmp_path / "seen_messages.json"
        f.write_text(json.dumps({"seen_ids": ["1", "50", "100"]}))
        cp = load_checkpoint(seen_file=f)
        assert cp.version == 2
        assert cp.seen_ids == {1, 50, 100}
        # Strict consecutive ranges without generic clustering
        assert cp.scanned_ranges == [[1, 1], [50, 50], [100, 100]]
        assert cp.high_water_mark == 1  # contiguous from 1 stops at 1

    def test_v1_list_migration(self, tmp_path):
        f = tmp_path / "seen_messages.json"
        f.write_text(json.dumps([10, 20, 30]))
        cp = load_checkpoint(seen_file=f)
        assert cp.seen_ids == {10, 20, 30}
        assert cp.scanned_ranges == [[10, 10], [20, 20], [30, 30]]
        assert cp.high_water_mark == 10  # first contiguous block [10, 10] ends at 10 (does not advance to 30)

    def test_missing_file_returns_empty(self, tmp_path):
        cp = load_checkpoint(seen_file=tmp_path / "nofile.json")
        assert len(cp.seen_ids) == 0
        assert cp.high_water_mark == 0

    def test_corrupt_json_recovers_from_backup(self, tmp_path):
        main = tmp_path / "seen_messages.json"
        backup = tmp_path / "seen_messages_backup.json"
        main.write_text("{corrupt json!!")
        backup.write_text(json.dumps({"seen_ids": ["5", "10"]}))
        cp = load_checkpoint(seen_file=main)
        assert cp.seen_ids == {5, 10}

    def test_to_dict_serialisation(self):
        cp = Checkpoint(
            seen_ids={3, 1, 2}, failed_ids={10},
            high_water_mark=50, scanned_ranges=[[1, 50]],
        )
        d = cp.to_dict()
        assert d["seen_ids"] == [1, 2, 3]
        assert d["failed_ids"] == [10]
        assert d["version"] == 2

    def test_from_dict_type_coercion(self):
        d = {
            "version": 2,
            "seen_ids": ["1", "2"],
            "failed_ids": ["99"],
            "high_water_mark": "100",
            "scanned_ranges": [["1", "100"]],
        }
        cp = Checkpoint.from_dict(d)
        assert cp.seen_ids == {1, 2}
        assert cp.failed_ids == {99}
        assert cp.high_water_mark == 100
        assert cp.scanned_ranges == [[1, 100]]

    def test_hwm_does_not_cross_historical_gap(self):
        """Contiguous HWM must strictly stop at the first gap and not jump to 37810."""
        cp = Checkpoint(
            scanned_ranges=[[1, 5114], [32811, 37810]],
            high_water_mark=37810,
        )
        assert cp.high_water_mark == 5114
        assert cp.contiguous_hwm == 5114
        assert cp.latest_scanned_id == 37810

    def test_legacy_migration_sets_contiguous_hwm_5114(self, tmp_path, verified_historical_data):
        """Legacy checkpoint matching verified fingerprint preserves all IDs and sets contiguous HWM=5114."""
        f = tmp_path / "seen_messages.json"
        f.write_text(json.dumps(verified_historical_data), encoding="utf-8")
        cp = load_checkpoint(seen_file=f)

        assert len(cp.seen_ids) == 10000
        assert cp.high_water_mark == 5114
        assert cp.contiguous_hwm == 5114
        assert cp.latest_scanned_id == 37810
        assert cp.scanned_ranges == [[1, 5114], [32811, 37810]]


class TestAtomicSave:
    """Tests for atomic checkpoint saving with Windows retry logic."""

    def test_atomic_replace(self, tmp_path):
        f = tmp_path / "seen.json"
        cp = Checkpoint(seen_ids={1, 2}, high_water_mark=2, scanned_ranges=[[1, 2]])
        assert save_checkpoint(cp, seen_file=f) is True
        data = json.loads(f.read_text())
        assert set(data["seen_ids"]) == {1, 2}

    def test_permission_error_retries(self, tmp_path):
        f = tmp_path / "seen.json"
        cp = Checkpoint(seen_ids={1}, high_water_mark=1, scanned_ranges=[[1, 1]])

        original_replace = Path.replace
        replace_calls = [0]

        def mock_replace(self_path, target):
            replace_calls[0] += 1
            if replace_calls[0] <= 2:
                raise PermissionError("mocked lock")
            return original_replace(self_path, target)

        with (
            patch("udemy_scraper.checkpoint_manager.MAX_SAVE_RETRIES", 5),
            patch("udemy_scraper.checkpoint_manager.SAVE_RETRY_BASE_DELAY", 0.01),
            patch.object(Path, "replace", mock_replace),
        ):
            success = save_checkpoint(cp, seen_file=f)

        assert success is True
        assert f.exists()
        assert replace_calls[0] == 3

    def test_repeated_permission_error_fails_and_preserves_original(self, tmp_path):
        """When atomic replace repeatedly fails with PermissionError, return False, preserve original, clean up tmp."""
        f = tmp_path / "seen.json"
        f.write_text(json.dumps({"version": 2, "seen_ids": [10], "high_water_mark": 10}), encoding="utf-8")
        original_content = f.read_text(encoding="utf-8")

        cp = Checkpoint(seen_ids={42}, high_water_mark=42, scanned_ranges=[[1, 42]])

        def always_fail(self_path, target):
            raise PermissionError("persistent lock")

        with (
            patch("udemy_scraper.checkpoint_manager.MAX_SAVE_RETRIES", 2),
            patch("udemy_scraper.checkpoint_manager.SAVE_RETRY_BASE_DELAY", 0.01),
            patch.object(Path, "replace", always_fail),
        ):
            success = save_checkpoint(cp, seen_file=f)

        assert success is False
        assert f.read_text(encoding="utf-8") == original_content  # original file preserved intact
        temp_file = f.with_name(f"{f.stem}.tmp")
        assert not temp_file.exists()  # temporary file cleaned up

    def test_sparse_ids_migration_does_not_invent_coverage(self, tmp_path):
        """Sparse IDs with small numerical gaps must produce disjoint ranges without inventing coverage."""
        f = tmp_path / "seen_messages.json"
        sparse_ids = [1, 2, 3, 5, 6, 8, 10, 11, 12]
        f.write_text(json.dumps({"seen_ids": [str(x) for x in sparse_ids]}), encoding="utf-8")
        cp = load_checkpoint(seen_file=f)
        assert cp.seen_ids == set(sparse_ids)
        # Gaps: 4 is missing, 7 is missing, 9 is missing
        # Migration must NOT merge across these gaps
        assert cp.scanned_ranges == [[1, 3], [5, 6], [8, 8], [10, 12]]
        # Contiguous HWM starts at 1, goes to 3, stops because 4 is missing
        assert cp.high_water_mark == 3
        assert cp.contiguous_hwm == 3
        assert cp.latest_scanned_id == 12

    def test_failed_checkpoint_persistence_returns_false(self, tmp_path):
        """When all save attempts including fallback fail, save_checkpoint must return False."""
        f = tmp_path / "seen.json"
        cp = Checkpoint(seen_ids={42}, high_water_mark=42)

        def raise_oserror(*args, **kwargs):
            raise OSError("Disk failure / write error")

        with (
            patch("udemy_scraper.checkpoint_manager.MAX_SAVE_RETRIES", 1),
            patch.object(Path, "replace", raise_oserror),
            patch.object(Path, "open", raise_oserror),
        ):
            success = save_checkpoint(cp, seen_file=f)

        assert success is False

    def test_sparse_ids_with_historical_endpoints_do_not_match_legacy_profile(self, tmp_path):
        """Sparse IDs containing historical endpoints {1, 5114, 32811, 37810} must NOT infer full historical coverage."""
        f = tmp_path / "seen_messages.json"
        endpoint_ids = [1, 5114, 32811, 37810]
        f.write_text(json.dumps({"seen_ids": [str(x) for x in endpoint_ids]}), encoding="utf-8")
        cp = load_checkpoint(seen_file=f)

        # Every ID preserved
        assert cp.seen_ids == {1, 5114, 32811, 37810}
        # Must produce strictly disjoint consecutive ranges, NEVER [[1, 5114], [32811, 37810]]!
        assert cp.scanned_ranges == [[1, 1], [5114, 5114], [32811, 32811], [37810, 37810]]
        # Contiguous HWM stops at 1 because 2 is missing
        assert cp.high_water_mark == 1
        assert cp.contiguous_hwm == 1
        assert cp.latest_scanned_id == 37810

    def test_sparse_ids_with_endpoints_and_partial_fill_does_not_invent_coverage(self, tmp_path):
        """Partial fill including endpoints must NOT trigger historical profile (requires exact 10,000 count)."""
        f = tmp_path / "seen_messages.json"
        # 20 IDs in block 1 (including 1 and 5114) and 20 IDs in block 2 (including 32811 and 37810)
        b1 = [1, 2, 3] + list(range(100, 116)) + [5114]
        b2 = [32811] + list(range(35000, 35018)) + [37810]
        partial_ids = b1 + b2
        assert len(partial_ids) == 40  # far short of 10,000

        f.write_text(json.dumps({"seen_ids": [str(x) for x in partial_ids]}), encoding="utf-8")
        cp = load_checkpoint(seen_file=f)

        # Scanned ranges must not bridge the internal gaps
        assert [1, 5114] not in cp.scanned_ranges
        assert [32811, 37810] not in cp.scanned_ranges
        assert [1, 3] in cp.scanned_ranges
        assert [5114, 5114] in cp.scanned_ranges
        assert cp.high_water_mark == 3
        assert cp.contiguous_hwm == 3

    def test_exact_historical_checkpoint_fingerprint_accepted(
        self, tmp_path, verified_historical_data, verified_historical_ids
    ):
        """Exact historical checkpoint matching the trusted SHA-256 fingerprint is verified and loaded."""
        from udemy_scraper.gap_recovery import detect_gaps

        assert len(verified_historical_ids) == 10000
        assert compute_ids_fingerprint(verified_historical_ids) == HISTORICAL_CHECKPOINT_FINGERPRINT
        assert _is_verified_historical_checkpoint(verified_historical_ids) is True

        f = tmp_path / "seen_messages.json"
        f.write_text(json.dumps(verified_historical_data), encoding="utf-8")
        cp = load_checkpoint(seen_file=f)

        assert cp.scanned_ranges == [[1, 5114], [32811, 37810]]
        assert cp.high_water_mark == 5114
        assert cp.contiguous_hwm == 5114
        assert cp.latest_scanned_id == 37810
        assert detect_gaps(cp) == [(5115, 32810)]

    def test_same_record_count_different_ids_rejected(self, tmp_path):
        """A checkpoint with exactly 10,000 IDs but different ID values is rejected by fingerprint verification."""
        # 10,000 synthetic IDs spanning 1..5000 and 40001..45000
        synth_ids = set(range(1, 5001)) | set(range(40001, 45001))
        assert len(synth_ids) == 10000
        assert compute_ids_fingerprint(synth_ids) != HISTORICAL_CHECKPOINT_FINGERPRINT
        assert _is_verified_historical_checkpoint(synth_ids) is False

        f = tmp_path / "seen_messages.json"
        f.write_text(json.dumps({"seen_ids": [str(x) for x in sorted(synth_ids)]}), encoding="utf-8")
        cp = load_checkpoint(seen_file=f)

        # Must NOT infer historical ranges [[1, 5114], [32811, 37810]]
        assert cp.scanned_ranges != [[1, 5114], [32811, 37810]]
        assert [1, 5114] not in cp.scanned_ranges
        assert [32811, 37810] not in cp.scanned_ranges
        # Preserves all 10,000 IDs
        assert len(cp.seen_ids) == 10000

    def test_altered_first_block_ids_rejected(self, tmp_path, verified_historical_ids):
        """Altering a single ID in block 1 fails fingerprint verification and rejects the historical profile."""
        ids = set(verified_historical_ids)

        # Substitute 49 with 2 in block 1 (both within 1..5114, total count still 10,000)
        assert 49 in ids
        assert 2 not in ids
        altered_ids = (ids - {49}) | {2}
        assert len(altered_ids) == 10000

        assert compute_ids_fingerprint(altered_ids) != HISTORICAL_CHECKPOINT_FINGERPRINT
        assert _is_verified_historical_checkpoint(altered_ids) is False

        f = tmp_path / "seen_messages.json"
        f.write_text(json.dumps({"seen_ids": [str(x) for x in sorted(altered_ids)]}), encoding="utf-8")
        cp = load_checkpoint(seen_file=f)

        assert cp.scanned_ranges != [[1, 5114], [32811, 37810]]
        assert [1, 5114] not in cp.scanned_ranges

    def test_altered_second_block_ids_rejected(self, tmp_path, verified_historical_ids):
        """Altering a single ID in block 2 fails fingerprint verification and rejects the historical profile."""
        ids = set(verified_historical_ids)

        # Substitute 37810 with 37811 (total count still 10,000)
        assert 37810 in ids
        assert 37811 not in ids
        altered_ids = (ids - {37810}) | {37811}
        assert len(altered_ids) == 10000

        assert compute_ids_fingerprint(altered_ids) != HISTORICAL_CHECKPOINT_FINGERPRINT
        assert _is_verified_historical_checkpoint(altered_ids) is False

        f = tmp_path / "seen_messages.json"
        f.write_text(json.dumps({"seen_ids": [str(x) for x in sorted(altered_ids)]}), encoding="utf-8")
        cp = load_checkpoint(seen_file=f)

        assert cp.scanned_ranges != [[1, 5114], [32811, 37810]]
        assert [32811, 37810] not in cp.scanned_ranges

    def test_historical_gap_remains_unscanned_for_nonmatching_checkpoints(self, tmp_path):
        """For nonmatching checkpoints, the historical gap 5115–32810 is NEVER marked as scanned."""
        f = tmp_path / "seen_messages.json"
        # IDs near the gap boundaries
        sparse_ids = [5114, 5115, 32810, 32811]
        f.write_text(json.dumps({"seen_ids": [str(x) for x in sparse_ids]}), encoding="utf-8")
        cp = load_checkpoint(seen_file=f)

        assert _is_verified_historical_checkpoint(set(sparse_ids)) is False
        assert [5115, 32810] not in cp.scanned_ranges
        assert [1, 5114] not in cp.scanned_ranges
        assert [32811, 37810] not in cp.scanned_ranges
        # Contiguous HWM of first block [5114, 5115] stops at 5115 and does not cross gap to 32811
        assert cp.high_water_mark == 5115
        assert cp.high_water_mark < 32810
