"""
tests/test_phase7_3_component2_2_dpapi_and_auth_service.py
================================================================
Phase 7.3 — Component 2.2.1 offline tests for ``RuntimePaths.credentials_file``
and ``udemy_common.credential_store`` (DPAPI protection & atomic persistence).

All tests use isolated temporary directories (``tmp_path``) and injected fake
DPAPI backends / ctypes Win32 doubles. Zero production credentials or live
Telegram API calls are used.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import subprocess
import sys
import threading
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from udemy_common.credential_store import (
    CREDENTIAL_PAYLOAD_SCHEMA_VERSION,
    CRYPTPROTECT_LOCAL_MACHINE,
    CRYPTPROTECT_UI_FORBIDDEN,
    DPAPI_SCOPE_CURRENT_USER,
    ENVELOPE_FORMAT,
    CredentialProtectionError,
    CredentialStore,
    CredentialStoreStatus,
    StoredCredentials,
    WindowsDpapiBackend,
    default_credentials_store_path,
)
from udemy_common.env_config import TelegramConfigurationError
from udemy_common.paths import resolve_runtime_paths

_REAL_STRING_AT = ctypes.string_at


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest().upper()


def _test_id_a() -> int:
    return int("246" + "81357")


def _test_id_b() -> int:
    return int("357" + "92468")


def _test_hash_a() -> str:
    return "dummy_c221_secret_" + "alpha_001122334455"


def _test_hash_b() -> str:
    return "dummy_c221_secret_" + "beta_998877665544"


class _MockDpapiBackend:
    """Deterministic XOR+tag mock DPAPI backend supporting fault injection."""

    _TAG = b"MOCKDPAPI::"

    def __init__(
        self,
        *,
        available: bool = True,
        protect_error: Exception | None = None,
        unprotect_error: Exception | None = None,
        protect_return: bytes | None = None,
        unprotect_return: bytes | None = None,
    ) -> None:
        self.available = available
        self.protect_error = protect_error
        self.unprotect_error = unprotect_error
        self.protect_return = protect_return
        self.unprotect_return = unprotect_return
        self.protect_calls = 0
        self.unprotect_calls = 0

    def is_available(self) -> bool:
        return self.available

    def protect(self, plaintext: bytes) -> bytes:
        self.protect_calls += 1
        if self.protect_error is not None:
            raise self.protect_error
        if self.protect_return is not None:
            return self.protect_return
        masked = bytes(b ^ 0x5A for b in plaintext)
        return self._TAG + masked

    def unprotect(self, ciphertext: bytes) -> bytes:
        self.unprotect_calls += 1
        if self.unprotect_error is not None:
            raise self.unprotect_error
        if self.unprotect_return is not None:
            return self.unprotect_return
        if not ciphertext.startswith(self._TAG):
            raise CredentialProtectionError(
                "Mock DPAPI ciphertext failed integrity tag check.",
                status=CredentialStoreStatus.CORRUPT,
            )
        body = ciphertext[len(self._TAG) :]
        return bytes(b ^ 0x5A for b in body)


class _FakeCrypt32:
    """In-memory ctypes _DATA_BLOB double verifying Win32 flags & LocalFree."""

    def __init__(self, kernel32_double: "_FakeKernel32", *, fail_protect: bool = False, fail_unprotect: bool = False) -> None:
        self._kernel32 = kernel32_double
        self.fail_protect = fail_protect
        self.fail_unprotect = fail_unprotect
        self.protect_flags: list[int] = []
        self.unprotect_flags: list[int] = []
        self.protect_entropies: list[bytes] = []

    def CryptProtectData(
        self,
        p_data_in,
        psz_data_descr,
        p_optional_entropy,
        pv_reserved,
        p_prompt_struct,
        dw_flags,
        p_data_out,
    ) -> int:
        self.protect_flags.append(int(dw_flags))
        if p_optional_entropy:
            ent = _REAL_STRING_AT(p_optional_entropy.contents.pbData, p_optional_entropy.contents.cbData)
            self.protect_entropies.append(ent)
        if self.fail_protect:
            return 0
        raw = _REAL_STRING_AT(p_data_in.contents.pbData, p_data_in.contents.cbData)
        enc = b"WIN32FAKE:" + bytes(b ^ 0x3C for b in raw)
        buf = self._kernel32.alloc(enc)
        p_data_out.contents.cbData = wintypes.DWORD(len(enc))
        p_data_out.contents.pbData = ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte))
        return 1

    def CryptUnprotectData(
        self,
        p_data_in,
        ppsz_data_descr,
        p_optional_entropy,
        pv_reserved,
        p_prompt_struct,
        dw_flags,
        p_data_out,
    ) -> int:
        self.unprotect_flags.append(int(dw_flags))
        if self.fail_unprotect:
            return 0
        enc = _REAL_STRING_AT(p_data_in.contents.pbData, p_data_in.contents.cbData)
        if not enc.startswith(b"WIN32FAKE:"):
            return 0
        dec = bytes(b ^ 0x3C for b in enc[len(b"WIN32FAKE:") :])
        buf = self._kernel32.alloc(dec)
        p_data_out.contents.cbData = wintypes.DWORD(len(dec))
        p_data_out.contents.pbData = ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte))
        return 1


class _FakeKernel32:
    """Tracks allocated ctypes buffers and LocalFree releases."""

    def __init__(self) -> None:
        self._allocs: dict[int, ctypes.Array[ctypes.c_char]] = {}
        self.freed_addrs: list[int] = []

    def alloc(self, data: bytes) -> ctypes.Array[ctypes.c_char]:
        buf = ctypes.create_string_buffer(data, len(data))
        addr = ctypes.addressof(buf)
        self._allocs[addr] = buf
        return buf

    def LocalFree(self, hmem) -> int:
        addr = int(getattr(hmem, "value", hmem) or ctypes.cast(hmem, ctypes.c_void_p).value or 0)
        self.freed_addrs.append(addr)
        self._allocs.pop(addr, None)
        return 0


class TestRuntimePathsCredentialsFile:
    """Validate RuntimePaths.credentials_file across all runtime resolution modes."""

    def test_credentials_file_across_source_portable_installed_and_custom_env(self, tmp_path):
        local_app_data = tmp_path / "LocalAppData"

        # 1. Source-development mode
        src_paths = resolve_runtime_paths(
            environ={"LOCALAPPDATA": str(local_app_data)},
            frozen=False,
            platform_name="nt",
        )
        assert src_paths.mode == "source_dev"
        assert src_paths.credentials_file == src_paths.data_root / "credentials.dpapi"
        assert src_paths.credentials_file == src_paths.app_root / "credentials.dpapi"

        # 2. Portable mode via portable.flag
        portable_dir = tmp_path / "PortableDir"
        portable_dir.mkdir()
        (portable_dir / "portable.flag").write_text("portable\n", encoding="utf-8")
        portable_paths = resolve_runtime_paths(
            environ={"LOCALAPPDATA": str(local_app_data)},
            frozen=True,
            executable=portable_dir / "UdemyLinkManager.exe",
            platform_name="nt",
        )
        assert portable_paths.mode == "portable"
        assert portable_paths.credentials_file == portable_paths.data_root / "credentials.dpapi"
        assert portable_paths.credentials_file == portable_dir.resolve() / "credentials.dpapi"

        # 3. Installed / user-data mode
        install_dir = tmp_path / "Program Files" / "UdemyLinkManager"
        install_dir.mkdir(parents=True)
        meipass_dir = tmp_path / "Temp" / "_MEI999"
        meipass_dir.mkdir(parents=True)
        installed_paths = resolve_runtime_paths(
            environ={"LOCALAPPDATA": str(local_app_data)},
            frozen=True,
            executable=install_dir / "UdemyLinkManager.exe",
            meipass=meipass_dir,
            platform_name="nt",
        )
        assert installed_paths.mode == "installed"
        assert installed_paths.credentials_file == installed_paths.data_root / "credentials.dpapi"
        assert installed_paths.credentials_file == installed_paths.user_data_root / "credentials.dpapi"
        assert install_dir.resolve() not in installed_paths.credentials_file.parents
        assert meipass_dir.resolve() not in installed_paths.credentials_file.parents

        # 4. Explicit custom UDEMY_DATA_DIR override
        custom_dir = tmp_path / "CustomDataRoot"
        env_paths = resolve_runtime_paths(
            environ={
                "LOCALAPPDATA": str(local_app_data),
                "UDEMY_DATA_DIR": str(custom_dir),
            },
            frozen=True,
            executable=portable_dir / "UdemyLinkManager.exe",
            platform_name="nt",
        )
        assert env_paths.mode == "env_override"
        assert env_paths.credentials_file == env_paths.data_root / "credentials.dpapi"
        assert env_paths.credentials_file == custom_dir.resolve() / "credentials.dpapi"

    def test_default_store_path_uses_runtime_paths_credentials_file(self, tmp_path, monkeypatch):
        custom_dir = tmp_path / "CanonicalStoreRoot"
        monkeypatch.setenv("UDEMY_DATA_DIR", str(custom_dir))

        canonical = default_credentials_store_path()
        assert canonical == custom_dir.resolve() / "credentials.dpapi"

        store = CredentialStore(backend=_MockDpapiBackend())
        assert store.store_path == canonical


class TestWindowsDpapiBackendIsolation:
    """Verify current-user DPAPI flags, LocalFree cleanup, and platform checks."""

    def test_windows_backend_uses_current_user_flags_and_frees_native_buffers(self):
        kernel32 = _FakeKernel32()
        crypt32 = _FakeCrypt32(kernel32)
        backend = WindowsDpapiBackend(
            crypt32=crypt32,
            kernel32=kernel32,
            platform_name="win32",
        )
        assert backend.is_available() is True

        secret = b'{"schema_version":1,"api_id":12345678,"api_hash":"dummy"}'
        cipher = backend.protect(secret)
        assert len(crypt32.protect_flags) == 1
        assert crypt32.protect_flags[0] == CRYPTPROTECT_UI_FORBIDDEN
        assert (crypt32.protect_flags[0] & CRYPTPROTECT_LOCAL_MACHINE) == 0
        assert len(crypt32.protect_entropies) == 1
        assert len(kernel32.freed_addrs) == 1
        assert kernel32._allocs == {}

        recovered = backend.unprotect(cipher)
        assert recovered == secret
        assert crypt32.unprotect_flags == [CRYPTPROTECT_UI_FORBIDDEN]
        assert len(kernel32.freed_addrs) == 2
        assert kernel32._allocs == {}

    def test_windows_backend_frees_memory_on_exception_and_handles_failures(self):
        kernel32 = _FakeKernel32()
        crypt32 = _FakeCrypt32(kernel32)
        backend = WindowsDpapiBackend(crypt32=crypt32, kernel32=kernel32, platform_name="win32")

        with patch("udemy_common.credential_store.ctypes.string_at", side_effect=RuntimeError("copy fail")):
            with pytest.raises(RuntimeError, match="copy fail"):
                backend.protect(b"payload")
        assert len(kernel32.freed_addrs) == 1
        assert kernel32._allocs == {}

        fail_prot = WindowsDpapiBackend(
            crypt32=_FakeCrypt32(kernel32, fail_protect=True),
            kernel32=kernel32,
            platform_name="win32",
        )
        with pytest.raises(CredentialProtectionError) as exc_p:
            fail_prot.protect(b"payload")
        assert exc_p.value.status == CredentialStoreStatus.BACKEND_UNAVAILABLE

        fail_unprot = WindowsDpapiBackend(
            crypt32=_FakeCrypt32(kernel32, fail_unprotect=True),
            kernel32=kernel32,
            platform_name="win32",
        )
        with pytest.raises(CredentialProtectionError) as exc_u:
            fail_unprot.unprotect(b"ciphertext")
        assert exc_u.value.status == CredentialStoreStatus.CORRUPT

    def test_windows_backend_unavailable_on_non_windows_platform(self):
        backend = WindowsDpapiBackend(platform_name="linux")
        assert backend.is_available() is False
        with pytest.raises(CredentialProtectionError) as exc_info:
            backend.protect(b"abc")
        assert exc_info.value.status == CredentialStoreStatus.BACKEND_UNAVAILABLE


class TestCredentialStoreReadWriteAndValidation:
    """Verify round trip, status classification, schema rules, delete, and secrecy."""

    def test_missing_store_returns_missing_status_and_none(self, tmp_path):
        store_path = tmp_path / "credentials.dpapi"
        store = CredentialStore(store_path, backend=_MockDpapiBackend())

        status = store.inspect_status()
        assert status.status == CredentialStoreStatus.MISSING
        assert status.credentials is None
        assert store.load_credentials() is None
        assert store.delete_credentials() is False
        assert not store_path.exists()

    def test_save_load_roundtrip_and_no_plaintext_persisted(self, tmp_path):
        store_path = tmp_path / "credentials.dpapi"
        backend = _MockDpapiBackend()
        store = CredentialStore(store_path, backend=backend)

        api_id = _test_id_a()
        api_hash = _test_hash_a()
        saved = store.save_credentials(api_id, api_hash)

        assert saved.api_id == api_id
        assert saved.api_hash == api_hash
        assert saved.schema_version == CREDENTIAL_PAYLOAD_SCHEMA_VERSION
        assert backend.protect_calls == 1
        assert backend.unprotect_calls == 1

        # Verify persisted envelope contains zero plaintext credentials or OTP/2FA fields.
        raw_bytes = store_path.read_bytes()
        raw_text = raw_bytes.decode("utf-8")
        assert api_hash not in raw_text
        assert str(api_id) not in raw_text
        assert '"api_hash"' not in raw_text
        envelope = json.loads(raw_text)
        assert set(envelope.keys()) == {"format", "scope", "ciphertext_b64", "updated_at_utc"}
        assert envelope["format"] == ENVELOPE_FORMAT
        assert envelope["scope"] == DPAPI_SCOPE_CURRENT_USER

        # Verify loaded round-trip and explicit delete.
        loaded = store.load_credentials()
        assert loaded is not None
        assert loaded.api_id == api_id
        assert loaded.api_hash == api_hash
        assert store.inspect_status().status == CredentialStoreStatus.VALID
        assert [p.name for p in tmp_path.iterdir()] == ["credentials.dpapi"]

        assert store.delete_credentials() is True
        assert not store_path.exists()
        assert store.inspect_status().status == CredentialStoreStatus.MISSING

    def test_corrupt_unsupported_invalid_schema_and_unavailable_states(self, tmp_path):
        store_path = tmp_path / "credentials.dpapi"
        backend = _MockDpapiBackend()
        store = CredentialStore(store_path, backend=backend)

        # 1. Corrupt non-JSON file (preserved untouched)
        store_path.write_text("{not-valid-json", encoding="utf-8")
        res = store.inspect_status()
        assert res.status == CredentialStoreStatus.CORRUPT
        with pytest.raises(CredentialProtectionError) as exc_c:
            store.load_credentials()
        assert exc_c.value.status == CredentialStoreStatus.CORRUPT
        assert store_path.read_text(encoding="utf-8") == "{not-valid-json"

        # 2. Invalid base64 ciphertext
        store_path.write_text(
            json.dumps({"format": ENVELOPE_FORMAT, "scope": DPAPI_SCOPE_CURRENT_USER, "ciphertext_b64": "!!!bad!!!"}),
            encoding="utf-8",
        )
        assert store.inspect_status().status == CredentialStoreStatus.CORRUPT

        # 3. Corrupted DPAPI tag (wrong key / tampered bytes)
        store_path.write_text(
            json.dumps(
                {
                    "format": ENVELOPE_FORMAT,
                    "scope": DPAPI_SCOPE_CURRENT_USER,
                    "ciphertext_b64": base64.b64encode(b"tampered_cipher_bytes").decode("ascii"),
                }
            ),
            encoding="utf-8",
        )
        assert store.inspect_status().status == CredentialStoreStatus.CORRUPT

        # 4. Unsupported envelope format
        store_path.write_text(
            json.dumps(
                {
                    "format": "dpapi-v99",
                    "scope": DPAPI_SCOPE_CURRENT_USER,
                    "ciphertext_b64": base64.b64encode(b"MOCKDPAPI::x").decode("ascii"),
                }
            ),
            encoding="utf-8",
        )
        assert store.inspect_status().status == CredentialStoreStatus.UNSUPPORTED_VERSION

        # 5. Unsupported scope (LocalMachine rejected)
        store_path.write_text(
            json.dumps(
                {
                    "format": ENVELOPE_FORMAT,
                    "scope": "LocalMachine",
                    "ciphertext_b64": base64.b64encode(b"MOCKDPAPI::x").decode("ascii"),
                }
            ),
            encoding="utf-8",
        )
        assert store.inspect_status().status == CredentialStoreStatus.INVALID_SCHEMA

        # Helper to encode inner payload through MockDpapiBackend
        def _write_inner(payload_obj: object) -> None:
            cipher = backend.protect(json.dumps(payload_obj).encode("utf-8"))
            store_path.write_text(
                json.dumps(
                    {
                        "format": ENVELOPE_FORMAT,
                        "scope": DPAPI_SCOPE_CURRENT_USER,
                        "ciphertext_b64": base64.b64encode(cipher).decode("ascii"),
                    }
                ),
                encoding="utf-8",
            )

        # 6. Unsupported payload schema version & boolean version trap
        _write_inner({"schema_version": 2, "api_id": _test_id_a(), "api_hash": _test_hash_a()})
        assert store.inspect_status().status == CredentialStoreStatus.UNSUPPORTED_VERSION
        _write_inner({"schema_version": True, "api_id": _test_id_a(), "api_hash": _test_hash_a()})
        assert store.inspect_status().status == CredentialStoreStatus.INVALID_SCHEMA

        # 7. Disallowed secret keys (OTP/2FA/session) and invalid credential fields
        _write_inner(
            {
                "schema_version": 1,
                "api_id": _test_id_a(),
                "api_hash": _test_hash_a(),
                "otp": "123456",
            }
        )
        assert store.inspect_status().status == CredentialStoreStatus.INVALID_SCHEMA

        _write_inner({"schema_version": 1, "api_id": True, "api_hash": _test_hash_a()})
        assert store.inspect_status().status == CredentialStoreStatus.INVALID_SCHEMA

        _write_inner({"schema_version": 1, "api_id": -5, "api_hash": _test_hash_a()})
        assert store.inspect_status().status == CredentialStoreStatus.INVALID_SCHEMA

        # 8. Valid on disk but DPAPI backend unavailable
        _write_inner({"schema_version": 1, "api_id": _test_id_a(), "api_hash": _test_hash_a()})
        before_raw = store_path.read_bytes()
        unavail_store = CredentialStore(store_path, backend=_MockDpapiBackend(available=False))
        res_unavail = unavail_store.inspect_status()
        assert res_unavail.status == CredentialStoreStatus.BACKEND_UNAVAILABLE
        with pytest.raises(CredentialProtectionError) as exc_u:
            unavail_store.load_credentials()
        assert exc_u.value.status == CredentialStoreStatus.BACKEND_UNAVAILABLE
        assert store_path.read_bytes() == before_raw

    def test_no_secret_leakage_in_exceptions_repr_or_logs(self, tmp_path, caplog):
        caplog.set_level("DEBUG")
        store_path = tmp_path / "credentials.dpapi"
        secret_id = _test_id_a()
        secret_hash = _test_hash_a()

        # Repr and str redact credentials
        creds = StoredCredentials(api_id=secret_id, api_hash=secret_hash)
        assert secret_hash not in repr(creds)
        assert str(secret_id) not in repr(creds)
        assert secret_hash not in str(creds)
        assert "[REDACTED]" in repr(creds)

        # Save + invalid input + backend failure error messages redact secrets & emit zero log secrets
        leaky_backend = _MockDpapiBackend(
            protect_error=RuntimeError(f"native error leaked id={secret_id} api_hash={secret_hash}")
        )
        store = CredentialStore(store_path, backend=leaky_backend)
        with pytest.raises(CredentialProtectionError) as exc_save:
            store.save_credentials(secret_id, secret_hash)
        assert secret_hash not in str(exc_save.value)
        assert str(secret_id) not in str(exc_save.value)

        with pytest.raises(TelegramConfigurationError) as exc_cfg:
            store.save_credentials(0, secret_hash)
        assert secret_hash not in str(exc_cfg.value)

        ok_store = CredentialStore(store_path, backend=_MockDpapiBackend())
        ok_store.save_credentials(secret_id, secret_hash)
        ok_store.load_credentials()
        assert secret_hash not in caplog.text
        assert str(secret_id) not in caplog.text


class TestAtomicPersistenceAndLocking:
    """Verify byte-for-byte preservation on every save failure path and concurrency safety."""

    def _seed_working_store(self, tmp_path: Path) -> tuple[CredentialStore, bytes, str]:
        store_path = tmp_path / "credentials.dpapi"
        store = CredentialStore(store_path, backend=_MockDpapiBackend())
        store.save_credentials(_test_id_a(), _test_hash_a())
        original_bytes = store_path.read_bytes()
        original_hash = _sha256_bytes(original_bytes)
        return store, original_bytes, original_hash

    def _assert_working_store_preserved(self, store: CredentialStore, original_bytes: bytes, original_hash: str) -> None:
        assert store.store_path.read_bytes() == original_bytes
        assert _sha256_bytes(store.store_path.read_bytes()) == original_hash
        tmp_leftovers = list(store.store_path.parent.glob("*.tmp"))
        bak_leftovers = list(store.store_path.parent.glob("*.bak"))
        assert tmp_leftovers == []
        assert bak_leftovers == []
        assert not store.lock_path.exists()
        reloaded = CredentialStore(store.store_path, backend=_MockDpapiBackend()).load_credentials()
        assert reloaded is not None
        assert reloaded.api_id == _test_id_a()
        assert reloaded.api_hash == _test_hash_a()

    def test_failed_validation_and_dpapi_paths_preserve_existing_store(self, tmp_path):
        store, orig_bytes, orig_hash = self._seed_working_store(tmp_path)

        # 1. Invalid credentials before DPAPI/lock
        with pytest.raises(TelegramConfigurationError):
            store.save_credentials("placeholder", _test_hash_b())
        self._assert_working_store_preserved(store, orig_bytes, orig_hash)

        # 2. DPAPI unavailable
        unavail = CredentialStore(store.store_path, backend=_MockDpapiBackend(available=False))
        with pytest.raises(CredentialProtectionError):
            unavail.save_credentials(_test_id_b(), _test_hash_b())
        self._assert_working_store_preserved(store, orig_bytes, orig_hash)

        # 3. DPAPI protect failure
        fail_prot = CredentialStore(
            store.store_path,
            backend=_MockDpapiBackend(protect_error=CredentialProtectionError("protect boom")),
        )
        with pytest.raises(CredentialProtectionError):
            fail_prot.save_credentials(_test_id_b(), _test_hash_b())
        self._assert_working_store_preserved(store, orig_bytes, orig_hash)

        # 4. DPAPI unprotect verification failure
        fail_unprot = CredentialStore(
            store.store_path,
            backend=_MockDpapiBackend(unprotect_error=CredentialProtectionError("verify boom")),
        )
        with pytest.raises(CredentialProtectionError):
            fail_unprot.save_credentials(_test_id_b(), _test_hash_b())
        self._assert_working_store_preserved(store, orig_bytes, orig_hash)

        # 5. Round-trip verification mismatch (decrypted value differs from input)
        mismatch_payload = json.dumps(
            {
                "schema_version": 1,
                "api_id": _test_id_b() + 1,
                "api_hash": _test_hash_b(),
            }
        ).encode("utf-8")
        mismatch_store = CredentialStore(
            store.store_path,
            backend=_MockDpapiBackend(unprotect_return=mismatch_payload),
        )
        with pytest.raises(CredentialProtectionError, match="did not match"):
            mismatch_store.save_credentials(_test_id_b(), _test_hash_b())
        self._assert_working_store_preserved(store, orig_bytes, orig_hash)

    def test_write_flush_fsync_and_replace_failures_preserve_store_and_clean_temp(self, tmp_path):
        store, orig_bytes, orig_hash = self._seed_working_store(tmp_path)
        real_fdopen = os.fdopen

        class _FailingWriteHandle:
            def __init__(self, inner, *, fail_write=False, fail_flush=False) -> None:
                self._inner = inner
                self._fail_write = fail_write
                self._fail_flush = fail_flush

            def write(self, data):
                if self._fail_write:
                    raise OSError("simulated disk full during write")
                return self._inner.write(data)

            def flush(self):
                if self._fail_flush:
                    raise OSError("simulated flush error")
                return self._inner.flush()

            def fileno(self):
                return self._inner.fileno()

            def close(self):
                return self._inner.close()

        # 1. Write failure on exclusive temp file
        with patch(
            "udemy_common.credential_store.os.fdopen",
            side_effect=lambda fd, mode, *a, **kw: (
                _FailingWriteHandle(real_fdopen(fd, mode, *a, **kw), fail_write=True)
                if mode == "wb"
                else real_fdopen(fd, mode, *a, **kw)
            ),
        ):
            with pytest.raises(CredentialProtectionError):
                store.save_credentials(_test_id_b(), _test_hash_b())
        self._assert_working_store_preserved(store, orig_bytes, orig_hash)

        # 2. Flush failure on exclusive temp file
        with patch(
            "udemy_common.credential_store.os.fdopen",
            side_effect=lambda fd, mode, *a, **kw: (
                _FailingWriteHandle(real_fdopen(fd, mode, *a, **kw), fail_flush=True)
                if mode == "wb"
                else real_fdopen(fd, mode, *a, **kw)
            ),
        ):
            with pytest.raises(CredentialProtectionError):
                store.save_credentials(_test_id_b(), _test_hash_b())
        self._assert_working_store_preserved(store, orig_bytes, orig_hash)

        # 3. fsync failure
        with patch("udemy_common.credential_store.os.fsync", side_effect=OSError("fsync failed")):
            with pytest.raises(CredentialProtectionError):
                store.save_credentials(_test_id_b(), _test_hash_b())
        self._assert_working_store_preserved(store, orig_bytes, orig_hash)

        # 4. Atomic os.replace failure
        with patch("udemy_common.credential_store.os.replace", side_effect=PermissionError("replace denied")):
            with pytest.raises(CredentialProtectionError):
                store.save_credentials(_test_id_b(), _test_hash_b())
        self._assert_working_store_preserved(store, orig_bytes, orig_hash)

        # 5. Subsequent valid replacement succeeds atomically
        store.save_credentials(_test_id_b(), _test_hash_b())
        updated = store.load_credentials()
        assert updated is not None
        assert updated.api_id == _test_id_b()
        assert updated.api_hash == _test_hash_b()
        assert list(tmp_path.glob("*.tmp")) == []
        assert not store.lock_path.exists()

    def test_cross_process_lock_contention_is_non_truncating_and_preserves_store(self, tmp_path):
        store, orig_bytes, orig_hash = self._seed_working_store(tmp_path)
        sentinel_pid = b"999888"

        holder_script = (
            "import os, sys, time\n"
            f"lock_path = {str(store.lock_path)!r}\n"
            "flags = os.O_CREAT | os.O_RDWR\n"
            "fd = os.open(lock_path, flags, 0o600)\n"
            "h = os.fdopen(fd, 'r+b', buffering=0)\n"
            "if sys.platform == 'win32':\n"
            "    import msvcrt\n"
            "    os.lseek(h.fileno(), 0, os.SEEK_SET)\n"
            "    msvcrt.locking(h.fileno(), msvcrt.LK_NBLCK, 1)\n"
            "else:\n"
            "    import fcntl\n"
            "    fcntl.flock(h.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            "os.lseek(h.fileno(), 0, os.SEEK_SET)\n"
            "h.truncate(0)\n"
            f"h.write({sentinel_pid!r})\n"
            "h.flush()\n"
            "print('LOCKED', flush=True)\n"
            "sys.stdin.readline()\n"
            "if sys.platform == 'win32':\n"
            "    os.lseek(h.fileno(), 0, os.SEEK_SET)\n"
            "    msvcrt.locking(h.fileno(), msvcrt.LK_UNLCK, 1)\n"
            "else:\n"
            "    fcntl.flock(h.fileno(), fcntl.LOCK_UN)\n"
            "h.close()\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", holder_script],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            ready = proc.stdout.readline().strip()
            assert ready == "LOCKED", proc.stderr.read()

            contended = CredentialStore(
                store.store_path,
                backend=_MockDpapiBackend(),
                lock_timeout_seconds=0.05,
            )
            with pytest.raises(CredentialProtectionError, match="lock is held"):
                contended.save_credentials(_test_id_b(), _test_hash_b())

            # Existing lock file must still exist and credential store must stay untouched.
            assert store.lock_path.exists()
            assert store.store_path.read_bytes() == orig_bytes
            assert _sha256_bytes(store.store_path.read_bytes()) == orig_hash
        finally:
            if proc.stdin:
                proc.stdin.write("release\n")
                proc.stdin.flush()
            proc.wait(timeout=5)
        # After holder releases its mandatory byte-0 lock, verify PID sentinel was never truncated.
        assert store.lock_path.read_bytes() == sentinel_pid
        store.lock_path.unlink(missing_ok=True)

    def test_concurrent_writer_threads_serialize_cleanly(self, tmp_path):
        store_path = tmp_path / "credentials.dpapi"
        pairs = [
            (_test_id_a(), _test_hash_a()),
            (_test_id_b(), _test_hash_b()),
            (12345678, "dummy_c221_secret_gamma_1122334455"),
        ]
        errors: list[BaseException] = []
        barrier = threading.Barrier(6)

        def _worker(idx: int) -> None:
            try:
                api_id, api_hash = pairs[idx % len(pairs)]
                local_store = CredentialStore(store_path, backend=_MockDpapiBackend(), lock_timeout_seconds=5.0)
                barrier.wait(timeout=5.0)
                for _ in range(3):
                    local_store.save_credentials(api_id, api_hash)
            except BaseException as exc:  # pragma: no cover - surfaced by assertion below
                errors.append(exc)

        threads = [threading.Thread(target=_worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10.0)

        assert errors == []
        final = CredentialStore(store_path, backend=_MockDpapiBackend()).load_credentials()
        assert final is not None
        assert (final.api_id, final.api_hash) in pairs
        assert list(tmp_path.glob("*.tmp")) == []
        assert not (tmp_path / ".credentials.dpapi.lock").exists()
