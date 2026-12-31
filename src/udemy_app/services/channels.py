"""The channels that links are collected from."""

from dataclasses import dataclass

from udemy_app.clock import Clock, to_text, utc_now
from udemy_app.domain.telegram import Channel
from udemy_app.errors import NotFound
from udemy_app.storage.database import Database


@dataclass(frozen=True)
class SavedChannel:
    channel: Channel
    enabled: bool
    last_message_id: int | None  # everything up to here was read; None before the first collection
    caught_up_at: str | None


def add_channel(database: Database, channel: Channel, *, clock: Clock = utc_now) -> None:
    """Save a channel, or its new name. Telegram's number identifies it. A disabled channel stays disabled."""
    now = to_text(clock())
    with database.transaction() as connection:
        connection.execute(
            "INSERT INTO channels (telegram_id, username, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (telegram_id) DO UPDATE SET"
            " username = excluded.username, title = excluded.title, updated_at = excluded.updated_at",
            (channel.telegram_id, channel.username, channel.title, now, now),
        )


def list_channels(database: Database, *, only_enabled: bool = False) -> list[SavedChannel]:
    rows = database.query(
        "SELECT c.*, p.last_message_id, p.caught_up_at FROM channels c"
        " LEFT JOIN channel_progress p ON p.channel_id = c.id WHERE c.enabled OR NOT ? ORDER BY c.id",
        (only_enabled,),
    )
    return [
        SavedChannel(
            Channel(row["telegram_id"], row["username"], row["title"]),
            bool(row["enabled"]), row["last_message_id"], row["caught_up_at"],
        )
        for row in rows
    ]


def set_enabled(database: Database, telegram_id: int, enabled: bool, *, clock: Clock = utc_now) -> None:
    with database.transaction() as connection:
        changed = connection.execute(
            "UPDATE channels SET enabled = ?, updated_at = ? WHERE telegram_id = ?",
            (enabled, to_text(clock()), telegram_id),
        ).rowcount
        if not changed:
            raise NotFound("There is no channel with this number.")
