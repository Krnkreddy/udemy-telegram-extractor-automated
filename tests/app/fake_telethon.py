"""
A simulated Telegram server behind a real Telethon client. It has no connection to anything.

Requests and answers pass through Telethon's own binary format, so the tests see the same objects that
the real library would create.
"""

import asyncio
import inspect
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from telethon import errors, password as srp, utils
from telethon.crypto import AuthKey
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
    introductions: list = field(default_factory=list)  # what each new connection says about this device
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


_WRAPPERS = (functions.InvokeWithoutUpdatesRequest, functions.InvokeWithLayerRequest, functions.InitConnectionRequest)


class _Sender:
    """Takes the place of Telethon's connection. Everything above it is the real library."""

    def __init__(self, server):
        self.server = server
        self.connected = False
        self.open = []
        self.auth_key = AuthKey(None)

    async def connect(self, _connection=None):
        self.auth_key.key = self.auth_key.key or bytes(range(256))  # invented; a new data center gives a new one
        self.connected = True
        self.server.connections += 1
        return True

    def is_connected(self):
        return self.connected

    @property
    def disconnected(self):  # Telethon waits for it in the background
        return asyncio.get_running_loop().create_future()

    async def disconnect(self):
        self.server.disconnections += self.connected
        self.connected = False
        for future in self.open:
            future.cancel()

    def send(self, request, ordered=False):
        while isinstance(request, _WRAPPERS):
            if isinstance(request, functions.InitConnectionRequest):
                self.server.introductions.append(request)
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


PHONE, CODE, PASSWORD = "+15550100123", "2468013579", "invented-Passw0rd"  # nobody has this number
CODE_HASH = "invented-code-hash"
ME = types.User(4242424242, is_self=True, access_hash=5, first_name="Invented", phone=PHONE[1:])
# The prime that Telegram uses for passwords. It is public: Telethon has the same one.
_PRIME = bytes.fromhex(
    "C71CAEB9C6B1C9048E6C522F70F13F73980D40238E3E21C14934D037563D930F48198A0AA7C14058229493D22530F4DBFA336F6E"
    "0AC925139543AED44CCE7C3720FD51F69458705AC68CD4FE6B6B13ABDC9746512969328454F18FAF8C595F642477FE96BB2A941D"
    "5BCD1D4AC8CC49880708FA9B378E3C4F3A9060BEE67CF9A4A4A695811051907E162753B56B0F6B410DBA74D8A84B2A14B3144E0E"
    "F1284754FD17ED950D5965B4B9DD46582DB1178D169C6BC465B0D6FF9CA3928FEF5B9AE4E418FC15E83EBEA0F87FA9FF5EED7005"
    "0DED2849F47BF959D956850CE929851F0D8115F635B105EE2E4E15D04B2454BF6F4FADF034B10403119CD8E3B92FCC5B"
)
_ALGORITHM = types.PasswordKdfAlgoSHA256SHA256PBKDF2HMACSHA512iter100000SHA256ModPow(
    b"salt one", b"salt two", 3, _PRIME,
)


@dataclass
class FakeAccount(FakeServer):
    """Also signs a user in and out, and has the user's list of chats. The connection is made by Telethon itself."""

    password: str | None = None
    home: int | None = None  # the data center of the account, if it is not the one that is asked first
    signed_in: bool = False
    code_type: object = field(default_factory=lambda: types.auth.SentCodeTypeApp(5))
    chats: list = field(default_factory=list)  # every kind of chat of the user, the newest first
    page: int = 100  # the most dialogs in one answer
    _secret: int = 1234567

    def client(self, session=None, api_id=1, api_hash=SECRET_HASH):
        client = create_client(session or StringSession(), api_id, api_hash)
        client._sender = _Sender(self)
        client._sender.auth_key.key = session.auth_key.key if session and session.auth_key else None
        return client

    def answer(self, request):
        """Without a sign-in Telegram answers only what a sign-in needs."""
        public = ("GetConfig", "SendCode", "SignIn", "GetPassword", "CheckPassword", "LogOut")
        if not self.signed_in and type(request).__name__.removesuffix("Request") not in public:
            self.requests.append(request)
            raise errors.AuthKeyUnregisteredError(request)
        return super().answer(request)

    def _known(self, peer):
        """Telegram accepts a channel only with the access value of this sign-in."""
        channel = self.channels.get(_marked(peer))
        if channel is None or channel.access_hash != peer.access_hash:
            raise errors.ChannelInvalidError(None)
        return channel

    def GetChannels(self, request):
        return types.messages.Chats([self._known(channel) for channel in request.id])

    def GetHistory(self, request):
        self._known(request.peer)
        return super().GetHistory(request)

    def GetConfig(self, _request):
        config = _config(self.now)
        config.dc_options = [types.DcOption(number, f"192.0.2.{number}", 443) for number in range(1, 6)]
        return config

    def SendCode(self, request):
        if self.home:
            home, self.home = self.home, None
            raise errors.PhoneMigrateError(request, capture=home)
        return types.auth.SentCode(self.code_type, CODE_HASH)

    def SignIn(self, request):
        assert (request.phone_number, request.phone_code_hash) == (PHONE, CODE_HASH)
        if request.phone_code != CODE:
            raise errors.PhoneCodeInvalidError(request)
        if self.password:
            raise errors.SessionPasswordNeededError(request)
        return self._welcome()

    def _welcome(self):
        self.signed_in = True
        return types.auth.Authorization(ME)

    def _numbers(self):
        p = int.from_bytes(_ALGORITHM.p, "big")
        k = int.from_bytes(srp.sha256(_ALGORITHM.p, srp.big_num_for_hash(_ALGORITHM.g)), "big")
        v = pow(_ALGORITHM.g, int.from_bytes(srp.compute_hash(_ALGORITHM, self.password), "big"), p)
        return p, v, (k * v + pow(_ALGORITHM.g, self._secret, p)) % p

    def GetPassword(self, _request):
        return types.account.Password(
            _ALGORITHM, types.SecurePasswordKdfAlgoUnknown(), b"random", has_password=True, current_algo=_ALGORITHM,
            srp_B=self._numbers()[2].to_bytes(256, "big"), srp_id=7,
        )

    def CheckPassword(self, request):
        """The server's side of SRP, so that only the right password is accepted."""
        p, v, b = self._numbers()
        a, b = request.password.A, b.to_bytes(256, "big")
        u = int.from_bytes(srp.sha256(a, b), "big")
        shared = pow(int.from_bytes(a, "big") * pow(v, u, p), self._secret, p)
        expected = srp.sha256(
            srp.xor(srp.sha256(_ALGORITHM.p), srp.sha256(srp.big_num_for_hash(_ALGORITHM.g))),
            srp.sha256(_ALGORITHM.salt1), srp.sha256(_ALGORITHM.salt2), a, b,
            srp.sha256(srp.big_num_for_hash(shared)),
        )
        if request.password.M1 != expected:
            raise errors.PasswordHashInvalidError(request)
        return self._welcome()

    def LogOut(self, request):
        if not self.signed_in:
            raise errors.AuthKeyUnregisteredError(request)
        self.signed_in = False
        return types.auth.LoggedOut()

    def join(self, *entities):
        self.chats += entities

    def GetDialogs(self, request):
        peers = [utils.get_peer_id(chat) for chat in self.chats]
        start = 0
        if request.offset_id:
            start = peers.index(utils.get_peer_id(request.offset_peer)) + 1
        chosen = self.chats[start:start + min(self.page, request.limit)]
        people = [chat for chat in chosen if isinstance(chat, types.User)]
        groups = [chat for chat in chosen if not isinstance(chat, types.User)]
        dialogs = [types.Dialog(utils.get_peer(c), 9, 0, 0, 0, 0, 0, 0, types.PeerNotifySettings()) for c in chosen]
        newest = [types.Message(9, utils.get_peer(c), NOW, "a private conversation") for c in chosen]
        if len(self.chats) <= self.page:
            return types.messages.Dialogs(dialogs, newest, groups, people)
        return types.messages.DialogsSlice(len(self.chats), dialogs, newest, groups, people)
