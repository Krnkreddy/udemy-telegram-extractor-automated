"""
tests/test_link_manager/test_validation_and_normalization.py
============================================================

Tests URL validation, course slug extraction, coupon code preservation,
and canonical normalization rules.
"""

from __future__ import annotations

import pytest

from udemy_link_manager.services.link_normalizer import (
    canonicalize_url,
    extract_coupon_code,
    extract_course_slug,
)
from udemy_link_manager.services.link_validator import (
    is_valid_udemy_url,
    validate_udemy_url,
)


class TestLinkValidation:
    """Tests for link validation service."""

    def test_valid_udemy_urls_accepted(self):
        valid_urls = [
            "https://www.udemy.com/course/python-masterclass/",
            "https://udemy.com/course/web-development-bootcamp/?couponCode=FREE100",
            "http://www.udemy.com/course/machine-learning-specialization/",
            "https://www.udemy.com/course/draft-course-slug",
        ]
        for url in valid_urls:
            assert is_valid_udemy_url(url) is True
            valid, reason = validate_udemy_url(url)
            assert valid is True
            assert reason == ""

    def test_non_udemy_domains_rejected(self):
        invalid_urls = [
            "https://google.com/search?q=udemy",
            "https://t.me/udemyzap",
            "https://coursera.org/learn/python",
            "https://github.com/Krnkreddy",
        ]
        for url in invalid_urls:
            assert is_valid_udemy_url(url) is False
            valid, reason = validate_udemy_url(url)
            assert valid is False
            assert "Non-Udemy domain" in reason

    def test_lookalike_domains_rejected(self):
        lookalikes = [
            "https://fakeudemy.com/course/python/",
            "https://notudemy.com/course/free/",
            "https://udemy.com.evil.com/course/python/",
            "https://evil.com/?redirect=udemy.com",
        ]
        for url in lookalikes:
            assert is_valid_udemy_url(url) is False
            valid, reason = validate_udemy_url(url)
            assert valid is False

    def test_unsupported_schemes_rejected(self):
        unsupported = [
            "ftp://www.udemy.com/course/python/",
            "file:///C:/path/udemy.com/course/",
            "javascript:alert('udemy.com')",
            "data:text/html,udemy.com",
        ]
        for url in unsupported:
            assert is_valid_udemy_url(url) is False
            valid, reason = validate_udemy_url(url)
            assert valid is False
            assert "Unsupported scheme" in reason

    def test_empty_and_malformed_urls_rejected(self):
        malformed = ["", "   ", "not_a_url", "http://", None]
        for url in malformed:
            assert is_valid_udemy_url(url) is False
            valid, reason = validate_udemy_url(url)
            assert valid is False


class TestLinkNormalization:
    """Tests for canonical normalization and parameter handling."""

    def test_canonicalize_url_standardizes_host_and_path(self):
        url1 = "http://udemy.com/course/python-masterclass"
        url2 = "https://www.udemy.com/course/python-masterclass/"
        url3 = "https://www.udemy.com//course///python-masterclass//"

        canon1 = canonicalize_url(url1)
        canon2 = canonicalize_url(url2)
        canon3 = canonicalize_url(url3)

        assert canon1 == "https://www.udemy.com/course/python-masterclass/"
        assert canon1 == canon2 == canon3

    def test_canonicalize_url_preserves_coupon_code_value(self):
        url = "https://www.udemy.com/course/python/?couponCode=NOV_FREE_2026"
        canon = canonicalize_url(url)
        assert "couponCode=NOV_FREE_2026" in canon
        assert extract_coupon_code(url) == "NOV_FREE_2026"

    def test_canonicalize_url_preserves_case_insensitive_coupon_key(self):
        # Case variation in query key should standardize to couponCode
        url = "https://www.udemy.com/course/python/?couponcode=SAVE100"
        canon = canonicalize_url(url)
        assert "couponCode=SAVE100" in canon

    def test_canonicalize_url_strips_tracking_parameters(self):
        url = (
            "https://www.udemy.com/course/python/?"
            "utm_source=telegram&utm_medium=channel&couponCode=BLACKFRIDAY&ref=telegram_zap"
        )
        canon = canonicalize_url(url)
        assert "utm_source" not in canon
        assert "utm_medium" not in canon
        assert "ref=" not in canon
        assert "couponCode=BLACKFRIDAY" in canon

    def test_extract_course_slug(self):
        assert extract_course_slug("https://www.udemy.com/course/python-for-beginners/?couponCode=FREE") == "python-for-beginners"
        assert extract_course_slug("https://www.udemy.com/course/deep-learning-ai/") == "deep-learning-ai"
        assert extract_course_slug("https://www.udemy.com/course/react-2026") == "react-2026"
        assert extract_course_slug("") == ""
