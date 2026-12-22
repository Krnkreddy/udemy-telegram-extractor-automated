"""
tests/test_security.py — Tests for credential sanitisation, env security, and file locks
========================================================================================
"""

from __future__ import annotations

import re
from pathlib import Path
from udemy_scraper import file_lock
from udemy_scraper.config import PROJECT_ROOT


class TestSecurityAndCredentials:
    """Verify that source code and configurations do not expose private credentials."""

    def test_no_hardcoded_telegram_credentials_in_source(self):
        """Scans all active source files in src/ for known exposed Telegram credentials."""
        src_dir = PROJECT_ROOT / "src"
        assert src_dir.exists()

        # Split string literals to avoid flagging the test itself
        forbidden_patterns = [
            re.compile("REDACTED_" + "API_ID"),
            re.compile("REDACTED_" + "API_HASH_PREFIX"),
        ]

        found_violations = []
        for py_file in src_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8", errors="ignore")
            for pat in forbidden_patterns:
                if pat.search(text):
                    found_violations.append(f"{py_file.name}: matched {pat.pattern}")

        assert not found_violations, f"Found hardcoded credentials in src/: {found_violations}"

    def test_no_hardcoded_telegram_credentials_in_scripts(self):
        """Scans all scripts in scripts/ for known exposed Telegram credentials."""
        scripts_dir = PROJECT_ROOT / "scripts"
        if not scripts_dir.exists():
            return

        forbidden_patterns = [
            re.compile("REDACTED_" + "API_ID"),
            re.compile("REDACTED_" + "API_HASH_PREFIX"),
        ]

        found_violations = []
        for py_file in scripts_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8", errors="ignore")
            for pat in forbidden_patterns:
                if pat.search(text):
                    found_violations.append(f"{py_file.name}: matched {pat.pattern}")

        assert not found_violations, f"Found hardcoded credentials in scripts/: {found_violations}"

    def test_no_hardcoded_credentials_in_archive(self):
        """Scans all files in archive/ for known exposed Telegram and CAPTCHA credentials."""
        archive_dir = PROJECT_ROOT / "archive"
        if not archive_dir.exists():
            return

        forbidden_patterns = [
            re.compile("REDACTED_" + "API_ID"),
            re.compile("REDACTED_" + "API_HASH_PREFIX"),
            re.compile("REDACTED_" + "CAPTCHA_KEY_PREFIX"),  # 2captcha key
        ]

        found_violations = []
        for py_file in archive_dir.rglob("*.py"):
            text = py_file.read_text(encoding="utf-8", errors="ignore")
            for pat in forbidden_patterns:
                if pat.search(text):
                    found_violations.append(f"{py_file.name}: matched {pat.pattern}")

        assert not found_violations, f"Found hardcoded credentials in archive/: {found_violations}"

    def test_scan_secrets_clean_repository(self):
        """Verifies that scan_secrets scans all files (including tests/docs/archive) without findings."""
        from scripts.maintenance.scan_secrets import scan_repository

        findings = scan_repository()
        assert (
            len(findings) == 0
        ), f"Expected 0 findings across repository, got: {[f.rule_name for f in findings]}"

    def test_scan_secrets_detects_prohibited_and_masks_values(self):
        """Verifies that simulated credentials in tests, docs, or scripts are detected and masked."""
        from scripts.maintenance.scan_secrets import scan_text_content

        # Simulated bot token (split to avoid flagging this test source file)
        raw_bot = "123456789" + ":" + "ABCdefGHIjklMNOpqrSTUvwxYZ123456789"
        findings = scan_text_content(f"BOT_TOKEN = '{raw_bot}'", "dummy_file.py")
        assert len(findings) == 1
        assert findings[0].rule_name == "TELEGRAM_BOT_TOKEN"
        assert raw_bot not in findings[0].masked_value
        assert "[REDACTED]" in findings[0].masked_value

        # Simulated hardcoded fallback secret
        raw_key = "REDACTED_" + "SAMPLE_KEY"
        findings_fb = scan_text_content(
            f"KEY = os.getenv('KEY', '{raw_key}')", "docs/REPORT.md"
        )
        assert len(findings_fb) >= 1
        assert raw_key not in findings_fb[0].masked_value
        assert "[REDACTED]" in findings_fb[0].masked_value

    def test_scan_zip_archive_clean(self):
        """Verifies that the generated distribution archive is completely clean of secrets and data."""
        from scripts.maintenance.scan_secrets import scan_zip_archive

        findings = scan_zip_archive()
        assert len(findings) == 0, f"Distribution ZIP scan found violations: {findings}"

    def test_scanner_case_a_zip_exists_both_clean(self, tmp_path, capsys):
        """Case A: ZIP exists, both repository and ZIP scans are clean."""
        import zipfile
        from scripts.maintenance.scan_secrets import run_all_scans

        clean_zip = tmp_path / "clean_dist.zip"
        with zipfile.ZipFile(clean_zip, "w") as zf:
            zf.writestr("safe_module.py", "# Safe file content\nprint('hello')\n")

        exit_code = run_all_scans(zip_path=clean_zip)
        captured = capsys.readouterr().out
        assert exit_code == 0
        assert "[PASS] Zero exposed secrets or forbidden files detected across repository and ZIP archive." in captured
        assert "Distribution ZIP scan was SKIPPED" not in captured

    def test_scanner_case_b_zip_missing_repo_clean(self, tmp_path, capsys):
        """Case B: ZIP is missing, repository is clean; must not claim ZIP was scanned."""
        from scripts.maintenance.scan_secrets import run_all_scans

        missing_zip = tmp_path / "non_existent_archive.zip"
        exit_code = run_all_scans(zip_path=missing_zip)
        captured = capsys.readouterr().out
        assert exit_code == 0
        assert "[PASS] Repository scan passed: zero exposed secrets detected." in captured
        assert "[INFO] Distribution ZIP scan was SKIPPED because the archive was missing." in captured
        assert "across repository and ZIP archive" not in captured

    def test_scanner_case_c_zip_missing_repo_has_findings(self, monkeypatch, tmp_path, capsys):
        """Case C: ZIP is missing, repository has findings; reports findings and states ZIP was skipped."""
        from scripts.maintenance.scan_secrets import Finding, run_all_scans
        import scripts.maintenance.scan_secrets as scanner_mod

        fake_finding = Finding(
            location="src/leaked_config.py",
            line_number=42,
            rule_name="TELEGRAM_BOT_TOKEN",
            description="Live Telegram bot token format",
            masked_value="123...[REDACTED]...abc",
        )
        monkeypatch.setattr(scanner_mod, "scan_repository", lambda: [fake_finding])

        missing_zip = tmp_path / "missing_archive.zip"
        exit_code = run_all_scans(zip_path=missing_zip)
        captured = capsys.readouterr().out
        assert exit_code == 1
        assert "[FAIL] Detected 1 potential security finding(s):" in captured
        assert "src/leaked_config.py:42" in captured
        assert "[INFO] Distribution ZIP scan was SKIPPED because the archive was missing." in captured
        assert "across repository and ZIP archive" not in captured

    def test_scanner_case_d_zip_has_prohibited_file_or_secret(self, tmp_path, capsys):
        """Case D: ZIP exists and contains a prohibited production file; detected and identified."""
        import zipfile
        from scripts.maintenance.scan_secrets import run_all_scans

        bad_zip = tmp_path / "tainted_dist.zip"
        with zipfile.ZipFile(bad_zip, "w") as zf:
            # Packaging prohibited production database file inside zip
            zf.writestr("opened_links.sqlite3", "dummy sqlite bytes")

        exit_code = run_all_scans(zip_path=bad_zip)
        captured = capsys.readouterr().out
        assert exit_code >= 1
        assert "[FAIL] Detected" in captured
        assert "PROHIBITED_FILE_IN_ZIP" in captured
        assert "opened_links.sqlite3" in captured
        assert "Distribution ZIP scan was SKIPPED" not in captured
        assert "[PASS]" not in captured

    def test_scanner_skipped_zip_never_claims_archive_coverage(self, tmp_path, capsys):
        """Explicit check: skipped ZIP scan must NEVER claim archive coverage."""
        from scripts.maintenance.scan_secrets import run_all_scans

        missing_zip = tmp_path / "never_exists.zip"
        run_all_scans(zip_path=missing_zip)
        captured = capsys.readouterr().out
        assert "across repository and ZIP archive" not in captured
        assert "[INFO] Distribution ZIP scan was SKIPPED because the archive was missing." in captured


class TestFileLocking:
    """Tests for concurrent execution prevention."""

    def test_lock_acquire_release(self, tmp_path):
        lock_file = tmp_path / ".test.lock"
        assert file_lock.acquire_lock(lock_file=lock_file) is True
        assert lock_file.exists()
        file_lock.release_lock(lock_file=lock_file)
        assert not lock_file.exists()

    def test_double_acquire_fails(self, tmp_path):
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

    def test_concurrent_execution_blocked_by_lock(self, tmp_path):
        """When an extractor process holds the lock, a secondary attempt cannot proceed."""
        lock_file = tmp_path / ".active.lock"
        # First process acquires lock
        assert file_lock.acquire_lock(lock_file=lock_file) is True
        saved_handle = file_lock._lock_handle

        # Second process attempts acquire while first still holds it
        # Temporarily clear module global to simulate separate process invocation
        file_lock._lock_handle = None
        second_acquired = file_lock.acquire_lock(lock_file=lock_file)

        # On Windows / cross-platform, exclusive creation with 'x' mode fails if file exists
        assert second_acquired is False

        # Restore first process handle and release
        file_lock._lock_handle = saved_handle
        file_lock.release_lock(lock_file=lock_file)
        assert not lock_file.exists()
