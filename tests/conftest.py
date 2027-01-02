"""The guard against network access, for all tests and for the processes that they start."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "guard"))

from network_guard import FOLDER, GUARD, os_isolation  # noqa: E402

GUARD.install()
os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, (FOLDER, os.environ.get("PYTHONPATH"))))


def pytest_sessionstart():
    """Without a working guard no test runs at all."""
    problem = GUARD.verify()
    if problem:
        pytest.exit(f"The tests were not run, because the network guard does not work: {problem}", returncode=3)


def pytest_report_header():
    return f"network: refused inside the tests; by the system: {os_isolation() or 'not isolated'}"


@pytest.fixture(autouse=True)
def network_guard():
    """Fails the test also if the application caught the error of the guard and went on."""
    GUARD.blocked.clear()
    yield GUARD
    assert GUARD.blocked == [], "a test tried to use the network"
