"""
A simulated Telegram server behind a real Telethon client. It has no connection to anything.

Requests and answers pass through Telethon's own binary format, so the tests see the same objects that
the real library would create.
"""

import asyncio
import inspect
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from telethon import utils
from telethon.errors import UsernameNotOccupiedError
from telethon.extensions import BinaryReader
from telethon.sessions import StringSession
from telethon.tl import functions, types

from udemy_app.domain.telegram import Channel
from udemy_app.telegram.client import create_client

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
FOLDER = "https://coursefolder.net/"
NUMBER = 1234567890
ONE, TWO = (Channel(int(f"-100{NUMBER + n}"), name, name.title()) for n, name in ((0, "one"), (1, "two")))
SECRET_HASH = "0123456789abcdef0123456789abcdef"  # invented


def through_bytes(answer):
    with BinaryReader(bytes(answer)) as reader:
        return reader.tgread_object()


def post(number, text=None, *, days=1.0, at=None, **details):
    """A message of yesterday with one CourseFolder link."""
    return types.Message(
        number, None, date=at or NOW - timedelta(days=days),
        message=f"{FOLDER}{number}" if text is None else text, **details,
    )


def service(number, *, days=1.0):
    return types.MessageService(
        number, None, date=NOW - timedelta(days=days), action=types.MessageActionChannelCreate("invented"),
    )


@dataclass
class FakeServer:
    now: datetime = NOW  # Telegram's time
    channels: dict = field(default_factory=dict)  # marked number: types.Channel or types.ChannelForbidden
    history: dict = field(default_factory=dict)  # marked number: {number of the message: types.Message}
    requests: list = field(default_factory=list)
    hidden: tuple = ()  # numbers that the history leaves out, although the messages exist
    fills_up: bool = False  # a window at the newest message is filled with older ones; not documented
    before: object = None  # called with each request; it can raise an error or change the history
    change: object = None  # called with each request and its answer; it returns another answer
    connections: int = 0
    disconnections: int = 0

    def add(self, channel, *messages, **details):
        number = utils.resolve_id(channel.telegram_id)[0]
        self.channels[channel.telegram_id] = types.Channel(
            number, channel.title, types.ChatPhotoEmpty(), NOW, username=channel.username, access_hash=77,
            broadcast=True, **details,
        )
        self.history[channel.telegram_id] = {}
        self.post(channel, *messages)

    def post(self, channel, *messages):
        for message in messages:
            message.peer_id = types.PeerChannel(utils.resolve_id(channel.telegram_id)[0])
            self.history[channel.telegram_id][message.id] = message

    def names(self):
        return [type(request).__name__.removesuffix("Request") for request in self.requests]

    def asked(self, name):
        return [r for r, n in zip(self.requests, self.names(), strict=True) if n == name]

    def answer(self, request):
        self.requests.append(request)
        if self.before:
            self.before(request)
        answer = getattr(self, type(request).__name__.removesuffix("Request"))(request)
        if self.change:
            answer = self.change(request, answer)
        return through_bytes(answer) if hasattr(answer, "CONSTRUCTOR_ID") else None

    def GetConfig(self, _request):
        return _config(self.now)

    def GetChannels(self, request):
        return types.messages.Chats([self.channels[_marked(c)] for c in request.id if _marked(c) in self.channels])

    def ResolveUsername(self, request):
        for channel in self.channels.values():
            if getattr(channel, "username", None) == request.username:
                return types.contacts.ResolvedPeer(types.PeerChannel(channel.id), [channel], [])
        raise UsernameNotOccupiedError(request)

    def GetHistory(self, request):
        entries = sorted(self.history[_marked(request.peer)].values(), key=lambda e: -e.id)
        listed = [e for e in entries if not isinstance(e, types.MessageEmpty) and e.id not in self.hidden]
        total = len(listed)
        if request.offset_id:
            listed = [e for e in listed if e.id < request.offset_id]
        if request.offset_date:
            listed = [e for e in listed if e.date < request.offset_date]
        if request.add_offset:  # a window that begins with newer entries
            newer = sorted((e for e in entries if e.id >= request.offset_id and e.id not in self.hidden
                            and not isinstance(e, types.MessageEmpty)), key=lambda e: e.id)
            listed = [*newer[:-request.add_offset][::-1], *(listed if self.fills_up else ())]
        return self.messages(listed[:request.limit], total)

    def GetMessages(self, request):
        known = self.history[_marked(request.channel)]
        return self.messages([known.get(i.id) or types.MessageEmpty(i.id, None) for i in request.id], len(known))

    @staticmethod
    def messages(entries, count):
        return types.messages.ChannelMessages(1, count, list(entries), [], [], [])

    def client(self, session=None):
        client = create_client(session or StringSession(), 1, SECRET_HASH)
        sender = client._sender = _Sender(self)
        client.connect = sender.connect
        return client


def _marked(peer):
    return utils.get_peer_id(types.PeerChannel(peer.channel_id))


def _config(now):
    values = {
        name: False if p.annotation is bool else 1
        for name, p in inspect.signature(types.Config).parameters.items() if p.default is p.empty
    }
    return types.Config(**{
        **values, "date": now, "expires": now + timedelta(hours=1), "dc_options": [], "dc_txt_domain_name": "x",
        "me_url_prefix": "x",
    })


class _Sender:
    """Takes the place of Telethon's connection. Everything above it is the real library."""

    def __init__(self, server):
        self.server = server
        self.connected = False
        self.open = []

    async def connect(self):
        self.connected = True
        self.server.connections += 1

    def is_connected(self):
        return self.connected

    async def disconnect(self):
        self.server.disconnections += self.connected
        self.connected = False
        for future in self.open:
            future.cancel()

    def send(self, request, ordered=False):
        while isinstance(request, functions.InvokeWithoutUpdatesRequest):
            request = request.query
        future = asyncio.get_running_loop().create_future()
        self.open.append(future)
        try:
            answer = self.server.answer(request)
        except BaseException as error:
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            if isinstance(error, asyncio.CancelledError):  # what Telethon does when it disconnects
                self.server.disconnections += self.connected
                self.connected = False
                future.cancel()
            else:
                future.set_exception(error)
        else:
            if answer is not None:  # otherwise no answer ever comes
                future.set_result(answer)
        return future
