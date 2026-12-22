"""
tests/test_message_processor.py — Tests for message processing orchestration and status
======================================================================================
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from udemy_scraper.config import (
    S_DUPLICATE,
    S_ERROR,
    S_INDIRECT,
    S_NO_LINK,
    S_SAVED,
    S_UNRESOLVED,
)
from udemy_scraper.message_processor import make_stats, process_message


class TestProcessMessage:
    """Tests for the top-level process_message function."""

    UDEMY = "https://www.udemy.com/course/python/?couponCode=TEST"

    def test_make_stats(self):
        stats = make_stats()
        assert stats["visited"] == 0
        assert stats[S_SAVED] == 0
        assert stats[S_DUPLICATE] == 0
        assert stats[S_NO_LINK] == 0
        assert stats[S_INDIRECT] == 0
        assert stats[S_UNRESOLVED] == 0
        assert stats[S_ERROR] == 0

    def test_saved_status(self, tmp_path, make_msg, make_button):
        existing: set[str] = set()
        btn = make_button("Enroll", self.UDEMY)
        msg = make_msg(buttons=[btn])
        with patch("udemy_scraper.storage.OUTPUT_FILE", tmp_path / "urls.txt"):
            url, indirect, status = process_message(msg, existing)
        assert status == S_SAVED
        assert url == self.UDEMY

    def test_duplicate_status(self, tmp_path, make_msg, make_button):
        existing = {self.UDEMY}
        btn = make_button("Enroll", self.UDEMY)
        msg = make_msg(buttons=[btn])
        with patch("udemy_scraper.storage.OUTPUT_FILE", tmp_path / "urls.txt"):
            _, _, status = process_message(msg, existing)
        assert status == S_DUPLICATE

    def test_indirect_status(self, make_msg, make_button):
        btn = make_button("Enroll Free", "https://example.org/go/1")
        msg = make_msg(buttons=[btn])
        _, indirect, status = process_message(msg, set())
        assert status == S_INDIRECT
        assert indirect == "https://example.org/go/1"

    def test_unresolved_status(self, make_msg, make_button):
        btn = make_button("Enroll Free", None)
        msg = make_msg(buttons=[btn])
        _, _, status = process_message(msg, set())
        assert status == S_UNRESOLVED

    def test_no_link_status(self, make_msg):
        msg = make_msg(text="Hello world, no URLs here")
        _, _, status = process_message(msg, set())
        assert status == S_NO_LINK

    def test_error_status(self):
        bad_msg = SimpleNamespace(
            id=99, reply_markup=None, message=None, entities=None
        )
        with patch("udemy_scraper.message_processor.extract_direct_udemy_url", side_effect=RuntimeError("boom")):
            _, _, status = process_message(bad_msg, set())
        assert status == S_ERROR

    def test_failed_url_persistence_returns_error_status(self, make_msg, make_button):
        """When saving the URL fails due to OSError, process_message must return S_ERROR."""
        btn = make_button("Enroll", self.UDEMY)
        msg = make_msg(buttons=[btn])
        with patch("udemy_scraper.message_processor.save_url", side_effect=OSError("Disk write error")):
            url, indirect, status = process_message(msg, set())
        assert status == S_ERROR
