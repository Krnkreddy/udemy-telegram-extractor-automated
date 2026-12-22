"""
tests/test_phase7_3_component2_2_3_a_test_isolation.py
======================================================
Focused verification for Phase 7.3 Component 2.2.3-A (F-223-1):
Confirms that pytest autouse fixture ``isolate_production_data`` isolates both
import-time bound constants and dynamic runtime path lookups cleanly under
``tmp_path`` without altering production path semantics.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

import config
import config.settings as cs
import udemy_link_manager.config as lmc
import udemy_scraper.cli as scraper_cli
import udemy_scraper.config as sc
import udemy_scraper.file_lock as file_lock_mod
import udemy_scraper.scanner as scraper_scanner
from udemy_common.credential_store import (
    CredentialStore,
    CredentialStoreStatus,
    default_credentials_store_path,
)
from udemy_common.paths import resolve_runtime_paths


class _InMemoryDpapiDouble:
    """Offline synthetic DPAPI backend double (no OS calls, no production secrets)."""

    _PREFIX = b"MOCKDPAPI:"

    def is_available(self) -> bool:
        return True

    def protect(self, data: bytes) -> bytes:
        return self._PREFIX + data

    def unprotect(self, data: bytes) -> bytes:
        assert data.startswith(self._PREFIX)
        return data[len(self._PREFIX) :]


def _assert_under(target: Path, parent: Path) -> None:
    resolved_target = Path(target).resolve()
    resolved_parent = Path(parent).resolve()
    assert resolved_parent in (resolved_target, *resolved_target.parents), (
        f"Expected {resolved_target} to be inside {resolved_parent}"
    )


class TestF2231BoundAndDynamicPathIsolation:
    """Verify F-223-1 fixture isolation across bound globals and dynamic helpers."""

    def test_all_bound_constants_redirected_into_tmp_path(self, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent

        # CREDENTIALS_FILE across all bound config modules
        for path_obj in (cs.CREDENTIALS_FILE, sc.CREDENTIALS_FILE, lmc.CREDENTIALS_FILE):
            _assert_under(path_obj, tmp_path)
            assert repo_root not in (path_obj.resolve(), *path_obj.resolve().parents)

        # ENV_FILE across settings, config packages, CLI, and link manager
        for path_obj in (
            cs.ENV_FILE,
            config.ENV_FILE,
            sc.ENV_FILE,
            scraper_cli.ENV_FILE,
            lmc.ENV_FILE,
        ):
            _assert_under(path_obj, tmp_path)
            assert repo_root not in (path_obj.resolve(), *path_obj.resolve().parents)

        # SESSIONS_DIR & SESSION_NAME across settings, config, CLI, scanner, link manager
        _assert_under(lmc.SESSIONS_DIR, tmp_path)
        for sess_stem in (
            cs.SESSION_NAME,
            config.SESSION_NAME,
            sc.SESSION_NAME,
            scraper_cli.SESSION_NAME,
            scraper_scanner.SESSION_NAME,
        ):
            sess_path = Path(sess_stem)
            _assert_under(sess_path, tmp_path)
            # Companion session and SQLite sidecar paths stay strictly under tmp_path
            for suffix in (".session", ".session-journal", ".session-wal", ".session-shm"):
                _assert_under(Path(f"{sess_path}{suffix}"), tmp_path)

        # LOCK_FILE & SCRAPER_LOCK_FILE across settings, config, CLI, file_lock, link manager
        for lock_obj in (
            cs.LOCK_FILE,
            config.LOCK_FILE,
            sc.LOCK_FILE,
            scraper_cli.LOCK_FILE,
            file_lock_mod.LOCK_FILE,
            lmc.SCRAPER_LOCK_FILE,
        ):
            _assert_under(lock_obj, tmp_path)

        # Patched RUNTIME_PATHS mirrors tmp_path data directories cleanly
        for rp in (cs.RUNTIME_PATHS, config.RUNTIME_PATHS, sc.RUNTIME_PATHS, lmc.RUNTIME_PATHS):
            _assert_under(rp.data_root, tmp_path)
            _assert_under(rp.credentials_file, tmp_path)
            _assert_under(rp.env_file, tmp_path)
            _assert_under(rp.sessions_dir, tmp_path)
            _assert_under(rp.session_file_stem, tmp_path)
            _assert_under(rp.scraper_lock_file, tmp_path)

    def test_dynamic_credential_and_runtime_path_resolution_isolated(self, tmp_path):
        dyn_creds = default_credentials_store_path()
        dyn_paths = resolve_runtime_paths()

        _assert_under(dyn_creds, tmp_path)
        assert dyn_creds == cs.CREDENTIALS_FILE
        _assert_under(dyn_paths.data_root, tmp_path)
        _assert_under(dyn_paths.credentials_file, tmp_path)
        _assert_under(dyn_paths.env_file, tmp_path)
        _assert_under(dyn_paths.session_file_stem, tmp_path)
        _assert_under(dyn_paths.scraper_lock_file, tmp_path)

        # Default CredentialStore() writes store and .credentials.dpapi.lock inside tmp_path only
        store = CredentialStore(backend=_InMemoryDpapiDouble())
        _assert_under(store.store_path, tmp_path)
        _assert_under(store.lock_path, tmp_path)
        assert store.lock_path.name == ".credentials.dpapi.lock"

        assert store.inspect_status().status == CredentialStoreStatus.MISSING
        store.save_credentials(9876543, "synthetic_test_hash_value_0001")
        assert store.store_path.exists()
        loaded = store.load_credentials()
        assert loaded is not None and loaded.api_id == 9876543
        assert store.delete_credentials() is True
        assert not store.store_path.exists()
        assert not store.lock_path.exists()

    def test_explicit_env_and_production_path_semantics_remain_unbroken(self, tmp_path, monkeypatch):
        repo_root = Path(__file__).resolve().parent.parent

        # Explicit environ=... still resolves production/source_dev or installed semantics cleanly
        src_paths = resolve_runtime_paths(
            environ={"LOCALAPPDATA": str(tmp_path / "LocalApp")},
            frozen=False,
            platform_name="nt",
        )
        assert src_paths.mode == "source_dev"
        assert src_paths.app_root == repo_root.resolve()
        assert src_paths.credentials_file == repo_root.resolve() / "credentials.dpapi"

        # Explicit UDEMY_DATA_DIR override takes precedence for default_credentials_store_path()
        explicit_dir = tmp_path / "ExplicitOverrideDir"
        monkeypatch.setenv("UDEMY_DATA_DIR", str(explicit_dir))
        assert default_credentials_store_path() == explicit_dir.resolve() / "credentials.dpapi"
        monkeypatch.delenv("UDEMY_DATA_DIR", raising=False)
        assert os.environ.get("UDEMY_DATA_DIR") is None

    def test_scraper_runner_lock_default_isolated_when_loaded(self, tmp_path):
        import udemy_link_manager.services.scraper_runner as sr

        _assert_under(sr.DEFAULT_SCRAPER_LOCK_FILE, tmp_path)
        assert sr.DEFAULT_SCRAPER_LOCK_FILE == lmc.SCRAPER_LOCK_FILE == scraper_cli.LOCK_FILE

    def test_child_subprocess_inheriting_env_resolves_under_tmp_path(self, tmp_path):
        import subprocess
        import sys

        repo_root = Path(__file__).resolve().parent.parent
        probe = (
            "import sys\n"
            f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
            f"sys.path.insert(0, {str(repo_root)!r})\n"
            "import config.settings as cs\n"
            "from udemy_common.credential_store import default_credentials_store_path\n"
            "print('CREDS=' + str(cs.CREDENTIALS_FILE))\n"
            "print('DEF_CREDS=' + str(default_credentials_store_path()))\n"
            "print('ENV_FILE=' + str(cs.ENV_FILE))\n"
            "print('SESSION=' + cs.SESSION_NAME)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        kv = dict(line.split("=", 1) for line in proc.stdout.strip().splitlines() if "=" in line)
        for key in ("CREDS", "DEF_CREDS", "ENV_FILE", "SESSION"):
            _assert_under(Path(kv[key]), tmp_path)
