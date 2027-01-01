"""
The Telethon gateway, with the real library in front of a simulated server.

Nothing uses the network, a real account, a real API ID or a session file.
"""

import asyncio
import logging
import signal
import socket
import threading
from datetime import datetime, timedelta, timezone
from random import Random

import pytest

pytest.importorskip("telethon")

from telethon import errors  # noqa: E402
from telethon.sessions import StringSession  # noqa: E402
from telethon.tl import functions, types  # noqa: E402

from fake_telethon import FOLDER, NOW, ONE, SECRET_HASH, TWO, FakeServer, post, service  # noqa: E402
from udemy_app.clock import to_text  # noqa: E402
from udemy_app.domain.extraction import extract_links  # noqa: E402
from udemy_app.domain.telegram import Button, Channel, TextLink  # noqa: E402
from udemy_app.errors import DatabaseBusy  # noqa: E402
from udemy_app.services import collection, collector  # noqa: E402
from udemy_app.services.channels import add_channel, list_channels  # noqa: E402
from udemy_app.services.collection import MAX_FAILURES, RETRY_AFTER, Request, waiting_until  # noqa: E402
from udemy_app.services.collector import collect  # noqa: E402
from udemy_app.telegram import client as client_module  # noqa: E402
from udemy_app.telegram.client import CLOCK_TOLERANCE, TelethonGateway  # noqa: E402
from udemy_app.telegram.gateway import (  # noqa: E402
    AccountLimited, ApiIdRefused, ChannelUnavailable, ConnectionLost, GatewayError, IncompleteAnswer, NotSignedIn,
    RateLimited, WrongClock,
)

WEEK = timedelta(days=7)
CAUGHT_UP = [(ONE.telegram_id, "caught_up", None)]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """asyncio needs its own local socket pair, which exists before a test can send anything."""
    def refuse(*_arguments, **_options):
        raise AssertionError("a test tried to use the network")

    monkeypatch.setattr("telethon.network.connection.connection.Connection.connect", refuse)
    monkeypatch.setattr(asyncio.BaseEventLoop, "create_connection", refuse)
    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture(autouse=True)
def no_real_waiting(monkeypatch):
    """Telethon itself pauses for two seconds after an internal error of the server."""
    sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda _seconds, *_result: sleep(0))


class World:
    """Telegram's time, the computer's clock and the time since the start can all differ."""

    def __init__(self):
        self.server = FakeServer()
        self.since_start = 0.0
        self.wrong_by = timedelta()
        self.pauses = []
        self.opened = []

    def clock(self):
        return self.server.now + self.wrong_by

    def advance(self, seconds):
        self.server.now += timedelta(seconds=seconds)
        self.since_start += seconds

    def sleep(self, seconds):
        self.pauses.append(seconds)
        self.advance(seconds)

    def gateway(self, client=None, **options):
        gateway = TelethonGateway(
            client or self.server.client(), clock=self.clock, monotonic=lambda: self.since_start, **options,
        )
        self.opened.append(gateway)
        return gateway


@pytest.fixture
def world():
    world = World()
    yield world
    for gateway in world.opened:
        gateway.close()
    assert world.server.connections == world.server.disconnections


@pytest.fixture
def server(world):
    return world.server


@pytest.fixture
def gateway(world):
    return world.gateway()


@pytest.fixture
def run(database, world):
    """A complete run with a new gateway, like a new start of the program."""
    def run(**options):
        with world.gateway(timeout=options.pop("timeout", 30.0)) as gateway:
            return collect(database, gateway, clock=world.clock, sleep=world.sleep, **options)

    return run


@pytest.fixture
def channel(database, server):
    def fill(*messages, channel=ONE):
        add_channel(database, channel)
        server.add(channel, *messages)

    return fill


def values(database, sql):
    return [tuple(row) for row in database.query(sql)]


def saved_messages(database, channel=ONE):
    return [row[0] for row in database.query(
        "SELECT telegram_message_id FROM messages JOIN channels ON channels.id = channel_id"
        " WHERE telegram_id = ? ORDER BY 1", (channel.telegram_id,),
    )]


def position(database, channel=ONE):
    return {c.channel.telegram_id: c.last_message_id for c in list_channels(database)}[channel.telegram_id]


def outcomes(report):
    return [(c.channel.telegram_id, str(c.outcome), c.reason) for c in report.channels]


def numbers(page):
    return [m.id for m in page.messages], list(page.empty_ids), list(page.unreadable_ids), page.after


def failing(error, *, name=None, times=1):
    left = [times]

    def before(request):
        if left[0] and name in (None, type(request).__name__.removesuffix("Request")):
            left[0] -= 1
            raise error() if isinstance(error, type) else error

    return before


def dropping(*missing, name="GetMessages"):
    """Telegram's answer to one kind of request lacks these messages."""
    def change(request, answer):
        if type(request).__name__ == f"{name}Request":
            answer.messages = [m for m in answer.messages if m.id not in missing]
        return answer

    return change


# Channels

def test_channel_is_found_by_name_and_later_by_number(gateway, server):
    server.add(ONE)
    assert gateway.find_channel(Channel(ONE.telegram_id, "one")) == ONE
    assert server.names() == ["GetConfig", "ResolveUsername"]
    server.channels[ONE.telegram_id].username = None
    server.channels[ONE.telegram_id].usernames = [types.Username("old"), types.Username("new", active=True)]
    server.channels[ONE.telegram_id].title = "Changed"
    assert gateway.find_channel(ONE) == Channel(ONE.telegram_id, "new", "Changed")
    assert server.names()[2:] == ["GetChannels"]


def test_channel_that_cannot_be_read(gateway, server):
    server.add(ONE)
    with pytest.raises(ChannelUnavailable):
        gateway.find_channel(Channel(ONE.telegram_id))  # no name, and this account has never seen it
    with pytest.raises(ChannelUnavailable):
        gateway.find_channel(TWO)  # nobody has this name
    server.channels[ONE.telegram_id].access_hash = None
    with pytest.raises(ChannelUnavailable):
        gateway.find_channel(ONE)
    server.channels[ONE.telegram_id] = types.ChannelForbidden(1234567890, 77, "One")
    server.channels[ONE.telegram_id].username = "one"
    with pytest.raises(ChannelUnavailable):
        gateway.find_channel(ONE)


def test_name_that_now_belongs_to_another_channel(gateway, server, database, run):
    server.add(Channel(TWO.telegram_id, "one", "Another"), post(1))
    assert gateway.find_channel(ONE).telegram_id == TWO.telegram_id
    with pytest.raises(ChannelUnavailable):
        gateway.newest_page(ONE, 100)
    add_channel(database, ONE)
    assert outcomes(run()) == [(ONE.telegram_id, "failed", "different_channel")]


# Messages

def test_message_becomes_a_plain_object(gateway, server):
    edited = NOW - timedelta(hours=1)
    text = "😀 Enroll https://a.example/x here"
    server.add(ONE, post(
        5, text, edit_date=edited,
        entities=[
            types.MessageEntityBold(0, 2), types.MessageEntityUrl(10, 19),
            types.MessageEntityTextUrl(30, 4, f"{FOLDER}5"),
        ],
        reply_markup=types.ReplyInlineMarkup([
            types.KeyboardInlineButtonRow([
                types.KeyboardInlineButton("Enroll Now", types.InlineButtonTypeUrl(f"{FOLDER}6")),
                types.KeyboardInlineButton("Vote", types.InlineButtonTypeCallback(b"x")),
            ]),
            types.KeyboardInlineButtonRow([
                types.KeyboardInlineButton("Shop", types.InlineButtonTypeUrl("https://b.example/")),
            ]),
        ]),
    ))
    message, = gateway.messages(ONE, [5]).messages
    assert (message.text, message.posted_at, message.edited_at) == (text, NOW - timedelta(days=1), edited)
    assert message.links == (TextLink(10, 19), TextLink(30, 4, f"{FOLDER}5"))
    assert message.buttons == (Button("Enroll Now", f"{FOLDER}6"), Button("Vote"), Button("Shop", "https://b.example/"))
    assert [link.url for link in extract_links(message).links] == ["https://a.example/x", f"{FOLDER}5", f"{FOLDER}6"]
    assert type(message).__module__ == "udemy_app.domain.telegram"


def test_every_kind_of_entry_has_its_group(gateway, server):
    rich = types.RichMessage([types.PageBlockDivider()], [], [])
    server.add(
        ONE, service(1), post(2), post(4, ""), post(5, "", rich_message=rich), post(6, rich_message=rich),
        post(7, "", media=types.MessageMediaUnsupported()),
    )
    assert numbers(gateway.newest_page(ONE, 100)) == ([1, 2, 4, 6, 7], [3], [5], 0)
    assert numbers(gateway.next_page(ONE, 0, 100)) == ([1, 2, 4, 6, 7], [3], [5], 0)
    assert numbers(gateway.messages(ONE, [5, 3, 2])) == ([2], [3], [5], None)


def test_message_that_cannot_be_converted_hides_no_other(gateway, server, monkeypatch):
    server.add(ONE, *(post(n) for n in range(1, 5)))
    convert = client_module._message

    def broken(entry):
        if entry.id == 2:
            raise AttributeError("private text")
        return convert(entry)

    monkeypatch.setattr(client_module, "_message", broken)
    assert numbers(gateway.newest_page(ONE, 100)) == ([1, 3, 4], [], [2], 0)


def test_unreadable_message_is_tried_again_and_then_given_up(database, run, channel, world):
    channel(post(1), post(2, "", rich_message=types.RichMessage([types.PageBlockDivider()], [], [])), post(3))
    for _ in range(MAX_FAILURES + 2):
        assert outcomes(run()) == CAUGHT_UP
        world.advance(RETRY_AFTER.total_seconds())
    assert values(database, "SELECT telegram_message_id, kind, failure_count, next_attempt_at FROM message_issues") == [
        (2, "unreadable_message", MAX_FAILURES, None),
    ]


# Pages and completeness

@pytest.mark.parametrize("count", [0, 1, 2, 3, 4, 99, 100, 101, 200, 250])
@pytest.mark.parametrize("gaps", [(), (2,), (3, 4, 5), tuple(range(20, 140))])
def test_all_pages_together_are_the_whole_history(server, gateway, count, gaps):
    exist = [n for n in range(1, count + 1) if n not in gaps]
    server.add(ONE, *(post(n) for n in exist))
    after, read = 0, []
    while (page := gateway.next_page(ONE, after, 100)).ids:
        assert page.after == after and sorted(page.ids) == list(range(after + 1, max(page.ids) + 1))
        read += [m.id for m in page.messages]
        after = max(page.ids)
    assert read == exist and after == max(exist, default=0)
    newest = gateway.newest_page(ONE, 100)
    if exist:
        assert [m.id for m in newest.messages] == [n for n in exist[-100:] if n > newest.after]
        assert sorted(newest.ids) == list(range(newest.after + 1, exist[-1] + 1))
    else:
        assert newest.ids == () and newest.after is None


@pytest.mark.parametrize("gap", [98, 99, 100, 101, 297, 1000])
def test_newest_page_with_a_large_gap_is_shorter_but_never_uncertain(server, gateway, database, run, channel, gap):
    channel(post(1), post(2 + gap))
    page = gateway.newest_page(ONE, 100)
    assert sorted(page.ids) == list(range(page.after + 1, gap + 3))
    assert page.after == (gap - 98 if gap > 99 else 0)
    assert asked_numbers(server) == [[*range(gap + 1, max(1, gap - 98), -1), gap + 2]]
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == [1, 2 + gap] and position(database) == 2 + gap


@pytest.mark.parametrize("missing", [(1,), (5,), (9,), (4, 5, 6), (8, 9), tuple(range(1, 9))])
def test_message_that_the_history_leaves_out_is_not_lost(database, server, run, channel, missing):
    """The list looks normal, because gaps are normal. Asking for the gaps shows the difference."""
    channel(*(post(n) for n in range(1, 10)))
    server.hidden = missing
    assert outcomes(run()) == CAUGHT_UP
    server.hidden = ()
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == list(range(1, 10))


@pytest.mark.parametrize("missing", [(1,), (5,), (9,), (8, 9), (1, 2, 3), tuple(range(1, 10))])
@pytest.mark.parametrize("size", [3, 100])
def test_number_without_an_answer_makes_the_page_incomplete(
    database, server, run, channel, monkeypatch, missing, size
):
    monkeypatch.setattr(collector, "PAGE_SIZE", size)
    channel(*(post(n) for n in range(1, 10) if n != 5))
    server.change = dropping(*missing)
    report = run()
    assert (report.outcome, outcomes(report)) in (
        ("failed", [(ONE.telegram_id, "failed", "incomplete_answer")]),
        ("completed", CAUGHT_UP),  # this number was in the list
    )
    done = position(database) or 0
    assert saved_messages(database) == [n for n in range(1, done + 1) if n != 5]
    server.change = None
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == [1, 2, 3, 4, 6, 7, 8, 9]


def test_partial_answer_is_repeated_until_it_is_complete(database, server, run, channel, monkeypatch, world):
    monkeypatch.setattr(collector, "PAGE_SIZE", 3)
    channel(*(post(n) for n in range(1, 10)))
    server.hidden = (2, 5, 8)
    answers = []

    def change(request, answer):
        if isinstance(request, functions.channels.GetMessagesRequest) and len(answers) < 3:
            answers.append(answer)
            answer.messages = answer.messages[:-1]
        return answer

    server.change = change
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == list(range(1, 10)) and len(answers) == 3


def tampered(change_messages, name):
    def change(request, answer):
        if type(request).__name__ == f"{name}Request" and answer.messages:
            answer.messages = change_messages(answer.messages)
        return answer
    return change


def of_another_channel(messages):
    other = post(messages[0].id)
    other.peer_id = types.PeerChannel(1)
    return [other, *messages[1:]]


@pytest.mark.parametrize("name", ["GetHistory", "GetMessages"])
@pytest.mark.parametrize("change", [
    lambda m: [*m, m[0]],  # twice the same
    lambda m: [*m, types.MessageEmpty(m[0].id, None)],  # both read and deleted
    of_another_channel,
    lambda m: [*m[1:], types.MessageEmpty(0, None)],
])
def test_contradictory_answer_is_refused(gateway, server, name, change):
    server.add(ONE, *(post(n) for n in (1, 2, 4)))
    server.change = tampered(change, name)
    for ask in (lambda: gateway.newest_page(ONE, 100), lambda: gateway.next_page(ONE, 0, 100)):
        with pytest.raises(IncompleteAnswer):
            ask()


def test_number_that_was_not_asked_for_is_refused(gateway, server):
    server.add(ONE, *(post(n) for n in range(1, 5)))
    server.change = tampered(lambda m: [*m, types.MessageEmpty(99, None)], "GetMessages")
    with pytest.raises(IncompleteAnswer):
        gateway.messages(ONE, [2])


def test_order_of_an_answer_does_not_matter(gateway, server):
    server.add(ONE, *(post(n) for n in (1, 2, 4, 7)))
    expected = gateway.newest_page(ONE, 100), gateway.next_page(ONE, 0, 100)
    for name in ("GetHistory", "GetMessages"):
        server.change = tampered(lambda m: [*m[2:], *m[:2]], name)
        assert (gateway.newest_page(ONE, 100), gateway.next_page(ONE, 0, 100)) == expected


def test_empty_channel_and_missing_list_are_different(database, gateway, server, run, channel):
    channel()
    assert gateway.newest_page(ONE, 100).ids == () and gateway.next_page(ONE, 0, 100).ids == ()
    assert outcomes(run()) == CAUGHT_UP
    server.post(ONE, post(1))
    server.change = dropping(1, name="GetHistory")  # the answer still says that there is one message
    assert outcomes(run()) == [(ONE.telegram_id, "failed", "incomplete_answer")]
    server.change = lambda request, answer: (
        types.messages.MessagesNotModified(1) if isinstance(request, functions.messages.GetHistoryRequest) else answer
    )
    with pytest.raises(IncompleteAnswer):
        gateway.newest_page(ONE, 100)
    server.change = None
    assert outcomes(run()) == CAUGHT_UP and saved_messages(database) == [1]


def test_number_that_does_not_exist_yet_is_never_read_as_deleted(gateway, server):
    server.add(ONE, *(post(n) for n in range(1, 6)))
    assert numbers(gateway.next_page(ONE, 3, 100)) == ([4, 5], [], [], 3)
    assert numbers(gateway.next_page(ONE, 5, 100)) == ([], [], [], 5)
    server.post(ONE, post(6), post(8))
    assert numbers(gateway.next_page(ONE, 5, 100)) == ([6, 8], [7], [], 5)
    assert max(i.id for r in server.asked("GetMessages") for i in r.id) == 8


# Older pages: list the messages, then ask for the gaps

def asked_numbers(server):
    return [[i.id for i in request.id] for request in server.asked("GetMessages")]


def read_all(gateway, limit=100):
    pages, after = [], 0
    while (page := gateway.next_page(ONE, after, limit)).ids:
        assert page.after == after and sorted(page.ids) == list(range(after + 1, max(page.ids) + 1))
        pages.append(page)
        after = max(page.ids)
        assert len(pages) < 1000
    return pages


@pytest.mark.parametrize("fills_up", [False, True])
@pytest.mark.parametrize(("exist", "after", "limit", "asked"), [
    pytest.param(range(1, 11), 0, 5, [], id="no gap"),
    pytest.param(range(1, 11), 7, 5, [], id="no gap at the end"),
    pytest.param([1, 2, 5, 6], 0, 4, [[3, 4, 6]], id="inside"),
    pytest.param([4, 5, 6], 0, 3, [[1, 2, 3, 6]], id="at the beginning"),
    pytest.param([1, 2, 3, 6], 0, 3, [], id="behind a full list: belongs to the next page"),
    pytest.param([1, 2, 3, 6], 3, 3, [[4, 5, 6]], id="that next page"),
    pytest.param([2, 4, 7, 8], 0, 4, [[1, 3, 5, 6, 8]], id="several"),
    pytest.param([1, 9], 0, 4, [[2, 3, 4, 5, 9]], id="larger than a page"),
    pytest.param([1, 9], 1, 1, [[2, 9]], id="one entry"),
])
def test_only_the_gaps_are_asked_for(gateway, server, exist, after, limit, asked, fills_up):
    """The last number of each request is the listed message that must be found again."""
    server.add(ONE, *(post(n) for n in exist))
    server.fills_up = fills_up
    page = gateway.next_page(ONE, after, limit)
    assert asked_numbers(server) == asked
    last = max(page.ids)
    assert last <= max(exist) and [m.id for m in page.messages] == [n for n in exist if after < n <= last]
    assert sorted(page.ids) == list(range(after + 1, last + 1))
    assert sorted(page.empty_ids) == [n for numbers in asked for n in numbers[:-1]]


def test_messages_that_disappear_from_the_end(gateway, server):
    server.add(ONE, *(post(n) for n in range(1, 11)))
    gateway.newest_page(ONE, 100)
    for number in range(7, 11):
        del server.history[ONE.telegram_id][number]
    assert numbers(gateway.next_page(ONE, 4, 100)) == ([5, 6], [7, 8, 9, 10], [], 4)
    assert numbers(gateway.next_page(ONE, 6, 100)) == ([], [7, 8, 9, 10], [], 6)
    assert asked_numbers(server) == [[7, 8, 9, 10, 6], [7, 8, 9, 10]]


@pytest.mark.parametrize("gap", [98, 99, 100, 101, 250, 1000])
def test_many_missing_numbers_need_several_requests(gateway, server, gap):
    server.add(ONE, post(1), post(gap + 2))
    pages = read_all(gateway)
    assert [m.id for page in pages for m in page.messages] == [1, gap + 2]
    assert [n for page in pages for n in page.empty_ids] == list(range(2, gap + 2))
    lookups = asked_numbers(server)
    assert len(lookups) == -(-gap // 99) and max(map(len, lookups)) <= 100
    server.requests.clear()
    gateway.newest_page(ONE, 100)
    assert max(map(len, asked_numbers(server))) <= 100


def test_random_histories_are_read_completely_and_only_once(server, gateway):
    """Whatever the list leaves out, and whatever its order."""
    for seed in range(60):
        random = Random(seed)
        count, share, limit = random.randint(1, 260), random.random(), random.choice([1, 3, 100])
        exist = sorted({n for n in range(1, count) if random.random() < share} | {count})
        server.add(ONE, *(post(n) for n in exist))
        server.hidden = tuple(n for n in exist[:-1] if random.random() < 0.1)
        server.fills_up = seed % 2 == 0
        server.change = tampered(lambda m, random=random: random.sample(m, len(m)), "GetHistory")
        gateway._newest.clear()
        read = [m.id for page in read_all(gateway, limit) for m in page.messages]
        assert read == exist, seed


@pytest.mark.parametrize("wrong", [
    pytest.param(lambda m: [], id="nothing"), pytest.param(lambda m: m[:1], id="one"),
    pytest.param(lambda m: m[1:], id="without the newest"), pytest.param(lambda m: m[::2], id="every second"),
])
def test_list_that_is_cut_off_leaves_nothing_out(gateway, server, wrong):
    server.add(ONE, *(post(n) for n in range(1, 251) if n % 7))
    gateway.newest_page(ONE, 100)
    server.change = tampered(wrong, "GetHistory")
    after, read = 0, []
    while after < 250:
        page = gateway.next_page(ONE, after, 100)
        read += [m.id for m in page.messages]
        after = max(page.ids)
    assert read == [n for n in range(1, 251) if n % 7]


def test_empty_list_is_checked_with_the_newest_message(gateway, server):
    server.add(ONE, *(post(n) for n in range(1, 6)))
    server.change = lambda request, answer: (
        server.messages([], 5) if getattr(request, "add_offset", 0) else answer
    )
    assert numbers(gateway.next_page(ONE, 2, 100)) == ([3, 4, 5], [], [], 2)


def test_deleted_message_in_the_list_is_not_used_as_proof(gateway, server):
    server.add(ONE, *(post(n) for n in (1, 2, 4)))
    server.change = tampered(lambda m: [types.MessageEmpty(5, None), *m], "GetHistory")
    assert numbers(gateway.next_page(ONE, 0, 100)) == ([1, 2, 4], [3, 5], [], 0)
    assert numbers(gateway.newest_page(ONE, 100)) == ([1, 2, 4], [3, 5], [], 0)
    assert asked_numbers(server) == [[3, 4], [3, 4]]


def test_list_of_the_wrong_place_leaves_nothing_out(gateway, server):
    """If Telegram ignored the place and always sent the newest messages, every number would be asked for."""
    server.add(ONE, *(post(n) for n in range(1, 451)))
    history = server.GetHistory

    def newest(request):
        request.offset_id = request.add_offset = 0
        return history(request)

    server.GetHistory = newest
    assert [m.id for page in read_all(gateway) for m in page.messages] == list(range(1, 451))


def test_entries_of_a_gap_keep_their_meaning(gateway, server):
    unreadable = post(4, "", rich_message=types.RichMessage([], [], []))
    server.add(ONE, post(1), post(3), unreadable, service(5), post(6))
    server.hidden = (3, 4, 5)
    assert numbers(gateway.next_page(ONE, 0, 100)) == ([1, 3, 5, 6], [2], [4], 0)


def test_listed_message_that_seems_deleted_proves_nothing(database, gateway, server, run, channel, monkeypatch):
    """If this account may not see the messages, all of them could look deleted."""
    channel(*(post(n) for n in (1, 2, 5, 6)))

    def hide(request, answer):
        if isinstance(request, functions.channels.GetMessagesRequest):
            answer.messages = [types.MessageEmpty(m.id, None) for m in answer.messages]
        return answer

    server.change = hide
    for ask in (lambda: gateway.newest_page(ONE, 100), lambda: gateway.next_page(ONE, 0, 100)):
        with pytest.raises(IncompleteAnswer):
            ask()
    monkeypatch.setattr(collector, "PAGE_SIZE", 2)
    assert outcomes(run()) == [(ONE.telegram_id, "failed", "incomplete_answer")]
    assert (position(database) or 0) <= 2
    server.change = None
    assert outcomes(run()) == CAUGHT_UP and saved_messages(database) == [1, 2, 5, 6]


def test_error_for_numbers_without_any_message_does_not_block(database, server, run, channel):
    """Telegram's libraries expect this error. The listed message in each request avoids it."""
    channel(*(post(n) for n in (*range(1, 51), *range(400, 600), 900)))

    def before(request):
        if isinstance(request, functions.channels.GetMessagesRequest):
            if not any(i.id in server.history[ONE.telegram_id] for i in request.id):
                raise rpc("MessageIdsEmptyError")()

    server.before = before
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == [*range(1, 51), *range(400, 600), 900]


def test_number_that_never_gets_an_answer_costs_a_limited_number_of_requests(database, server, run, channel, world):
    channel(*(post(n) for n in range(1, 501) if n != 150))
    channel(post(1), channel=TWO)
    server.change = dropping(150)
    for _ in range(3):
        server.requests.clear()
        world.pauses.clear()
        assert outcomes(run()) == [(ONE.telegram_id, "failed", "incomplete_answer"),
                                   (TWO.telegram_id, "caught_up", None)]
        assert position(database) == 100 and saved_messages(database) == list(range(1, 101))
        assert len(server.asked("GetMessages")) == 5 and sum(world.pauses) < 40
    server.change = None
    run()
    assert saved_messages(database) == [n for n in range(1, 501) if n != 150]


@pytest.mark.parametrize("step", ["GetHistory", "GetMessages"])
@pytest.mark.parametrize("seconds", [7, 3600])
def test_rate_limit_while_an_older_page_is_read(database, server, run, channel, world, step, seconds):
    exist = [n for n in range(1, 351) if n % 50]
    channel(*(post(n) for n in exist))
    run(page_limit=1)
    assert position(database) == 102
    seen = []

    def before(request):
        older_page = getattr(request, "add_offset", 0) or 150 in [i.id for i in getattr(request, "id", ())]
        if type(request).__name__ == f"{step}Request" and older_page:
            seen.append(request)
            if len(seen) == 1:
                raise rpc("FloodWaitError", capture=seconds)()

    server.before = before
    world.pauses.clear()
    report = run()
    if seconds == 7:
        assert outcomes(report) == CAUGHT_UP and 7 <= sum(world.pauses) <= 12
        assert len(seen) == {"GetHistory": 3, "GetMessages": 2}[step]  # two older pages, or one with number 150
    else:
        assert report.reason == "rate_limited" and len(seen) == 1 and position(database) == 102
        assert saved_messages(database) == [n for n in exist if n <= 102]
        server.requests.clear()
        assert run().reason == "rate_limited" and server.requests == []
        world.advance(3600)
        assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == exist


class ByNumber(TelethonGateway):
    """The earlier way: ask for every number."""

    def next_page(self, channel, after, limit):
        if self._newest.get(channel.telegram_id, 0) <= after:
            self._history(channel, 1)
        last = min(after + limit, self._newest.get(channel.telegram_id, 0))
        return client_module._page(self._by_number(channel, range(after + 1, last + 1)), after=after)


@pytest.mark.parametrize(("deleted", "before", "now"), [
    pytest.param(lambda n: False, (50, 5000, 51), (0, 0, 52), id="none"),
    pytest.param(lambda n: n % 1000 == 500, (50, 5000, 51), (5, 10, 57), id="few"),
    pytest.param(lambda n: n % 100 == 50, (50, 5000, 51), (50, 100, 102), id="one in each page"),
    pytest.param(lambda n: n % 5 == 0, (50, 4999, 51), (40, 1039, 82), id="every fifth"),
    pytest.param(lambda n: 1000 < n <= 4000, (50, 5000, 51), (31, 3031, 83), id="long gap"),
])
def test_requests_for_five_thousand_numbers(world, server, deleted, before, now):
    """
    Lookups, numbers in them, and all requests. Fewer lookups, but not fewer requests altogether:
    the lists are requests too. At worst, with a gap in every page, there are about twice as many.
    """
    exist = [n for n in range(1, 5001) if not deleted(n)]
    server.add(ONE, *(post(n) for n in exist))
    for kind, expected in ((ByNumber, before), (TelethonGateway, now)):
        with kind(server.client(), clock=world.clock, monotonic=lambda: 0.0) as gateway:
            gateway.newest_page(ONE, 1)
            server.requests.clear()
            assert [m.id for page in read_all(gateway) for m in page.messages] == exist
            lookups = asked_numbers(server)
            assert (len(lookups), sum(map(len, lookups)), len(server.requests)) == expected


# A large gap near the newest message (S4-4)

def with_gap(gap, *, older=()):
    """30 messages, then ``gap`` deleted ones, then 10 messages."""
    first = max(older, default=0) + 1
    old = [post(n, days=8) for n in older]
    return [*old, *(post(n) for n in (*range(first, first + 30), *range(first + 30 + gap, first + 40 + gap)))]


def allow_only(server, world, most, seconds=30):
    """An invented rate limit: so many numbers in so many seconds. Telegram's real limits are not known."""
    asked = []

    def before(request):
        world.advance(0.3)
        if isinstance(request, functions.channels.GetMessagesRequest):
            recent = [(time, count) for time, count in asked if time > world.since_start - seconds]
            if sum(count for _, count in recent) + len(request.id) > most:
                raise rpc("FloodWaitError", capture=int(recent[0][0] + seconds - world.since_start) + 1)()
            asked.append((world.since_start, len(request.id)))

    server.before = before


@pytest.mark.parametrize("most", [100, 200, 300])
@pytest.mark.parametrize("gap", [99, 100, 297, 1000])
def test_large_gap_does_not_block_the_first_collection(database, server, run, channel, world, gap, most):
    """With 297 deleted messages and 300 allowed numbers, every run used to end before anything was saved."""
    channel(*with_gap(gap, older=range(1, 121)))
    allow_only(server, world, most)
    positions = [0]
    for _ in range(5):
        report = run()
        positions.append(position(database) or 0)
        if report.outcome == "completed":
            break
        assert positions[-1] > positions[-2]
        world.advance((report.wait_until - world.clock()).total_seconds() + 1)
    assert outcomes(report) == CAUGHT_UP
    assert saved_messages(database) == [*range(121, 151), *range(151 + gap, 161 + gap)]
    assert position(database) == 160 + gap


@pytest.mark.parametrize("most", [100, 200, 300])
def test_large_gap_does_not_block_later_runs(database, server, run, channel, world, most):
    channel(*(post(n) for n in range(1, 338)))
    run()
    for number in range(31, 328):
        del server.history[ONE.telegram_id][number]
    world.advance(3600)
    allow_only(server, world, most)
    for number in range(338, 341):
        server.post(ONE, post(number, days=0))
        server.requests.clear()
        assert outcomes(run()) == CAUGHT_UP and position(database) == number
        assert len(server.asked("GetMessages")) == 1
        world.advance(3600)
    assert saved_messages(database) == list(range(1, 341))


@pytest.mark.parametrize(("gap", "found"), [(99, [5, 30, 130, 139]), (100, [131, 140]), (297, [328, 337])])
def test_edits_are_found_up_to_the_hundredth_missing_number(database, server, run, channel, gap, found):
    channel(*with_gap(gap))
    run()
    edited = (5, 30, 31 + gap, 40 + gap)
    for number in edited:
        server.post(ONE, post(number, f"{FOLDER}edited{number}", edit_date=NOW))
    before = saved_messages(database)
    for _ in range(2):
        assert outcomes(run()) == CAUGHT_UP
        urls = {url for url, in values(database, "SELECT original_url FROM discoveries") if "edited" in url}
        assert urls == {f"{FOLDER}edited{number}" for number in found}
        assert saved_messages(database) == before


@pytest.mark.parametrize("silent", [31, 100, 228, 229, 327])
def test_first_collection_stops_before_a_number_without_an_answer(database, server, run, channel, silent):
    """Both in the newest page, which begins at 229, and in the pages before it."""
    channel(*with_gap(297))
    channel(post(1), channel=TWO)
    server.change = dropping(silent)
    for _ in range(3):
        server.requests.clear()
        assert outcomes(run()) == [
            (ONE.telegram_id, "failed", "incomplete_answer"), (TWO.telegram_id, "caught_up", None),
        ]
        assert (position(database) or 0) < silent and len(server.asked("GetMessages")) <= 8
        assert saved_messages(database) == [n for n in range(1, 31) if n <= (position(database) or 0)]
    server.change = None
    assert outcomes(run())[0] == CAUGHT_UP[0]
    assert saved_messages(database) == [*range(1, 31), *range(328, 338)]


def test_number_without_an_answer_is_no_deleted_message_in_later_runs_either(database, server, gateway, run, channel):
    channel(*with_gap(297))
    run()
    before = everything(database)
    assert 300 in gateway.newest_page(ONE, 100).empty_ids
    server.change = dropping(300)
    with pytest.raises(IncompleteAnswer):
        gateway.newest_page(ONE, 100)
    server.requests.clear()
    assert outcomes(run()) == [(ONE.telegram_id, "failed", "incomplete_answer")]
    assert len(server.asked("GetMessages")) == 5 and everything(database) == before
    server.change = None
    server.post(ONE, post(338))
    assert outcomes(run()) == CAUGHT_UP and position(database) == 338


@pytest.mark.parametrize("first", [True, False], ids=["first collection", "later run"])
@pytest.mark.parametrize("error", [ConnectionError, asyncio.CancelledError, KeyboardInterrupt, "partial"])
def test_interruption_with_a_large_gap(database, server, run, channel, world, error, first):
    tables = ("discoveries", "jobs", "links", "messages", "collection_results", "channel_progress", "runs", "settings")
    later = [post(338, days=0), post(340, days=0)]

    def start_again():
        with database.transaction() as connection:
            for table in tables:
                connection.execute(f"DELETE FROM {table}")
        server.now, world.since_start = NOW, 0.0
        server.add(ONE, *with_gap(297))
        if not first:
            run()
            server.post(ONE, *later)
        server.requests.clear()

    channel(*with_gap(297))
    start_again()
    run()
    expected, requests = everything(database), len(server.requests)
    assert "GetMessages" in server.names()
    for number in range(1, requests + 1):
        start_again()
        server.before = lambda _request, number=number: (
            failing(error)(_request) if error != "partial" and len(server.requests) == number else None
        )
        server.change = lambda _request, answer, number=number: (
            tampered(lambda listed: listed[1:], type(_request).__name__.removesuffix("Request"))(_request, answer)
            if error == "partial" and len(server.requests) == number and hasattr(answer, "messages") else answer
        )
        run()
        last = position(database) or 0
        assert saved_messages(database) == [m for _, m, _ in expected[0] if m <= last]
        server.before = server.change = None
        run()
        assert everything(database) == expected, number


def test_random_first_collections_are_complete(database, server, run, channel):
    channel()
    for seed in range(40):
        random = Random(seed)
        with database.transaction() as connection:
            for table in ("discoveries", "jobs", "links", "messages", "collection_results", "channel_progress"):
                connection.execute(f"DELETE FROM {table}")
        count, share = random.randint(100, 700), random.random()
        exist = sorted({n for n in range(1, count) if random.random() < share} | {count})
        server.add(ONE, *(post(n) for n in exist))
        server.hidden = tuple(n for n in exist[:-1] if random.random() < 0.05)
        assert outcomes(run()) == CAUGHT_UP
        assert saved_messages(database) == exist and position(database) == count, seed


def test_messages_that_arrive_during_a_run_are_not_lost(database, server, run, channel, monkeypatch):
    monkeypatch.setattr(collector, "PAGE_SIZE", 3)
    channel(*(post(n) for n in range(1, 10)))

    def before(_request):
        if (number := max(server.history[ONE.telegram_id]) + 1) < 40:
            server.post(ONE, post(number, days=0))

    server.before = before
    run()
    server.before = None
    assert outcomes(run()) == CAUGHT_UP
    last = max(server.history[ONE.telegram_id])
    assert last > 15 and saved_messages(database) == list(range(1, last + 1))


def test_newest_hundred_messages_are_read_again_for_edits(database, server, run, channel):
    channel(*(post(n) for n in range(1, 151)))
    run()
    for number in (50, 51, 150):
        server.post(ONE, post(number, f"{FOLDER}edited{number}", edit_date=NOW))
    run()
    urls = {url for url, in values(database, "SELECT original_url FROM discoveries") if "edited" in url}
    assert urls == {f"{FOLDER}edited51", f"{FOLDER}edited150"}
    before = values(database, "SELECT * FROM discoveries")
    run()
    assert values(database, "SELECT * FROM discoveries") == before


# The start of the first collection

def around(start):
    return [
        post(2, at=start - timedelta(days=30)), post(5, at=start - timedelta(seconds=1)), post(6, at=start),
        post(9, at=start + timedelta(seconds=1)), post(12),
    ]


def test_first_collection_starts_exactly_seven_days_before(database, server, run, channel):
    channel(*around(NOW - WEEK))
    assert outcomes(run()) == CAUGHT_UP
    assert values(database, "SELECT first_message_id, last_message_id FROM channel_progress") == [(6, 12)]
    assert saved_messages(database) == [6, 9, 12]


@pytest.mark.parametrize("shift", [-3, -1, 0, 1, 3])
def test_search_by_time_that_is_not_exact_does_not_matter(gateway, server, shift):
    """It is not documented on which side of the limit the real answer begins."""
    start = NOW - WEEK
    server.add(ONE, *around(start))
    listed = sorted(server.history[ONE.telegram_id].values(), key=lambda m: -m.id)
    first = next(i for i, m in enumerate(listed) if m.date < start)

    def change(request, answer):
        if getattr(request, "offset_date", None):
            answer.messages = listed[max(0, first + shift):]
        return answer

    server.change = change
    assert gateway.last_id_before(ONE, start) == 5


def test_start_passes_over_messages_without_a_time_or_content(gateway, server):
    start = NOW - WEEK
    server.add(ONE, post(3, days=9), post(4, "", days=8, rich_message=types.RichMessage([], [], [])), post(8))
    assert gateway.last_id_before(ONE, start) == 3
    server.add(ONE, post(3), post(4))
    assert gateway.last_id_before(ONE, start) == 0
    server.add(ONE)
    assert gateway.last_id_before(ONE, start) == 0


def test_start_that_cannot_be_confirmed_is_refused(gateway, server):
    """The list ends far too early, and more old messages follow in every step."""
    server.add(ONE, *(post(n, days=9) for n in range(1, 500)))
    drop = dropping(*range(100, 500), name="GetHistory")
    server.change = lambda request, answer: drop(request, answer) if getattr(request, "offset_date", None) else answer
    with pytest.raises(IncompleteAnswer):
        gateway.last_id_before(ONE, NOW - WEEK)
    server.add(ONE, *(post(n, days=9) for n in range(1, 200)))
    assert gateway.last_id_before(ONE, NOW - WEEK) == 199


# Errors

def rpc(name, **details):
    return lambda: getattr(errors, name)(request=functions.messages.GetHistoryRequest(
        types.InputPeerChannel(1, 77), 0, None, 0, 1, 0, 0, 0,
    ), **details)


@pytest.mark.parametrize(("error", "expected"), [
    (ConnectionError, ConnectionLost), (OSError, ConnectionLost), (TimeoutError, ConnectionLost),
    (lambda: asyncio.IncompleteReadError(b"", 4), ConnectionLost), (asyncio.CancelledError, ConnectionLost),
    (errors.SecurityError, ConnectionLost), (lambda: errors.InvalidBufferError(b"x"), ConnectionLost),
    (rpc("ServerError", message="private text"), ConnectionLost), (rpc("RpcCallFailError"), ConnectionLost),
    (rpc("TimedOutError", message="Timeout"), ConnectionLost),
    (lambda: errors.TypeNotFoundError(1, b"private text"), IncompleteAnswer), (BufferError, IncompleteAnswer),
    (rpc("MessageIdsEmptyError"), IncompleteAnswer),
    (rpc("ChannelPrivateError"), ChannelUnavailable), (rpc("ChannelInvalidError"), ChannelUnavailable),
    (rpc("ForbiddenError", message="private text"), ChannelUnavailable),
    (rpc("AuthKeyUnregisteredError"), NotSignedIn), (rpc("SessionRevokedError"), NotSignedIn),
    (rpc("SessionPasswordNeededError"), NotSignedIn), (rpc("AuthKeyDuplicatedError"), NotSignedIn),
    (errors.AuthKeyNotFound, NotSignedIn),
    (rpc("UserDeactivatedBanError"), AccountLimited), (rpc("PeerFloodError"), AccountLimited),
    (rpc("FrozenMethodInvalidError"), AccountLimited), (rpc("FloodError", message="private text"), AccountLimited),
    (rpc("ApiIdInvalidError"), ApiIdRefused), (rpc("ApiIdPublishedFloodError"), ApiIdRefused),
    (rpc("BadRequestError", message="private text"), GatewayError),
    (rpc("RPCError", message="private text"), GatewayError),
])
def test_every_error_has_its_category(gateway, server, error, expected):
    server.add(ONE, post(1))
    gateway.find_channel(ONE)
    server.before = failing(error() if callable(error) else error)
    with pytest.raises(GatewayError) as caught:
        gateway.newest_page(ONE, 100)
    assert type(caught.value) is expected
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert "private" not in str(caught.value)
    assert [m.id for m in gateway.newest_page(ONE, 100).messages] == [1]  # with a new connection if necessary


@pytest.mark.parametrize(("error", "seconds"), [
    (rpc("FloodWaitError", capture=7), 7), (rpc("FloodWaitError", capture=0), 1),
    (rpc("FloodWaitError", capture=86400), 86400), (rpc("FloodPremiumWaitError", capture=61), 61),
    (rpc("SlowModeWaitError", capture=5), 5),
])
def test_rate_limit_is_passed_on_at_once(gateway, server, error, seconds):
    server.add(ONE, post(1))
    gateway.find_channel(ONE)
    asked = len(server.requests)
    server.before = failing(error())
    with pytest.raises(RateLimited) as caught:
        gateway.newest_page(ONE, 100)
    assert caught.value.seconds == seconds and len(server.requests) == asked + 1
    assert gateway.newest_page(ONE, 100).ids  # the collector decides when; nothing else holds it back


def test_refused_connection_without_a_time_is_a_rate_limit(gateway, server):
    server.add(ONE)
    server.before = failing(errors.InvalidBufferError((-429).to_bytes(4, "little", signed=True)))
    with pytest.raises(RateLimited) as caught:
        gateway.find_channel(ONE)
    assert caught.value.seconds == 60


def test_short_wait_is_waited_for_and_a_long_one_ends_the_run(database, server, run, channel, world):
    channel(*(post(n) for n in range(1, 4)))
    server.before = failing(rpc("FloodWaitError", capture=30)(), name="GetHistory")
    assert outcomes(run()) == CAUGHT_UP and sum(world.pauses) >= 30
    server.before = failing(rpc("FloodWaitError", capture=3600)(), name="GetHistory")
    report = run()
    assert (report.outcome, report.reason) == ("stopped", "rate_limited")
    asked = len(server.requests)
    assert run().reason == "rate_limited" and len(server.requests) == asked
    assert waiting_until(database, Request.HISTORY, clock=world.clock) == report.wait_until
    world.advance(3601)
    assert outcomes(run()) == CAUGHT_UP


def test_answer_that_never_comes(world, server):
    server.add(ONE, post(1))
    gateway = world.gateway(timeout=0.05)
    gateway.find_channel(ONE)
    waiting = [1, 2]
    server.change = lambda _request, answer: _Never() if waiting and waiting.pop() else answer
    for _ in range(2):
        with pytest.raises(ConnectionLost):
            gateway.newest_page(ONE, 100)
    assert gateway.newest_page(ONE, 100).ids == (1,)
    assert server.connections == 3


class _Never:
    """``FakeServer`` sends nothing for this."""


def test_failures_of_one_channel_do_not_stop_the_other(database, server, run, channel):
    channel(post(1))
    channel(post(1), channel=TWO)

    def before(request):
        if getattr(getattr(request, "peer", None), "channel_id", None) == 1234567890:
            raise error()

    for error, reason in (
        (ConnectionError, "connection_lost"), (rpc("ChannelPrivateError"), "channel_unavailable"),
        (rpc("BadRequestError", message="x"), "telegram_error"), (ZeroDivisionError, "ZeroDivisionError"),
    ):
        server.before = before
        report = run()
        assert (report.outcome, outcomes(report)) == (
            "completed", [(ONE.telegram_id, "failed", reason), (TWO.telegram_id, "caught_up", None)],
        )
        assert position(database) is None
    server.before = None
    assert run().outcome == "completed" and saved_messages(database) == saved_messages(database, TWO) == [1]


@pytest.mark.parametrize("name", ["AuthKeyUnregisteredError", "UserDeactivatedBanError", "ApiIdInvalidError"])
def test_problem_of_the_account_ends_the_run(database, server, run, channel, name):
    channel(post(1))
    channel(post(1), channel=TWO)
    server.before = failing(rpc(name)(), name="GetHistory")
    report = run()
    assert report.outcome == "failed" and len(report.channels) == 1 and position(database) is None


# Interruption

def everything(database):
    return (
        values(database, "SELECT telegram_id, telegram_message_id, posted_at FROM messages"
                         " JOIN channels c ON c.id = channel_id ORDER BY 1, 2"),
        values(database, "SELECT normalized_url, status FROM links JOIN jobs ON link_id = links.id ORDER BY 1"),
        values(database, "SELECT telegram_id, telegram_message_id, source, position FROM discoveries"
                         " JOIN messages m ON m.id = message_id JOIN channels c ON c.id = channel_id"
                         " ORDER BY 1, 2, 3, 4"),
        values(database, "SELECT channel_id, first_message_id, last_message_id FROM channel_progress ORDER BY 1"),
        values(database, "SELECT telegram_message_id, kind FROM message_issues ORDER BY 1"),
    )


def two_channels(channel):
    channel(service(1, days=20), post(3, days=8), *(post(n) for n in (5, 6, 7, 11, 12, 15)))
    channel(post(1), post(2), post(4), channel=TWO)


@pytest.mark.parametrize("error", [
    pytest.param(ConnectionError, id="connection"), pytest.param(asyncio.CancelledError, id="cancelled"),
    pytest.param(rpc("RpcCallFailError"), id="server"),
    pytest.param(rpc("FloodWaitError", capture=3600), id="long wait"),
    pytest.param(rpc("FloodWaitError", capture=5), id="short wait"), pytest.param(KeyboardInterrupt, id="ctrl c"),
    "signal", "partial", pytest.param(ZeroDivisionError, id="unknown"),
])
def test_interruption_at_every_request_loses_and_repeats_nothing(
    database, server, run, channel, world, monkeypatch, error
):
    monkeypatch.setattr(collector, "PAGE_SIZE", 3)
    two_channels(channel)
    tables = ("discoveries", "jobs", "links", "messages", "message_issues", "collection_results", "channel_progress")
    run()
    expected, requests = everything(database), len(server.requests)
    assert expected[3] == [(1, 4, 15), (2, 1, 4)] and requests >= 12

    for number in range(1, requests + 1):
        with database.transaction() as connection:
            for table in (*tables, "runs", "telegram_waits", "settings"):
                connection.execute(f"DELETE FROM {table}")
        server.requests.clear()

        def hit(number=number):
            return len(server.requests) == number

        def before(_request):
            if hit() and error == "signal":
                signal.raise_signal(signal.SIGINT)
            elif hit() and error != "partial":
                raise error() if isinstance(error, type) else error()

        def change(_request, answer):
            if hit() and error == "partial" and hasattr(answer, "messages"):
                answer.messages = answer.messages[1:]
            return answer

        server.before, server.change = before, change
        run()
        for saved in list_channels(database):  # never a position without its messages
            last = saved.last_message_id or 0
            read = [m for c, m, _ in expected[0] if c == saved.channel.telegram_id and m <= last]
            assert saved_messages(database, saved.channel) == read
        server.before = server.change = None
        world.advance(3600)
        run()
        assert everything(database) == expected, number
        server.now, world.since_start = NOW, 0.0  # the same week again


def test_ctrl_c_ends_a_waiting_request(world, server):
    server.add(ONE, post(1))
    gateway = world.gateway()
    gateway.find_channel(ONE)
    server.change = lambda _request, _answer: _Never()
    # A real Ctrl+C reaches the main thread. ``raise_signal`` in the timer's own thread would not wake it on Linux.
    if hasattr(signal, "pthread_kill"):
        timer = threading.Timer(0.2, signal.pthread_kill, [threading.main_thread().ident, signal.SIGINT])
    else:
        timer = threading.Timer(0.2, signal.raise_signal, [signal.SIGINT])
    timer.start()
    with pytest.raises(KeyboardInterrupt):
        gateway.newest_page(ONE, 100)
    timer.join()


def test_everything_is_closed(world, server):
    server.add(ONE, post(1))
    for error in (None, ZeroDivisionError, KeyboardInterrupt):
        client = server.client()
        try:
            with world.gateway(client) as gateway:
                gateway.find_channel(ONE)
                if error:
                    raise error
        except (ZeroDivisionError, KeyboardInterrupt):
            pass
        assert not client.is_connected()
        gateway.close()
        with pytest.raises(RuntimeError):
            gateway.find_channel(ONE)
    with world.gateway():  # never used
        pass


# The computer's clock (F-08)

WRONG = [timedelta(seconds=61), timedelta(days=1), timedelta(days=8), timedelta(days=3650)]


@pytest.mark.parametrize("wrong_by", [*WRONG, *(-w for w in WRONG)])
def test_wrong_clock_reads_and_saves_nothing(database, server, run, channel, world, wrong_by):
    channel(*around(NOW - WEEK))
    world.wrong_by = wrong_by
    for _ in range(2):
        report = run()
        assert (report.outcome, report.reason) == ("failed", "wrong_clock")
    assert set(server.names()) == {"GetConfig"}
    for table in ("channel_progress", "settings", "telegram_waits", "messages", "links", "message_issues"):
        assert values(database, f"SELECT count(*) FROM {table}") == [(0,)]
    world.wrong_by = timedelta()
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == [6, 9, 12]


@pytest.mark.parametrize("wrong_by", [timedelta(), CLOCK_TOLERANCE, -CLOCK_TOLERANCE])
def test_small_difference_is_accepted(run, channel, world, wrong_by):
    channel(post(1))
    world.wrong_by = wrong_by
    assert outcomes(run()) == CAUGHT_UP


TEN_YEARS = timedelta(days=3650)


def saved_with(database, moment):
    """Tables with a time from the day of ``moment``. The start and the end of a run itself do not count."""
    day = to_text(moment)[:10]
    tables = [name for name, in values(database, "SELECT name FROM sqlite_master WHERE type = 'table'")]
    return [t for t in tables if t != "runs" and day in str(values(database, f'SELECT * FROM "{t}"'))]


@pytest.mark.parametrize("wrong_by", [timedelta(days=9), -timedelta(days=9), TEN_YEARS, -TEN_YEARS])
def test_clock_that_changes_during_a_run(database, server, run, channel, world, monkeypatch, wrong_by):
    monkeypatch.setattr(collector, "PAGE_SIZE", 3)
    two_channels(channel)
    run()
    expected, requests = everything(database), len(server.requests)
    for number in range(1, requests + 1):  # also while the program waits for the last answer
        with database.transaction() as connection:
            for table in ("discoveries", "jobs", "links", "messages", "collection_results", "channel_progress", "runs"):
                connection.execute(f"DELETE FROM {table}")
        server.requests.clear()

        def before(_request, number=number):
            if len(server.requests) == number:
                world.wrong_by = wrong_by

        server.before, server.now, world.since_start = before, NOW, 0.0
        assert run().reason == "wrong_clock"
        assert server.names()[number:] == ([] if number == 1 else ["GetConfig"])  # the first one is such a request
        assert saved_with(database, NOW + wrong_by) == []
        server.before, world.wrong_by = None, timedelta()
        assert run().outcome == "completed"
        assert everything(database) == expected, number


@pytest.mark.parametrize("wrong_by", [timedelta(days=9), TEN_YEARS, -TEN_YEARS])
def test_clock_that_changes_during_the_last_request(database, server, run, channel, world, wrong_by):
    """The messages of this answer are not saved, and neither is the position."""
    channel(post(1), post(2), post(4))
    run()
    server.post(ONE, post(5, days=0), post(7, days=0))
    before = everything(database)
    server.requests.clear()

    def jump(request):
        if type(request).__name__ == "GetMessagesRequest":
            world.wrong_by = wrong_by

    server.before = jump
    report = run()
    assert (report.outcome, report.reason, outcomes(report)) == (
        "failed", "wrong_clock", [(ONE.telegram_id, "failed", "wrong_clock")],
    )
    assert server.names() == ["GetConfig", "ResolveUsername", "GetHistory", "GetMessages", "GetConfig"]
    assert everything(database) == before and position(database) == 4
    assert saved_with(database, NOW + wrong_by) == []
    server.before, world.wrong_by = None, timedelta()
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == [1, 2, 4, 5, 7] and position(database) == 7


def dump(database):
    """Everything that is saved, except the runs themselves and their results."""
    tables = [name for name, in values(database, "SELECT name FROM sqlite_master WHERE type = 'table'")]
    return {t: values(database, f'SELECT * FROM "{t}"') for t in tables if t not in ("runs", "collection_results")}


def clear(database, server, world):
    with database.transaction() as connection:
        for table in ("discoveries", "jobs", "links", "messages", "message_issues", "collection_results",
                      "channel_progress", "runs", "settings", "telegram_waits"):
            connection.execute(f"DELETE FROM {table}")
    server.requests.clear()
    server.now, world.since_start, world.wrong_by = NOW, 0.0, timedelta()


@pytest.mark.parametrize("wrong_by", [timedelta(days=9), -timedelta(days=9), TEN_YEARS])
@pytest.mark.parametrize("returns", ["newest_page", "next_page"])
def test_clock_that_changes_after_the_last_check_of_an_answer(
    database, server, run, channel, world, monkeypatch, returns, wrong_by
):
    """The gateway has checked the clock and returned the page. Then the clock changes, before the page is saved."""
    monkeypatch.setattr(collector, "PAGE_SIZE", 3)
    channel(post(1), post(2), post(4))
    run()
    server.post(ONE, *(post(n, days=0) for n in range(5, 14) if n != 9), service(14, days=0))
    server.post(ONE, post(4, f"{FOLDER}edited", edit_date=NOW))
    before = dump(database)
    original = getattr(TelethonGateway, returns)
    pages = []

    def jump(self, *details):
        pages.append(original(self, *details))
        world.wrong_by = wrong_by
        return pages[-1]

    with monkeypatch.context() as patch:
        patch.setattr(TelethonGateway, returns, jump)
        report = run()
    assert pages[0].messages and (report.outcome, report.reason) == ("failed", "wrong_clock")
    after = dump(database)
    assert after == before  # no message, no link, no edit and no new position
    assert saved_with(database, NOW + wrong_by) == [] and position(database) == 4
    world.wrong_by = timedelta()
    assert outcomes(run()) == CAUGHT_UP
    assert saved_messages(database) == [1, 2, 4, 5, 6, 7, 8, 10, 11, 12, 13] and position(database) == 14


@pytest.mark.parametrize("once", [False, True], ids=["stays wrong", "wrong only once"])
@pytest.mark.parametrize("wrong_by", [timedelta(days=9), -timedelta(days=9), TEN_YEARS])
@pytest.mark.parametrize("first", [True, False], ids=["first collection", "later run"])
def test_clock_that_changes_before_any_reading_of_it(
    database, server, channel, world, monkeypatch, first, wrong_by, once
):
    """
    The program knows the clock only from reading it. So this tries every moment at which a change can matter,
    also those between the check of an answer and saving it.
    """
    monkeypatch.setattr(collector, "PAGE_SIZE", 3)
    two_channels(channel)
    channel(channel=Channel(TWO.telegram_id - 1, "empty", "Empty"))
    server.post(ONE, post(13, "", rich_message=types.RichMessage([], [], [])))
    reads, hit = [0], [0]

    def clock():
        reads[0] += 1
        wrong = reads[0] == hit[0] or (hit[0] and reads[0] > hit[0] and not once)
        return server.now + (wrong_by if wrong else timedelta())

    def run(number=0):
        reads[0], hit[0] = 0, number
        with TelethonGateway(server.client(), clock=clock, monotonic=lambda: world.since_start) as gateway:
            return collect(database, gateway, clock=clock, sleep=world.sleep)

    def prepare():
        clear(database, server, world)
        for number in (16, 17, 18, 19):
            server.history[ONE.telegram_id].pop(number, None)
        if not first:
            run()
            world.advance(RETRY_AFTER.total_seconds())  # the unreadable message is tried again
            server.post(ONE, *(post(number, days=0) for number in (16, 17, 18, 19)))
        with database.transaction() as connection:
            connection.execute("UPDATE channels SET title = 'Old'")  # so the new name is saved, too

    prepare()
    run()
    total, expected, issues = reads[0], everything(database), planned(database)
    assert total > 30 and [row[:2] for row in issues] == [(13, 1 if first else 2)]
    reasons = set()
    for number in range(1, total + 1):
        prepare()
        began = server.now, world.since_start
        reasons.add(run(number).reason)
        assert saved_with(database, NOW + wrong_by) == [], number
        for saved in list_channels(database):  # never a position without its messages
            last = saved.last_message_id or 0
            assert saved_messages(database, saved.channel) == [
                m for c, m, _ in expected[0] if c == saved.channel.telegram_id and m <= last
            ], number
        server.now, world.since_start = began
        assert run().outcome == "completed"
        assert everything(database) == expected, number
        assert [row[:2] for row in planned(database)] in ([row[:2] for row in issues], [(13, 1)]), number
    assert reasons == {None, "wrong_clock"}


def test_clock_that_changes_while_the_database_is_busy(database, server, run, channel, world, monkeypatch):
    """The page is saved in a second attempt. Its time is new, so it must be checked again."""
    channel(post(1), post(2))
    run()
    server.post(ONE, post(3, days=0))
    before = dump(database)
    original = collector.save_page
    attempts = []

    def save(*details, **options):
        attempts.append(details)
        if len(attempts) == 1:
            world.wrong_by = TEN_YEARS
            raise DatabaseBusy("busy")
        return original(*details, **options)

    monkeypatch.setattr(collector, "save_page", save)
    assert run().reason == "wrong_clock" and len(attempts) == 2
    assert dump(database) == before
    world.wrong_by = timedelta()
    assert outcomes(run()) == CAUGHT_UP and saved_messages(database) == [1, 2, 3]


def test_clock_that_changes_while_a_page_is_being_saved(database, server, run, channel, world, monkeypatch):
    """The time was checked and is used for the whole page. A later change cannot reach it."""
    channel(post(1), post(2))
    run()
    server.post(ONE, post(3, days=0))
    original = collection.add_message

    def add(*details, **options):
        world.wrong_by = TEN_YEARS
        return original(*details, **options)

    monkeypatch.setattr(collection, "add_message", add)
    assert run().reason == "wrong_clock"  # found at the end of the channel
    assert saved_messages(database) == [1, 2, 3] and position(database) == 3
    assert saved_with(database, NOW + TEN_YEARS) == []
    world.wrong_by = timedelta()
    assert outcomes(run()) == CAUGHT_UP


def test_time_is_checked_without_a_request(gateway, server, world):
    server.add(ONE, post(1))
    with pytest.raises(WrongClock):
        gateway.check_time(NOW)  # Telegram's time is not known yet
    gateway.find_channel(ONE)
    asked = len(server.requests)
    for seconds in (0, 60, -60):
        gateway.check_time(NOW + timedelta(seconds=seconds))
    for seconds in (61, -61, 3650 * 86400):
        with pytest.raises(WrongClock):
            gateway.check_time(NOW + timedelta(seconds=seconds))
    world.advance(100)
    gateway.check_time(NOW + timedelta(seconds=100))
    with pytest.raises(WrongClock):
        gateway.check_time(NOW)  # an old time does not pass either
    assert len(server.requests) == asked


def planned(database):
    return values(database, "SELECT telegram_message_id, failure_count, next_attempt_at FROM message_issues")


def test_clock_ten_years_ahead_plans_no_attempt_in_ten_years(database, server, run, channel, world):
    """During every request of the first run."""
    unreadable = post(2, "", rich_message=types.RichMessage([], [], []))
    channel(post(1), unreadable, post(4))
    run()
    requests = len(server.requests)
    for number in range(1, requests + 1):
        with database.transaction() as connection:
            for table in ("discoveries", "jobs", "links", "messages", "message_issues", "collection_results",
                          "channel_progress", "runs", "settings"):
                connection.execute(f"DELETE FROM {table}")
        server.requests.clear()

        def jump(_request, number=number):
            if len(server.requests) == number:
                world.wrong_by = TEN_YEARS

        server.before = jump
        assert run().reason == "wrong_clock" and planned(database) == []
        server.before, world.wrong_by = None, timedelta()
        assert outcomes(run()) == CAUGHT_UP
        (message, failures, later), = planned(database)
        assert (message, failures) == (2, 1)
        assert world.clock() < datetime.fromisoformat(later) <= world.clock() + RETRY_AFTER


@pytest.mark.parametrize("error", [
    None, pytest.param("MessageIdsEmptyError", id="incomplete"), pytest.param(ZeroDivisionError, id="unknown"),
])
def test_clock_ten_years_ahead_while_an_unreadable_message_is_tried_again(
    database, server, run, channel, world, error
):
    """A failed attempt is saved with its time, too."""
    channel(post(1), post(2, "", rich_message=types.RichMessage([], [], [])), *(post(n) for n in range(3, 104)))
    run()
    before = planned(database)
    world.advance(RETRY_AFTER.total_seconds())
    asked = []

    def jump(request):
        if isinstance(request, functions.channels.GetMessagesRequest):
            asked.append(request)
            if len(asked) == (5 if error == "MessageIdsEmptyError" else 1):  # the last attempt
                world.wrong_by = TEN_YEARS
            if error:
                raise rpc(error)() if isinstance(error, str) else error()

    server.before = jump
    assert run().reason == "wrong_clock" and planned(database) == before
    server.before, world.wrong_by = None, timedelta()
    run()
    (message, failures, later), = planned(database)
    assert (message, failures) == (2, 2)
    assert world.clock() < datetime.fromisoformat(later) <= world.clock() + RETRY_AFTER


@pytest.mark.parametrize("where", ["GetConfig", "ResolveUsername", "GetHistory"])
def test_rate_limit_is_kept_although_the_clock_changes(database, server, run, channel, world, where):
    """The wait of 600 seconds is never lost. But 500 seconds of it count twice after the correction."""
    channel(post(1))

    def limit(request):
        if type(request).__name__ == f"{where}Request":
            world.wrong_by = TEN_YEARS
            raise rpc("FloodWaitError", capture=600)()

    server.before = limit
    assert run().reason == "rate_limited"
    begin = server.now
    server.before, world.wrong_by = None, timedelta()
    world.advance(500)
    server.requests.clear()
    for _ in range(2):
        report = run()
        assert (report.reason, report.wait_until) == ("rate_limited", begin + timedelta(seconds=1100))
        world.advance(599)
        assert run().reason == "rate_limited" and server.requests == []
        world.advance(-599)
    world.advance(600)
    assert outcomes(run()) == CAUGHT_UP


@pytest.mark.parametrize("once", [False, True], ids=["stays wrong", "wrong only once"])
def test_wait_keeps_its_length_if_the_clock_changes_while_it_is_saved(database, server, channel, world, once):
    """The end and the beginning of the wait must come from the same reading of the clock."""
    channel(post(1))
    reads, hit = [0], [0]

    def clock():
        reads[0] += 1
        wrong = reads[0] == hit[0] or (hit[0] and reads[0] > hit[0] and not once)
        return server.now + (TEN_YEARS if wrong else timedelta())

    def run(number=0):
        reads[0], hit[0] = 0, number
        with TelethonGateway(server.client(), clock=clock, monotonic=lambda: world.since_start) as gateway:
            return collect(database, gateway, clock=clock, sleep=world.sleep)

    kept = 0
    for number in range(1, 30):
        clear(database, server, world)
        server.before = failing(rpc("FloodWaitError", capture=600)(), name="GetHistory")
        if run(number).reason == "rate_limited":
            kept += 1
            server.before = None
            left = run().wait_until - server.now
            assert timedelta(seconds=590) < left <= timedelta(seconds=600), number
            world.advance(600)
            assert outcomes(run()) == CAUGHT_UP
    assert kept > 15


@pytest.mark.parametrize("wrong_by", [CLOCK_TOLERANCE, -CLOCK_TOLERANCE])
def test_small_change_during_a_request_is_accepted(gateway, server, world, wrong_by):
    server.add(ONE, post(1))

    def change(_request):
        world.wrong_by = wrong_by

    gateway.find_channel(ONE)
    server.before = change
    assert gateway.newest_page(ONE, 100).ids == (1,)
    assert server.names().count("GetConfig") == 1


def test_computer_that_sleeps_during_a_request(gateway, server):
    """The clock seems to jump, but Telegram's time agrees. So the answer is used."""
    server.add(ONE, post(1))
    gateway.find_channel(ONE)

    def sleep(request):
        if isinstance(request, functions.messages.GetHistoryRequest):
            server.now += timedelta(hours=8)

    server.before = sleep
    assert gateway.newest_page(ONE, 100).ids == (1,)
    assert server.names() == ["GetConfig", "ResolveUsername", "GetHistory", "GetConfig"]


@pytest.mark.parametrize(("error", "expected"), [
    (ConnectionError, ConnectionLost), (asyncio.CancelledError, ConnectionLost),
    (KeyboardInterrupt, KeyboardInterrupt), ("FloodWaitError", RateLimited),
])
def test_answer_is_not_used_if_the_time_cannot_be_checked(gateway, server, world, error, expected):
    server.add(ONE, post(1))
    gateway.find_channel(ONE)

    def before(request):
        if isinstance(request, functions.messages.GetHistoryRequest):
            world.wrong_by = TEN_YEARS
        else:
            raise rpc(error, capture=5)() if isinstance(error, str) else error()

    server.before = before
    with pytest.raises(expected):
        gateway.newest_page(ONE, 100)
    assert server.names()[-2:] == ["GetHistory", "GetConfig"]
    server.before, world.wrong_by = None, timedelta()
    assert gateway.newest_page(ONE, 100).ids == (1,)


def test_sleeping_computer_is_no_wrong_clock(gateway, server, world):
    """On some systems the time since the start does not count while the computer sleeps."""
    server.add(ONE, post(1))
    gateway.find_channel(ONE)
    server.now += timedelta(hours=8)
    assert gateway.newest_page(ONE, 100).ids == (1,)
    assert server.names().count("GetConfig") == 2
    assert gateway.newest_page(ONE, 100).ids and server.names().count("GetConfig") == 2


def test_wait_that_telethon_remembers_does_not_depend_on_the_clock(gateway, server, monkeypatch):
    server.add(ONE, post(1))
    gateway.find_channel(ONE)
    server.before = failing(rpc("FloodWaitError", capture=5)())
    with pytest.raises(RateLimited):
        gateway.newest_page(ONE, 100)
    monkeypatch.setattr("telethon.client.users.time.time", lambda: 0.0)  # decades back
    assert gateway.newest_page(ONE, 100).ids == (1,)


def test_clock_in_any_time_zone(server):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        zone = ZoneInfo("America/New_York")
    except ZoneInfoNotFoundError:
        pytest.skip("no time zone data")
    for now in (datetime(2026, 3, 8, 6, 59, 59, tzinfo=timezone.utc), datetime(2026, 11, 1, 6, tzinfo=timezone.utc)):
        server.now = now  # one second beside a change of the daylight saving time
        server.add(ONE, post(1, at=now - WEEK - timedelta(seconds=1)), post(2, at=now - WEEK), post(3, at=now))
        local = now.astimezone(zone)
        with TelethonGateway(server.client(), clock=lambda local=local: local, monotonic=lambda: 0) as gateway:
            start = collector.first_moment(local)
            assert start == now - WEEK and gateway.last_id_before(ONE, start) == 1


# Safety

def test_only_reading_requests_are_sent(database, server, run, channel, gateway):
    two_channels(channel)
    run()
    assert set(server.names()) == {"GetConfig", "ResolveUsername", "GetHistory", "GetMessages"}
    for request in (
        functions.messages.ReadHistoryRequest(types.InputPeerSelf(), 1), functions.auth.LogOutRequest(),
        functions.channels.JoinChannelRequest(types.InputChannel(1, 1)),
    ):
        asked = len(server.requests)
        with pytest.raises(ValueError):
            gateway._send(request)
        assert len(server.requests) == asked


def test_client_leaves_waiting_to_the_collector_and_is_silent(server, caplog, capsys):
    client = client_module.create_client(StringSession(), 1, SECRET_HASH)
    assert client.flood_sleep_threshold == 0 and client._request_retries == 0 and client._raise_last_call_error
    assert client._no_updates and not client._sender._auto_reconnect and client._sender._retries == 0
    with caplog.at_level(logging.DEBUG):
        client._log["telethon.network"].critical("private text")
    assert not caplog.records and capsys.readouterr() == ("", "")


def test_other_telethon_versions_are_refused(server, monkeypatch):
    monkeypatch.setattr(client_module.telethon, "__version__", "1.45.0")
    with pytest.raises(RuntimeError, match="1.46.0"):
        TelethonGateway(server.client())


def test_required_version_is_the_same_everywhere():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[2] / "requirements-app.txt").read_text()
    assert text.split() == [f"telethon=={client_module.TELETHON_VERSION}", "python-dotenv==1.2.5"]
