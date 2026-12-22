"""
udemy_link_manager/models.py — Data models for Link Manager
===========================================================

Defines enumerations, item dataclasses, and statistics aggregates.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class LinkStatus(str, Enum):
    """Lifecycle and operational status of a link in the manager."""
    REMAINING = "remaining"      # Eligible to be opened in batch
    OPENED = "opened"            # Browser launch successfully requested
    FAILED = "failed"            # Browser launch encountered an error
    SKIPPED = "skipped"          # Explicitly skipped by user
    INVALID = "invalid"          # Malformed or non-Udemy URL
    DUPLICATE = "duplicate"      # Duplicate within the same loaded source


class EventType(str, Enum):
    """Classification of URL opening events."""
    INITIAL_BATCH = "initial_batch"      # Launched as part of normal batch
    REOPEN_SESSION = "reopen_session"    # Reopened from a past session
    REOPEN_SELECTED = "reopen_selected"  # Reopened via explicit user selection
    RESUME_SESSION = "resume_session"    # Resumed from an interrupted session
    RETRY_FAILED = "retry_failed"        # Retried following a previous launch failure
    REOPEN_RECENT = "reopen_recent"      # Reopened from recent history or date range
    MANUAL_SINGLE = "manual_single"      # Launched individually by user
    LEGACY_SUMMARY = "legacy_summary"    # Migrated historical summary record


@dataclass
class LinkItem:
    """Represents a single course URL managed within the application."""
    index: int                               # 1-based index in the current list
    original_url: str                        # The exact URL from the source file
    canonical_url: str                       # Normalized canonical URL
    course_slug: str                         # Extracted course identifier/slug
    coupon_code: Optional[str]               # Coupon code if present
    status: LinkStatus                       # Current status
    source: str                              # Source file or mode name
    first_opened_at: Optional[str] = None    # ISO 8601 UTC timestamp of first launch
    last_opened_at: Optional[str] = None     # ISO 8601 UTC timestamp of last launch
    error_message: Optional[str] = None      # Error message if launch failed
    is_favorite: bool = False                # Favorite/starred flag
    tags: str = ""                           # Comma-separated tags
    notes: str = ""                          # User-entered notes

    @property
    def display_name(self) -> str:
        """User-friendly display name derived from course slug."""
        if not self.course_slug:
            return self.original_url
        clean_slug = self.course_slug.replace("-", " ").strip()
        return clean_slug.title() if clean_slug else self.original_url

    @property
    def is_eligible_for_batch(self) -> bool:
        """True if this link can be opened during 'Open Next Batch'."""
        return self.status == LinkStatus.REMAINING


@dataclass
class UrlOpeningEvent:
    """Represents a single granular URL launch attempt."""
    id: int
    canonical_url: str
    original_url: str
    opened_at: str
    event_type: EventType
    status: str
    session_id: Optional[int] = None
    error_message: Optional[str] = None
    metadata_json: Optional[str] = None


@dataclass
class CourseCollection:
    """Represents a user-defined or smart collection of courses."""
    id: int
    name: str
    description: Optional[str]
    created_at: str
    updated_at: str
    is_smart: bool = False
    filter_query_json: Optional[str] = None
    item_count: int = 0


@dataclass
class DashboardStats:
    """Dashboard metrics aggregate."""
    total_valid: int = 0
    opened: int = 0
    remaining: int = 0
    skipped: int = 0
    failed: int = 0
    invalid: int = 0
    duplicates: int = 0
    favorites: int = 0

    @property
    def progress_percentage(self) -> float:
        """Percentage of eligible valid links that have been opened."""
        # Total trackable links = opened + remaining + skipped + failed
        trackable = self.opened + self.remaining + self.skipped + self.failed
        if trackable <= 0:
            return 0.0
        return round((self.opened / trackable) * 100.0, 1)


@dataclass
class BatchSession:
    """Summary of a batch opening session."""
    session_id: int
    started_at: str
    completed_at: Optional[str]
    total_requested: int
    total_launched: int
    total_failed: int
    total_skipped: int
    batch_size: int
    delay_seconds: float
    status: str
    pid: Optional[int] = None
    hostname: Optional[str] = None
    heartbeat_at: Optional[str] = None
    interrupted_reason: Optional[str] = None
    session_type: Optional[str] = "initial_batch"
