"""Python loads this file in every process that the tests start, because conftest.py puts the folder on the path."""

from network_guard import GUARD

GUARD.install(child=True)
