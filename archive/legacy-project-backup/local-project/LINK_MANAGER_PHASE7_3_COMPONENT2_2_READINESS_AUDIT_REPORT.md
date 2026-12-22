# Phase 7.3 — Component 2.2 Readiness Audit Report

**Project:** Udemy Coupon Scraper + Telegram Link Manager  
**Phase / Component:** Phase 7.3 — Component 2.2 (`DPAPI-Protected Credentials, Telegram Session Inspection, Logout and Authentication Service Foundation`)  
**Repository:** `https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram`  
**Branch:** `phase-7.2`  
**HEAD:** `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`  
**Operating Mode:** Strictly Read-Only Pre-Implementation Audit (Zero Edits to Source/Tests/Configs/Baselines/Prior Reports, Zero Test Execution, Zero Telegram Connections, Zero DPAPI Writes, Zero Git Mutations)  
**Executive Readiness Verdict:** **`READY WITH CONDITIONS`**

---

## 1. Executive Summary & Readiness Verdict

**Verdict: `READY WITH CONDITIONS`**

The codebase is architecturally well-positioned for bounded **Component 2.2** implementation (`credential_store.py`, `telegram_auth_service.py`, credential/config integration, security exclusions, and offline tests). All required platform and protocol primitives already exist with zero new third-party dependencies (`pyproject.toml:12–21`, `Telethon 1.45.0`, stdlib Windows `ctypes` DPAPI, `udemy_common.paths`, `udemy_common.env_config`, `udemy_common.logging_utils`), Component 1 and Component 2.1 implementations are intact and preserved, and backup/export pathways are already clean of session or credential leaks.

Implementation readiness is **`READY WITH CONDITIONS`** (rather than unqualified `READY`) because three concrete technical conditions must be enforced cleanly by Component 2.2 before execution:

1. **Pre-Env Resolution for Precedence (`config/settings.py:58`):** `config/settings.py` currently calls `load_env_explicit(ENV_FILE, override=False)` *before* reading `TELEGRAM_API_ID` / `TELEGRAM_API_HASH`. Because `load_env_explicit()` injects `.env` entries into `os.environ` (`udemy_common/env_config.py:53`), leaving it ahead of DPAPI lookup would mask `DPAPI > .env` precedence (`DEC-04`, `DEC-17`). Component 2.2 must capture OS environment values *first* or inspect `.env` non-mutatingly (`dotenv.dotenv_values`) so exact **`OS Environment > DPAPI Protected Store > Explicit .env`** precedence holds deterministically without breaking `TELEGRAM_CHANNEL` or Phase 7.2 env-precedence tests.
2. **Read-Only Session Inspection Without `SQLiteSession` / `TelegramClient` (`DEC-14`):** Direct inspection of installed `Telethon 1.45.0` (`telethon.sessions.sqlite.SQLiteSession.__init__`) confirms instantiating `SQLiteSession` or `TelegramClient` opens SQLite read-write, **creates** a missing `.session` file with empty schema, and executes `_upgrade_database()` on older versions. Session inspection in `telegram_auth_service.py` **must** use read-only URI `sqlite3.connect("file:...?mode=ro", uri=True)` + `PRAGMA query_only = ON`, never `SQLiteSession` or `TelegramClient`.
3. **Host Credential Store Test Isolation (`tests/conftest.py`):** In-process pytest fixtures in `tests/conftest.py` (`L28–76`) must isolate the DPAPI store path (`CREDENTIALS_FILE`) inside `tmp_path` so developer-machine `%LOCALAPPDATA%\UdemyLinkManager\credentials.dpapi` (or `source_dev/credentials.dpapi`) can never leak into unit tests.

All five protected production baselines, all seven Component 1 artifacts, and all nine Component 2.1 code/test/report artifacts were verified unchanged at audit start and audit close.

---

## 2. Authoritative Governance Baseline (`DEC-01` – `DEC-26`)

This audit treats the original Phase 7.3 `DEC-01` through `DEC-26` governance ledger as authoritative and immutable, specifically enforcing for Component 2.2:

- **`DEC-04`:** Windows DPAPI protection bound to `CurrentUser` (`CryptProtectData` / `CryptUnprotectData`, zero `CRYPTPROTECT_LOCAL_MACHINE`).
- **`DEC-05`:** Safe session recovery requiring explicit user confirmation (never silent destructive auto-deletion of recoverable sessions).
- **`DEC-06`:** Server-side Telethon logout (`client.log_out()`) before local `.session` removal; failed logout never deletes local `.session`.
- **`DEC-11`:** OTP and 2FA passwords held strictly in memory, never persisted or logged.
- **`DEC-13`:** Telethon session files and DPAPI credential stores excluded from ordinary backups, exports, distribution ZIPs, and Git.
- **`DEC-14`:** Strictly read-only session integrity inspection preserving recoverable sessions.
- **`DEC-15`:** Session and credential files reside in the resolved writable `DATA_ROOT` (`UDEMY_DATA_DIR` > `portable.flag` > `%LOCALAPPDATA%\UdemyLinkManager` > `source_dev`).
- **`DEC-16`:** Privacy-safe diagnostics and secret redaction across logs and error messages.
- **`DEC-17`:** DPAPI-protected API ID / API hash credential storage with non-crashing import semantics.
- **`DEC-18`:** Explicit credential update: validate before encrypt/replace, atomically swap, preserve existing working credentials on any failure.
- **`DEC-19`:** Shared single-operation authentication coordinator + OS file-lock protection against concurrent scraper execution (`file_lock.py`).
- **`DEC-21`:** Offline-first mocked test suite (`_FakeAsyncClient`, injectable DPAPI backend, temporary paths).
- **`DEC-22`, `DEC-23`, `DEC-25`:** Bounded sequential delivery (`C2.2` only; no `C2.3` Qt UI or `C2.1` regressions; separate publication/component authorizations).

---

## 3. Audit Area Findings

### 3.A Existing Credential Architecture (`config/settings.py`, `env_config.py`, `paths.py`, `logging_utils.py`)

| Check | Verified Current State | Source References |
|---|---|---|
| **Credential origin** | Resolved at import in `config/settings.py`: resolves `RUNTIME_PATHS`, calls `load_env_explicit(ENV_FILE, override=False)`, parses `os.getenv("TELEGRAM_API_ID")` and `os.getenv("TELEGRAM_API_HASH")` lazily without crashing on placeholders, and re-exports via `udemy_scraper/config.py`. | `config/settings.py:43–71`, `src/udemy_scraper/config.py:18–98`, `src/udemy_common/env_config.py:36–100` |
| **Memory residency** | Stored in module globals (`API_ID`, `API_HASH`) and optionally `os.environ` (via `.env` injection). Passed into `cli.main()`, `connect()`, and `scanner.py`. | `config/settings.py:65–71`, `src/udemy_scraper/cli.py:202–235` |
| **Disk writes** | Code never auto-writes `.env` or any credential file. `.env.example` contains safe placeholders only. | `.env.example:1–7`, `src/udemy_common/env_config.py:36–54` |
| **Logs / exceptions / exports** | `validate_telegram_credentials()` never echoes API ID or hash values. `logging_utils.redact_sensitive_text()`, `SecretRedactingFilter`, and `RedactingFormatter` scrub tokens, international phone numbers, JSON/KV secrets, OTPs, and `_SENSITIVE_ENV_KEYS` from `os.environ`. Export/backup modules (`export_service.py`, `analytics_*`, `backup_manager.py`, `tracking_db.py`) never inspect credentials or sessions. | `src/udemy_common/env_config.py:102–181`, `src/udemy_common/logging_utils.py:27–128`, `src/udemy_scraper/backup_manager.py:123–128` |
| **Secret redaction nuance for DPAPI** | `logging_utils.py:90–94` pulls secret values from `os.environ` (`_SENSITIVE_ENV_KEYS`). Once `TELEGRAM_API_HASH` lives in `credentials.dpapi` rather than `os.environ`, callers sanitizing untrusted error strings should pass loaded secrets via `extra_secrets` and never embed credentials in exceptions/logs. | `src/udemy_common/logging_utils.py:90–103` |
| **`OS env > DPAPI > .env` support** | **Blocked unless fixed in C2.2:** `load_env_explicit(ENV_FILE, override=False)` at `config/settings.py:58` writes `.env` into `os.environ` before credential checks, making `.env` indistinguishable from OS env and breaking `DPAPI > .env`. | `config/settings.py:58–71`, `src/udemy_common/env_config.py:53` |
| **Backward compatibility (`C2.1` & `Phase 7.2`)** | `cli.py` and Phase 7.2 tests rely on `config.settings` / `udemy_scraper.config` exposing `API_ID`, `API_ID_ERROR`, `API_HASH`, `API_HASH_ERROR`, `CHANNEL`, `ENV_FILE` cleanly on import and preserving `load_env_explicit()`. Must be preserved 100%. | `tests/test_phase7_2_runtime_paths_config_logging.py:360–494`, `tests/test_phase7_3_component2_1_auth_guard.py:280–360` |

**Recommended Deterministic Precedence & Corruption Edge-Case Handling:**
- Capture OS-provided values (`os_api_id`, `os_api_hash`) *before* `.env` processing (or read `.env` non-mutatingly with `dotenv.dotenv_values(ENV_FILE)` for Telegram credentials while calling `load_env_explicit` or populating non-credential env keys such as `TELEGRAM_CHANNEL`).
- Evaluate precedence cleanly per tier:
  1. **OS Environment:** If `TELEGRAM_API_ID` or `TELEGRAM_API_HASH` is set in the pre-`.env` process environment, OS Env wins cleanly (allowing headless CI/test overrides cleanly even if `credentials.dpapi` exists or is corrupt).
  2. **DPAPI Protected Store (`credentials.dpapi`):** If present on disk:
     - Decrypts and validates cleanly -> active pair `(api_id, api_hash)` wins over `.env` without polluting `os.environ`.
     - Corrupt, tampered, invalid schema, or wrong-Windows-user DPAPI failure -> **must NOT crash `import config.settings`** (breaking `--test` / CLI import); instead set `API_ID = 0`, `API_HASH = ""`, `API_ID_ERROR = "protected_store_error"`, `API_HASH_ERROR = "protected_store_error"`, `CREDENTIAL_STORE_ERROR = <sanitized reason>` so `validate_telegram_credentials()` fails safely at point of use (`TelegramConfigurationError` -> `cli.main()` exit `10`) and C2.3 GUI prompts recovery without silently masking store corruption behind stale `.env` values.
  3. **Explicit `.env` (`ENV_FILE`):** Used when neither OS env override nor `credentials.dpapi` supplies Telegram credentials.

---

### 3.B DPAPI Feasibility and Design (`src/udemy_common/credential_store.py`)

- **Windows Integration (`Zero New Dependencies`):** Use Python 3.12 stdlib `ctypes` (`ctypes.windll.crypt32.CryptProtectData`, `CryptUnprotectData`, `ctypes.windll.kernel32.LocalFree`, `DATA_BLOB` with `cbData: wintypes.DWORD`, `pbData: ctypes.POINTER(ctypes.c_byte)`). A prior verified Python 3.12 probe in `LINK_MANAGER_PHASE7_3_COMPONENT2_READINESS_AUDIT_REPORT.md` (§6.1) confirmed roundtrip `crypt32` execution without external packages.
- **Current-User Semantics (`DEC-04`):** Set `dwFlags = CRYPTPROTECT_UI_FORBIDDEN (0x01)` only — omit `CRYPTPROTECT_LOCAL_MACHINE (0x04)` so cryptographic protection is strictly bound to the current Windows user SID/profile and never blocks waiting on Win32 UI dialogs. Free all Win32-allocated `pbData` pointers inside `try ... finally` using `LocalFree`. Keep optional entropy (`b"UdemyLinkManager.TelegramCredentials.v1"`) constant and versioned cleanly in docs.
- **Serialization & Versioning:**
  - **Protected JSON payload (encrypted bytes):** `{"schema_version": 1, "api_id": <int>, "api_hash": "<str>"}`. Validate integer/string types and reject unknown `schema_version != 1` fail-closed with `CredentialProtectionError`.
  - **On-disk envelope (`credentials.dpapi`):** `{"format": "dpapi-v1", "scope": "CurrentUser", "ciphertext_b64": "<base64>", "updated_at_utc": "<ISO-8601Z>"}` — **never** store raw API ID, API hash, phone, OTP, or 2FA secrets in envelope metadata.
- **Storage Location & Permissions:** `RUNTIME_PATHS.credentials_file` (`DATA_ROOT / "credentials.dpapi"`). Honors `UDEMY_DATA_DIR`, `portable.flag`, `installed` (`%LOCALAPPDATA%\UdemyLinkManager`), and `source_dev`. Best-effort restrictive file permissions (`0o600` POSIX; Windows inherits private per-user `%LOCALAPPDATA%` ACL + cryptographic CurrentUser DPAPI binding — note NTFS inheritance warning for `portable.flag` removable drives where anyone can read file bytes, which DPAPI CurrentUser encryption still protects cryptographically).
- **Atomic File Replacement:** Write encrypted UTF-8 envelope to sibling temporary file (`credentials.dpapi.<uuid>.tmp`) created exclusively (`os.O_CREAT | os.O_EXCL | os.O_WRONLY`), `flush()`, `os.fsync(fd)`, close handle cleanly, then `os.replace(tmp_path, target_path)`. Clean up leftover temp files in `except` blocks.
- **Failure, Corruption & Cross-Account / Cross-Machine Scenarios:**
  - Missing store -> cleanly report unconfigured (`exists=False`), zero error.
  - Corrupt JSON / bad base64 / truncated ciphertext / different Windows user profile or different Windows machine -> `CryptUnprotectData` fails -> raise `CredentialProtectionError` with actionable, secret-free recovery message; **never auto-delete `credentials.dpapi`** and never fall back silently to plaintext credential files.
  - Non-Windows platform or missing `crypt32` -> raise `CredentialProtectionError` fail-closed.
- **Offline Testability (`DEC-21`):** Expose an explicit injectable `DpapiBackend` protocol (`protect(bytes) -> bytes`, `unprotect(bytes) -> bytes`) defaulting to `WindowsDpapiBackend`, allowing deterministic tests for success, `CryptProtectData` failure, `CryptUnprotectData` failure, platform unavailability, and tampered envelopes without mutating real OS credentials or requiring interactive Windows logons.

---

### 3.C Credential Update Lifecycle (`DEC-18`)

1. User supplies candidate `(api_id, api_hash)` to `CredentialStore.save_credentials(...)` (or update coordinator).
2. **Pre-Validation:** Validate via `validate_telegram_credentials()` before opening temp files or touching existing `credentials.dpapi`. Invalid/placeholder inputs abort immediately cleanly (`TelegramConfigurationError`).
3. **Intact Working Store During Verification:** Serialize v1 JSON -> call `dpapi.protect(payload_bytes)` -> immediately run in-memory self-check `dpapi.unprotect(cipher_bytes)` and compare roundtripped `(api_id, api_hash)`. Existing `credentials.dpapi` on disk remains untouched throughout.
4. **Atomic Persist:** Guard write sequence with in-process `threading.RLock()` and advisory/OS sibling lock file (e.g., `.credentials.lock` with non-truncating OS byte lock `msvcrt`/`fcntl`), write temp file + `flush` + `os.fsync` + `os.replace(tmp_path, target_path)`.
5. **Post-Persist Activation:** Only after `os.replace()` succeeds are updated credentials surfaced to callers (`TelegramAuthService` resolves dynamically from `CredentialStore`; child CLI processes freshly read `credentials.dpapi` on import).
6. **Concurrency & Rollback Invariant:** On validation failure, DPAPI failure, disk-full `OSError`, or `os.replace()` `PermissionError`, temporary files are deleted cleanly and the prior `credentials.dpapi` remains byte-for-byte intact and immediately usable. Note: optional live preflight credential validation (e.g., `TelegramAuthService` validating against Telegram if desired by caller/C2.3) can run *prior* to invoking `CredentialStore.save_credentials(...)` without breaking C2.2's offline atomic save contract.

---

### 3.D Telegram Session Inspection (`DEC-05`, `DEC-13`, `DEC-14`, `DEC-15`)

Direct inspection of installed `Telethon 1.45.0` (`telethon/sessions/sqlite.py`) reveals:
- Session path resolution: `RUNTIME_PATHS.session_file_stem` (`DATA_ROOT / "sessions" / "udemy_session"`) + `EXTENSION = ".session"`. Sidecar files may include `.session-journal`, `.session-wal`, `.session-shm`.
- **`SQLiteSession.__init__` side-effect risk (Verified Fact):** `SQLiteSession(session_id)` executes `self._cursor()` read-write, creates a new `.session` file on disk if missing (`_create_table` for `version`, `sessions`, `entities`, `sent_files`, `update_state`, inserts `CURRENT_VERSION = 8`), and runs `_upgrade_database()` if `version < 8`. **Therefore, inspection MUST NEVER instantiate `SQLiteSession` or `TelegramClient`.**

**Read-Only Inspection Architecture:**
1. Check `session_path = session_stem.with_suffix(".session")` (or `Path(f"{session_stem}.session")`): if absent -> return `SessionHealthState.MISSING` without creating `sessions/` or any `.session` file.
2. If regular file exists with `st_size == 0` -> return `SessionHealthState.CORRUPT` (`empty 0-byte session file`) without deleting/overwriting (`DEC-14`, `DEC-05`).
3. If `st_size > 0`: open strictly read-only via `sqlite3.connect(f"file:{session_path.resolve().as_posix()}?mode=ro", uri=True, timeout=0.5)` and `PRAGMA query_only = ON;` (note: if `-wal` exists on an unclosed/crashed external process, inspect safely without `immutable=1` modifying anything, catching `sqlite3.OperationalError`/`DatabaseError` cleanly).
4. Run `PRAGMA quick_check;`, check table list against required Telethon tables (`version`, `sessions`, `entities`, `sent_files`, `update_state`), read `version` integer cleanly, and query `sessions` row presence + `auth_key` non-empty check **boolean/length only** (`auth_key` raw bytes are never retained, returned, or logged).
5. Classify local inspection outcomes:
   - `MISSING` (file does not exist — ready for clean login).
   - `UNINITIALIZED` (valid SQLite Telethon schema `version >= 1`, `sessions` row absent or `auth_key` empty `b''`).
   - `LOCAL_VALID` / `READY_FOR_CHECK` (valid SQLite structure + non-empty `auth_key`).
   - `CORRUPT` (invalid SQLite header, failed `quick_check`, missing core tables, 0 bytes, or unsupported future version).
6. **Online Authorization Distinguishability (Explicit Online Phase Only):**
   - Authorized + `get_me()` -> `AUTHORIZED` (masked user metadata only; no raw phone/session logged).
   - `is_user_authorized() == False` -> `UNAUTHORIZED`.
   - `AuthKeyUnregisteredError`, `AuthKeyDuplicatedError`, `SessionRevokedError`, `UserDeactivatedBanError` -> `REVOKED_OR_EXPIRED` (recoverable only via explicit user confirmation per `DEC-05`).
   - `ApiIdInvalidError` -> `INVALID_CREDENTIALS`.
7. **Lock & Backup/Export Protection:** Before any session-mutating operation (connect for auth/verify, logout, or confirmed corrupt-session cleanup), acquire an OS lock on `RUNTIME_PATHS.scraper_lock_file` (`.extractor.lock`) cleanly (see §3.E below for the critical `_lock_handle` design nuance) so GUI auth and a running CLI scraper never contend on `udemy_session.session`. Ordinary backups (`backup_manager.py`, `tracking_db.backup_database()`) and exports exclude `sessions/` and `.session*`. *(Only `paths.copy_data_root_non_destructive` touches `sessions/*.session` during explicit opt-in data-root relocation under `DEC-15`.)*

---

### 3.E Logout and Authentication Service (`src/udemy_common/telegram_auth_service.py`)

Direct inspection of `Telethon 1.45.0` `AuthMethods.log_out()` (`telethon/client/auth.py`), `SQLiteSession.delete()`, `send_code_request()`, `sign_in()`, and `UserMethods.is_user_authorized()` establishes exact behavioral requirements:

1. **Server-Side Logout & Exact Failure Semantics (`DEC-06`):**
   - In Telethon `1.45.0`, `await client.log_out()` sends `functions.auth.LogOutRequest()`:
     - On `errors.RPCError` (including offline-rejected/revoked server errors), Telethon catches `RPCError` internally, returns `False`, **does NOT disconnect `client`**, and **does NOT call `self.session.delete()`**.
     - On transport/network error (`ConnectionError`, `OSError`, `asyncio.TimeoutError`), `client.log_out()` **raises** and leaves `client` connected / session intact.
     - Only when `LogOutRequest()` succeeds does Telethon run `await self.disconnect()`, `self.session.delete()`, and set `self.session = None`, returning `True`.
   - Furthermore, `SQLiteSession.delete()` calls **only** `os.remove(self.filename)`, leaving potential SQLite sidecar files (`.session-journal`, `.session-wal`, `.session-shm`) untouched.
   - **Required `telegram_auth_service.py` Logout Behavior:**
     1. Inspect session first; if missing, report clean already-logged-out state without errors.
     2. Acquire non-blocking `.extractor.lock` coordination cleanly; if scraper holds `.extractor.lock`, abort immediately (`scraper_busy`) without touching session.
     3. Resolve valid API credentials dynamically (`CredentialStore` / `resolve_telegram_credentials()`). If credentials are missing/invalid, fail safely without deleting local `.session` automatically (server revocation cannot occur without API credentials; C2.3 UI can handle confirmed local reset separately if desired per `DEC-05`).
     4. Connect non-interactively using single-client lifecycle (`try ... finally: await _safe_disconnect(client)`), call `logged_out = await client.log_out()`:
        - **Only if `logged_out is True`:** confirm client disconnect, then safely unlink any residual `<session>.session`, `.session-journal`, `.session-wal`, `.session-shm` files cleanly (`missing_ok` + explicit warning if Windows handle locks temporarily).
        - **If `logged_out is False` OR an exception (`ConnectionError`, `OSError`, `TimeoutError`, `RPCError`, etc.) occurs:** **preserve `.session` untouched on disk**, always disconnect `client` in `finally`, and return structured failure (`server_revoked=False`, `local_deleted=False`, `recoverable=True`) so the user can retry when online or choose explicit confirmed reset.
2. **Duplicate Auth Prevention & Lock Coordination (`DEC-19`):**
   - Protect service operations with an `asyncio.Lock` / explicit service state machine (`IDLE`, `INSPECTING`, `CHECKING_ONLINE`, `CODE_SENT`, `AWAITING_2FA`, `AUTHENTICATING`, `LOGGING_OUT`) rejecting overlapping auth/logout attempts immediately (`AuthOperationInProgressError`).
   - **Critical `file_lock._lock_handle` Nuance (`src/udemy_scraper/file_lock.py:39`):** `file_lock.py` tracks `_lock_handle` as a single module global. Rather than calling `file_lock.acquire_lock()` globally from `telegram_auth_service.py` (which could share/reset `_lock_handle` unexpectedly across test/in-process boundaries), `telegram_auth_service.py` should use a local context manager (`SessionOperationLock(lock_file)`) implementing the exact Component 1 non-truncating OS byte-lock protocol (`os.open(O_CREAT | O_RDWR | O_NOINHERIT)`, `msvcrt.locking(..., LK_NBLCK, 1)` / `fcntl.flock(..., LOCK_EX | LOCK_NB)`, write PID only after acquiring lock, release + close + unlink cleanly in `finally`), which remains 100% interoperable with `file_lock.py` and `scraper_runner.check_external_scraper_lock()`.
3. **Interactive Onboarding Flow (`send_code_request` -> `sign_in` -> optional 2FA -> reconnect/cancel):**
   - Qt-free pure async methods taking injectable `client_factory` (`Callable[[str, int, str], Any]`), suitable for offline mocked tests and later C2.3 `TelegramAuthCoordinator` (`QThread`) orchestration:
     - `start_phone_auth(phone)`: validate non-empty phone, connect with retries (`DEC-09`), handle `FloodWaitError` (`DEC-10`, exposing `seconds`), `PhoneNumberInvalidError`, `PhoneNumberBannedError`, `ApiIdInvalidError`, request code via `client.send_code_request(phone)`, persist `(phone, phone_code_hash)` **in memory only** (`DEC-11`), disconnect transient client cleanly in `finally`.
     - `submit_otp(code)` / `submit_2fa_password(password)`: clear OTP/password parameters cleanly from memory (`DEC-11`), reconnect cleanly using in-memory `phone_code_hash`, run `client.sign_in(phone=..., code=..., phone_code_hash=...)`, handle `PhoneCodeInvalidError`, `PhoneCodeExpiredError`, `SessionPasswordNeededError` (transitioning cleanly to `AWAITING_2FA` state without wiping `phone`), `PasswordHashInvalidError`, `FloodWaitError`, and verify authorization + `get_me()` summary cleanly before returning.
     - `cancel_auth()`: safely clear in-memory `phone` / `phone_code_hash` challenge state and ensure any active owned client disconnects cleanly (`DEC-12`).
     - Re-use single client within an operation (never creating 2 active connections for one step) and always run `_safe_disconnect(client)` in `finally`.

---

### 3.F Security Exclusions Audit (`.gitignore`, `scan_secrets.py`, `build_distributable_zip.py`, Backups/Exports)

| Exclusion Layer | Already Excluded (Verified) | Missing Exclusions Required in C2.2 | References |
|---|---|---|---|
| **`.gitignore`** | `.env`, `*.session`, `*.session-journal`, `data/`, `sessions/`, `backups/`, `*.tmp`, `*.bak`, `logs/`, `*.lock` | Add `credentials.dpapi`, `*.dpapi`, `*.dpapi.*`, `*.session-wal`, `*.session-shm`, `.credentials.lock` | `.gitignore:1–66` |
| **`scripts/maintenance/build_distributable_zip.py`** | `.env`, `*.session`, `*.session-journal`, `*.log`, `*.tmp`, `*.bak`, `backups/`, `.extractor.lock`, `opened_links.lock` | Add `"credentials.dpapi"`, `".credentials.lock"` to `EXCLUDE_FILE_NAMES`; `".dpapi"`, `".session-wal"`, `".session-shm"` to `EXCLUDE_SUFFIXES`; plus `".dpapi" in fname.lower()` guard so `foo.dpapi.bak`/`.dpapi.*` can never sneak in. | `scripts/maintenance/build_distributable_zip.py:36–89` |
| **`scripts/maintenance/scan_secrets.py`** | `.env`, `.session`, `.session-journal`, `.tmp`, `.sqlite3*` in `scan_zip_archive()` (`L322–345`); text rules `TELEGRAM_BOT_TOKEN`, `EXPLICIT_API_ID_ASSIGNMENT`, `EXPLICIT_CREDENTIAL_ASSIGNMENT`, `ENV_SECRET_ASSIGNMENT` | Add `"credentials.dpapi"`, `".credentials.lock"` to `prohibited_names`; `".dpapi"`, `".dpapi.bak"`, `".session-wal"`, `".session-shm"` to `prohibited_suffixes`; plus explicit `".dpapi" in path_obj.name.lower()` rule in `scan_zip_archive()` so `credentials.dpapi` / `*.dpapi.*` fail ZIP audit cleanly. Keep `scan_repository()` compatible with existing clean-repo test (`tests/test_security.py:78–85`) and documentation examples. | `scripts/maintenance/scan_secrets.py:74–119, 322–385`, `tests/test_security.py:78–193` |
| **Backups & Exports** | `backup_manager.py` backs up only `SEEN_FILE`, `seen_messages_backup.json`, `OUTPUT_FILE`. `tracking_db.backup_database()` uses SQLite online backup of `opened_links.sqlite3` only. `export_service.py` and `analytics_*_export_service.py` write link/KPI snapshots only. | None missing — verified clean of `.session`, `.env`, and `.dpapi`. Preserve read-only/exclusion guarantees. | `src/udemy_scraper/backup_manager.py:123–127`, `src/udemy_link_manager/database/tracking_db.py:649–687`, `src/udemy_link_manager/services/export_service.py:18–72` |
| **GUI Runner Redaction Parity** | `logging_utils.redact_sensitive_text()` scrubs phone, OTP, JSON, KV, bot token, env keys. `scraper_runner.redact_secrets()` lacks phone, OTP, and JSON patterns. | Defer modifying `scraper_runner.py` to C2.3 (or reuse `logging_utils` cleanly) so Component 1 `scraper_runner.py` stays untouched during C2.2. | `src/udemy_common/logging_utils.py:51–104`, `src/udemy_link_manager/services/scraper_runner.py:44–102` |

---

## 4. Exact File Impact Inventory

| File | Current Responsibility | Proposed C2.2 Modification | Reason | Risk | Dependencies | Strictly Necessary for C2.2? |
|---|---|---|---|---|---|---|
| `src/udemy_common/credential_store.py` *(NEW)* | — | Implement `CredentialStore`, `WindowsDpapiBackend`, injectable `DpapiBackend`, `CredentialProtectionError`, atomic temp+`fsync`+`os.replace`, v1 DPAPI envelope encrypt/decrypt, `.credentials.lock` concurrency guard | Core `DEC-04`, `DEC-17`, `DEC-18` DPAPI credential foundation | Medium | `ctypes`, `udemy_common.env_config`, `udemy_common.paths` | **YES** |
| `src/udemy_common/telegram_auth_service.py` *(NEW)* | — | Implement read-only SQLite session inspector, `TelegramAuthService` (`inspect_session`, `check_connection`, `start_phone_auth`, `submit_otp`, `submit_2fa`, `cancel_auth`, `logout`), `SessionOperationLock`, Telethon error mapping, retry backoff, `FloodWait` | Core `DEC-05`, `DEC-06`, `DEC-09`–`DEC-12`, `DEC-14`, `DEC-19` headless service foundation | Medium | `telethon 1.45.0`, `credential_store`, `logging_utils`, `paths` | **YES** |
| `tests/test_phase7_3_component2_2_dpapi_and_auth_service.py` *(NEW)* | — | Offline test suite covering DPAPI mock/native-Win32 roundtrip, failures, precedence, atomic replacement, session states, logout safety, lock contention, exclusions | Mandatory offline acceptance gate (`DEC-21`) | Low | `pytest`, mocks, `credential_store`, `telegram_auth_service` | **YES** |
| `src/udemy_common/paths.py` | Unified runtime path resolution (`RuntimePaths`) | Add `credentials_file: Path` (`data_root / "credentials.dpapi"`) to `RuntimePaths` & `resolve_runtime_paths()` (`no` other callers instantiate `RuntimePaths()` directly) | Single source of truth across `UDEMY_DATA_DIR`, `portable.flag`, `installed`, `source_dev` | Low | Stdlib only (`No Qt / Telethon`) | **YES** *(recommended canonical path anchor)* |
| `src/udemy_common/env_config.py` | `.env` loader & API ID/Hash parsers/validators | Add non-mutating `read_env_file_values(env_file)` + `resolve_telegram_credentials()` (`OS Env > DPAPI > .env`) + actionable `protected_store_error` reason in `validate_telegram_credentials()` | Enforce `OS Env > DPAPI > .env` safely without import-time crashes on corrupt DPAPI | Low-Med | `python-dotenv`, `credential_store` (optional/callback) | **YES** |
| `config/settings.py` | Resolves runtime paths, loads `.env`, sets `API_ID`, `API_HASH`, errors | Resolve OS env pre-`.env`, use unified `resolve_telegram_credentials()` + `CREDENTIALS_FILE`, export `CREDENTIAL_STORE_ERROR`, preserve `CHANNEL` & all existing symbols | Prevent `.env` env mutation from masking DPAPI store (`L58`) while preserving Phase 7.2/C2.1 API | Medium | `udemy_common.paths`, `env_config`, `credential_store` | **YES** |
| `src/udemy_scraper/config.py` | Re-exports `config.settings` | Re-export `CREDENTIALS_FILE`, `CREDENTIAL_STORE_ERROR` | Keep scraper config mirror complete for CLI/diagnostics | Low | `config.settings` | **YES** |
| `src/udemy_link_manager/config.py` | Exposes Link Manager runtime paths | Expose `CREDENTIALS_FILE: Path = RUNTIME_PATHS.credentials_file` | Let future C2.3 / Link Manager read unified DPAPI path cleanly | Low | `udemy_common.paths` | **YES** |
| `.gitignore` | Excludes `.env`, `.session`, `data/`, `backups/` | Add `credentials.dpapi`, `*.dpapi`, `*.dpapi.*`, `*.session-wal`, `*.session-shm`, `.credentials.lock` | Prevent DPAPI/session/lock artifacts entering Git (`DEC-13`) | Low | None | **YES** |
| `scripts/maintenance/scan_secrets.py` | Repo & ZIP secret/forbidden-file audit | Reject `credentials.dpapi`, `*.dpapi*`, `*.session-wal`, `*.session-shm`, `.credentials.lock` in ZIP checks + detect accidental DPAPI/session artifacts | Guarantee ZIP & security scan enforce new exclusions (`DEC-13`, `DEC-16`) | Low | `tests/test_security.py` | **YES** |
| `scripts/maintenance/build_distributable_zip.py` | Clean archive builder | Exclude `credentials.dpapi`, `*.dpapi*`, `*.session-wal`, `*.session-shm`, `.credentials.lock` | Prevent packaging secrets/locks (`DEC-13`) | Low | None | **YES** |
| `tests/test_security.py` | Security scanner & lock tests | Add tests asserting `build_distributable_zip` & `scan_zip_archive` reject `.dpapi` / `*.dpapi.*` / `.session-wal` / `.credentials.lock` | Verify security exclusions deterministically | Low | `scan_secrets.py`, `build_distributable_zip.py` | **YES** |
| `tests/conftest.py` | `isolate_production_data` autouse fixture | Add `CREDENTIALS_FILE` monkeypatches (`config.settings`, `udemy_scraper.config`, `udemy_link_manager.config`) to `tmp_path` | Prevent host `%LOCALAPPDATA%\...\credentials.dpapi` leaking into in-process tests | Low | `pytest` fixtures | **YES** *(test safety)* |
| `src/udemy_scraper/{cli.py,scanner.py,telegram_client.py}` | Component 2.1 CLI auth guard & handoff | **NO MODIFICATION** | Preserves accepted Component 2.1 behavior untouched (`validate_telegram_credentials()` already yields exit `10`) | None | — | **NO (Preserve C2.1)** |
| `src/udemy_link_manager/services/scraper_runner.py`, `open_link_manager.py`, UI files | Component 1 dispatch + Desktop GUI (`C2.3`) | **NO MODIFICATION** | Belongs to `C2.3`; `C2.2` must stay strictly Qt-free and preserve C1 hashes | None | — | **NO (Defer to C2.3)** |

---

## 5. Offline Test Matrix (`tests/test_phase7_3_component2_2_dpapi_and_auth_service.py` + `tests/test_security.py`)

All 15 required test areas run offline using temporary directories, mocked DPAPI/Telethon backends, and controlled native Windows `ctypes` roundtrip on Windows 11:

1. **DPAPI protect/unprotect success:** Controlled Windows `WindowsDpapiBackend` roundtrip test (plus mocked backend roundtrip on `DpapiBackend`) verifying encrypted JSON envelope contains zero plaintext API ID/Hash.
2. **DPAPI failure & unavailable platform behavior:** Mocked `CryptProtectData` / `CryptUnprotectData` failure and simulated non-Windows / missing `crypt32` raise fail-closed `CredentialProtectionError` without creating plaintext fallbacks.
3. **Corrupt / foreign-profile protected-store recovery:** Truncated file, malformed JSON, bad base64, tampered ciphertext, unknown `schema_version`, and decryption error return `CredentialProtectionError` and **preserve** the on-disk file intact without deleting it; `import config.settings` remains non-crashing and sets `CREDENTIAL_STORE_ERROR`.
4. **Atomic replacement:** Simulate write failure / disk full / replace error mid-save and assert temporary `.tmp` artifact is removed and prior valid `credentials.dpapi` remains unchanged.
5. **Existing credential preservation on failed updates (`DEC-18`):** Saving invalid/placeholder API ID or hash, DPAPI protect failure, or roundtrip self-check failure leaves previously working `credentials.dpapi` byte-for-byte intact and decryptable.
6. **Configuration precedence (`OS env > DPAPI > .env`):** Subprocess + config tests proving OS env overrides both DPAPI and `.env`; DPAPI overrides legacy/placeholder `.env` even when `.env` exists; corrupt DPAPI does not crash `--test` and surfaces `protected_store_error` at validation time (unless explicitly overridden via OS Env).
7. **Credential, phone, OTP & 2FA redaction (`DEC-11`, `DEC-16`):** Verify exceptions, structured diagnostics, and logs never leak `api_id`, `api_hash`, phone numbers, OTP codes, or 2FA passwords (even when secrets come from DPAPI rather than `os.environ`).
8. **Read-only session inspection (`DEC-14`):** Inspect valid, missing, `0`-byte corrupt, non-SQLite corrupt, older-version, and uninitialized `.session` files and assert exact status classification, missing files remain non-existent (no `sessions/` created), existing bytes/hashes remain identical pre- vs post-inspection, and raw `auth_key` is never logged or returned.
9. **Authorized, unauthorized, expired, revoked & 2FA session states (`DEC-02`, `DEC-05`):** Mocked `TelegramAuthService` transitions covering `is_user_authorized=True` (`get_me` masked identity), `is_user_authorized=False`, `AuthKeyUnregisteredError`, `SessionRevokedError`, `UserDeactivatedBanError`, `ApiIdInvalidError`, `PhoneNumberInvalidError`, `PhoneCodeInvalidError`, `PhoneCodeExpiredError`, `SessionPasswordNeededError` -> valid/invalid 2FA password, and cancellation (`DEC-12`).
10. **Logout success (`DEC-06`):** `log_out()` returns `True` -> local `.session` and residual `-journal` / `-wal` / `-shm` sidecar files are removed and `client.disconnect()` completes.
11. **Logout failure without local session deletion (`DEC-06`):** `log_out()` returns `False` (`RPCError` inside Telethon) or raises `ConnectionError` / `asyncio.TimeoutError` -> local `.session` stays byte-for-byte intact, client disconnects cleanly in `finally`, and service returns recoverable error status.
12. **Session-lock & duplicate-auth concurrency (`DEC-19`):** Running operation holding `SessionOperationLock` / `file_lock` blocks concurrent scraper lock and vice versa (`C2.2` lock failure doesn't truncate foreign PID or fail to release); overlapping auth/logout calls on same service instance fail fast cleanly.
13. **Git, ZIP archive & export exclusions (`DEC-13`):** `.gitignore`, `build_distributable_zip.py`, `scan_secrets.py`, and `tests/test_security.py` exclude/reject `credentials.dpapi`, `foo.dpapi`, `foo.dpapi.bak`, `.session-wal`, `.session-shm`, `.credentials.lock` in ZIPs and clean repo scans.
14. **Backward compatibility with Phase 7.2 configuration:** Existing `config.settings` / `udemy_scraper.config` / `udemy_link_manager.config` symbols, `load_env_explicit()`, CWD independence, and lazy logging remain green.
15. **Integration with C2.1:** Fresh subprocess (`main.py --non-interactive` and `open_link_manager.py --run-scraper --non-interactive`) with `UDEMY_DATA_DIR=tmp_path` + mocked/fake DPAPI or `.env` inherits DPAPI > `.env` resolution cleanly and still enforces exit codes `10` / `11` before `clear_latest_run_urls()` and `create_timestamped_backup(label="pre_run")`.

---

## 6. Component 2.2 Acceptance Criteria

### Mandatory Acceptance Criteria (`AC-2.2-1` – `AC-2.2-11`)
- **`AC-2.2-1` (DPAPI Binding & Fail-Closed):** `CredentialStore` encrypts/decrypts JSON payloads using Windows `CurrentUser` DPAPI (`CRYPTPROTECT_UI_FORBIDDEN`, no `LOCAL_MACHINE`, `LocalFree` cleanup) and fails closed with `CredentialProtectionError` whenever DPAPI is unavailable or corrupt.
- **`AC-2.2-2` (Atomic Updates & Old-Secret Preservation):** Invalid credentials or DPAPI/I/O failures never overwrite or corrupt prior working `credentials.dpapi`; writes use temp sibling + `flush` + `os.fsync` + `os.replace` under lock.
- **`AC-2.2-3` (Precedence & Import Safety):** `OS Environment > DPAPI Store > Explicit .env` holds deterministically without breaking `TELEGRAM_CHANNEL`, while missing or corrupt DPAPI stores never raise on `import config.settings` or break `--test`.
- **`AC-2.2-4` (Privacy & Memory-Only Secrets):** Phone, OTP, and 2FA secrets remain memory-only during auth flows; API ID/hash, OTPs, 2FA passwords, phone numbers, and `auth_key` bytes never appear in logs, exceptions, backups, exports, or disk metadata.
- **`AC-2.2-5` (Read-Only Session Inspection):** Session inspector uses read-only SQLite URIs (`?mode=ro`), checks `PRAGMA quick_check` + required tables + `auth_key` presence without creating missing sessions or upgrading/mutating existing files, and never deletes corrupt sessions automatically.
- **`AC-2.2-6` (Safe Logout):** `TelegramAuthService.logout()` revokes server authorization via `client.log_out()` first, removes `.session` + SQLite sidecars only after `log_out()` returns `True`, and preserves local `.session` + disconnects `client` on any failure.
- **`AC-2.2-7` (Lock & Single-Operation Concurrency):** Service rejects overlapping auth/logout attempts and respects `.extractor.lock` mutual exclusion without disturbing `file_lock._lock_handle`.
- **`AC-2.2-8` (Security Exclusions & Scanner):** `.gitignore`, `build_distributable_zip.py`, and `scan_secrets.py` exclude and detect `credentials.dpapi`, `*.dpapi*`, `*.session-wal`, `*.session-shm`, and `.credentials.lock`.
- **`AC-2.2-9` (Offline Verification & Regression Parity):** All new `C2.2` tests, `tests/test_security.py`, `test_phase7_2_runtime_paths_config_logging.py`, C2.1 & C1 suites, offline `--test` smoke commands, and full `pytest tests/` pass with zero live Telegram traffic.
- **`AC-2.2-10` (C2.1 Preservation & Zero Qt Creep):** Component 1 and Component 2.1 source files (`open_link_manager.py`, `scraper_runner.py`, `cli.py`, `scanner.py`, `telegram_client.py`) remain unmodified; zero `PySide6` imports added to `udemy_common/*`.
- **`AC-2.2-11` (Protected Baseline Integrity):** All 5 protected baselines match exact recorded sizes and SHA-256 hashes before and after execution.

### Optional Hardening (Non-Blocking for C2.2)
- Optionally add `credentials.dpapi` awareness to `paths.copy_data_root_non_destructive()` (`_collect_migration_candidates`) so same-user opt-in data-root relocation carries DPAPI config cleanly (documented clearly as same-Windows-user only).
- Defer `scraper_runner.redact_secrets()` phone/OTP/JSON redaction parity to Component 2.3 alongside GUI `ScraperRunnerDialog` onboarding so `scraper_runner.py` (Component 1) stays untouched during C2.2.

---

## 7. Bounded Component 2.2 Implementation Sequence *(Upon Separate Authorization)*

1. **Path & Exclusion Foundations:** Add `credentials_file` to `src/udemy_common/paths.py`; update `.gitignore`, `scripts/maintenance/build_distributable_zip.py`, `scripts/maintenance/scan_secrets.py`, and `tests/test_security.py`.
2. **Windows DPAPI Store (`src/udemy_common/credential_store.py`):** Implement `DpapiBackend`, `WindowsDpapiBackend` (`ctypes` + `LocalFree`), schema v1 validation, lock + atomic write, corruption error handling.
3. **Configuration Precedence Integration:** Update `src/udemy_common/env_config.py`, `config/settings.py`, `src/udemy_scraper/config.py`, `src/udemy_link_manager/config.py`, and `tests/conftest.py` (`CREDENTIALS_FILE` fixture isolation) while keeping C2.1 files untouched.
4. **Session Inspection & Auth Service (`src/udemy_common/telegram_auth_service.py`):** Implement read-only SQLite inspector, `SessionOperationLock`, `TelegramAuthService` auth/2FA/cancel/retry/FloodWait/logout flows.
5. **Offline Tests & Full Verification (`DEC-21`, `DEC-22`):** Write `tests/test_phase7_3_component2_2_dpapi_and_auth_service.py` covering all 15 scenarios; run focused, security, Phase 7.2, C1, C2.1, `--test` smoke checks, full suite, `scan_secrets.py`, and hash preservation checks.

---

## 8. Repository Preservation & Verification Snapshot

Verified identically both **before** and **after** this read-only readiness audit:

- **Git State:** Branch `phase-7.2`, HEAD `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`, staged index `''` (zero staged files, zero commits, zero pushes).
- **Protected Production Baselines (`5/5` Exact Match):**
  - `data/urls/udemy_links.txt`: `661,634` B | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B`
  - `data/urls/latest_run_links.txt`: `0` B | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855`
  - `data/checkpoints/seen_messages.json`: `129,853` B | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE`
  - `data/state/opened_links.sqlite3`: `106,496` B | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C`
  - `dist/udemy_coupon_scraper_hardened.zip`: `299,041` B | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4`
- **Component 1 (`7/7`) & Component 2.1 (`9/9`) Artifacts:** Verified byte-for-byte unchanged (`open_link_manager.py`, `scraper_runner.py`, `file_lock.py`, `entry_dispatch.py`, `cli.py`, `scanner.py`, `telegram_client.py`, tests, and reports).

---

## 9. Explicit Authorization Boundary & Stop Confirmation

- **Authorized here:** Strictly read-only inspection and creation of `LINK_MANAGER_PHASE7_3_COMPONENT2_2_READINESS_AUDIT_REPORT.md` only.
- **NOT authorized (`DEC-23`, `DEC-25`):** Component 2.2 implementation (`credential_store.py`, `telegram_auth_service.py`, config/security/test edits), Component 2.3 GUI implementation, test execution, live Telegram connections, DPAPI writes, packaging, or Git commits/pushes.

**STOP:** Awaiting operator review and explicit authorization before starting Component 2.2 implementation.
