"""One record for each time that links are collected or processed."""

from enum import StrEnum

from udemy_app.clock import Clock, to_text, utc_now
from udemy_app.errors import NotFound
from udemy_app.storage.database import Database


class RunKind(StrEnum):
    COLLECT = "collect"
    PROCESS = "process"


class RunOutcome(StrEnum):
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


def start_run(database: Database, kind: RunKind, *, clock: Clock = utc_now) -> int:
    with database.transaction() as connection:
        return connection.execute(
            "INSERT INTO runs (kind, started_at) VALUES (?, ?)", (kind, to_text(clock()))
        ).lastrowid


def finish_run(database: Database, run_id: int, outcome: RunOutcome, *, clock: Clock = utc_now) -> None:
    with database.transaction() as connection:
        changed = connection.execute(
            "UPDATE runs SET finished_at = ?, outcome = ? WHERE id = ? AND finished_at IS NULL",
            (to_text(clock()), outcome, run_id),
        ).rowcount
        if not changed:
            raise NotFound("There is no open run with this number.")


def fail_open_runs(database: Database, kind: RunKind, *, clock: Clock = utc_now) -> int:
    """Close the runs that a crash left open. Only for a caller that knows that no such run is active."""
    with database.transaction() as connection:
        return connection.execute(
            "UPDATE runs SET finished_at = ?, outcome = ? WHERE kind = ? AND finished_at IS NULL",
            (to_text(clock()), RunOutcome.FAILED, kind),
        ).rowcount
