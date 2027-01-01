"""Errors that the application explains to the user. Their texts never contain links or secrets."""


class AppError(Exception):
    """Base of all expected errors."""


class DataDirectoryError(AppError):
    """The folder for user data is missing, unsafe or not usable."""


class InvalidUrl(AppError):
    """An address was rejected. The text gives the reason, not the address."""


class InvalidValue(AppError):
    """A value is not allowed. The text names the field, not the value."""


class InvalidTransition(AppError):
    """A job cannot change from its current status to the requested one."""


class ClaimLost(AppError):
    """The worker no longer owns the job: its claim expired or ended."""


class NotFound(AppError):
    """The requested record does not exist."""


class AlreadyCollecting(AppError):
    """Another process is collecting right now."""


class CredentialsError(AppError):
    """The Telegram API ID or hash is missing or invalid."""


class SessionError(AppError):
    """Base of all errors of the saved Telegram sign-in."""


class ProtectionUnavailable(SessionError):
    """This computer cannot encrypt the sign-in, so it is never saved."""


class SessionUnreadable(SessionError):
    """The saved sign-in is damaged, or it belongs to another Windows user or computer."""


class SessionFileError(SessionError):
    """The file of the sign-in cannot be read, written or deleted."""


class DatabaseError(AppError):
    """Base of all database errors."""


class DatabaseMissing(DatabaseError):
    """There is no database yet."""


class DatabaseBusy(DatabaseError):
    """Another process kept the database locked for too long."""


class DatabaseCorrupt(DatabaseError):
    """The file is damaged or is not a SQLite database."""


class SchemaTooNew(DatabaseError):
    """A newer version of the application created the database."""


class SchemaOutdated(DatabaseError):
    """The database needs a migration first."""


class BackupError(DatabaseError):
    """A backup could not be created or is not valid."""
