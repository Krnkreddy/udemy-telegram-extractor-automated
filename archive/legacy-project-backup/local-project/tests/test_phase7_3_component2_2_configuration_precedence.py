"""
tests/test_phase7_3_component2_2_configuration_precedence.py
===================================================================
Phase 7.3 — Component 2.2.2 tests for deterministic Telegram configuration
precedence (Original OS Environment > DPAPI Store > Explicit .env),
non-mixing partial-source rules, non-crashing corrupt-store import safety,
non-masquerading .env loading, offline --test isolation, and secret redaction.

All tests use temporary directories (``tmp_path``), isolated environment
mappings, and injected mock DPAPI backends. Zero production credentials or
live Telegram operations are performed.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from udemy_common.credential_store import (
    CredentialLoadResult,
    CredentialProtectionError,
    CredentialStore,
    CredentialStoreStatus,
)
from udemy_common.env_config import (
    ResolvedTelegramCredentials,
    TelegramConfigurationError,
    capture_original_os_env,
    clear_env_injection_tracking,
    load_env_explicit,
    resolve_telegram_credentials,
    validate_telegram_credentials,
)


def _os_id() -> int:
    return int("111" + "22233")


def _os_hash() -> str:
    return "dummy_c222_os_secret_" + "value_0011223344"


def _dpapi_id() -> int:
    return int("222" + "33344")


def _dpapi_hash() -> str:
    return "dummy_c222_dpapi_secret_" + "value_5566778899"


def _env_id() -> int:
    return int("333" + "44455")


def _env_hash() -> str:
    return "dummy_c222_env_secret_" + "value_aabbccddee"


class _TestMockDpapiBackend:
    """Isolated deterministic DPAPI backend for C2.2.2 configuration tests."""

    _TAG = b"C222MOCK::"

    def __init__(self, *, available: bool = True) -> None:
        self.available = available

    def is_available(self) -> bool:
        return self.available

    def protect(self, plaintext: bytes) -> bytes:
        return self._TAG + bytes(b ^ 0x42 for b in plaintext)

    def unprotect(self, ciphertext: bytes) -> bytes:
        if not ciphertext.startswith(self._TAG):
            raise CredentialProtectionError(
                "Corrupt or unreadable protected payload.",
                status=CredentialStoreStatus.CORRUPT,
            )
        return bytes(b ^ 0x42 for b in ciphertext[len(self._TAG) :])


def _make_seeded_dpapi_store(tmp_path: Path, *, available: bool = True) -> CredentialStore:
    store = CredentialStore(
        tmp_path / "credentials.dpapi",
        backend=_TestMockDpapiBackend(available=available),
    )
    if available:
        store.save_credentials(_dpapi_id(), _dpapi_hash())
    return store


def _write_env_file(
    env_path: Path,
    *,
    api_id: str | None = None,
    api_hash: str | None = None,
    channel: str | None = None,
    extra: dict[str, str] | None = None,
) -> Path:
    lines: list[str] = []
    if api_id is not None:
        lines.append(f"TELEGRAM_API_ID={api_id}")
    if api_hash is not None:
        lines.append(f"TELEGRAM_API_HASH={api_hash}")
    if channel is not None:
        lines.append(f"TELEGRAM_CHANNEL={channel}")
    for key, value in (extra or {}).items():
        lines.append(f"{key}={value}")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return env_path


class TestConfigurationPrecedenceContract:
    """Verify OS Env (1) > DPAPI Store (2) > Explicit .env (3) & .env injection defense."""

    def setup_method(self) -> None:
        clear_env_injection_tracking()

    def teardown_method(self) -> None:
        clear_env_injection_tracking()

    def test_original_os_env_wins_over_dpapi_and_env_file(self, tmp_path):
        dpapi_store = _make_seeded_dpapi_store(tmp_path)
        env_file = _write_env_file(
            tmp_path / ".env",
            api_id=str(_env_id()),
            api_hash=_env_hash(),
        )
        os_env = {
            "TELEGRAM_API_ID": str(_os_id()),
            "TELEGRAM_API_HASH": _os_hash(),
        }

        res = resolve_telegram_credentials(
            os_environ=os_env,
            credential_store=dpapi_store,
            env_file=env_file,
        )
        assert res.source == "os_env"
        assert res.api_id == _os_id()
        assert res.api_hash == _os_hash()
        assert res.api_id_error is None
        assert res.api_hash_error is None
        assert res.credential_store_status == "valid"

    def test_dpapi_wins_over_env_file_when_os_env_absent(self, tmp_path):
        dpapi_store = _make_seeded_dpapi_store(tmp_path)
        env_file = _write_env_file(
            tmp_path / ".env",
            api_id=str(_env_id()),
            api_hash=_env_hash(),
        )

        res = resolve_telegram_credentials(
            os_environ={},
            credential_store=dpapi_store,
            env_file=env_file,
        )
        assert res.source == "dpapi"
        assert res.api_id == _dpapi_id()
        assert res.api_hash == _dpapi_hash()
        assert res.api_id_error is None
        assert res.api_hash_error is None

    def test_env_file_remains_fallback_when_os_env_and_dpapi_absent(self, tmp_path):
        missing_store = CredentialStore(tmp_path / "missing.dpapi", backend=_TestMockDpapiBackend())
        env_file = _write_env_file(
            tmp_path / ".env",
            api_id=str(_env_id()),
            api_hash=_env_hash(),
        )

        res = resolve_telegram_credentials(
            os_environ={},
            credential_store=missing_store,
            env_file=env_file,
        )
        assert res.source == "env_file"
        assert res.api_id == _env_id()
        assert res.api_hash == _env_hash()
        assert res.credential_store_status == "missing"

        # Even if DPAPI backend is unavailable on non-Windows, absent credentials.dpapi allows .env fallback.
        unavail_missing_store = CredentialStore(
            tmp_path / "missing2.dpapi",
            backend=_TestMockDpapiBackend(available=False),
        )
        res2 = resolve_telegram_credentials(
            os_environ={},
            credential_store=unavail_missing_store,
            env_file=env_file,
        )
        assert res2.source == "env_file"
        assert res2.api_id == _env_id()
        assert res2.api_hash == _env_hash()

    def test_env_file_injection_into_os_environ_cannot_masquerade_as_original_os_env(self, tmp_path, monkeypatch):
        monkeypatch.delenv("TELEGRAM_API_ID", raising=False)
        monkeypatch.delenv("TELEGRAM_API_HASH", raising=False)

        env_file = _write_env_file(
            tmp_path / ".env",
            api_id=str(_env_id()),
            api_hash=_env_hash(),
            extra={"CUSTOM_APP_FLAG": "from_dotenv"},
        )
        dpapi_store = _make_seeded_dpapi_store(tmp_path)

        # Simulate prior .env loader injecting credentials into process os.environ.
        assert load_env_explicit(env_file, override=False) is True
        assert os.environ.get("TELEGRAM_API_ID") == str(_env_id())
        assert os.environ.get("TELEGRAM_API_HASH") == _env_hash()
        assert os.environ.get("CUSTOM_APP_FLAG") == "from_dotenv"

        # Resolving from process os.environ must ignore .env-injected entries so DPAPI still wins.
        res = resolve_telegram_credentials(
            os_environ=None,
            credential_store=dpapi_store,
            env_file=env_file,
        )
        assert res.source == "dpapi"
        assert res.api_id == _dpapi_id()
        assert res.api_hash == _dpapi_hash()

        # Genuine explicit OS override later in os.environ still takes top priority.
        monkeypatch.setenv("TELEGRAM_API_ID", str(_os_id()))
        monkeypatch.setenv("TELEGRAM_API_HASH", _os_hash())
        res_override = resolve_telegram_credentials(
            os_environ=None,
            credential_store=dpapi_store,
            env_file=env_file,
        )
        assert res_override.source == "os_env"
        assert res_override.api_id == _os_id()
        assert res_override.api_hash == _os_hash()

    def test_config_reload_in_same_process_preserves_dpapi_precedence_over_injected_env(self, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent
        data_root = tmp_path / "reload_data"
        data_root.mkdir()
        _write_env_file(
            data_root / ".env",
            api_id=str(_env_id()),
            api_hash=_env_hash(),
            channel="from_dotenv_chan",
            extra={"NON_CREDENTIAL_SETTING": "kept_intact"},
        )
        clean_env = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "UDEMY_DATA_DIR": str(data_root),
        }
        script = (
            "import importlib, os, sys\n"
            f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
            f"sys.path.insert(0, {str(repo_root)!r})\n"
            "import udemy_common.credential_store as cs_mod\n"
            "class _SubMock:\n"
            "    _TAG = b'SUBMOCK::'\n"
            "    def is_available(self): return True\n"
            "    def protect(self, p): return self._TAG + bytes(b ^ 0x33 for b in p)\n"
            "    def unprotect(self, c): return bytes(b ^ 0x33 for b in c[len(self._TAG):])\n"
            "cs_mod.WindowsDpapiBackend = lambda *a, **kw: _SubMock()\n"
            "import config.settings as cs\n"
            f"assert cs.API_CREDENTIALS_SOURCE == 'env_file'\n"
            f"assert cs.API_ID == {_env_id()}\n"
            f"assert os.environ.get('TELEGRAM_API_ID') == {str(_env_id())!r}\n"
            f"assert os.environ.get('NON_CREDENTIAL_SETTING') == 'kept_intact'\n"
            "store = cs_mod.CredentialStore(cs.CREDENTIALS_FILE, backend=_SubMock())\n"
            f"store.save_credentials({_dpapi_id()}, {_dpapi_hash()!r})\n"
            "importlib.reload(cs)\n"
            f"assert cs.API_CREDENTIALS_SOURCE == 'dpapi', cs.API_CREDENTIALS_SOURCE\n"
            f"assert cs.API_ID == {_dpapi_id()}\n"
            f"assert cs.API_HASH == {_dpapi_hash()!r}\n"
            "assert cs.CHANNEL == 'from_dotenv_chan'\n"
            "print('RELOAD_PRECEDENCE_OK')\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(tmp_path),
            env=clean_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
        assert "RELOAD_PRECEDENCE_OK" in proc.stdout


class TestErrorStatesAndPartialSourceRules:
    """Verify corrupt/unsupported/unavailable DPAPI, partial sources, and non-downgrade rules."""

    def test_missing_corrupt_unsupported_unavailable_and_invalid_store_states(self, tmp_path):
        env_file = _write_env_file(tmp_path / ".env", api_id=str(_env_id()), api_hash=_env_hash())

        # 1. Missing store + empty env
        res_missing = resolve_telegram_credentials(
            os_environ={},
            credential_store=CredentialStore(tmp_path / "absent.dpapi", backend=_TestMockDpapiBackend()),
            env_file=tmp_path / "absent.env",
        )
        assert res_missing.source == "none"
        assert res_missing.api_id == 0
        assert res_missing.api_id_error == "missing"
        assert res_missing.credential_store_status == "missing"

        # 2. Corrupt store does not crash, does not fall back silently to .env, and fails point-of-use validation
        corrupt_path = tmp_path / "corrupt.dpapi"
        corrupt_path.write_text("{broken-dpapi-json", encoding="utf-8")
        corrupt_bytes = corrupt_path.read_bytes()
        corrupt_store = CredentialStore(corrupt_path, backend=_TestMockDpapiBackend())
        res_corrupt = resolve_telegram_credentials(
            os_environ={},
            credential_store=corrupt_store,
            env_file=env_file,
        )
        assert res_corrupt.source == "dpapi_error"
        assert res_corrupt.api_id == 0
        assert res_corrupt.api_id_error == "protected_store_corrupt"
        assert res_corrupt.api_hash_error == "protected_store_corrupt"
        assert res_corrupt.credential_store_status == "corrupt"
        assert res_corrupt.credential_store_error
        assert corrupt_path.read_bytes() == corrupt_bytes
        with pytest.raises(TelegramConfigurationError, match="corrupt or cannot be decrypted"):
            validate_telegram_credentials(
                res_corrupt.api_id,
                res_corrupt.api_hash,
                api_id_error=res_corrupt.api_id_error,
                api_hash_error=res_corrupt.api_hash_error,
                env_file=env_file,
            )

        # 3. Valid OS env remains usable even when DPAPI store is corrupt!
        res_os_with_corrupt = resolve_telegram_credentials(
            os_environ={"TELEGRAM_API_ID": str(_os_id()), "TELEGRAM_API_HASH": _os_hash()},
            credential_store=corrupt_store,
            env_file=env_file,
        )
        assert res_os_with_corrupt.source == "os_env"
        assert res_os_with_corrupt.credential_store_status == "corrupt"
        assert validate_telegram_credentials(
            res_os_with_corrupt.api_id,
            res_os_with_corrupt.api_hash,
            api_id_error=res_os_with_corrupt.api_id_error,
            api_hash_error=res_os_with_corrupt.api_hash_error,
        ) == (_os_id(), _os_hash())

        # 4. Unsupported store version
        unsupp_path = tmp_path / "unsupported.dpapi"
        unsupp_path.write_text('{"format":"dpapi-v99","scope":"CurrentUser","ciphertext_b64":"eA=="}', encoding="utf-8")
        res_unsupp = resolve_telegram_credentials(
            os_environ={},
            credential_store=CredentialStore(unsupp_path, backend=_TestMockDpapiBackend()),
            env_file=env_file,
        )
        assert res_unsupp.source == "dpapi_error"
        assert res_unsupp.api_id_error == "protected_store_unsupported"
        assert res_unsupp.credential_store_status == "unsupported_version"
        with pytest.raises(TelegramConfigurationError, match="unsupported format"):
            validate_telegram_credentials(
                res_unsupp.api_id,
                res_unsupp.api_hash,
                api_id_error=res_unsupp.api_id_error,
                api_hash_error=res_unsupp.api_hash_error,
            )

        # 5. DPAPI unavailable while credentials.dpapi exists on disk
        valid_path = tmp_path / "dpapi_present.dpapi"
        CredentialStore(valid_path, backend=_TestMockDpapiBackend(available=True)).save_credentials(
            _dpapi_id(), _dpapi_hash()
        )
        res_unavail = resolve_telegram_credentials(
            os_environ={},
            credential_store=CredentialStore(valid_path, backend=_TestMockDpapiBackend(available=False)),
            env_file=env_file,
        )
        assert res_unavail.source == "dpapi_error"
        assert res_unavail.api_id_error == "protected_store_unavailable"
        assert res_unavail.credential_store_status == "backend_unavailable"
        with pytest.raises(TelegramConfigurationError, match="unavailable"):
            validate_telegram_credentials(
                res_unavail.api_id,
                res_unavail.api_hash,
                api_id_error=res_unavail.api_id_error,
                api_hash_error=res_unavail.api_hash_error,
            )

        # 6. Invalid stored credentials & permission errors
        invalid_store = SimpleNamespace(
            inspect_status=lambda: CredentialLoadResult(
                status=CredentialStoreStatus.INVALID_SCHEMA,
                credentials=None,
                error_message="Stored credentials failed schema validation.",
            )
        )
        res_inv = resolve_telegram_credentials(
            os_environ={},
            credential_store=invalid_store,
            env_file=env_file,
        )
        assert res_inv.source == "dpapi_error"
        assert res_inv.api_id_error == "protected_store_invalid"
        with pytest.raises(TelegramConfigurationError, match="invalid schema"):
            validate_telegram_credentials(
                res_inv.api_id,
                res_inv.api_hash,
                api_id_error=res_inv.api_id_error,
                api_hash_error=res_inv.api_hash_error,
            )

        perm_store = SimpleNamespace(
            inspect_status=lambda: (_ for _ in ()).throw(PermissionError("access denied reading dpapi"))
        )
        res_perm = resolve_telegram_credentials(os_environ={}, credential_store=perm_store, env_file=env_file)
        assert res_perm.source == "dpapi_error"
        assert res_perm.credential_store_status == "corrupt"

        # 7. Genuine programming errors (e.g. TypeError) must NOT be suppressed.
        buggy_store = SimpleNamespace(
            inspect_status=lambda: (_ for _ in ()).throw(TypeError("unexpected internal bug"))
        )
        with pytest.raises(TypeError, match="unexpected internal bug"):
            resolve_telegram_credentials(os_environ={}, credential_store=buggy_store, env_file=env_file)

    def test_partial_and_invalid_sources_never_cross_mix_or_silently_downgrade(self, tmp_path):
        dpapi_store = _make_seeded_dpapi_store(tmp_path)
        env_file = _write_env_file(tmp_path / ".env", api_id=str(_env_id()), api_hash=_env_hash())

        # 1. Partial OS env (only API_ID) -> never combines with DPAPI or .env API_HASH!
        p_os_id = resolve_telegram_credentials(
            os_environ={"TELEGRAM_API_ID": str(_os_id())},
            credential_store=dpapi_store,
            env_file=env_file,
        )
        assert p_os_id.source == "os_env"
        assert p_os_id.api_id == _os_id()
        assert p_os_id.api_hash == ""
        assert p_os_id.api_hash_error == "missing"
        with pytest.raises(TelegramConfigurationError):
            validate_telegram_credentials(
                p_os_id.api_id,
                p_os_id.api_hash,
                api_id_error=p_os_id.api_id_error,
                api_hash_error=p_os_id.api_hash_error,
            )

        # 2. Partial OS env (only API_HASH) -> never combines with DPAPI or .env API_ID!
        p_os_hash = resolve_telegram_credentials(
            os_environ={"TELEGRAM_API_HASH": _os_hash()},
            credential_store=dpapi_store,
            env_file=env_file,
        )
        assert p_os_hash.source == "os_env"
        assert p_os_hash.api_id == 0
        assert p_os_hash.api_id_error == "missing"
        assert p_os_hash.api_hash == _os_hash()
        with pytest.raises(TelegramConfigurationError):
            validate_telegram_credentials(
                p_os_hash.api_id,
                p_os_hash.api_hash,
                api_id_error=p_os_hash.api_id_error,
                api_hash_error=p_os_hash.api_hash_error,
            )

        # 3. Complete but invalid OS env -> never downgrades silently to DPAPI or .env!
        bad_os = resolve_telegram_credentials(
            os_environ={"TELEGRAM_API_ID": "not_int", "TELEGRAM_API_HASH": "placeholder"},
            credential_store=dpapi_store,
            env_file=env_file,
        )
        assert bad_os.source == "os_env"
        assert bad_os.api_id == 0
        assert bad_os.api_id_error == "invalid"
        assert bad_os.api_hash == ""
        assert bad_os.api_hash_error == "placeholder"

        # 4. Partial DPAPI store (injected partial pair) -> never mixes with .env!
        partial_dpapi = SimpleNamespace(
            inspect_status=lambda: CredentialLoadResult(
                status=CredentialStoreStatus.VALID,
                credentials=SimpleNamespace(api_id=_dpapi_id(), api_hash=""),
            )
        )
        p_dpapi = resolve_telegram_credentials(
            os_environ={},
            credential_store=partial_dpapi,
            env_file=env_file,
        )
        assert p_dpapi.source == "dpapi"
        assert p_dpapi.api_id == _dpapi_id()
        assert p_dpapi.api_hash == ""
        assert p_dpapi.api_hash_error == "missing"

        # 5. Partial .env (only API_ID or only API_HASH)
        missing_store = CredentialStore(tmp_path / "absent.dpapi", backend=_TestMockDpapiBackend())
        only_id_env = _write_env_file(tmp_path / "only_id.env", api_id=str(_env_id()))
        p_env_id = resolve_telegram_credentials(
            os_environ={},
            credential_store=missing_store,
            env_file=only_id_env,
        )
        assert p_env_id.source == "env_file"
        assert p_env_id.api_id == _env_id()
        assert p_env_id.api_hash_error == "missing"

        only_hash_env = _write_env_file(tmp_path / "only_hash.env", api_hash=_env_hash())
        p_env_hash = resolve_telegram_credentials(
            os_environ={},
            credential_store=missing_store,
            env_file=only_hash_env,
        )
        assert p_env_hash.source == "env_file"
        assert p_env_hash.api_id == 0
        assert p_env_hash.api_id_error == "missing"
        assert p_env_hash.api_hash == _env_hash()


class TestImportSafetyOfflineModesAndRedaction:
    """Verify corrupt-store imports, offline --test commands, non-persistence, and redaction."""

    def test_import_with_corrupt_store_zero_writes_channel_and_noncredential_settings(self, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent

        # 1. Clean empty data_root -> import creates ZERO files or directories
        empty_root = tmp_path / "empty_import_root"
        clean_env = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "UDEMY_DATA_DIR": str(empty_root),
        }
        probe_clean = (
            "import sys\n"
            f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
            f"sys.path.insert(0, {str(repo_root)!r})\n"
            "import config.settings as cs\n"
            "import udemy_scraper.config as sc\n"
            "import udemy_link_manager.config as lmc\n"
            "assert 'PySide6' not in sys.modules\n"
            "assert cs.CREDENTIALS_FILE == sc.CREDENTIALS_FILE == lmc.CREDENTIALS_FILE\n"
            "assert cs.CREDENTIAL_STORE_STATUS == 'missing'\n"
            "assert cs.API_CREDENTIALS_SOURCE == 'none'\n"
            "print('CLEAN_IMPORT_OK')\n"
        )
        proc1 = subprocess.run(
            [sys.executable, "-c", probe_clean],
            cwd=str(tmp_path),
            env=clean_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc1.returncode == 0, f"stdout={proc1.stdout}\nstderr={proc1.stderr}"
        assert "CLEAN_IMPORT_OK" in proc1.stdout
        assert not empty_root.exists()

        # 2. Corrupt credentials.dpapi + noncredential .env settings -> import succeeds cleanly and preserves file
        corrupt_root = tmp_path / "corrupt_import_root"
        corrupt_root.mkdir()
        corrupt_dpapi = corrupt_root / "credentials.dpapi"
        corrupt_dpapi.write_bytes(b"{corrupt_dpapi_bytes")
        before_sha = hashlib.sha256(corrupt_dpapi.read_bytes()).hexdigest()
        _write_env_file(
            corrupt_root / ".env",
            channel="channel_from_dotenv",
            extra={"NONCREDENTIAL_FLAG": "preserved_value"},
        )
        corrupt_env = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "UDEMY_DATA_DIR": str(corrupt_root),
        }
        probe_corrupt = (
            "import os, sys\n"
            f"sys.path.insert(0, {str(repo_root / 'src')!r})\n"
            f"sys.path.insert(0, {str(repo_root)!r})\n"
            "import config.settings as cs\n"
            "import udemy_scraper.config as sc\n"
            "assert cs.API_ID == 0\n"
            "assert cs.API_ID_ERROR == 'protected_store_corrupt'\n"
            "assert cs.API_HASH == ''\n"
            "assert cs.API_CREDENTIALS_SOURCE == 'dpapi_error'\n"
            "assert cs.CREDENTIAL_STORE_STATUS == 'corrupt'\n"
            "assert sc.CREDENTIAL_STORE_ERROR == cs.CREDENTIAL_STORE_ERROR\n"
            "assert cs.CHANNEL == 'channel_from_dotenv'\n"
            "assert os.getenv('NONCREDENTIAL_FLAG') == 'preserved_value'\n"
            "print('CORRUPT_IMPORT_OK')\n"
        )
        proc2 = subprocess.run(
            [sys.executable, "-c", probe_corrupt],
            cwd=str(tmp_path),
            env=corrupt_env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc2.returncode == 0, f"stdout={proc2.stdout}\nstderr={proc2.stderr}"
        assert "CORRUPT_IMPORT_OK" in proc2.stdout
        assert hashlib.sha256(corrupt_dpapi.read_bytes()).hexdigest() == before_sha

    def test_offline_test_commands_succeed_with_missing_and_corrupt_stores(self, tmp_path):
        repo_root = Path(__file__).resolve().parent.parent
        for label, create_corrupt in (("missing", False), ("corrupt", True)):
            data_root = tmp_path / f"smoke_{label}"
            data_root.mkdir()
            if create_corrupt:
                (data_root / "credentials.dpapi").write_text("{corrupt", encoding="utf-8")

            env = {
                "PATH": os.environ.get("PATH", ""),
                "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
                "UDEMY_DATA_DIR": str(data_root),
                "QT_QPA_PLATFORM": "offscreen",
            }
            for cmd in (
                [sys.executable, str(repo_root / "main.py"), "--test"],
                [sys.executable, str(repo_root / "open_link_manager.py"), "--test"],
                [sys.executable, str(repo_root / "open_link_manager.py"), "--run-scraper", "--test"],
            ):
                proc = subprocess.run(
                    cmd,
                    cwd=str(tmp_path),
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                assert proc.returncode == 0, (
                    f"Command {cmd} failed under {label} store:\n"
                    f"stdout={proc.stdout}\nstderr={proc.stderr}"
                )

    def test_no_secret_values_in_repr_logs_or_exceptions(self, tmp_path, caplog):
        caplog.set_level("DEBUG")
        secret_id = _dpapi_id()
        secret_hash = _dpapi_hash()
        dpapi_store = _make_seeded_dpapi_store(tmp_path)

        res = resolve_telegram_credentials(
            os_environ={},
            credential_store=dpapi_store,
            env_file=tmp_path / "absent.env",
        )
        assert str(secret_id) not in repr(res)
        assert secret_hash not in repr(res)
        assert str(secret_id) not in str(res)
        assert secret_hash not in str(res)
        assert "[REDACTED]" in repr(res)

        leaky_store = SimpleNamespace(
            inspect_status=lambda: (_ for _ in ()).throw(
                CredentialProtectionError(
                    f"bad store leaked id={secret_id} api_hash={secret_hash}",
                    status=CredentialStoreStatus.CORRUPT,
                )
            )
        )
        res_err = resolve_telegram_credentials(
            os_environ={},
            credential_store=leaky_store,
            env_file=tmp_path / "absent.env",
        )
        assert secret_hash not in (res_err.credential_store_error or "")
        assert secret_hash not in caplog.text
        assert str(secret_id) not in caplog.text
