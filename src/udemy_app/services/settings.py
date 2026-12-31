"""
Settings kept in the database. Only the names below exist, so a secret cannot be stored here.

``collection`` keeps the time of an unfinished first collection in the same table.
"""

import json

from udemy_app.clock import Clock, to_text, utc_now
from udemy_app.errors import InvalidValue
from udemy_app.storage.database import Database

DEFAULTS: dict[str, int | list[int]] = {
    "max_attempts": 3,
    "claim_seconds": 300,
    "retry_delays_seconds": [60, 600, 3600],
}


def get_setting(database: Database, key: str) -> int | list[int]:
    _check_key(key)
    rows = database.query("SELECT value FROM settings WHERE key = ?", (key,))
    return json.loads(rows[0][0]) if rows else DEFAULTS[key]


def set_setting(database: Database, key: str, value: int | list[int], *, clock: Clock = utc_now) -> None:
    _check_key(key)
    if isinstance(DEFAULTS[key], list):
        valid = isinstance(value, list) and 0 < len(value) <= 20 and all(map(_positive, value))
    else:
        valid = _positive(value)
    if not valid:
        raise InvalidValue(f"The value for the setting {key} is not allowed.")
    with database.transaction() as connection:
        connection.execute(
            "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
            (key, json.dumps(value), to_text(clock())),
        )


def _check_key(key: str) -> None:
    if key not in DEFAULTS:
        raise InvalidValue("There is no setting with this name.")


def _positive(value: object) -> bool:
    return type(value) is int and 0 < value <= 7 * 24 * 3600
