"""UTC time. Services receive a clock, so that tests can control the time."""

from collections.abc import Callable
from datetime import datetime, timezone

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_text(moment: datetime) -> str:
    """Fixed-width UTC text, so that text order is time order: ``2026-12-30T07:25:13.000000Z``."""
    if moment.tzinfo is None:
        raise ValueError("a time without a time zone is not allowed")
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
