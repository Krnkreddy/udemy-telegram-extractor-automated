"""
Find the configured channels and groups at Telegram, and see if this account can read them.

It can only read: no request here joins a channel, asks for a membership or uses an invitation. To prove that
a channel is readable, it asks for the newest message and throws the answer away.

A channel is identified only by its number or its exact public name, never by its title.
"""

from collections.abc import Iterator, Mapping
from dataclasses import replace
from typing import Any

from telethon import TelegramClient, utils
from telethon.tl import functions, types

from udemy_app.domain.status import SourceStatus
from udemy_app.domain.telegram import Channel, Finding, JoinedChat
from udemy_app.telegram.client import Connection, _username
from udemy_app.telegram.gateway import Cause, ChannelUnavailable, IncompleteAnswer

CHATS_AT_ONCE = 100  # the most that Telegram returns
LISTS = 10  # the most requests for the list of chats

_STATUS = {
    Cause.PRIVATE: SourceStatus.MEMBERSHIP_REQUIRED,
    Cause.BANNED: SourceStatus.INACCESSIBLE,
    Cause.FORBIDDEN: SourceStatus.INACCESSIBLE,
}


class ChannelFinder(Connection):
    """``access`` are the saved access values of the channels, by their number."""

    _allowed = (
        functions.channels.GetChannelsRequest, functions.contacts.ResolveUsernameRequest,
        functions.messages.GetDialogsRequest, functions.messages.GetHistoryRequest,
    )

    def __init__(self, client: TelegramClient, *, access: Mapping[int, int] | None = None, **options: Any) -> None:
        super().__init__(client, **options)
        self._access = dict(access or {})
        self._chats: list[Any] | None = None  # the user's own list, only in memory
        self._all_chats = False

    def find(self, username: str | None, number: int | None) -> Finding:
        """
        Look for a source by its saved number, then by its name, and only if both fail in the list of chats.

        If the number is known, no other channel is ever accepted.
        """
        if username is None and number is None:
            return _not_found("not_linked")
        problem = None
        for step in (self._by_number, self._by_name):
            try:
                entity = step(username, number)
            except ChannelUnavailable as error:
                if error.cause in _STATUS:  # Telegram knows the channel, so searching on changes nothing
                    return Finding(_STATUS[error.cause], error.cause)
                problem = _not_found(error.cause)
            else:
                if isinstance(entity, Finding):
                    problem = entity
                elif entity is not None:
                    return self.probe(entity)
        for entity in self._list():
            if isinstance(entity, types.Channel) and not entity.min and (
                utils.get_peer_id(entity) == number if number is not None else username.lower() in _names(entity)
            ):
                return self.probe(entity)
        if not self._all_chats:
            return _not_found("chat_list_incomplete")
        return problem or _not_found(Cause.NOT_FOUND)

    def joined(self) -> tuple[list[JoinedChat], bool]:
        """The channels and groups of the user's list, and whether the list is complete. Private chats are left out."""
        chats = []
        for entity in self._list():
            if isinstance(entity, types.Channel) and not entity.left:
                kind = "channel" if entity.broadcast else "group"
                usable = None if entity.min or entity.access_hash is None else entity
                chats.append(JoinedChat(entity.title, kind, _username(entity), usable))
            elif isinstance(entity, types.Chat) and not (entity.left or entity.deactivated or entity.migrated_to):
                chats.append(JoinedChat(entity.title, "basic group"))
        return chats, self._all_chats

    def probe(self, entity: Any) -> Finding:
        """Whether messages can be read. The newest one is asked for, but nothing of it is kept."""
        if isinstance(entity, types.ChannelForbidden):
            return Finding(SourceStatus.INACCESSIBLE, Cause.FORBIDDEN)
        channel = Channel(utils.get_peer_id(entity), _username(entity), entity.title)
        membership = "not_a_member" if entity.left else "member"
        found = Finding(SourceStatus.ACCESSIBLE, membership, channel, entity.access_hash)
        peer = types.InputPeerChannel(entity.id, entity.access_hash)
        try:
            answer = self._send(functions.messages.GetHistoryRequest(
                peer, offset_id=0, offset_date=None, add_offset=0, limit=1, max_id=0, min_id=0, hash=0,
            ))
        except ChannelUnavailable as error:
            return replace(found, status=_STATUS.get(error.cause, SourceStatus.RESOLUTION_ERROR), reason=error.cause)
        messages = getattr(answer, "messages", None)
        if messages is None or (not messages and getattr(answer, "count", 0)):
            raise IncompleteAnswer
        return found

    def _by_number(self, _username: str | None, number: int | None) -> Any:
        if number not in self._access:
            return None
        peer = types.InputChannel(utils.resolve_id(number)[0], self._access[number])
        answer = self._send(functions.channels.GetChannelsRequest([peer]))
        entity = next((c for c in answer.chats if utils.get_peer_id(c) == number), None)
        return entity if _usable(entity) else None

    def _by_name(self, username: str | None, number: int | None) -> Any:
        if username is None:
            return None
        answer = self._send(functions.contacts.ResolveUsernameRequest(username))
        if not isinstance(answer.peer, types.PeerChannel):
            return _not_found("not_a_channel")
        entity = next((c for c in answer.chats if types.PeerChannel(c.id) == answer.peer), None)
        if number is not None and utils.get_peer_id(answer.peer) != number:
            return _not_found("other_channel")
        if isinstance(entity, types.Channel) and username.lower() not in _names(entity):
            return _not_found("other_name")
        return entity if _usable(entity) else None

    def _list(self) -> list[Any]:
        """The channels and groups of the user's list of chats. It is asked for only once."""
        if self._chats is None:
            found: dict[int, Any] = {}
            for chats in self._pages():
                found.update((utils.get_peer_id(chat), chat) for chat in chats)
            self._chats = list(found.values())
        return self._chats

    def _pages(self) -> Iterator[list[Any]]:
        start: dict[str, Any] = {"offset_date": None, "offset_id": 0, "offset_peer": types.InputPeerEmpty()}
        seen: set[int] = set()
        for page in range(LISTS):
            answer = self._send(functions.messages.GetDialogsRequest(
                **start, limit=CHATS_AT_ONCE, hash=0, exclude_pinned=page > 0,
            ))
            dialogs = getattr(answer, "dialogs", None)
            if dialogs is None:
                raise IncompleteAnswer
            listed = {utils.get_peer_id(dialog.peer) for dialog in dialogs}
            yield [chat for chat in answer.chats if utils.get_peer_id(chat) in listed]
            new = listed - seen
            seen |= listed
            if not isinstance(answer, types.messages.DialogsSlice) or len(seen) >= answer.count or not dialogs:
                self._all_chats = True
                return
            if not new or not (following := _next_start(answer)):
                return
            start = following


def _next_start(answer: Any) -> dict[str, Any] | None:
    """Where the next part of the list begins: at the last dialog whose newest message is known."""
    people = {utils.get_peer_id(entity): entity for entity in (*answer.chats, *answer.users)}
    messages = {(utils.get_peer_id(m.peer_id), m.id): m for m in answer.messages if m.peer_id is not None}
    for dialog in reversed(answer.dialogs):
        number = utils.get_peer_id(dialog.peer)
        message = messages.get((number, dialog.top_message))
        if message is not None and getattr(message, "date", None) and number in people:
            try:
                peer = utils.get_input_peer(people[number])
            except TypeError:
                continue
            return {"offset_date": message.date, "offset_id": message.id, "offset_peer": peer}
    return None


def _usable(entity: Any) -> bool:
    if isinstance(entity, types.ChannelForbidden):
        return True  # a clear answer
    return isinstance(entity, types.Channel) and not entity.min and entity.access_hash is not None


def _names(channel: types.Channel) -> set[str]:
    """All public names that are in use, in lower case."""
    names = [channel.username, *(name.username for name in channel.usernames or () if name.active)]
    return {name.lower() for name in names if name}


def _not_found(reason: str) -> Finding:
    return Finding(SourceStatus.RESOLUTION_ERROR, reason)
