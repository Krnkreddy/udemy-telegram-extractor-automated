"""
udemy_common/credential_store.py — Current-user Windows DPAPI credential store
===============================================================================

Stores Telegram API credentials (`api_id`, `api_hash`) protected by Windows
Data Protection API (`CryptProtectData` / `CryptUnprotectData`) bound strictly
to the current Windows user (`CRYPTPROTECT_UI_FORBIDDEN`, never machine-wide),
with non-truncating file locking and atomic replacement.

Never logs credentials, never writes plaintext fallbacks, and never stores
OTPs, 2FA passwords, phone numbers, or Telethon session secrets.
"""

from __future__ import annotations

import base64
import binascii
import ctypes
import datetime
import json
import logging
import os
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from ctypes import wintypes
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Iterator, Optional, Protocol, Sequence, runtime_checkable

from udemy_common.env_config import TelegramConfigurationError, validate_telegram_credentials
from udemy_common.logging_utils import redact_sensitive_text
from udemy_common.paths import RuntimePaths, resolve_runtime_paths

logger = logging.getLogger(__name__)

ENVELOPE_FORMAT: str = "dpapi-v1"
CREDENTIAL_PAYLOAD_SCHEMA_VERSION: int = 1
DPAPI_SCOPE_CURRENT_USER: str = "CurrentUser"

CRYPTPROTECT_UI_FORBIDDEN: int = 0x01
CRYPTPROTECT_LOCAL_MACHINE: int = 0x04

_DEFAULT_ENTROPY: bytes = b"UdemyLinkManager.TelegramCredentials.v1"
_ALLOWED_PAYLOAD_KEYS: frozenset[str] = frozenset({"schema_version", "api_id", "api_hash"})
_ALLOWED_ENVELOPE_KEYS: frozenset[str] = frozenset(
    {"format", "scope", "ciphertext_b64", "updated_at_utc"}
)
_FORBIDDEN_SECRET_KEYS: frozenset[str] = frozenset(
    {
        "otp",
        "otp_code",
        "phone",
        "phone_number",
        "phone_code_hash",
        "password",
        "2fa",
        "two_factor",
        "telethon_session",
        "session_string",
        "session",
        "auth_key",
        "bot_token",
        "token",
    }
)

_LOCK_REGISTRY_GUARD = threading.Lock()
_PATH_LOCKS: dict[Path, threading.RLock] = {}


def _get_inprocess_lock(target_path: Path) -> threading.RLock:
    resolved = target_path.resolve()
    with _LOCK_REGISTRY_GUARD:
        lock = _PATH_LOCKS.get(resolved)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[resolved] = lock
        return lock


def _wipe_bytearray(buffer: Optional[bytearray]) -> None:
    """Zero mutable credential buffers in memory on exit paths."""
    if buffer is None:
        return
    for idx in range(len(buffer)):
        buffer[idx] = 0


def _sanitize_error_detail(detail: str, extra_secrets: Sequence[str] = ()) -> str:
    cleaned = redact_sensitive_text(str(detail or "").strip(), extra_secrets=extra_secrets)
    return cleaned or "unexpected error"


class CredentialStoreStatus(str, Enum):
    """Inspection states for the DPAPI credential store."""

    MISSING = "missing"
    VALID = "valid"
    CORRUPT = "corrupt"
    UNSUPPORTED_VERSION = "unsupported_version"
    INVALID_SCHEMA = "invalid_schema"
    BACKEND_UNAVAILABLE = "backend_unavailable"


class CredentialProtectionError(RuntimeError):
    """
    Raised when DPAPI protection, decryption, schema verification, or atomic
    persistence fails.
    """

    def __init__(
        self,
        message: str,
        *,
        status: Optional[CredentialStoreStatus] = None,
    ) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class StoredCredentials:
    """Validated Telegram API credentials loaded from or saved to DPAPI storage."""

    api_id: int
    api_hash: str
    schema_version: int = CREDENTIAL_PAYLOAD_SCHEMA_VERSION
    updated_at_utc: Optional[str] = None

    def __repr__(self) -> str:
        return (
            "StoredCredentials(api_id=[REDACTED], api_hash=[REDACTED], "
            f"schema_version={self.schema_version!r}, updated_at_utc={self.updated_at_utc!r})"
        )

    def __str__(self) -> str:
        return self.__repr__()


@dataclass(frozen=True)
class CredentialLoadResult:
    """Non-raising inspection status returned by ``CredentialStore.inspect_status()``."""

    status: CredentialStoreStatus
    credentials: Optional[StoredCredentials] = None
    error_message: Optional[str] = None
    store_path: Optional[Path] = None


@runtime_checkable
class DpapiBackend(Protocol):
    """Protocol for injectable current-user DPAPI encryption backends."""

    def is_available(self) -> bool:
        """Return True when the backend can protect and unprotect secrets."""

    def protect(self, plaintext: bytes) -> bytes:
        """Encrypt UTF-8 credential payload bytes using current-user protection."""

    def unprotect(self, ciphertext: bytes) -> bytes:
        """Decrypt protected ciphertext bytes using current-user protection."""


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def _make_blob(raw: bytes) -> tuple[_DATA_BLOB, Optional[ctypes.Array[ctypes.c_char]]]:
    if not raw:
        return _DATA_BLOB(0, None), None
    buf = ctypes.create_string_buffer(raw, len(raw))
    blob = _DATA_BLOB(
        cbData=wintypes.DWORD(len(raw)),
        pbData=ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)),
    )
    return blob, buf


def _configure_win32_functions(crypt32: Any, kernel32: Any) -> None:
    """Configure explicit C signatures on native Win32 DPAPI and LocalFree ctypes callables."""
    blob_ptr = ctypes.POINTER(_DATA_BLOB)
    if isinstance(getattr(crypt32, "CryptProtectData", None), ctypes._CFuncPtr):
        crypt32.CryptProtectData.argtypes = [
            blob_ptr,
            wintypes.LPCWSTR,
            blob_ptr,
            wintypes.LPVOID,
            wintypes.LPVOID,
            wintypes.DWORD,
            blob_ptr,
        ]
        crypt32.CryptProtectData.restype = wintypes.BOOL
    if isinstance(getattr(crypt32, "CryptUnprotectData", None), ctypes._CFuncPtr):
        crypt32.CryptUnprotectData.argtypes = [
            blob_ptr,
            ctypes.POINTER(wintypes.LPWSTR),
            blob_ptr,
            wintypes.LPVOID,
            wintypes.LPVOID,
            wintypes.DWORD,
            blob_ptr,
        ]
        crypt32.CryptUnprotectData.restype = wintypes.BOOL
    if isinstance(getattr(kernel32, "LocalFree", None), ctypes._CFuncPtr):
        kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
        kernel32.LocalFree.restype = wintypes.HLOCAL


class WindowsDpapiBackend:
    """
    Windows DPAPI backend using stdlib ``ctypes`` against ``crypt32.dll`` and
    ``kernel32.dll``.

    Enforces current-user scope with ``CRYPTPROTECT_UI_FORBIDDEN`` and never sets
    ``CRYPTPROTECT_LOCAL_MACHINE``.
    """

    def __init__(
        self,
        *,
        crypt32: Any = None,
        kernel32: Any = None,
        platform_name: Optional[str] = None,
        entropy: Optional[bytes] = _DEFAULT_ENTROPY,
    ) -> None:
        self._crypt32 = crypt32
        self._kernel32 = kernel32
        self._platform_name = platform_name
        self._entropy = entropy
        self._libs_loaded = crypt32 is not None and kernel32 is not None
        self._load_error: Optional[str] = None

        if self._libs_loaded:
            try:
                _configure_win32_functions(self._crypt32, self._kernel32)
            except Exception as exc:
                self._load_error = _sanitize_error_detail(str(exc))

    def _active_platform(self) -> str:
        return sys.platform if self._platform_name is None else self._platform_name

    def _ensure_libs(self) -> tuple[Any, Any]:
        if self._active_platform() != "win32":
            raise CredentialProtectionError(
                "Windows DPAPI protection is unavailable on this operating system.",
                status=CredentialStoreStatus.BACKEND_UNAVAILABLE,
            )

        if self._load_error is not None:
            raise CredentialProtectionError(
                f"Windows DPAPI library initialization failed: {self._load_error}",
                status=CredentialStoreStatus.BACKEND_UNAVAILABLE,
            )

        if not self._libs_loaded:
            try:
                crypt32 = self._crypt32 or ctypes.WinDLL("crypt32", use_last_error=True)
                kernel32 = self._kernel32 or ctypes.WinDLL("kernel32", use_last_error=True)
                _configure_win32_functions(crypt32, kernel32)
            except OSError as exc:
                raise CredentialProtectionError(
                    f"Windows DPAPI libraries (crypt32/kernel32) could not be loaded: "
                    f"{_sanitize_error_detail(str(exc))}",
                    status=CredentialStoreStatus.BACKEND_UNAVAILABLE,
                ) from exc
            self._crypt32 = crypt32
            self._kernel32 = kernel32
            self._libs_loaded = True

        if not hasattr(self._crypt32, "CryptProtectData") or not hasattr(
            self._crypt32, "CryptUnprotectData"
        ) or not hasattr(self._kernel32, "LocalFree"):
            raise CredentialProtectionError(
                "Required Windows DPAPI functions (CryptProtectData/CryptUnprotectData/LocalFree) "
                "are unavailable.",
                status=CredentialStoreStatus.BACKEND_UNAVAILABLE,
            )

        return self._crypt32, self._kernel32

    def is_available(self) -> bool:
        try:
            self._ensure_libs()
            return True
        except CredentialProtectionError:
            return False

    def _free_native_blob(self, kernel32: Any, blob: _DATA_BLOB) -> None:
        if blob.pbData:
            try:
                kernel32.LocalFree(ctypes.cast(blob.pbData, wintypes.HLOCAL))
            except Exception:
                # Fallback if an injected test double expects direct pointer argument.
                try:
                    kernel32.LocalFree(blob.pbData)
                except Exception:
                    pass
            blob.pbData = None
            blob.cbData = 0

    def protect(self, plaintext: bytes) -> bytes:
        if not isinstance(plaintext, (bytes, bytearray)) or len(plaintext) == 0:
            raise CredentialProtectionError(
                "Cannot DPAPI-protect empty credential payload.",
                status=CredentialStoreStatus.INVALID_SCHEMA,
            )

        crypt32, kernel32 = self._ensure_libs()
        in_blob, _in_buf = _make_blob(bytes(plaintext))
        entropy_blob, _ent_buf = _make_blob(self._entropy or b"")
        out_blob = _DATA_BLOB()

        flags = CRYPTPROTECT_UI_FORBIDDEN  # CurrentUser only; never CRYPTPROTECT_LOCAL_MACHINE.
        try:
            ok = bool(
                crypt32.CryptProtectData(
                    ctypes.pointer(in_blob),
                    "UdemyLinkManagerTelegramCredentials",
                    ctypes.pointer(entropy_blob) if self._entropy else None,
                    None,
                    None,
                    flags,
                    ctypes.pointer(out_blob),
                )
            )
            if not ok:
                err_code = ctypes.get_last_error()
                raise CredentialProtectionError(
                    f"Windows DPAPI CryptProtectData failed (win32_error={err_code}).",
                    status=CredentialStoreStatus.BACKEND_UNAVAILABLE,
                )
            if not out_blob.pbData or out_blob.cbData <= 0:
                raise CredentialProtectionError(
                    "Windows DPAPI CryptProtectData returned an empty protected buffer.",
                    status=CredentialStoreStatus.CORRUPT,
                )
            return ctypes.string_at(out_blob.pbData, int(out_blob.cbData))
        finally:
            self._free_native_blob(kernel32, out_blob)

    def unprotect(self, ciphertext: bytes) -> bytes:
        if not isinstance(ciphertext, (bytes, bytearray)) or len(ciphertext) == 0:
            raise CredentialProtectionError(
                "Protected credential payload is empty or invalid.",
                status=CredentialStoreStatus.CORRUPT,
            )

        crypt32, kernel32 = self._ensure_libs()
        in_blob, _in_buf = _make_blob(bytes(ciphertext))
        entropy_blob, _ent_buf = _make_blob(self._entropy or b"")
        out_blob = _DATA_BLOB()

        flags = CRYPTPROTECT_UI_FORBIDDEN
        try:
            ok = bool(
                crypt32.CryptUnprotectData(
                    ctypes.pointer(in_blob),
                    None,
                    ctypes.pointer(entropy_blob) if self._entropy else None,
                    None,
                    None,
                    flags,
                    ctypes.pointer(out_blob),
                )
            )
            if not ok:
                err_code = ctypes.get_last_error()
                raise CredentialProtectionError(
                    "Windows DPAPI could not decrypt the credential store for the current "
                    f"Windows user (win32_error={err_code}).",
                    status=CredentialStoreStatus.CORRUPT,
                )
            if not out_blob.pbData or out_blob.cbData <= 0:
                raise CredentialProtectionError(
                    "Windows DPAPI CryptUnprotectData returned an empty payload.",
                    status=CredentialStoreStatus.CORRUPT,
                )
            return ctypes.string_at(out_blob.pbData, int(out_blob.cbData))
        finally:
            self._free_native_blob(kernel32, out_blob)


def default_credentials_store_path(runtime_paths: Optional[RuntimePaths] = None) -> Path:
    """Return canonical ``RUNTIME_PATHS.credentials_file`` without hardcoding paths."""
    resolved = runtime_paths if runtime_paths is not None else resolve_runtime_paths()
    return resolved.credentials_file


def _acquire_non_truncating_os_lock(
    lock_path: Path,
    timeout_seconds: float,
) -> Any:
    """Open ``lock_path`` without truncation and acquire an exclusive OS byte lock."""
    deadline = time.monotonic() + max(0.0, float(timeout_seconds))
    flags = os.O_CREAT | os.O_RDWR
    if hasattr(os, "O_NOINHERIT"):
        flags |= os.O_NOINHERIT

    while True:
        handle = None
        try:
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(lock_path), flags, 0o600)
            try:
                handle = os.fdopen(fd, "r+b", buffering=0)
            except Exception:
                os.close(fd)
                raise

            if sys.platform == "win32":
                import msvcrt

                os.lseek(handle.fileno(), 0, os.SEEK_SET)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

            os.lseek(handle.fileno(), 0, os.SEEK_SET)
            handle.truncate(0)
            handle.write(str(os.getpid()).encode("ascii"))
            handle.flush()
            return handle

        except OSError as exc:
            if handle is not None:
                try:
                    handle.close()
                except OSError:
                    pass
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CredentialProtectionError(
                    "Credential store lock is held by another writer; try again.",
                    status=CredentialStoreStatus.CORRUPT,
                ) from exc
            time.sleep(min(0.025, remaining))


def _release_os_lock(handle: Any, lock_path: Path) -> None:
    if handle is None:
        return
    if sys.platform == "win32":
        try:
            import msvcrt

            os.lseek(handle.fileno(), 0, os.SEEK_SET)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        try:
            handle.close()
        except OSError:
            pass
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass
    else:
        try:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            handle.close()
        except OSError:
            pass
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass


class CredentialStore:
    """
    Current-user DPAPI credential store with schema validation, non-truncating
    locking, and atomic ``os.replace`` persistence.
    """

    def __init__(
        self,
        store_path: Optional[Path] = None,
        *,
        backend: Optional[DpapiBackend] = None,
        runtime_paths: Optional[RuntimePaths] = None,
        lock_timeout_seconds: float = 2.0,
    ) -> None:
        self._store_path = (
            Path(store_path)
            if store_path is not None
            else default_credentials_store_path(runtime_paths)
        )
        self._backend: DpapiBackend = backend if backend is not None else WindowsDpapiBackend()
        self._lock_timeout_seconds = max(0.0, float(lock_timeout_seconds))

    @property
    def store_path(self) -> Path:
        return self._store_path

    @property
    def lock_path(self) -> Path:
        return self._store_path.with_name(f".{self._store_path.name}.lock")

    @contextmanager
    def _locked(self) -> Iterator[None]:
        thread_lock = _get_inprocess_lock(self._store_path)
        if self._lock_timeout_seconds <= 0:
            acquired_thread = thread_lock.acquire(blocking=False)
        else:
            acquired_thread = thread_lock.acquire(timeout=self._lock_timeout_seconds)
        if not acquired_thread:
            raise CredentialProtectionError(
                "Timed out waiting for in-process credential store lock."
            )
        os_handle = None
        try:
            os_handle = _acquire_non_truncating_os_lock(
                self.lock_path,
                timeout_seconds=self._lock_timeout_seconds,
            )
            yield
        finally:
            try:
                _release_os_lock(os_handle, self.lock_path)
            finally:
                thread_lock.release()

    def _serialize_payload(self, api_id: int, api_hash: str) -> bytearray:
        payload = {
            "schema_version": CREDENTIAL_PAYLOAD_SCHEMA_VERSION,
            "api_id": int(api_id),
            "api_hash": api_hash,
        }
        return bytearray(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))

    def _validate_and_unpack_payload(
        self,
        plaintext_bytes: bytes,
        *,
        updated_at_utc: Optional[str] = None,
        extra_secrets: Sequence[str] = (),
    ) -> StoredCredentials:
        buf = bytearray(plaintext_bytes)
        secret_candidates: list[str] = list(extra_secrets)
        try:
            try:
                text = buf.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise CredentialProtectionError(
                    "Protected credential payload is not valid UTF-8.",
                    status=CredentialStoreStatus.CORRUPT,
                ) from exc

            try:
                raw_obj = json.loads(text)
            except json.JSONDecodeError as exc:
                raise CredentialProtectionError(
                    "Protected credential payload is not valid JSON.",
                    status=CredentialStoreStatus.CORRUPT,
                ) from exc

            if not isinstance(raw_obj, dict):
                raise CredentialProtectionError(
                    "Protected credential payload must be a JSON object.",
                    status=CredentialStoreStatus.INVALID_SCHEMA,
                )

            raw_id_str = raw_obj.get("api_id")
            raw_hash_str = raw_obj.get("api_hash")
            if isinstance(raw_hash_str, str) and raw_hash_str:
                secret_candidates.append(raw_hash_str)
            if raw_id_str is not None:
                secret_candidates.append(str(raw_id_str))

            lower_keys = {str(k).strip().lower() for k in raw_obj.keys()}
            forbidden = lower_keys & _FORBIDDEN_SECRET_KEYS
            if forbidden:
                raise CredentialProtectionError(
                    "Protected credential payload contains disallowed secret keys.",
                    status=CredentialStoreStatus.INVALID_SCHEMA,
                )

            extra_keys = set(raw_obj.keys()) - _ALLOWED_PAYLOAD_KEYS
            missing_keys = _ALLOWED_PAYLOAD_KEYS - set(raw_obj.keys())
            if extra_keys or missing_keys:
                raise CredentialProtectionError(
                    "Protected credential payload schema mismatch.",
                    status=CredentialStoreStatus.INVALID_SCHEMA,
                )

            schema_version = raw_obj.get("schema_version")
            if isinstance(schema_version, bool) or not isinstance(schema_version, int):
                raise CredentialProtectionError(
                    "Protected credential payload has an invalid schema_version.",
                    status=CredentialStoreStatus.INVALID_SCHEMA,
                )
            if schema_version != CREDENTIAL_PAYLOAD_SCHEMA_VERSION:
                raise CredentialProtectionError(
                    f"Unsupported credential payload schema version: {schema_version}.",
                    status=CredentialStoreStatus.UNSUPPORTED_VERSION,
                )

            raw_id = raw_obj.get("api_id")
            raw_hash = raw_obj.get("api_hash")
            if isinstance(raw_id, bool) or not isinstance(raw_id, int) or not isinstance(raw_hash, str):
                raise CredentialProtectionError(
                    "Protected credential payload contains invalid credential types.",
                    status=CredentialStoreStatus.INVALID_SCHEMA,
                )

            try:
                valid_id, valid_hash = validate_telegram_credentials(raw_id, raw_hash)
            except TelegramConfigurationError as exc:
                raise CredentialProtectionError(
                    "Protected credential store contains invalid API credentials: "
                    f"{_sanitize_error_detail(str(exc), extra_secrets=secret_candidates)}",
                    status=CredentialStoreStatus.INVALID_SCHEMA,
                ) from exc

            return StoredCredentials(
                api_id=valid_id,
                api_hash=valid_hash,
                schema_version=schema_version,
                updated_at_utc=updated_at_utc,
            )
        finally:
            _wipe_bytearray(buf)

    def _parse_envelope(self, raw_text: str) -> tuple[bytes, Optional[str]]:
        try:
            envelope = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise CredentialProtectionError(
                "Credential store envelope is corrupt (invalid JSON).",
                status=CredentialStoreStatus.CORRUPT,
            ) from exc

        if not isinstance(envelope, dict):
            raise CredentialProtectionError(
                "Credential store envelope must be a JSON object.",
                status=CredentialStoreStatus.INVALID_SCHEMA,
            )

        unexpected = set(envelope.keys()) - _ALLOWED_ENVELOPE_KEYS
        if unexpected:
            raise CredentialProtectionError(
                "Credential store envelope contains unexpected fields.",
                status=CredentialStoreStatus.INVALID_SCHEMA,
            )

        fmt = envelope.get("format")
        if fmt != ENVELOPE_FORMAT:
            if not isinstance(fmt, str):
                raise CredentialProtectionError(
                    "Credential store envelope has an invalid format field.",
                    status=CredentialStoreStatus.INVALID_SCHEMA,
                )
            raise CredentialProtectionError(
                f"Unsupported credential store envelope format: {fmt!r}.",
                status=CredentialStoreStatus.UNSUPPORTED_VERSION,
            )

        scope = envelope.get("scope")
        if scope != DPAPI_SCOPE_CURRENT_USER:
            raise CredentialProtectionError(
                "Credential store envelope has an unsupported protection scope.",
                status=CredentialStoreStatus.INVALID_SCHEMA,
            )

        b64_cipher = envelope.get("ciphertext_b64")
        if not isinstance(b64_cipher, str) or not b64_cipher.strip():
            raise CredentialProtectionError(
                "Credential store envelope is missing ciphertext.",
                status=CredentialStoreStatus.INVALID_SCHEMA,
            )

        try:
            ciphertext = base64.b64decode(b64_cipher.encode("ascii"), validate=True)
        except (ValueError, UnicodeEncodeError, binascii.Error) as exc:
            raise CredentialProtectionError(
                "Credential store envelope ciphertext is not valid base64.",
                status=CredentialStoreStatus.CORRUPT,
            ) from exc

        if not ciphertext:
            raise CredentialProtectionError(
                "Credential store envelope ciphertext is empty.",
                status=CredentialStoreStatus.CORRUPT,
            )

        updated_at = envelope.get("updated_at_utc")
        if updated_at is not None and not isinstance(updated_at, str):
            raise CredentialProtectionError(
                "Credential store envelope has an invalid updated_at_utc value.",
                status=CredentialStoreStatus.INVALID_SCHEMA,
            )

        return ciphertext, updated_at

    def inspect_status(self) -> CredentialLoadResult:
        """
        Read, unprotect, and validate ``credentials.dpapi`` without raising and without
        modifying or deleting corrupt/missing store files.
        """
        if not self._store_path.exists():
            return CredentialLoadResult(
                status=CredentialStoreStatus.MISSING,
                credentials=None,
                error_message=None,
                store_path=self._store_path,
            )

        if self._store_path.is_dir():
            return CredentialLoadResult(
                status=CredentialStoreStatus.CORRUPT,
                credentials=None,
                error_message="Credential store path resolves to a directory instead of a file.",
                store_path=self._store_path,
            )

        try:
            raw_text = self._store_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return CredentialLoadResult(
                status=CredentialStoreStatus.CORRUPT,
                credentials=None,
                error_message=f"Could not read credential store: {_sanitize_error_detail(str(exc))}",
                store_path=self._store_path,
            )

        try:
            ciphertext, updated_at = self._parse_envelope(raw_text)
        except CredentialProtectionError as exc:
            return CredentialLoadResult(
                status=exc.status or CredentialStoreStatus.CORRUPT,
                credentials=None,
                error_message=str(exc),
                store_path=self._store_path,
            )

        if not self._backend.is_available():
            return CredentialLoadResult(
                status=CredentialStoreStatus.BACKEND_UNAVAILABLE,
                credentials=None,
                error_message="DPAPI protection backend is unavailable on this platform/session.",
                store_path=self._store_path,
            )

        try:
            plaintext = self._backend.unprotect(ciphertext)
        except CredentialProtectionError as exc:
            return CredentialLoadResult(
                status=exc.status or CredentialStoreStatus.CORRUPT,
                credentials=None,
                error_message=str(exc),
                store_path=self._store_path,
            )
        except Exception as exc:
            return CredentialLoadResult(
                status=CredentialStoreStatus.CORRUPT,
                credentials=None,
                error_message=f"Failed to unprotect credentials: {_sanitize_error_detail(str(exc))}",
                store_path=self._store_path,
            )

        try:
            creds = self._validate_and_unpack_payload(plaintext, updated_at_utc=updated_at)
        except CredentialProtectionError as exc:
            return CredentialLoadResult(
                status=exc.status or CredentialStoreStatus.INVALID_SCHEMA,
                credentials=None,
                error_message=str(exc),
                store_path=self._store_path,
            )

        return CredentialLoadResult(
            status=CredentialStoreStatus.VALID,
            credentials=creds,
            error_message=None,
            store_path=self._store_path,
        )

    def load_credentials(self) -> Optional[StoredCredentials]:
        """
        Load validated credentials if the store exists, returning ``None`` when absent.

        Raises ``CredentialProtectionError`` if the store is corrupt, uses an
        unsupported version/schema, or the DPAPI backend is unavailable. Never
        deletes or modifies existing files on failure.
        """
        result = self.inspect_status()
        if result.status == CredentialStoreStatus.MISSING:
            return None
        if result.status == CredentialStoreStatus.VALID and result.credentials is not None:
            return result.credentials
        raise CredentialProtectionError(
            result.error_message or f"Credential store unusable ({result.status.value}).",
            status=result.status,
        )

    def _write_envelope_atomically(self, envelope_bytes: bytes, extra_secrets: Sequence[str]) -> None:
        self._store_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self._store_path.with_name(
            f".{self._store_path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        )
        open_flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        if hasattr(os, "O_NOINHERIT"):
            open_flags |= os.O_NOINHERIT

        handle = None
        try:
            fd = os.open(str(tmp_path), open_flags, 0o600)
            try:
                handle = os.fdopen(fd, "wb")
            except Exception:
                os.close(fd)
                raise

            handle.write(envelope_bytes)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            handle = None

            try:
                os.chmod(str(tmp_path), 0o600)
            except OSError:
                pass

            os.replace(str(tmp_path), str(self._store_path))
        except Exception as exc:
            raise CredentialProtectionError(
                "Atomic credential store persistence failed: "
                f"{_sanitize_error_detail(str(exc), extra_secrets=extra_secrets)}",
                status=CredentialStoreStatus.CORRUPT,
            ) from exc
        finally:
            if handle is not None:
                try:
                    handle.close()
                except OSError:
                    pass
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass

    def save_credentials(self, api_id: Any, api_hash: Any) -> StoredCredentials:
        """
        Validate, DPAPI-protect, round-trip verify, lock, and atomically persist
        ``(api_id, api_hash)`` to ``credentials.dpapi``.

        Preserves any existing working credential file byte-for-byte on every failure path.
        """
        secret_hints = [str(api_hash) if api_hash is not None else "", str(api_id) if api_id is not None else ""]

        # 1. Validate credential structure before touching DPAPI or disk.
        try:
            valid_id, valid_hash = validate_telegram_credentials(api_id, api_hash)
        except TelegramConfigurationError as exc:
            raise TelegramConfigurationError(
                _sanitize_error_detail(str(exc), extra_secrets=secret_hints)
            ) from exc

        if not self._backend.is_available():
            raise CredentialProtectionError(
                "Windows DPAPI protection backend is unavailable; refusing plaintext storage.",
                status=CredentialStoreStatus.BACKEND_UNAVAILABLE,
            )

        # 2. Serialize and protect the new payload in memory.
        payload_buf = self._serialize_payload(valid_id, valid_hash)
        try:
            try:
                ciphertext = self._backend.protect(bytes(payload_buf))
            except CredentialProtectionError:
                raise
            except Exception as exc:
                raise CredentialProtectionError(
                    "DPAPI protection failed: "
                    f"{_sanitize_error_detail(str(exc), extra_secrets=[valid_hash, str(valid_id)])}",
                    status=CredentialStoreStatus.BACKEND_UNAVAILABLE,
                ) from exc
        finally:
            _wipe_bytearray(payload_buf)

        if not isinstance(ciphertext, (bytes, bytearray)) or len(ciphertext) == 0:
            raise CredentialProtectionError(
                "DPAPI backend returned an empty ciphertext buffer.",
                status=CredentialStoreStatus.CORRUPT,
            )
        cipher_bytes = bytes(ciphertext)

        # 3. Unprotect and verify round-trip integrity before modifying disk.
        try:
            unprotected = self._backend.unprotect(cipher_bytes)
        except CredentialProtectionError:
            raise
        except Exception as exc:
            raise CredentialProtectionError(
                "DPAPI verification unprotect failed: "
                f"{_sanitize_error_detail(str(exc), extra_secrets=[valid_hash, str(valid_id)])}",
                status=CredentialStoreStatus.CORRUPT,
            ) from exc

        updated_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        verified = self._validate_and_unpack_payload(
            unprotected,
            updated_at_utc=updated_at,
            extra_secrets=[valid_hash, str(valid_id)],
        )
        if verified.api_id != valid_id or verified.api_hash != valid_hash:
            raise CredentialProtectionError(
                "DPAPI round-trip verification failed: decrypted credentials did not match.",
                status=CredentialStoreStatus.CORRUPT,
            )

        envelope = {
            "format": ENVELOPE_FORMAT,
            "scope": DPAPI_SCOPE_CURRENT_USER,
            "ciphertext_b64": base64.b64encode(cipher_bytes).decode("ascii"),
            "updated_at_utc": updated_at,
        }
        envelope_bytes = json.dumps(envelope, indent=2, sort_keys=True).encode("utf-8")

        # 4–9. Non-truncating lock -> exclusive temp file -> flush & fsync -> os.replace -> cleanup.
        with self._locked():
            self._write_envelope_atomically(envelope_bytes, [valid_hash, str(valid_id)])

        logger.info("Saved DPAPI-protected Telegram credentials safely.")
        return verified

    def delete_credentials(self) -> bool:
        """
        Explicitly delete the protected credential store under lock.

        Returns True if an existing store file was deleted, False if already absent.
        """
        with self._locked():
            if not self._store_path.exists():
                return False
            try:
                self._store_path.unlink()
                logger.info("Deleted DPAPI-protected Telegram credential store explicitly.")
                return True
            except OSError as exc:
                raise CredentialProtectionError(
                    f"Failed to delete credential store: {_sanitize_error_detail(str(exc))}",
                    status=CredentialStoreStatus.CORRUPT,
                ) from exc


__all__ = [
    "CREDENTIAL_PAYLOAD_SCHEMA_VERSION",
    "CRYPTPROTECT_LOCAL_MACHINE",
    "CRYPTPROTECT_UI_FORBIDDEN",
    "CredentialLoadResult",
    "CredentialProtectionError",
    "CredentialStore",
    "CredentialStoreStatus",
    "DPAPI_SCOPE_CURRENT_USER",
    "DpapiBackend",
    "ENVELOPE_FORMAT",
    "StoredCredentials",
    "WindowsDpapiBackend",
    "default_credentials_store_path",
]
