"""The status of a job and the changes that are allowed."""

from enum import StrEnum

from udemy_app.errors import InvalidTransition


class JobStatus(StrEnum):
    DISCOVERED = "discovered"
    QUEUED = "queued"
    PROCESSING = "processing"
    OPENED = "opened"
    COMPLETED = "completed"
    FAILED = "failed"
    RETRY_PENDING = "retry_pending"
    SKIPPED = "skipped"


S = JobStatus
TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    S.DISCOVERED: frozenset({S.QUEUED, S.SKIPPED}),
    S.QUEUED: frozenset({S.PROCESSING, S.SKIPPED}),
    S.PROCESSING: frozenset({S.OPENED, S.RETRY_PENDING, S.FAILED}),
    S.OPENED: frozenset({S.COMPLETED, S.RETRY_PENDING, S.FAILED}),
    S.RETRY_PENDING: frozenset({S.PROCESSING, S.QUEUED, S.SKIPPED}),
    S.FAILED: frozenset({S.QUEUED}),
    S.SKIPPED: frozenset({S.QUEUED}),
    S.COMPLETED: frozenset(),
}


def check_transition(current: JobStatus, new: JobStatus) -> None:
    if new not in TRANSITIONS[current]:
        raise InvalidTransition(f"A job cannot change from {current} to {new}.")


class SourceStatus(StrEnum):
    """What the last check of a configured source found."""

    UNCHECKED = "unchecked"
    ACCESSIBLE = "accessible"
    MEMBERSHIP_REQUIRED = "membership_required"
    INACCESSIBLE = "inaccessible"
    RESOLUTION_ERROR = "resolution_error"
