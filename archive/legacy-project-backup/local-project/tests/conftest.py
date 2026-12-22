"""
tests/conftest.py — Pytest configuration and shared test fixtures
================================================================

Configures sys.path so that tests can import directly from `src/`
and provides mock factory fixtures for Telegram messages and buttons.
"""

from __future__ import annotations

import os
import sys
import tempfile
import uuid
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import pytest

# Ensure src/ and project root are at the top of sys.path
_project_root = Path(__file__).resolve().parent.parent
_src_dir = _project_root / "src"

for p in (str(_src_dir), str(_project_root)):
    if p in sys.path:
        sys.path.remove(p)
    sys.path.insert(0, p)


# ─────────────────────────────────────────────────────────────────────────────
# C2.2.3-A.1 / A.2: credential isolation, established at conftest import
# ─────────────────────────────────────────────────────────────────────────────
# pytest imports this conftest before it imports any test module under tests/,
# and many test modules import ``config.settings`` at collection time. At import,
# ``config.settings`` snapshots the original OS environment, loads the data-root
# ``.env`` and opens the data-root DPAPI store. An autouse fixture runs too late
# to stop that, so isolation is established here, at module import time:
#
#   1. TELEGRAM_API_ID / TELEGRAM_API_HASH are removed from the process
#      environment, so neither this process nor a child can observe them.
#   2. UDEMY_ENV_FILE is pointed at a unique path that is never created.
#   3. UDEMY_DATA_DIR is pointed at a unique directory that is never created, so
#      ``credentials.dpapi`` (and sessions) resolve away from the real data root
#      whether or not a real store exists (A.2, F-1).
#
# ``CredentialIsolationGuard`` then enforces the result: it blocks any access to
# a production credential file and any child process whose actual environment is
# not isolated (A.2, F-1 / F-2). ``pytest_runtest_protocol`` re-establishes the
# isolated values around every test (A.2, F-3).
#
# Production precedence (OS env > DPAPI > .env) is untouched; tests that need
# credentials supply clearly synthetic values explicitly. Original values are
# restored at ``pytest_unconfigure``. Values are never printed or logged.

TELEGRAM_CREDENTIAL_ENV_VARS: tuple[str, ...] = ("TELEGRAM_API_ID", "TELEGRAM_API_HASH")
TEST_ENV_FILE_HOOK_VAR: str = "UDEMY_ENV_FILE"  # == udemy_common.paths.ENV_FILE_ENV_VAR
TEST_DATA_DIR_HOOK_VAR: str = "UDEMY_DATA_DIR"  # == udemy_common.paths.DATA_DIR_ENV_VAR
_ISOLATED_ENV_VARS: tuple[str, ...] = TELEGRAM_CREDENTIAL_ENV_VARS + (
    TEST_ENV_FILE_HOOK_VAR,
    TEST_DATA_DIR_HOOK_VAR,
)

_RUN_TOKEN: str = uuid.uuid4().hex
TEST_ABSENT_ENV_FILE: Path = (
    Path(tempfile.gettempdir()) / f"udemy_test_absent_env_{_RUN_TOKEN}.env"
)
TEST_ISOLATED_DATA_ROOT: Path = (
    Path(tempfile.gettempdir()) / f"udemy_test_isolated_data_root_{_RUN_TOKEN}"
)

# The only credential values a test may hand to a child process. All are
# synthetic; add a value here only if it is obviously not a real credential.
APPROVED_SYNTHETIC_CHILD_CREDENTIALS: frozenset[str] = frozenset(
    {
        "12345678",
        "valid_test_hash_value",
        "not_a_number",
        "424200002",
        "c2231a1synthetic00000osenvhash00",
    }
)


def _set_isolated_values(environ, absent_env_file: Path, isolated_data_root: Path) -> None:
    for key in TELEGRAM_CREDENTIAL_ENV_VARS:
        environ.pop(key, None)
    environ[TEST_ENV_FILE_HOOK_VAR] = str(absent_env_file)
    environ[TEST_DATA_DIR_HOOK_VAR] = str(isolated_data_root)


def isolate_test_credential_environment(
    environ, absent_env_file: Path, isolated_data_root: Path = TEST_ISOLATED_DATA_ROOT
) -> dict:
    """
    Remove Telegram credential variables from ``environ`` and point the env-file
    and data-directory hooks at isolated locations. Returns a snapshot for
    :func:`restore_test_credential_environment`. Never emits values.
    """
    saved = {key: environ[key] for key in _ISOLATED_ENV_VARS if key in environ}
    _set_isolated_values(environ, absent_env_file, isolated_data_root)
    return saved


def restore_test_credential_environment(environ, saved: dict) -> None:
    """Restore exactly the keys captured by :func:`isolate_test_credential_environment`."""
    for key in _ISOLATED_ENV_VARS:
        if key in saved:
            environ[key] = saved[key]
        else:
            environ.pop(key, None)


class CredentialIsolationViolation(RuntimeError):
    """A test tried to reach production credentials. Never carries a credential value."""


def _normalized(path) -> str:
    return os.path.normcase(os.path.realpath(os.fsdecode(path)))


class CredentialIsolationGuard:
    """
    Audit-hook check that stops an operation *before* it happens when it would

    * open, replace, copy or delete a production ``credentials.dpapi`` or
      ``.env`` from this process, or
    * start a child process whose actual environment could reach them.

    ``violations`` keeps a record, so a test that swallows the exception still
    fails. Messages name files' roles and variables only, never values.
    """

    # File audit events -> number of leading path arguments.
    _FILE_EVENTS = {
        "open": 1,
        "os.remove": 1,
        "os.truncate": 1,
        "os.rename": 2,
        "os.link": 2,
        "os.symlink": 2,
        "shutil.copyfile": 2,
    }
    # Of those, events whose paths are followed by one directory descriptor each
    # (-1: none). A path relative to a descriptor says nothing about the CWD.
    _DIR_FD_EVENTS = frozenset({"os.remove", "os.rename", "os.link"})
    # Audit events that start a process -> position of the environment argument
    # (None: the event has no such argument and the child inherits os.environ).
    _PROCESS_EVENTS = {
        "subprocess.Popen": 3,
        "os.posix_spawn": 2,
        "os.exec": 2,
        "os.spawn": 3,
        "os.system": None,
        "os.startfile": None,
    }
    # Python's own ctypes.util runs this Linux system tool with a bare
    # environment while Telethon is imported. It cannot run the application.
    _SYSTEM_TOOLS = frozenset({"/sbin/ldconfig"})

    def __init__(self, production_roots, production_env_files) -> None:
        self._roots = frozenset(_normalized(root) for root in production_roots)
        self._env_files = frozenset(_normalized(path) for path in production_env_files)
        stores = {
            _normalized(os.path.join(root, name))
            for root in self._roots
            for name in ("credentials.dpapi", ".credentials.dpapi.lock")
        }
        self._files = self._env_files | stores
        self._names = frozenset(os.path.basename(path) for path in self._files)
        self.violations: list[str] = []
        self.active = True

    def is_protected(self, path) -> bool:
        if not isinstance(path, (str, bytes, os.PathLike)):
            return False
        # Cheap name test first: this runs for every file opened by the suite.
        if os.path.normcase(os.path.basename(os.fsdecode(path))) not in self._names:
            return False
        return _normalized(path) in self._files

    def child_environment_problems(self, environ) -> list[str]:
        """Return why a child given ``environ`` could reach production credentials."""
        # Windows variable names are case-insensitive; compare them upper-cased.
        env = {os.fsdecode(key).upper(): os.fsdecode(value) for key, value in environ.items()}
        problems = [
            f"{key} is not an approved synthetic value"
            for key in TELEGRAM_CREDENTIAL_ENV_VARS
            if env.get(key, "").strip() and env[key] not in APPROVED_SYNTHETIC_CHILD_CREDENTIALS
        ]

        data_dir = env.get(TEST_DATA_DIR_HOOK_VAR, "").strip()
        if not data_dir:
            problems.append(f"{TEST_DATA_DIR_HOOK_VAR} is missing, so the real data root would be used")
        elif not os.path.isabs(data_dir):
            problems.append(f"{TEST_DATA_DIR_HOOK_VAR} is relative, so it resolves inside the application root")
        elif _normalized(data_dir) in self._roots:
            problems.append(f"{TEST_DATA_DIR_HOOK_VAR} selects a production data root")

        env_file = env.get(TEST_ENV_FILE_HOOK_VAR, "").strip()
        if env_file and _normalized(os.path.join(data_dir, env_file)) in self._env_files:
            problems.append(f"{TEST_ENV_FILE_HOOK_VAR} selects a production env file")
        return problems

    def audit(self, event: str, args: tuple) -> None:
        if not self.active:
            return
        if event in self._FILE_EVENTS:
            count = self._FILE_EVENTS[event]
            paths = args[:count]
            if event in self._DIR_FD_EVENTS:
                paths = [path for path, dir_fd in zip(paths, args[count:]) if dir_fd == -1]
            if any(self.is_protected(path) for path in paths):
                self._block(f"{event}: access to a production credential file")
        elif event in self._PROCESS_EVENTS and args[0] not in self._SYSTEM_TOOLS:
            position = self._PROCESS_EVENTS[event]
            env = args[position] if position is not None else None
            problems = self.child_environment_problems(os.environ if env is None else env)
            if problems:
                self._block(f"{event}: child environment is not isolated: {'; '.join(problems)}")

    def _block(self, reason: str) -> None:
        self.violations.append(reason)
        raise CredentialIsolationViolation(reason)


def _resolve_production_paths(original_environ: dict) -> list:
    """Every runtime layout the un-isolated application could resolve to."""
    from udemy_common.paths import PathConfigurationError, resolve_runtime_paths

    without_hooks = {
        key: value
        for key, value in original_environ.items()
        if key not in (TEST_DATA_DIR_HOOK_VAR, TEST_ENV_FILE_HOOK_VAR)
    }
    layouts = []
    for environ in (original_environ, without_hooks, {}):
        try:
            layouts.append(resolve_runtime_paths(environ=environ))
        except PathConfigurationError:
            continue  # the application itself would refuse this configuration
    return layouts


# Evidence for regression tests: was application configuration already imported
# when isolation was established? (Expected: False.)
CONFIG_SETTINGS_PREIMPORTED_AT_BOOTSTRAP: bool = "config.settings" in sys.modules

# Path resolution only: no credential file is opened here.
_PRODUCTION_LAYOUTS: list = _resolve_production_paths(dict(os.environ))

_SAVED_CREDENTIAL_ENVIRONMENT: dict = isolate_test_credential_environment(
    os.environ, TEST_ABSENT_ENV_FILE
)

CREDENTIAL_ISOLATION_GUARD = CredentialIsolationGuard(
    production_roots=[_project_root]
    + [
        root
        for layout in _PRODUCTION_LAYOUTS
        for root in (layout.data_root, layout.app_root, layout.user_data_root)
    ],
    production_env_files=[_project_root / ".env"]
    + [
        env_file
        for layout in _PRODUCTION_LAYOUTS
        for env_file in (
            layout.env_file,
            layout.data_root / ".env",
            layout.app_root / ".env",
            layout.user_data_root / ".env",
        )
    ],
)
# Audit hooks cannot be removed; the guard is switched off in pytest_unconfigure.
sys.addaudithook(CREDENTIAL_ISOLATION_GUARD.audit)


def pytest_configure(config):
    """Finish isolation before any test module is imported."""
    if not CREDENTIAL_ISOLATION_GUARD.active:
        # A second pytest session in one process reuses this module.
        isolate_test_credential_environment(os.environ, TEST_ABSENT_ENV_FILE)
        CREDENTIAL_ISOLATION_GUARD.active = True

    # Baseline tests hash the production link files and database through these
    # constants. They hold no credentials, so they keep their production values
    # although the data root used for credential lookup is now isolated.
    import udemy_link_manager.config as link_manager_config

    production = _PRODUCTION_LAYOUTS[0]
    link_manager_config.PERMANENT_ARCHIVE_FILE = production.permanent_archive_file
    link_manager_config.LATEST_RUN_FILE = production.latest_run_file
    link_manager_config.TRACKING_DB_FILE = production.tracking_db_file


def pytest_unconfigure(config):
    """Restore the developer's original process environment after the session."""
    CREDENTIAL_ISOLATION_GUARD.active = False
    restore_test_credential_environment(os.environ, _SAVED_CREDENTIAL_ENVIRONMENT)


def pytest_collection_finish(session):
    """Refuse to run tests if collecting them reached for production credentials."""
    if CREDENTIAL_ISOLATION_GUARD.violations:
        raise pytest.UsageError(
            "credential isolation violated during collection: "
            + "; ".join(CREDENTIAL_ISOLATION_GUARD.violations)
        )


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    """
    Start and leave every test with the session's isolated values.

    This wraps setup, call and teardown, so it runs after *all* fixture
    finalizers. A fixture cannot guarantee that: ``monkeypatch`` may be undone
    later and put back a value the test had written directly to ``os.environ``.
    """
    _set_isolated_values(os.environ, TEST_ABSENT_ENV_FILE, TEST_ISOLATED_DATA_ROOT)
    try:
        return (yield)
    finally:
        _set_isolated_values(os.environ, TEST_ABSENT_ENV_FILE, TEST_ISOLATED_DATA_ROOT)


@pytest.fixture(autouse=True)
def fail_on_credential_isolation_violation():
    """Fail a test that triggered the guard, even if it swallowed the exception."""
    already_recorded = len(CREDENTIAL_ISOLATION_GUARD.violations)
    yield
    new = CREDENTIAL_ISOLATION_GUARD.violations[already_recorded:]
    if new:
        pytest.fail("credential isolation violated: " + "; ".join(new), pytrace=False)


@pytest.fixture(autouse=True)
def isolate_production_data(tmp_path, monkeypatch):
    """
    Ensure no test ever writes to production data, logs, locks, credentials,
    environment files, sessions, or backups.

    Isolates both import-time bound module constants across ``config``,
    ``udemy_scraper``, and ``udemy_link_manager`` and dynamic default calls to
    ``default_credentials_store_path()`` and ``resolve_runtime_paths()``.
    """
    import udemy_common.paths as _paths_mod

    isolated_data_root = tmp_path / "isolated_data_root"
    isolated_urls = tmp_path / "isolated_udemy_links.txt"
    isolated_latest = tmp_path / "isolated_latest_run_links.txt"
    isolated_seen = tmp_path / "isolated_seen_messages.json"
    isolated_log = tmp_path / "isolated_logs" / "extractor.log"
    isolated_lm_log = tmp_path / "isolated_logs" / "link_manager.log"
    isolated_lock = tmp_path / "isolated.extractor.lock"
    isolated_sessions_dir = tmp_path / "isolated_sessions"
    isolated_session_stem = isolated_sessions_dir / "udemy_session"
    isolated_session = str(isolated_session_stem)
    isolated_scraper_backups = tmp_path / "isolated_scraper_backups"
    isolated_db_backups = tmp_path / "isolated_db_backups"
    isolated_credentials = isolated_data_root / "credentials.dpapi"
    isolated_env_file = isolated_data_root / ".env"

    # Isolate dynamic runtime path resolution (resolve_runtime_paths(),
    # default_credentials_store_path(), CredentialStore(), and inherited child
    # subprocesses) using the production UDEMY_DATA_DIR / UDEMY_ENV_FILE hooks
    # rather than altering production path-resolution semantics.
    monkeypatch.setenv(_paths_mod.DATA_DIR_ENV_VAR, str(isolated_data_root))
    monkeypatch.setenv(_paths_mod.ENV_FILE_ENV_VAR, str(isolated_env_file))

    # Scraper storage, checkpoints, backups, logs, locks, and sessions
    monkeypatch.setattr("udemy_scraper.storage.OUTPUT_FILE", isolated_urls)
    monkeypatch.setattr("udemy_scraper.storage.LATEST_RUN_OUTPUT_FILE", isolated_latest)
    monkeypatch.setattr("udemy_scraper.checkpoint_manager.SEEN_FILE", isolated_seen)
    monkeypatch.setattr("udemy_scraper.backup_manager.OUTPUT_FILE", isolated_urls)
    monkeypatch.setattr("udemy_scraper.backup_manager.SEEN_FILE", isolated_seen)
    monkeypatch.setattr("udemy_scraper.backup_manager.SCRAPER_BACKUPS_DIR", isolated_scraper_backups)
    monkeypatch.setattr("udemy_scraper.file_lock.LOCK_FILE", isolated_lock)
    monkeypatch.setattr("udemy_scraper.logger.LOG_FILE", isolated_log)

    # Bound scraper CLI & scanner constants
    monkeypatch.setattr("udemy_scraper.cli.ENV_FILE", isolated_env_file)
    monkeypatch.setattr("udemy_scraper.cli.LOCK_FILE", isolated_lock)
    monkeypatch.setattr("udemy_scraper.cli.SESSION_NAME", isolated_session)
    monkeypatch.setattr("udemy_scraper.scanner.SESSION_NAME", isolated_session)
    monkeypatch.setattr("udemy_scraper.scanner.LATEST_RUN_OUTPUT_FILE", isolated_latest)

    # Bound settings & config re-export constants
    monkeypatch.setattr("config.settings.OUTPUT_FILE", isolated_urls)
    monkeypatch.setattr("config.settings.LATEST_RUN_OUTPUT_FILE", isolated_latest)
    monkeypatch.setattr("config.settings.SEEN_FILE", isolated_seen)
    monkeypatch.setattr("config.settings.LOG_FILE", isolated_log)
    monkeypatch.setattr("config.settings.LOCK_FILE", isolated_lock)
    monkeypatch.setattr("config.settings.SCRAPER_BACKUPS_DIR", isolated_scraper_backups)
    monkeypatch.setattr("config.settings.SESSION_NAME", isolated_session)
    monkeypatch.setattr("config.settings.CREDENTIALS_FILE", isolated_credentials)
    monkeypatch.setattr("config.settings.ENV_FILE", isolated_env_file)

    monkeypatch.setattr("config.OUTPUT_FILE", isolated_urls)
    monkeypatch.setattr("config.LATEST_RUN_OUTPUT_FILE", isolated_latest)
    monkeypatch.setattr("config.SEEN_FILE", isolated_seen)
    monkeypatch.setattr("config.LOG_FILE", isolated_log)
    monkeypatch.setattr("config.LOCK_FILE", isolated_lock)
    monkeypatch.setattr("config.SCRAPER_BACKUPS_DIR", isolated_scraper_backups)
    monkeypatch.setattr("config.SESSION_NAME", isolated_session)
    monkeypatch.setattr("config.ENV_FILE", isolated_env_file)

    monkeypatch.setattr("udemy_scraper.config.OUTPUT_FILE", isolated_urls)
    monkeypatch.setattr("udemy_scraper.config.LATEST_RUN_OUTPUT_FILE", isolated_latest)
    monkeypatch.setattr("udemy_scraper.config.SEEN_FILE", isolated_seen)
    monkeypatch.setattr("udemy_scraper.config.LOG_FILE", isolated_log)
    monkeypatch.setattr("udemy_scraper.config.LOCK_FILE", isolated_lock)
    monkeypatch.setattr("udemy_scraper.config.SCRAPER_BACKUPS_DIR", isolated_scraper_backups)
    monkeypatch.setattr("udemy_scraper.config.SESSION_NAME", isolated_session)
    monkeypatch.setattr("udemy_scraper.config.CREDENTIALS_FILE", isolated_credentials)
    monkeypatch.setattr("udemy_scraper.config.ENV_FILE", isolated_env_file)

    # Link Manager config & DB backups (preserve TRACKING_DB_FILE for baseline hash checks;
    # see pytest_configure)
    monkeypatch.setattr("udemy_link_manager.config.BACKUPS_DIR", isolated_db_backups)
    monkeypatch.setattr("udemy_link_manager.config.SCRAPER_BACKUPS_DIR", isolated_scraper_backups)
    monkeypatch.setattr("udemy_link_manager.config.LINK_MANAGER_LOG_FILE", isolated_lm_log)
    monkeypatch.setattr("udemy_link_manager.config.CREDENTIALS_FILE", isolated_credentials)
    monkeypatch.setattr("udemy_link_manager.config.ENV_FILE", isolated_env_file)
    monkeypatch.setattr("udemy_link_manager.config.SESSIONS_DIR", isolated_sessions_dir)
    monkeypatch.setattr("udemy_link_manager.config.SCRAPER_LOCK_FILE", isolated_lock)
    monkeypatch.setattr("udemy_link_manager.database.tracking_db.BACKUPS_DIR", isolated_db_backups)

    import config as _cfg_root_mod
    import config.settings as _cs_mod
    import udemy_link_manager.config as _lmc_mod
    import udemy_scraper.config as _sc_mod

    for _cfg_mod in (_cs_mod, _cfg_root_mod, _sc_mod, _lmc_mod):
        _orig_rp = getattr(_cfg_mod, "RUNTIME_PATHS", None)
        if _orig_rp is not None:
            _patched_rp = replace(
                _orig_rp,
                data_root=isolated_data_root,
                env_file=isolated_env_file,
                data_dir=isolated_data_root / "data",
                urls_dir=isolated_data_root / "data" / "urls",
                checkpoints_dir=isolated_data_root / "data" / "checkpoints",
                state_dir=isolated_data_root / "data" / "state",
                sessions_dir=isolated_sessions_dir,
                logs_dir=tmp_path / "isolated_logs",
                session_file_stem=isolated_session_stem,
                log_file=isolated_log,
                link_manager_log_file=isolated_lm_log,
                scraper_lock_file=isolated_lock,
                scraper_backups_dir=isolated_scraper_backups,
                db_backups_dir=isolated_db_backups,
                seen_file=isolated_seen,
                permanent_archive_file=isolated_urls,
                latest_run_file=isolated_latest,
                credentials_file=isolated_credentials,
            )
            monkeypatch.setattr(_cfg_mod, "RUNTIME_PATHS", _patched_rp)

    # Refresh ScraperRunner lock default only if already imported, avoiding unnecessary Qt import
    if "udemy_link_manager.services.scraper_runner" in sys.modules:
        monkeypatch.setattr(
            "udemy_link_manager.services.scraper_runner.DEFAULT_SCRAPER_LOCK_FILE",
            isolated_lock,
        )

    try:
        yield
    finally:
        try:
            from udemy_scraper.logger import reset_logging

            reset_logging()
        except Exception:
            pass
        try:
            from udemy_common.logging_utils import reset_managed_logger

            reset_managed_logger("udemy_link_manager")
        except Exception:
            pass


@pytest.fixture
def make_msg():
    """Factory fixture to create mock Telegram messages."""
    def _factory(
        msg_id: int = 1,
        text: str = "",
        buttons: list | None = None,
        entities: list | None = None,
    ):
        markup = None
        if buttons:
            markup = SimpleNamespace(rows=[SimpleNamespace(buttons=buttons)])
        return SimpleNamespace(
            id=msg_id,
            reply_markup=markup,
            message=text,
            entities=entities or [],
        )
    return _factory


@pytest.fixture
def make_button():
    """Factory fixture to create mock inline buttons."""
    def _factory(text: str, url: str | None = None, *, use_type: bool = True):
        if use_type:
            btn_type = SimpleNamespace(url=url) if url else None
            return SimpleNamespace(text=text, type=btn_type)
        else:
            return SimpleNamespace(text=text, url=url, type=None)
    return _factory


@pytest.fixture(scope="session")
def verified_historical_data() -> dict:
    """Provides the exact verified baseline legacy checkpoint dictionary (test-only fixture)."""
    import json
    fixture_file = Path(__file__).parent / "fixtures" / "verified_historical_ids.json"
    return json.loads(fixture_file.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def verified_historical_ids(verified_historical_data) -> set[int]:
    """Provides the exact verified set of 10,000 baseline historical message IDs."""
    return {int(x) for x in verified_historical_data["seen_ids"]}
