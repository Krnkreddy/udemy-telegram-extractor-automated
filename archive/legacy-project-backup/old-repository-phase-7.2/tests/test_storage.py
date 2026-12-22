"""
tests/test_storage.py — Tests for URL file persistence, two-file storage, and deduplication
==========================================================================================
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch
import pytest

from udemy_scraper.storage import clear_latest_run_urls, load_existing_urls, save_url


class TestUrlPersistence:
    """Tests for loading, saving, and deduplicating URLs in the two-file storage system."""

    def test_save_new_url(self, tmp_path):
        f = tmp_path / "urls.txt"
        latest = tmp_path / "latest.txt"
        existing: set[str] = set()
        result = save_url(
            "https://www.udemy.com/course/x/?couponCode=A",
            existing,
            output_file=f,
            latest_output_file=latest,
        )
        assert result is True
        assert f.read_text(encoding="utf-8").strip() == "https://www.udemy.com/course/x/?couponCode=A"
        assert latest.read_text(encoding="utf-8").strip() == "https://www.udemy.com/course/x/?couponCode=A"
        assert "https://www.udemy.com/course/x/?couponCode=A" in existing

    def test_save_duplicate_url(self, tmp_path):
        url = "https://www.udemy.com/course/x/?couponCode=A"
        existing = {url}
        perm = tmp_path / "urls.txt"
        latest = tmp_path / "latest.txt"
        perm.write_text(url + "\n", encoding="utf-8")

        result = save_url(url, existing, output_file=perm, latest_output_file=latest)
        assert result is False
        # Latest file should not even be created or modified
        assert not latest.exists()
        # Permanent file remains untouched
        assert perm.read_text(encoding="utf-8").strip() == url

    def test_save_non_udemy_rejected(self, tmp_path):
        existing: set[str] = set()
        perm = tmp_path / "urls.txt"
        latest = tmp_path / "latest.txt"
        result = save_url("https://example.com/", existing, output_file=perm, latest_output_file=latest)
        assert result is False
        assert not perm.exists()
        assert not latest.exists()
        assert len(existing) == 0

    def test_different_coupon_codes_are_different(self, tmp_path):
        url1 = "https://www.udemy.com/course/x/?couponCode=A"
        url2 = "https://www.udemy.com/course/x/?couponCode=B"
        existing: set[str] = set()
        perm = tmp_path / "urls.txt"
        latest = tmp_path / "latest.txt"

        assert save_url(url1, existing, output_file=perm, latest_output_file=latest) is True
        assert save_url(url2, existing, output_file=perm, latest_output_file=latest) is True
        assert save_url(url1, existing, output_file=perm, latest_output_file=latest) is False

        perm_lines = [l.strip() for l in perm.read_text(encoding="utf-8").splitlines() if l.strip()]
        latest_lines = [l.strip() for l in latest.read_text(encoding="utf-8").splitlines() if l.strip()]
        assert perm_lines == [url1, url2]
        assert latest_lines == [url1, url2]

    def test_load_existing_urls(self, tmp_path):
        f = tmp_path / "urls.txt"
        f.write_text("https://udemy.com/a\nhttps://udemy.com/b\n\nhttps://udemy.com/a\n", encoding="utf-8")
        urls = load_existing_urls(output_file=f)
        assert urls == {"https://udemy.com/a", "https://udemy.com/b"}

    def test_load_missing_file(self, tmp_path):
        assert load_existing_urls(output_file=tmp_path / "nofile.txt") == set()

    def test_append_only(self, tmp_path):
        perm = tmp_path / "urls.txt"
        latest = tmp_path / "latest.txt"
        existing: set[str] = set()
        save_url("https://www.udemy.com/course/a/", existing, output_file=perm, latest_output_file=latest)
        save_url("https://www.udemy.com/course/b/", existing, output_file=perm, latest_output_file=latest)
        lines = [l for l in perm.read_text(encoding="utf-8").splitlines() if l.strip()]
        assert len(lines) == 2

    def test_write_failure_raises_oserror(self, tmp_path):
        """When appending to permanent file fails with OSError, save_url must propagate OSError."""
        existing = set()
        perm = tmp_path / "urls.txt"
        latest = tmp_path / "latest.txt"
        with patch.object(Path, "open", side_effect=OSError("Disk full")):
            with pytest.raises(OSError):
                save_url(
                    "https://www.udemy.com/course/test/",
                    existing,
                    output_file=perm,
                    latest_output_file=latest,
                )
        # URL must NOT be added to in-memory existing set
        assert len(existing) == 0


class TestTwoFileStorageSystem:
    """Detailed scenario testing for the permanent archive vs. latest-run file."""

    def test_existing_permanent_urls_preserved_when_new_url_saved(self, tmp_path):
        """Pre-existing URLs in the permanent archive are never deleted or modified."""
        perm = tmp_path / "udemy_links.txt"
        latest = tmp_path / "latest_run_links.txt"

        original_urls = [
            "https://www.udemy.com/course/historical-1/",
            "https://www.udemy.com/course/historical-2/?couponCode=OLD",
            "https://www.udemy.com/course/historical-3/",
        ]
        perm.write_text("\n".join(original_urls) + "\n", encoding="utf-8")
        existing = load_existing_urls(output_file=perm)
        assert len(existing) == 3

        # Save a new URL
        new_url = "https://www.udemy.com/course/new-course/?couponCode=FREE"
        saved = save_url(new_url, existing, output_file=perm, latest_output_file=latest)
        assert saved is True

        # Permanent file contains all original URLs + new URL
        perm_lines = [l.strip() for l in perm.read_text(encoding="utf-8").splitlines() if l.strip()]
        assert perm_lines == original_urls + [new_url]

        # Latest-run file contains ONLY the new URL
        latest_lines = [l.strip() for l in latest.read_text(encoding="utf-8").splitlines() if l.strip()]
        assert latest_lines == [new_url]

    def test_existing_urls_not_written_to_latest_run_file(self, tmp_path):
        """URLs that already existed before this execution are rejected and never written to latest."""
        perm = tmp_path / "udemy_links.txt"
        latest = tmp_path / "latest_run_links.txt"

        pre_existing_url = "https://www.udemy.com/course/pre-existing/?couponCode=CLAIMED"
        perm.write_text(pre_existing_url + "\n", encoding="utf-8")
        existing = load_existing_urls(output_file=perm)

        # Clear latest-run file as cli would do at startup
        clear_latest_run_urls(latest_file=latest)
        assert latest.stat().st_size == 0

        # Attempt to save pre-existing URL
        result = save_url(pre_existing_url, existing, output_file=perm, latest_output_file=latest)
        assert result is False

        # Latest file must remain completely empty
        assert latest.stat().st_size == 0
        assert latest.read_text(encoding="utf-8") == ""

    def test_same_execution_duplicates_saved_only_once(self, tmp_path):
        """Duplicate URLs discovered multiple times in the SAME run are written only once to both files."""
        perm = tmp_path / "udemy_links.txt"
        latest = tmp_path / "latest_run_links.txt"
        existing = set()

        clear_latest_run_urls(latest_file=latest)

        new_url = "https://www.udemy.com/course/popular-course/?couponCode=OCT2026"
        # First encounter
        assert save_url(new_url, existing, output_file=perm, latest_output_file=latest) is True
        # Second encounter (same run)
        assert save_url(new_url, existing, output_file=perm, latest_output_file=latest) is False
        # Third encounter (same run)
        assert save_url(new_url, existing, output_file=perm, latest_output_file=latest) is False

        perm_lines = [l.strip() for l in perm.read_text(encoding="utf-8").splitlines() if l.strip()]
        latest_lines = [l.strip() for l in latest.read_text(encoding="utf-8").splitlines() if l.strip()]
        assert perm_lines == [new_url]
        assert latest_lines == [new_url]

    def test_clear_latest_run_urls_truncates_existing_file(self, tmp_path):
        """clear_latest_run_urls truncates the latest-run file to 0 bytes."""
        latest = tmp_path / "latest_run_links.txt"
        latest.write_text("https://udemy.com/course/old-run-link/\n" * 10, encoding="utf-8")
        assert latest.stat().st_size > 0

        res_path = clear_latest_run_urls(latest_file=latest)
        assert res_path == latest
        assert latest.exists()
        assert latest.stat().st_size == 0
        assert latest.read_text(encoding="utf-8") == ""

    def test_clear_latest_run_urls_creates_file_if_missing(self, tmp_path):
        """clear_latest_run_urls creates the file and parent directory if not present."""
        latest = tmp_path / "nested" / "urls" / "latest_run_links.txt"
        assert not latest.exists()

        clear_latest_run_urls(latest_file=latest)
        assert latest.exists()
        assert latest.stat().st_size == 0

    def test_consecutive_runs_replace_latest_run_contents(self, tmp_path):
        """Run 1 writes URLs; Run 2 clears latest-run and writes only its own URLs."""
        perm = tmp_path / "udemy_links.txt"
        latest = tmp_path / "latest_run_links.txt"
        existing = set()

        # === EXECUTION 1 ===
        clear_latest_run_urls(latest_file=latest)
        run1_url = "https://www.udemy.com/course/run1-course/?couponCode=FREE"
        save_url(run1_url, existing, output_file=perm, latest_output_file=latest)

        assert perm.read_text(encoding="utf-8").strip() == run1_url
        assert latest.read_text(encoding="utf-8").strip() == run1_url

        # === EXECUTION 2 ===
        # Starts with clear_latest_run_urls()
        clear_latest_run_urls(latest_file=latest)
        assert latest.stat().st_size == 0

        run2_url = "https://www.udemy.com/course/run2-course/?couponCode=FREE"
        save_url(run2_url, existing, output_file=perm, latest_output_file=latest)

        # Permanent archive has both run1 and run2
        perm_lines = [l.strip() for l in perm.read_text(encoding="utf-8").splitlines() if l.strip()]
        assert perm_lines == [run1_url, run2_url]

        # Latest file has ONLY run2
        latest_lines = [l.strip() for l in latest.read_text(encoding="utf-8").splitlines() if l.strip()]
        assert latest_lines == [run2_url]

        # === EXECUTION 3 (Zero new URLs found) ===
        clear_latest_run_urls(latest_file=latest)
        # No save_url calls
        assert latest.stat().st_size == 0
        assert latest.read_text(encoding="utf-8") == ""
        # Permanent archive retains both
        assert len([l for l in perm.read_text(encoding="utf-8").splitlines() if l.strip()]) == 2

    def test_write_failure_on_latest_file_preserves_memory_state(self, tmp_path):
        """If writing to latest_run_links.txt fails, the error propagates and in-memory set is NOT updated."""
        from unittest.mock import MagicMock

        perm = tmp_path / "udemy_links.txt"
        latest = MagicMock(spec=Path)
        latest.parent = MagicMock()
        latest.open.side_effect = OSError("Permission denied on latest_run_links.txt")
        existing = set()

        with pytest.raises(OSError, match="Permission denied"):
            save_url(
                "https://www.udemy.com/course/fail-test/",
                existing,
                output_file=perm,
                latest_output_file=latest,
            )

        # Permanent archive received the write (source of truth)
        assert "https://www.udemy.com/course/fail-test/" in perm.read_text(encoding="utf-8")
        # In-memory existing set was NOT updated due to latest failure
        assert "https://www.udemy.com/course/fail-test/" not in existing

    def test_default_derived_latest_path_when_output_file_passed(self, tmp_path):
        """When output_file is explicitly provided without latest_output_file, latest defaults to its sibling."""
        perm = tmp_path / "custom_dir" / "my_urls.txt"
        existing = set()
        url = "https://www.udemy.com/course/sibling-test/?couponCode=FREE"

        save_url(url, existing, output_file=perm)
        expected_latest = tmp_path / "custom_dir" / "latest_run_links.txt"
        assert perm.read_text(encoding="utf-8").strip() == url
        assert expected_latest.read_text(encoding="utf-8").strip() == url
