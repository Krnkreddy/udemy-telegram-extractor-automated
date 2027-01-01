"""The database file: creation, migrations, refusals and backups."""

import errno
import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from udemy_app.errors import (
    BackupError, DatabaseBusy, DatabaseCorrupt, DatabaseError, DatabaseMissing, SchemaOutdated, SchemaTooNew,
)
from udemy_app.storage import backup as backup_module
from udemy_app.storage.backup import create_backup, initialize_safely, rehearse_restore, validate_backup
from udemy_app.storage.database import Database
from udemy_app.storage.migrations import MIGRATIONS, Migration

WORKER = Path(__file__).with_name("app_worker.py")
NEXT = Migration(len(MIGRATIONS) + 1, "add a note", ("ALTER TABLE channels ADD COLUMN note TEXT", "CREATE TABLE extra (id INTEGER)"))
BROKEN = Migration(len(MIGRATIONS) + 1, "broken", ("CREATE TABLE extra (id INTEGER)", "CREATE TABLE extra (id INTEGER)"))


def raw(path, *statements):
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        for statement in statements:
            connection.execute(statement)


def tables(database):
    return {row[0] for row in database.query("SELECT name FROM sqlite_schema WHERE type = 'table'")}


def test_new_database(database):
    assert tables(database) == {
        "channels", "messages", "links", "discoveries", "jobs", "attempts",
        "courses", "course_links", "job_results", "runs", "settings", "schema_migrations",
        "channel_progress", "collection_results", "message_issues", "telegram_waits", "sources",
    }
    assert database.schema_version() == MIGRATIONS[-1].version
    assert database.query("PRAGMA journal_mode")[0][0] == "wal"
    assert database.query("PRAGMA foreign_keys")[0][0] == 1
    assert database.query("PRAGMA busy_timeout")[0][0] == 5000
    assert database.problems() == []


def test_initializing_again_keeps_the_data(database, path, add_links):
    add_links(3)
    with Database.initialize(path) as again:
        assert again.query("SELECT count(*) FROM links")[0][0] == 3
        assert again.query("SELECT count(*) FROM schema_migrations")[0][0] == len(MIGRATIONS)


def test_opening_does_not_create_a_database(path):
    with pytest.raises(DatabaseMissing):
        Database.open(path)
    assert not path.exists()
    path.touch()
    with pytest.raises(SchemaOutdated):
        Database.open(path)
    assert path.stat().st_size == 0


def test_several_processes_can_initialize_at_once(path, run_together):
    run_together(6, WORKER, "init", path)
    with Database.open(path) as database:
        assert database.query("SELECT count(*) FROM schema_migrations")[0][0] == len(MIGRATIONS)


def test_migration_keeps_data_and_makes_a_backup_first(database, path, tmp_path, add_links, clock):
    add_links(2)
    database.close()
    migrated, saved = initialize_safely(path, tmp_path / "backups", clock=clock, migrations=(*MIGRATIONS, NEXT))
    with migrated:
        assert migrated.schema_version((*MIGRATIONS, NEXT)) == 4
        assert "extra" in tables(migrated)
        assert migrated.query("SELECT count(*) FROM links")[0][0] == 2
    assert saved.schema_version == 3 and saved.counts["links"] == 2
    assert validate_backup(saved.path).schema_version == 3


def test_no_backup_is_made_without_a_migration(database, path, tmp_path):
    again, saved = initialize_safely(path, tmp_path / "backups")
    again.close()
    assert saved is None and not (tmp_path / "backups").exists()


def test_failed_migration_changes_nothing(database, path, add_links):
    add_links(2)
    with pytest.raises(DatabaseError):
        Database.initialize(path, migrations=(*MIGRATIONS, BROKEN))
    with Database.open(path) as again:
        assert again.schema_version() == 3 and "extra" not in tables(again)
        assert again.query("SELECT count(*) FROM links")[0][0] == 2


def test_newer_database_is_refused_unchanged(database, path, tmp_path):
    database.close()
    raw(path, "PRAGMA journal_mode = DELETE", "PRAGMA user_version = 99")
    before = path.read_bytes()
    for attempt in (Database.open, Database.initialize, lambda p: initialize_safely(p, tmp_path / "b"), validate_backup):
        with pytest.raises(SchemaTooNew):
            attempt(path)
    assert path.read_bytes() == before


def test_foreign_database_is_refused_unchanged(path):
    raw(path, "CREATE TABLE notes (text TEXT)")
    before = path.read_bytes()
    for attempt in (Database.open, Database.initialize):
        with pytest.raises(DatabaseError, match="another application"):
            attempt(path)
    assert path.read_bytes() == before


def test_changed_migration_history_is_refused(database, path):
    raw(path, "UPDATE schema_migrations SET checksum = 'x'")
    with pytest.raises(DatabaseError, match="history"):
        Database.open(path)


def test_published_migration_must_not_change():
    """If this fails, do not update the value: undo the change and add a new migration."""
    assert MIGRATIONS[0].checksum == "262c36398829a686be4a28a7f19d3aff54fb410bc5f7f5be6a505efedf7c7874"


def test_database_of_an_unpublished_draft_is_refused_unchanged(path):
    """The first draft of migration 1 had no trigger that keeps a result with its job."""
    statements = tuple(s for s in MIGRATIONS[0].statements if "job_results_keep_job" not in s)
    assert len(statements) == len(MIGRATIONS[0].statements) - 1
    Database.initialize(path, migrations=(Migration(1, "initial schema", statements),)).close()
    before = path.read_bytes()
    for attempt in (Database.open, Database.initialize):
        with pytest.raises(DatabaseError, match="history"):
            attempt(path)
    assert path.read_bytes() == before


def test_file_that_is_not_a_database(path):
    path.write_bytes(b"this is not a database, but private text " * 100)
    before = path.read_bytes()
    for attempt in (Database.open, Database.initialize):
        with pytest.raises(DatabaseCorrupt) as caught:
            attempt(path)
        assert "private" not in str(caught.value)
    assert path.read_bytes() == before


def damage(path):
    """Overwrite the middle of the file, but keep the header readable."""
    data = bytearray(path.read_bytes())
    for start in range(8 * 4096, len(data), 4096):
        data[start:start + 64] = b"\xff" * 64
    path.write_bytes(data)


def test_damaged_database_is_found(database, path, tmp_path, add_links):
    add_links(500)
    saved = create_backup(database, tmp_path / "backups").path
    database.close()
    damage(path)
    with pytest.raises(DatabaseCorrupt):
        with Database.open(path) as opened:
            if opened.problems():
                raise DatabaseCorrupt
    damage(saved)
    with pytest.raises(BackupError):
        validate_backup(saved)


def test_foreign_keys_and_constraints(database, add_links):
    add_links()
    now = "2026-01-01T00:00:00.000000Z"
    for statement in (
        f"INSERT INTO messages (channel_id, telegram_message_id, recorded_at) VALUES (99, 1, '{now}')",
        "DELETE FROM links",
        "UPDATE jobs SET status = 'unknown'",
        "UPDATE jobs SET status = 'processing'",
        "UPDATE jobs SET status = 'completed'",
        "UPDATE jobs SET claim_token = 'x'",
        f"UPDATE jobs SET next_attempt_at = '{now}'",
        f"INSERT INTO jobs (link_id, status, created_at, updated_at) VALUES (1, 'queued', '{now}', '{now}')",
        "INSERT INTO course_links (course_id, url, first_seen_at) VALUES (99, 'u', 'n')",
    ):
        with pytest.raises(DatabaseError, match="CONSTRAINT"):
            with database.transaction() as connection:
                connection.execute(statement)


def test_transaction_is_all_or_nothing(database):
    with pytest.raises(KeyboardInterrupt):
        with database.transaction() as connection:
            connection.execute("INSERT INTO courses (slug, first_seen_at) VALUES ('x', 'n')")
            raise KeyboardInterrupt
    assert database.query("SELECT count(*) FROM courses")[0][0] == 0
    with database.transaction():
        with pytest.raises(RuntimeError):
            with database.transaction():
                pass


def test_waiting_for_a_lock_is_limited(database, path):
    with Database.open(path, busy_seconds=0.1) as other, database.transaction():
        with pytest.raises(DatabaseBusy):
            with other.transaction():
                pass


def test_backup_is_one_independent_file(database, path, tmp_path, add_links, clock):
    add_links(4)
    report = create_backup(database, tmp_path / "backups", clock=clock)
    assert report.path.name == "udemy_telegram-20260101T000000000000Z.sqlite3"
    assert report.counts["links"] == report.counts["jobs"] == 4
    assert [item.name for item in report.path.parent.iterdir()] == [report.path.name]
    add_links(1, prefix="later")
    assert validate_backup(report.path).counts["links"] == 4
    assert [item.name for item in report.path.parent.iterdir()] == [report.path.name]


def test_existing_backup_is_never_replaced(database, tmp_path, clock, monkeypatch):
    first = create_backup(database, tmp_path, clock=clock).path
    before = first.read_bytes()
    with pytest.raises(BackupError):
        create_backup(database, tmp_path, clock=clock)
    # The same, if the name is taken only after the first check
    monkeypatch.setattr(Path, "exists", lambda _self: False)
    with pytest.raises(BackupError):
        create_backup(database, tmp_path, clock=clock)
    monkeypatch.undo()
    assert first.read_bytes() == before
    assert not list(tmp_path.glob("unfinished-*"))


def without_hard_links(*_arguments, **_options):
    raise OSError(errno.EOPNOTSUPP, "this disk has no hard links")


def test_existing_backup_is_never_replaced_without_hard_links(database, tmp_path, add_links, clock, monkeypatch):
    folder = tmp_path / "backups"
    monkeypatch.setattr(os, "link", without_hard_links)
    first = create_backup(database, folder, clock=clock).path
    before = first.read_bytes()
    assert validate_backup(first).counts["links"] == 0
    add_links(3)
    monkeypatch.setattr(Path, "exists", lambda _self: False)  # the name is taken only after the first check
    with pytest.raises(BackupError, match="already exists"):
        create_backup(database, folder, clock=clock)
    monkeypatch.undo()
    assert first.read_bytes() == before
    assert list(folder.iterdir()) == [first]


def test_backup_finished_just_before_the_rename_is_not_replaced(database, tmp_path, add_links, clock, monkeypatch):
    """Another backup with the same name is started at the last moment, after all checks of the first one."""
    folder = tmp_path / "backups"
    finished, refused = [], []

    def back_up():
        try:
            path = create_backup(database, folder, clock=clock).path
            finished.append((path, path.read_bytes()))
        except BackupError as error:
            refused.append(str(error))

    def interrupted(move):
        def run(source, target):
            if not started:
                started.append(True)
                add_links(3)
                back_up()
            return move(source, target)

        return run

    started = []
    monkeypatch.setattr(os, "link", without_hard_links)
    monkeypatch.setattr(os, "rename", interrupted(os.rename))
    monkeypatch.setattr(os, "replace", interrupted(os.replace))
    back_up()
    monkeypatch.undo()
    assert started and len(finished) == 1
    assert refused == ["A backup with this name already exists. It was not changed."]
    path, content = finished[0]
    assert path.read_bytes() == content
    validate_backup(path)
    assert list(folder.iterdir()) == [path]


@pytest.mark.parametrize("hard_links", [True, False])
def test_only_one_of_many_simultaneous_backups_gets_the_name(tmp_path, monkeypatch, hard_links):
    if not hard_links:
        monkeypatch.setattr(os, "link", without_hard_links)
    for attempt in range(25):
        folder = tmp_path / f"{hard_links}-{attempt}"
        folder.mkdir()
        final = folder / "backup.sqlite3"
        start = threading.Barrier(8)

        def publish(number, folder=folder, final=final, start=start):
            unfinished = folder / f"unfinished-{number}.tmp"
            unfinished.write_bytes(b"%d" % number * 1000)
            start.wait(30)
            try:
                backup_module._publish(unfinished, final)
            except BackupError:
                return None
            return b"%d" % number * 1000

        with ThreadPoolExecutor(8) as pool:
            winners = [content for content in pool.map(publish, range(8)) if content]
        assert winners == [final.read_bytes()]


def test_failed_move_leaves_no_file_with_the_final_name(database, tmp_path, clock, monkeypatch):
    def fail(*_arguments):
        raise PermissionError("not allowed")

    monkeypatch.setattr(os, "link", without_hard_links)
    monkeypatch.setattr(os, "rename", fail)
    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(BackupError, match="could not be written"):
        create_backup(database, tmp_path / "backups", clock=clock)
    assert list((tmp_path / "backups").iterdir()) == []


def test_backup_that_fails_its_check_is_not_kept(database, tmp_path, monkeypatch):
    def reject(*_arguments, **_options):
        raise BackupError("damaged")

    monkeypatch.setattr(backup_module, "validate_backup", reject)
    with pytest.raises(BackupError):
        create_backup(database, tmp_path / "backups")
    assert list((tmp_path / "backups").iterdir()) == []


def test_backup_while_another_process_writes(database, path, tmp_path, start_python):
    writer = start_python(WORKER, "write", path)
    assert writer.stdout.readline().strip() == b"writing"
    reports = [create_backup(database, tmp_path / "backups") for _ in range(5)]
    assert writer.poll() is None
    writer.kill()
    writer.wait()
    for report in reports:
        counts = validate_backup(report.path).counts
        assert counts["links"] == counts["jobs"] == counts["discoveries"] == counts["messages"] >= 5
    assert database.problems() == []


def test_invalid_backups_are_refused(tmp_path):
    with pytest.raises(BackupError):
        validate_backup(tmp_path / "missing.sqlite3")
    empty = tmp_path / "empty.sqlite3"
    empty.touch()
    text = tmp_path / "text.sqlite3"
    text.write_text("private words " * 100)
    for file in (empty, text):
        with pytest.raises(BackupError) as caught:
            validate_backup(file)
        assert "private" not in str(caught.value)


def test_restore_rehearsal_changes_neither_backup_nor_database(database, path, tmp_path, add_links):
    add_links(3)
    saved = create_backup(database, tmp_path / "backups").path
    add_links(2, prefix="later")
    before = saved.read_bytes()
    assert rehearse_restore(saved).counts["links"] == 3
    assert saved.read_bytes() == before
    assert [item.name for item in saved.parent.iterdir()] == [saved.name]
    assert database.query("SELECT count(*) FROM links")[0][0] == 5
