"""
tests/test_link_manager/test_export_service.py
==============================================

Tests URL export to plain text (.txt) and CSV (.csv) formats.
"""

from __future__ import annotations

import csv
from pathlib import Path
import pytest

from udemy_link_manager.models import LinkItem, LinkStatus
from udemy_link_manager.services.export_service import ExportService


@pytest.fixture
def sample_items():
    return [
        LinkItem(
            index=1,
            original_url="https://www.udemy.com/course/python/?couponCode=FREE",
            canonical_url="https://www.udemy.com/course/python/?couponCode=FREE",
            course_slug="python",
            coupon_code="FREE",
            status=LinkStatus.OPENED,
            source="permanent",
            first_opened_at="2026-11-23T10:00:00",
            last_opened_at="2026-11-23T10:00:00",
        ),
        LinkItem(
            index=2,
            original_url="https://www.udemy.com/course/javascript/",
            canonical_url="https://www.udemy.com/course/javascript/",
            course_slug="javascript",
            coupon_code=None,
            status=LinkStatus.REMAINING,
            source="permanent",
        ),
    ]


class TestExportService:
    """Tests for ExportService."""

    def test_export_to_txt(self, tmp_path, sample_items):
        target = tmp_path / "export.txt"
        count = ExportService.export_to_txt(sample_items, target)

        assert count == 2
        assert target.exists()
        lines = target.read_text(encoding="utf-8").splitlines()
        assert lines == [
            "https://www.udemy.com/course/python/?couponCode=FREE",
            "https://www.udemy.com/course/javascript/",
        ]

    def test_export_to_csv(self, tmp_path, sample_items):
        target = tmp_path / "export.csv"
        count = ExportService.export_to_csv(sample_items, target)

        assert count == 2
        assert target.exists()

        with target.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)

        assert len(rows) == 2
        assert rows[0]["Course Name"] == "Python"
        assert rows[0]["URL"] == "https://www.udemy.com/course/python/?couponCode=FREE"
        assert rows[0]["Status"] == "opened"
        assert rows[0]["Coupon Code"] == "FREE"

        assert rows[1]["Course Name"] == "Javascript"
        assert rows[1]["Status"] == "remaining"
        assert rows[1]["Coupon Code"] == ""
