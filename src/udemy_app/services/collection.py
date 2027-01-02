"""
Save what was read from a channel.

Each channel has a reading position: everything up to it was read and saved. A page and the new
position are saved in one transaction, so the position never passes a link that was not saved.
"""

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from udemy_app.clock import Clock, to_text, utc_now
from udemy_app.domain.extraction import Extracted, extract_links
from udemy_app.domain.telegram import Message, Page
from udemy_app.errors import NotFound
from udemy_app.services.discovery import SourceMessage, add_message
from udemy_app.storage.database import Database

MAX_FAILURES = 5  # how often an unreadable message is tried; after that it stays a known gap
SHOWN_GAPS = 10  # how many numbers of them a report holds
RETRY_AFTER = timedelta(minutes=10)


class ChannelOutcome(StrEnum):
    CAUGHT_UP = "caught_up"
    LIMIT_REACHED = "limit_reached"
    STOPPED = "stopped"
    RATE_LIMITED = "rate_limited"
    FAILED = "failed"


class Request(StrEnum):
    """The kinds of requests for which Telegram can ask the program to wait."""

    HISTORY = "history"
    MESSAGES = "messages"
    RESOLVE = "resolve"
    SIGN_IN = "sign_in"


@dataclass(frozen=True)
class SavedPage:
    last_message_id: int  # the reading position after the page
    new_links: int
    new_discoveries: int
    read: int = 0  # messages after the earlier reading position that could be read, also those without a link
    updated: int = 0  # earlier messages that were edited since, or could not be read before
    repeated: int = 0  # earlier messages without a change
    ignored: int = 0  # links of the new messages that are not saved


@dataclass(frozen=True)
class Gaps:
    """Messages that could not be read. They stay open until they are read."""

    waiting: int = 0  # will be tried again
    given_up: int = 0  # failed ``MAX_FAILURES`` times
    numbers: tuple[int, ...] = ()  # the oldest ones

    @property
    def total(self) -> int:
        return self.waiting + self.given_up


def first_attempt(database: Database, channel_id: int, *, clock: Clock = utc_now) -> datetime:
    """
    When the first collection of a channel was tried for the first time.

    The time is kept until the start of the history is set. A later attempt therefore begins at the
    same message, and a failure in between loses nothing.
    """
    now = clock()
    key = _first_attempt_key(channel_id)
    with database.transaction() as connection:
        connection.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO NOTHING",
            (key, json.dumps(to_text(now)), to_text(now)),
        )
        saved = connection.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()[0]
    return min(datetime.fromisoformat(json.loads(saved)), now)  # the clock can have been wrong


def start_reading(database: Database, channel_id: int, first_message_id: int, *, clock: Clock = utc_now) -> int:
    """Set where the history of a channel starts, unless it is set already. Returns the reading position."""
    with database.transaction() as connection:
        channel = _channel(connection, channel_id)
        connection.execute(
            "INSERT INTO channel_progress (channel_id, first_message_id, last_message_id, updated_at)"
            " VALUES (?, ?, ?, ?) ON CONFLICT (channel_id) DO NOTHING",
            (channel, first_message_id, first_message_id - 1, to_text(clock())),
        )
        connection.execute("DELETE FROM settings WHERE key = ?", (_first_attempt_key(channel_id),))
        return _progress(connection, channel)["last_message_id"]


def save_page(
    database: Database, channel_id: int, page: Page, *, run_id: int, clock: Clock = utc_now
) -> SavedPage:
    """
    Save all links and problems of a page together with the new reading position, or nothing.

    A page that would leave a gap after the reading position is refused. A page without ``after``
    holds single messages that are read again: the position stays. Saving the same page again
    changes nothing.
    """
    moment = clock()
    now = to_text(moment)
    if page.after is not None and any(number <= page.after for number in page.ids):
        raise ValueError("the page holds an entry from before its own start")
    read = {number: (None, None, "NotConverted") for number in page.unreadable_ids}
    read.update((message.id, (message, *_read(message))) for message in page.messages)
    deleted = set(page.empty_ids) - read.keys()

    with database.transaction() as connection:
        channel = _channel(connection, channel_id)
        progress = _progress(connection, channel)
        position = last = progress["last_message_id"]
        if page.after is not None:
            if page.after > position:
                raise ValueError("the page does not follow the reading position")
            last = max([position, *page.ids])

        counted = readable = updated = repeated = ignored = new_links = new_discoveries = 0
        for number, (message, extracted, failure) in sorted(read.items()):
            if number < progress["first_message_id"]:
                continue  # older than the start that was chosen for this channel
            if position < number <= last:
                counted += 1
                readable += extracted is not None
                ignored += extracted.ignored if extracted else 0
            if extracted is None:
                _save_failure(connection, channel, number, failure, run_id, moment)
                continue
            known = connection.execute(
                "SELECT edited_at FROM messages WHERE channel_id = ? AND telegram_message_id = ?", (channel, number)
            ).fetchone()
            if known and (message.edited_at and to_text(message.edited_at) or "") <= (known[0] or ""):
                repeated += number <= position
                continue  # not edited since it was saved, or an older copy
            changed = bool(known or extracted.links or extracted.issues)
            if number <= position:
                updated += changed
                repeated += not changed
            if changed:
                recorded = add_message(
                    connection,
                    SourceMessage(channel_id, number, posted_at=message.posted_at, edited_at=message.edited_at),
                    extracted.links, run_id=run_id, now=now,
                )
                new_links += recorded.new_links
                new_discoveries += recorded.new_discoveries
            _save_issues(connection, channel, number, extracted, run_id, now)
        _forget_failures(connection, channel, [*deleted, *(n for n, entry in read.items() if entry[1])], now)

        connection.execute(
            "UPDATE channel_progress SET last_message_id = ?, updated_at = ? WHERE channel_id = ?", (last, now, channel)
        )
        connection.execute(
            "INSERT INTO collection_results (run_id, channel_id, after_message_id, through_message_id,"
            " messages_read, links_ignored, new_links, new_discoveries) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (run_id, channel_id) DO UPDATE SET through_message_id = excluded.through_message_id,"
            " messages_read = messages_read + excluded.messages_read,"
            " links_ignored = links_ignored + excluded.links_ignored,"
            " new_links = new_links + excluded.new_links,"
            " new_discoveries = new_discoveries + excluded.new_discoveries",
            (run_id, channel, position, last, counted, ignored, new_links, new_discoveries),
        )
    return SavedPage(last, new_links, new_discoveries, readable, updated, repeated, ignored)


def finish_channel(
    database: Database, channel_id: int, outcome: ChannelOutcome, *, run_id: int, reason: str | None = None,
    clock: Clock = utc_now,
) -> None:
    """Save how the run ended for one channel. ``reason`` is a short code without private data."""
    now = to_text(clock())
    with database.transaction() as connection:
        channel = _channel(connection, channel_id)
        connection.execute(
            "INSERT INTO collection_results"
            " (run_id, channel_id, after_message_id, through_message_id, outcome, reason)"
            " SELECT :run, :channel, position, position, :outcome, :reason FROM (SELECT coalesce("
            "(SELECT last_message_id FROM channel_progress WHERE channel_id = :channel), 0) AS position) WHERE true"
            " ON CONFLICT (run_id, channel_id) DO UPDATE SET outcome = excluded.outcome, reason = excluded.reason",
            {"run": run_id, "channel": channel, "outcome": outcome, "reason": reason},
        )
        if outcome is ChannelOutcome.CAUGHT_UP:
            connection.execute(
                "UPDATE channel_progress SET caught_up_at = ?, updated_at = ? WHERE channel_id = ?",
                (now, now, channel),
            )


def messages_to_retry(database: Database, channel_id: int, *, clock: Clock = utc_now) -> list[int]:
    """Numbers of the messages that could not be read and whose next attempt is due."""
    rows = database.query(
        "SELECT i.telegram_message_id FROM message_issues i JOIN channels c ON c.id = i.channel_id"
        " WHERE c.telegram_id = ? AND i.next_attempt_at <= ? ORDER BY i.telegram_message_id",
        (channel_id, to_text(clock())),
    )
    return [row[0] for row in rows]


def find_gaps(database: Database, channel_id: int) -> Gaps:
    """
    The messages of a channel that were never read, although its reading position is behind them.

    A gap is closed only together with the message, or if Telegram says that the message is deleted.
    """
    rows = database.query(
        "SELECT i.telegram_message_id, i.next_attempt_at FROM message_issues i JOIN channels c ON c.id = i.channel_id"
        " WHERE c.telegram_id = ? AND i.kind = 'unreadable_message' AND i.resolved_at IS NULL ORDER BY 1",
        (channel_id,),
    )
    waiting = sum(row[1] is not None for row in rows)
    return Gaps(waiting, len(rows) - waiting, tuple(row[0] for row in rows[:SHOWN_GAPS]))


def save_wait(database: Database, request: Request, until: datetime, *, clock: Clock = utc_now) -> None:
    """Remember until when Telegram asked the program to wait. A longer wait is never shortened."""
    with database.transaction() as connection:
        _move_waits_from_the_future(connection, clock())
        connection.execute(
            "INSERT INTO telegram_waits (request, wait_until, recorded_at) VALUES (?, ?, ?)"
            " ON CONFLICT (request) DO UPDATE SET wait_until = excluded.wait_until, recorded_at = excluded.recorded_at"
            " WHERE excluded.wait_until > wait_until",
            (request, to_text(until), to_text(clock())),
        )


def waiting_until(database: Database, request: Request, *, clock: Clock = utc_now) -> datetime | None:
    """
    The end of a wait that is not over yet.

    If the clock was set back after the wait was saved, the wait can take longer altogether than Telegram
    asked for. See ``_move_waits_from_the_future``.
    """
    now = clock()
    if database.query("SELECT 1 FROM telegram_waits WHERE recorded_at > ?", (to_text(now),)):
        with database.transaction() as connection:
            _move_waits_from_the_future(connection, now)
    rows = database.query(
        "SELECT wait_until FROM telegram_waits WHERE request = ? AND wait_until > ?", (request, to_text(now))
    )
    return datetime.fromisoformat(rows[0][0]) if rows else None


def _move_waits_from_the_future(connection: sqlite3.Connection, now: datetime) -> None:
    """
    A wait that was recorded later than now shows that the clock was changed.

    Its end means nothing then, but its length is still right. How much of it is over already cannot be
    known, above all after a new start of the program. So the whole wait begins again now: it can take
    longer than Telegram asked for, but it does not end too early because of this.
    """
    rows = connection.execute(
        "SELECT request, wait_until, recorded_at FROM telegram_waits WHERE recorded_at > ?", (to_text(now),)
    ).fetchall()
    for request, until, recorded in rows:
        length = datetime.fromisoformat(until) - datetime.fromisoformat(recorded)
        connection.execute(
            "UPDATE telegram_waits SET wait_until = ?, recorded_at = ? WHERE request = ?",
            (to_text(now + length), to_text(now), request),
        )


def _first_attempt_key(channel_id: int) -> str:
    return f"first_collection_attempt:{channel_id}"


def _channel(connection: sqlite3.Connection, telegram_id: int) -> int:
    row = connection.execute("SELECT id FROM channels WHERE telegram_id = ?", (telegram_id,)).fetchone()
    if row is None:
        raise NotFound("There is no channel with this number.")
    return row[0]


def _progress(connection: sqlite3.Connection, channel: int) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM channel_progress WHERE channel_id = ?", (channel,)).fetchone()
    if row is None:
        raise NotFound("The start of the history of this channel is not set.")
    return row


def _read(message: Message) -> tuple[Extracted | None, str]:
    """The links, or the type of the error. One bad message must not stop the whole channel."""
    try:
        extracted = extract_links(message)
        for moment in (message.posted_at, message.edited_at):
            if moment is not None:
                to_text(moment)
        if any(item.position < 0 for item in (*extracted.links, *extracted.issues)):
            raise ValueError
        return extracted, ""
    except Exception as error:  # the text could contain private data, so only the type is kept
        return None, type(error).__name__


def _save_issues(
    connection: sqlite3.Connection, channel: int, message_id: int, extracted: Extracted, run_id: int, now: str
) -> None:
    """Problems that an edit removed are marked as resolved."""
    connection.execute(
        "UPDATE message_issues SET resolved_at = ?, next_attempt_at = NULL"
        " WHERE channel_id = ? AND telegram_message_id = ? AND resolved_at IS NULL",
        (now, channel, message_id),
    )
    connection.executemany(
        "INSERT INTO message_issues"
        " (channel_id, telegram_message_id, kind, source, position, reason, run_id, recorded_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (channel_id, telegram_message_id, kind, source, position)"
        " DO UPDATE SET reason = excluded.reason, resolved_at = NULL",
        [(channel, message_id, i.kind, i.source, i.position, i.reason, run_id, now) for i in extracted.issues],
    )


def _save_failure(
    connection: sqlite3.Connection, channel: int, message_id: int, reason: str, run_id: int, moment: datetime
) -> None:
    """Plan another attempt, at most ``MAX_FAILURES`` in total. A failure before it is due does not count."""
    connection.execute(
        "INSERT INTO message_issues (channel_id, telegram_message_id, kind, source, position, reason, run_id,"
        " recorded_at, next_attempt_at)"
        " VALUES (:channel, :message, 'unreadable_message', 'message', 0, :reason, :run, :now, :later)"
        " ON CONFLICT (channel_id, telegram_message_id, kind, source, position) DO UPDATE SET"
        " reason = excluded.reason, run_id = excluded.run_id, resolved_at = NULL,"
        " failure_count = CASE WHEN resolved_at IS NULL THEN failure_count + 1 ELSE 1 END,"
        " next_attempt_at = CASE WHEN resolved_at IS NULL AND failure_count + 1 >= :limit THEN NULL ELSE :later END"
        " WHERE resolved_at IS NOT NULL OR next_attempt_at <= :now",
        {
            "channel": channel, "message": message_id, "reason": reason, "run": run_id, "now": to_text(moment),
            "later": to_text(moment + RETRY_AFTER), "limit": MAX_FAILURES,
        },
    )


def _forget_failures(connection: sqlite3.Connection, channel: int, message_ids: Sequence[int], now: str) -> None:
    """Messages that were read now, or that are deleted, need no other attempt."""
    connection.executemany(
        "UPDATE message_issues SET resolved_at = ?, next_attempt_at = NULL"
        " WHERE channel_id = ? AND telegram_message_id = ? AND kind = 'unreadable_message' AND resolved_at IS NULL",
        [(now, channel, message_id) for message_id in message_ids],
    )
