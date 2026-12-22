"""
tests/test_link_manager/test_link_loader.py
===========================================

Tests loading URLs from files, duplicate detection, invalid URL handling,
cross-referencing the tracking DB, and source file immutability.
"""

from __future__ import annotations

import hashlib
import pytest

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.models import LinkStatus
from udemy_link_manager.services.link_loader import LinkLoader


@pytest.fixture
def test_db(tmp_path):
    return TrackingDatabase(db_path=tmp_path / "test_tracking.sqlite3")


class TestLinkLoader:
    """Unit tests for LinkLoader."""

    def test_load_from_path_valid_links(self, tmp_path, test_db):
        file_path = tmp_path / "sample_links.txt"
        file_path.write_text(
            "https://www.udemy.com/course/python-course/?couponCode=FREE1\n"
            "https://www.udemy.com/course/javascript-course/?couponCode=FREE2\n",
            encoding="utf-8",
        )

        loader = LinkLoader(test_db)
        items, stats = loader.load_from_path(file_path, "sample")

        assert len(items) == 2
        assert stats.total_valid == 2
        assert stats.remaining == 2
        assert stats.opened == 0
        assert items[0].status == LinkStatus.REMAINING
        assert items[0].coupon_code == "FREE1"
        assert items[1].coupon_code == "FREE2"

    def test_load_empty_file_returns_empty_list_and_zero_stats(self, tmp_path, test_db):
        empty_file = tmp_path / "empty.txt"
        empty_file.write_text("", encoding="utf-8")

        loader = LinkLoader(test_db)
        items, stats = loader.load_from_path(empty_file)

        assert items == []
        assert stats.total_valid == 0
        assert stats.remaining == 0
        assert stats.opened == 0

    def test_load_missing_file_returns_empty(self, tmp_path, test_db):
        missing = tmp_path / "does_not_exist.txt"
        loader = LinkLoader(test_db)
        items, stats = loader.load_from_path(missing)

        assert items == []
        assert stats.total_valid == 0

    def test_load_detects_duplicates_within_source(self, tmp_path, test_db):
        dup_file = tmp_path / "dups.txt"
        dup_file.write_text(
            "https://www.udemy.com/course/python-course/?couponCode=FREE1\n"
            "https://udemy.com/course/python-course/?couponCode=FREE1\n"  # canonical duplicate
            "https://www.udemy.com/course/c-sharp-course/\n",
            encoding="utf-8",
        )

        loader = LinkLoader(test_db)
        items, stats = loader.load_from_path(dup_file)

        assert len(items) == 3
        assert stats.total_valid == 2
        assert stats.duplicates == 1
        assert items[1].status == LinkStatus.DUPLICATE

    def test_load_detects_invalid_urls(self, tmp_path, test_db):
        mixed_file = tmp_path / "mixed.txt"
        mixed_file.write_text(
            "https://www.udemy.com/course/valid-course/\n"
            "https://fakeudemy.com/course/scam/\n"
            "ftp://udemy.com/course/bad-scheme\n"
            "not_even_a_url\n",
            encoding="utf-8",
        )

        loader = LinkLoader(test_db)
        items, stats = loader.load_from_path(mixed_file)

        assert len(items) == 4
        assert stats.total_valid == 1
        assert stats.invalid == 3
        assert items[0].status == LinkStatus.REMAINING
        assert items[1].status == LinkStatus.INVALID
        assert items[2].status == LinkStatus.INVALID
        assert items[3].status == LinkStatus.INVALID

    def test_load_cross_references_tracking_database(self, tmp_path, test_db):
        # Pre-populate DB with 1 opened and 1 skipped link
        canon_opened = "https://www.udemy.com/course/already-opened/"
        canon_skipped = "https://www.udemy.com/course/already-skipped/"
        test_db.record_launch_success(canon_opened, canon_opened, "prev.txt")
        test_db.record_skipped(canon_skipped, canon_skipped, "prev.txt")

        test_file = tmp_path / "links.txt"
        test_file.write_text(
            f"{canon_opened}\n"
            f"{canon_skipped}\n"
            f"https://www.udemy.com/course/brand-new-course/\n",
            encoding="utf-8",
        )

        loader = LinkLoader(test_db)
        items, stats = loader.load_from_path(test_file)

        assert len(items) == 3
        assert stats.total_valid == 3
        assert stats.opened == 1
        assert stats.skipped == 1
        assert stats.remaining == 1

        assert items[0].status == LinkStatus.OPENED
        assert items[1].status == LinkStatus.SKIPPED
        assert items[2].status == LinkStatus.REMAINING

    def test_source_files_remain_100_percent_unmodified(self, tmp_path, test_db):
        test_file = tmp_path / "immutable.txt"
        raw_content = (
            "https://www.udemy.com/course/course-1/\n"
            "https://www.udemy.com/course/course-2/?couponCode=FREE\n"
        )
        test_file.write_text(raw_content, encoding="utf-8")
        hash_before = hashlib.sha256(test_file.read_bytes()).hexdigest()

        loader = LinkLoader(test_db)
        loader.load_from_path(test_file)

        hash_after = hashlib.sha256(test_file.read_bytes()).hexdigest()
        assert hash_before == hash_after
        assert test_file.read_text(encoding="utf-8") == raw_content
