"""Complete collection runs with a simulated Telegram and simulated time. Nothing uses the network."""

import errno
import os
import signal
import socket
import subprocess
import threading
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from fake_telegram import DELETED, FOLDER, NOW, UNREADABLE, FakeTelegram, example_telegram, message
from udemy_app.domain.telegram import Button, Channel, Page
from udemy_app import locking
from udemy_app.errors import AlreadyCollecting, DatabaseBusy, DatabaseError
from udemy_app.locking import only_one
from udemy_app.services import collector
from udemy_app.services.channels import add_channel, list_channels, set_enabled
from udemy_app.services.collection import MAX_FAILURES, RETRY_AFTER, Request, save_wait, waiting_until
from udemy_app.services.collector import collect, first_moment
from udemy_app.services.runs import RunKind, start_run
from udemy_app.storage.database import Database
from udemy_app.telegram.gateway import (
    AccessDenied, AccountLimited, ApiIdRefused, ChannelUnavailable, ConnectionLost, GatewayError, IncompleteAnswer,
    NotSignedIn, RateLimited,
)

WORKER = Path(__file__).with_name("app_worker.py")
ONE, TWO = Channel(-1, "one", "One"), Channel(-2, "two", "Two")


def values(database, sql):
    return [tuple(row) for row in database.query(sql)]


def saved_messages(database, channel=-1):
    return [row[0] for row in database.query(
        "SELECT telegram_message_id FROM messages JOIN channels ON channels.id = channel_id"
        " WHERE telegram_id = ? ORDER BY 1", (channel,),
    )]


def found(database):
    """What was collected, without times and row numbers."""
    return (
        values(database, "SELECT telegram_id, telegram_message_id FROM messages JOIN channels c ON c.id = channel_id"
                         " ORDER BY 1, 2"),
        values(database, "SELECT method, normalized_url, status FROM links JOIN jobs ON link_id = links.id ORDER BY 2"),
        values(database, "SELECT telegram_id, telegram_message_id, original_url, source, position FROM discoveries"
                         " JOIN messages m ON m.id = message_id JOIN channels c ON c.id = channel_id ORDER BY 1, 2, 3"),
        values(database, "SELECT telegram_message_id, kind, failure_count, resolved_at IS NULL FROM message_issues"),
        values(database, "SELECT telegram_id, first_message_id, last_message_id FROM channel_progress"
                         " JOIN channels c ON c.id = channel_id ORDER BY 1"),
    )


def position(database, channel=-1):
    return {c.channel.telegram_id: c.last_message_id for c in list_channels(database)}[channel]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Not needed by any test. If the code ever connects to something, the test fails."""
    def refuse(*_arguments, **_options):
        raise AssertionError("a test tried to use the network")

    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, refuse, raising=True)


@pytest.fixture
def telegram():
    return FakeTelegram()


@pytest.fixture
def pauses(clock):
    """All simulated waiting. No test really waits."""
    return []


@pytest.fixture
def run(database, telegram, clock, pauses, monkeypatch):
    monkeypatch.setattr(collector, "PAGE_SIZE", 3)

    def sleep(seconds):
        pauses.append(seconds)
        clock.advance(seconds)

    def run(**options):
        return collect(database, options.pop("gateway", telegram), clock=clock, sleep=sleep, **options)

    return run


@pytest.fixture
def channel(database, telegram, clock):
    """Channel one is saved. ``channel(...)`` sets its messages."""
    add_channel(database, ONE, clock=clock)

    def fill(*messages, **others):
        telegram.add(ONE, *messages, **others)

    return fill


def outcomes(report):
    return [(c.channel.telegram_id, str(c.outcome), c.reason) for c in report.channels]


CAUGHT_UP = [(-1, "caught_up", None)]


# The first seven days

@pytest.mark.parametrize("zone", [
    timezone.utc, timezone(timedelta(hours=5, minutes=30)), timezone(-timedelta(hours=9)),
])
def test_history_starts_exactly_seven_days_before(database, run, channel, telegram, zone):
    start = NOW - timedelta(days=7)
    times = {
        1: start - timedelta(days=30), 2: start - timedelta(seconds=1), 3: start, 4: start + timedelta(seconds=1),
        5: NOW,
    }
    channel(*(replace(message(n), posted_at=moment.astimezone(zone)) for n, moment in times.items()))
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == [3, 4, 5]
    assert values(database, "SELECT first_message_id, last_message_id FROM channel_progress") == [(3, 5)]
    assert ("last_id_before", -1, start) in telegram.requests


def test_first_moment():
    india = timezone(timedelta(hours=5, minutes=30))
    expected = datetime(2025, 12, 25, 4, 30, 10, tzinfo=timezone.utc)
    assert first_moment(datetime(2026, 1, 1, 10, 0, 10, 999999, india)) == expected
    assert first_moment(datetime(2026, 1, 1, 4, 30, 10, tzinfo=timezone.utc)) == expected
    with pytest.raises(ValueError, match="time zone"):
        first_moment(datetime(2026, 1, 1))


def test_seven_days_do_not_change_when_the_clock_changes():
    """In local time, seven days that contain the change to summer time last 167 hours."""
    zoneinfo = pytest.importorskip("zoneinfo")
    try:
        berlin = zoneinfo.ZoneInfo("Europe/Berlin")
    except zoneinfo.ZoneInfoNotFoundError:
        pytest.skip("this computer has no time zone data")
    now = datetime(2026, 4, 1, 12, tzinfo=berlin)
    assert now.astimezone(timezone.utc) - first_moment(now) == timedelta(hours=168)


def test_start_is_fixed_by_the_first_collection(database, run, channel, telegram, clock):
    channel(message(1, days=10), message(2))
    run()
    clock.advance(30 * 86400)  # the program was not used for a month
    telegram.history[-1] |= {n: message(n, days=-n) for n in (3, 4, 5, 6, 7)}
    run()
    assert saved_messages(database) == [2, 3, 4, 5, 6, 7]
    assert telegram.names().count("last_id_before") == 1


def test_channel_with_only_old_messages(database, run, channel, telegram):
    channel(*(message(n, days=20) for n in range(1, 9)))
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == [] and position(database) == 8
    telegram.history[-1][9] = message(9)
    run()
    assert saved_messages(database) == [9]


def old_and_new(count=9, old=3):
    """The first ``old`` messages are older than the seven days."""
    return [message(n, days=8 if n <= old else 1) for n in range(1, count + 1)]


@pytest.mark.parametrize(("answer", "reason"), [
    (4, "wrong_start"), (6, "wrong_start"), (9, "wrong_start"),  # these messages are not old enough
    (0, "wrong_start"), (2, "wrong_start"),  # message 3 is older than the seven days, too
    (500, "unverified_start"), (-1, "wrong_start"), (None, "wrong_start"), (True, "wrong_start"), ("3", "wrong_start"),
])
@pytest.mark.parametrize("size", [3, 100])
def test_wrong_start_is_refused_before_anything_is_saved(
    database, run, channel, telegram, clock, monkeypatch, answer, reason, size
):
    monkeypatch.setattr(collector, "PAGE_SIZE", size)
    channel(*old_and_new())
    with monkeypatch.context() as wrong:
        wrong.setattr(telegram, "last_id_before", lambda _channel, _moment: answer)
        for _ in range(2):
            report = run()
            assert (report.outcome, report.reason, outcomes(report)) == ("failed", reason, [(-1, "failed", reason)])
            assert position(database) is None and list_channels(database)[0].caught_up_at is None
            for table in ("channel_progress", "messages", "links", "jobs", "discoveries", "message_issues"):
                assert values(database, f"SELECT count(*) FROM {table}") == [(0,)]
    clock.advance(3 * 86400)  # the later attempt still begins at the same message
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == list(range(4, 10))
    before = found(database)
    assert outcomes(run()) == CAUGHT_UP and found(database) == before
    assert values(database, "SELECT count(*) FROM jobs") == [(6,)]
    assert values(database, "SELECT count(*) FROM settings") == [(0,)]


@pytest.mark.parametrize(("page", "reason"), [
    (Page(), "unverified_start"),
    (Page(empty_ids=(3,)), "unverified_start"),
    (Page(unreadable_ids=(3,)), "unverified_start"),
    (Page((message(2, days=8),)), "unverified_start"),
    (Page((message(3, days=8), message(2, days=8))), "unverified_start"),
    (Page((message(3, days=8),), after=2), "unverified_start"),
    (Page((replace(message(3), posted_at=None),)), "unverified_start"),
    (Page((replace(message(3), posted_at=datetime(2025, 1, 1)),)), "unverified_start"),  # no time zone
    (Page((message(3, days=7),)), "wrong_start"),  # exactly seven days belong to the collection
])
def test_start_needs_a_message_that_is_old_enough(database, run, channel, telegram, monkeypatch, page, reason):
    channel(*old_and_new())
    monkeypatch.setattr(telegram, "messages", lambda _channel, _ids: page)
    assert outcomes(run()) == [(-1, "failed", reason)]
    assert position(database) is None and saved_messages(database) == []


@pytest.mark.parametrize("newest", [
    Page(),  # message 3 exists, so the channel is not empty
    Page((message(1, days=9), message(2, days=8)), after=0),
    Page((message(3), message(4), message(5)), after=2),
    Page((message(4, days=8), message(5), message(6)), after=3),
])
def test_newest_page_that_contradicts_the_start_is_refused(database, run, channel, telegram, monkeypatch, newest):
    channel(*old_and_new())
    monkeypatch.setattr(telegram, "newest_page", lambda _channel, _limit: newest)
    assert outcomes(run()) == [(-1, "failed", "wrong_start")]
    assert position(database) is None and saved_messages(database) == []


def test_right_start(database, run, channel, telegram):
    """Numbers with gaps, and deleted, unreadable and undated messages around the start."""
    channel(
        message(10, days=9), message(40, days=8), message(90, days=7), message(300), message(301), message(302),
        replace(message(95), posted_at=None), n50=DELETED, n60=UNREADABLE,
    )
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == [90, 95, 300, 301, 302]
    assert values(database, "SELECT first_message_id, last_message_id FROM channel_progress") == [(41, 302)]
    assert telegram.names()[:4] == ["find_channel", "last_id_before", "messages", "newest_page"]


@pytest.mark.parametrize("name", ["last_id_before", "messages", "newest_page", "next_page"])
@pytest.mark.parametrize("error", [ConnectionLost, IncompleteAnswer, RuntimeError, KeyboardInterrupt, SystemExit])
def test_failure_before_the_start_is_saved_loses_nothing(database, run, channel, telegram, clock, name, error):
    channel(*old_and_new())

    def before(request, _number):
        if request == name:
            raise error

    telegram.before = before
    if error is SystemExit:  # stands for a crash
        with pytest.raises(SystemExit):
            run()
    else:
        assert run().outcome != "completed"
    assert position(database) is None and saved_messages(database) == []
    telegram.before = None
    clock.advance(20 * 86400)
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == list(range(4, 10))


def test_first_attempt_with_a_clock_in_the_future_is_not_kept(database, run, channel, telegram, clock):
    channel(*old_and_new())
    clock.advance(3650 * 86400)
    telegram.before = failing(RuntimeError(), name="last_id_before")
    run()
    clock.now = NOW
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == list(range(4, 10))


# Pages

@pytest.mark.parametrize("count", [1, 2, 3, 4, 6, 7, 20])
def test_every_message_is_read_once(database, run, channel, count):
    channel(*(message(n) for n in range(1, count + 1)))
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == list(range(1, count + 1)) and position(database) == count
    assert values(database, "SELECT messages_read, new_links, after_message_id, through_message_id"
                            " FROM collection_results") == [(count, count, 0, count)]


def test_empty_channel(database, run, channel, telegram):
    channel()
    assert outcomes(run()) == CAUGHT_UP
    assert position(database) == 0
    telegram.history[-1][1] = message(1)
    run()
    assert saved_messages(database) == [1]


def test_pages_with_only_deleted_messages_do_not_end_the_run(database, run, channel):
    channel(message(1), message(12), message(13), **{f"n{n}": DELETED for n in range(2, 12)})
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == [1, 12, 13]


def test_missing_numbers(database, run, channel):
    channel(*(message(n) for n in (5, 90, 91, 400, 4000, 4001, 4002, 4003)))
    run()
    assert saved_messages(database) == [5, 90, 91, 400, 4000, 4001, 4002, 4003]


def test_repeated_run_changes_nothing_and_needs_two_requests(database, run, channel, telegram):
    channel(*(message(n) for n in range(1, 10)))
    run()
    before = found(database)
    telegram.requests.clear()
    assert outcomes(run()) == CAUGHT_UP
    assert found(database) == before
    assert telegram.names() == ["find_channel", "newest_page"]
    assert values(database, "SELECT messages_read, links_ignored, new_links, new_discoveries FROM collection_results"
                            " WHERE run_id = 2") == [(0, 0, 0, 0)]


def test_messages_that_arrive_during_the_run(database, run, channel, telegram):
    channel(*(message(n) for n in range(1, 10)))

    def arrive(name, _number):
        if name == "next_page":
            newest = max(telegram.history[-1])
            telegram.history[-1][newest + 1] = message(newest + 1)

    telegram.before = arrive
    assert outcomes(run()) == CAUGHT_UP
    telegram.before = None
    run()
    assert saved_messages(database) == sorted(telegram.history[-1])


def test_edits(database, run, channel, telegram):
    channel(*(message(n) for n in range(1, 6)))
    run()
    telegram.history[-1][5] = message(5, f"🎉 {FOLDER}5 {FOLDER}added", edited_at=NOW)
    telegram.history[-1][1] = message(1, f"{FOLDER}not-noticed", edited_at=NOW)  # older than the newest page
    run()
    urls = [row[0] for row in database.query("SELECT normalized_url FROM links")]
    assert f"{FOLDER}added" in urls and f"{FOLDER}not-noticed" not in urls and len(urls) == 6
    assert values(database, "SELECT count(*) FROM discoveries") == [(7,)]


def test_page_limit_continues_in_the_next_run(database, run, channel):
    channel(*(message(n) for n in range(1, 11)))
    assert outcomes(run(page_limit=1)) == [(-1, "limit_reached", None)]
    assert saved_messages(database) == [1, 2, 3]
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == list(range(1, 11))


@pytest.mark.parametrize(("answer", "reason"), [
    (lambda after: Page(after=after), "no_progress"),
    (lambda after: Page(empty_ids=(after + 2,), after=after + 1), "wrong_page"),
    (lambda after: Page(empty_ids=(after + 2,)), "wrong_page"),
    (lambda after: Page(empty_ids=(after, after + 1), after=after), "wrong_page"),
    (lambda after: Page((message(after + 1),), (after + 1,), after=after), "wrong_page"),
    (lambda after: Page((message(after + 1),), unreadable_ids=(after + 1,), after=after), "wrong_page"),
    (lambda after: Page(empty_ids=(after + 1,), unreadable_ids=(after + 1,), after=after), "wrong_page"),
])
def test_wrong_answers_never_move_the_position(database, run, channel, telegram, monkeypatch, answer, reason):
    channel(*(message(n) for n in range(1, 10)))
    monkeypatch.setattr(telegram, "next_page", lambda _channel, after, _limit: answer(after))
    assert outcomes(run()) == [(-1, "failed", reason)]
    assert position(database) is None and saved_messages(database) == []


M7, M8, M9 = (message(n) for n in (7, 8, 9))


@pytest.mark.parametrize("newest", [
    Page((M7, M8, M9), after=0),  # claims that nothing lies between 0 and 7
    Page((M7, M8, M9), after=5),
    Page((M7, M8, M9), after=7),
    Page((M7, M8, M9), after=8),
    Page((M7, M8, M9)),
    Page((M8, M9), empty_ids=(7,), after=7),  # the oldest entry can also be a deleted message
    Page((M8, M9), unreadable_ids=(7,), after=7),
    Page((M7, M8, M9), empty_ids=(8,), after=6),
    Page((M7, M8, M9), unreadable_ids=(9,), after=6),
    Page(empty_ids=(8, 9), unreadable_ids=(9,), after=7),
    Page(after=0),
    Page(after=9),
])
@pytest.mark.parametrize("known", [0, 6])
def test_wrong_newest_page_is_refused_before_anything_is_saved(
    database, run, channel, telegram, monkeypatch, clock, newest, known
):
    channel(*(message(n) for n in range(1, known + 1)))
    run()
    telegram.history[-1] |= {n: message(n) for n in range(1, 10)}
    before = found(database)
    monkeypatch.setattr(telegram, "newest_page", lambda _channel, _limit: newest)
    report = run()
    assert (report.outcome, outcomes(report)) == ("failed", [(-1, "failed", "wrong_page")])
    assert found(database) == before and position(database) == known
    monkeypatch.undo()
    monkeypatch.setattr(collector, "PAGE_SIZE", 3)
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == list(range(1, 10))


@pytest.mark.parametrize("newest", [
    Page((M7, M8, M9), after=6),
    Page((M9, M7), empty_ids=(8,), after=6),
    Page((M8, M9), empty_ids=(7,), after=6),
    Page((M9,), empty_ids=(8,), unreadable_ids=(7,), after=6),
    Page((M7, M9), after=6),  # 8 is just missing: gaps are normal and no mistake
    Page((M9, M9), after=8),
])
def test_right_newest_page_is_accepted(database, run, channel, telegram, monkeypatch, newest):
    channel(*(message(n) for n in range(1, 10)))
    monkeypatch.setattr(telegram, "newest_page", lambda _channel, _limit: newest)
    assert outcomes(run()) == CAUGHT_UP
    assert position(database) == 9 and set(range(1, 7)) <= set(saved_messages(database))


@pytest.mark.parametrize("name", ["newest_page", "next_page", "last_id_before", "find_channel"])
def test_incomplete_answer_is_asked_for_again(database, run, channel, telegram, pauses, name):
    channel(*(message(n) for n in range(1, 10)))
    telegram.before = failing(*[IncompleteAnswer()] * 4, name=name)
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == list(range(1, 10))
    assert sum(pauses) == 2 + 4 + 8 + 16 + (len(telegram.requests) - 4 - 1)


@pytest.mark.parametrize("name", ["newest_page", "next_page"])
def test_answer_that_stays_incomplete_ends_only_its_channel(database, run, channel, telegram, clock, name):
    add_channel(database, TWO, clock=clock)
    telegram.add(TWO, message(1), message(2))
    channel(*(message(n) for n in range(1, 10)))

    def before(request, _number):
        if request == name and telegram.requests[-1][1] == -1:
            raise IncompleteAnswer

    telegram.before = before
    report = run()
    assert (report.outcome, outcomes(report)) == (
        "completed", [(-1, "failed", "incomplete_answer"), (-2, "caught_up", None)]
    )
    assert telegram.names().count(name) == 5 + (name == "newest_page")
    assert position(database) is None and position(database, -2) == 2
    telegram.before = None
    run()
    assert saved_messages(database) == list(range(1, 10))


# Rules for links

def test_which_links_become_jobs(database, run, channel):
    course = "https://www.udemy.com/course/python/?couponCode=A"
    channel(
        message(1, f"{FOLDER}a {course} https://example.com/other"),
        message(2, "x", buttons=(
            Button("Enroll Now", "https://example.com/enroll"), Button("Get coupon", "https://example.com/coupon"),
            Button("Disclaimer", "https://example.com/legal"), Button("Enroll", "https://t.me/channel"),
            Button("Free", "https://www.udemy.com/courses/search/"),
        )),
        message(3, f"again {FOLDER}a"),
    )
    run()
    assert values(database, "SELECT method, normalized_url, status FROM links JOIN jobs ON link_id = links.id"
                            " ORDER BY links.id") == [
        ("coursefolder", f"{FOLDER}a", "discovered"), ("enroll_now", course, "discovered"),
        ("enroll_now", "https://example.com/enroll", "discovered"),
        ("enroll_now", "https://example.com/coupon", "discovered"),
    ]
    assert values(database, "SELECT links_ignored, new_links, new_discoveries FROM collection_results") == [(4, 4, 5)]


# Several channels

def test_channels_are_independent(database, run, telegram, clock):
    for item in (ONE, TWO, Channel(-3), Channel(-4)):
        add_channel(database, item, clock=clock)
    set_enabled(database, -4, False, clock=clock)
    telegram.add(TWO, message(1), message(2))
    telegram.add(Channel(-3), message(1))
    report = run()
    assert outcomes(report) == [
        (-1, "failed", "channel_unavailable"), (-2, "caught_up", None), (-3, "caught_up", None),
    ]
    assert report.outcome == "completed"
    assert values(database, "SELECT count(*) FROM links") == [(2,)]
    assert values(database, "SELECT count(*) FROM discoveries") == [(3,)]
    assert not any(-4 in request for request in telegram.requests)


def test_no_channels(run):
    report = run()
    assert (report.outcome, report.channels) == ("completed", ())


def test_new_name_is_saved_but_another_channel_is_refused(database, run, channel, telegram):
    channel(message(1))
    telegram.channels[-1] = Channel(-1, "renamed", "New title")
    assert outcomes(run())[0][1] == "caught_up"
    assert list_channels(database)[0].channel == Channel(-1, "renamed", "New title")
    telegram.channels[-1] = Channel(-99, "renamed", "Somebody else")
    telegram.history[-1][2] = message(2)
    assert outcomes(run()) == [(-1, "failed", "different_channel")]
    assert saved_messages(database) == [1]
    assert list_channels(database)[0].channel.title == "New title"


# Failures

def failing(*errors, name=None):
    """Raise these errors one after the other, then answer normally."""
    waiting = list(errors)

    def before(request, _number):
        if waiting and name in (None, request):
            raise waiting.pop(0)

    return before


def test_short_connection_problems_are_repeated(database, run, channel, telegram, pauses):
    channel(*(message(n) for n in range(1, 8)))
    telegram.before = failing(*[ConnectionLost()] * 4, name="next_page")
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == list(range(1, 8))
    pages = telegram.names().count("next_page")
    assert sum(pauses) == 2 + 4 + 8 + 16 + (len(telegram.requests) - 4 - 1)  # one second between requests
    assert pages == 4 + 2


def test_lost_connection_ends_the_channel_at_the_last_saved_page(database, run, channel, telegram, clock):
    add_channel(database, TWO, clock=clock)
    telegram.add(TWO, message(1))
    channel(*(message(n) for n in range(1, 10)))
    calls = []

    def before(name, _number):
        if name == "next_page":
            calls.append(name)
            if len(calls) > 1:
                raise ConnectionLost

    telegram.before = before
    report = run()
    assert (report.outcome, report.reason, outcomes(report)) == (
        "completed", None, [(-1, "failed", "connection_lost"), (-2, "caught_up", None)]
    )
    assert len(calls) == 1 + 5
    assert position(database) == 3 and saved_messages(database) == [1, 2, 3]
    telegram.before = None
    assert run().outcome == "completed"
    assert saved_messages(database) == list(range(1, 10))


def test_short_rate_limit_is_waited_for(database, run, channel, telegram, pauses):
    channel(message(1))
    telegram.before = failing(RateLimited(60), RateLimited(0), name="newest_page")
    assert outcomes(run()) == CAUGHT_UP
    assert sum(pauses) == 60 + 1 + 2


@pytest.mark.parametrize(("seconds", "requests"), [((61,), 1), ((60, 60, 1), 3)])
def test_long_rate_limits_end_the_run_and_are_remembered(
    database, run, channel, telegram, clock, seconds, requests
):
    channel(*(message(n) for n in range(1, 10)))
    telegram.before = failing(*map(RateLimited, seconds), name="next_page")
    report = run()
    assert (report.outcome, outcomes(report)) == ("stopped", [(-1, "rate_limited", "rate_limited")])
    assert telegram.names().count("next_page") == requests
    assert report.wait_until == waiting_until(database, Request.HISTORY, clock=clock)
    telegram.requests.clear()
    again = run()
    assert (again.outcome, again.reason, again.wait_until) == ("stopped", "rate_limited", report.wait_until)
    assert telegram.requests == []
    clock.advance((report.wait_until - clock.now).total_seconds())
    assert run().outcome == "completed"
    assert saved_messages(database) == list(range(1, 10))


def test_long_wait_that_was_saved_with_a_wrong_clock_does_not_block_later_runs(
    database, run, channel, telegram, clock
):
    """F-08: ten years ahead during the rate limit, then corrected."""
    channel(*(message(n) for n in range(1, 10)))
    run()
    telegram.history[-1][10] = message(10)
    clock.advance(3650 * 86400)
    telegram.before = failing(RateLimited(600), name="newest_page")
    assert run().reason == "rate_limited"
    clock.now = NOW + timedelta(hours=1)
    assert run().wait_until == clock.now + timedelta(seconds=600)
    clock.advance(600)
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == list(range(1, 11))


def test_only_waits_for_collecting_count(database, run, channel, telegram, clock):
    channel(message(1))
    save_wait(database, Request.SIGN_IN, clock.now + timedelta(hours=1), clock=clock)
    assert run().outcome == "completed"
    save_wait(database, Request.MESSAGES, clock.now + timedelta(hours=1), clock=clock)
    assert run().reason == "rate_limited"


@pytest.mark.parametrize("error", [NotSignedIn, AccountLimited, ApiIdRefused])
def test_problems_with_the_account_end_the_run(database, run, channel, telegram, clock, error):
    add_channel(database, TWO, clock=clock)
    telegram.add(TWO, message(1))
    channel(message(1))
    telegram.before = failing(error())
    report = run()
    assert (report.outcome, report.reason, len(report.channels)) == ("failed", error.reason, 1)
    assert telegram.names() == ["find_channel"]
    assert position(database) is None


def test_channel_that_becomes_unavailable_does_not_stop_the_others(database, run, channel, telegram, clock):
    add_channel(database, TWO, clock=clock)
    telegram.add(TWO, message(1))
    channel(message(1))
    telegram.before = failing(ChannelUnavailable(), name="newest_page")
    report = run()
    assert outcomes(report) == [(-1, "failed", "channel_unavailable"), (-2, "caught_up", None)]


def test_unknown_error_shows_only_its_type(database, run, channel, telegram):
    channel(message(1))
    telegram.before = failing(RuntimeError("private text"), name="newest_page")
    report = run()
    assert (report.outcome, outcomes(report)) == ("failed", [(-1, "failed", "RuntimeError")])
    assert values(database, "SELECT outcome, reason FROM collection_results") == [("failed", "RuntimeError")]


@pytest.mark.parametrize(("error", "reason", "requests"), [
    (RuntimeError("private text"), "RuntimeError", 1),
    (TimeoutError(), "TimeoutError", 1),
    (ConnectionLost(), "connection_lost", 5),
    (GatewayError("private text"), "telegram_error", 1),
])
@pytest.mark.parametrize("name", ["find_channel", "last_id_before", "newest_page", "next_page"])
def test_channel_that_always_fails_does_not_stop_the_others(
    database, run, channel, telegram, clock, name, error, reason, requests
):
    for number in (-2, -3):
        add_channel(database, Channel(number), clock=clock)
        telegram.add(Channel(number), *(message(n) for n in range(1, 6)), n6=UNREADABLE)
    channel(*(message(n) for n in range(1, 10)))

    def before(request, _number):
        if request == name and telegram.requests[-1][1] == -1:
            raise error

    telegram.before = before
    for number in range(1, 4):
        telegram.requests.clear()
        report = run()
        assert (report.outcome, report.reason) == ("completed", None)
        assert outcomes(report) == [(-1, "failed", reason), (-2, "caught_up", None), (-3, "caught_up", None)]
        assert telegram.requests.count(next(r for r in telegram.requests if r[0] == name)) == requests
        assert [r[1] for r in telegram.requests] == sorted((r[1] for r in telegram.requests), reverse=True)
        assert position(database) is None and position(database, -2) == position(database, -3) == 5 + number
        for other in (-2, -3):
            telegram.history[other][6 + number] = message(6 + number)
    assert values(database, "SELECT run_id, telegram_id, messages_read, outcome, reason FROM collection_results r"
                            " JOIN channels c ON c.id = r.channel_id WHERE telegram_id > -3 ORDER BY 1, 2 DESC") == [
        (1, -1, 0, "failed", reason), (1, -2, 6, "caught_up", None),
        (2, -1, 0, "failed", reason), (2, -2, 1, "caught_up", None),
        (3, -1, 0, "failed", reason), (3, -2, 1, "caught_up", None),
    ]
    telegram.before = None
    assert run().outcome == "completed"
    assert saved_messages(database) == list(range(1, 10))


def test_failed_channel_keeps_what_was_saved_and_is_not_retried_in_the_same_run(
    database, run, channel, telegram, clock
):
    add_channel(database, TWO, clock=clock)
    channel(*(message(n) for n in range(2, 6)), n1=UNREADABLE)
    telegram.add(TWO, *(message(n) for n in range(2, 6)), n1=UNREADABLE)
    run()
    clock.advance(RETRY_AFTER.total_seconds())
    telegram.history[-1] |= {n: message(n) for n in range(6, 16)}

    def before(name, _number):
        if telegram.requests[-1] == ("next_page", -1, 8):
            raise RuntimeError

    telegram.before = before
    telegram.requests.clear()
    assert outcomes(run()) == [(-1, "failed", "RuntimeError"), (-2, "caught_up", None)]
    assert position(database) == 8 and saved_messages(database) == list(range(2, 9))
    assert [r for r in telegram.requests if r[0] == "messages"] == [("messages", -2, 1)]
    telegram.before = None
    assert run().outcome == "completed"
    assert position(database) == 15 and saved_messages(database) == list(range(2, 16))
    assert ("messages", -1, 1) in telegram.requests


@pytest.mark.parametrize(("second", "reason"), [
    (ConnectionLost(), "connection_lost"), (RuntimeError(), "all_channels_failed"),
])
def test_run_in_which_every_channel_fails_is_not_a_success(database, run, channel, telegram, clock, second, reason):
    add_channel(database, TWO, clock=clock)
    telegram.add(TWO)
    channel()

    def before(_name, _number):
        raise ConnectionLost if telegram.requests[-1][1] == -1 else second

    telegram.before = before
    report = run()
    assert (report.outcome, report.reason, len(report.channels)) == ("failed", reason, 2)
    assert values(database, "SELECT outcome FROM runs") == [("failed",)]


@pytest.mark.parametrize(("error", "outcome"), [
    (NotSignedIn(), "failed"), (AccountLimited(), "failed"), (ApiIdRefused(), "failed"), (AccessDenied(), "failed"),
    (RateLimited(61), "stopped"), (KeyboardInterrupt(), "stopped"), (DatabaseError("full"), "failed"),
])
@pytest.mark.parametrize("name", ["last_id_before", "newest_page", "next_page"])
def test_problems_of_the_whole_run_still_end_it(database, run, channel, telegram, clock, name, error, outcome):
    add_channel(database, TWO, clock=clock)
    telegram.add(TWO, message(1))
    channel(*(message(n) for n in range(1, 10)))
    telegram.before = failing(error, name=name)
    report = run()
    assert (report.outcome, len(report.channels)) == (outcome, 1)
    assert not any(request[1] == -2 for request in telegram.requests)
    if isinstance(error, RateLimited):
        assert waiting_until(database, Request.HISTORY, clock=clock) == report.wait_until
    clock.advance(61)
    assert run().outcome == "completed"
    assert saved_messages(database) == list(range(1, 10)) and saved_messages(database, -2) == [1]


@pytest.mark.parametrize("busy", [1, 2])
def test_locked_database_is_tried_twice(database, run, channel, monkeypatch, busy):
    channel(*(message(n) for n in range(1, 10)))
    save, calls = collector.save_page, []

    def sometimes(*arguments, **options):
        calls.append(1)
        if len(calls) in range(2, 2 + busy):
            raise DatabaseBusy
        return save(*arguments, **options)

    monkeypatch.setattr(collector, "save_page", sometimes)
    report = run()
    if busy == 1:
        assert outcomes(report) == CAUGHT_UP and saved_messages(database) == list(range(1, 10))
    else:
        assert outcomes(report) == [(-1, "failed", "DatabaseBusy")] and position(database) == 3


def test_failing_database_ends_the_run(database, run, channel, telegram, monkeypatch):
    """The disk is full: nothing more can be saved, not even the result."""
    channel(*(message(n) for n in range(1, 10)))

    def full(*_arguments, **_options):
        raise DatabaseError("full")

    for name in ("save_page", "finish_channel", "finish_run"):
        monkeypatch.setattr(collector, name, full)
    report = run()
    assert (report.outcome, report.reason) == ("failed", "DatabaseError")
    monkeypatch.undo()
    monkeypatch.setattr(collector, "PAGE_SIZE", 3)
    assert run().outcome == "completed"
    assert values(database, "SELECT outcome FROM runs") == [("failed",), ("completed",)]
    assert saved_messages(database) == list(range(1, 10))


# Stop

def test_stop_between_two_pages(database, run, channel, telegram):
    channel(*(message(n) for n in range(1, 10)))
    stop = threading.Event()
    telegram.before = lambda name, _number: stop.set() if name == "next_page" else None
    report = run(stop=stop)
    assert (report.outcome, report.reason, outcomes(report)) == ("stopped", None, [(-1, "stopped", None)])
    assert telegram.names().count("next_page") == 1
    assert position(database) == 3  # the page that was asked for is still saved


def test_stop_does_not_wait_for_the_end_of_a_pause(run, channel, telegram, database, clock):
    channel(message(1))
    stop = threading.Event()
    telegram.before = failing(RateLimited(60), name="newest_page")
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        if len(slept) == 10:
            stop.set()

    assert collect(database, telegram, clock=clock, sleep=sleep, stop=stop).outcome == "stopped"
    assert len(slept) == 10


@pytest.mark.parametrize("name", ["find_channel", "last_id_before", "newest_page", "next_page"])
def test_ctrl_c(database, run, channel, telegram, name):
    channel(*(message(n) for n in range(1, 10)))
    telegram.before = failing(KeyboardInterrupt(), name=name)
    report = run()
    assert (report.outcome, outcomes(report)) == ("stopped", [(-1, "stopped", None)])
    assert values(database, "SELECT outcome FROM runs") == [("stopped",)]
    run()
    assert saved_messages(database) == list(range(1, 10))


# Messages that cannot be read

def test_unreadable_messages_are_tried_again_in_later_runs(database, run, channel, telegram, clock):
    channel(*(message(n) for n in (1, 3, 4, 5, 6, 7, 8)), n2=UNREADABLE)
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == [1, 3, 4, 5, 6, 7, 8]
    run()
    assert "messages" not in telegram.names()  # not due yet
    clock.advance(RETRY_AFTER.total_seconds())
    telegram.history[-1][2] = message(2)
    run()
    assert ("messages", -1, 2) in telegram.requests
    assert saved_messages(database) == list(range(1, 9)) and position(database) == 8
    telegram.requests.clear()
    clock.advance(RETRY_AFTER.total_seconds())
    run()
    assert "messages" not in telegram.names()


def test_unreadable_message_is_given_up_after_some_attempts(database, run, channel, telegram, clock):
    channel(*(message(n) for n in range(2, 9)), n1=UNREADABLE)
    for _ in range(MAX_FAILURES + 3):
        run()
        clock.advance(RETRY_AFTER.total_seconds())
    assert telegram.names().count("messages") == MAX_FAILURES - 1  # the first attempt was the page
    assert values(database, "SELECT failure_count, resolved_at IS NULL FROM message_issues") == [(MAX_FAILURES, 1)]


def test_unreadable_message_that_was_deleted(database, run, channel, telegram, clock):
    channel(*(message(n) for n in range(2, 9)), n1=UNREADABLE)
    run()
    del telegram.history[-1][1]
    clock.advance(RETRY_AFTER.total_seconds())
    run()
    assert values(database, "SELECT resolved_at IS NOT NULL FROM message_issues") == [(1,)]


def test_new_messages_are_read_in_all_channels_before_retries(database, run, channel, telegram, clock):
    add_channel(database, TWO, clock=clock)
    telegram.add(TWO, message(1))
    channel(*(message(n) for n in range(2, 6)), n1=UNREADABLE)
    run()
    clock.advance(RETRY_AFTER.total_seconds())
    telegram.requests.clear()
    run()
    assert telegram.requests == [
        ("find_channel", -1), ("newest_page", -1), ("find_channel", -2), ("newest_page", -2), ("messages", -1, 1),
    ]


@pytest.mark.parametrize(("error", "outcome", "reason", "counts"), [
    (RuntimeError("private text"), "failed", "RuntimeError", True),
    (IncompleteAnswer(), "completed", None, True),
    (ChannelUnavailable(), "completed", None, False),
    (ConnectionLost(), "failed", "connection_lost", False),
    (RateLimited(3600), "stopped", "rate_limited", False),
    (AccountLimited(), "failed", "account_limited", False),
    (NotSignedIn(), "failed", "not_signed_in", False),
    (KeyboardInterrupt(), "stopped", None, False),
])
def test_retry_that_always_fails_never_blocks_new_messages(
    database, run, channel, telegram, clock, error, outcome, reason, counts
):
    add_channel(database, TWO, clock=clock)
    telegram.add(TWO, message(1))
    channel(*(message(n) for n in range(2, 6)), n1=UNREADABLE)
    run()

    def before(name, _number):
        if name == "messages":
            raise error

    telegram.before = before
    for number in range(6, 14):
        clock.advance(3600)
        telegram.history[-1][number] = message(number)
        telegram.history[-2][number] = message(number)
        report = run()
        assert outcomes(report) == [(-1, "caught_up", None), (-2, "caught_up", None)]
        assert position(database) == position(database, -2) == number
        if number == 6:
            assert (report.outcome, report.reason) == (outcome, reason)
    assert saved_messages(database) == list(range(2, 14))
    assert values(database, "SELECT failure_count, resolved_at IS NULL FROM message_issues") == [
        (MAX_FAILURES if counts else 1, 1)
    ]
    assert report.outcome == ("completed" if counts else outcome)  # after the last attempt nothing fails any more
    telegram.before = None
    clock.advance(3600)
    telegram.history[-1][1] = message(1)
    run()
    assert (1 in saved_messages(database)) is not counts


@pytest.mark.parametrize("answer", [
    Page(), Page((message(3),)), Page((message(1), message(3))), Page((message(1),), after=0), Page((message(1),), (1,)),
])
def test_wrong_answer_to_a_retry_counts_as_a_failure(database, run, channel, telegram, clock, monkeypatch, answer):
    channel(*(message(n) for n in range(2, 6)), n1=UNREADABLE)
    run()
    before = saved_messages(database)
    monkeypatch.setattr(telegram, "messages", lambda _channel, _ids: answer)
    for _ in range(MAX_FAILURES + 2):
        clock.advance(RETRY_AFTER.total_seconds())
        assert run().outcome == "completed"
    assert values(database, "SELECT failure_count, resolved_at IS NULL FROM message_issues") == [(MAX_FAILURES, 1)]
    assert saved_messages(database) == before and position(database) == 5


def test_one_bad_message_does_not_use_up_the_attempts_of_others(database, run, channel, telegram, clock):
    channel(*(message(n) for n in range(4, 9)), n1=UNREADABLE, n2=UNREADABLE, n3=UNREADABLE)
    run()
    telegram.history[-1] |= {2: message(2), 3: message(3)}

    def before(name, _number):
        if telegram.requests[-1] == ("messages", -1, 1):
            raise RuntimeError

    telegram.before = before
    clock.advance(RETRY_AFTER.total_seconds())
    assert run().outcome == "failed"
    assert run().outcome == "completed"  # message 1 is not due again yet
    assert saved_messages(database) == list(range(2, 9))
    assert values(database, "SELECT telegram_message_id, failure_count FROM message_issues"
                            " WHERE resolved_at IS NULL") == [(1, 2)]


def test_number_of_retries_in_a_run_is_limited(database, run, channel, telegram, clock, monkeypatch):
    monkeypatch.setattr(collector, "RETRIED_MESSAGES", 3)
    add_channel(database, TWO, clock=clock)
    unreadable = {f"n{n}": UNREADABLE for n in range(1, 5)}
    telegram.add(TWO, *(message(n) for n in (7, 8, 9)), **unreadable)
    channel(*(message(n) for n in (7, 8, 9)), **unreadable)
    run()
    for number in (-1, -2):
        telegram.history[number] |= {n: message(n) for n in range(1, 5)}
    clock.advance(RETRY_AFTER.total_seconds())
    counts = []
    for _ in range(4):
        telegram.requests.clear()
        run()
        counts.append(telegram.names().count("messages"))
    assert counts == [3, 3, 2, 0]
    assert saved_messages(database) == saved_messages(database, -2) == [1, 2, 3, 4, 7, 8, 9]


def test_retries_do_not_change_the_counters_of_new_messages(database, run, channel, telegram, clock):
    channel(*(message(n) for n in range(2, 6)), n1=UNREADABLE)
    run()
    clock.advance(RETRY_AFTER.total_seconds())
    telegram.history[-1] |= {1: message(1), 6: message(6)}
    run()
    run()
    assert values(database, "SELECT messages_read, new_links, outcome FROM collection_results") == [
        (5, 4, "caught_up"), (1, 2, "caught_up"), (0, 0, "caught_up"),
    ]


@pytest.mark.parametrize("saved_before_the_crash", [False, True])
def test_crash_during_a_retry_loses_and_repeats_nothing(
    database, run, channel, telegram, clock, monkeypatch, saved_before_the_crash
):
    channel(*(message(n) for n in range(2, 6)), n1=UNREADABLE)
    run()
    clock.advance(RETRY_AFTER.total_seconds())
    telegram.history[-1] |= {1: message(1), 6: message(6)}
    original = collector.save_page

    def crash(database, number, page, **options):
        if page.after is not None:
            return original(database, number, page, **options)
        if saved_before_the_crash:
            original(database, number, page, **options)
        raise SystemExit

    monkeypatch.setattr(collector, "save_page", crash)
    with pytest.raises(SystemExit):
        run()
    assert position(database) == 6 and set(range(2, 7)) <= set(saved_messages(database))
    monkeypatch.undo()
    assert run().outcome == "completed"
    assert saved_messages(database) == list(range(1, 7))
    assert values(database, "SELECT failure_count, resolved_at IS NULL FROM message_issues") == [(1, 0)]
    assert values(database, "SELECT sum(messages_read), sum(new_links) FROM collection_results") == [(6, 6)]


def test_remembered_rate_limit_of_a_retry_still_counts_for_the_whole_account(database, run, channel, telegram, clock):
    channel(*(message(n) for n in range(2, 6)), n1=UNREADABLE)
    run()
    clock.advance(RETRY_AFTER.total_seconds())
    telegram.before = failing(RateLimited(3600), name="messages")
    assert (run().outcome, position(database)) == ("stopped", 5)
    telegram.requests.clear()
    telegram.history[-1][6] = message(6)
    clock.advance(60)
    report = run()
    assert (report.outcome, report.reason, telegram.requests) == ("stopped", "rate_limited", [])
    telegram.history[-1][1] = message(1)
    clock.advance(3600)
    assert run().outcome == "completed"
    assert telegram.names() == ["find_channel", "newest_page", "messages"]
    assert saved_messages(database) == list(range(1, 7))


# Several processes and crashes

def test_second_collector_is_refused(database, run, channel, telegram, path, start_python):
    channel(message(1))
    lock = path.with_name("collector.lock")
    other = start_python(WORKER, "hold-lock", lock, stdin=subprocess.PIPE)
    word, number = other.stdout.readline().split()
    assert word == b"locked"
    with pytest.raises(AlreadyCollecting):
        run()
    assert telegram.requests == [] and values(database, "SELECT * FROM runs") == []
    # Like a crash. In a virtual environment on Windows, ``other`` is only a launcher that ends after the real process.
    os.kill(int(number), signal.SIGTERM)
    other.wait(30)
    assert outcomes(run()) == CAUGHT_UP


def test_lock_is_released_after_an_error(tmp_path):
    for _ in range(2):
        with pytest.raises(KeyError):
            with only_one(tmp_path / "lock"):
                with pytest.raises(AlreadyCollecting):
                    with only_one(tmp_path / "lock"):
                        pass
                raise KeyError


@pytest.fixture
def handles(monkeypatch):
    """The file handles that the lock opened."""
    opened, original = [], os.open

    def remember(*arguments, **options):
        opened.append(original(*arguments, **options))
        return opened[-1]

    monkeypatch.setattr(locking.os, "open", remember)
    return opened


def assert_closed(handles):
    assert handles
    for handle in handles:
        with pytest.raises(OSError):
            os.fstat(handle)


TAKEN = {"EACCES"} if os.name == "nt" else {"EAGAIN", "EWOULDBLOCK"}


@pytest.mark.parametrize("name", [
    "EACCES", "EAGAIN", "EWOULDBLOCK", "EPERM", "EBADF", "EINVAL", "EIO", "ENOLCK", "EOPNOTSUPP", "ENOSPC",
])
def test_only_a_lock_that_is_taken_means_another_collector(tmp_path, monkeypatch, handles, name):
    code = getattr(errno, name)

    def fail(_handle):
        raise OSError(code, "invented")

    monkeypatch.setattr(locking, "_lock", fail)
    expected = AlreadyCollecting if code in {getattr(errno, taken) for taken in TAKEN} else OSError
    with pytest.raises(expected) as caught:
        with only_one(tmp_path / "lock"):
            raise AssertionError("the lock was not taken")
    assert expected is AlreadyCollecting or caught.value.errno == code
    assert_closed(handles)


def test_real_lock_errors_of_this_system(tmp_path, handles):
    with only_one(tmp_path / "lock"):
        with pytest.raises(AlreadyCollecting):
            with only_one(tmp_path / "lock"):
                pass
    assert len(handles) == 2
    assert_closed(handles)
    for wrong in (tmp_path, tmp_path / "missing" / "lock"):
        with pytest.raises(OSError):
            with only_one(wrong):
                pass
    handle = os.open(tmp_path / "lock", os.O_RDWR)
    os.close(handle)
    with pytest.raises(OSError) as caught:
        locking._lock(handle)
    assert caught.value.errno == errno.EBADF


@pytest.mark.skipif(os.name != "nt", reason="Windows cannot lock a pipe, other systems can")
def test_pipe_on_windows_is_no_other_collector(tmp_path, monkeypatch):
    reader, writer = os.pipe()
    monkeypatch.setattr(locking.os, "open", lambda *_arguments, **_options: reader)
    with pytest.raises(OSError) as caught:
        with only_one(tmp_path / "lock"):
            pass
    os.close(writer)
    assert caught.value.errno == errno.EINVAL
    assert_closed([reader])


def test_run_that_a_crash_left_open_is_closed(database, run, channel, clock):
    channel(message(1))
    start_run(database, RunKind.COLLECT, clock=clock)
    start_run(database, RunKind.PROCESS, clock=clock)
    run()
    assert values(database, "SELECT kind, outcome FROM runs") == [
        ("collect", "failed"), ("process", None), ("collect", "completed"),
    ]


def test_crash_at_any_moment_loses_and_repeats_nothing(tmp_path, run_python, monkeypatch):
    monkeypatch.setattr(collector, "PAGE_SIZE", 3)

    def prepare(path):
        with Database.initialize(path) as database:
            add_channel(database, ONE, clock=lambda: NOW)
            add_channel(database, TWO, clock=lambda: NOW)

    def finish(path):
        with Database.open(path) as database:
            report = collect(database, example_telegram(), clock=lambda: NOW, sleep=lambda _seconds: None)
            assert report.outcome == "completed" and database.problems() == []
            return found(database)

    prepare(tmp_path / "expected.sqlite3")
    expected = finish(tmp_path / "expected.sqlite3")
    assert [len(part) for part in expected] == [8, 7, 8, 1, 2]
    crashes = 0
    for number in range(1, 400, 9):
        path = tmp_path / f"{number}.sqlite3"
        prepare(path)
        code, _, errors = run_python(WORKER, "collect", path, number)
        assert code in (0, 9), errors
        with Database.open(path) as database:
            for channel, last in values(
                database,
                "SELECT telegram_id, last_message_id FROM channel_progress JOIN channels c ON c.id = channel_id",
            ):
                complete = [m for c, m in expected[0] if c == channel and m <= last]
                assert saved_messages(database, channel) == complete
        assert finish(path) == expected
        if code == 0:
            break
        crashes += 1
    assert code == 0 and crashes >= 8


# The boundary

def test_collector_works_without_telethon(run_python):
    code, output, errors = run_python("-c", (
        "import sys; import udemy_app.services.collector, udemy_app.telegram.gateway;"
        "print([name for name in ('telethon', 'socket', 'ssl', 'asyncio') if name in sys.modules])"
    ))
    assert (code, output.strip()) == (0, b"[]"), errors
