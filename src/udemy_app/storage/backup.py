"""
Backups made with SQLite's own backup function.

Copying only the main file could lose data that is still in the ``-wal`` file. A finished
backup is one complete file. It gets its final name only after it passed all checks.
"""

import os
import shutil
import sqlite3
import tempfile
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from udemy_app.clock import Clock, utc_now
from udemy_app.errors import BackupError, DatabaseError, SchemaTooNew
from udemy_app.paths import create_folder
from udemy_app.storage.database import Database, explained_errors
from udemy_app.storage.migrations import MIGRATIONS, Migration

COUNTED = ("channels", "messages", "links", "discoveries", "jobs", "attempts", "course_links", "job_results")


@dataclass(frozen=True)
class BackupReport:
    path: Path
    schema_version: int
    counts: dict[str, int]


def create_backup(
    database: Database, folder: Path, *, clock: Clock = utc_now, migrations: Sequence[Migration] = MIGRATIONS
) -> BackupReport:
    """Save a checked backup under a new name. An existing file is never replaced."""
    create_folder(folder)
    final = folder / f"udemy_telegram-{clock().strftime('%Y%m%dT%H%M%S%fZ')}.sqlite3"
    if final.exists():
        raise BackupError("A backup with this name already exists. It was not changed.")
    handle, name = tempfile.mkstemp(prefix="unfinished-", suffix=".tmp", dir=folder)
    os.close(handle)
    unfinished = Path(name)
    try:
        with explained_errors(), closing(sqlite3.connect(unfinished, isolation_level=None)) as target:
            database.connection.backup(target)
            target.execute("PRAGMA journal_mode = DELETE")  # one file, without -wal and -shm
        with unfinished.open("rb+") as file:
            os.fsync(file.fileno())
        report = validate_backup(unfinished, migrations=migrations)
        _publish(unfinished, final)
        return BackupReport(final, report.schema_version, report.counts)
    except OSError as error:
        raise BackupError(f"The backup could not be written ({type(error).__name__}).") from None
    finally:
        unfinished.unlink(missing_ok=True)


def validate_backup(path: Path, *, migrations: Sequence[Migration] = MIGRATIONS) -> BackupReport:
    """Open a backup read-only on its own and check it completely, or raise ``BackupError``."""
    if not path.is_file():
        raise BackupError("The backup file does not exist.")
    try:
        with Database._connect(path, "ro", 5.0) as backup:
            version = backup.schema_version(migrations)
            if version == 0:
                raise BackupError("The backup is empty.")
            problems = backup.problems()
            if problems:
                raise BackupError(f"The backup is damaged: {len(problems)} problems found.")
            counts = {table: backup.query(f"SELECT count(*) FROM {table}")[0][0] for table in COUNTED}
            return BackupReport(path, version, counts)
    except (BackupError, SchemaTooNew):
        raise
    except DatabaseError as error:
        raise BackupError(f"The backup is not valid. {error}") from None


def rehearse_restore(path: Path, *, clock: Clock = utc_now) -> BackupReport:
    """
    Prove that a backup can be used, without touching the live database.

    A temporary copy next to the backup is opened, migrated and written to like the real one.
    """
    before = validate_backup(path)
    with tempfile.TemporaryDirectory(prefix="restore-test-", dir=path.absolute().parent) as folder:
        copy = Path(folder) / "copy.sqlite3"
        shutil.copyfile(path, copy)
        with Database.initialize(copy, clock=clock) as restored:
            with restored.transaction() as connection:
                connection.execute("UPDATE schema_migrations SET name = name")
            if restored.problems():
                raise BackupError("The restored copy is damaged.")
            counts = {table: restored.query(f"SELECT count(*) FROM {table}")[0][0] for table in COUNTED}
            version = restored.schema_version()
    if counts != before.counts:
        raise BackupError("The restored copy does not have the same content.")
    return BackupReport(path, version, counts)


def initialize_safely(
    path: Path, backups: Path, *, clock: Clock = utc_now, migrations: Sequence[Migration] = MIGRATIONS
) -> tuple[Database, BackupReport | None]:
    """Create the database, or back up an older one and then migrate it."""
    saved = None
    if path.is_file():
        with Database._connect(path, "rw", 5.0) as existing:
            if 0 < existing.schema_version(migrations) < migrations[-1].version:
                saved = create_backup(existing, backups, clock=clock, migrations=migrations)
    return Database.initialize(path, clock=clock, migrations=migrations), saved


def _publish(unfinished: Path, final: Path) -> None:
    """Give the file its final name, only if nobody has taken that name, not even a moment before."""
    try:
        try:
            os.link(unfinished, final)  # fails if the name is taken
        except FileExistsError:
            raise
        except OSError:  # a disk without hard links
            if os.name == "nt":
                os.rename(unfinished, final)  # on Windows this also fails if the name is taken
            else:  # here a rename replaces an existing file, so take the name first
                os.close(os.open(final, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
                try:
                    os.replace(unfinished, final)  # replaces only the empty file made above
                except OSError:
                    final.unlink(missing_ok=True)
                    raise
    except FileExistsError:
        raise BackupError("A backup with this name already exists. It was not changed.") from None
