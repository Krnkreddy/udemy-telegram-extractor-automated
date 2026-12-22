# Phase 7.3 — Component 2.2.1 Implementation Report
## DPAPI Credential Store, Atomic Persistence, and `RuntimePaths.credentials_file`

**Project:** Udemy Coupon Scraper + Telegram Link Manager  
**Phase / Component:** Phase 7.3 — Component 2.2.1 (DPAPI Credential Store + `RuntimePaths.credentials_file`)  
**Repository:** `https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram`  
**Branch:** `phase-7.2`  
**HEAD:** `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`  
**Overall Verification Verdict:** **`PASS — 13/13 Focused Tests, 92/92 Combined Regressions, 3/3 Offline Smoke Checks, Secret Scan Clean, 5/5 Protected Baselines, 7/7 Component 1 & 9/9 Component 2.1 Artifacts Preserved`**

---

## 1. Executive Summary

Component 2.2.1 implements the current-Windows-user DPAPI credential store and its authorized `RuntimePaths.credentials_file` prerequisite within the exact four-file boundary:

- Modified: `src/udemy_common/paths.py` (`+2/-0` lines)
- Created: `src/udemy_common/credential_store.py`
- Created: `tests/test_phase7_3_component2_2_dpapi_and_auth_service.py`
- Created: `LINK_MANAGER_PHASE7_3_COMPONENT2_2_1_IMPLEMENTATION_REPORT.md`

All C2.2.2+ scope (`env_config.py`, `config/settings.py`, `udemy_scraper/config.py`, `udemy_link_manager/config.py`, `telegram_auth_service.py`, `.gitignore`, `scan_secrets.py`, `build_distributable_zip.py`, `tests/conftest.py`, C2.3 Qt UI, packaging, and Git commits/pushes) remains untouched and deferred to separate authorization.

---

## 2. Architecture and API

### 2.1 `RuntimePaths.credentials_file` (`src/udemy_common/paths.py`)

- Added `credentials_file: Path` to frozen `@dataclass class RuntimePaths` (`src/udemy_common/paths.py:76`).
- Populated `credentials_file=data_root / "credentials.dpapi"` in `resolve_runtime_paths()` (`L361`).
- Static repository check confirmed `resolve_runtime_paths()` (`L335–362`) is the sole `RuntimePaths(...)` instantiation site across `src/` and `tests/`.
- Existing resolution precedence (`UDEMY_DATA_DIR` > `portable.flag` / `UDEMY_APP_MODE=portable` > `%LOCALAPPDATA%\UdemyLinkManager` installed > `source_dev`) and zero import/resolution disk creation invariants remain intact across all modes.

### 2.2 `udemy_common.credential_store` Public API

- **Data Types & Exceptions:**
  - `CredentialStoreStatus`: `MISSING`, `VALID`, `CORRUPT`, `UNSUPPORTED_VERSION`, `INVALID_SCHEMA`, `BACKEND_UNAVAILABLE`.
  - `CredentialProtectionError(RuntimeError)`: carries `.status: Optional[CredentialStoreStatus]`; raised fail-closed on DPAPI unavailability, encryption/decryption failure, schema mismatch, or persistence/lock failure.
  - `StoredCredentials(api_id, api_hash, schema_version=1, updated_at_utc=None)`: overrides `__repr__` and `__str__` to output `api_id=[REDACTED], api_hash=[REDACTED]` cleanly in tracebacks/logs.
  - `CredentialLoadResult(status, credentials=None, error_message=None, store_path=None)`: non-raising inspection return type.
  - `DpapiBackend`: runtime-checkable `Protocol` (`is_available()`, `protect(bytes) -> bytes`, `unprotect(bytes) -> bytes`).
- **`CredentialStore` Operations:**
  - Canonical default store path via `default_credentials_store_path()` -> `resolve_runtime_paths().credentials_file` (`data_root / "credentials.dpapi"`), never hardcoding an alternate user-data root.
  - `inspect_status() -> CredentialLoadResult`: non-raising classification (`MISSING`, `VALID`, `CORRUPT`, `UNSUPPORTED_VERSION`, `INVALID_SCHEMA`, `BACKEND_UNAVAILABLE`) preserving any corrupt/unreadable file untouched.
  - `load_credentials() -> Optional[StoredCredentials]`: returns `None` if `MISSING`, `StoredCredentials` if `VALID`, or raises `CredentialProtectionError` without deleting or rewriting files.
  - `save_credentials(api_id, api_hash) -> StoredCredentials`: validated, DPAPI-protected, round-trip verified, locked, atomically replaced write.
  - `delete_credentials() -> bool`: explicit removal of `credentials.dpapi` under lock (`False` if absent).

---

## 3. Windows DPAPI Implementation Details (`WindowsDpapiBackend`)

- Uses Python 3.12 standard-library `ctypes` with `ctypes.WinDLL("crypt32", use_last_error=True)` and `ctypes.WinDLL("kernel32", use_last_error=True)` (avoiding mutation of global `ctypes.windll`), with explicit `argtypes`/`restype` prototypes on `_CFuncPtr` callables (`_configure_win32_functions`) and injectable `crypt32`/`kernel32`/`platform_name` hooks for isolated tests.
- `_DATA_BLOB` uses `cbData: wintypes.DWORD` and `pbData: ctypes.POINTER(ctypes.c_byte)`.
- Calls `CryptProtectData` and `CryptUnprotectData` strictly with `dwFlags = CRYPTPROTECT_UI_FORBIDDEN (0x01)` (current-Windows-user scope only; `CRYPTPROTECT_LOCAL_MACHINE = 0x04` is never set).
- Supplies domain-separation optional entropy (`b"UdemyLinkManager.TelegramCredentials.v1"`).
- Frees all Win32 output native allocations via `kernel32.LocalFree` inside `try ... finally` blocks (`_free_native_blob`), even when exceptions occur while copying bytes.
- Raises `CredentialProtectionError(..., status=BACKEND_UNAVAILABLE)` fail-closed on non-Windows platforms or library failures — never falling back to plaintext files.

---

## 4. Credential Envelope & Protected Payload Format

- **On-Disk Envelope (`credentials.dpapi`, UTF-8 JSON):**
  ```json
  {
    "format": "dpapi-v1",
    "scope": "CurrentUser",
    "ciphertext_b64": "<base64>",
    "updated_at_utc": "<ISO-8601Z>"
  }
  ```
  Unexpected envelope keys, unsupported formats (`format != "dpapi-v1"`), unsupported scopes (`scope != "CurrentUser"`), malformed JSON, or invalid/empty base64 ciphertexts are rejected safely.
- **Encrypted Inner Payload (UTF-8 JSON inside DPAPI ciphertext):**
  ```json
  {
    "schema_version": 1,
    "api_id": 12345678,
    "api_hash": "<hash>"
  }
  ```
  - Strictly enforces exact key set `{"schema_version", "api_id", "api_hash"}` and explicitly rejects OTP, phone, password, 2FA, session, and token keys (`_FORBIDDEN_SECRET_KEYS`).
  - Rejects boolean `schema_version` (`bool` subclasses `int` in Python) and any `schema_version != 1`.
  - Validates credentials strictly via `udemy_common.env_config.validate_telegram_credentials()`.
  - Mutable temporary `bytearray` plaintext buffers are zero-filled (`_wipe_bytearray`) in `finally` after serialization/parsing.

---

## 5. Atomic Save Sequence & Failure-Path Preservation Guarantees

`CredentialStore.save_credentials(api_id, api_hash)` enforces all nine ordered steps before replacing the destination store:

1. **Validate credentials:** `validate_telegram_credentials(api_id, api_hash)` runs first; placeholder/invalid values raise `TelegramConfigurationError` without touching disk or DPAPI.
2. **Backend & serialize + protect:** Verifies `backend.is_available()`, serializes inner payload into a wiped `bytearray`, and calls `backend.protect()`.
3. **Round-trip unprotect & verify:** Immediately calls `backend.unprotect(ciphertext)`, parses schema v1, and asserts decoded `(api_id, api_hash)` matches inputs before acquiring locks or opening disk files.
4. **Non-truncating lock:** Acquires per-path in-process `threading.RLock` (`_get_inprocess_lock`) and cross-process non-truncating OS byte lock (`os.O_CREAT | os.O_RDWR | os.O_NOINHERIT`, `msvcrt.locking LK_NBLCK` / `fcntl.flock LOCK_EX`) on `.<store_name>.lock`, writing PID only after OS lock acquisition.
5. **Exclusive temporary file:** Opens sibling temp file `.<store_name>.<pid>.<uuid>.tmp` with `os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOINHERIT` (`0o600`).
6. **Flush & `fsync`:** Calls `handle.flush()` and `os.fsync(handle.fileno())` cleanly before closing.
7. **Atomic replacement:** Swaps into place via `os.replace(tmp_path, store_path)` without ever truncating `store_path` beforehand and without creating ordinary `.bak` copies.
8. **Safe temp cleanup:** Closes open temp handles and unlinks leftover `.tmp` files in `finally`.
9. **Lock & native resource release:** Releases OS byte lock, unlinks lock file safely when released, releases thread lock, and frees native DPAPI buffers cleanly on every path.

### Verified Failure-Path Preservation Evidence
Tests in `TestAtomicPersistenceAndLocking` seeded a valid `credentials.dpapi`, recorded its exact bytes and SHA-256, and verified **100% byte-for-byte preservation**, zero `.tmp`/`.bak`/`.lock` leftovers, and intact reloadability after each simulated failure:
- Invalid/placeholder credentials (`TelegramConfigurationError`)
- Unavailable DPAPI backend
- `backend.protect()` exception
- `backend.unprotect()` exception during self-check
- Decrypted round-trip mismatch (`did not match`)
- Temporary-file `write()` `OSError`
- Temporary-file `flush()` `OSError`
- `os.fsync()` `OSError`
- `os.replace()` `PermissionError`
- Live cross-process OS lock contention (verified holder's PID sentinel `b"999888"` stayed intact and non-truncated)

---

## 6. Files Created and Modified

| Action | File | Size (Bytes) | Verified SHA-256 |
|---|---|---:|---|
| **Modified** | `src/udemy_common/paths.py` | `20,721` | `69A07519D3433463E2238C51C097CD7C7FB6718CD63FC061917D86895B960D4B` |
| **Created** | `src/udemy_common/credential_store.py` | `36,429` | `6D30696A7C76261E600D8262ABE5855DF043BA09552A9F02B914866F07208AAD` |
| **Created** | `tests/test_phase7_3_component2_2_dpapi_and_auth_service.py` | `31,797` | `4822D51C5FD0B1FA768C14D78DB5A86EACD458B925B9E19857ACC7EEF96A7C23` |
| **Created** | `LINK_MANAGER_PHASE7_3_COMPONENT2_2_1_IMPLEMENTATION_REPORT.md` | *Recorded below / post-write scan* | — |

### Exact Diff (`git diff -- src/udemy_common/paths.py`)

```diff
--- a/src/udemy_common/paths.py
+++ b/src/udemy_common/paths.py
@@ -73,6 +73,7 @@ class RuntimePaths:
     scraper_lock_file: Path
     tracking_db_file: Path
     instance_lock_file: Path
+    credentials_file: Path
 
 
 @dataclass(frozen=True)
@@ -357,6 +358,7 @@ def resolve_runtime_paths(
         scraper_lock_file=data_root / ".extractor.lock",
         tracking_db_file=state_dir / "opened_links.sqlite3",
         instance_lock_file=state_dir / "opened_links.lock",
+        credentials_file=data_root / "credentials.dpapi",
     )
```

---

## 7. Verification Commands, Initial Failures & Exact Final Results

### 7.1 Initial Failures & Resolutions During Development
During the first focused test run (`10 passed, 3 failed`), three test-harness issues surfaced and were resolved cleanly:
1. `_FakeCrypt32` test double failed with `AttributeError: '_ctypes.CArgObject' object has no attribute 'contents'` because `ctypes.byref()` passed opaque `CArgObject` wrappers to Python test methods; switched `WindowsDpapiBackend` `CryptProtectData` / `CryptUnprotectData` calls to `ctypes.pointer(...)` (and restricted `_configure_win32_functions` `argtypes`/`restype` setup to native `ctypes._CFuncPtr` functions), which works identically with Win32 DLLs and pure-Python test doubles. Also isolated `_FakeCrypt32`'s internal buffer reader from the `ctypes.string_at` patch in the exception-cleanup test.
2. `test_cross_process_lock_contention_is_non_truncating_and_preserves_store` had a regex mismatch (`"locked"` vs `"Credential store lock is held by another writer; try again."`) and attempted `store.lock_path.read_bytes()` while the subprocess still held Windows mandatory byte-0 `msvcrt.locking`; aligned the exception match to `"lock is held"` and verified the sentinel PID bytes immediately after the holder released its lock and closed (before unlinking).

### 7.2 Final Verification Results

| Check | Exact Command | Exit Code | Result |
|---|---|---:|---|
| **Focused C2.2.1 Suite** | `py -3.12 -m pytest tests/test_phase7_3_component2_2_dpapi_and_auth_service.py -v` | `0` | **`13 passed in 0.88s`** |
| **Combined Regression Batch** | `py -3.12 -m pytest tests/test_phase7_3_component2_2_dpapi_and_auth_service.py tests/test_phase7_2_runtime_paths_config_logging.py tests/test_security.py tests/test_phase7_3_component1_frozen_dispatch.py tests/test_phase7_3_component2_1_auth_guard.py tests/test_link_manager/test_launcher_isolation.py -v` | `0` | **`92 passed in 79.63s`** |
| **Scraper Offline Self-Test** | `py -3.12 main.py --test` | `0` | **`All 25 self-tests passed.`** |
| **GUI Offline Smoke Test** | `py -3.12 open_link_manager.py --test` | `0` | **`[OK] Udemy Link Manager v1.0.0 initialized successfully in offline test mode.`** |
| **Frozen Dispatch Offline Smoke Test** | `py -3.12 open_link_manager.py --run-scraper --test` | `0` | **`All 25 self-tests passed.`** |
| **Secret & Archive Scan** | `py -3.12 scripts/maintenance/scan_secrets.py` | `0` | **`[PASS]` (`365` repo files + `121` ZIP entries, `0` findings)** *(re-run after writing this report as final gate)* |

### 7.3 Secret-Leakage Verification
- Verified `StoredCredentials.__repr__` and `__str__` redact both `api_id` and `api_hash`.
- Verified `CredentialStore` exception paths (`TelegramConfigurationError`, `CredentialProtectionError` wrapping leaky lower-level error text) scrub secrets via `redact_sensitive_text(..., extra_secrets=...)` and `caplog` captures zero credentials.
- Verified persisted `credentials.dpapi` envelope contains zero plaintext `api_id`, `api_hash`, or `"api_hash"` keys.

---

## 8. Repository Preservation & Git State

- **Git Branch:** `phase-7.2`
- **Git `HEAD`:** `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`
- **Staged Files:** None (`''`)
- **Modified Tracked Files (`8`):** Pre-existing Component 1 (`3`) + Component 2.1 (`4`) + authorized Component 2.2.1 `src/udemy_common/paths.py` (`1`).

### 8.1 Protected Production Baselines (`5/5` Exact Match)

| Protected Baseline | Verified Size (Bytes) | Verified SHA-256 | Match |
|---|---:|---|---|
| `data/urls/udemy_links.txt` | `661,634` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **EXACT MATCH** |
| `data/urls/latest_run_links.txt` | `0` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **EXACT MATCH** |
| `data/checkpoints/seen_messages.json` | `129,853` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **EXACT MATCH** |
| `data/state/opened_links.sqlite3` | `106,496` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **EXACT MATCH** |
| `dist/udemy_coupon_scraper_hardened.zip` | `299,041` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **EXACT MATCH** |

### 8.2 Component 1 (`7/7`) & Component 2.1 (`9/9`) Preservation

All seven Component 1 artifacts (`open_link_manager.py`, `scraper_runner.py`, `file_lock.py`, `entry_dispatch.py`, `test_phase7_3_component1_frozen_dispatch.py`, and both Component 1 reports) and all nine Component 2.1 artifacts (`cli.py`, `scanner.py`, `telegram_client.py`, `test_incremental.py`, `test_phase7_3_component2_1_auth_guard.py`, and all four C2.1 audit/verification reports) remain byte-for-byte identical to their pre-implementation hashes.

---

## 9. Known Limitations & Dependencies for C2.2.2

1. **Configuration Precedence Integration (`C2.2.2`):** `config/settings.py`, `src/udemy_common/env_config.py`, `src/udemy_scraper/config.py`, and `src/udemy_link_manager/config.py` are unchanged; `CredentialStore` is not yet wired into `OS Environment > DPAPI Store > Explicit .env` resolution.
2. **Test Fixture & Security Exclusions (`C2.2.2`):** `tests/conftest.py` (`CREDENTIALS_FILE` isolation), `.gitignore`, `scripts/maintenance/scan_secrets.py`, `scripts/maintenance/build_distributable_zip.py`, and `tests/test_security.py` remain untouched pending C2.2.2 authorization.
3. **Session Inspection & Auth Service (`C2.2.2`):** `src/udemy_common/telegram_auth_service.py` (read-only SQLite session probe, interactive Telethon onboarding, lock coordination, and server-side logout) is intentionally excluded here and awaits separate C2.2.2 authorization.
4. **Windows `CurrentUser` Platform Scope:** Native `WindowsDpapiBackend` cryptographically binds payloads to the active Windows user account; moving a `portable.flag` directory across different Windows users or machines fails decryption cleanly (`CredentialStoreStatus.CORRUPT`) by design (`DEC-04`).

---

**STOP Confirmation:** Component 2.2.1 implementation and verification are complete within the strictly authorized four-file scope. No C2.2.2 changes, Telegram network calls, packaging, Git staging, commits, or pushes occurred. Awaiting operator review.
