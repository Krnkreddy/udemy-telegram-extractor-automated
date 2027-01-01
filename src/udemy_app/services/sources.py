"""
The sources that the user configured, and what the last check of each one found.

A name that begins with @ is a public name of Telegram. Any other name is only a label for a private channel
or group, and is never used to search for it.

Access values are not stored here: they belong to the encrypted file of the sign-in.
"""

import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from udemy_app.clock import Clock, to_text, utc_now
from udemy_app.domain.status import SourceStatus
from udemy_app.domain.telegram import Channel, Finding
from udemy_app.errors import InvalidValue, NotFound
from udemy_app.services.collection import Request, save_wait, waiting_until
from udemy_app.storage.database import Database
from udemy_app.telegram.gateway import AccessDenied, ConnectionLost, GatewayError, RateLimited

DEFAULT_SOURCES = (
    "@Free_open_source_knowledge_group", "@coursefolder", "@Udemy4U", "@Udemy4", "@discudemy_com", "@udemyzap",
)
PAUSE = 1.0  # seconds between two sources
LONGEST_NAME = 64

SaveAccess = Callable[[int, int], None]


class Finder(Protocol):
    """Finds sources at Telegram. It never joins a channel and never asks for a membership."""

    def find(self, username: str | None, number: int | None) -> Finding: ...

    def check_time(self, moment: datetime) -> None: ...


@dataclass(frozen=True)
class Source:
    name: str
    status: SourceStatus
    reason: str | None
    checked_at: str | None
    channel: Channel | None  # the last known one; it stays when a later check fails

    @property
    def username(self) -> str | None:
        return self.name[1:] if self.name.startswith("@") else None


@dataclass(frozen=True)
class CheckReport:
    """``checked`` and ``not_checked`` together are all sources. ``reason`` is set if the check ended early."""

    checked: tuple[Source, ...]
    not_checked: tuple[Source, ...]
    reason: str | None = None
    wait_until: datetime | None = None

    @property
    def complete(self) -> bool:
        """Whether every source was checked now and is accessible."""
        return bool(self.checked) and not self.not_checked and all(
            source.status is SourceStatus.ACCESSIBLE for source in self.checked
        )


def configure_sources(database: Database, *, clock: Clock = utc_now) -> None:
    """Add the default sources, if there are no sources at all yet."""
    now = to_text(clock())
    with database.transaction() as connection:
        if not connection.execute("SELECT 1 FROM sources").fetchone():
            connection.executemany(
                "INSERT INTO sources (name, created_at, updated_at) VALUES (?, ?, ?)",
                [(name, now, now) for name in DEFAULT_SOURCES],
            )


def list_sources(database: Database) -> list[Source]:
    return [_source(row) for row in database.query(f"{_SELECT} ORDER BY s.id")]


def find_source(database: Database, name: str) -> Source | None:
    """The @ may be missing, because PowerShell treats it as a special character."""
    rows = database.query(f"{_SELECT} WHERE s.name IN (?, ?) ORDER BY s.name = ? DESC", (name, f"@{name}", name))
    return _source(rows[0]) if rows else None


def add_source(database: Database, name: str, *, clock: Clock = utc_now) -> Source:
    """Add a source that is not checked yet."""
    name = name.strip()
    if not 0 < len(name) <= LONGEST_NAME or not name.isprintable():
        raise InvalidValue(f"The name of a source must have 1 to {LONGEST_NAME} printable characters.")
    now = to_text(clock())
    with database.transaction() as connection:
        if connection.execute("SELECT 1 FROM sources WHERE name = ?", (name,)).fetchone():
            raise InvalidValue("There is already a source with this name.")
        connection.execute("INSERT INTO sources (name, created_at, updated_at) VALUES (?, ?, ?)", (name, now, now))
    return find_source(database, name)


def forget_checks(database: Database, reason: str, *, clock: Clock = utc_now) -> None:
    """After a sign-in or a sign-out all sources must be checked again. Their channels stay known."""
    with database.transaction() as connection:
        connection.execute(
            "UPDATE sources SET status = 'unchecked', reason = ?, checked_at = NULL, updated_at = ?",
            (reason, to_text(clock())),
        )


def record_finding(
    database: Database, name: str, finding: Finding, save_access: SaveAccess, *, replace: bool = False,
    clock: Clock = utc_now,
) -> Source:
    """
    Save what a check found. A source keeps its channel unless the user chose another one (``replace``).

    The access value is saved first. Without it a source must not appear as accessible.
    """
    source = find_source(database, name)
    if source is None:
        raise NotFound("There is no source with this name.")
    if finding.channel:
        number = finding.channel.telegram_id
        others = (s for s in list_sources(database) if s.name != source.name and s.channel)
        if any(other.channel.telegram_id == number for other in others):
            finding = Finding(SourceStatus.RESOLUTION_ERROR, "duplicate")
        elif source.channel and source.channel.telegram_id != number and not replace:
            finding = Finding(SourceStatus.RESOLUTION_ERROR, "other_channel")
        elif finding.access is not None:
            save_access(number, finding.access)
    now = to_text(clock())
    with database.transaction() as connection:
        channel_id = _save_channel(connection, finding.channel, now) if finding.channel else None
        connection.execute(
            "UPDATE sources SET status = ?, reason = ?, checked_at = ?, updated_at = ?,"
            " channel_id = coalesce(?, channel_id) WHERE name = ?",
            (finding.status, finding.reason, now, now, channel_id, source.name),
        )
    return find_source(database, source.name)


def check_sources(
    database: Database, finder: Finder, save_access: SaveAccess, *, clock: Clock = utc_now,
    sleep: Callable[[float], None] = time.sleep,
) -> CheckReport:
    """
    Check each source once. The caller holds the lock of the application.

    A problem with one source does not stop the others. A problem with the account, the connection or a wait
    that Telegram asks for ends the check, and the other sources are reported as not checked. Nothing is
    repeated, and the program never waits for Telegram by itself.
    """
    waiting = list_sources(database)
    checked: list[Source] = []
    wait = telegram_wait(database, clock=clock)
    if wait:
        return CheckReport((), tuple(waiting), RateLimited.reason, wait)
    while waiting:
        source = waiting[0]
        if checked:
            sleep(PAUSE)
        try:
            numbers = _known_numbers(database, source)
            if len(numbers) > 1 or not (numbers or source.username):  # only the user can say which one it is
                finding, moment = Finding(SourceStatus.RESOLUTION_ERROR, "not_linked"), clock()
            else:
                finding = finder.find(source.username, numbers[0] if numbers else None)
                moment = clock()
                finder.check_time(moment)
        except RateLimited as error:
            until = remember_wait(database, error.seconds, clock=clock)
            return CheckReport(tuple(checked), tuple(waiting), error.reason, until)
        except (AccessDenied, ConnectionLost) as error:
            return CheckReport(tuple(checked), tuple(waiting), error.reason)
        except KeyboardInterrupt:
            return CheckReport(tuple(checked), tuple(waiting), "stopped")
        except GatewayError as error:  # there is an answer, but it does not say enough about this source
            finding, moment = Finding(SourceStatus.RESOLUTION_ERROR, error.reason), clock()
        checked.append(record_finding(database, source.name, finding, save_access, clock=lambda at=moment: at))
        waiting.pop(0)
    return CheckReport(tuple(checked), ())


def telegram_wait(database: Database, *, clock: Clock = utc_now) -> datetime | None:
    """The end of the longest wait that applies to reading channels."""
    waits = (waiting_until(database, r, clock=clock) for r in (Request.HISTORY, Request.MESSAGES, Request.RESOLVE))
    return max((until for until in waits if until), default=None)


def remember_wait(database: Database, seconds: int, *, clock: Clock = utc_now) -> datetime:
    """Save that Telegram asked to wait while channels were looked for. Returns the end of the wait."""
    now = clock()
    until = now + timedelta(seconds=seconds)
    save_wait(database, Request.RESOLVE, until, clock=lambda: now)
    return until


def _known_numbers(database: Database, source: Source) -> list[int]:
    """
    The channel of the source, or the saved channels that have had its public name.

    Names can change hands. So a channel that the database already knows by this name, for example from an older
    version, must not be replaced by somebody else who has the name now.
    """
    if source.channel:
        return [source.channel.telegram_id]
    rows = database.query("SELECT telegram_id FROM channels WHERE username = ? COLLATE NOCASE", (source.username,))
    return [row["telegram_id"] for row in rows]


def _save_channel(connection: sqlite3.Connection, channel: Channel, now: str) -> int:
    connection.execute(
        "INSERT INTO channels (telegram_id, username, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT (telegram_id) DO UPDATE SET"
        " username = excluded.username, title = excluded.title, updated_at = excluded.updated_at",
        (channel.telegram_id, channel.username, channel.title, now, now),
    )
    return connection.execute("SELECT id FROM channels WHERE telegram_id = ?", (channel.telegram_id,)).fetchone()[0]


_SELECT = (
    "SELECT s.name, s.status, s.reason, s.checked_at, c.telegram_id, c.username, c.title"
    " FROM sources s LEFT JOIN channels c ON c.id = s.channel_id"
)


def _source(row: sqlite3.Row) -> Source:
    channel = Channel(row["telegram_id"], row["username"], row["title"]) if row["telegram_id"] is not None else None
    return Source(row["name"], SourceStatus(row["status"]), row["reason"], row["checked_at"], channel)
