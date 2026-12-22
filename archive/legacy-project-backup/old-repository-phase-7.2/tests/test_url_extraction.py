"""
tests/test_url_extraction.py — Tests for URL extraction, cleaning, and classification
====================================================================================
"""

from __future__ import annotations

from types import SimpleNamespace
from telethon.tl.types import MessageEntityTextUrl, MessageEntityUrl

from udemy_scraper.url_extractor import (
    _button_url,
    extract_button_udemy_url,
    extract_direct_udemy_url,
    extract_indirect_enroll_url,
    extract_text_urls,
    has_enroll_button,
)
from udemy_scraper.url_utils import clean_url, is_http_url, is_udemy_url, label_is_enroll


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


class TestButtonExtraction:
    """Tests for inline-keyboard button URL extraction."""

    UDEMY = "https://www.udemy.com/course/python/?couponCode=TEST"

    def test_button_type_url(self, make_msg, make_button):
        btn = make_button("Enroll Free", self.UDEMY)
        msg = make_msg(buttons=[btn])
        assert extract_button_udemy_url(msg) == self.UDEMY

    def test_button_url_legacy(self, make_msg, make_button):
        btn = make_button("Enroll Free", self.UDEMY, use_type=False)
        msg = make_msg(buttons=[btn])
        assert extract_button_udemy_url(msg) == self.UDEMY

    def test_non_udemy_button_rejected(self, make_msg, make_button):
        btn = make_button("Join channel", "https://t.me/udemyzap")
        msg = make_msg(buttons=[btn])
        assert extract_button_udemy_url(msg) is None

    def test_enroll_button_prioritised(self, make_msg, make_button):
        other = "https://www.udemy.com/course/other/"
        btn_other = make_button("View", other)
        btn_enroll = make_button("Enroll Free", self.UDEMY)
        msg = make_msg(buttons=[btn_other, btn_enroll])
        assert extract_button_udemy_url(msg) == self.UDEMY

    def test_button_no_url(self, make_msg, make_button):
        btn = make_button("Enroll Free", None)
        msg = make_msg(buttons=[btn])
        assert extract_button_udemy_url(msg) is None

    def test_no_markup(self, make_msg):
        msg = make_msg()
        assert extract_button_udemy_url(msg) is None

    def test_button_url_helper_returns_none_for_missing(self):
        btn = SimpleNamespace(type=None)
        assert _button_url(btn) is None


class TestTextExtraction:
    """Tests for URL extraction from message text and entities."""

    UDEMY = "https://www.udemy.com/course/python/?couponCode=TEST"

    def test_plain_text_url(self, make_msg):
        msg = make_msg(text=f"Get this course: {self.UDEMY}")
        assert extract_direct_udemy_url(msg) == self.UDEMY

    def test_text_url_with_entity(self, make_msg):
        entity = MessageEntityTextUrl(offset=0, length=10, url=self.UDEMY)
        msg = make_msg(text="Click here", entities=[entity])
        urls = list(extract_text_urls(msg))
        assert self.UDEMY in urls

    def test_visible_url_entity(self, make_msg):
        entity = MessageEntityUrl(offset=0, length=len(self.UDEMY))
        msg = make_msg(text=self.UDEMY, entities=[entity])
        urls = list(extract_text_urls(msg))
        assert self.UDEMY in urls

    def test_multiple_urls_in_text(self, make_msg):
        url2 = "https://www.udemy.com/course/java/"
        msg = make_msg(text=f"Course 1: {self.UDEMY}\nCourse 2: {url2}")
        urls = list(extract_text_urls(msg))
        assert self.UDEMY in urls
        assert url2 in urls

    def test_non_udemy_urls_filtered(self, make_msg):
        msg = make_msg(text="Visit https://t.me/channel and https://example.com")
        urls = list(extract_text_urls(msg))
        assert len(urls) == 0

    def test_empty_message(self, make_msg):
        msg = make_msg(text="")
        assert extract_direct_udemy_url(msg) is None

    def test_buttons_take_priority_over_text(self, make_msg, make_button):
        btn_url = "https://www.udemy.com/course/btn/"
        text_url = "https://www.udemy.com/course/txt/"
        btn = make_button("Enroll", btn_url)
        msg = make_msg(text=f"See: {text_url}", buttons=[btn])
        assert extract_direct_udemy_url(msg) == btn_url

    def test_deduplication_within_message(self, make_msg):
        msg = make_msg(text=f"{self.UDEMY}\n{self.UDEMY}")
        urls = list(extract_text_urls(msg))
        assert urls.count(self.UDEMY) == 1


class TestIndirectUrl:
    """Tests for non-Udemy enrollment URLs queued for Playwright resolution."""

    def test_indirect_enroll_button(self, make_msg, make_button):
        btn = make_button("Enroll Free", "https://coursenight.com/go/123")
        msg = make_msg(buttons=[btn])
        assert extract_indirect_enroll_url(msg) == "https://coursenight.com/go/123"

    def test_direct_udemy_not_flagged_indirect(self, make_msg, make_button):
        btn = make_button("Enroll Free", "https://www.udemy.com/course/x/")
        msg = make_msg(buttons=[btn])
        assert extract_indirect_enroll_url(msg) is None

    def test_non_enroll_button_not_flagged(self, make_msg, make_button):
        btn = make_button("Share", "https://example.com/share")
        msg = make_msg(buttons=[btn])
        assert extract_indirect_enroll_url(msg) is None

    def test_indirect_url_from_text(self, make_msg):
        text = "Enroll Now:\nhttps://coursenight.com/go/456"
        msg = make_msg(text=text)
        result = extract_indirect_enroll_url(msg)
        assert result == "https://coursenight.com/go/456"

    def test_has_enroll_button_true(self, make_msg, make_button):
        btn = make_button("Enroll Free", None)
        msg = make_msg(buttons=[btn])
        assert has_enroll_button(msg)

    def test_has_enroll_button_false(self, make_msg, make_button):
        btn = make_button("Share", None)
        msg = make_msg(buttons=[btn])
        assert not has_enroll_button(msg)
