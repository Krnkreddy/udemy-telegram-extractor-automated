"""The collection of the configured sources with a simulated Telegram. Nothing uses the network."""

import errno
from datetime import timedelta

import pytest

from fake_telegram import DELETED, UNREADABLE, FakeTelegram, message
from udemy_app.domain.status import SourceStatus
from udemy_app.domain.telegram import Channel, Finding, Page
from udemy_app.errors import DatabaseBusy, DatabaseError, InvalidValue
from udemy_app.services import collector
from udemy_app.services.channels import add_channel, list_channels, set_enabled
from udemy_app.services.collection import MAX_FAILURES, RETRY_AFTER, Request, save_wait
from udemy_app.services.discovery import SourceMessage, record_message
from udemy_app.services.source_collection import choose_sources, collect_sources
from udemy_app.services.sources import (
    DEFAULT_SOURCES, add_source, configure_sources, forget_checks, list_sources, record_finding,
)
from udemy_app.storage.database import Database
from udemy_app.telegram.gateway import (
    Cause, ChannelUnavailable, ConnectionLost, IncompleteAnswer, NotSignedIn, RateLimited,
)

NUMBERS = {name: -n for n, name in enumerate(DEFAULT_SOURCES, 1)}
FIRST, SECOND, THIRD = DEFAULT_SOURCES[:3]
DONE = ("completed", None)


def channel_of(name):
    return Channel(NUMBERS[name], name[1:], f"Title of {name}")


def find(database, clock, name, status="accessible", reason="member"):
    finding = Finding(SourceStatus(status), reason, channel_of(name) if status == "accessible" else None)
    return record_finding(database, name, finding, lambda *_access: None, clock=clock)


@pytest.fixture
def telegram():
    return FakeTelegram()


@pytest.fixture
def sources(database, clock, telegram):
    """All six sources were checked, and each has two messages."""
    configure_sources(database, clock=clock)
    for name, number in NUMBERS.items():
        find(database, clock, name)
        telegram.add(channel_of(name), *(message(n, f"https://coursefolder.net/{-number}-{n}") for n in (1, 2)))
    return list(DEFAULT_SOURCES)


@pytest.fixture
def run(database, telegram, clock, monkeypatch):
    monkeypatch.setattr(collector, "PAGE_SIZE", 3)

    def run(*names, **options):
        return collect_sources(
            database, telegram, choose_sources(database, names), clock=clock, sleep=clock.advance, **options
        )

    return run


def results(report):
    return {result.source.name: (str(result.outcome), result.reason) for result in report.results}


def saved(database, name=FIRST):
    return [row[0] for row in database.query(
        "SELECT telegram_message_id FROM messages JOIN channels c ON c.id = channel_id WHERE telegram_id = ?"
        " ORDER BY 1", (NUMBERS[name],),
    )]


def position(database, name=FIRST):
    return {c.channel.telegram_id: c.last_message_id for c in list_channels(database)}[NUMBERS[name]]


def run_outcomes(database):
    return [row[0] for row in database.query("SELECT outcome FROM runs ORDER BY id")]


def counted(database, table):
    return database.query(f"SELECT count(*) FROM {table}")[0][0]


def fill(telegram, count, name=FIRST, **others):
    telegram.add(channel_of(name), *(message(n) for n in range(1, count + 1)), **others)


def fail(telegram, number, error, request="newest_page"):
    """Requests of this kind fail for one channel."""
    earlier = telegram.before

    def before(name, count):
        if earlier:
            earlier(name, count)
        if telegram.requests[-1][:2] == (request, number):
            raise error

    telegram.before = before


# Which sources

def test_all_six_sources(database, run, telegram, sources):
    report = run()
    assert report.successful and (report.reason, report.wait_until) == (None, None)
    assert results(report) == dict.fromkeys(DEFAULT_SOURCES, DONE)
    assert list(results(report)) == list(DEFAULT_SOURCES)
    assert [(r.report.counts.read, r.report.counts.new_links) for r in report.results] == [(2, 2)] * 6
    assert run_outcomes(database) == ["completed"]
    rows = database.query(
        "SELECT telegram_id, telegram_message_id, original_url FROM discoveries JOIN messages m ON m.id = message_id"
        " JOIN channels c ON c.id = channel_id"
    )
    assert len(rows) == 12  # each link belongs to the source that it was posted in
    assert all(url == f"https://coursefolder.net/{-channel}-{number}" for channel, number, url in rows)


@pytest.mark.parametrize("name", [SECOND, SECOND[1:], SECOND.upper()])
def test_single_source(run, telegram, sources, name):
    report = run(name)
    assert report.successful and results(report) == {SECOND: DONE}
    assert {request[1] for request in telegram.requests} == {NUMBERS[SECOND]}


def test_some_sources_and_one_of_them_twice(run, telegram, sources):
    report = run(THIRD, FIRST, FIRST[1:], THIRD)
    assert report.successful and list(results(report)) == [FIRST, THIRD]
    assert telegram.names().count("find_channel") == 2


def test_unknown_source_ends_before_any_request(database, run, telegram, sources):
    with pytest.raises(InvalidValue, match="no source"):
        run(FIRST, "@unknown")
    assert telegram.requests == [] and run_outcomes(database) == []


def test_no_configured_sources(run, telegram):
    with pytest.raises(InvalidValue, match="init"):
        run()
    assert telegram.requests == []


def test_same_source_cannot_be_configured_twice(database, clock, run, telegram, sources):
    with pytest.raises(InvalidValue):
        add_source(database, FIRST.upper(), clock=clock)
    with pytest.raises(DatabaseError):
        with database.transaction() as connection:
            connection.execute("UPDATE sources SET channel_id = (SELECT channel_id FROM sources WHERE name = ?)"
                               " WHERE name = ?", (FIRST, SECOND))
    add_source(database, "Second name of the same channel", clock=clock)
    duplicate = Finding(SourceStatus.ACCESSIBLE, "member", channel_of(FIRST))
    record_finding(database, "Second name of the same channel", duplicate, lambda *_access: None, clock=clock)
    report = run()
    assert not report.successful
    assert results(report)["Second name of the same channel"] == ("resolution_error", "duplicate")
    assert telegram.requests.count(("find_channel", NUMBERS[FIRST])) == 1


@pytest.mark.parametrize(("status", "reason", "outcome"), [
    ("membership_required", "private", "membership_required"), ("inaccessible", "banned", "inaccessible"),
    ("resolution_error", "unused_name", "resolution_error"),
])
def test_source_that_the_last_check_could_not_read(database, clock, run, telegram, sources, status, reason, outcome):
    find(database, clock, SECOND, status, reason)
    report = run()
    assert not report.successful and run_outcomes(database) == ["failed"]
    assert results(report) == {**dict.fromkeys(DEFAULT_SOURCES, DONE), SECOND: (outcome, reason)}
    assert NUMBERS[SECOND] not in {request[1] for request in telegram.requests}
    assert [s.status for s in list_sources(database)].count(SourceStatus.ACCESSIBLE) == 5


def test_unchecked_sources_are_not_attempted(database, clock, run, telegram):
    configure_sources(database, clock=clock)
    assert results(run()) == dict.fromkeys(DEFAULT_SOURCES, ("not_attempted", "unchecked"))
    forget_checks(database, "new_sign_in", clock=clock)
    report = run(FIRST)
    assert results(report) == {FIRST: ("not_attempted", "new_sign_in")} and not report.successful
    assert telegram.requests == [] and run_outcomes(database) == []


def test_disabled_source_is_skipped(database, clock, run, telegram, sources):
    set_enabled(database, NUMBERS[SECOND], False, clock=clock)
    report = run()
    assert results(report)[SECOND] == ("skipped", "disabled") and not report.successful
    assert NUMBERS[SECOND] not in {request[1] for request in telegram.requests}
    assert not run(SECOND).successful


def test_channels_that_belong_to_no_source_are_not_read(database, clock, run, telegram, sources):
    add_channel(database, Channel(-99, "old"), clock=clock)
    telegram.add(Channel(-99, "old"), message(1))
    assert run().successful and -99 not in {request[1] for request in telegram.requests}


# One source

def test_empty_source(database, run, telegram, sources):
    telegram.add(channel_of(FIRST))
    report = run(FIRST)
    assert report.successful and results(report) == {FIRST: ("no_new_messages", None)}
    assert counted(database, "messages") == 0


@pytest.mark.parametrize("count", [1, 3, 4, 10])
def test_messages_on_one_or_more_pages(database, run, telegram, sources, count):
    fill(telegram, count)
    report = run(FIRST)
    (result,) = report.results
    assert report.successful and result.report.counts.read == count and result.report.after == count
    assert saved(database) == list(range(1, count + 1)) and position(database) == count


def test_gaps_between_the_numbers(database, run, telegram, sources):
    telegram.add(channel_of(FIRST), *(message(n) for n in (2, 3, 50, 51, 900)), n4=DELETED, n5=DELETED)
    assert run(FIRST).successful and saved(database) == [2, 3, 50, 51, 900]


def test_second_run_finds_nothing_new(database, run, telegram, sources):
    fill(telegram, 7)
    run(FIRST)
    counts = [counted(database, table) for table in ("messages", "links", "discoveries", "jobs")]
    report = run(FIRST)
    (result,) = report.results
    assert report.successful and results(report) == {FIRST: ("no_new_messages", None)}
    assert (result.report.counts.read, result.report.counts.repeated, result.report.counts.new_links) == (0, 3, 0)
    assert result.report.before == result.report.after == 7
    assert [counted(database, table) for table in ("messages", "links", "discoveries", "jobs")] == counts


def test_message_that_was_known_before_the_first_collection_counts_once(database, run, telegram, clock, sources):
    record_message(database, SourceMessage(NUMBERS[FIRST], 2), [], clock=clock)
    (result,) = run(FIRST).results
    assert (result.report.counts.read, result.report.counts.repeated) == (2, 0) and saved(database) == [1, 2]


def test_edited_message(database, run, telegram, clock, sources):
    fill(telegram, 3)
    run(FIRST)
    telegram.history[NUMBERS[FIRST]][2] = message(2, "https://coursefolder.net/new", edited_at=clock.now)
    report = run(FIRST)
    counts = report.results[0].report.counts
    assert results(report) == {FIRST: DONE} and (counts.read, counts.updated, counts.repeated) == (0, 1, 2)
    assert counts.new_links == 1 and saved(database) == [1, 2, 3]
    assert run(FIRST).results[0].report.counts.updated == 0
    telegram.history[NUMBERS[FIRST]][2] = message(2, "")  # an older copy without text changes nothing
    run(FIRST)
    assert counted(database, "discoveries") == 4


def test_edit_that_adds_the_first_link(run, telegram, clock, sources):
    telegram.add(channel_of(FIRST), message(1, "only words"), message(2, "more words"))
    assert run(FIRST).results[0].report.counts.new_links == 0
    telegram.history[NUMBERS[FIRST]][1] = message(1, edited_at=clock.now)
    counts = run(FIRST).results[0].report.counts
    assert (counts.updated, counts.repeated, counts.new_links) == (1, 1, 1)


def test_known_and_other_links_are_counted(run, telegram, sources):
    telegram.add(channel_of(FIRST), message(1, "https://coursefolder.net/a"), message(
        2, "https://coursefolder.net/a https://example.com/other"))
    counts = run(FIRST).results[0].report.counts
    assert (counts.new_links, counts.new_discoveries, counts.ignored) == (1, 2, 1)


def test_page_limit_ends_a_source_as_partial(database, run, telegram, sources):
    fill(telegram, 10)
    report = run(FIRST, page_limit=2)
    assert results(report) == {FIRST: ("partially_completed", "limit_reached")} and not report.successful
    assert position(database) == 6 and run_outcomes(database) == ["failed"]
    assert run(FIRST, page_limit=2).successful and saved(database) == list(range(1, 11))


@pytest.mark.parametrize(("answer", "reason"), [
    (lambda after: Page((message(1), message(2), message(3)), after=0), "wrong_page"),  # the first page again
    (lambda after: Page((message(3),), after=after), "wrong_page"),  # a number from before the position
    (lambda after: Page((message(4),), (4,), after=after), "wrong_page"),  # a message that is also deleted
    (lambda after: Page(after=after), "no_progress"),
])
def test_answers_that_do_not_move_on_end_the_source(database, run, telegram, sources, monkeypatch, answer, reason):
    fill(telegram, 20)
    original, asked = telegram.next_page, []

    def next_page(channel, after, limit):
        asked.append(after)
        return original(channel, after, limit) if channel.telegram_id != NUMBERS[FIRST] or not after else answer(after)

    monkeypatch.setattr(telegram, "next_page", next_page)
    report = run()
    assert results(report) == {**dict.fromkeys(DEFAULT_SOURCES, DONE), FIRST: ("partially_completed", reason)}
    assert position(database) == 3 and saved(database) == [1, 2, 3] and len(asked) == 2
    monkeypatch.undo()
    assert run(FIRST).successful and saved(database) == list(range(1, 21))


def test_same_number_twice_on_a_page_is_saved_once(database, run, telegram, sources, monkeypatch):
    fill(telegram, 9)
    original = telegram.next_page

    def twice(channel, after, limit):
        page = original(channel, after, limit)
        return Page(page.messages * 2, after=after)

    monkeypatch.setattr(telegram, "next_page", twice)
    report = run(FIRST)
    assert report.successful and report.results[0].report.counts.read == 9
    assert saved(database) == list(range(1, 10)) and counted(database, "discoveries") == 9


# Messages that cannot be read

WAITING = ("completed_with_known_gaps", "messages_waiting")
GIVEN_UP = ("completed_with_known_gaps", "messages_given_up")


def gaps(report):
    (result,) = report.results
    return result.gaps.waiting, result.gaps.given_up, result.gaps.numbers


@pytest.fixture
def given_up(run, telegram, clock, sources):
    """Message 2 of the first source failed five times. The last of these runs is returned."""
    fill(telegram, 6, n2=UNREADABLE)
    for _ in range(MAX_FAILURES):
        report = run(FIRST)
        clock.advance(RETRY_AFTER.total_seconds())
    return report


def test_unreadable_message_is_a_gap_until_it_is_read(database, run, telegram, clock, sources):
    fill(telegram, 6, n2=UNREADABLE)
    report = run(FIRST)
    assert results(report) == {FIRST: WAITING} and not report.successful and gaps(report) == (1, 0, (2,))
    assert run_outcomes(database) == ["failed"] and report.results[0].report.counts.read == 5
    clock.advance(RETRY_AFTER.total_seconds())
    telegram.history[NUMBERS[FIRST]][2] = message(2)
    report = run(FIRST)
    counts = report.results[0].report.counts
    assert report.successful and results(report) == {FIRST: DONE} and (counts.read, counts.updated) == (0, 1)
    assert gaps(report) == (0, 0, ()) and saved(database) == list(range(1, 7))


def test_message_that_failed_five_times_stays_a_gap(database, run, telegram, clock, sources, given_up):
    """All other messages are saved, also new ones, but no later run is complete."""
    assert MAX_FAILURES == 5 and not given_up.successful
    assert results(given_up) == {FIRST: GIVEN_UP} and gaps(given_up) == (0, 1, (2,))
    for number in (7, 8, 9):
        telegram.history[NUMBERS[FIRST]][number] = message(number)
        report = run(FIRST)
        assert results(report) == {FIRST: GIVEN_UP} and gaps(report) == (0, 1, (2,))
        assert (report.successful, report.reason) == (False, "incomplete")
        assert report.results[0].report.counts.read == 1 and position(database) == number
        clock.advance(RETRY_AFTER.total_seconds())
    assert saved(database) == [1, *range(3, 10)] and counted(database, "discoveries") == 8
    assert set(run_outcomes(database)) == {"failed"}
    assert telegram.names().count("messages") == MAX_FAILURES - 1  # the first attempt was the page itself


def test_gap_is_closed_when_the_message_is_read_after_all(database, run, telegram, sources, given_up):
    telegram.history[NUMBERS[FIRST]] |= {2: message(2), 7: message(7)}
    for _ in range(2):  # the page that is read first still misses it: the newest three messages are 5 to 7
        assert results(run(FIRST)) == {FIRST: GIVEN_UP}
    for number in (5, 6, 7):
        del telegram.history[NUMBERS[FIRST]][number]
    report = run(FIRST)  # now message 2 is among the newest three
    assert report.successful and results(report) == {FIRST: DONE} and gaps(report) == (0, 0, ())
    assert saved(database) == list(range(1, 8)) and counted(database, "discoveries") == 7
    report = run(FIRST)
    assert report.successful and results(report) == {FIRST: ("no_new_messages", None)}
    assert saved(database) == list(range(1, 8)) and counted(database, "discoveries") == 7
    assert run_outcomes(database)[-2:] == ["completed", "completed"]


@pytest.mark.parametrize("statement", [
    "UPDATE ON message_issues", "INSERT ON messages", "INSERT ON discoveries", "UPDATE ON channel_progress",
])
def test_failing_database_does_not_close_a_gap(database, run, telegram, sources, given_up, statement):
    telegram.history[NUMBERS[FIRST]] = {n: message(n) for n in (1, 2, 3)}
    database.connection.execute(
        f"CREATE TRIGGER refuse BEFORE {statement} BEGIN SELECT RAISE(ABORT, 'invented'); END"
    )
    report = run(FIRST)
    assert results(report) == {FIRST: ("failed", "DatabaseError")} and not report.successful
    assert gaps(report) == (0, 1, (2,)) and 2 not in saved(database)
    database.connection.execute("DROP TRIGGER refuse")
    report = run(FIRST)
    assert report.successful and gaps(report) == (0, 0, ()) and saved(database) == list(range(1, 7))


def test_gap_does_not_stop_other_sources(database, run, telegram, clock, sources, given_up):
    report = run()
    assert results(report) == {**dict.fromkeys(DEFAULT_SOURCES, DONE), FIRST: GIVEN_UP}
    assert not report.successful and run_outcomes(database)[-1] == "failed"
    assert all(saved(database, name) == [1, 2] for name in DEFAULT_SOURCES[1:])
    assert run(SECOND).successful  # a run that does not include the source with the gap


def test_gap_survives_a_new_start_of_the_application(database, run, telegram, clock, sources, given_up, path):
    database.close()
    with Database.open(path) as opened:
        report = collect_sources(
            opened, telegram, choose_sources(opened, [FIRST]), clock=clock, sleep=clock.advance,
        )
        assert results(report) == {FIRST: GIVEN_UP} and gaps(report) == (0, 1, (2,)) and not report.successful


@pytest.mark.parametrize("state", ["membership_required", "disabled", "run_ended", "failed"])
def test_gap_is_reported_also_if_the_source_cannot_be_read_now(
    database, run, telegram, clock, sources, given_up, state
):
    if state == "membership_required":
        find(database, clock, FIRST, state, "private")
    elif state == "disabled":
        set_enabled(database, NUMBERS[FIRST], False, clock=clock)
    elif state == "run_ended":
        save_wait(database, Request.HISTORY, clock.now + timedelta(hours=1), clock=clock)
    else:
        fail(telegram, NUMBERS[FIRST], RuntimeError())
    report = run(FIRST)
    assert report.results[0].outcome != "completed_with_known_gaps" and not report.successful
    assert gaps(report) == (0, 1, (2,))


def test_deleted_message_is_no_gap(run, telegram, sources, given_up):
    telegram.history[NUMBERS[FIRST]] = {2: DELETED, 5: message(5), 6: message(6)}
    report = run(FIRST)
    assert report.successful and gaps(report) == (0, 0, ())


def test_report_names_only_the_oldest_gaps(run, telegram, sources):
    telegram.add(channel_of(FIRST), message(20), **{f"n{n}": UNREADABLE for n in range(1, 15)})
    assert gaps(run(FIRST)) == (14, 0, tuple(range(1, 11)))


# Several sources

@pytest.mark.parametrize("failing", [[FIRST], [DEFAULT_SOURCES[-1]], [SECOND, THIRD], list(DEFAULT_SOURCES[1:])])
@pytest.mark.parametrize("error", [RuntimeError("private text"), ConnectionLost(), IncompleteAnswer()])
def test_failing_sources_do_not_stop_or_hide_behind_the_others(database, run, telegram, sources, failing, error):
    for name in failing:
        fail(telegram, NUMBERS[name], error)
    report = run()
    reason = getattr(error, "reason", type(error).__name__)
    assert results(report) == {name: ("failed", reason) if name in failing else DONE for name in DEFAULT_SOURCES}
    assert (report.successful, report.reason) == (False, "incomplete") and run_outcomes(database) == ["failed"]
    for name in DEFAULT_SOURCES:
        assert saved(database, name) == ([] if name in failing else [1, 2])
    telegram.before = None
    assert run().successful and run_outcomes(database) == ["failed", "completed"]
    assert all(saved(database, name) == [1, 2] for name in DEFAULT_SOURCES)


def test_all_sources_fail(database, run, telegram, sources):
    for number in NUMBERS.values():
        fail(telegram, number, RuntimeError())
    report = run()
    assert set(results(report).values()) == {("failed", "RuntimeError")} and not report.successful


def test_one_source_without_messages(run, telegram, sources):
    telegram.add(channel_of(THIRD))
    report = run()
    assert report.successful and results(report)[THIRD] == ("no_new_messages", None)


@pytest.mark.parametrize(("cause", "outcome"), [
    (Cause.PRIVATE, "membership_required"), (Cause.BANNED, "inaccessible"), (Cause.FORBIDDEN, "inaccessible"),
    (Cause.NOT_FOUND, "resolution_error"), (Cause.UNUSED_NAME, "resolution_error"),
])
@pytest.mark.parametrize("request_name", ["find_channel", "newest_page"])
def test_access_that_ends_after_the_check(database, run, telegram, sources, cause, outcome, request_name):
    fail(telegram, NUMBERS[SECOND], ChannelUnavailable(cause), request_name)
    report = run()
    assert results(report) == {**dict.fromkeys(DEFAULT_SOURCES, DONE), SECOND: (outcome, cause)}
    assert not report.successful and saved(database, SECOND) == []


def test_name_that_leads_to_another_channel(database, run, telegram, sources):
    telegram.channels[NUMBERS[SECOND]] = Channel(-77, SECOND[1:], "Somebody else")
    report = run()
    assert results(report)[SECOND] == ("resolution_error", "different_channel") and not report.successful
    assert saved(database, SECOND) == []


@pytest.mark.parametrize(("error", "first", "reason"), [
    (NotSignedIn(), ("failed", "not_signed_in"), "not_signed_in"),
    (RateLimited(600), ("failed", "rate_limited"), "rate_limited"),
    (KeyboardInterrupt(), ("failed", "stopped"), "stopped"),
])
def test_problem_of_the_whole_run(database, run, telegram, clock, sources, error, first, reason):
    fail(telegram, NUMBERS[SECOND], error)
    report = run()
    assert results(report) == {
        FIRST: DONE, SECOND: first, **dict.fromkeys(DEFAULT_SOURCES[2:], ("not_attempted", "run_ended")),
    }
    assert (report.successful, report.reason) == (False, reason)
    assert (report.wait_until is not None) is isinstance(error, RateLimited)
    telegram.before = None
    telegram.requests.clear()
    if report.wait_until:
        again = run()
        assert set(results(again).values()) == {("not_attempted", "run_ended")} and not again.successful
        assert again.wait_until == report.wait_until and telegram.requests == []
        clock.advance(600)
    assert run().successful


# Interruptions and a failing database

@pytest.mark.parametrize("error", [
    KeyboardInterrupt(), SystemExit(), ConnectionLost(), IncompleteAnswer(), NotSignedIn(), RuntimeError(),
    OSError(errno.ENETDOWN, "invented"),
])
def test_interruption_between_pages_loses_and_repeats_nothing(database, run, telegram, sources, error):
    fill(telegram, 20)

    def before(name, _number):
        if telegram.requests[-1] == ("next_page", NUMBERS[FIRST], 9):
            raise error

    telegram.before = before
    if isinstance(error, SystemExit):  # like a program that is ended
        with pytest.raises(SystemExit):
            run(FIRST)
    else:
        report = run(FIRST)
        (result,) = report.results
        assert result.outcome == "partially_completed" and not report.successful
        assert (result.report.before, result.report.after, result.report.counts.read) == (None, 9, 9)
    assert position(database) == 9 and saved(database) == list(range(1, 10))
    telegram.before = None
    telegram.requests.clear()
    report = run(FIRST)
    assert report.successful and report.results[0].report.counts.read == 11
    assert [request[2] for request in telegram.requests if request[0] == "next_page"] == [9, 12, 15]
    assert saved(database) == list(range(1, 21)) and counted(database, "discoveries") == 20
    assert run_outcomes(database) == ["stopped" if isinstance(error, KeyboardInterrupt) else "failed", "completed"]


def test_page_with_a_refused_row_is_not_saved_at_all(database, run, telegram, sources):
    """Message 5 is refused by the database after message 4 of the same page was written."""
    fill(telegram, 9)
    database.connection.execute(
        "CREATE TRIGGER refuse BEFORE INSERT ON messages WHEN NEW.telegram_message_id = 5"
        " BEGIN SELECT RAISE(ABORT, 'invented'); END"
    )
    report = run()
    assert results(report) == {
        FIRST: ("partially_completed", "DatabaseError"),
        **dict.fromkeys(DEFAULT_SOURCES[1:], ("not_attempted", "run_ended")),
    }
    assert saved(database) == [1, 2, 3] and position(database) == 3
    assert report.results[0].report.counts.read == 3 and (report.successful, report.reason) == (False, "DatabaseError")
    database.connection.execute("DROP TRIGGER refuse")
    assert run().successful and saved(database) == list(range(1, 10))
    assert database.problems() == []


@pytest.mark.parametrize("name", ["save_page", "finish_channel", "finish_run"])
@pytest.mark.parametrize("error", [DatabaseError("full"), DatabaseBusy("busy")])
def test_nothing_is_reported_as_complete_before_it_is_saved(
    database, run, telegram, sources, monkeypatch, name, error
):
    def full(*_arguments, **_options):
        raise error

    monkeypatch.setattr(collector, name, full)
    report = run(FIRST)
    assert (report.successful, report.reason) == (False, type(error).__name__)
    expected = {"save_page": ("failed", type(error).__name__), "finish_run": DONE,
                "finish_channel": ("partially_completed", "result_not_saved")}[name]
    assert results(report) == {FIRST: expected}
    monkeypatch.undo()
    assert run(FIRST).successful and run_outcomes(database) in (["failed", "completed"], ["completed", "completed"])
    assert saved(database) == [1, 2] and counted(database, "discoveries") == 2


def test_unknown_number_of_open_messages_is_not_a_success(run, telegram, sources, monkeypatch):
    def full(*_arguments):
        raise DatabaseError("full")

    monkeypatch.setattr(collector, "find_gaps", full)
    report = run(FIRST)
    assert not report.successful and results(report) == {FIRST: ("partially_completed", "gaps_unknown")}


# Progress

def test_progress_is_reported_after_each_saved_page(database, run, telegram, sources):
    fill(telegram, 8)
    seen = []
    run(FIRST, progress=lambda channel, read: seen.append((channel.telegram_id, read, position(database))))
    assert seen == [(-1, 0, None), (-1, 3, 3), (-1, 6, 6), (-1, 8, 8)]


def test_progress_that_fails_does_not_end_the_collection(run, telegram, sources):
    def closed(_channel, _read):
        raise BrokenPipeError

    assert run(progress=closed).successful
