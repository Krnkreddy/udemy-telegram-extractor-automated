"""
tests/test_link_manager/test_tracking_db.py
===========================================

Tests for SQLite persistent tracking database, sessions, and settings.
"""

from __future__ import annotations

import sqlite3
import pytest

from udemy_link_manager.database.tracking_db import TrackingDatabase


@pytest.fixture
def test_db(tmp_path):
    """Provides a fresh isolated TrackingDatabase instance in a temporary folder."""
    db_file = tmp_path / "test_opened_links.sqlite3"
    return TrackingDatabase(db_path=db_file)


class TestTrackingDatabase:
    """Unit tests for tracking database operations."""

    def test_db_initialization_creates_tables_and_wal(self, test_db):
        assert test_db.db_path.exists()
        with test_db.transaction() as conn:
            # Check WAL mode
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            assert mode.lower() == "wal"

            # Check tables
            tables = [
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table';"
                ).fetchall()
            ]
            assert "opened_links" in tables
            assert "opening_sessions" in tables
            assert "app_settings" in tables

    def test_record_launch_success_inserts_and_updates(self, test_db):
        canon = "https://www.udemy.com/course/python/"
        orig = "https://www.udemy.com/course/python/?couponCode=FREE"

        # First launch
        test_db.record_launch_success(canon, orig, "udemy_links.txt")
        record = test_db.get_opened_status(canon)

        assert record is not None
        assert record["canonical_url"] == canon
        assert record["opening_status"] == "launch_requested"
        assert record["open_count"] == 1
        assert record["last_error"] is None

        # Second launch of same canonical URL updates count and last_opened_at
        first_time = record["first_opened_at"]
        test_db.record_launch_success(canon, orig, "latest_run_links.txt")
        updated = test_db.get_opened_status(canon)

        assert updated["open_count"] == 2
        assert updated["first_opened_at"] == first_time

    def test_record_launch_failure_stores_error(self, test_db):
        canon = "https://www.udemy.com/course/error-course/"
        orig = "https://www.udemy.com/course/error-course/"

        test_db.record_launch_failure(canon, orig, "custom.txt", "Browser crashed")
        record = test_db.get_opened_status(canon)

        assert record is not None
        assert record["opening_status"] == "launch_failed"
        assert record["last_error"] == "Browser crashed"

    def test_record_skipped_and_unskipped(self, test_db):
        canon = "https://www.udemy.com/course/skipped-course/"
        orig = "https://www.udemy.com/course/skipped-course/"

        test_db.record_skipped(canon, orig, "udemy_links.txt")
        rec = test_db.get_opened_status(canon)
        assert rec is not None
        assert rec["opening_status"] == "skipped"

        # Unskip
        test_db.record_unskipped(canon)
        rec_after = test_db.get_opened_status(canon)
        assert rec_after is None

    def test_get_all_opened_map_bulk_lookup(self, test_db):
        for i in range(5):
            canon = f"https://www.udemy.com/course/course-{i}/"
            test_db.record_launch_success(canon, canon, "test.txt")

        mapping = test_db.get_all_opened_map()
        assert len(mapping) == 5
        assert "https://www.udemy.com/course/course-0/" in mapping
        assert mapping["https://www.udemy.com/course/course-0/"]["opening_status"] == "launch_requested"

    def test_reset_history_clears_records(self, test_db):
        for i in range(3):
            canon = f"https://www.udemy.com/course/course-{i}/"
            test_db.record_launch_success(canon, canon, "test.txt")

        assert len(test_db.get_all_opened_map()) == 3
        cleared = test_db.reset_history()
        assert cleared == 3
        assert len(test_db.get_all_opened_map()) == 0

    def test_session_lifecycle(self, test_db):
        s_id = test_db.create_session(total_requested=20, batch_size=20, delay_seconds=1.5)
        assert s_id > 0

        session = test_db.get_last_session()
        assert session is not None
        assert session.session_id == s_id
        assert session.status == "in_progress"
        assert session.total_requested == 20

        test_db.update_session(s_id, total_launched=18, total_failed=2, status="completed")
        updated = test_db.get_last_session()
        assert updated.total_launched == 18
        assert updated.total_failed == 2
        assert updated.status == "completed"
        assert updated.completed_at is not None

    def test_app_settings_key_value(self, test_db):
        test_db.set_setting("last_source", "latest_run")
        assert test_db.get_setting("last_source") == "latest_run"

        test_db.set_setting("last_source", "permanent")
        assert test_db.get_setting("last_source") == "permanent"

        assert test_db.get_setting("non_existent", "default_val") == "default_val"

    def test_transaction_rollback_on_exception(self, test_db):
        with pytest.raises(ValueError):
            with test_db.transaction() as conn:
                conn.execute(
                    "INSERT INTO app_settings (key, value, updated_at) VALUES ('key1', 'val1', 'now');"
                )
                raise ValueError("Simulated crash")

        # Key should not be saved due to rollback
        assert test_db.get_setting("key1") is None


class TestBulkUnskipDatabase:
    """Tests for transactional CAND-04 record_bulk_unskipped database behavior."""

    def test_bulk_unskip_empty_input_is_noop(self, test_db):
        assert test_db.record_bulk_unskipped([]) == 0
        assert test_db.record_bulk_unskipped(["", ""]) == 0

    def test_bulk_unskip_deletes_plain_skipped_and_reverts_curated_skipped(self, test_db):
        u_plain_1 = "https://www.udemy.com/course/plain-skip-1/"
        u_plain_2 = "https://www.udemy.com/course/plain-skip-2/"
        u_fav_skip = "https://www.udemy.com/course/fav-skip/"
        u_tag_skip = "https://www.udemy.com/course/tag-skip/"
        u_note_skip = "https://www.udemy.com/course/note-skip/"

        for url in (u_plain_1, u_plain_2, u_fav_skip, u_tag_skip, u_note_skip):
            test_db.record_skipped(url, url, "test.txt")

        test_db.set_favorite(u_fav_skip, True, original_url=u_fav_skip, source_file="test.txt")
        test_db.update_tags(u_tag_skip, "python", original_url=u_tag_skip, source_file="test.txt")
        test_db.update_notes(u_note_skip, "keep this note", original_url=u_note_skip, source_file="test.txt")

        modified = test_db.record_bulk_unskipped(
            [u_plain_1, u_plain_2, u_fav_skip, u_tag_skip, u_note_skip, u_plain_1]
        )
        assert modified == 5

        assert test_db.get_opened_status(u_plain_1) is None
        assert test_db.get_opened_status(u_plain_2) is None

        fav_row = test_db.get_opened_status(u_fav_skip)
        assert fav_row is not None and fav_row["opening_status"] == "unopened"
        assert fav_row["is_favorite"] == 1

        tag_row = test_db.get_opened_status(u_tag_skip)
        assert tag_row is not None and tag_row["opening_status"] == "unopened"
        assert tag_row["tags"] == "python"

        note_row = test_db.get_opened_status(u_note_skip)
        assert note_row is not None and note_row["opening_status"] == "unopened"
        assert note_row["notes"] == "keep this note"

    def test_bulk_unskip_leaves_non_skipped_statuses_untouched(self, test_db):
        u_skip = "https://www.udemy.com/course/is-skipped/"
        u_open = "https://www.udemy.com/course/is-opened/"
        u_fail = "https://www.udemy.com/course/is-failed/"
        u_unknown = "https://www.udemy.com/course/never-recorded/"

        test_db.record_skipped(u_skip, u_skip, "test.txt")
        test_db.record_launch_success(u_open, u_open, "test.txt")
        test_db.record_launch_failure(u_fail, u_fail, "test.txt", "network error")

        modified = test_db.record_bulk_unskipped([u_skip, u_open, u_fail, u_unknown])
        assert modified == 1

        assert test_db.get_opened_status(u_skip) is None
        assert test_db.get_opened_status(u_open)["opening_status"] == "launch_requested"
        assert test_db.get_opened_status(u_fail)["opening_status"] == "launch_failed"
        assert test_db.get_opened_status(u_unknown) is None

    def test_bulk_unskip_rolls_back_atomically_on_db_error(self, test_db):
        import sqlite3

        u1 = "https://www.udemy.com/course/rollback-1/"
        u2 = "https://www.udemy.com/course/rollback-2/"
        test_db.record_skipped(u1, u1, "test.txt")
        test_db.record_skipped(u2, u2, "test.txt")

        # Abort inside SQLite right before the second skipped row is deleted
        with test_db.transaction() as conn:
            conn.execute(
                f"""
                CREATE TRIGGER abort_second_unskip
                BEFORE DELETE ON opened_links
                WHEN OLD.canonical_url = '{u2}'
                BEGIN
                    SELECT RAISE(ABORT, 'simulated failure on second row');
                END;
                """
            )

        with pytest.raises(sqlite3.IntegrityError, match="simulated failure"):
            test_db.record_bulk_unskipped([u1, u2])

        # First row MUST STILL be skipped because the transaction rolled back completely
        assert test_db.get_opened_status(u1)["opening_status"] == "skipped"
        assert test_db.get_opened_status(u2)["opening_status"] == "skipped"
