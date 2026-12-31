"""Save what was found in a Telegram message."""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from udemy_app.clock import Clock, to_text, utc_now
from udemy_app.domain.urls import normalize_url
from udemy_app.errors import InvalidUrl
from udemy_app.storage.database import Database


class Method(StrEnum):
    COURSEFOLDER = "coursefolder"
    ENROLL_NOW = "enroll_now"


class Source(StrEnum):
    TEXT = "text"
    HIDDEN_LINK = "hidden_link"
    BUTTON = "button"


@dataclass(frozen=True)
class SourceMessage:
    channel_id: int  # Telegram's own number of the channel
    message_id: int
    channel_username: str | None = None
    channel_title: str | None = None
    posted_at: datetime | None = None
    edited_at: datetime | None = None


@dataclass(frozen=True)
class FoundLink:
    url: str
    method: Method
    source: Source
    position: int  # where in the message, to tell several places apart


@dataclass(frozen=True)
class Recorded:
    new_links: int
    new_discoveries: int
    rejected: tuple[tuple[int, str], ...]  # index in ``found`` and the reason


def record_message(
    database: Database,
    message: SourceMessage,
    found: Sequence[FoundLink],
    *,
    run_id: int | None = None,
    clock: Clock = utc_now,
) -> Recorded:
    """
    Save a message with all its links and their jobs together, or nothing.

    Recording the same message again changes nothing. A known link in another place adds a
    discovery, but no second job. Rejected addresses are reported and do not stop the others.
    """
    now = to_text(clock())
    with database.transaction() as connection:
        return add_message(connection, message, found, run_id=run_id, now=now)


def add_message(
    connection: sqlite3.Connection, message: SourceMessage, found: Sequence[FoundLink], *, run_id: int | None, now: str
) -> Recorded:
    """The same inside a transaction of the caller, to save several messages together."""
    accepted, rejected = [], []
    for index, link in enumerate(found):
        try:
            accepted.append((link, normalize_url(link.url)))
        except InvalidUrl as error:
            rejected.append((index, str(error)))

    new_links = new_discoveries = 0
    channel = connection.execute(
        "INSERT INTO channels (telegram_id, username, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT (telegram_id) DO UPDATE SET"
        " username = coalesce(excluded.username, username), title = coalesce(excluded.title, title),"
        " updated_at = excluded.updated_at RETURNING id",
        (message.channel_id, message.channel_username, message.channel_title, now, now),
    ).fetchone()[0]
    message_id = connection.execute(
        "INSERT INTO messages (channel_id, telegram_message_id, posted_at, edited_at, recorded_at)"
        " VALUES (?, ?, ?, ?, ?) ON CONFLICT (channel_id, telegram_message_id) DO UPDATE SET"
        " posted_at = coalesce(posted_at, excluded.posted_at),"
        " edited_at = coalesce(excluded.edited_at, edited_at) RETURNING id",
        (channel, message.message_id, _text(message.posted_at), _text(message.edited_at), now),
    ).fetchone()[0]
    for link, url in accepted:
        created = connection.execute(
            "INSERT INTO links (method, normalized_url, first_discovered_at) VALUES (?, ?, ?)"
            " ON CONFLICT (method, normalized_url) DO NOTHING",
            (link.method, url, now),
        ).rowcount
        link_id = connection.execute(
            "SELECT id FROM links WHERE method = ? AND normalized_url = ?", (link.method, url)
        ).fetchone()[0]
        if created:
            new_links += 1
            connection.execute(
                "INSERT INTO jobs (link_id, status, created_at, updated_at) VALUES (?, 'discovered', ?, ?)",
                (link_id, now, now),
            )
        new_discoveries += connection.execute(
            "INSERT INTO discoveries"
            " (link_id, message_id, original_url, source, position, run_id, discovered_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (message_id, link_id, source, position, original_url) DO NOTHING",
            (link_id, message_id, link.url, link.source, link.position, run_id, now),
        ).rowcount
    return Recorded(new_links, new_discoveries, tuple(rejected))


def _text(moment: datetime | None) -> str | None:
    return None if moment is None else to_text(moment)
