"""
udemy_link_manager/database/__init__.py
=======================================
Database package for persistent tracking, migrations, and instance locks.
"""

from udemy_link_manager.database.tracking_db import (
    CURRENT_SCHEMA_VERSION,
    DatabaseBackupError,
    DatabaseIntegrityError,
    DatabaseMigrationError,
    DatabaseSchemaDowngradeError,
    InstanceLock,
    SingleInstanceError,
    TrackingDatabase,
    get_date_range_bounds,
    is_pid_alive,
)

__all__ = [
    "CURRENT_SCHEMA_VERSION",
    "DatabaseBackupError",
    "DatabaseIntegrityError",
    "DatabaseMigrationError",
    "DatabaseSchemaDowngradeError",
    "InstanceLock",
    "SingleInstanceError",
    "TrackingDatabase",
    "get_date_range_bounds",
    "is_pid_alive",
]
