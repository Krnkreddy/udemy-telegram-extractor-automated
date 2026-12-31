"""
Collect the new messages of all enabled channels.

The reading position moves only together with the saved links, see ``collection``. A run can
therefore end at any moment, and the next run continues at the last saved page.
"""

import threading
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TypeVar

from udemy_app.clock import Clock, utc_now
from udemy_app.domain.telegram import Channel, Page
from udemy_app.errors import AppError, DatabaseBusy
from udemy_app.locking import only_one
from udemy_app.services.channels import SavedChannel, add_channel, list_channels
from udemy_app.services.collection import (
    ChannelOutcome, Request, SavedPage, finish_channel, messages_to_retry, save_page, save_wait, start_reading,
    waiting_until,
)
from udemy_app.services.runs import RunKind, RunOutcome, fail_open_runs, finish_run, start_run
from udemy_app.storage.database import Database
from udemy_app.telegram.gateway import (
    ChannelUnavailable, ConnectionLost, Gateway, GatewayError, IncompleteAnswer, RateLimited,
)

FIRST_HISTORY = timedelta(days=7)  # how far back the first collection of a channel goes
PAGE_SIZE = 100  # the most that Telegram returns at once
PAUSE = 1.0  # seconds between two requests
RETRY_PAUSES = (2.0, 4.0, 8.0, 16.0)  # after a lost connection or an incomplete answer
RETRIED_MESSAGES = 20  # the most unreadable messages that one run tries again
LONGEST_WAIT = 60  # a longer wait that Telegram asks for ends the run
ALL_WAITS = 120  # the same for all waits of a run together

Answer = TypeVar("Answer")


@dataclass(frozen=True)
class ChannelReport:
    channel: Channel
    outcome: ChannelOutcome
    reason: str | None = None


@dataclass(frozen=True)
class CollectionReport:
    """``COMPLETED`` means that every channel was tried. Single channels can still have failed."""

    outcome: RunOutcome
    channels: tuple[ChannelReport, ...] = ()
    reason: str | None = None
    wait_until: datetime | None = None


class _ChannelEnds(Exception):
    """Continue with the next channel."""

    def __init__(self, outcome: ChannelOutcome, reason: str | None = None) -> None:
        self.outcome = outcome
        self.reason = reason


class _RunEnds(_ChannelEnds):
    """Stop the whole run."""


def first_moment(now: datetime) -> datetime:
    """
    The start of the history for the first collection: a message from this second on is collected.

    Whole seconds in UTC, because Telegram's times have no fractions.
    """
    if now.tzinfo is None:
        raise ValueError("a time without a time zone is not allowed")
    return now.astimezone(timezone.utc).replace(microsecond=0) - FIRST_HISTORY


def collect(
    database: Database,
    gateway: Gateway,
    *,
    page_limit: int | None = None,
    stop: threading.Event | None = None,
    clock: Clock = utc_now,
    sleep: Callable[[float], None] = time.sleep,
) -> CollectionReport:
    """
    Read the new messages of all enabled channels, one after the other, and save their links.

    Only after that, messages that could not be read earlier are tried again.

    ``page_limit`` ends each channel after that many pages. ``stop`` ends the run before the next
    request; Ctrl+C does the same. Raises ``AlreadyCollecting`` if another process is collecting.
    """
    with only_one(database.path.with_name("collector.lock")):
        fail_open_runs(database, RunKind.COLLECT, clock=clock)
        waits = (waiting_until(database, r, clock=clock) for r in (Request.HISTORY, Request.MESSAGES, Request.RESOLVE))
        wait = max((until for until in waits if until), default=None)
        if wait:
            return CollectionReport(RunOutcome.STOPPED, reason=RateLimited.reason, wait_until=wait)
        return _Run(database, gateway, page_limit, stop or threading.Event(), clock, sleep).run()


def _fits(page: Page, after: int) -> bool:
    """Whether a page answers the request and does not contradict itself. It can still be incomplete."""
    groups = ({message.id for message in page.messages}, set(page.empty_ids), set(page.unreadable_ids))
    numbers = set(page.ids)
    return page.after == after and sum(map(len, groups)) == len(numbers) and all(n > after for n in numbers)


class _Run:
    def __init__(
        self, database: Database, gateway: Gateway, page_limit: int | None, stop: threading.Event, clock: Clock,
        sleep: Callable[[float], None],
    ) -> None:
        self.database = database
        self.gateway = gateway
        self.page_limit = page_limit
        self.stop = stop
        self.clock = clock
        self.sleep = sleep
        self.run_id = start_run(database, RunKind.COLLECT, clock=clock)
        self.asked = False
        self.waited = 0
        self.wait_until: datetime | None = None
        self.found: list[Channel] = []

    def run(self) -> CollectionReport:
        reports: list[ChannelReport] = []
        end = _ChannelEnds(ChannelOutcome.CAUGHT_UP)
        try:
            for saved in list_channels(self.database, only_enabled=True):
                try:
                    end = _ChannelEnds(self._collect(saved))
                except _ChannelEnds as result:
                    end = result
                except KeyboardInterrupt:
                    end = _RunEnds(ChannelOutcome.STOPPED)
                except Exception as error:  # the text could contain private data, so only the type is kept
                    end = _RunEnds(ChannelOutcome.FAILED, type(error).__name__)
                reports.append(ChannelReport(saved.channel, end.outcome, end.reason))
                finish_channel(
                    self.database, saved.channel.telegram_id, end.outcome, run_id=self.run_id, reason=end.reason,
                    clock=self.clock,
                )
                if isinstance(end, _RunEnds):
                    break
            else:
                self._read_failed_messages_again()
        except _RunEnds as result:
            end = result
        except KeyboardInterrupt:
            end = _RunEnds(ChannelOutcome.STOPPED)
        except AppError as error:
            end = _RunEnds(ChannelOutcome.FAILED, type(error).__name__)

        outcome, reason = RunOutcome.COMPLETED, None
        if isinstance(end, _RunEnds):
            outcome = RunOutcome.FAILED if end.outcome is ChannelOutcome.FAILED else RunOutcome.STOPPED
            reason = end.reason
        with suppress(AppError):  # if the database fails here, the next run closes this one
            finish_run(self.database, self.run_id, outcome, clock=self.clock)
        return CollectionReport(outcome, tuple(reports), reason, self.wait_until)

    def _collect(self, saved: SavedChannel) -> ChannelOutcome:
        channel = self._ask(Request.RESOLVE, lambda: self.gateway.find_channel(saved.channel))
        number = saved.channel.telegram_id
        if channel.telegram_id != number:
            raise _ChannelEnds(ChannelOutcome.FAILED, "different_channel")
        if channel != saved.channel:
            add_channel(self.database, channel, clock=self.clock)
        self.found.append(channel)

        position = saved.last_message_id
        if position is None:
            start = first_moment(self.clock())
            last = self._ask(Request.HISTORY, lambda: self.gateway.last_id_before(channel, start))
            position = start_reading(self.database, number, last + 1, clock=self.clock)

        newest = self._ask(Request.HISTORY, lambda: self.gateway.newest_page(channel, PAGE_SIZE))
        if not newest.ids and newest.after is None:
            return ChannelOutcome.CAUGHT_UP
        # This number decides if older messages are still missing, so it must fit the oldest entry.
        if not newest.ids or not _fits(newest, min(newest.ids) - 1):
            raise _ChannelEnds(ChannelOutcome.FAILED, "wrong_page")
        pages = 0
        while newest.after > position:  # messages are missing in between
            if self.page_limit is not None and pages >= self.page_limit:
                return ChannelOutcome.LIMIT_REACHED
            after = position
            page = self._ask(Request.HISTORY, lambda: self.gateway.next_page(channel, after, PAGE_SIZE))
            if not _fits(page, after):
                raise _ChannelEnds(ChannelOutcome.FAILED, "wrong_page")
            position = self._save(channel, page).last_message_id
            if position <= after:  # newer messages exist, so this must not look like the end
                raise _ChannelEnds(ChannelOutcome.FAILED, "no_progress")
            pages += 1
        self._save(channel, newest)  # the rest, and edits of messages that were saved earlier
        return ChannelOutcome.CAUGHT_UP

    def _read_failed_messages_again(self) -> None:
        """One message per request, so that a message that always fails uses up only its own attempts."""
        left = RETRIED_MESSAGES
        for channel in self.found:
            for number in messages_to_retry(self.database, channel.telegram_id, clock=self.clock)[:left]:
                left -= 1
                failed = Page(unreadable_ids=(number,))
                try:
                    page = self._ask(Request.MESSAGES, lambda number=number: self.gateway.messages(channel, [number]))
                except (_RunEnds, AppError):
                    raise
                except _ChannelEnds as end:
                    if end.reason == IncompleteAnswer.reason:
                        self._save(channel, failed)
                    break
                except Exception as error:
                    self._save(channel, failed)
                    raise _RunEnds(ChannelOutcome.FAILED, type(error).__name__) from None
                complete = page.after is None and page.ids == (number,)
                self._save(channel, page if complete else failed)

    def _save(self, channel: Channel, page: Page) -> SavedPage:
        for last_attempt in (False, True):
            try:
                return save_page(self.database, channel.telegram_id, page, run_id=self.run_id, clock=self.clock)
            except DatabaseBusy:
                if last_attempt:
                    raise
        raise AssertionError("unreachable")

    def _ask(self, request: Request, send: Callable[[], Answer]) -> Answer:
        """Send one request, and repeat it after a lost connection or a short wait."""
        pauses = iter(RETRY_PAUSES)
        if self.asked:
            self._pause(PAUSE)
        self.asked = True
        while True:
            if self.stop.is_set():
                raise _RunEnds(ChannelOutcome.STOPPED)
            try:
                return send()
            except (ConnectionLost, IncompleteAnswer) as error:
                pause = next(pauses, None)
                if pause is None:
                    end = _RunEnds if isinstance(error, ConnectionLost) else _ChannelEnds
                    raise end(ChannelOutcome.FAILED, error.reason) from None
                self._pause(pause)
            except RateLimited as error:
                self._wait(request, max(1, error.seconds))
            except ChannelUnavailable as error:
                raise _ChannelEnds(ChannelOutcome.FAILED, error.reason) from None
            except GatewayError as error:
                raise _RunEnds(ChannelOutcome.FAILED, error.reason) from None

    def _wait(self, request: Request, seconds: int) -> None:
        until = self.clock() + timedelta(seconds=seconds)
        save_wait(self.database, request, until, clock=self.clock)  # also respected after a crash
        self.waited += seconds
        if seconds > LONGEST_WAIT or self.waited > ALL_WAITS:
            self.wait_until = until
            raise _RunEnds(ChannelOutcome.RATE_LIMITED, RateLimited.reason)
        self._pause(seconds)

    def _pause(self, seconds: float) -> None:
        """Short steps, so that a stop does not have to wait for the end."""
        while seconds > 0 and not self.stop.is_set():
            step = min(seconds, 0.5)
            self.sleep(step)
            seconds -= step
