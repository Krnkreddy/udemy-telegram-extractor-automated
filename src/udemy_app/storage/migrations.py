"""
The schema, as numbered migrations.

Never change a published migration: add a new one. Each entry is applied in one
transaction, and its checksum is stored to detect a changed migration.
"""

import hashlib
from dataclasses import dataclass

APPLICATION_ID = 0x55544731  # "UTG1", stored in the file header


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    statements: tuple[str, ...]

    @property
    def checksum(self) -> str:
        return hashlib.sha256("\0".join(self.statements).encode("utf-8")).hexdigest()


_INITIAL = Migration(1, "initial schema", (
    f"PRAGMA application_id = {APPLICATION_ID}",
    """
    CREATE TABLE schema_migrations (
        version INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        checksum TEXT NOT NULL,
        applied_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE channels (
        id INTEGER PRIMARY KEY,
        telegram_id INTEGER NOT NULL UNIQUE,
        username TEXT,
        title TEXT,
        enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE runs (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL CHECK (kind IN ('collect', 'process')),
        started_at TEXT NOT NULL,
        finished_at TEXT,
        outcome TEXT CHECK (outcome IN ('completed', 'stopped', 'failed')),
        CHECK ((finished_at IS NULL) = (outcome IS NULL))
    )
    """,
    """
    CREATE TABLE messages (
        id INTEGER PRIMARY KEY,
        channel_id INTEGER NOT NULL REFERENCES channels (id),
        telegram_message_id INTEGER NOT NULL CHECK (telegram_message_id > 0),
        posted_at TEXT,
        edited_at TEXT,
        recorded_at TEXT NOT NULL,
        UNIQUE (channel_id, telegram_message_id)
    )
    """,
    """
    CREATE TABLE links (
        id INTEGER PRIMARY KEY,
        method TEXT NOT NULL CHECK (method IN ('coursefolder', 'enroll_now')),
        normalized_url TEXT NOT NULL,
        first_discovered_at TEXT NOT NULL,
        UNIQUE (method, normalized_url)
    )
    """,
    """
    CREATE TABLE discoveries (
        id INTEGER PRIMARY KEY,
        link_id INTEGER NOT NULL REFERENCES links (id),
        message_id INTEGER NOT NULL REFERENCES messages (id),
        original_url TEXT NOT NULL,
        source TEXT NOT NULL CHECK (source IN ('text', 'hidden_link', 'button')),
        position INTEGER NOT NULL CHECK (position >= 0),
        run_id INTEGER REFERENCES runs (id),
        discovered_at TEXT NOT NULL,
        UNIQUE (message_id, link_id, source, position, original_url)
    )
    """,
    "CREATE INDEX discoveries_by_link ON discoveries (link_id)",
    """
    CREATE TABLE jobs (
        id INTEGER PRIMARY KEY,
        link_id INTEGER NOT NULL UNIQUE REFERENCES links (id),
        status TEXT NOT NULL CHECK (status IN (
            'discovered', 'queued', 'processing', 'opened',
            'completed', 'failed', 'retry_pending', 'skipped'
        )),
        failure_count INTEGER NOT NULL DEFAULT 0 CHECK (failure_count >= 0),
        next_attempt_at TEXT,
        reason TEXT,
        claim_owner TEXT,
        claim_token TEXT UNIQUE,
        claim_expires_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        CHECK ((status IN ('processing', 'opened')) = (claim_token IS NOT NULL)),
        CHECK ((claim_token IS NULL) = (claim_owner IS NULL)),
        CHECK ((claim_token IS NULL) = (claim_expires_at IS NULL)),
        CHECK (next_attempt_at IS NULL OR status = 'retry_pending')
    )
    """,
    "CREATE INDEX jobs_by_status ON jobs (status, next_attempt_at)",
    """
    CREATE TABLE attempts (
        id INTEGER PRIMARY KEY,
        job_id INTEGER NOT NULL REFERENCES jobs (id),
        number INTEGER NOT NULL CHECK (number > 0),
        claim_token TEXT NOT NULL UNIQUE,
        worker TEXT NOT NULL,
        run_id INTEGER REFERENCES runs (id),
        started_at TEXT NOT NULL,
        opened_at TEXT,
        http_status INTEGER,
        final_url TEXT,
        finished_at TEXT,
        outcome TEXT CHECK (outcome IN (
            'completed', 'retry', 'failed', 'needs_attention', 'released', 'expired'
        )),
        reason TEXT,
        UNIQUE (job_id, number),
        UNIQUE (id, job_id),
        CHECK ((finished_at IS NULL) = (outcome IS NULL))
    )
    """,
    """
    CREATE TABLE courses (
        id INTEGER PRIMARY KEY,
        slug TEXT NOT NULL UNIQUE,
        first_seen_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE course_links (
        id INTEGER PRIMARY KEY,
        course_id INTEGER NOT NULL REFERENCES courses (id),
        url TEXT NOT NULL UNIQUE,
        coupon TEXT,
        first_seen_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX course_links_by_course ON course_links (course_id)",
    """
    CREATE TABLE job_results (
        job_id INTEGER NOT NULL REFERENCES jobs (id),
        course_link_id INTEGER NOT NULL REFERENCES course_links (id),
        attempt_id INTEGER NOT NULL,
        original_url TEXT NOT NULL,
        proof TEXT NOT NULL CHECK (proof IN ('redirect', 'page_link')),
        verified_at TEXT NOT NULL,
        PRIMARY KEY (job_id, course_link_id),
        FOREIGN KEY (attempt_id, job_id) REFERENCES attempts (id, job_id)
    )
    """,
    """
    CREATE TABLE settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    # The database itself guarantees that a completed job has a saved result.
    """
    CREATE TRIGGER jobs_start_unfinished BEFORE INSERT ON jobs
    WHEN NEW.status = 'completed'
    BEGIN SELECT RAISE(ABORT, 'a new job cannot be completed'); END
    """,
    """
    CREATE TRIGGER jobs_complete_with_result BEFORE UPDATE OF status ON jobs
    WHEN NEW.status = 'completed' AND NOT EXISTS (SELECT 1 FROM job_results WHERE job_id = NEW.id)
    BEGIN SELECT RAISE(ABORT, 'a completed job needs a saved result'); END
    """,
    """
    CREATE TRIGGER job_results_keep_job BEFORE UPDATE OF job_id ON job_results
    WHEN NEW.job_id IS NOT OLD.job_id
        AND EXISTS (SELECT 1 FROM jobs WHERE id = OLD.job_id AND status = 'completed')
    BEGIN SELECT RAISE(ABORT, 'the result of a completed job cannot move to another job'); END
    """,
    """
    CREATE TRIGGER job_results_stay BEFORE DELETE ON job_results
    WHEN EXISTS (SELECT 1 FROM jobs WHERE id = OLD.job_id AND status = 'completed')
    BEGIN SELECT RAISE(ABORT, 'the result of a completed job cannot be deleted'); END
    """,
))

_COLLECTION = Migration(2, "telegram collection", (
    """
    CREATE TABLE channel_progress (
        channel_id INTEGER PRIMARY KEY REFERENCES channels (id),
        first_message_id INTEGER NOT NULL CHECK (first_message_id > 0),
        last_message_id INTEGER NOT NULL CHECK (last_message_id >= first_message_id - 1),
        caught_up_at TEXT,
        updated_at TEXT NOT NULL
    )
    """,
    # Going back would hide that messages were skipped.
    """
    CREATE TRIGGER channel_progress_never_goes_back BEFORE UPDATE ON channel_progress
    WHEN NEW.last_message_id < OLD.last_message_id OR NEW.first_message_id > OLD.first_message_id
    BEGIN SELECT RAISE(ABORT, 'progress cannot go back'); END
    """,
    """
    CREATE TABLE collection_results (
        run_id INTEGER NOT NULL REFERENCES runs (id),
        channel_id INTEGER NOT NULL REFERENCES channels (id),
        after_message_id INTEGER NOT NULL CHECK (after_message_id >= 0),
        through_message_id INTEGER NOT NULL CHECK (through_message_id >= after_message_id),
        messages_read INTEGER NOT NULL DEFAULT 0 CHECK (messages_read >= 0),
        links_ignored INTEGER NOT NULL DEFAULT 0 CHECK (links_ignored >= 0),
        new_links INTEGER NOT NULL DEFAULT 0 CHECK (new_links >= 0),
        new_discoveries INTEGER NOT NULL DEFAULT 0 CHECK (new_discoveries >= 0),
        outcome TEXT CHECK (outcome IN ('caught_up', 'limit_reached', 'stopped', 'rate_limited', 'failed')),
        reason TEXT,
        PRIMARY KEY (run_id, channel_id)
    )
    """,
    """
    CREATE TABLE message_issues (
        id INTEGER PRIMARY KEY,
        channel_id INTEGER NOT NULL REFERENCES channels (id),
        telegram_message_id INTEGER NOT NULL CHECK (telegram_message_id > 0),
        kind TEXT NOT NULL CHECK (kind IN ('rejected_address', 'button_without_address', 'unreadable_message')),
        source TEXT NOT NULL CHECK (source IN ('message', 'text', 'hidden_link', 'button')),
        position INTEGER NOT NULL CHECK (position >= 0),
        reason TEXT NOT NULL,
        run_id INTEGER REFERENCES runs (id),
        recorded_at TEXT NOT NULL,
        failure_count INTEGER NOT NULL DEFAULT 1 CHECK (failure_count > 0),
        next_attempt_at TEXT,
        resolved_at TEXT,
        UNIQUE (channel_id, telegram_message_id, kind, source, position),
        CHECK (next_attempt_at IS NULL OR (kind = 'unreadable_message' AND resolved_at IS NULL))
    )
    """,
    "CREATE INDEX message_issues_due ON message_issues (next_attempt_at) WHERE next_attempt_at IS NOT NULL",
    """
    CREATE TABLE telegram_waits (
        request TEXT PRIMARY KEY CHECK (request IN ('history', 'messages', 'resolve', 'sign_in')),
        wait_until TEXT NOT NULL,
        recorded_at TEXT NOT NULL
    )
    """,
))

_SOURCES = Migration(3, "telegram sources", (
    # A source is what the user configured. Its channel is unknown until Telegram was asked.
    """
    CREATE TABLE sources (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(name) > 0),
        channel_id INTEGER UNIQUE REFERENCES channels (id),
        status TEXT NOT NULL DEFAULT 'unchecked' CHECK (status IN (
            'unchecked', 'accessible', 'membership_required', 'inaccessible', 'resolution_error'
        )),
        reason TEXT,
        checked_at TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        CHECK (status <> 'accessible' OR channel_id IS NOT NULL),
        CHECK ((status = 'unchecked') = (checked_at IS NULL))
    )
    """,
))

MIGRATIONS: tuple[Migration, ...] = (_INITIAL, _COLLECTION, _SOURCES)
