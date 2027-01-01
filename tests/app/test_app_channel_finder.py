"""How the sources are found at Telegram, with the real Telethon in front of a simulated server."""

import asyncio

import pytest

pytest.importorskip("telethon")

from telethon import TelegramClient, errors, utils  # noqa: E402
from telethon.tl import functions, types  # noqa: E402

from fake_telethon import ME, NOW, FakeAccount, post  # noqa: E402
from udemy_app.domain.status import SourceStatus as S  # noqa: E402
from udemy_app.domain.telegram import Channel  # noqa: E402
from udemy_app.services.sources import DEFAULT_SOURCES  # noqa: E402
from udemy_app.telegram import channel_finder  # noqa: E402
from udemy_app.telegram.channel_finder import ChannelFinder  # noqa: E402
from udemy_app.telegram.client import TelethonGateway  # noqa: E402
from udemy_app.telegram.gateway import (  # noqa: E402
    Cause, ChannelUnavailable, ConnectionLost, IncompleteAnswer, NotSignedIn, RateLimited,
)

ONE = Channel(-1001234567890, "one", "One")
TWO = Channel(-1001234567891, "two", "Two")
ACCESS = {ONE.telegram_id: 77}  # the access value that the simulated server uses


@pytest.fixture(autouse=True)
def clean_telethon(monkeypatch):
    sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda _seconds, *_result: sleep(0))
    monkeypatch.setattr(TelegramClient, "_config", None)


@pytest.fixture
def server():
    return FakeAccount(signed_in=True)


@pytest.fixture
def open_finder(server):
    opened = []

    def open_finder(access=None, kind=ChannelFinder):
        opened.append(kind(server.client(), access=access, clock=lambda: server.now, monotonic=lambda: 0.0, timeout=1.0))
        return opened[-1]

    yield open_finder
    for finder in opened:
        finder.close()
    assert server.connections == server.disconnections


def names(server):
    return [name for name in server.names() if name != "GetConfig"]


def raising(name, error, times=99):
    left = [times]

    def before(request):
        if left[0] and type(request).__name__ == f"{name}Request":
            left[0] -= 1
            raise error if isinstance(error, Exception) else error()

    return before


def rpc(name, **values):
    return getattr(errors, name)(None, **values)


def brief(finding):
    return finding.status, finding.reason


# By name

@pytest.mark.parametrize("name", DEFAULT_SOURCES)
def test_each_configured_name(server, open_finder, name):
    channel = Channel(ONE.telegram_id, name[1:], "Title")
    server.add(channel, post(1))
    finding = open_finder().find(name[1:], None)
    assert (*brief(finding), finding.channel, finding.access) == (S.ACCESSIBLE, "member", channel, 77)
    assert names(server) == ["ResolveUsername", "GetHistory"]
    (request,) = server.asked("GetHistory")
    assert request.limit == 1 and "77" not in repr(finding)


def test_public_channel_without_membership(server, open_finder):
    server.add(ONE, post(1), left=True)
    assert brief(open_finder().find("one", None)) == (S.ACCESSIBLE, "not_a_member")


def test_channel_without_messages(server, open_finder):
    server.add(ONE)
    assert brief(open_finder().find("one", None)) == (S.ACCESSIBLE, "member")


@pytest.mark.parametrize(("error", "status", "reason"), [
    ("ChannelPrivateError", S.MEMBERSHIP_REQUIRED, "private"), ("ChannelBannedError", S.INACCESSIBLE, "banned"),
    ("UserBannedInChannelError", S.INACCESSIBLE, "banned"), ("ChatForbiddenError", S.INACCESSIBLE, "forbidden"),
    ("ChannelInvalidError", S.RESOLUTION_ERROR, "unknown_channel"),
])
def test_channel_that_cannot_be_read(server, open_finder, error, status, reason):
    server.add(ONE, post(1))
    server.before = raising("GetHistory", rpc(error))
    finding = open_finder().find("one", None)
    assert brief(finding) == (status, reason) and finding.channel == ONE  # which one it is, is known


def test_empty_answer_about_a_channel_with_messages_proves_nothing(server, open_finder):
    server.add(ONE, post(1))
    server.change = lambda request, answer: (
        server.messages([], 5) if type(request).__name__ == "GetHistoryRequest" else answer
    )
    with pytest.raises(IncompleteAnswer):
        open_finder().find("one", None)


def test_forbidden_channel(server, open_finder):
    server.add(ONE)
    server.channels[ONE.telegram_id] = types.ChannelForbidden(1234567890, 77, "One")
    server.channels[ONE.telegram_id].username = "one"
    assert brief(open_finder().find("one", None)) == (S.INACCESSIBLE, "forbidden")
    assert brief(open_finder(ACCESS).find("one", ONE.telegram_id)) == (S.INACCESSIBLE, "forbidden")


@pytest.mark.parametrize(("error", "reason"), [
    ("UsernameNotOccupiedError", "unused_name"), ("UsernameInvalidError", "invalid_name"),
])
def test_missing_name(server, open_finder, error, reason):
    server.before = raising("ResolveUsername", rpc(error))
    assert brief(open_finder().find("one", None)) == (S.RESOLUTION_ERROR, reason)
    assert names(server) == ["ResolveUsername", "GetDialogs"]


def test_name_of_a_person(server, open_finder):
    server.change = lambda request, answer: answer
    server.ResolveUsername = lambda _request: types.contacts.ResolvedPeer(types.PeerUser(ME.id), [], [ME])
    assert brief(open_finder().find("one", None)) == (S.RESOLUTION_ERROR, "not_a_channel")


def test_answer_with_another_name(server, open_finder):
    """The answer must have the name that was asked for."""
    server.add(TWO)
    channel = server.channels[TWO.telegram_id]
    server.ResolveUsername = lambda _request: types.contacts.ResolvedPeer(types.PeerChannel(channel.id), [channel], [])
    assert brief(open_finder().find("one", None)) == (S.RESOLUTION_ERROR, "other_name")


# By number

def test_private_channel_with_saved_access(server, open_finder):
    server.add(Channel(ONE.telegram_id, None, "Private"), post(1))
    finding = open_finder(ACCESS).find(None, ONE.telegram_id)
    assert (*brief(finding), finding.channel.username) == (S.ACCESSIBLE, "member", None)
    assert names(server) == ["GetChannels", "GetHistory"]


@pytest.mark.parametrize("username", ["new_name", None])
def test_changed_or_missing_name_does_not_matter_with_the_number(server, open_finder, username):
    server.add(Channel(ONE.telegram_id, username, "One"), post(1))
    finding = open_finder(ACCESS).find("one", ONE.telegram_id)
    assert finding.status is S.ACCESSIBLE and finding.channel.username == username
    assert "ResolveUsername" not in names(server)


def test_name_that_was_taken_over(server, open_finder):
    """Another channel has the name now. The right one is still found by its number in the user's list."""
    server.add(Channel(TWO.telegram_id, "one", "Takes the name"), post(1))
    assert brief(open_finder().find("one", ONE.telegram_id)) == (S.RESOLUTION_ERROR, "other_channel")
    server.add(Channel(ONE.telegram_id, None, "One"), post(1))
    server.join(server.channels[TWO.telegram_id], server.channels[ONE.telegram_id])
    finding = open_finder().find("one", ONE.telegram_id)
    assert finding.status is S.ACCESSIBLE and finding.channel.telegram_id == ONE.telegram_id


def test_outdated_access_value_is_renewed_by_name(server, open_finder):
    server.add(ONE, post(1))
    finding = open_finder({ONE.telegram_id: 1}).find("one", ONE.telegram_id)
    assert finding.status is S.ACCESSIBLE and finding.access == 77
    assert names(server) == ["GetChannels", "ResolveUsername", "GetHistory"]


def test_outdated_access_value_of_a_private_channel(server, open_finder):
    """After a new sign-in only the user's own list still has it."""
    server.add(Channel(ONE.telegram_id, None, "One"), post(1))
    for access in ({ONE.telegram_id: 1}, {}):
        assert open_finder(access).find(None, ONE.telegram_id).status is S.RESOLUTION_ERROR
    server.join(server.channels[ONE.telegram_id])
    finding = open_finder({}).find(None, ONE.telegram_id)
    assert finding.status is S.ACCESSIBLE and finding.access == 77


def test_lost_membership_is_a_clear_answer(server, open_finder):
    server.add(ONE, post(1))
    server.before = raising("GetChannels", rpc("ChannelPrivateError"))
    assert brief(open_finder(ACCESS).find("one", ONE.telegram_id)) == (S.MEMBERSHIP_REQUIRED, "private")
    assert names(server) == ["GetChannels"]


# The list of chats

def crowd(count, first=1):
    """Private chats and groups of other people."""
    chats = []
    for n in range(first, first + count):
        kinds = (
            types.User(n, access_hash=n, first_name="A private contact"),
            types.Chat(n, "A private group", types.ChatPhotoEmpty(), 3, NOW, 1),
            types.Channel(n, "A private channel", types.ChatPhotoEmpty(), NOW, access_hash=n),
        )
        chats.append(kinds[n % 3])
    return chats


def test_additional_name_is_found_in_the_list(server, open_finder):
    server.add(Channel(ONE.telegram_id, None, "One"), post(1))
    channel = server.channels[ONE.telegram_id]
    channel.usernames = [types.Username("first", active=True), types.Username("OnE", active=True)]
    server.before = raising("ResolveUsername", rpc("UsernameNotOccupiedError"))
    server.join(*crowd(5), channel)
    assert open_finder().find("one", None).status is S.ACCESSIBLE
    channel.usernames[1].active = None
    assert open_finder().find("one", None).status is S.RESOLUTION_ERROR


def test_title_is_never_enough(server, open_finder):
    server.add(Channel(ONE.telegram_id, None, "@coursefolder"), post(1))
    server.join(server.channels[ONE.telegram_id])
    assert brief(open_finder().find("coursefolder", None)) == (S.RESOLUTION_ERROR, "unused_name")
    assert brief(open_finder().find(None, None)) == (S.RESOLUTION_ERROR, "not_linked")
    assert "GetHistory" not in names(server)


@pytest.mark.parametrize("page", [100, 20, 7, 1])
def test_long_list_is_read_in_parts_and_only_once(server, open_finder, monkeypatch, page):
    monkeypatch.setattr(channel_finder, "LISTS", 100)
    server.page = page
    server.add(Channel(ONE.telegram_id, None, "One"), post(1))
    server.join(*crowd(45), server.channels[ONE.telegram_id])
    finder = open_finder()
    assert finder.find(None, ONE.telegram_id).status is S.ACCESSIBLE
    asked = len(server.asked("GetDialogs"))
    assert asked == -(-46 // page)
    assert finder.find(None, TWO.telegram_id).status is S.RESOLUTION_ERROR
    chats, complete = finder.joined()
    assert len(server.asked("GetDialogs")) == asked and complete and len(chats) == 31


def test_list_that_is_too_long(server, open_finder):
    server.page = 2
    server.join(*crowd(30))
    finder = open_finder()
    assert brief(finder.find(None, ONE.telegram_id)) == (S.RESOLUTION_ERROR, "chat_list_incomplete")
    assert len(server.asked("GetDialogs")) == channel_finder.LISTS and finder.joined()[1] is False


def test_joined_shows_only_channels_and_groups(server, open_finder):
    old = types.Chat(5, "Moved", types.ChatPhotoEmpty(), 3, NOW, 1, migrated_to=types.InputChannel(6, 6))
    gone = types.Channel(8, "Left", types.ChatPhotoEmpty(), NOW, access_hash=8, left=True)
    group = types.Channel(9, "Group", types.ChatPhotoEmpty(), NOW, access_hash=9, megagroup=True, username="group")
    channel = types.Channel(10, "Channel", types.ChatPhotoEmpty(), NOW, access_hash=10, broadcast=True)
    basic = types.Chat(11, "Basic", types.ChatPhotoEmpty(), 3, NOW, 1)
    forbidden = types.ChannelForbidden(12, 12, "Forbidden")
    server.join(types.User(7, access_hash=7, first_name="A contact"), old, gone, group, channel, basic, forbidden)
    chats, complete = open_finder().joined()
    assert complete and [(c.title, c.kind, c.username, bool(c.entity)) for c in chats] == [
        ("Group", "group", "group", True), ("Channel", "channel", None, True), ("Basic", "basic group", None, False),
    ]
    assert "9" not in repr(chats[0]).replace("Group", "")  # no number and no access value


def test_answer_without_a_list(server, open_finder):
    server.change = lambda request, answer: (
        types.messages.DialogsNotModified(5) if type(request).__name__ == "GetDialogsRequest" else answer
    )
    with pytest.raises(IncompleteAnswer):
        open_finder().find(None, ONE.telegram_id)


# Problems that do not belong to one channel

@pytest.mark.parametrize("name", ["GetChannels", "ResolveUsername", "GetDialogs", "GetHistory"])
@pytest.mark.parametrize(("error", "expected"), [
    (rpc("FloodWaitError", capture=30), RateLimited), (ConnectionError(), ConnectionLost),
    (rpc("AuthKeyUnregisteredError"), NotSignedIn),
])
def test_other_problems_are_passed_on_without_a_retry(server, open_finder, name, error, expected):
    if name != "GetDialogs":
        server.add(ONE, post(1))
    server.before = raising(name, error)
    access = ACCESS if name == "GetChannels" else {}
    with pytest.raises(expected):
        open_finder(access).find("one", ONE.telegram_id if access else None)
    assert names(server).count(name) == 1


def test_without_a_sign_in(server, open_finder):
    server.signed_in = False
    with pytest.raises(NotSignedIn):
        open_finder().find("one", None)


# It can only read

@pytest.mark.parametrize("request_", [
    functions.channels.JoinChannelRequest(types.InputChannel(1, 1)), functions.messages.ImportChatInviteRequest("x"),
    functions.messages.CheckChatInviteRequest("x"), functions.channels.LeaveChannelRequest(types.InputChannel(1, 1)),
    functions.messages.SendMessageRequest(types.InputPeerSelf(), "x"), functions.auth.LogOutRequest(),
    functions.messages.ReadHistoryRequest(types.InputPeerSelf(), 1), functions.channels.GetMessagesRequest(None, []),
], ids=lambda request: type(request).__name__)
def test_nothing_can_be_joined_sent_or_changed(server, open_finder, request_):
    with pytest.raises(ValueError, match="not allowed"):
        open_finder()._send(request_)
    assert server.requests == []


# The collector's gateway uses the same access values

def test_gateway_reads_a_private_channel_with_the_saved_access_value(server, open_finder):
    private = Channel(ONE.telegram_id, None, "Private")
    server.add(private, post(1), post(2))
    with pytest.raises(ChannelUnavailable) as caught:
        open_finder(kind=TelethonGateway).find_channel(private)
    assert caught.value.cause is Cause.NOT_FOUND
    with pytest.raises(ChannelUnavailable):
        open_finder({ONE.telegram_id: 1}, TelethonGateway).find_channel(private)
    gateway = open_finder(ACCESS, TelethonGateway)
    assert gateway.find_channel(private) == private and gateway.newest_page(private, 100).ids == (1, 2)
    assert "ResolveUsername" not in names(server)


def test_gateway_keeps_the_cause(server, open_finder):
    server.add(ONE, post(1))
    gateway = open_finder(kind=TelethonGateway)
    gateway.find_channel(ONE)
    for name, cause in (("ChannelPrivateError", "private"), ("ChannelBannedError", "banned")):
        server.before = raising("GetHistory", rpc(name), times=1)
        with pytest.raises(ChannelUnavailable) as caught:
            gateway.newest_page(ONE, 100)
        assert (caught.value.reason, caught.value.cause) == ("channel_unavailable", cause)


def test_marked_numbers():
    assert utils.get_peer_id(types.PeerChannel(1234567890)) == ONE.telegram_id
