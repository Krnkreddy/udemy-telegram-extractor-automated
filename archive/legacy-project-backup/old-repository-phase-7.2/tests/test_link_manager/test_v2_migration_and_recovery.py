"""
tests/test_link_manager/test_v2_migration_and_recovery.py
=========================================================

Comprehensive unit and integration test suite for:
- Database Schema Versioning (schema_meta)
- Safe v1 -> v2 Migration & Idempotency
- Accurate Legacy History Backfill (no fabricated events, legacy_summary classification)
- WAL-Safe Database Backup (sqlite3.Connection.backup()) & Verification
- Database Restore & Rollback Protection
- Safe Crash Recovery & Session Ownership
- Single-Instance Protection (InstanceLock)
- Favorites, Tags, Notes, and Collections Schema Support
- Granular Event Emission for New Browser Launches
"""

from __future__ import annotations

import json
import sqlite3
import pytest
from pathlib import Path

from udemy_link_manager.database.tracking_db import (
    CURRENT_SCHEMA_VERSION,
    DatabaseBackupError,
    DatabaseIntegrityError,
    DatabaseMigrationError,
    InstanceLock,
    TrackingDatabase,
    is_pid_alive,
)
from udemy_link_manager.models import EventType


def _create_legacy_v1_db(db_path: Path) -> None:
    """Helper to populate an authentic v1 schema database with sample records."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.executescript("""
        CREATE TABLE opened_links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            canonical_url TEXT NOT NULL UNIQUE,
            original_url TEXT NOT NULL,
            source_file TEXT NOT NULL,
            first_opened_at TEXT NOT NULL,
            last_opened_at TEXT NOT NULL,
            opening_status TEXT NOT NULL,
            open_count INTEGER NOT NULL DEFAULT 1,
            last_error TEXT
        );

        CREATE UNIQUE INDEX idx_opened_canonical ON opened_links (canonical_url);
        CREATE INDEX idx_opened_status ON opened_links (opening_status);

        CREATE TABLE opening_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            total_requested INTEGER NOT NULL DEFAULT 0,
            total_launched INTEGER NOT NULL DEFAULT 0,
            total_failed INTEGER NOT NULL DEFAULT 0,
            total_skipped INTEGER NOT NULL DEFAULT 0,
            batch_size INTEGER NOT NULL DEFAULT 10,
            delay_seconds REAL NOT NULL DEFAULT 1.0,
            status TEXT NOT NULL
        );

        CREATE TABLE app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        -- Sample Session 1
        INSERT INTO opening_sessions (
            id, started_at, completed_at, total_requested, total_launched, total_failed, total_skipped,
            batch_size, delay_seconds, status
        ) VALUES (
            1, '2026-11-20T10:00:00.000000+00:00', '2026-11-20T10:00:15.000000+00:00',
            3, 3, 0, 0, 10, 1.0, 'completed'
        );

        -- Link 1: Single open (first == last, open_count = 1)
        INSERT INTO opened_links (
            canonical_url, original_url, source_file, first_opened_at, last_opened_at,
            opening_status, open_count, last_error
        ) VALUES (
            'https://www.udemy.com/course/single-open/',
            'https://www.udemy.com/course/single-open/?coupon=TEST1',
            'Permanent Archive',
            '2026-11-20T10:00:05.000000+00:00',
            '2026-11-20T10:00:05.000000+00:00',
            'launch_requested', 1, NULL
        );

        -- Link 2: Multi open (first != last, open_count = 4)
        INSERT INTO opened_links (
            canonical_url, original_url, source_file, first_opened_at, last_opened_at,
            opening_status, open_count, last_error
        ) VALUES (
            'https://www.udemy.com/course/multi-open/',
            'https://www.udemy.com/course/multi-open/?coupon=TEST2',
            'Permanent Archive',
            '2026-11-20T10:00:10.000000+00:00',
            '2026-11-22T14:30:00.000000+00:00',
            'launch_requested', 4, NULL
        );

        -- Link 3: Failed link
        INSERT INTO opened_links (
            canonical_url, original_url, source_file, first_opened_at, last_opened_at,
            opening_status, open_count, last_error
        ) VALUES (
            'https://www.udemy.com/course/failed-link/',
            'https://www.udemy.com/course/failed-link/',
            'Latest Run',
            '2026-11-21T08:00:00.000000+00:00',
            '2026-11-21T08:00:00.000000+00:00',
            'launch_failed', 0, 'OS Error: Connection timeout'
        );

        -- Settings
        INSERT INTO app_settings (key, value, updated_at) VALUES ('last_source_type', 'permanent', '2026-11-20T10:00:00');
        INSERT INTO app_settings (key, value, updated_at) VALUES ('last_batch_size', '10', '2026-11-20T10:00:00');
    """)
    conn.commit()
    conn.close()


class TestSchemaV2MigrationAndPreservation:
    """Tests proving safe migration, idempotency, and exact data preservation."""

    def test_v1_to_v2_migration_preserves_all_original_data(self, tmp_path):
        db_file = tmp_path / "legacy_v1.sqlite3"
        _create_legacy_v1_db(db_file)

        # Initializing TrackingDatabase on legacy file triggers auto-migration
        db = TrackingDatabase(db_path=db_file)

        assert db.get_schema_version() == CURRENT_SCHEMA_VERSION

        # Verify opened_links records are intact
        records = db.get_all_opened_map()
        assert len(records) == 3

        rec_single = records["https://www.udemy.com/course/single-open/"]
        assert rec_single["open_count"] == 1
        assert rec_single["first_opened_at"] == "2026-11-20T10:00:05.000000+00:00"
        assert rec_single["last_opened_at"] == "2026-11-20T10:00:05.000000+00:00"
        assert rec_single["opening_status"] == "launch_requested"
        assert rec_single["is_favorite"] == 0
        assert rec_single["tags"] == ""
        assert rec_single["notes"] == ""

        rec_multi = records["https://www.udemy.com/course/multi-open/"]
        assert rec_multi["open_count"] == 4
        assert rec_multi["first_opened_at"] == "2026-11-20T10:00:10.000000+00:00"
        assert rec_multi["last_opened_at"] == "2026-11-22T14:30:00.000000+00:00"
        assert rec_multi["opening_status"] == "launch_requested"

        rec_failed = records["https://www.udemy.com/course/failed-link/"]
        assert rec_failed["open_count"] == 0
        assert rec_failed["opening_status"] == "launch_failed"
        assert rec_failed["last_error"] == "OS Error: Connection timeout"

        # Verify session preserved
        session = db.get_last_session()
        assert session is not None
        assert session.session_id == 1
        assert session.total_launched == 3
        assert session.status == "completed"

        # Verify settings preserved
        assert db.get_setting("last_source_type") == "permanent"
        assert db.get_setting("last_batch_size") == "10"

    def test_accurate_legacy_history_migration_no_fabricated_events(self, tmp_path):
        db_file = tmp_path / "legacy_events.sqlite3"
        _create_legacy_v1_db(db_file)

        db = TrackingDatabase(db_path=db_file)

        # Query all events
        events = db.get_opening_events(limit=50)

        # For single-open link: exactly 1 event
        single_events = [e for e in events if "single-open" in e.canonical_url]
        assert len(single_events) == 1
        assert single_events[0].event_type == EventType.LEGACY_SUMMARY
        assert single_events[0].opened_at == "2026-11-20T10:00:05.000000+00:00"
        meta_single = json.loads(single_events[0].metadata_json)
        assert meta_single["legacy_classification"] == "legacy_summary"
        assert meta_single["intermediate_timestamps_unavailable"] is False

        # For multi-open link (open_count = 4): exactly 2 verifiable events (first and last), NOT 4!
        multi_events = [e for e in events if "multi-open" in e.canonical_url]
        assert len(multi_events) == 2
        for me in multi_events:
            assert me.event_type == EventType.LEGACY_SUMMARY
            meta_multi = json.loads(me.metadata_json)
            assert meta_multi["intermediate_timestamps_unavailable"] is True
            assert meta_multi["open_count"] == 4

        # For failed link: exactly 1 event with status launch_failed
        failed_events = [e for e in events if "failed-link" in e.canonical_url]
        assert len(failed_events) == 1
        assert failed_events[0].status == "launch_failed"
        assert "timeout" in failed_events[0].error_message.lower()

    def test_migration_idempotency(self, tmp_path):
        db_file = tmp_path / "idempotent.sqlite3"
        _create_legacy_v1_db(db_file)

        db = TrackingDatabase(db_path=db_file)
        events_count_first = db.get_events_count()

        # Run migration second time explicitly
        version = db.migrate_to_v2()
        assert version == 2
        assert db.get_events_count() == events_count_first

        # Run third time
        version_again = db.migrate_to_v2()
        assert version_again == 2
        assert db.get_events_count() == events_count_first

    def test_migration_rollback_on_simulated_failure(self, tmp_path):
        db_file = tmp_path / "rollback_test.sqlite3"
        _create_legacy_v1_db(db_file)

        # Connect without auto-migration to inspect pre-state
        conn = sqlite3.connect(str(db_file))
        pre_opened = conn.execute("SELECT count(*) FROM opened_links;").fetchone()[0]
        conn.close()

        # Manually invoke TrackingDatabase without _init_db auto-migration to test controlled failure
        db = TrackingDatabase.__new__(TrackingDatabase)
        db.db_path = db_file
        db._lock = TrackingDatabase(db_path=tmp_path / "dummy.sqlite3")._lock

        with pytest.raises(DatabaseMigrationError):
            db.migrate_to_v2(_simulate_failure_step="before_version_insert")

        # Database must be restored to original v1 state
        check_conn = sqlite3.connect(str(db_file))
        tables = [r[0] for r in check_conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()]
        assert "schema_meta" not in tables
        post_opened = check_conn.execute("SELECT count(*) FROM opened_links;").fetchone()[0]
        assert post_opened == pre_opened
        check_conn.close()


class TestDatabaseBackupAndRestore:
    """Tests for WAL-safe backup, restore, and integrity checks."""

    def test_wal_safe_backup_and_integrity_verification(self, tmp_path):
        db_file = tmp_path / "backup_source.sqlite3"
        db = TrackingDatabase(db_path=db_file)

        # Add data
        for i in range(5):
            db.record_launch_success(
                f"https://www.udemy.com/course/c{i}/",
                f"https://www.udemy.com/course/c{i}/",
                "test.txt",
            )

        # Backup
        backup_dest = tmp_path / "backups" / "test_backup.sqlite3"
        out_path, out_hash = db.backup_database(backup_dest)

        assert out_path.exists()
        assert len(out_hash) == 64

        # Verify backup integrity directly
        b_conn = sqlite3.connect(f"file:{out_path.as_posix()}?mode=ro", uri=True)
        assert b_conn.execute("PRAGMA integrity_check;").fetchall() == [("ok",)]
        count = b_conn.execute("SELECT count(*) FROM opened_links;").fetchone()[0]
        assert count == 5
        b_conn.close()

        # Attempting to backup to existing file must raise FileExistsError
        with pytest.raises(FileExistsError):
            db.backup_database(backup_dest)

    def test_safe_restore_recovers_database(self, tmp_path):
        db_file = tmp_path / "restore_test.sqlite3"
        db = TrackingDatabase(db_path=db_file)

        db.record_launch_success("https://www.udemy.com/course/alpha/", "https://www.udemy.com/course/alpha/", "t.txt")
        backup_path, _ = db.backup_database(tmp_path / "backups" / "alpha.sqlite3")

        # Mutate database
        db.record_launch_success("https://www.udemy.com/course/beta/", "https://www.udemy.com/course/beta/", "t.txt")
        assert len(db.get_all_opened_map()) == 2

        # Restore
        db.restore_database(backup_path)
        restored_records = db.get_all_opened_map()
        assert len(restored_records) == 1
        assert "https://www.udemy.com/course/alpha/" in restored_records
        assert "https://www.udemy.com/course/beta/" not in restored_records

    def test_restore_rejects_corrupted_backup(self, tmp_path):
        db_file = tmp_path / "corrupt_test.sqlite3"
        db = TrackingDatabase(db_path=db_file)

        corrupt_backup = tmp_path / "corrupt.sqlite3"
        corrupt_backup.write_bytes(b"CORRUPTED GARBAGE BYTES NOT A VALID SQLITE FILE")

        with pytest.raises(DatabaseIntegrityError):
            db.restore_database(corrupt_backup)


class TestCrashRecoveryAndSessionOwnership:
    """Tests for safe abandoned session detection and single-instance locks."""

    def test_recover_abandoned_session_with_dead_pid(self, tmp_path):
        db_file = tmp_path / "recovery.sqlite3"
        db = TrackingDatabase(db_path=db_file)

        # Create session with a dead PID (e.g. 999999)
        dead_pid = 999999
        s_id = db.create_session(total_requested=20, batch_size=10, delay_seconds=1.0, pid=dead_pid)

        # Check session is in_progress
        last_s = db.get_last_session()
        assert last_s.status == "in_progress"

        # Recover abandoned sessions
        recovered = db.recover_abandoned_sessions()
        assert recovered == 1

        recovered_s = db.get_last_session()
        assert recovered_s.status == "interrupted"
        assert recovered_s.interrupted_reason == "process_terminated_unexpectedly"
        assert recovered_s.total_requested == 20

    def test_active_session_with_current_pid_is_not_interrupted(self, tmp_path):
        import os
        db_file = tmp_path / "active.sqlite3"
        db = TrackingDatabase(db_path=db_file)

        # Create session with current process PID
        s_id = db.create_session(total_requested=10, batch_size=10, delay_seconds=1.0, pid=os.getpid())

        # Recover should NOT touch this session
        recovered = db.recover_abandoned_sessions()
        assert recovered == 0

        assert db.get_last_session().status == "in_progress"

    def test_instance_lock_lifecycle(self, tmp_path):
        lock_file = tmp_path / "opened_links.lock"
        lock1 = InstanceLock(lock_file=lock_file)
        lock2 = InstanceLock(lock_file=lock_file)

        # Lock 1 acquires
        assert lock1.acquire() is True
        assert lock1.is_locked()[0] is True

        # Lock 2 cannot acquire while Lock 1 process is alive
        # (Both running in current process, lock2 sees current pid alive)
        # Note: lock1._acquired is True, for lock2:
        assert lock2.acquire() is False

        # Lock 1 releases
        lock1.release()
        assert lock_file.exists() is False

        # Now lock 2 can acquire
        assert lock2.acquire() is True
        lock2.release()


class TestFavoritesTagsAndCollectionsSchema:
    """Tests for favorites, tags, notes, and collections schema support."""

    def test_favorites_tags_and_notes(self, tmp_path):
        db_file = tmp_path / "favs.sqlite3"
        db = TrackingDatabase(db_path=db_file)

        canon = "https://www.udemy.com/course/python-course/"
        db.record_launch_success(canon, canon, "test.txt")

        # Set favorite
        db.set_favorite(canon, True)
        assert db.get_opened_status(canon)["is_favorite"] == 1

        # Set tags
        db.update_tags(canon, "python, web, backend")
        assert db.get_opened_status(canon)["tags"] == "python, web, backend"

        # Set notes
        db.update_notes(canon, "Excellent tutorial on Django")
        assert db.get_opened_status(canon)["notes"] == "Excellent tutorial on Django"

    def test_collections_crud(self, tmp_path):
        db_file = tmp_path / "coll.sqlite3"
        db = TrackingDatabase(db_path=db_file)

        # Create collections
        c1 = db.create_collection("Python Best", "Curated python courses")
        c2 = db.create_collection("Smart Unopened", is_smart=True, filter_query_json='{"status": "remaining"}')

        assert c1 > 0
        assert c2 > 0

        # Add items
        url1 = "https://www.udemy.com/course/p1/"
        url2 = "https://www.udemy.com/course/p2/"
        db.add_to_collection(c1, url1)
        db.add_to_collection(c1, url2)

        items = db.get_collection_items(c1)
        assert len(items) == 2
        assert url1 in items
        assert url2 in items

        # Remove item
        db.remove_from_collection(c1, url1)
        assert db.get_collection_items(c1) == [url2]

        # List collections with counts
        colls = db.get_collections()
        assert len(colls) == 2
        p_coll = [c for c in colls if c.id == c1][0]
        assert p_coll.item_count == 1
        assert p_coll.is_smart is False

        smart_coll = [c for c in colls if c.id == c2][0]
        assert smart_coll.is_smart is True


class TestGranularEventEmissionOnNewLaunches:
    """Tests proving every new launch attempt records a new event."""

    def test_record_launch_success_emits_event(self, tmp_path):
        db_file = tmp_path / "events.sqlite3"
        db = TrackingDatabase(db_path=db_file)

        s_id = db.create_session(total_requested=10, batch_size=10, delay_seconds=1.0)
        canon = "https://www.udemy.com/course/event-course/"
        orig = "https://www.udemy.com/course/event-course/?coupon=FREE"

        # Launch 1
        db.record_launch_success(canon, orig, "archive.txt", session_id=s_id, event_type=EventType.INITIAL_BATCH)

        events = db.get_opening_events(canonical_url=canon)
        assert len(events) == 1
        assert events[0].session_id == s_id
        assert events[0].event_type == EventType.INITIAL_BATCH
        assert events[0].status == "launch_requested"

        # Launch 2 (reopen selected)
        db.record_launch_success(canon, orig, "archive.txt", session_id=None, event_type=EventType.REOPEN_SELECTED)

        events_after = db.get_opening_events(canonical_url=canon)
        assert len(events_after) == 2
        assert events_after[0].event_type == EventType.REOPEN_SELECTED
        assert events_after[1].event_type == EventType.INITIAL_BATCH

        # Master record open_count incremented
        rec = db.get_opened_status(canon)
        assert rec["open_count"] == 2

    def test_record_launch_failure_emits_event(self, tmp_path):
        db_file = tmp_path / "failed_event.sqlite3"
        db = TrackingDatabase(db_path=db_file)

        canon = "https://www.udemy.com/course/fail-event/"
        orig = canon

        db.record_launch_failure(canon, orig, "archive.txt", "Launch timeout error", event_type=EventType.INITIAL_BATCH)

        events = db.get_opening_events(canonical_url=canon)
        assert len(events) == 1
        assert events[0].status == "launch_failed"
        assert events[0].error_message == "Launch timeout error"
