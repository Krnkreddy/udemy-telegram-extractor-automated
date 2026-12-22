"""
tests/test_backup.py — Tests for backup creation, companion backups, and restoration
=====================================================================================
"""

from __future__ import annotations

import json
from pathlib import Path

from udemy_scraper.backup_manager import (
    compute_file_sha256,
    create_checkpoint_backup,
    create_timestamped_backup,
    list_backups,
    restore_backup,
    verify_backup_integrity,
)


class TestBackupManager:
    """Tests for the backup manager functions."""

    def test_compute_sha256(self, tmp_path):
        f = tmp_path / "sample.txt"
        f.write_text("hello world", encoding="utf-8")
        sha = compute_file_sha256(f)
        assert sha is not None
        assert len(sha) == 64

    def test_compute_sha256_missing_file(self, tmp_path):
        assert compute_file_sha256(tmp_path / "nonexistent.txt") is None

    def test_create_checkpoint_backup(self, tmp_path):
        cp_file = tmp_path / "seen_messages.json"
        cp_file.write_text('{"seen_ids": [1, 2]}', encoding="utf-8")
        backup = create_checkpoint_backup(cp_file)
        assert backup is not None
        assert backup.exists()
        assert backup.name == "seen_messages_backup.json"
        assert backup.read_text(encoding="utf-8") == cp_file.read_text(encoding="utf-8")

    def test_create_timestamped_backup(self, tmp_path, monkeypatch):
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        seen = data_dir / "seen_messages.json"
        seen.write_text('{"version": 2, "seen_ids": [10, 20]}', encoding="utf-8")
        urls = data_dir / "udemy_links.txt"
        urls.write_text("https://udemy.com/course/test/\n", encoding="utf-8")

        monkeypatch.setattr("udemy_scraper.backup_manager.SEEN_FILE", seen)
        monkeypatch.setattr("udemy_scraper.backup_manager.OUTPUT_FILE", urls)

        backups_dir = tmp_path / "backups"
        backup_folder = create_timestamped_backup(label="unit_test", backups_dir=backups_dir)

        assert backup_folder.exists()
        assert (backup_folder / "manifest.json").exists()
        assert (backup_folder / "seen_messages.json").exists()
        assert (backup_folder / "udemy_links.txt").exists()

        assert verify_backup_integrity(backup_folder) is True

    def test_restore_backup(self, tmp_path):
        backup_folder = tmp_path / "backup_src"
        backup_folder.mkdir()
        (backup_folder / "seen_messages.json").write_text('{"restored": true}', encoding="utf-8")
        (backup_folder / "udemy_links.txt").write_text("https://udemy.com/restored/\n", encoding="utf-8")

        dest_seen = tmp_path / "dest" / "seen_messages.json"
        dest_urls = tmp_path / "dest" / "udemy_links.txt"

        success = restore_backup(
            backup_folder,
            dest_seen_file=dest_seen,
            dest_output_file=dest_urls,
        )
        assert success is True
        assert dest_seen.exists()
        assert "restored" in dest_seen.read_text(encoding="utf-8")
        assert dest_urls.exists()
        assert "restored" in dest_urls.read_text(encoding="utf-8")

    def test_list_backups(self, tmp_path):
        backups_dir = tmp_path / "backups"
        backups_dir.mkdir()
        b1 = backups_dir / "2026-01-01_100000_daily"
        b1.mkdir()
        (b1 / "manifest.json").write_text('{"label": "daily"}', encoding="utf-8")
        b2 = backups_dir / "2026-01-02_100000_manual"
        b2.mkdir()
        (b2 / "manifest.json").write_text('{"label": "manual"}', encoding="utf-8")

        results = list_backups(backups_dir=backups_dir)
        assert len(results) == 2
        labels = [r["label"] for r in results]
        assert "daily" in labels
        assert "manual" in labels

    def test_backup_created_before_checkpoint_modification(self, tmp_path, monkeypatch):
        """Pre-run backup must snapshot pristine data before any modifications occur."""
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        seen = data_dir / "seen_messages.json"
        seen.write_text('{"seen_ids": [1, 2, 3]}', encoding="utf-8")
        urls = data_dir / "udemy_links.txt"
        urls.write_text("https://udemy.com/initial/\n", encoding="utf-8")

        monkeypatch.setattr("udemy_scraper.backup_manager.SEEN_FILE", seen)
        monkeypatch.setattr("udemy_scraper.backup_manager.OUTPUT_FILE", urls)

        backups_dir = tmp_path / "backups"
        backup_folder = create_timestamped_backup(label="pre_run", backups_dir=backups_dir)

        # Now simulate modifying the live data
        seen.write_text('{"seen_ids": [1, 2, 3, 4, 5]}', encoding="utf-8")
        urls.write_text("https://udemy.com/initial/\nhttps://udemy.com/modified/\n", encoding="utf-8")

        # The backup must retain the pristine original version
        assert (backup_folder / "seen_messages.json").read_text(encoding="utf-8") == '{"seen_ids": [1, 2, 3]}'
        assert (backup_folder / "udemy_links.txt").read_text(encoding="utf-8") == "https://udemy.com/initial/\n"
        assert verify_backup_integrity(backup_folder) is True

    def test_backup_failure_prevents_unsafe_modifications(self, tmp_path, monkeypatch):
        """If backup creation fails, caller aborts before touching any live state."""
        import pytest
        from unittest.mock import patch

        data_dir = tmp_path / "data"
        data_dir.mkdir()
        seen = data_dir / "seen_messages.json"
        seen.write_text('{"seen_ids": [1, 2, 3]}', encoding="utf-8")

        monkeypatch.setattr("udemy_scraper.backup_manager.SEEN_FILE", seen)

        with patch("shutil.copy2", side_effect=OSError("Disk write error during backup")):
            with pytest.raises(OSError):
                create_timestamped_backup(label="test_fail", backups_dir=tmp_path / "backups")

        # Live seen_messages.json remains completely unmodified
        assert seen.read_text(encoding="utf-8") == '{"seen_ids": [1, 2, 3]}'
