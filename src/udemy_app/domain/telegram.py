"""What the application knows about a Telegram message. Nothing here depends on Telethon."""

from dataclasses import dataclass, field
from datetime import datetime

from udemy_app.domain.status import SourceStatus


@dataclass(frozen=True)
class Channel:
    telegram_id: int  # Telegram's own number of the channel
    username: str | None = None
    title: str | None = None


@dataclass(frozen=True)
class Finding:
    """What a check of one source found. ``reason`` is a short code without private data."""

    status: SourceStatus
    reason: str
    channel: Channel | None = None
    access: int | None = field(default=None, repr=False)  # valid only for the current sign-in


@dataclass(frozen=True)
class JoinedChat:
    """A channel or group of the user's own list. Nothing of it is saved unless the user chooses it."""

    title: str
    kind: str
    username: str | None = None
    entity: object = field(default=None, repr=False)  # None if the application does not support it


@dataclass(frozen=True)
class TextLink:
    """A part of the text that Telegram marked as a link."""

    offset: int  # Telegram counts in UTF-16 units: most emoji count as two
    length: int
    url: str | None = None  # the hidden address; None when the marked text is the address


@dataclass(frozen=True)
class Button:
    text: str
    url: str | None = None


@dataclass(frozen=True)
class Message:
    id: int
    text: str = ""  # also the caption of an image or a file
    links: tuple[TextLink, ...] = ()
    buttons: tuple[Button, ...] = ()  # all rows, from left to right and top to bottom
    posted_at: datetime | None = None
    edited_at: datetime | None = None


@dataclass(frozen=True)
class Page:
    """One answer of Telegram. Every entry of the answer must appear in one of the three groups."""

    messages: tuple[Message, ...] = ()
    empty_ids: tuple[int, ...] = ()  # deleted messages
    unreadable_ids: tuple[int, ...] = ()  # messages that could not be turned into a ``Message``
    # The answer holds everything that follows this number, up to its newest entry. Only the code that
    # asked Telegram can know that. None for single messages, which say nothing about their neighbours.
    after: int | None = None

    @property
    def ids(self) -> tuple[int, ...]:
        return (*(message.id for message in self.messages), *self.empty_ids, *self.unreadable_ids)
