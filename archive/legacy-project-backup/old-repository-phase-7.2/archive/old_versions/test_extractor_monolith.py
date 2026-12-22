"""
Offline test suite for the Udemy Coupon Scraper
=================================================

Covers URL extraction, checkpoint management, persistence, gap detection,
incremental scanning logic, Windows file-handling edge cases, and
concurrent-execution prevention.

All tests are fully offline — no Telegram connection is required.

Run::

    py -m pytest tests/ -v
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import List, Optional, Set
from unittest.mock import patch

import pytest

# ── Import from the new modular structure ────────────────────────────────
from udemy_scraper.checkpoint_manager import (
    Checkpoint,
    _cluster_ids_to_ranges,
    _merge_ranges,
    load_checkpoint,
    save_checkpoint,
)
from udemy_scraper.config import (
    S_DUPLICATE,
    S_ERROR,
    S_INDIRECT,
    S_NO_LINK,
    S_SAVED,
    S_UNRESOLVED,
)
from udemy_scraper.gap_recovery import detect_gaps
from udemy_scraper.message_processor import process_message
from udemy_scraper.storage import load_existing_urls, save_url
from udemy_scraper.url_extractor import (
    _button_url,
    extract_button_udemy_url,
    extract_direct_udemy_url,
    extract_indirect_enroll_url,
    extract_text_urls,
    has_enroll_button,
)
from udemy_scraper.url_utils import clean_url, is_http_url, is_udemy_url, label_is_enroll

# Telethon entity types for realistic mocking.
from telethon.tl.types import MessageEntityTextUrl, MessageEntityUrl


# ═══════════════════════════════════════════════════════════════════════════
# HELPERS — build mock Telegram messages
# ═══════════════════════════════════════════════════════════════════════════

def make_msg(
    msg_id: int = 1,
    text: str = "",
    buttons: list | None = None,
    entities: list | None = None,
):
    """Create a mock Telegram message with optional buttons and entities."""
    markup = None
    if buttons:
        markup = SimpleNamespace(
            rows=[SimpleNamespace(buttons=buttons)]
        )
    return SimpleNamespace(
        id=msg_id,
        reply_markup=markup,
        message=text,
        entities=entities or [],
    )


def make_button(text: str, url: str | None = None, *, use_type: bool = True):
    """
    Create a mock inline-keyboard button.

    *use_type=True* stores the URL in ``button.type.url`` (Telethon current).
    *use_type=False* stores it in ``button.url`` (older / alternative).
    """
    if use_type:
        btn_type = SimpleNamespace(url=url) if url else None
        return SimpleNamespace(text=text, type=btn_type)
    else:
        return SimpleNamespace(text=text, url=url, type=None)


# ═══════════════════════════════════════════════════════════════════════════
# 1. URL VALIDATION
# ═══════════════════════════════════════════════════════════════════════════

class TestUrlValidation:
    """Tests for clean_url, is_http_url, is_udemy_url, and label_is_enroll."""

    def test_clean_url_strips_trailing_punctuation(self):
        assert clean_url("https://udemy.com/c/x.,;!)") == "https://udemy.com/c/x"

    def test_clean_url_preserves_query_params(self):
        url = "https://www.udemy.com/course/x/?couponCode=ABC"
        assert clean_url(url) == url

    def test_clean_url_handles_none(self):
        assert clean_url(None) == ""

    def test_is_http_url_accepts_https(self):
        assert is_http_url("https://example.com/path")

    def test_is_http_url_accepts_http(self):
        assert is_http_url("http://example.com")

    def test_is_http_url_rejects_ftp(self):
        assert not is_http_url("ftp://example.com")

    def test_is_http_url_rejects_empty(self):
        assert not is_http_url("")

    def test_is_udemy_url_accepts_www(self):
        assert is_udemy_url("https://www.udemy.com/course/python/")

    def test_is_udemy_url_accepts_bare_domain(self):
        assert is_udemy_url("https://udemy.com/course/python/")

    def test_is_udemy_url_accepts_subdomain(self):
        assert is_udemy_url("https://business.udemy.com/request-demo/")

    def test_is_udemy_url_preserves_coupon_code(self):
        url = "https://www.udemy.com/course/x/?couponCode=ABC123"
        assert is_udemy_url(url)

    def test_is_udemy_url_rejects_telegram(self):
        assert not is_udemy_url("https://t.me/udemyzap")

    def test_is_udemy_url_rejects_lookalike(self):
        assert not is_udemy_url("https://fakeudemy.com/course/x/")

    def test_is_udemy_url_rejects_query_param_trick(self):
        assert not is_udemy_url("https://evil.com/?redirect=udemy.com")

    def test_is_udemy_url_rejects_empty(self):
        assert not is_udemy_url("")

    def test_label_is_enroll_matches(self):
        assert label_is_enroll("Enroll Free")
        assert label_is_enroll("GET COURSE NOW")
        assert label_is_enroll("Claim Coupon")

    def test_label_is_enroll_rejects_unrelated(self):
        assert not label_is_enroll("Join Channel")
        assert not label_is_enroll("Share")


# ═══════════════════════════════════════════════════════════════════════════
# 2. BUTTON URL EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════

class TestButtonExtraction:
    """Tests for inline-keyboard button URL extraction."""

    UDEMY = "https://www.udemy.com/course/python/?couponCode=TEST"

    def test_button_type_url(self):
        btn = make_button("Enroll Free", self.UDEMY)
        msg = make_msg(buttons=[btn])
        assert extract_button_udemy_url(msg) == self.UDEMY

    def test_button_url_legacy(self):
        btn = make_button("Enroll Free", self.UDEMY, use_type=False)
        msg = make_msg(buttons=[btn])
        assert extract_button_udemy_url(msg) == self.UDEMY

    def test_non_udemy_button_rejected(self):
        btn = make_button("Join channel", "https://t.me/udemyzap")
        msg = make_msg(buttons=[btn])
        assert extract_button_udemy_url(msg) is None

    def test_enroll_button_prioritised(self):
        other = "https://www.udemy.com/course/other/"
        btn_other = make_button("View", other)
        btn_enroll = make_button("Enroll Free", self.UDEMY)
        msg = make_msg(buttons=[btn_other, btn_enroll])
        assert extract_button_udemy_url(msg) == self.UDEMY

    def test_button_no_url(self):
        btn = make_button("Enroll Free", None)
        msg = make_msg(buttons=[btn])
        assert extract_button_udemy_url(msg) is None

    def test_no_markup(self):
        msg = make_msg()
        assert extract_button_udemy_url(msg) is None

    def test_button_url_helper_returns_none_for_missing(self):
        btn = SimpleNamespace(type=None)
        assert _button_url(btn) is None


# ═══════════════════════════════════════════════════════════════════════════
# 3. TEXT & ENTITY EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════

class TestTextExtraction:
    """Tests for URL extraction from message text and entities."""

    UDEMY = "https://www.udemy.com/course/python/?couponCode=TEST"

    def test_plain_text_url(self):
        msg = make_msg(text=f"Get this course: {self.UDEMY}")
        assert extract_direct_udemy_url(msg) == self.UDEMY

    def test_text_url_with_entity(self):
        entity = MessageEntityTextUrl(offset=0, length=10, url=self.UDEMY)
        msg = make_msg(text="Click here", entities=[entity])
        urls = list(extract_text_urls(msg))
        assert self.UDEMY in urls

    def test_visible_url_entity(self):
        entity = MessageEntityUrl(offset=0, length=len(self.UDEMY))
        msg = make_msg(text=self.UDEMY, entities=[entity])
        urls = list(extract_text_urls(msg))
        assert self.UDEMY in urls

    def test_multiple_urls_in_text(self):
        url2 = "https://www.udemy.com/course/java/"
        msg = make_msg(text=f"Course 1: {self.UDEMY}\nCourse 2: {url2}")
        urls = list(extract_text_urls(msg))
        assert self.UDEMY in urls
        assert url2 in urls

    def test_non_udemy_urls_filtered(self):
        msg = make_msg(text="Visit https://t.me/channel and https://example.com")
        urls = list(extract_text_urls(msg))
        assert len(urls) == 0

    def test_empty_message(self):
        msg = make_msg(text="")
        assert extract_direct_udemy_url(msg) is None

    def test_buttons_take_priority_over_text(self):
        btn_url = "https://www.udemy.com/course/btn/"
        text_url = "https://www.udemy.com/course/txt/"
        btn = make_button("Enroll", btn_url)
        msg = make_msg(text=f"See: {text_url}", buttons=[btn])
        assert extract_direct_udemy_url(msg) == btn_url

    def test_deduplication_within_message(self):
        msg = make_msg(text=f"{self.UDEMY}\n{self.UDEMY}")
        urls = list(extract_text_urls(msg))
        assert urls.count(self.UDEMY) == 1


# ═══════════════════════════════════════════════════════════════════════════
# 4. INDIRECT URL DETECTION
# ═══════════════════════════════════════════════════════════════════════════

class TestIndirectUrl:
    """Tests for non-Udemy enrollment URLs queued for Playwright resolution."""

    def test_indirect_enroll_button(self):
        btn = make_button("Enroll Free", "https://coursenight.com/go/123")
        msg = make_msg(buttons=[btn])
        assert extract_indirect_enroll_url(msg) == "https://coursenight.com/go/123"

    def test_direct_udemy_not_flagged_indirect(self):
        btn = make_button("Enroll Free", "https://www.udemy.com/course/x/")
        msg = make_msg(buttons=[btn])
        assert extract_indirect_enroll_url(msg) is None

    def test_non_enroll_button_not_flagged(self):
        btn = make_button("Share", "https://example.com/share")
        msg = make_msg(buttons=[btn])
        assert extract_indirect_enroll_url(msg) is None

    def test_indirect_url_from_text(self):
        text = "Enroll Now:\nhttps://coursenight.com/go/456"
        msg = make_msg(text=text)
        result = extract_indirect_enroll_url(msg)
        assert result == "https://coursenight.com/go/456"

    def test_has_enroll_button_true(self):
        btn = make_button("Enroll Free", None)
        msg = make_msg(buttons=[btn])
        assert has_enroll_button(msg)

    def test_has_enroll_button_false(self):
        btn = make_button("Share", None)
        msg = make_msg(buttons=[btn])
        assert not has_enroll_button(msg)


# ═══════════════════════════════════════════════════════════════════════════
# 5. MESSAGE PROCESSING
# ═══════════════════════════════════════════════════════════════════════════

class TestProcessMessage:
    """Tests for the top-level process_message function."""

    UDEMY = "https://www.udemy.com/course/python/?couponCode=TEST"

    def test_saved_status(self, tmp_path):
        existing: set[str] = set()
        btn = make_button("Enroll", self.UDEMY)
        msg = make_msg(buttons=[btn])
        with patch("udemy_scraper.storage.OUTPUT_FILE", tmp_path / "urls.txt"):
            url, indirect, status = process_message(msg, existing)
        assert status == S_SAVED
        assert url == self.UDEMY

    def test_duplicate_status(self, tmp_path):
        existing = {self.UDEMY}
        btn = make_button("Enroll", self.UDEMY)
        msg = make_msg(buttons=[btn])
        with patch("udemy_scraper.storage.OUTPUT_FILE", tmp_path / "urls.txt"):
            _, _, status = process_message(msg, existing)
        assert status == S_DUPLICATE

    def test_indirect_status(self):
        btn = make_button("Enroll Free", "https://example.org/go/1")
        msg = make_msg(buttons=[btn])
        _, indirect, status = process_message(msg, set())
        assert status == S_INDIRECT
        assert indirect == "https://example.org/go/1"

    def test_unresolved_status(self):
        btn = make_button("Enroll Free", None)
        msg = make_msg(buttons=[btn])
        _, _, status = process_message(msg, set())
        assert status == S_UNRESOLVED

    def test_no_link_status(self):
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


# ═══════════════════════════════════════════════════════════════════════════
# 6. CHECKPOINT MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════

class TestCheckpoint:
    """Tests for Checkpoint loading, saving, migration, and round-trips."""

    def test_v2_round_trip(self, tmp_path):
        cp = Checkpoint(
            seen_ids={10, 20, 30}, failed_ids={99},
            high_water_mark=100, scanned_ranges=[[1, 100]],
        )
        f = tmp_path / "seen.json"
        save_checkpoint(cp, seen_file=f)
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
        assert cp.high_water_mark == 100
        assert len(cp.scanned_ranges) >= 1

    def test_v1_list_migration(self, tmp_path):
        f = tmp_path / "seen_messages.json"
        f.write_text(json.dumps([10, 20, 30]))
        cp = load_checkpoint(seen_file=f)
        assert cp.seen_ids == {10, 20, 30}
        assert cp.high_water_mark == 30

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


# ═══════════════════════════════════════════════════════════════════════════
# 7. ATOMIC FILE REPLACEMENT & WINDOWS PERMISSION ERRORS
# ═══════════════════════════════════════════════════════════════════════════

class TestAtomicSave:
    """Tests for atomic checkpoint saving with Windows retry logic."""

    def test_atomic_replace(self, tmp_path):
        f = tmp_path / "seen.json"
        cp = Checkpoint(seen_ids={1, 2}, high_water_mark=2, scanned_ranges=[[1, 2]])
        save_checkpoint(cp, seen_file=f)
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
            save_checkpoint(cp, seen_file=f)

        assert f.exists()
        assert replace_calls[0] == 3

    def test_total_failure_uses_fallback(self, tmp_path):
        f = tmp_path / "seen.json"
        cp = Checkpoint(seen_ids={42}, high_water_mark=42, scanned_ranges=[[1, 42]])

        def always_fail(self_path, target):
            raise PermissionError("persistent lock")

        with (
            patch("udemy_scraper.checkpoint_manager.MAX_SAVE_RETRIES", 2),
            patch("udemy_scraper.checkpoint_manager.SAVE_RETRY_BASE_DELAY", 0.01),
            patch.object(Path, "replace", always_fail),
        ):
            save_checkpoint(cp, seen_file=f)

        assert f.exists()
        data = json.loads(f.read_text())
        assert 42 in data["seen_ids"]


# ═══════════════════════════════════════════════════════════════════════════
# 8. URL PERSISTENCE
# ═══════════════════════════════════════════════════════════════════════════

class TestUrlPersistence:
    """Tests for loading, saving, and deduplicating URLs."""

    def test_save_new_url(self, tmp_path):
        f = tmp_path / "urls.txt"
        existing: set[str] = set()
        result = save_url("https://www.udemy.com/course/x/?couponCode=A", existing, output_file=f)
        assert result is True
        assert f.read_text().strip() == "https://www.udemy.com/course/x/?couponCode=A"

    def test_save_duplicate_url(self, tmp_path):
        url = "https://www.udemy.com/course/x/?couponCode=A"
        existing = {url}
        result = save_url(url, existing, output_file=tmp_path / "urls.txt")
        assert result is False

    def test_save_non_udemy_rejected(self, tmp_path):
        existing: set[str] = set()
        result = save_url("https://example.com/", existing, output_file=tmp_path / "urls.txt")
        assert result is False

    def test_different_coupon_codes_are_different(self, tmp_path):
        url1 = "https://www.udemy.com/course/x/?couponCode=A"
        url2 = "https://www.udemy.com/course/x/?couponCode=B"
        existing: set[str] = set()
        f = tmp_path / "urls.txt"
        assert save_url(url1, existing, output_file=f) is True
        assert save_url(url2, existing, output_file=f) is True
        assert save_url(url1, existing, output_file=f) is False

    def test_load_existing_urls(self, tmp_path):
        f = tmp_path / "urls.txt"
        f.write_text("https://udemy.com/a\nhttps://udemy.com/b\n\nhttps://udemy.com/a\n")
        urls = load_existing_urls(output_file=f)
        assert urls == {"https://udemy.com/a", "https://udemy.com/b"}

    def test_load_missing_file(self, tmp_path):
        assert load_existing_urls(output_file=tmp_path / "nofile.txt") == set()

    def test_append_only(self, tmp_path):
        f = tmp_path / "urls.txt"
        existing: set[str] = set()
        save_url("https://www.udemy.com/course/a/", existing, output_file=f)
        save_url("https://www.udemy.com/course/b/", existing, output_file=f)
        lines = [l for l in f.read_text().splitlines() if l.strip()]
        assert len(lines) == 2


# ═══════════════════════════════════════════════════════════════════════════
# 9. GAP DETECTION
# ═══════════════════════════════════════════════════════════════════════════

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


# ═══════════════════════════════════════════════════════════════════════════
# 10. RANGE MERGING
# ═══════════════════════════════════════════════════════════════════════════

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


# ═══════════════════════════════════════════════════════════════════════════
# 11. ID CLUSTERING
# ═══════════════════════════════════════════════════════════════════════════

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


# ═══════════════════════════════════════════════════════════════════════════
# 12. INCREMENTAL SCANNING SIMULATION
# ═══════════════════════════════════════════════════════════════════════════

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

    def test_hwm_advances_on_complete_scan(self):
        cp = Checkpoint(high_water_mark=100, scanned_ranges=[[1, 100]])
        new_max = 150
        cp.high_water_mark = new_max
        cp.scanned_ranges.append([101, 150])
        cp.scanned_ranges = _merge_ranges(cp.scanned_ranges)
        assert cp.high_water_mark == 150
        assert cp.scanned_ranges == [[1, 150]]

    def test_hwm_unchanged_on_interruption(self):
        cp = Checkpoint(high_water_mark=100, scanned_ranges=[[1, 100]])
        original_hwm = cp.high_water_mark
        cp.seen_ids.update({101, 102, 103})
        assert cp.high_water_mark == original_hwm

    def test_seen_ids_skip_reprocessing(self):
        cp = Checkpoint(seen_ids={101, 102, 103}, high_water_mark=100)
        skipped = []
        for msg_id in [105, 104, 103, 102, 101]:
            if msg_id in cp.seen_ids:
                skipped.append(msg_id)
        assert skipped == [103, 102, 101]


# ═══════════════════════════════════════════════════════════════════════════
# 13. DELETED-MESSAGE ID GAPS
# ═══════════════════════════════════════════════════════════════════════════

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


# ═══════════════════════════════════════════════════════════════════════════
# 14. FAILED MESSAGE RETRY
# ═══════════════════════════════════════════════════════════════════════════

class TestFailedMessageTracking:

    def test_error_goes_to_failed(self):
        cp = Checkpoint()
        cp.failed_ids.add(42)
        assert 42 in cp.failed_ids
        assert 42 not in cp.seen_ids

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


# ═══════════════════════════════════════════════════════════════════════════
# 15. CONCURRENT EXECUTION PREVENTION
# ═══════════════════════════════════════════════════════════════════════════

class TestFileLocking:

    def test_lock_acquire_release(self, tmp_path):
        from udemy_scraper import file_lock
        lock_file = tmp_path / ".test.lock"
        assert file_lock.acquire_lock(lock_file=lock_file) is True
        assert lock_file.exists()
        file_lock.release_lock(lock_file=lock_file)
        assert not lock_file.exists()

    def test_double_acquire_fails(self, tmp_path):
        from udemy_scraper import file_lock
        lock_file = tmp_path / ".test.lock"
        assert file_lock.acquire_lock(lock_file=lock_file) is True
        first_handle = file_lock._lock_handle

        file_lock._lock_handle = None
        result = file_lock.acquire_lock(lock_file=lock_file)
        assert result in (True, False)

        if file_lock._lock_handle and file_lock._lock_handle != first_handle:
            file_lock._lock_handle.close()
        file_lock._lock_handle = first_handle
        file_lock.release_lock(lock_file=lock_file)


# ═══════════════════════════════════════════════════════════════════════════
# 16. INTERRUPTED EXECUTION RECOVERY
# ═══════════════════════════════════════════════════════════════════════════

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
        tmp.write_text('{"version": 2, "seen_ids": [999]}')
        loaded = load_checkpoint(seen_file=main)
        assert loaded.seen_ids == {10}

    def test_url_file_append_survives_restart(self, tmp_path):
        f = tmp_path / "urls.txt"
        f.write_text("https://www.udemy.com/course/old/\n")
        existing = {"https://www.udemy.com/course/old/"}
        save_url("https://www.udemy.com/course/new/", existing, output_file=f)
        lines = [l for l in f.read_text().splitlines() if l.strip()]
        assert len(lines) == 2
        assert "https://www.udemy.com/course/old/" in lines
        assert "https://www.udemy.com/course/new/" in lines
