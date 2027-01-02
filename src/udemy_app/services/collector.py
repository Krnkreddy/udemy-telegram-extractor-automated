"""
Collect the new messages of all enabled channels.

The reading position moves only together with the saved links, see ``collection``. A run can
therefore end at any moment, and the next run continues at the last saved page.
"""

import threading
import time
from collections.abc import Callable, Collection
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import TypeVar

from udemy_app.clock import Clock, utc_now
from udemy_app.domain.telegram import Channel, Message, Page
from udemy_app.errors import AppError, DatabaseBusy
from udemy_app.locking import only_one
from udemy_app.services.channels import SavedChannel, add_channel, list_channels
from udemy_app.services.collection import (
    ChannelOutcome, Gaps, Request, SavedPage, find_gaps, finish_channel, first_attempt, messages_to_retry, save_page,
    save_wait, start_reading, waiting_until,
)
from udemy_app.services.runs import RunKind, RunOutcome, fail_open_runs, finish_run, start_run
from udemy_app.storage.database import Database
from udemy_app.telegram.gateway import (
    AccessDenied, Cause, ChannelUnavailable, ConnectionLost, Gateway, GatewayError, IncompleteAnswer, RateLimited,
)

FIRST_HISTORY = timedelta(days=7)  # how far back the first collection of a channel goes
PAGE_SIZE = 100  # the most that Telegram returns at once
PAUSE = 1.0  # seconds between two requests
RETRY_PAUSES = (2.0, 4.0, 8.0, 16.0)  # after a lost connection or an incomplete answer
RETRIED_MESSAGES = 20  # the most unreadable messages that one run tries again
LONGEST_WAIT = 60  # a longer wait that Telegram asks for ends the run
ALL_WAITS = 120  # the same for all waits of a run together

Answer = TypeVar("Answer")
Progress = Callable[[Channel, int], None]


@dataclass
class Counts:
    """What one run saved for a channel, counted only after the database confirmed it."""

    read: int = 0
    updated: int = 0
    repeated: int = 0
    ignored: int = 0
    new_links: int = 0
    new_discoveries: int = 0

    def add(self, page: SavedPage) -> None:
        for name in vars(self):
            setattr(self, name, getattr(self, name) + getattr(page, name))


@dataclass(frozen=True)
class ChannelReport:
    channel: Channel
    outcome: ChannelOutcome
    reason: str | None = None
    cause: Cause | None = None  # what Telegram said about a channel that is not available
    counts: Counts = field(default_factory=Counts)
    before: int | None = None  # the reading position at the start of the run and now, as it is saved
    after: int | None = None
    gaps: Gaps | None = None  # messages that could not be read, also in earlier runs; None if that is not known


@dataclass(frozen=True)
class CollectionReport:
    """
    ``COMPLETED`` means that every channel was tried and not all of them failed.

    Single channels can still have failed. If all failed, ``reason`` is the one they share, or
    ``all_channels_failed``.
    """

    outcome: RunOutcome
    channels: tuple[ChannelReport, ...] = ()
    reason: str | None = None
    wait_until: datetime | None = None


class _ChannelEnds(Exception):
    """Continue with the next channel."""

    def __init__(self, outcome: ChannelOutcome, reason: str | None = None, cause: Cause | None = None) -> None:
        self.outcome = outcome
        self.reason = reason
        self.cause = cause


class _RunEnds(_ChannelEnds):
    """Stop the whole run."""


class _RequestFails(_RunEnds):
    """While the new messages of a channel are read, this ends only that channel."""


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

    Only after that, messages that could not be read earlier are tried again, but not in channels
    that failed in this run.

    A problem with one channel, such as a lost connection or an unknown error, does not stop the
    others. Problems with the account, long waits and a failing database end the run.

    ``page_limit`` ends each channel after that many pages. ``stop`` ends the run before the next
    request; Ctrl+C does the same. Raises ``AlreadyCollecting`` if another process is collecting.
    """
    with only_one(database.path.with_name("collector.lock")):
        return collect_locked(database, gateway, page_limit=page_limit, stop=stop, clock=clock, sleep=sleep)


def collect_locked(
    database: Database,
    gateway: Gateway,
    *,
    only: Collection[int] | None = None,
    missing: bool = False,
    page_limit: int | None = None,
    stop: threading.Event | None = None,
    clock: Clock = utc_now,
    sleep: Callable[[float], None] = time.sleep,
    progress: Progress | None = None,
) -> CollectionReport:
    """
    The same as ``collect`` for a caller that holds the lock already.

    With ``only``, just the channels with these numbers are read, and the run is ``COMPLETED`` only if each of
    them was read to its end and none has a message that could not be read, in this run or earlier. ``missing``
    says that something else that belongs to the run cannot be read. Otherwise it is ``FAILED``, also in the database.

    ``progress`` gets the channel and the number of its new messages so far: at its start, and after each page
    that was saved. Its errors are ignored.
    """
    fail_open_runs(database, RunKind.COLLECT, clock=clock)
    waits = (waiting_until(database, r, clock=clock) for r in (Request.HISTORY, Request.MESSAGES, Request.RESOLVE))
    wait = max((until for until in waits if until), default=None)
    if wait:
        return CollectionReport(RunOutcome.STOPPED, reason=RateLimited.reason, wait_until=wait)
    return _Run(
        database, gateway, only, missing, page_limit, stop or threading.Event(), clock, sleep, progress,
    ).run()


def _fits(page: Page, after: int) -> bool:
    """Whether a page answers the request and does not contradict itself. It can still be incomplete."""
    groups = ({message.id for message in page.messages}, set(page.empty_ids), set(page.unreadable_ids))
    numbers = set(page.ids)
    return page.after == after and sum(map(len, groups)) == len(numbers) and all(n > after for n in numbers)


def _posted_before(message: Message, moment: datetime) -> bool | None:
    """None if the message does not say when it was posted."""
    if message.posted_at is None or message.posted_at.tzinfo is None:
        return None
    return message.posted_at < moment


def _contradicts(page: Page, last: int, start: datetime) -> bool:
    """Whether a page shows that ``last`` is not the last message from before the first collection starts."""
    return any(_posted_before(message, start) is (message.id > last) for message in page.messages)


class _Run:
    def __init__(
        self, database: Database, gateway: Gateway, only: Collection[int] | None, missing: bool,
        page_limit: int | None, stop: threading.Event, clock: Clock, sleep: Callable[[float], None],
        progress: Progress | None,
    ) -> None:
        self.database = database
        self.gateway = gateway
        self.only = None if only is None else set(only)
        self.missing = missing
        self.page_limit = page_limit
        self.stop = stop
        self.clock = clock
        self.sleep = sleep
        self.progress = progress
        self.counts: dict[int, Counts] = {}
        self.run_id = start_run(database, RunKind.COLLECT, clock=clock)
        self.asked = False
        self.waited = 0
        self.wait_until: datetime | None = None
        self.read: list[Channel] = []

    def run(self) -> CollectionReport:
        reports: list[ChannelReport] = []
        end = _ChannelEnds(ChannelOutcome.CAUGHT_UP)
        try:
            for saved in list_channels(self.database, only_enabled=True):
                if self.only is not None and saved.channel.telegram_id not in self.only:
                    continue
                finished = self.clock()  # saved only for a channel that is caught up, and checked before
                counts = self.counts[saved.channel.telegram_id] = Counts()
                try:
                    self._tell(saved.channel)
                    channel = self._find(saved)
                    end = _ChannelEnds(self._collect(channel, saved.last_message_id))
                    finished = self._checked_time()
                    self.read.append(channel)
                except _RequestFails as result:
                    end = _ChannelEnds(result.outcome, result.reason, result.cause)
                except _ChannelEnds as result:
                    end = result
                except KeyboardInterrupt:
                    end = _RunEnds(ChannelOutcome.STOPPED)
                except AppError as error:  # the database
                    end = _RunEnds(ChannelOutcome.FAILED, type(error).__name__)
                except Exception as error:  # the text could contain private data, so only the type is kept
                    end = _ChannelEnds(ChannelOutcome.FAILED, type(error).__name__)
                report = ChannelReport(
                    saved.channel, end.outcome, end.reason, end.cause, counts, saved.last_message_id,
                )
                # Nothing counts as finished before that is saved.
                unsaved = replace(report, outcome=ChannelOutcome.FAILED, reason="result_not_saved")
                reports.append(unsaved if end.outcome is ChannelOutcome.CAUGHT_UP else report)
                finish_channel(
                    self.database, saved.channel.telegram_id, end.outcome, run_id=self.run_id, reason=end.reason,
                    clock=lambda: finished,
                )
                reports[-1] = report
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
        try:
            reports = self._with_positions(reports)
        except AppError as error:
            end = _RunEnds(ChannelOutcome.FAILED, type(error).__name__)

        outcome, reason = RunOutcome.COMPLETED, None
        if isinstance(end, _RunEnds):
            outcome = RunOutcome.FAILED if end.outcome is ChannelOutcome.FAILED else RunOutcome.STOPPED
            reason = end.reason
        elif reports and all(report.outcome is ChannelOutcome.FAILED for report in reports):
            outcome = RunOutcome.FAILED
            reasons = {report.reason for report in reports}
            reason = reasons.pop() if len(reasons) == 1 else "all_channels_failed"
        elif self.only is not None and (self.missing or self._incomplete(reports)):
            outcome, reason = RunOutcome.FAILED, "incomplete"
        try:
            finish_run(self.database, self.run_id, outcome, clock=self.clock)
        except AppError as error:  # the next run closes this one as failed
            if outcome is RunOutcome.COMPLETED:
                outcome, reason = RunOutcome.FAILED, type(error).__name__
        return CollectionReport(outcome, tuple(reports), reason, self.wait_until)

    def _incomplete(self, reports: list[ChannelReport]) -> bool:
        return {report.channel.telegram_id for report in reports} != self.only or any(
            report.outcome is not ChannelOutcome.CAUGHT_UP or report.gaps != Gaps() for report in reports
        )

    def _with_positions(self, reports: list[ChannelReport]) -> list[ChannelReport]:
        """Read from the database what is really saved now, after the retries too."""
        positions = {saved.channel.telegram_id: saved.last_message_id for saved in list_channels(self.database)}
        complete = []
        for report in reports:
            number = report.channel.telegram_id
            complete.append(replace(report, after=positions[number], gaps=find_gaps(self.database, number)))
        return complete

    def _tell(self, channel: Channel) -> None:
        if self.progress:
            with suppress(Exception):  # for example a closed pipe; it must not end the collection
                self.progress(channel, self.counts[channel.telegram_id].read)

    def _find(self, saved: SavedChannel) -> Channel:
        channel = self._ask(Request.RESOLVE, lambda: self.gateway.find_channel(saved.channel))
        if channel.telegram_id != saved.channel.telegram_id:
            raise _ChannelEnds(ChannelOutcome.FAILED, "different_channel")
        if channel != saved.channel:
            add_channel(self.database, channel, clock=self._checked_time)
        return channel

    def _collect(self, channel: Channel, position: int | None) -> ChannelOutcome:
        number, start = channel.telegram_id, None
        if position is None:  # the first collection: nothing is saved before its start is confirmed
            start = first_moment(first_attempt(self.database, number, clock=self._checked_time))
            position = self._last_before(channel, start)

        newest = self._ask(Request.HISTORY, lambda: self.gateway.newest_page(channel, PAGE_SIZE))
        if not newest.ids and newest.after is None:
            if start is not None:
                if position:  # this message was read a moment ago
                    raise _ChannelEnds(ChannelOutcome.FAILED, "wrong_start")
                start_reading(self.database, number, 1, clock=self._checked_time)
            return ChannelOutcome.CAUGHT_UP
        # This number decides if older messages are still missing, so it must fit the oldest entry.
        if not newest.ids or not _fits(newest, min(newest.ids) - 1):
            raise _ChannelEnds(ChannelOutcome.FAILED, "wrong_page")
        if start is not None and (max(newest.ids) < position or _contradicts(newest, position, start)):
            raise _ChannelEnds(ChannelOutcome.FAILED, "wrong_start")
        pages = 0
        while newest.after > position:  # messages are missing in between
            if self.page_limit is not None and pages >= self.page_limit:
                return ChannelOutcome.LIMIT_REACHED
            after = position
            page = self._ask(Request.HISTORY, lambda: self.gateway.next_page(channel, after, PAGE_SIZE))
            if not _fits(page, after):
                raise _ChannelEnds(ChannelOutcome.FAILED, "wrong_page")
            if not page.ids:  # newer messages exist, so this must not look like the end
                raise _ChannelEnds(ChannelOutcome.FAILED, "no_progress")
            if start is not None:
                if _contradicts(page, position, start):
                    raise _ChannelEnds(ChannelOutcome.FAILED, "wrong_start")
                start_reading(self.database, number, position + 1, clock=self._checked_time)
                start = None
            position = self._save(channel, page).last_message_id
            pages += 1
        if start is not None:
            start_reading(self.database, number, position + 1, clock=self._checked_time)
        self._save(channel, newest)  # the rest, and edits of messages that were saved earlier
        return ChannelOutcome.CAUGHT_UP

    def _last_before(self, channel: Channel, start: datetime) -> int:
        """
        The last message from before the first collection starts, or 0.

        All messages up to this one are never read. So the message itself must show that it is old
        enough. For 0 nothing is left out and nothing has to be shown.
        """
        last = self._ask(Request.HISTORY, lambda: self.gateway.last_id_before(channel, start))
        if type(last) is not int or last < 0:
            raise _ChannelEnds(ChannelOutcome.FAILED, "wrong_start")
        if last:
            page = self._ask(Request.MESSAGES, lambda: self.gateway.messages(channel, [last]))
            known = page.after is None and page.ids == (last,) and page.messages
            before = _posted_before(page.messages[0], start) if known else None
            if not before:
                raise _ChannelEnds(ChannelOutcome.FAILED, "unverified_start" if before is None else "wrong_start")
        return last

    def _read_failed_messages_again(self) -> None:
        """One message per request, so that a message that always fails uses up only its own attempts."""
        left = RETRIED_MESSAGES
        for channel in self.read:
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
                saved = save_page(
                    self.database, channel.telegram_id, page, run_id=self.run_id, clock=self._checked_time,
                )
                self.counts[channel.telegram_id].add(saved)
                self._tell(channel)
                return saved
            except DatabaseBusy:
                if last_attempt:
                    raise
        raise AssertionError("unreachable")

    def _checked_time(self) -> datetime:
        """
        The time that is saved with a page or a channel.

        The clock can change after the last answer. So exactly the value that is saved is compared with
        Telegram's time, and the clock is not read again for it.
        """
        moment = self.clock()
        try:
            self.gateway.check_time(moment)
        except AccessDenied as error:
            raise _RunEnds(ChannelOutcome.FAILED, error.reason) from None
        return moment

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
                    end = _RequestFails if isinstance(error, ConnectionLost) else _ChannelEnds
                    raise end(ChannelOutcome.FAILED, error.reason) from None
                self._pause(pause)
            except RateLimited as error:
                self._wait(request, max(1, error.seconds))
            except ChannelUnavailable as error:
                raise _ChannelEnds(ChannelOutcome.FAILED, error.reason, error.cause) from None
            except AccessDenied as error:
                raise _RunEnds(ChannelOutcome.FAILED, error.reason) from None
            except GatewayError as error:
                raise _RequestFails(ChannelOutcome.FAILED, error.reason) from None

    def _wait(self, request: Request, seconds: int) -> None:
        now = self.clock()  # read once: the length of the wait must stay right if the clock changes
        until = now + timedelta(seconds=seconds)
        save_wait(self.database, request, until, clock=lambda: now)  # also respected after a crash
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
