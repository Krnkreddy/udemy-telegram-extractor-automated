"""Migration 3, and the configured sources. Telegram is simulated without Telethon here."""

import sqlite3
from contextlib import closing
from datetime import timedelta

import pytest

from test_app_collection import content, fill, schema, version
from udemy_app.clock import to_text
from udemy_app.domain.status import SourceStatus
from udemy_app.domain.telegram import Channel, Finding, Message, Page
from udemy_app.errors import DatabaseError, InvalidValue, NotFound, SchemaOutdated, SchemaTooNew
from udemy_app.services.channels import add_channel, list_channels
from udemy_app.services.collection import Request, save_page, save_wait, start_reading
from udemy_app.services.runs import RunKind, start_run
from udemy_app.services.sources import (
    DEFAULT_SOURCES, add_source, check_sources, configure_sources, find_source, forget_checks, list_sources,
    record_finding,
)
from udemy_app.storage.backup import initialize_safely, rehearse_restore, validate_backup
from udemy_app.storage.database import Database
from udemy_app.storage.migrations import MIGRATIONS, Migration
from udemy_app.telegram.gateway import (
    AccountLimited, ConnectionLost, IncompleteAnswer, NotSignedIn, RateLimited, WrongClock,
)

VERSION_2 = MIGRATIONS[:2]
S = SourceStatus
ONE, TWO = Channel(-1001, "coursefolder", "One"), Channel(-1002, "Udemy4U", "Two")


def good(channel, access=7):
    return Finding(S.ACCESSIBLE, "member", channel, access)


# Migration 3

def fill_2(path, clock):
    """A version 2 database with rows in every table."""
    fill(path, clock)
    with Database.initialize(path, clock=clock, migrations=VERSION_2) as database:
        run = start_run(database, RunKind.COLLECT, clock=clock)
        start_reading(database, -100, 1, clock=clock)
        page = Page((Message(1, "https://user@coursefolder.net/x"),), unreadable_ids=(2,), after=0)
        save_page(database, -100, page, run_id=run, clock=clock)
        save_wait(database, Request.RESOLVE, clock() + timedelta(hours=1), clock=clock)
        with database.transaction() as connection:
            connection.execute(
                "INSERT INTO collection_results (run_id, channel_id, after_message_id, through_message_id)"
                " SELECT ?, id, 0, 2 FROM channels WHERE 1 ON CONFLICT DO NOTHING", (run,),
            )
        return content(database), schema(database)


def test_earlier_migrations_are_frozen():
    assert [m.version for m in MIGRATIONS] == [1, 2, 3]
    assert [m.checksum for m in VERSION_2] == [
        "262c36398829a686be4a28a7f19d3aff54fb410bc5f7f5be6a505efedf7c7874",
        "cf8e147a20441aabcd3c1dc780cb8ed0d1a07fae2b6dbc4b87d0acfcc7db4265",
    ]


def test_upgrade_from_version_2_keeps_every_row(path, tmp_path, clock):
    rows, objects = fill_2(path, clock)
    assert all(rows.values()), "every version 2 table must hold data"
    with pytest.raises(SchemaOutdated):
        Database.open(path)
    database, saved = initialize_safely(path, tmp_path / "backups", clock=clock)
    with database:
        after = content(database)
        assert after.pop("schema_migrations")[:2] == rows.pop("schema_migrations") and after.pop("sources") == []
        assert after == rows and schema(database) >= objects
        assert {row[:2] for row in schema(database) - objects if row[3]} == {("table", "sources")}
        assert database.schema_version() == 3 and database.problems() == []
    assert saved.schema_version == 2 and validate_backup(saved.path).schema_version == 2
    assert rehearse_restore(saved.path).schema_version == 3


def test_way_back_is_the_backup_of_the_update(path, tmp_path, clock):
    """Migrations cannot be undone in place. The automatic backup still opens as version 2 with every row."""
    rows, objects = fill_2(path, clock)
    database, saved = initialize_safely(path, tmp_path / "backups", clock=clock)
    database.close()
    with pytest.raises(SchemaTooNew):  # an older application refuses the new file instead of damaging it
        Database.initialize(path, migrations=VERSION_2)
    with Database.initialize(saved.path, migrations=VERSION_2) as restored:
        assert (content(restored), schema(restored)) == (rows, objects)


def test_new_and_upgraded_databases_are_the_same(path, tmp_path, clock):
    fill_2(path, clock)
    with Database.initialize(path) as upgraded, Database.initialize(tmp_path / "new.sqlite3") as new:
        assert schema(upgraded) == schema(new)


@pytest.mark.parametrize("count", range(len(MIGRATIONS[2].statements) + 1))
def test_failed_upgrade_changes_nothing(path, clock, count):
    before = fill_2(path, clock)
    broken = Migration(3, "telegram sources", (*MIGRATIONS[2].statements[:count], "CREATE TABLE links (id INTEGER)"))
    with pytest.raises(DatabaseError):
        Database.initialize(path, migrations=(*VERSION_2, broken))
    with Database.initialize(path, migrations=VERSION_2) as database:
        assert (content(database), schema(database)) == before


def test_crash_at_any_moment_of_the_upgrade(path, clock, crash_at_every_statement):
    def prepare():
        for file in path.parent.glob(f"{path.name}*"):
            file.unlink()
        prepare.before = fill_2(path, clock)

    def check(finished):
        if not finished and version(path) == 2:
            with Database.initialize(path, migrations=VERSION_2) as database:
                assert (content(database), schema(database)) == prepare.before
        with Database.initialize(path) as database:
            assert database.schema_version() == 3 and database.problems() == []
            assert content(database)["links"] == prepare.before[0]["links"]

    assert crash_at_every_statement("migrate", path, prepare, check) >= len(MIGRATIONS[2].statements)


@pytest.mark.parametrize("values", [
    "('', NULL, 'unchecked', NULL)", "(NULL, NULL, 'unchecked', NULL)", "('b', NULL, 'unknown', 'n')",
    "('b', NULL, 'accessible', 'n')", "('b', 1, 'accessible', NULL)", "('b', NULL, 'unchecked', 'n')",
    "('b', 99, 'accessible', 'n')", "('B-Name', NULL, 'unchecked', NULL)", "('b', 2, 'accessible', 'n')",
])
def test_database_refuses_contradictions(database, clock, values):
    add_channel(database, ONE, clock=clock)
    add_channel(database, TWO, clock=clock)
    insert = "INSERT INTO sources (name, channel_id, status, checked_at, created_at, updated_at) SELECT *, 'n', 'n' FROM"
    for row in ("('b-name', NULL, 'unchecked', NULL)", "('linked', 2, 'inaccessible', 'n')"):
        database.query(f"{insert} (VALUES {row})")
    with pytest.raises(DatabaseError):
        database.query(f"{insert} (VALUES {values})")
    assert len(list_sources(database)) == 2 and database.problems() == []


# The sources

@pytest.fixture
def sources(database, clock):
    configure_sources(database, clock=clock)
    return database


@pytest.fixture
def access():
    return {}


def test_the_six_sources(sources, clock):
    assert [s.name for s in list_sources(sources)] == [
        "@Free_open_source_knowledge_group", "@coursefolder", "@Udemy4U", "@Udemy4", "@discudemy_com", "@udemyzap",
    ] == list(DEFAULT_SOURCES)
    assert all((s.status, s.channel, s.checked_at) == (S.UNCHECKED, None, None) for s in list_sources(sources))
    configure_sources(sources, clock=clock)
    assert len(list_sources(sources)) == 6


def test_configured_sources_are_not_added_again(database):
    add_source(database, "Private group")
    configure_sources(database)
    assert [s.name for s in list_sources(database)] == ["Private group"]


def test_names_are_unique_in_any_case(sources):
    for name in ("@UDEMY4U", "@udemy4u", " @Udemy4U "):
        with pytest.raises(InvalidValue):
            add_source(sources, name)
    assert find_source(sources, "@UDEMY4u").name == "@Udemy4U"
    assert find_source(sources, "udemy4").name == "@Udemy4"  # PowerShell removes an @ that is not quoted
    assert find_source(sources, "Udemy") is None
    assert add_source(sources, "udemy4").username is None and find_source(sources, "udemy4").name == "udemy4"


@pytest.mark.parametrize("name", ["", "  ", "x" * 65, "a\nb", "a\x1b[2J", "a\u202eb"])
def test_names_that_are_not_allowed(sources, name):
    with pytest.raises(InvalidValue):
        add_source(sources, name)


def test_finding_is_saved_with_its_access_value_first(sources, clock, access):
    clock.advance(60)
    source = record_finding(sources, "@coursefolder", good(ONE), access.__setitem__, clock=clock)
    assert (source.status, source.reason, source.channel) == (S.ACCESSIBLE, "member", ONE)
    assert source.checked_at == to_text(clock()) and access == {-1001: 7}
    assert [c.channel for c in list_channels(sources)] == [ONE]
    with pytest.raises(NotFound):
        record_finding(sources, "@unknown", good(TWO), access.__setitem__)


def test_source_is_not_accessible_if_its_access_value_was_not_saved(sources):
    def fail(_number, _value):
        raise InvalidValue("the disk is full")

    with pytest.raises(InvalidValue):
        record_finding(sources, "@coursefolder", good(ONE), fail)
    source = find_source(sources, "@coursefolder")
    assert source.status is S.UNCHECKED and source.channel is None


def test_later_failure_keeps_the_number(sources, access):
    record_finding(sources, "@coursefolder", good(ONE), access.__setitem__)
    source = record_finding(sources, "@coursefolder", Finding(S.MEMBERSHIP_REQUIRED, "private"), access.__setitem__)
    assert (source.status, source.reason, source.channel) == (S.MEMBERSHIP_REQUIRED, "private", ONE)


def test_source_never_changes_to_another_channel_by_itself(sources, access):
    record_finding(sources, "@coursefolder", good(ONE), access.__setitem__)
    source = record_finding(sources, "@coursefolder", good(TWO), access.__setitem__)
    assert (source.status, source.reason, source.channel) == (S.RESOLUTION_ERROR, "other_channel", ONE)
    assert access == {-1001: 7} and len(list_channels(sources)) == 1
    source = record_finding(sources, "@coursefolder", good(TWO), access.__setitem__, replace=True)
    assert (source.status, source.channel) == (S.ACCESSIBLE, TWO)


def test_two_sources_cannot_have_the_same_channel(sources, access):
    record_finding(sources, "@coursefolder", good(ONE), access.__setitem__)
    for replace in (False, True):
        source = record_finding(sources, "@Udemy4U", good(ONE, 8), access.__setitem__, replace=replace)
        assert (source.status, source.reason, source.channel) == (S.RESOLUTION_ERROR, "duplicate", None)
    assert access == {-1001: 7} and find_source(sources, "@coursefolder").status is S.ACCESSIBLE


def test_changed_name_and_title_are_saved(sources, access):
    record_finding(sources, "@coursefolder", good(ONE), access.__setitem__)
    renamed = Channel(-1001, None, "New title")
    source = record_finding(sources, "@coursefolder", good(renamed), access.__setitem__)
    assert source.channel == renamed and source.name == "@coursefolder"


def test_checks_are_forgotten_but_not_the_numbers(sources, clock, access):
    record_finding(sources, "@coursefolder", good(ONE), access.__setitem__)
    clock.advance(5)
    forget_checks(sources, "new_sign_in", clock=clock)
    for source in list_sources(sources):
        assert (source.status, source.reason, source.checked_at) == (S.UNCHECKED, "new_sign_in", None)
    assert find_source(sources, "@coursefolder").channel == ONE


# The check of all sources

class FakeFinder:
    def __init__(self, **answers):
        self.answers = answers
        self.asked = []
        self.wrong_clock = False

    def find(self, username, number):
        self.asked.append((username, number))
        answer = self.answers.get(username, Finding(S.RESOLUTION_ERROR, "unused_name"))
        if isinstance(answer, (Exception, type)):
            raise answer
        return answer

    def check_time(self, _moment):
        if self.wrong_clock:
            raise WrongClock


@pytest.fixture
def check(sources, clock, access):
    def check(finder):
        check.pauses = []
        return check_sources(sources, finder, access.__setitem__, clock=clock, sleep=check.pauses.append)

    return check


def all_good():
    names = [name[1:] for name in DEFAULT_SOURCES]
    return FakeFinder(**{name: good(Channel(-1000 - n, name, name)) for n, name in enumerate(names)})


def test_all_sources_are_accessible(check, clock, access):
    finder = all_good()
    report = check(finder)
    assert report.complete and len(report.checked) == 6 and report.not_checked == () and report.reason is None
    assert finder.asked == [(name[1:], None) for name in DEFAULT_SOURCES] and len(access) == 6
    assert check.pauses == [1.0] * 5
    check(finder)
    assert finder.asked[6:] == [(name[1:], -1000 - n) for n, name in enumerate(DEFAULT_SOURCES)]  # now by number too


@pytest.mark.parametrize("version_2", [True, False])
def test_known_channel_keeps_its_name_when_somebody_else_takes_it(path, tmp_path, clock, version_2):
    """Also after an update from version 2, where the channels were saved without sources."""
    with Database.initialize(path, clock=clock, migrations=VERSION_2 if version_2 else MIGRATIONS) as database:
        add_channel(database, Channel(-5001, "CourseFolder", "Old"), clock=clock)
    database, _ = initialize_safely(path, tmp_path / "backups", clock=clock)
    with database:
        configure_sources(database, clock=clock)
        finder, access = all_good(), {}
        check_sources(database, finder, access.__setitem__, clock=clock, sleep=lambda _seconds: None)
        assert finder.asked[:3] == [(DEFAULT_SOURCES[0][1:], None), ("coursefolder", -5001), ("Udemy4U", None)]


def test_user_decides_if_several_known_channels_have_had_the_name(check, sources, clock, access):
    add_channel(sources, Channel(-5001, "coursefolder", "Old"), clock=clock)
    add_channel(sources, Channel(-5002, "CourseFolder", "New"), clock=clock)
    finder = all_good()
    report = check(finder)
    assert [(s.name, s.reason) for s in report.checked if s.status is not S.ACCESSIBLE] == [
        ("@coursefolder", "not_linked")]
    assert "coursefolder" not in dict(finder.asked) and len(report.checked) == 6
    chosen = Channel(-5001, "coursefolder", "Old")
    record_finding(sources, "@coursefolder", good(chosen), access.__setitem__, clock=clock)
    finder.answers["coursefolder"] = good(chosen)
    assert check(finder).complete and finder.asked[-5] == ("coursefolder", -5001)


def test_private_source_has_no_name_to_look_for(check, sources, clock):
    add_source(sources, "coursefolder", clock=clock)
    add_channel(sources, Channel(-5001, None, "No name"), clock=clock)
    assert check(all_good()).checked[-1].reason == "not_linked"


def test_one_problem_is_not_hidden_by_the_others(check, sources):
    finder = all_good()
    finder.answers["Udemy4U"] = Finding(S.MEMBERSHIP_REQUIRED, "private")
    report = check(finder)
    assert not report.complete and len(report.checked) == 6
    assert [s.name for s in report.checked if s.status is not S.ACCESSIBLE] == ["@Udemy4U"]
    assert report.checked == tuple(list_sources(sources))


def test_unclear_answer_is_a_resolution_error_of_one_source(check):
    finder = all_good()
    finder.answers["coursefolder"] = IncompleteAnswer
    report = check(finder)
    assert [(s.status, s.reason) for s in report.checked][1] == (S.RESOLUTION_ERROR, "incomplete_answer")
    assert len(report.checked) == 6 and not report.complete


@pytest.mark.parametrize("error", [ConnectionLost(), NotSignedIn(), AccountLimited(), KeyboardInterrupt])
def test_early_end_names_every_source_that_was_not_checked(check, sources, clock, error):
    check(all_good())
    earlier = list_sources(sources)
    clock.advance(3600)
    finder = all_good()
    finder.answers["Udemy4"] = error
    report = check(finder)
    assert [s.name for s in report.checked] == list(DEFAULT_SOURCES[:3])
    assert report.not_checked == tuple(earlier[3:])  # with the old result and its old time
    assert list_sources(sources)[3:] == earlier[3:] and not report.complete
    assert report.reason == getattr(error, "reason", "stopped") and len(finder.asked) == 4


def test_wait_ends_the_check_and_is_respected_later(check, clock):
    finder = all_good()
    finder.answers["coursefolder"] = RateLimited(600)
    report = check(finder)
    assert (len(report.checked), len(report.not_checked), report.reason) == (1, 5, "rate_limited")
    assert report.wait_until == clock() + timedelta(seconds=600) and len(finder.asked) == 2
    clock.advance(599)
    again = all_good()
    report = check(again)
    assert again.asked == [] and len(report.not_checked) == 6 and not report.complete
    clock.advance(2)
    assert check(again).complete


@pytest.mark.parametrize("request_kind", [Request.HISTORY, Request.MESSAGES, Request.RESOLVE])
def test_waits_of_the_collection_apply_too(check, sources, clock, request_kind):
    save_wait(sources, request_kind, clock() + timedelta(hours=1), clock=clock)
    finder = all_good()
    assert check(finder).reason == "rate_limited" and finder.asked == []


def test_wrong_clock_saves_nothing(check, sources):
    finder = all_good()
    finder.wrong_clock = True
    report = check(finder)
    assert (report.checked, report.reason) == ((), "wrong_clock")
    assert all(s.status is S.UNCHECKED for s in list_sources(sources))


def test_label_is_never_searched_for(check, sources, access):
    add_source(sources, "My private group")
    finder = all_good()
    report = check(finder)
    assert (report.checked[6].status, report.checked[6].reason) == (S.RESOLUTION_ERROR, "not_linked")
    assert len(finder.asked) == 6
    private = Channel(-1999, None, "Private")
    record_finding(sources, "My private group", good(private), access.__setitem__)
    finder.answers[None] = good(private)
    assert check(finder).complete and finder.asked[-1] == (None, -1999)


def test_no_sources_are_not_a_success(database, clock):
    report = check_sources(database, FakeFinder(), lambda *_: None, clock=clock)
    assert report.checked == () and not report.complete


def test_access_values_are_not_in_the_database(sources, tmp_path):
    from udemy_app.storage.backup import create_backup
    value = 8765432187654321
    record_finding(sources, "@coursefolder", good(ONE, value), lambda *_: None)
    saved = create_backup(sources, tmp_path / "backups")
    for file in (sources.path, sources.path.with_name(sources.path.name + "-wal"), saved.path):
        data = file.read_bytes() if file.exists() else b""
        assert str(value).encode() not in data and value.to_bytes(8, "big") not in data
    with closing(sqlite3.connect(saved.path)) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(sources)")}
    assert columns == {"id", "name", "channel_id", "status", "reason", "checked_at", "created_at", "updated_at"}
    assert str(value) not in repr(good(ONE, value))
