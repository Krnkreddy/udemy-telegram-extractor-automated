"""
The processing queue.

A worker claims a job for a limited time and gets a secret token. Only the holder of the
current, unexpired token can change the job. Every operation is one ``BEGIN IMMEDIATE``
transaction, so this also holds between processes and after a crash.
"""

import re
import secrets
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum

from udemy_app.clock import Clock, to_text, utc_now
from udemy_app.domain.status import JobStatus, check_transition
from udemy_app.domain.urls import normalize_url, parse_course_url
from udemy_app.errors import ClaimLost, InvalidValue, NotFound
from udemy_app.services.settings import get_setting
from udemy_app.storage.database import Database

CLAIM_EXPIRED = "claim_expired"


class Proof(StrEnum):
    REDIRECT = "redirect"    # the link itself led to the course page
    PAGE_LINK = "page_link"  # the opened page contained the course link


@dataclass(frozen=True)
class VerifiedLink:
    url: str
    proof: Proof


@dataclass(frozen=True)
class Claim:
    job_id: int
    attempt_id: int
    attempt_number: int
    method: str
    url: str
    expires_at: str
    token: str = field(repr=False)


class JobQueue:
    def __init__(self, database: Database, *, clock: Clock = utc_now) -> None:
        self._database = database
        self._clock = clock

    # For the user

    def queue_discovered(self) -> int:
        """Put all newly discovered links into the queue."""
        with self._database.transaction() as connection:
            return connection.execute(
                "UPDATE jobs SET status = 'queued', updated_at = ? WHERE status = 'discovered'", (self._now(),)
            ).rowcount

    def counts(self) -> dict[JobStatus, int]:
        rows = self._database.query("SELECT status, count(*) FROM jobs GROUP BY status")
        found = {row[0]: row[1] for row in rows}
        return {status: found.get(status, 0) for status in JobStatus}

    def retry(self, job_id: int) -> None:
        """The user wants a failed, waiting or skipped job again: start counting failures from zero."""
        with self._database.transaction() as connection:
            self._move(connection, self._job(connection, job_id), JobStatus.QUEUED, failures=0)

    def skip(self, job_id: int) -> None:
        with self._database.transaction() as connection:
            self._move(connection, self._job(connection, job_id), JobStatus.SKIPPED, reason="skipped_by_user")

    # For workers

    def claim_next(self, worker: str, *, run_id: int | None = None) -> Claim | None:
        """Claim one job that is ready, or return ``None``. Expired claims are recovered first."""
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", worker):
            raise InvalidValue("The worker name is not allowed.")
        with self._database.transaction() as connection:
            self._recover(connection)
            now = self._now()
            job = connection.execute(
                "SELECT jobs.*, links.method, links.normalized_url FROM jobs JOIN links ON links.id = jobs.link_id"
                " WHERE status = 'queued' OR (status = 'retry_pending' AND next_attempt_at <= ?)"
                " ORDER BY status = 'retry_pending', next_attempt_at, jobs.id LIMIT 1",
                (now,),
            ).fetchone()
            if job is None:
                return None
            token = secrets.token_hex(16)
            expires = self._now(self._setting("claim_seconds"))
            self._move(connection, job, JobStatus.PROCESSING, claim=(worker, token, expires))
            number = connection.execute(
                "SELECT coalesce(max(number), 0) + 1 FROM attempts WHERE job_id = ?", (job["id"],)
            ).fetchone()[0]
            attempt = connection.execute(
                "INSERT INTO attempts (job_id, number, claim_token, worker, run_id, started_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (job["id"], number, token, worker, run_id, now),
            ).lastrowid
            return Claim(job["id"], attempt, number, job["method"], job["normalized_url"], expires, token)

    def extend_claim(self, claim: Claim) -> str:
        """Keep a long job. Returns the new expiry time."""
        with self._database.transaction() as connection:
            self._owned(connection, claim)
            expires = self._now(self._setting("claim_seconds"))
            connection.execute("UPDATE jobs SET claim_expires_at = ? WHERE id = ?", (expires, claim.job_id))
            return expires

    def mark_opened(self, claim: Claim, *, final_url: str, http_status: int | None = None) -> None:
        """The page loaded. This does not complete the job."""
        final_url = normalize_url(final_url)
        if http_status is not None and not (type(http_status) is int and 100 <= http_status <= 599):
            raise InvalidValue("The HTTP status is not allowed.")
        with self._database.transaction() as connection:
            job = self._owned(connection, claim)
            self._move(connection, job, JobStatus.OPENED, keep_claim=True)
            connection.execute(
                "UPDATE attempts SET opened_at = ?, final_url = ?, http_status = ? WHERE id = ?",
                (self._now(), final_url, http_status, claim.attempt_id),
            )

    def complete(self, claim: Claim, results: Sequence[VerifiedLink]) -> None:
        """
        Save the verified course links and complete the job, together or not at all.

        The page must have been opened first. Each address must be an exact Udemy course
        address, and a redirect must have ended at the final address saved by ``mark_opened``.
        That a page really contained a link is the responsibility of the worker.
        """
        if not results:
            raise InvalidValue("A job cannot be completed without a verified link.")
        courses = [(result, parse_course_url(result.url)) for result in results]
        with self._database.transaction() as connection:
            job = self._owned(connection, claim)
            check_transition(JobStatus(job["status"]), JobStatus.COMPLETED)
            final_url = connection.execute(
                "SELECT final_url FROM attempts WHERE claim_token = ?", (claim.token,)
            ).fetchone()[0]
            if any(result.proof == Proof.REDIRECT and course.url != final_url for result, course in courses):
                raise InvalidValue("The redirect proof does not match the saved final address.")
            now = self._now()
            for result, course in courses:
                connection.execute(
                    "INSERT INTO courses (slug, first_seen_at) VALUES (?, ?) ON CONFLICT (slug) DO NOTHING",
                    (course.slug, now),
                )
                connection.execute(
                    "INSERT INTO course_links (course_id, url, coupon, first_seen_at)"
                    " SELECT id, ?, ?, ? FROM courses WHERE slug = ? ON CONFLICT (url) DO NOTHING",
                    (course.url, course.coupon, now, course.slug),
                )
                connection.execute(
                    "INSERT INTO job_results (job_id, course_link_id, attempt_id, original_url, proof, verified_at)"
                    " SELECT ?, id, ?, ?, ?, ? FROM course_links WHERE url = ?"
                    " ON CONFLICT (job_id, course_link_id) DO NOTHING",
                    (claim.job_id, claim.attempt_id, result.url, result.proof, now, course.url),
                )
            self._finish_attempt(connection, claim.attempt_id, "completed")
            self._move(connection, job, JobStatus.COMPLETED)

    def fail(self, claim: Claim, reason: str, *, permanent: bool = False) -> JobStatus:
        """Record a failure. A temporary one is tried again later, until the limit is reached."""
        _check_reason(reason)
        with self._database.transaction() as connection:
            return self._fail(connection, self._owned(connection, claim), claim.attempt_id, reason, permanent)

    def needs_attention(self, claim: Claim, reason: str) -> None:
        """A person must act first, for example sign in. The job waits until the user retries it."""
        _check_reason(reason)
        with self._database.transaction() as connection:
            job = self._owned(connection, claim)
            self._finish_attempt(connection, claim.attempt_id, "needs_attention", reason)
            self._move(connection, job, JobStatus.RETRY_PENDING, reason=reason)

    def release(self, claim: Claim) -> None:
        """Give the job back when the worker stops. This is not a failure."""
        with self._database.transaction() as connection:
            job = self._owned(connection, claim)
            self._finish_attempt(connection, claim.attempt_id, "released")
            self._move(connection, job, JobStatus.RETRY_PENDING, reason="released", next_attempt=self._now())

    def recover_expired(self) -> int:
        """Take back the jobs of workers that crashed or hung. Returns how many."""
        with self._database.transaction() as connection:
            return self._recover(connection)

    # Inside a transaction

    def _recover(self, connection: sqlite3.Connection) -> int:
        expired = connection.execute(
            "SELECT jobs.*, attempts.id AS attempt_id FROM jobs"
            " JOIN attempts ON attempts.claim_token = jobs.claim_token WHERE claim_expires_at <= ?",
            (self._now(),),
        ).fetchall()
        for job in expired:
            # Counted as a failure: a link that always crashes the worker must not block the queue.
            self._fail(connection, job, job["attempt_id"], CLAIM_EXPIRED, False, outcome="expired")
        return len(expired)

    def _fail(
        self,
        connection: sqlite3.Connection,
        job: sqlite3.Row,
        attempt_id: int,
        reason: str,
        permanent: bool,
        outcome: str | None = None,
    ) -> JobStatus:
        failures = job["failure_count"] + 1
        if permanent or failures >= self._setting("max_attempts"):
            status, next_attempt = JobStatus.FAILED, None
        else:
            delays = self._setting("retry_delays_seconds")
            status, next_attempt = JobStatus.RETRY_PENDING, self._now(delays[min(failures, len(delays)) - 1])
        default = "failed" if status == JobStatus.FAILED else "retry"
        self._finish_attempt(connection, attempt_id, outcome or default, reason)
        self._move(connection, job, status, reason=reason, failures=failures, next_attempt=next_attempt)
        return status

    def _owned(self, connection: sqlite3.Connection, claim: Claim) -> sqlite3.Row:
        job = connection.execute(
            "SELECT * FROM jobs WHERE id = ? AND claim_token = ? AND claim_expires_at > ?",
            (claim.job_id, claim.token, self._now()),
        ).fetchone()
        if job is None:
            raise ClaimLost("The claim on this job has expired or ended. Nothing was saved.")
        return job

    def _job(self, connection: sqlite3.Connection, job_id: int) -> sqlite3.Row:
        job = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if job is None:
            raise NotFound("There is no job with this number.")
        return job

    def _move(
        self,
        connection: sqlite3.Connection,
        job: sqlite3.Row,
        status: JobStatus,
        *,
        reason: str | None = None,
        failures: int | None = None,
        next_attempt: str | None = None,
        claim: tuple[str, str, str] | None = None,
        keep_claim: bool = False,
    ) -> None:
        """The only place that changes the status of an existing job, besides ``queue_discovered``."""
        check_transition(JobStatus(job["status"]), status)
        if keep_claim:
            claim = (job["claim_owner"], job["claim_token"], job["claim_expires_at"])
        connection.execute(
            "UPDATE jobs SET status = ?, reason = ?, failure_count = ?, next_attempt_at = ?,"
            " claim_owner = ?, claim_token = ?, claim_expires_at = ?, updated_at = ? WHERE id = ?",
            (
                status, reason, job["failure_count"] if failures is None else failures, next_attempt,
                *(claim or (None, None, None)), self._now(), job["id"],
            ),
        )

    def _finish_attempt(
        self, connection: sqlite3.Connection, attempt_id: int, outcome: str, reason: str | None = None
    ) -> None:
        connection.execute(
            "UPDATE attempts SET finished_at = ?, outcome = ?, reason = ? WHERE id = ?",
            (self._now(), outcome, reason, attempt_id),
        )

    def _now(self, plus_seconds: int = 0) -> str:
        return to_text(self._clock() + timedelta(seconds=plus_seconds))

    def _setting(self, key: str):
        return get_setting(self._database, key)


def _check_reason(reason: str) -> None:
    """Only short codes, so that an error text with an address or a secret cannot be stored."""
    if not re.fullmatch(r"[a-z0-9_]{1,50}", reason):
        raise InvalidValue("The reason must be a short code such as page_timeout.")
