"""One SQLite connection with explicit transactions, version checks and migrations."""

import sqlite3
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from udemy_app.clock import Clock, to_text, utc_now
from udemy_app.errors import (
    DatabaseBusy, DatabaseCorrupt, DatabaseError, DatabaseMissing, SchemaOutdated, SchemaTooNew,
)
from udemy_app.storage.migrations import APPLICATION_ID, MIGRATIONS, Migration

BUSY_SECONDS = 5.0


@contextmanager
def explained_errors() -> Iterator[None]:
    """Turn SQLite errors into errors for the user. SQLite texts can quote data, so only the code is kept."""
    try:
        yield
    except sqlite3.Error as error:
        code = getattr(error, "sqlite_errorcode", 0) & 0xFF
        if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise DatabaseBusy("Another process is using the database. Try again in a moment.") from None
        if code in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
            raise DatabaseCorrupt(
                "The database is damaged or is not a SQLite file. It was not changed. Check your backups."
            ) from None
        name = getattr(error, "sqlite_errorname", type(error).__name__)
        raise DatabaseError(f"The database reported an error ({name}).") from None


class Database:
    """
    An open database with the current schema. Use one object per thread and process.

    ``open`` never changes the schema. ``initialize`` creates or migrates it.
    """

    def __init__(self, connection: sqlite3.Connection, path: Path) -> None:
        self.connection = connection
        self.path = path

    @classmethod
    def open(cls, path: Path, *, busy_seconds: float = BUSY_SECONDS) -> "Database":
        database = cls._connect(path, "rw", busy_seconds)
        try:
            version = database.schema_version()
            if version < MIGRATIONS[-1].version:
                raise SchemaOutdated("The database is empty or older than this application. Run the init command.")
            return database
        except BaseException:
            database.close()
            raise

    @classmethod
    def initialize(
        cls,
        path: Path,
        *,
        clock: Clock = utc_now,
        migrations: Sequence[Migration] = MIGRATIONS,
        busy_seconds: float = BUSY_SECONDS,
    ) -> "Database":
        """Create or migrate the database. Back up an existing one first: see ``backup.initialize_safely``."""
        database = cls._connect(path, "rwc", busy_seconds)
        try:
            database.schema_version(migrations)  # refuses a newer or foreign file before any change
            database._use_wal(busy_seconds)
            for migration in migrations:
                database._apply(migration, clock, migrations)
            return database
        except BaseException:
            database.close()
            raise

    @classmethod
    def _connect(cls, path: Path, mode: str, busy_seconds: float) -> "Database":
        if mode != "rwc" and not path.is_file():
            raise DatabaseMissing("There is no database yet. Run the init command.")
        with explained_errors():
            connection = sqlite3.connect(
                f"{path.absolute().as_uri()}?mode={mode}", uri=True, isolation_level=None, timeout=busy_seconds
            )
        database = cls(connection, path)
        try:
            with explained_errors():
                connection.row_factory = sqlite3.Row
                connection.execute("PRAGMA foreign_keys = ON")
                connection.execute("PRAGMA synchronous = FULL")
                connection.execute("SELECT count(*) FROM sqlite_schema").fetchone()  # reads the file header
            return database
        except BaseException:
            database.close()
            raise

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *_error: object) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """
        Everything inside is saved together or not at all.

        ``BEGIN IMMEDIATE`` takes the write lock at the start, so what is read inside cannot
        be changed by another process before it is written.
        """
        if self.connection.in_transaction:
            raise RuntimeError("transactions cannot be nested")
        with explained_errors():
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
                self.connection.execute("COMMIT")
            except BaseException:
                if self.connection.in_transaction:
                    self.connection.execute("ROLLBACK")
                raise

    def query(self, sql: str, values: Sequence[object] = ()) -> list[sqlite3.Row]:
        with explained_errors():
            return self.connection.execute(sql, values).fetchall()

    def schema_version(self, migrations: Sequence[Migration] = MIGRATIONS) -> int:
        """The version of the file, 0 if it is empty. Refuses foreign, changed and newer databases."""
        if self.connection.in_transaction:
            return self._check_schema(migrations)
        # Read everything at one moment: another process may be migrating the file right now.
        with explained_errors():
            self.connection.execute("BEGIN")
            try:
                return self._check_schema(migrations)
            finally:
                if self.connection.in_transaction:
                    self.connection.execute("ROLLBACK")

    def _check_schema(self, migrations: Sequence[Migration]) -> int:
        version = self.query("PRAGMA user_version")[0][0]
        application = self.query("PRAGMA application_id")[0][0]
        tables = self.query("SELECT count(*) FROM sqlite_schema")[0][0]
        if version == 0 and application == 0 and tables == 0:
            return 0
        if application != APPLICATION_ID:
            raise DatabaseError("The file belongs to another application. It was not changed.")
        if version > migrations[-1].version:
            raise SchemaTooNew(
                f"The database has schema version {version}, but this application supports only "
                f"{migrations[-1].version}. Update the application. The database was not changed."
            )
        stored = [tuple(row) for row in self.query("SELECT version, checksum FROM schema_migrations ORDER BY version")]
        if stored != [(m.version, m.checksum) for m in migrations if m.version <= version]:
            raise DatabaseError("The migration history of the database does not match this application.")
        return version

    def problems(self) -> list[str]:
        """Everything the integrity checks find. Empty means the database is sound."""
        found = [row[0] for row in self.query("PRAGMA integrity_check") if row[0] != "ok"]
        found += [f"broken reference in table {row[0]}" for row in self.query("PRAGMA foreign_key_check")]
        unproven = self.query(
            "SELECT count(*) FROM jobs WHERE status = 'completed'"
            " AND NOT EXISTS (SELECT 1 FROM job_results WHERE job_id = jobs.id)"
        )[0][0]
        if unproven:
            found.append(f"{unproven} completed jobs have no saved result")
        return found

    def _use_wal(self, busy_seconds: float) -> None:
        """Switch to the write mode in which reading and writing do not block each other."""
        deadline = time.monotonic() + busy_seconds
        while True:
            try:
                with explained_errors():
                    mode = self.connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
                break
            except DatabaseBusy:  # SQLite does not wait by itself when two processes switch at once
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.02)
        if mode != "wal":
            raise DatabaseError("The disk does not support the safe SQLite write mode (WAL).")

    def _apply(self, migration: Migration, clock: Clock, migrations: Sequence[Migration]) -> None:
        with self.transaction() as connection:
            if self.schema_version(migrations) >= migration.version:  # checked again under the write lock
                return
            for statement in migration.statements:
                connection.execute(statement)
            connection.execute(
                "INSERT INTO schema_migrations (version, name, checksum, applied_at) VALUES (?, ?, ?, ?)",
                (migration.version, migration.name, migration.checksum, to_text(clock())),
            )
            connection.execute(f"PRAGMA user_version = {int(migration.version)}")
