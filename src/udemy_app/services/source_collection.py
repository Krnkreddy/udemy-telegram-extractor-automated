"""
Collect the new messages of the configured sources, with one result for each of them.

The table of sources says what is read. Only a source that the last check could read is asked for messages.
All others keep their status as the result: nothing is looked for again here, and nothing is ever joined.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from udemy_app.domain.status import SourceStatus
from udemy_app.errors import InvalidValue
from udemy_app.services.channels import list_channels
from udemy_app.services.collection import ChannelOutcome, Gaps, find_gaps
from udemy_app.services.collector import ChannelReport, collect_locked
from udemy_app.services.runs import RunOutcome
from udemy_app.services.sources import Source, find_source, list_sources
from udemy_app.storage.database import Database
from udemy_app.telegram.gateway import Cause, Gateway


class SourceOutcome(StrEnum):
    COMPLETED = "completed"
    NO_NEW_MESSAGES = "no_new_messages"  # completed too
    COMPLETED_WITH_KNOWN_GAPS = "completed_with_known_gaps"  # read to the end, but messages could not be read
    PARTIALLY_COMPLETED = "partially_completed"  # some of it is saved, and the next run continues there
    FAILED = "failed"  # no message is saved
    SKIPPED = "skipped"
    INACCESSIBLE = "inaccessible"
    MEMBERSHIP_REQUIRED = "membership_required"
    RESOLUTION_ERROR = "resolution_error"
    NOT_ATTEMPTED = "not_attempted"


O = SourceOutcome
SUCCESSFUL = (O.COMPLETED, O.NO_NEW_MESSAGES)
_BY_STATUS = {
    SourceStatus.UNCHECKED: O.NOT_ATTEMPTED,
    SourceStatus.MEMBERSHIP_REQUIRED: O.MEMBERSHIP_REQUIRED,
    SourceStatus.INACCESSIBLE: O.INACCESSIBLE,
    SourceStatus.RESOLUTION_ERROR: O.RESOLUTION_ERROR,
}
_BY_CAUSE = {
    Cause.PRIVATE: O.MEMBERSHIP_REQUIRED, Cause.BANNED: O.INACCESSIBLE, Cause.FORBIDDEN: O.INACCESSIBLE,
}


@dataclass(frozen=True)
class SourceResult:
    source: Source
    outcome: SourceOutcome
    reason: str | None = None
    report: ChannelReport | None = None  # None if Telegram was not asked about this source
    gaps: Gaps | None = Gaps()  # open gaps of this and of earlier runs; None if that is not known


@dataclass(frozen=True)
class SourcesReport:
    """``reason`` is the one of the whole run. It is None only if the run was saved as completed or never began."""

    results: tuple[SourceResult, ...]
    reason: str | None = None
    wait_until: datetime | None = None
    successful: bool = False  # every source was read to its end, and all of it is saved


def choose_sources(database: Database, names: Sequence[str] = ()) -> list[Source]:
    """All sources, or those with these names. A source that is named twice counts once."""
    configured = list_sources(database)
    if not configured:
        raise InvalidValue("No sources are configured. Run the init command.")
    if not names:
        return configured
    chosen = set()
    for name in names:
        source = find_source(database, name)
        if source is None:
            raise InvalidValue("There is no source with one of these names. The status command shows all names.")
        chosen.add(source.name)
    return [source for source in configured if source.name in chosen]


def collect_sources(
    database: Database, gateway: Gateway, sources: Sequence[Source], **options: Any
) -> SourcesReport:
    """
    Read these sources one after the other. The caller holds the lock of the application.

    A problem with one source does not stop the others, but then the run is not successful. ``options`` are
    those of ``collect_locked``. If no source can be read, Telegram is not asked at all.

    Messages that could not be read in earlier runs belong to the result of each source, also if it is not read now.
    """
    gaps = {s.name: find_gaps(database, s.channel.telegram_id) if s.channel else Gaps() for s in sources}
    enabled = {saved.channel.telegram_id for saved in list_channels(database, only_enabled=True)}
    results: dict[str, SourceResult] = {}
    readable: dict[int, Source] = {}
    for source in sources:
        if source.status is not SourceStatus.ACCESSIBLE:
            outcome, reason = _BY_STATUS[source.status], source.reason or "unchecked"
            results[source.name] = SourceResult(source, outcome, reason, gaps=gaps[source.name])
        elif source.channel.telegram_id not in enabled:
            results[source.name] = SourceResult(source, O.SKIPPED, "disabled", gaps=gaps[source.name])
        else:
            readable[source.channel.telegram_id] = source
    run = None
    if readable:
        run = collect_locked(database, gateway, only=readable.keys(), missing=bool(results), **options)
        for report in run.channels:
            source = readable.pop(report.channel.telegram_id)
            results[source.name] = SourceResult(source, *_judged(report), report, report.gaps)
        for source in readable.values():
            results[source.name] = SourceResult(source, O.NOT_ATTEMPTED, "run_ended", gaps=gaps[source.name])
    ordered = tuple(results[source.name] for source in sources)
    if run is None:
        return SourcesReport(ordered)
    completed = run.outcome is RunOutcome.COMPLETED
    return SourcesReport(
        ordered, None if completed else run.reason or str(run.outcome), run.wait_until,
        completed and all(result.outcome in SUCCESSFUL for result in ordered),
    )


def _judged(report: ChannelReport) -> tuple[SourceOutcome, str | None]:
    counts = report.counts
    if report.outcome is ChannelOutcome.CAUGHT_UP:
        if report.gaps is None:
            return O.PARTIALLY_COMPLETED, "gaps_unknown"
        if report.gaps.total:
            return O.COMPLETED_WITH_KNOWN_GAPS, "messages_given_up" if report.gaps.given_up else "messages_waiting"
        return (O.COMPLETED if counts.read or counts.updated else O.NO_NEW_MESSAGES), None
    reason = report.reason or str(report.outcome)
    if report.cause in _BY_CAUSE:
        return _BY_CAUSE[report.cause], report.cause
    if report.cause or reason == "different_channel":
        return O.RESOLUTION_ERROR, report.cause or reason
    return (O.PARTIALLY_COMPLETED if counts.read or counts.updated else O.FAILED), reason
