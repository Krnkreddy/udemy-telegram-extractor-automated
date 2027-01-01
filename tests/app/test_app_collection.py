"""Migration 2, channels, and saving pages with the reading position. All messages are invented."""

import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from udemy_app.clock import to_text
from udemy_app.domain.telegram import Button, Channel, Message, Page, TextLink
from udemy_app.errors import DatabaseError, NotFound, SchemaOutdated
from udemy_app.services import collection
from udemy_app.services.channels import add_channel, list_channels, set_enabled
from udemy_app.services.collection import (
    MAX_FAILURES, RETRY_AFTER, ChannelOutcome, Request, finish_channel, messages_to_retry, save_page, save_wait,
    start_reading, waiting_until,
)
from udemy_app.services.discovery import FoundLink, Method, Source, SourceMessage, record_message
from udemy_app.services.queue import JobQueue, Proof, VerifiedLink
from udemy_app.services.runs import RunKind, RunOutcome, finish_run, start_run
from udemy_app.storage.backup import initialize_safely, rehearse_restore, validate_backup
from udemy_app.storage.database import Database
from udemy_app.storage.migrations import MIGRATIONS, Migration

VERSION_1 = MIGRATIONS[:1]
VERSION_2 = MIGRATIONS[:2]  # test_app_sources.py has the tests of the later ones
NEW_TABLES = {"channel_progress", "collection_results", "message_issues", "telegram_waits"}
FOLDER = "https://coursefolder.net/"
DAY = datetime(2026, 1, 1, tzinfo=timezone.utc)


def content(database):
    """Every table with all its rows."""
    names = [row[0] for row in database.query("SELECT name FROM sqlite_schema WHERE type = 'table' ORDER BY name")]
    return {name: [tuple(row) for row in database.query(f"SELECT * FROM {name} ORDER BY 1, 2")] for name in names}


def schema(database):
    return {tuple(row) for row in database.query("SELECT type, name, tbl_name, sql FROM sqlite_schema")}


def version(path):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute("PRAGMA user_version").fetchone()[0]


def values(database, sql):
    return [tuple(row) for row in database.query(sql)]


def fill(path, clock):
    """A version 1 database with rows in every table."""
    with Database.initialize(path, clock=clock, migrations=VERSION_1) as database:
        run = start_run(database, RunKind.PROCESS, clock=clock)
        links = [
            FoundLink(f"{FOLDER}{n}", Method.COURSEFOLDER if n else Method.ENROLL_NOW, Source.TEXT, n) for n in range(3)
        ]
        record_message(database, SourceMessage(-100, 1, "name", "Title", DAY), links, run_id=run, clock=clock)
        queue = JobQueue(database, clock=clock)
        queue.queue_discovered()
        claim = queue.claim_next("worker")
        queue.mark_opened(claim, final_url="https://example.com/list")
        queue.complete(claim, [VerifiedLink("https://www.udemy.com/course/one/?couponCode=A", Proof.PAGE_LINK)])
        queue.claim_next("worker")
        finish_run(database, run, RunOutcome.COMPLETED, clock=clock)
        with database.transaction() as connection:
            connection.execute("INSERT INTO settings (key, value, updated_at) VALUES ('example', '1', 'n')")
        return content(database), schema(database)


# Migration 2

def test_migration_1_is_frozen_and_2_comes_after_it():
    assert [m.version for m in MIGRATIONS][:2] == [1, 2]
    assert MIGRATIONS[0].checksum == "262c36398829a686be4a28a7f19d3aff54fb410bc5f7f5be6a505efedf7c7874"


def test_upgrade_keeps_every_row_and_adds_only_the_planned_objects(path, tmp_path, clock):
    rows, objects = fill(path, clock)
    assert all(rows.values()), "every version 1 table must hold data"
    with pytest.raises(SchemaOutdated):
        Database.open(path)
    database, saved = initialize_safely(path, tmp_path / "backups", clock=clock, migrations=VERSION_2)
    with database:
        after = content(database)
        assert after.pop("schema_migrations")[:1] == rows.pop("schema_migrations")
        assert {name: after.pop(name) for name in NEW_TABLES} == {name: [] for name in NEW_TABLES}
        assert after == rows
        assert schema(database) >= objects
        added = {(row[0], row[1]) for row in schema(database) - objects if row[3]}
        assert added == {("table", name) for name in NEW_TABLES} | {
            ("index", "message_issues_due"), ("trigger", "channel_progress_never_goes_back"),
        }
        assert database.schema_version(VERSION_2) == 2 and database.problems() == []
    assert (saved.schema_version, saved.counts["links"], saved.counts["job_results"]) == (1, 3, 1)


def test_new_and_upgraded_databases_have_the_same_schema(path, tmp_path, clock):
    fill(path, clock)
    with Database.initialize(path) as upgraded, Database.initialize(tmp_path / "new.sqlite3") as new:
        assert schema(upgraded) == schema(new)


def test_repeated_upgrade_changes_nothing(path, tmp_path, clock):
    fill(path, clock)
    Database.initialize(path, clock=clock).close()
    with Database.open(path) as database:
        before = content(database)
    clock.advance(60)
    database, saved = initialize_safely(path, tmp_path / "backups", clock=clock)
    with database:
        assert content(database) == before and saved is None


def test_backup_of_version_1_stays_usable(path, tmp_path, clock):
    rows, _ = fill(path, clock)
    database, saved = initialize_safely(path, tmp_path / "backups", clock=clock)
    database.close()
    assert validate_backup(saved.path).schema_version == 1
    assert rehearse_restore(saved.path).schema_version == MIGRATIONS[-1].version
    with Database.initialize(saved.path) as restored:
        assert content(restored)["links"] == rows["links"]


@pytest.mark.parametrize("count", range(len(MIGRATIONS[1].statements) + 1))
def test_upgrade_that_fails_at_any_statement_changes_nothing(path, clock, count):
    rows, objects = fill(path, clock)
    broken = Migration(2, "telegram collection", (*MIGRATIONS[1].statements[:count], "CREATE TABLE links (id INTEGER)"))
    with pytest.raises(DatabaseError):
        Database.initialize(path, migrations=(*VERSION_1, broken))
    with Database.initialize(path, migrations=VERSION_1) as database:
        assert (content(database), schema(database)) == (rows, objects)
    with Database.initialize(path, migrations=VERSION_2) as database:
        assert database.schema_version(VERSION_2) == 2 and database.problems() == []


def test_crash_at_any_moment_of_the_upgrade(path, clock, crash_at_every_statement):
    def prepare():
        for file in path.parent.glob(f"{path.name}*"):
            file.unlink()
        prepare.rows, prepare.objects = fill(path, clock)

    def check(finished):
        if not finished and version(path) == 1:
            with Database.initialize(path, migrations=VERSION_1) as database:
                assert (content(database), schema(database)) == (prepare.rows, prepare.objects)
        with Database.initialize(path) as database:
            assert database.schema_version() == MIGRATIONS[-1].version and database.problems() == []
            assert content(database)["links"] == prepare.rows["links"]

    assert crash_at_every_statement("migrate", path, prepare, check) >= len(MIGRATIONS[1].statements)


def test_half_applied_upgrade_is_refused_unchanged(path, clock):
    """Such a file cannot come from this program, but a damaged history must never be continued."""
    fill(path, clock)
    with closing(sqlite3.connect(path, isolation_level=None)) as connection:
        connection.execute("PRAGMA user_version = 2")
    before = path.read_bytes()
    for attempt in (Database.open, Database.initialize):
        with pytest.raises(DatabaseError, match="history"):
            attempt(path)
    assert path.read_bytes() == before


# Rules inside the database

@pytest.fixture
def channel(database, clock):
    """A channel that is read from message 11 on, in run 1."""
    add_channel(database, Channel(-100, "name", "Title"), clock=clock)
    start_run(database, RunKind.COLLECT, clock=clock)
    start_reading(database, -100, 11, clock=clock)
    return -100


ISSUE = (
    "INSERT INTO message_issues (channel_id, telegram_message_id, kind, source, position, reason, recorded_at,"
    " failure_count, next_attempt_at, resolved_at) VALUES "
)
RESULT = "INSERT INTO collection_results (run_id, channel_id, after_message_id, through_message_id, outcome) VALUES "


@pytest.mark.parametrize("statement", [
    "UPDATE channel_progress SET last_message_id = 9",
    "UPDATE channel_progress SET first_message_id = 12, last_message_id = 20",
    "UPDATE channel_progress SET first_message_id = 0",
    "INSERT INTO channel_progress VALUES (99, 1, 0, NULL, 'n')",
    "INSERT INTO channel_progress VALUES (1, 1, 0, NULL, 'n')",
    RESULT + "(1, 1, 5, 4, NULL)", RESULT + "(1, 1, -1, 4, NULL)", RESULT + "(1, 1, 1, 4, 'unknown')",
    RESULT + "(99, 1, 1, 4, NULL)", RESULT + "(1, 99, 1, 4, NULL)", RESULT + "(1, 1, 1, 4, NULL), (1, 1, 1, 4, NULL)",
    ISSUE + "(99, 1, 'rejected_address', 'text', 0, 'r', 'n', 1, NULL, NULL)",
    ISSUE + "(1, 0, 'rejected_address', 'text', 0, 'r', 'n', 1, NULL, NULL)",
    ISSUE + "(1, 1, 'unknown', 'text', 0, 'r', 'n', 1, NULL, NULL)",
    ISSUE + "(1, 1, 'rejected_address', 'unknown', 0, 'r', 'n', 1, NULL, NULL)",
    ISSUE + "(1, 1, 'rejected_address', 'text', -1, 'r', 'n', 1, NULL, NULL)",
    ISSUE + "(1, 1, 'rejected_address', 'text', 0, 'r', 'n', 0, NULL, NULL)",
    ISSUE + "(1, 1, 'rejected_address', 'text', 0, 'r', 'n', 1, 'later', NULL)",
    ISSUE + "(1, 1, 'unreadable_message', 'message', 0, 'r', 'n', 1, 'later', 'now')",
    ISSUE + "(1, 1, 'rejected_address', 'text', 0, 'r', 'n', 1, NULL, NULL),"
    " (1, 1, 'rejected_address', 'text', 0, 'r', 'n', 1, NULL, NULL)",
    "INSERT INTO telegram_waits VALUES ('unknown', 'n', 'n')",
])
def test_wrong_rows_are_refused(database, channel, statement):
    with pytest.raises(DatabaseError, match="CONSTRAINT"):
        with database.transaction() as connection:
            connection.execute(statement)


def test_start_can_move_to_older_messages(database, channel):
    with database.transaction() as connection:
        connection.execute("UPDATE channel_progress SET first_message_id = 1")


def test_index_is_used_for_messages_that_are_due(database):
    plan = database.query("EXPLAIN QUERY PLAN SELECT id FROM message_issues WHERE next_attempt_at <= 'n'")
    assert "message_issues_due" in plan[0]["detail"]


# Channels

def test_channels(database, clock):
    add_channel(database, Channel(-1, "one", "One"), clock=clock)
    add_channel(database, Channel(-2), clock=clock)
    set_enabled(database, -1, False, clock=clock)
    add_channel(database, Channel(-1, "renamed", None), clock=clock)
    first, second = list_channels(database)
    assert (first.channel, first.enabled, first.last_message_id) == (Channel(-1, "renamed", None), False, None)
    assert [c.channel.telegram_id for c in list_channels(database, only_enabled=True)] == [-2]
    set_enabled(database, -1, True, clock=clock)
    assert len(list_channels(database, only_enabled=True)) == 2
    with pytest.raises(NotFound):
        set_enabled(database, -3, True)


# Pages

def page(*numbers, empty=(), after=None):
    return Page(tuple(Message(n, f"{FOLDER}{n}", posted_at=DAY) for n in numbers), tuple(empty), after=after)


@pytest.fixture
def save(database, channel, clock):
    def save(content, after=None):
        content = content if after is None else replace(content, after=after)
        return save_page(database, channel, content, run_id=1, clock=clock)

    return save


def test_page_and_position_are_saved_together(database, channel, save):
    text = f"{FOLDER}a https://example.com/ignored"
    saved = save(Page((Message(13, "no link"), Message(11, text, buttons=(Button("Enroll"),))), (12, 14)), after=10)
    assert (saved.last_message_id, saved.new_links, saved.new_discoveries) == (14, 1, 1)
    assert values(database, "SELECT telegram_message_id FROM messages") == [(11,)]
    assert values(database, "SELECT kind, source, position, run_id FROM message_issues") == [
        ("button_without_address", "button", 0, 1)
    ]
    assert values(database, "SELECT status FROM jobs") == [("discovered",)]
    assert values(database, "SELECT * FROM collection_results") == [(1, 1, 10, 14, 2, 1, 1, 1, None, None)]
    assert list_channels(database)[0].last_message_id == 14


def test_same_and_overlapping_pages_add_nothing_twice(database, save, clock):
    save(page(11, 12), after=10)
    before = content(database)
    assert save(page(11, 12), after=10).new_discoveries == 0
    assert content(database) == before
    clock.advance(60)
    assert save(page(12, 13), after=11).new_links == 1
    rows = content(database)
    assert [len(rows[name]) for name in ("messages", "links", "discoveries", "jobs")] == [3, 3, 3, 3]
    assert values(database, "SELECT messages_read, new_links FROM collection_results") == [(3, 3)]


def test_page_that_leaves_a_gap_is_refused(database, save):
    save(page(11), after=10)
    before = content(database)
    with pytest.raises(ValueError, match="follow"):
        save(page(20), after=12)
    assert content(database) == before


def test_page_with_an_entry_from_before_its_start_is_refused(database, save):
    """An answer that contradicts its own request cannot prove that nothing is missing."""
    before = content(database)
    for wrong in (page(10, 11), page(11, empty=(9,)), Page(unreadable_ids=(10,))):
        with pytest.raises(ValueError, match="before its own start"):
            save(wrong, after=10)
    assert content(database) == before


def test_message_that_appears_twice_in_a_page_is_counted_once(database, save):
    save(Page((Message(11, "https://example.com/a"),) * 2), after=10)
    save(Page((Message(11, "https://example.com/a"),)), after=10)
    assert values(database, "SELECT messages_read, links_ignored FROM collection_results") == [(1, 1)]


def test_older_copy_does_not_replace_a_newer_one(database, save):
    save(Page((Message(11, f"{FOLDER}new", buttons=(Button("Enroll"),), edited_at=DAY),)), after=10)
    before = content(database)
    for older in (None, DAY - timedelta(1)):
        save(Page((Message(11, f"{FOLDER}old", edited_at=older),)))
    assert content(database) == before


def test_messages_that_are_read_again_do_not_move_the_position(database, save):
    save(page(11), after=10)
    assert save(page(50)).last_message_id == 11
    assert values(database, "SELECT messages_read, through_message_id FROM collection_results") == [(1, 11)]


def test_page_with_only_empty_entries_moves_the_position(save):
    assert save(page(empty=(11, 12)), after=10).last_message_id == 12
    assert save(Page(), after=12).last_message_id == 12


def test_messages_before_the_chosen_start_are_left_out(database, save):
    save(page(9, 10, 11), after=8)
    assert values(database, "SELECT telegram_message_id FROM messages") == [(11,)]
    assert values(database, "SELECT messages_read FROM collection_results") == [(1,)]


def test_two_channels_with_the_same_message_number(database, save, clock):
    save(page(11), after=10)
    add_channel(database, Channel(-200), clock=clock)
    start_reading(database, -200, 11, clock=clock)
    second = save_page(database, -200, page(11, after=10), run_id=1, clock=clock)
    assert (second.new_links, second.new_discoveries) == (0, 1)
    rows = content(database)
    assert [len(rows[name]) for name in ("messages", "links", "discoveries", "jobs")] == [2, 1, 2, 1]


def test_start_is_set_only_once_and_is_required(database, channel, clock):
    assert start_reading(database, channel, 500, clock=clock) == 10
    add_channel(database, Channel(-200), clock=clock)
    with pytest.raises(NotFound, match="start"):
        save_page(database, -200, page(1, after=0), run_id=1)
    with pytest.raises(NotFound, match="number"):
        save_page(database, -300, page(1, after=0), run_id=1)


def test_edited_message(database, save):
    enroll = Button("Enroll")
    save(Page((Message(11, f"{FOLDER}a", buttons=(enroll,)),)), after=10)
    save(Page((Message(11, f"🎉 {FOLDER}a {FOLDER}b", edited_at=DAY),)))
    assert values(database, "SELECT position FROM discoveries ORDER BY id") == [(0,), (3,), (30,)]
    assert len(values(database, "SELECT id FROM jobs")) == 2
    assert values(database, "SELECT resolved_at IS NOT NULL FROM message_issues") == [(1,)]
    # The same edit time means that nothing changed since then.
    save(Page((Message(11, f"{FOLDER}c", edited_at=DAY),)))
    assert len(values(database, "SELECT id FROM links")) == 2
    # The problem comes back, and later all links disappear. What was found stays.
    save(Page((Message(11, buttons=(enroll,), edited_at=DAY + timedelta(1)),)))
    assert values(database, "SELECT resolved_at FROM message_issues") == [(None,)]
    save(Page((Message(11, edited_at=DAY + timedelta(2)),)))
    assert values(database, "SELECT resolved_at IS NOT NULL FROM message_issues") == [(1,)]
    assert len(values(database, "SELECT id FROM links")) == 2


def test_crash_at_any_moment_never_moves_the_position_without_the_links(
    path, database, channel, clock, crash_at_every_statement
):
    database.close()
    before = {}

    def prepare():
        with Database.open(path) as opened:
            before.update(content(opened))

    def check(finished):
        with Database.open(path) as opened:
            assert opened.problems() == []
            if not finished:
                assert content(opened) == before
                return
            assert values(opened, "SELECT last_message_id FROM channel_progress") == [(14,)]
            assert [len(content(opened)[n]) for n in ("messages", "links", "jobs", "message_issues")] == [2, 1, 1, 1]

    assert crash_at_every_statement("page", path, prepare, check) >= 10


# Messages that cannot be read

BAD = Message(12, FOLDER, posted_at=datetime(2026, 1, 1))  # a time without a time zone
NEGATIVE = Message(12, FOLDER, links=(TextLink(-1, 5, FOLDER),))


@pytest.mark.parametrize("bad", [BAD, NEGATIVE])
def test_unreadable_message_does_not_stop_the_others(database, channel, save, clock, bad):
    saved = save(Page((*page(11, 13).messages, bad)), after=10)
    assert (saved.last_message_id, saved.new_links) == (13, 2)
    assert values(database, "SELECT kind, source, reason, failure_count FROM message_issues") == [
        ("unreadable_message", "message", "ValueError", 1)
    ]
    assert messages_to_retry(database, channel, clock=clock) == []
    clock.advance(RETRY_AFTER.total_seconds())
    assert messages_to_retry(database, channel, clock=clock) == [12]
    assert save(page(12)).new_links == 1
    assert messages_to_retry(database, channel, clock=clock) == []
    assert values(database, "SELECT resolved_at IS NOT NULL FROM message_issues") == [(1,)]


def test_attempts_are_limited(database, channel, save, clock):
    for number in range(1, MAX_FAILURES + 3):
        save(Page((BAD,)))
        save(Page((BAD,)))  # too early, so it does not count
        assert values(database, "SELECT failure_count FROM message_issues") == [(min(number, MAX_FAILURES),)]
        clock.advance(RETRY_AFTER.total_seconds())
        assert messages_to_retry(database, channel, clock=clock) == ([12] if number < MAX_FAILURES else [])
    save(page(12))  # it can still be saved when it is read for another reason
    save(Page((BAD,)))  # a new problem starts again at 1
    assert values(database, "SELECT failure_count, next_attempt_at IS NULL FROM message_issues") == [(1, 0)]


def test_deleted_message_needs_no_other_attempt(database, channel, save, clock):
    save(Page((BAD,)), after=10)
    clock.advance(RETRY_AFTER.total_seconds())
    save(page(empty=(12,)))
    assert messages_to_retry(database, channel, clock=clock) == []


def test_unreadable_message_that_is_also_listed_as_deleted_is_tried_again(database, channel, save, clock):
    save(Page((BAD,), (12,)), after=10)
    clock.advance(RETRY_AFTER.total_seconds())
    assert messages_to_retry(database, channel, clock=clock) == [12]


def test_message_that_the_client_could_not_convert(database, channel, save, clock):
    saved = save(Page(page(11, 14).messages, unreadable_ids=(12, 13)), after=10)
    assert (saved.last_message_id, saved.new_links) == (14, 2)
    clock.advance(RETRY_AFTER.total_seconds())
    assert messages_to_retry(database, channel, clock=clock) == [12, 13]
    save(Page(page(12).messages, unreadable_ids=(13,)))
    assert values(database, "SELECT telegram_message_id, failure_count, resolved_at IS NULL FROM message_issues") == [
        (12, 1, 0), (13, 2, 1),
    ]
    assert values(database, "SELECT messages_read FROM collection_results") == [(4,)]


def test_unexpected_error_keeps_private_text_out(database, save, monkeypatch):
    def fail(_message):
        raise RuntimeError("private text")

    monkeypatch.setattr(collection, "extract_links", fail)
    assert save(page(11), after=10).last_message_id == 11
    assert values(database, "SELECT reason FROM message_issues") == [("RuntimeError",)]


# Results and waits

def test_result_of_a_channel(database, channel, save, clock):
    save(page(11), after=10)
    finish_channel(database, channel, ChannelOutcome.CAUGHT_UP, run_id=1, clock=clock)
    assert values(database, "SELECT new_links, outcome, reason FROM collection_results") == [(1, "caught_up", None)]
    assert list_channels(database)[0].caught_up_at == "2026-01-01T00:00:00.000000Z"


def test_result_of_a_channel_that_failed_before_the_first_page(database, channel, clock):
    add_channel(database, Channel(-200), clock=clock)
    for number in (channel, -200):
        finish_channel(database, number, ChannelOutcome.FAILED, run_id=1, reason="private", clock=clock)
    assert values(
        database,
        "SELECT after_message_id, through_message_id, outcome, reason FROM collection_results ORDER BY channel_id",
    ) == [(10, 10, "failed", "private"), (0, 0, "failed", "private")]
    assert [c.caught_up_at for c in list_channels(database)] == [None, None]


@pytest.mark.parametrize("ahead", [1, 3600, 86400, 3650 * 86400])
def test_wait_that_was_saved_with_a_wrong_clock_ends(database, clock, path, ahead):
    """F-08: the clock was ahead, Telegram asked for 100 seconds, then the clock was corrected."""
    right = clock.now
    clock.advance(ahead)
    save_wait(database, Request.HISTORY, clock.now + timedelta(seconds=100), clock=clock)
    clock.now = right
    until = right + timedelta(seconds=100)  # the whole wait begins again
    assert waiting_until(database, Request.HISTORY, clock=clock) == until
    clock.advance(99)
    with Database.open(path) as again:  # after a new start of the program
        assert waiting_until(again, Request.HISTORY, clock=clock) == until
    clock.advance(1)
    assert waiting_until(database, Request.HISTORY, clock=clock) is None


@pytest.mark.parametrize("restart", [False, True], ids=["same process", "new start"])
@pytest.mark.parametrize(("ahead", "elapsed", "altogether"), [
    pytest.param(3600, 500, 1100, id="the whole wait begins again"),
    pytest.param(3650 * 86400, 500, 1100, id="ten years ahead"),
    pytest.param(501, 500, 1100, id="saved one second after now"),
    pytest.param(500, 500, 1100, id="saved at this moment"),
    pytest.param(499, 500, 1099, id="only its end is moved"),
    pytest.param(30, 500, 630, id="a small correction"),
    pytest.param(0, 500, 600, id="no correction"),
    pytest.param(-300, 200, 300, id="clock set forward: ends early"),
])
def test_wait_of_600_seconds_after_the_clock_was_corrected(
    database, clock, path, ahead, elapsed, altogether, restart
):
    """Nobody can know how much of the wait is over. So it can take longer than Telegram asked for."""
    begin = clock.now
    clock.advance(ahead)
    save_wait(database, Request.HISTORY, clock.now + timedelta(seconds=600), clock=clock)
    clock.now = begin + timedelta(seconds=elapsed)
    until = begin + timedelta(seconds=altogether)

    def ask():
        if not restart:
            return waiting_until(database, Request.HISTORY, clock=clock)
        with Database.open(path) as again:
            return waiting_until(again, Request.HISTORY, clock=clock)

    assert ask() == until
    clock.now = until - timedelta(seconds=1)
    assert ask() == until  # asking again does not make it longer
    clock.now = until
    assert ask() is None


def test_each_correction_backwards_begins_the_wait_again(database, clock):
    save_wait(database, Request.HISTORY, clock.now + timedelta(seconds=600), clock=clock)
    for _ in range(3):
        clock.advance(500)
        assert waiting_until(database, Request.HISTORY, clock=clock) == clock.now + timedelta(seconds=100)
        clock.advance(-86400)
        assert waiting_until(database, Request.HISTORY, clock=clock) == clock.now + timedelta(seconds=600)


def test_new_wait_replaces_one_from_a_wrong_clock(database, clock):
    right = clock.now
    clock.advance(3650 * 86400)
    save_wait(database, Request.HISTORY, clock.now + timedelta(seconds=10), clock=clock)
    clock.now = right
    save_wait(database, Request.HISTORY, right + timedelta(seconds=50), clock=clock)
    assert waiting_until(database, Request.HISTORY, clock=clock) == right + timedelta(seconds=50)
    save_wait(database, Request.HISTORY, right + timedelta(seconds=20), clock=clock)
    assert waiting_until(database, Request.HISTORY, clock=clock) == right + timedelta(seconds=50)


def test_wait_does_not_depend_on_the_time_zone(database, clock):
    until = clock.now + timedelta(seconds=100)
    save_wait(database, Request.HISTORY, until, clock=clock)
    for hours in (-12, 5.5, 14):
        def local(zone=timezone(timedelta(hours=hours))):
            return clock.now.astimezone(zone)
        assert waiting_until(database, Request.HISTORY, clock=local) == until
    assert [tuple(r) for r in database.query("SELECT wait_until, recorded_at FROM telegram_waits")] == [
        (to_text(until), to_text(clock.now)),
    ]


def test_waiting_time(database, clock):
    def wait(seconds):
        save_wait(database, Request.HISTORY, clock.now + timedelta(seconds=seconds), clock=clock)

    assert waiting_until(database, Request.HISTORY, clock=clock) is None
    wait(100)
    wait(50)
    assert waiting_until(database, Request.HISTORY, clock=clock) == clock.now + timedelta(seconds=100)
    assert waiting_until(database, Request.SIGN_IN, clock=clock) is None
    clock.advance(100)
    assert waiting_until(database, Request.HISTORY, clock=clock) is None
    wait(5)
    assert waiting_until(database, Request.HISTORY, clock=clock) == clock.now + timedelta(seconds=5)
