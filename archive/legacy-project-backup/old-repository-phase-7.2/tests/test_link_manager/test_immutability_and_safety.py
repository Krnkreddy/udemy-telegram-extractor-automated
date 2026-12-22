"""
tests/test_link_manager/test_immutability_and_safety.py
=======================================================

Verifies that Link Manager operations strictly preserve the integrity of
production files (permanent archive, latest run file, and scraper checkpoints).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import pytest

from udemy_link_manager.config import (
    LATEST_RUN_FILE,
    PERMANENT_ARCHIVE_FILE,
    PROJECT_ROOT,
)
from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.services.batch_manager import BatchManager
from udemy_link_manager.services.browser_service import MockBrowserLauncher
from udemy_link_manager.services.export_service import ExportService
from udemy_link_manager.services.link_loader import LinkLoader


def _file_sha256(path: Path) -> str:
    """Return hex SHA-256 hash of file contents (empty string if missing)."""
    if not path.exists():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestProductionDataImmutability:
    """Proves that Link Manager operations never alter scraper files."""

    def test_production_files_remain_bit_for_bit_identical(self, tmp_path):
        checkpoint_file = PROJECT_ROOT / "data" / "checkpoints" / "seen_messages.json"

        # Record baseline hashes
        archive_hash_before = _file_sha256(PERMANENT_ARCHIVE_FILE)
        latest_hash_before = _file_sha256(LATEST_RUN_FILE)
        checkpoint_hash_before = _file_sha256(checkpoint_file)

        # 1. Instantiate LinkLoader and load permanent archive
        test_db = TrackingDatabase(db_path=tmp_path / "safety_test.sqlite3")
        loader = LinkLoader(test_db)
        items, stats = loader.load_permanent_archive()

        assert len(items) > 0
        assert stats.total_valid > 0

        # 2. Instantiate LinkLoader and load latest run
        loader.load_latest_run()

        # 3. Instantiate LinkLoader and load combined
        loader.load_combined()

        # 4. Run simulated batch launch with MockBrowserLauncher
        mock_launcher = MockBrowserLauncher()
        batch_mgr = BatchManager(test_db)
        batch_mgr.set_items(items, stats)
        batch = batch_mgr.get_next_batch(10)

        for it in batch:
            success, msg = mock_launcher.launch(it.original_url)
            assert success is True
            test_db.record_launch_success(it.canonical_url, it.original_url, it.source)
            batch_mgr.update_item_status(it, it.status)

        # 5. Export items
        export_target = tmp_path / "exported.txt"
        ExportService.export_to_txt(batch, export_target)

        # 6. Reset history on the test DB
        test_db.reset_history()

        # Compare hashes after all operations
        archive_hash_after = _file_sha256(PERMANENT_ARCHIVE_FILE)
        latest_hash_after = _file_sha256(LATEST_RUN_FILE)
        checkpoint_hash_after = _file_sha256(checkpoint_file)

        assert archive_hash_before == archive_hash_after, "Permanent archive was modified!"
        assert latest_hash_before == latest_hash_after, "Latest run file was modified!"
        assert checkpoint_hash_before == checkpoint_hash_after, "Checkpoint file was modified!"
