"""
The connection to the real Telegram, and the gateway for the collector. Of the application only this file,
``sign_in.py`` and ``channel_finder.py`` use Telethon.

The gateway only reads: channels, messages and Telegram's time. It never signs in, and it opens no session
file: the caller hands over a client.

How it knows that an answer is complete
---------------------------------------
Telegram's history lists only messages that exist. A message that is missing by mistake looks like a
deleted one. So this gateway asks for every number that the list leaves out, up to 100 in one request.
Telegram then has to say for every single number if it is a message or was deleted. A number without
an answer makes the whole answer incomplete.

Each of these requests also contains a message that was just listed. Telegram's own library expects
an error if none of the numbers has a message, and that error would not say what became of them. If the
listed message seems to be deleted too, the answer proves nothing and is refused.

Only numbers up to the newest known message are asked for. A higher number would look deleted,
although its message is only not written yet.

What stays unproven: Telegram itself could call an existing message deleted.
"""

import asyncio
import logging
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from datetime import datetime, timedelta
from itertools import islice
from typing import Any, Self

import telethon
from telethon import TelegramClient, errors, utils
from telethon.tl import functions, types
from telethon.tl.tlobject import TLRequest

from udemy_app.clock import Clock, utc_now
from udemy_app.domain.telegram import Button, Channel, Message, Page, TextLink
from udemy_app.telegram.gateway import (
    AccountLimited, ApiIdRefused, Cause, ChannelUnavailable, ConnectionLost, GatewayError, IncompleteAnswer,
    NotSignedIn, RateLimited, WrongClock,
)

TELETHON_VERSION = "1.46.0"  # other versions keep the addresses of buttons elsewhere, so links would be lost
NUMBERS_AT_ONCE = 100  # the most that Telegram returns
GAPS_AT_ONCE = NUMBERS_AT_ONCE - 1  # one place is for a message that was just listed
SEARCHES = 3  # the most requests for each step that finds the start of the first collection
TIMEOUT = 30.0  # seconds for one request, including a new connection
CLOCK_TOLERANCE = timedelta(seconds=60)
FLOOD_WITHOUT_TIME = 60  # seconds, if Telegram refuses the connection but does not say for how long
DEVICE = "UdemyTelegram"  # the name in Telegram's list of devices
SYSTEM_VERSION = "1.0"  # fixed, because Telethon would send the version of the computer's system

_ALLOWED = (
    functions.channels.GetChannelsRequest, functions.channels.GetMessagesRequest,
    functions.contacts.ResolveUsernameRequest, functions.help.GetConfigRequest, functions.messages.GetHistoryRequest,
)

_CHANNEL_ERRORS = {
    errors.ChannelBannedError: Cause.BANNED, errors.UserBannedInChannelError: Cause.BANNED,
    errors.ChannelPrivateError: Cause.PRIVATE, errors.ForbiddenError: Cause.FORBIDDEN,
    errors.ChannelIdInvalidError: Cause.UNKNOWN_CHANNEL, errors.ChannelInvalidError: Cause.UNKNOWN_CHANNEL,
    errors.PeerIdInvalidError: Cause.UNKNOWN_CHANNEL, errors.UsernameInvalidError: Cause.INVALID_NAME,
    errors.UsernameNotOccupiedError: Cause.UNUSED_NAME,
}
_API_ID_ERRORS = (errors.ApiIdInvalidError, errors.ApiIdPublishedFloodError, errors.ConnectionApiIdInvalidError)
_ACCOUNT_ERRORS = (
    errors.FloodError, errors.FrozenParticipantMissingError, errors.PeerFloodError, errors.UserDeactivatedBanError,
    errors.UserDeactivatedError,
)
_SIGN_IN_ERRORS = (errors.AuthKeyDuplicatedError, errors.AuthKeyNotFound, errors.UnauthorizedError)
_CONNECTION_ERRORS = (
    OSError, EOFError, TimeoutError, errors.InvalidBufferError, errors.InvalidChecksumError, errors.SecurityError,
    errors.ServerError, errors.TimedOutError,
)


class _Client(TelegramClient):
    async def get_me(self, input_peer: bool = False) -> None:
        """
        ``connect`` calls this, and with an answer it also fetches the account's own new messages.

        This application never needs them, so a new connection asks for nothing.
        """


def create_client(session: Any, api_id: int, api_hash: str) -> TelegramClient:
    """
    A client that leaves all waiting and repeating to the collector and logs nothing.

    ``session`` is a session object of Telethon, not the name of a file.
    """
    silent = logging.getLogger("udemy_app.telethon")  # its messages can contain names and addresses
    silent.setLevel(logging.CRITICAL + 1)
    return _Client(
        session, api_id, api_hash, device_model=DEVICE, system_version=SYSTEM_VERSION, base_logger=silent,
        receive_updates=False, auto_reconnect=False, connection_retries=0, request_retries=0,
        flood_sleep_threshold=0, raise_last_call_error=True,
    )


class Connection:
    """
    Use it in a ``with`` block, from one thread and not inside a running event loop.

    It sends one request at a time, and only those that a subclass names.
    """

    _allowed: tuple[type[TLRequest], ...] = (functions.help.GetConfigRequest,)

    def __init__(
        self, client: TelegramClient, *, clock: Clock = utc_now, monotonic: Callable[[], float] = time.monotonic,
        timeout: float = TIMEOUT,
    ) -> None:
        if telethon.__version__ != TELETHON_VERSION:
            raise RuntimeError(f"Telethon {TELETHON_VERSION} is required.")
        self._client = client
        self._clock = clock
        self._monotonic = monotonic
        self._timeout = timeout
        self._runner = asyncio.Runner()
        self._closed = False
        self._time: tuple[datetime, float] | None = None  # Telegram's time, and when it was received

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_details: object) -> None:
        self.close()

    def close(self) -> None:
        """Disconnect and end all of Telethon's tasks. Safe to repeat."""
        if not self._closed:
            self._closed = True
            try:
                self._runner.run(self._disconnect())
            finally:
                self._runner.close()

    def rest(self) -> None:
        """
        Disconnect until the next request, for example while the user types an answer.

        Telegram can close a silent connection, and the next request would then look like a lost answer.
        """
        self._runner.run(self._disconnect())

    def check_time(self, moment: datetime) -> None:
        if self._time is None or abs(self._deviation(moment)) > CLOCK_TOLERANCE:
            raise WrongClock

    def _send(self, request: TLRequest, *, timed: bool = True) -> Any:
        """The answer. ``timed`` is off only for a request that must also work if the computer's clock is wrong."""
        if not isinstance(request, self._allowed):
            raise ValueError("this request is not allowed")
        if self._closed:
            raise RuntimeError("the gateway is closed")
        error = self._runner.run(self._answer(request, timed))
        if isinstance(error, Exception):
            raise error  # outside of the handlers, so that no private text is attached
        return error

    async def _answer(self, request: TLRequest, timed: bool) -> Any:
        """The answer, or the error in the words of the gateway."""
        try:
            async with asyncio.timeout(self._timeout):
                if not self._client.is_connected():
                    await self._client.connect()
                if timed:
                    await self._check_clock()
                try:
                    answer = await self._client(request)
                except Exception as error:
                    # After these problems the collector can save a failed attempt with its time. All others,
                    # above all a rate limit, must reach it in any case.
                    problem = self._translate(error)
                    if timed and (isinstance(problem, IncompleteAnswer) or not isinstance(problem, GatewayError)):
                        await self._check_clock()
                    raise
                if timed:
                    await self._check_clock()  # the clock can change while the program waits for the answer
                return answer
        except GatewayError as error:
            return error
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():  # Ctrl+C
                raise
            translated: Exception = ConnectionLost()  # Telethon cancels open requests when it disconnects
        except Exception as error:
            translated = self._translate(error)
        if isinstance(translated, ConnectionLost):
            await self._disconnect()  # the next attempt begins with a new connection
        return translated

    async def _check_clock(self) -> None:
        """
        All saved times come from the computer's clock. If it is wrong, nothing may be read or saved.

        Telegram is asked only if the clock seems to have changed since its time was last received.
        """
        if self._time is None or abs(self._deviation(self._clock())) > CLOCK_TOLERANCE:
            config = await self._client(functions.help.GetConfigRequest())
            self._time = config.date, self._monotonic()
            if abs(self._deviation(self._clock())) > CLOCK_TOLERANCE:
                self._time = None
                raise WrongClock

    def _deviation(self, moment: datetime) -> timedelta:
        date, received = self._time
        return moment - date - timedelta(seconds=self._monotonic() - received)

    async def _disconnect(self) -> None:
        with suppress(Exception):
            async with asyncio.timeout(self._timeout):
                await self._client.disconnect()

    @staticmethod
    def _translate(error: Exception) -> Exception:
        return _translated(error)


class TelethonGateway(Connection):
    """
    What the collector needs. ``access`` are the saved access values of the channels, by their number.

    ``Channel.telegram_id`` is the marked number that Telethon and bots use: -100 and the channel's number.
    """

    _allowed = _ALLOWED

    def __init__(self, client: TelegramClient, *, access: Mapping[int, int] | None = None, **options: Any) -> None:
        super().__init__(client, **options)
        self._access = dict(access or {})
        self._peers: dict[int, types.InputPeerChannel] = {}
        self._newest: dict[int, int] = {}  # the highest number that is known to exist

    # What the collector needs

    def find_channel(self, channel: Channel) -> Channel:
        entity = self._known_channel(channel.telegram_id) or self._named_channel(channel.username)
        if not isinstance(entity, types.Channel) or entity.min or entity.access_hash is None:
            raise ChannelUnavailable
        found = Channel(utils.get_peer_id(entity), _username(entity), entity.title)
        self._peers[found.telegram_id] = types.InputPeerChannel(entity.id, entity.access_hash)
        return found

    def newest_page(self, channel: Channel, limit: int) -> Page:
        """
        The newest messages, with one request for the gaps between them.

        With more gaps, the page begins later and ``after`` says where. Nothing is lost: the collector first
        reads and saves everything up to there with ``next_page``. But messages before the page that were
        saved earlier are not checked again for edits.

        More requests here could block a channel: after a rate limit all of them are repeated.
        """
        listed = self._history(channel, limit)
        if not listed:
            return Page()
        numbers = {entry.id for entry in listed}
        oldest, newest = min(numbers), max(numbers)
        missing = [number for number in range(newest, oldest, -1) if number not in numbers]
        if len(missing) > GAPS_AT_ONCE:
            oldest = missing[GAPS_AT_ONCE] + 1
        entries = [entry for entry in listed if entry.id >= oldest]
        missing = [number for number in missing if number >= oldest]
        return _page(entries + self._by_number(channel, missing, _existing(entries)), after=oldest - 1)

    def next_page(self, channel: Channel, after: int, limit: int) -> Page:
        """List what follows, then ask for the gaps. A page can hold only deleted messages."""
        listed = self._history(channel, limit, offset_id=after + 1, add_offset=-limit)
        listed = [entry for entry in listed if entry.id > after]
        if self._newest[channel.telegram_id] <= after:
            self._history(channel, 1)  # perhaps the list is empty by mistake
        numbers = {entry.id for entry in listed}
        # A full list says nothing about what comes after it. Otherwise it should reach the newest message.
        last = max(numbers) if len(numbers) >= limit else self._newest[channel.telegram_id]
        gaps = (number for number in range(after + 1, last + 1) if number not in numbers)
        most = min(limit, GAPS_AT_ONCE)
        missing = list(islice(gaps, most + 1))
        if len(missing) > most:  # a shorter page; the next one continues there
            last = missing.pop()
        entries = [entry for entry in listed if entry.id <= last]
        return _page(entries + self._by_number(channel, missing, _existing(listed)), after=after)

    def last_id_before(self, channel: Channel, moment: datetime) -> int:
        last = self._listed_before(channel, moment)
        # Telegram's search by time does not prove enough to skip messages, so the next numbers must agree.
        for _ in range(SEARCHES):
            following = self.next_page(channel, last, NUMBERS_AT_ONCE)
            older = [m.id for m in following.messages if m.posted_at and m.posted_at < moment]
            if not older:
                return last
            last = max(older)
        raise IncompleteAnswer

    def messages(self, channel: Channel, ids: Sequence[int]) -> Page:
        return _page(self._by_number(channel, ids), after=None)

    # Requests

    def _known_channel(self, number: int) -> Any:
        """Ask by number. That works after a change of the name, but only if this account knows the channel."""
        plain = utils.resolve_id(number)[0]
        try:
            if number in self._access:
                peer = types.InputChannel(plain, self._access[number])
            else:
                peer = utils.get_input_channel(self._client.session.get_input_entity(types.PeerChannel(plain)))
            answer = self._send(functions.channels.GetChannelsRequest([peer]))
        except (ValueError, ChannelUnavailable):  # unknown, or the name can still help
            return None
        return next((c for c in answer.chats if utils.get_peer_id(c) == number), None)

    def _named_channel(self, username: str | None) -> Any:
        if not username:
            return None
        answer = self._send(functions.contacts.ResolveUsernameRequest(username))
        return next((c for c in answer.chats if types.PeerChannel(c.id) == answer.peer), None)

    def _history(self, channel: Channel, limit: int, **start: Any) -> list[Any]:
        """The newest entries, or those around a number or before a time."""
        first = {"offset_id": 0, "offset_date": None, "add_offset": 0, **start}
        answer = self._send(functions.messages.GetHistoryRequest(
            self._peer(channel), limit=limit, max_id=0, min_id=0, hash=0, **first,
        ))
        entries = _entries(answer, channel)
        if not entries and not start and getattr(answer, "count", 0):
            raise IncompleteAnswer  # there are messages, but the answer has none
        known = self._newest.get(channel.telegram_id, 0)
        self._newest[channel.telegram_id] = max([known, *(entry.id for entry in entries)])
        return entries

    def _by_number(self, channel: Channel, numbers: Sequence[int], existing: int | None = None) -> list[Any]:
        """
        One entry for each number, or ``IncompleteAnswer``.

        ``existing`` is a message that was just listed. It must be found again in each answer.
        """
        found = []
        extra = [] if existing is None else [existing]
        size = NUMBERS_AT_ONCE - len(extra)
        for first in range(0, len(numbers), size):
            wanted = [*numbers[first:first + size], *extra]
            answer = self._send(functions.channels.GetMessagesRequest(
                utils.get_input_channel(self._peer(channel)), [types.InputMessageID(number) for number in wanted],
            ))
            entries = _entries(answer, channel)
            if {entry.id for entry in entries} != set(wanted):
                raise IncompleteAnswer
            if any(entry.id == existing and isinstance(entry, types.MessageEmpty) for entry in entries):
                raise IncompleteAnswer
            found += [entry for entry in entries if entry.id != existing]
        return found

    def _listed_before(self, channel: Channel, moment: datetime) -> int:
        entries = self._history(channel, NUMBERS_AT_ONCE, offset_date=moment)
        for _ in range(SEARCHES):
            if not entries:
                return 0
            older = [m.id for m in _page(entries, after=None).messages if m.posted_at and m.posted_at < moment]
            if older:
                return max(older)
            entries = self._history(channel, NUMBERS_AT_ONCE, offset_id=min(entry.id for entry in entries))
        raise IncompleteAnswer

    def _peer(self, channel: Channel) -> types.InputPeerChannel:
        if channel.telegram_id not in self._peers:
            self.find_channel(channel)
        try:
            return self._peers[channel.telegram_id]
        except KeyError:
            raise ChannelUnavailable from None  # the name leads to another channel


def _translated(error: Exception) -> Exception:
    """The same problem in the words of the gateway. The original text can contain private data."""
    seconds = getattr(error, "seconds", None)
    if isinstance(error, errors.FloodError) and seconds is not None:
        return RateLimited(max(1, seconds))
    if isinstance(error, errors.InvalidBufferError) and error.code == 429:
        return RateLimited(FLOOD_WITHOUT_TIME)
    for known, cause in _CHANNEL_ERRORS.items():
        if isinstance(error, known):
            return ChannelUnavailable(cause)
    for known, translation in (
        (_API_ID_ERRORS, ApiIdRefused), (_ACCOUNT_ERRORS, AccountLimited), (_SIGN_IN_ERRORS, NotSignedIn),
        (_CONNECTION_ERRORS, ConnectionLost),
        ((errors.TypeNotFoundError, BufferError, errors.MessageIdsEmptyError), IncompleteAnswer),
        (errors.RPCError, GatewayError),
    ):
        if isinstance(error, known):
            return translation()
    return error.with_traceback(None)  # the collector keeps only its type


def _entries(answer: Any, channel: Channel) -> list[Any]:
    """The entries of an answer, if all belong to the channel and none appears twice."""
    entries = getattr(answer, "messages", None)
    if entries is None:  # "nothing has changed" is no answer to these requests
        raise IncompleteAnswer
    peers = {utils.get_peer_id(entry.peer_id) for entry in entries if entry.peer_id is not None}
    numbers = {entry.id for entry in entries}
    if peers - {channel.telegram_id} or len(numbers) != len(entries) or min(numbers, default=1) < 1:
        raise IncompleteAnswer
    return entries


def _existing(entries: Sequence[Any]) -> int | None:
    return next((entry.id for entry in entries if not isinstance(entry, types.MessageEmpty)), None)


def _page(entries: Sequence[Any], *, after: int | None) -> Page:
    messages, empty, unreadable = [], [], []
    for entry in sorted(entries, key=lambda entry: entry.id):
        if isinstance(entry, types.MessageEmpty):
            empty.append(entry.id)
            continue
        try:
            messages.append(_message(entry))
        except Exception:  # tried again later, and never hides the other messages
            unreadable.append(entry.id)
    return Page(tuple(messages), tuple(empty), tuple(unreadable), after)


def _message(entry: Any) -> Message:
    if isinstance(entry, types.MessageService):  # such as "channel created"
        return Message(entry.id, posted_at=entry.date)
    text = entry.message or ""
    if entry.rich_message and not text:
        raise ValueError("the content is in a form that is not supported")
    links = tuple(
        TextLink(entity.offset, entity.length, getattr(entity, "url", None))
        for entity in entry.entities or ()
        if isinstance(entity, (types.MessageEntityUrl, types.MessageEntityTextUrl))
    )
    buttons = tuple(
        Button(button.text, getattr(button.type, "url", None))
        for row in getattr(entry.reply_markup, "rows", None) or ()
        for button in row.buttons
    )
    return Message(entry.id, text, links, buttons, entry.date, entry.edit_date)


def _username(channel: types.Channel) -> str | None:
    return channel.username or next((name.username for name in channel.usernames or () if name.active), None)
