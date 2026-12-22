# Phase 7.3 — Component 2.2.3 Readiness Audit Report
## Telegram Session Inspection, Authentication Service, Safe Logout, Security Exclusions & Test Isolation

**Project:** Udemy Coupon Scraper + Telegram Link Manager  
**Phase / Component:** Phase 7.3 — Component 2.2.3 (`Read-Only Readiness Audit`)  
**Audit Mode:** Strictly Read-Only  
**Implementation Authority:** **`NONE`** *(No edits to source, tests, configs, exclusions, packaging, or baselines; no Git mutations; no Telegram network calls; no DPAPI or session operations)*  
**Repository:** `https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram`  
**Branch:** `phase-7.2`  
**HEAD:** `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`  
**Staged Changes:** None (`''`)  
**Readiness Verdict:** **`READY WITH CONDITIONS`**

---

## 1. Executive Summary & Readiness Verdict

**Verdict: `READY WITH CONDITIONS`** (**Implementation Authority: `NONE`**)

Following acceptance of **Component 2.2.1** (`CredentialStore` DPAPI persistence + `RuntimePaths.credentials_file`) and **Component 2.2.2** (`OS Env > DPAPI > .env` deterministic credential precedence), the codebase contains all underlying runtime path, credential store, redaction, and CLI auth-guard foundations needed to implement **Component 2.2.3** (`src/udemy_common/telegram_auth_service.py`, security exclusions, test isolation, and offline tests). `src/udemy_common/telegram_auth_service.py` does not yet exist (`verified absent`).

Readiness is **`READY WITH CONDITIONS`** because this audit identified concrete safety and protocol requirements that **must** be enforced during bounded C2.2.3 execution:

1. **Test Isolation Must Land First (`tests/conftest.py`):** `tests/conftest.py` (`L28–76`) does not isolate `CREDENTIALS_FILE`, `ENV_FILE`, `SESSIONS_DIR`, bound `SESSION_NAME` references in `config.settings`, `config`, `udemy_scraper.cli`, and `udemy_scraper.scanner`, bound `LOCK_FILE` references in `config.settings`/`udemy_scraper.cli`/`udemy_link_manager.config`, or dynamic `default_credentials_store_path()` / `resolve_runtime_paths()` calls. This must be resolved before live `credentials.dpapi` or test session files exist on workstations (**Finding `I-1` — Must fix before integration**).
2. **Multi-Suffix `*.dpapi.*` & Sidecar Exclusion Gap (`build_distributable_zip.py`, `scan_secrets.py`, `.gitignore`):** Both `scripts/maintenance/build_distributable_zip.py` (`L83`) and `scripts/maintenance/scan_secrets.py` (`L373`) inspect `Path.suffix` only, which misses multi-suffix files matching `*.dpapi.*` (for example `credentials.dpapi.bak` or `.credentials.dpapi.lock` whose `.suffix` is `.bak`/`.lock`), and lack `.dpapi`, `.session-wal`, `.session-shm`, `credentials.dpapi`, `.credentials.dpapi.lock`, and `.credentials.lock` rules.
3. **Telethon 1.45.0 Protocol Nuances (`SQLiteSession`, `is_user_authorized()`, `log_out()`):**
   - `Telethon 1.45.0` `SQLiteSession.__init__` creates missing `.session` files, upgrades `< 8` schemas, and opens SQLite read-write — session inspection must use stdlib read-only SQLite URI `mode=ro` + `PRAGMA query_only = ON` without instantiating `SQLiteSession` or `TelegramClient`, appending `.session` only via `str.endswith(".session")` (not `Path.with_suffix`), checking `sessions` via SQL `length(auth_key)` so raw `auth_key` bytes never enter Python memory during inspection.
   - `UserMethods.is_user_authorized()` in `Telethon 1.45.0` catches **all** `errors.RPCError` subclasses (including `ApiIdInvalidError`, `AuthKeyUnregisteredError`, `SessionRevokedError`, `FloodWaitError`, `UserDeactivatedBanError`) and returns `False`; online status inspection must issue explicit RPC calls rather than letting `is_user_authorized()` collapse authorization/credential/rate-limit errors into generic `UNAUTHORIZED`.
   - `AuthMethods.log_out()` returns `False` on `RPCError` without disconnecting or deleting, raises on transport errors, and calls `SQLiteSession.delete()` (`os.remove(self.filename)` only) when successful, leaving SQLite sidecar files (`-journal`, `-wal`, `-shm`) behind. Local cleanup must run **only** after `log_out() is True` and disconnect, and must remove `.session` plus all sidecars while preserving all files untouched on failure.
4. **Independent Lock Coordination:** `src/udemy_scraper/file_lock.py:39` owns a single module-global `_lock_handle`. `telegram_auth_service.py` must use an independent local `SessionOperationLock` implementing Component 1's non-truncating OS lock protocol against `RUNTIME_PATHS.scraper_lock_file` (`.extractor.lock`) rather than mutating `file_lock._lock_handle`.

---

## 2. Audit Findings Summary (By Severity)

| ID | Severity | Component / Area | Verified Finding & Source Reference | Classification |
|---|---|---|---|---|
| **F-223-1** | **HIGH** *(Condition)* | Test isolation (`tests/conftest.py:28–76`, `cli.py:44–46`, `scanner.py:50`) | `isolate_production_data` lacks isolation for `CREDENTIALS_FILE`, `ENV_FILE`, bound `SESSION_NAME` in `config.settings` / `config` / `udemy_scraper.cli` / `udemy_scraper.scanner`, `SESSIONS_DIR`, bound `LOCK_FILE` in `cli` / `settings` / `udemy_link_manager.config`, and dynamic `default_credentials_store_path()` (`credential_store.py:390–393`). | **Must fix in C2.2.3 step 1** |
| **F-223-2** | **HIGH** *(Condition)* | Security exclusions (`build_distributable_zip.py:36–89`, `scan_secrets.py:322–383`, `.gitignore:1–66`, `test_security.py:165–183`) | Missing exclusions and `.suffix`-only checks miss `credentials.dpapi`, `*.dpapi`, `*.dpapi.*`, `.credentials.dpapi.lock`, `.credentials.lock`, `*.session-wal`, `*.session-shm` across archive building and scanning. | **Must fix in C2.2.3 step 2** |
| **F-223-3** | **MEDIUM** *(Design req)* | Telethon `is_user_authorized()` swallows `RPCError` (`telethon 1.45.0`) | `UserMethods.is_user_authorized()` catches every `errors.RPCError` (`ApiIdInvalidError`, `AuthKeyUnregisteredError`, `SessionRevokedError`, `FloodWaitError`, `UserDeactivatedBanError`) and returns `False`. Online health verification in `telegram_auth_service.py` must avoid masking these as generic `False` (`UNAUTHORIZED`). | **Design requirement for `telegram_auth_service.py`** |
| **F-223-4** | **MEDIUM** *(Design req)* | Telethon session filename & schema `< 8` behavior (`telethon 1.45.0`) | `SQLiteSession.__init__` appends `.session` via `endswith(".session")` (not `with_suffix`), creates/upgrades schemas in `__init__`, and `SQLiteSession.delete()` leaves `-journal`/`-wal`/`-shm` sidecars behind. | **Design requirement for `telegram_auth_service.py`** |
| **F-223-5** | **LOW** *(Design note)* | Shared `file_lock._lock_handle` hazard (`file_lock.py:39`) | Calling `file_lock.acquire_lock()` from `telegram_auth_service.py` would contend on module global `_lock_handle` instead of scoped per-operation handle management. | **Use standalone `SessionOperationLock` in `telegram_auth_service.py`** |
| **F-223-6** | **LOW** *(Observation)* | Cross-component redaction parity (`scraper_runner.py:44–102` vs `logging_utils.py:51–104`) | `ScraperRunner.redact_secrets()` lacks phone, OTP, and JSON credential patterns present in `redact_sensitive_text()`, and reads secrets from `os.environ` only (not DPAPI). | **Safe to defer to C2.3** *(preserve Component 1 hash in C2.2.3)* |
| **F-223-7** | **LOW** *(Observation)* | Data migration `.lock` name check (`paths.py:499` vs `paths.py:360`) | `copy_data_root_non_destructive()` checks `opened_links.oslock` at `paths.py:499` while `RuntimePaths.instance_lock_file` is `opened_links.lock` (`paths.py:360`). | **Safe to defer** *(out of C2.2.3 scope; preserve C2.2.1 hash)* |

---

## 3. Session Inspection Analysis (`Telethon 1.45.0`)

### 3.1 Observed Telethon 1.45.0 Internals

Direct inspection of installed `Telethon 1.45.0` (`telethon.sessions.sqlite.SQLiteSession`) confirms:
- `EXTENSION = ".session"` and `CURRENT_VERSION = 8`.
- `SQLiteSession.__init__(session_id=...)` normalizes the filename by appending `.session` only if `not filename.endswith(".session")` (not `Path.with_suffix(".session")`, which would corrupt stems containing dots).
- `SQLiteSession.__init__` immediately acquires a read-write cursor via `self._cursor()`:
  - If `version` table is absent, it creates `version`, `sessions`, `entities`, `sent_files`, and `update_state`, inserts `version = 8`, calls `_update_session_table()`, and executes `self.save()` — **creating a new `.session` file on disk**.
  - If `version < 8`, it executes DDL mutations in `_upgrade_database()` (dropping/recreating `sent_files`, clearing `entities`, altering `sessions` and `entities`) and commits `self.save()`.
  - If `version` table exists with 0 rows, `c.fetchone()[0]` raises `TypeError`.

**Hard Rule:** Read-only session inspection **must never** instantiate `SQLiteSession` or `TelegramClient`, must never create the `sessions/` directory when missing, and must never initiate Telegram network calls.

### 3.2 Read-Only Inspection Algorithm (SQLite URI `?mode=ro` + `PRAGMA query_only = ON`)

1. **Path Normalization:** Resolve `session_path` from `RUNTIME_PATHS.session_file_stem` (or caller override) by appending `".session"` only when `not str(stem).endswith(".session")`, matching Telethon's exact filename contract. Detect companion sidecars (`-journal`, `-wal`, `-shm`) via `Path(f"{session_path}-wal")` etc. without creating anything.
2. **Pre-Open Filesystem Checks:**
   - If `not session_path.exists()` -> return `MISSING` immediately (zero directory or file creation).
   - If `session_path.is_dir()` -> return `CORRUPT` (`session path is a directory`).
   - If `session_path.stat().st_size == 0` -> return `CORRUPT` (`empty 0-byte session file` — prevents SQLite treating a 0-byte file as a valid schema-less database).
3. **Read-Only SQLite Open:**
   - Open `sqlite3.connect(f"file:{session_path.resolve().as_posix()}?mode=ro", uri=True, timeout=0.5)` and immediately execute `conn.execute("PRAGMA query_only = ON;")`. Close deterministically in `finally`.
   - **WAL Edge Case Evaluation:** Opening a WAL-mode database via `?mode=ro` succeeds normally when cleanly closed or when `-shm` exists, whereas an orphaned uncheckpointed `-wal` without `-shm` (e.g., external process crash) can raise `sqlite3.OperationalError` because read-only connections cannot create `-shm`. Do **not** pass `immutable=1` silently (which would mask uncheckpointed `-wal` data) and do **not** run WAL checkpointing during read-only inspection; catch `sqlite3.DatabaseError` / `sqlite3.OperationalError` cleanly and classify non-SQLite/unreadable files as `CORRUPT` (recording sidecar presence diagnostics cleanly).
4. **Schema, Version & Secret-Free Content Validation:**
   - `PRAGMA quick_check;` -> must equal `[("ok",)]`; otherwise `CORRUPT`.
   - Inspect `sqlite_master` table names and read `SELECT version FROM version` (must contain exactly 1 non-null integer row):
     - If `version` table missing or 0 rows or non-integer -> `CORRUPT`.
     - If `version < 1` or `version > 8` (`CURRENT_VERSION`) -> `INCOMPATIBLE` (`unsupported schema version`, zero upgrade attempted).
     - Validate required Telethon tables respecting schema version history observed in `_upgrade_database()`: `version`, `sessions`, `entities` for `1 <= version <= 8`, `sent_files` for `version != 2` or `>= 1`, and `update_state` when `version >= 4`. Flag `needs_schema_upgrade = (1 <= version < 8)` read-only without upgrading.
   - Check `PRAGMA table_info(sessions)` has core columns (`dc_id`, `server_address`, `port`, `auth_key`) cleanly (handling v1–v4 sessions that predate `takeout_id` and v1–v7 sessions that predate `tmp_auth_key`).
   - Query `SELECT dc_id, server_address, port, COALESCE(length(auth_key), 0) FROM sessions` — using SQL `length(auth_key)` verifies key presence **without transferring raw `auth_key` bytes into Python variables**, while validating `dc_id > 0` / non-empty server metadata.
5. **Local vs Online State Separation (`DEC-05`, `DEC-14`):**

| Observed Condition | Classified State | Recoverable / Action | Mutated? |
|---|---|---|---|
| `.session` does not exist | `MISSING` | Ready for clean onboarding | No |
| Directory, 0-byte, non-SQLite header, `quick_check != ok`, missing `version`/`sessions` | `CORRUPT` | Preserve bytes untouched; require explicit user confirmation to reset (`DEC-05`) | No |
| `version < 1` or `version > 8` | `INCOMPATIBLE` | Preserve bytes untouched; incompatible Telethon DB version | No |
| Valid SQLite schema (`1 <= version <= 8`), 0 rows in `sessions` or `length(auth_key) == 0` | `UNINITIALIZED` | Local file has schema only, no auth key | No |
| Valid SQLite schema (`1 <= version <= 8`), valid `sessions` row with `length(auth_key) > 0` | `LOCAL_VALID` *(online state unknown)* | Ready for online verification or scan handoff | No |
| *(Online check only)* `is_user_authorized` + `get_me()` returns user | `AUTHORIZED` | Reusable session; expose redacted display metadata only | Optional Telethon keepalive |
| *(Online check only)* No error, `get_me()` / state reports unauthorized | `UNAUTHORIZED` | Re-authentication required | No |
| *(Online check only)* `AuthKeyUnregisteredError` / `AuthKeyDuplicatedError` / `SessionRevokedError` / `UserDeactivatedBanError` / `UnauthorizedError` | `REVOKED_OR_EXPIRED` | Preserve `.session` until explicit user confirmation (`DEC-05`) | No |
| *(Online check only)* `ApiIdInvalidError` | `INVALID_CREDENTIALS` | Config credential mismatch; preserve recoverable `.session` | No |

---

## 4. Proposed Design: `src/udemy_common/telegram_auth_service.py`

### 4.1 Architectural Boundaries & Responsibilities

- **Qt-Free Shared Module (`DEC-19`):** Resides in `src/udemy_common/telegram_auth_service.py` with **zero** PySide6/Qt imports so both headless verification and C2.3 Qt `QThread` (`TelegramAuthCoordinator`) consume one authoritative coordinator.
- **Injectable Dependencies (`DEC-21`):** Accepts optional `credential_store: Optional[CredentialStore]`, `session_stem: Optional[Union[str, Path]]`, `lock_file: Optional[Path]`, `runtime_paths: Optional[RuntimePaths]`, and `client_factory: Optional[Callable[[str, int, str], Any]]` (defaulting to lazy `telethon.TelegramClient`), plus dynamic fallback to `resolve_runtime_paths()` so test environment overrides apply cleanly.
- **Single Shared Operation Coordinator & State Machine:**
  - Explicit states: `IDLE`, `INSPECTING`, `CHECKING_ONLINE`, `CODE_SENT`, `AWAITING_2FA`, `AUTHENTICATING`, `LOGGING_OUT`.
  - Protected by an `asyncio.Lock` / non-overlapping operation guard (`AuthOperationInProgressError`), preventing duplicate concurrent sign-in/check/logout flows (`DEC-19`).
  - Transient challenge state (`_pending_phone`, `_pending_phone_code_hash`) kept **in memory only** (`DEC-11`); OTP codes and 2FA passwords accepted strictly as short-lived parameters, never persisted to disk, DPAPI, `.env`, or exceptions/logs, and wiped/cleared on completion or cancellation (`DEC-12`).

### 4.2 Client Reuse, Telethon Error Semantics & C2.1 Handoff Integration

- **Client Lifecycle & Single-Client Reuse:**
  - Each network operation creates **one** client via `client_factory(session_str, api_id, api_hash)` after validating `(api_id, api_hash)` through `resolve_telegram_credentials()` + `validate_telegram_credentials()` (never reusing stale credentials after DPAPI/credential updates!).
  - Always executes `_safe_disconnect(client)` in `finally` unless explicitly completing `log_out()`.
  - **C2.1 Headless Handoff Compatibility (`cli.py:202–249`, `telegram_client.py:61–188`):** Accepted C2.1 `cli.main()` resolves `API_ID` / `API_HASH` from C2.2.2 `config/settings.py` (`OS Env > DPAPI > .env`), validates statically (exit `10`), acquires `file_lock` (`.extractor.lock`), connects via `telegram_client.connect(..., non_interactive=args.non_interactive)` (exit `11` if unauthorized), runs `clear_latest_run_urls()` + `create_timestamped_backup(label="pre_run")` only after auth succeeds, and hands the single authenticated client into `scanner.py`. Component 2.2.3 leaves C2.1 files untouched; GUI and CLI converge on the shared `RUNTIME_PATHS.credentials_file`, `RUNTIME_PATHS.session_file_stem`, and `RUNTIME_PATHS.scraper_lock_file` (`.extractor.lock`).
- **Avoiding `is_user_authorized()` Error-Masking (`F-223-3`):**
  - Because Telethon 1.45.0 `UserMethods.is_user_authorized()` catches every `errors.RPCError` and returns `False`, `TelegramAuthService.check_connection()` should connect with bounded exponential backoff (`ConnectionError`, `OSError`, `asyncio.TimeoutError` retries) and execute `await client(functions.updates.GetStateRequest())` (or `await client.get_me()` directly) so `ApiIdInvalidError`, `AuthKeyUnregisteredError`, `SessionRevokedError`, `UserDeactivatedBanError`, `AuthKeyDuplicatedError`, and `FloodWaitError` surface cleanly instead of collapsing into `False`.
- **Safe Interactive Onboarding Steps (`DEC-09`, `DEC-10`, `DEC-12`):**
  - `start_phone_auth(phone)`: checks lock contention against `.extractor.lock`, resolves credentials, connects, calls `send_code_request(phone)`, records `(phone, phone_code_hash)` in memory, handles `FloodWaitError` (surfacing `seconds`), `PhoneNumberInvalidError`, `PhoneNumberBannedError`, `ApiIdInvalidError`, and disconnects cleanly in `finally` while keeping state `CODE_SENT` (avoiding stalled open sockets or long-held `.extractor.lock` files across human idle delays before OTP entry).
  - `submit_otp(code)` / `submit_2fa_password(password)`: re-acquires `SessionOperationLock` for the active network/session commit, connects cleanly, invokes `client.sign_in(...)`, handles `SessionPasswordNeededError` (transitioning to `AWAITING_2FA` while preserving in-memory `phone`), `PhoneCodeInvalidError`, `PhoneCodeExpiredError`, `PasswordHashInvalidError`, `FloodWaitError`, verifies `get_me()` summary (redacted identity only), wipes transient state, and disconnects cleanly in `finally`.
  - `cancel_auth()`: cancels active client if any, wipes in-memory `_pending_phone` and `_pending_phone_code_hash`, and resets state to `IDLE`.
- **Secret-Free Diagnostics (`DEC-16`):** Pass transient secrets (`api_id`, `api_hash`, `phone`, `code`, `password`) as `extra_secrets` to `redact_sensitive_text()` when constructing diagnostic error messages; expose structured secret-free result dataclasses (`__repr__` / `__str__` masking sensitive values).

---

## 5. Logout & Session-Lock Coordination Analysis

### 5.1 Observed Telethon `log_out()` & Sidecar Deletion Behavior

Direct inspection of Telethon 1.45.0 `AuthMethods.log_out()` and `SQLiteSession.delete()` shows:
1. **RPC Success:** Sends `functions.auth.LogOutRequest()`, clears cached self user, sets `_authorized = False`, calls `await self.disconnect()`, invokes `self.session.delete()`, sets `self.session = None`, and returns `True`.
2. **`errors.RPCError` Failure (e.g., revoked session / server rejection):** Catches `RPCError` internally, returns `False`, **does NOT disconnect `client`**, and **does NOT delete `.session`**.
3. **Transport Failure (`ConnectionError`, `OSError`, `asyncio.TimeoutError`):** Propagates exception out of `log_out()`, leaving `client` connected (if connected) and `.session` intact.
4. **Residual Sidecar Gap in `SQLiteSession.delete()`:** Runs `os.remove(self.filename)` only, leaving `-journal`, `-wal`, and `-shm` files on disk.

### 5.2 Required Safe Logout Contract (`DEC-06`)

1. Run read-only session inspection: if `MISSING`, return clean already-logged-out result (`local_deleted=False`, `server_revoked=False`, `already_absent=True`).
2. Acquire `SessionOperationLock` non-blocking (or short bounded wait) on `RUNTIME_PATHS.scraper_lock_file`; if `.extractor.lock` is held by a running scraper, abort safely (`scraper_busy`, `.session` untouched).
3. Resolve API credentials dynamically; if missing/invalid/corrupt DPAPI, abort cleanly without modifying or deleting `.session` (server revocation requires valid API credentials; confirmed local reset under `DEC-05` belongs to explicit operator/UI confirmation paths, never failed `log_out()`).
4. Create single client via `client_factory`, connect with bounded retries, call `logged_out = await client.log_out()`:
   - **ONLY if `logged_out is True`:** ensure `_safe_disconnect(client)` and drop references cleanly so Windows releases SQLite file handles, then unlink `session_path` (if residual) and companion sidecars (`-journal`, `-wal`, `-shm`) cleanly. Record any Windows unlink `OSError` as a diagnostic warning rather than falsely reporting failure after confirmed server revocation.
   - **On `logged_out is False` OR any exception (`RPCError`, `ConnectionError`, `OSError`, `TimeoutError`):** preserve `.session` and all sidecars **byte-for-byte intact on disk**, run `_safe_disconnect(client)` in `finally`, and return recoverable failure (`server_revoked=False`, `local_deleted=False`, `recoverable=True`).

### 5.3 Coordinating Session Locks Without Touching Component 1 (`F-223-5`)

- `src/udemy_scraper/file_lock.py:39` stores `_lock_handle` as a single module global, while `src/udemy_link_manager/services/scraper_runner.py:105–145` uses `check_external_scraper_lock()` against `DEFAULT_SCRAPER_LOCK_FILE` (`RUNTIME_PATHS.scraper_lock_file`).
- `telegram_auth_service.py` should implement an encapsulated `SessionOperationLock` context manager holding a per-instance handle (zero module globals) and using Component 1's exact non-truncating protocol (`os.O_CREAT | os.O_RDWR [| os.O_NOINHERIT]`, `msvcrt.locking(fd, LK_NBLCK, 1)` on `win32` / `fcntl.flock(fd, LOCK_EX | LOCK_NB)` on POSIX, PID written strictly **after** lock acquisition, unlock -> close -> `unlink(missing_ok=True)` in `finally`) on `RUNTIME_PATHS.scraper_lock_file`.
- Mutual exclusion holds cleanly in both directions between GUI auth/logout operations, CLI `file_lock.py`, and GUI `ScraperRunner.check_external_scraper_lock()`, with **zero** modifications to `file_lock.py` or `scraper_runner.py`.

---

## 6. Security Exclusions & Test Isolation Plan

### 6.1 Exact Audit of All 9 Sensitive Artifact Patterns

| Artifact Pattern | Actual Producer / Role | `.gitignore` (`L1–66`) | `build_distributable_zip.py` (`L36–89`) | `scan_secrets.py` (`L322–383`) | Required C2.2.3 Action |
|---|---|---|---|---|---|
| `credentials.dpapi` | Default `CredentialStore` file (`paths.py:361`) | **Missing** | **Missing** | **Missing** | Add explicit name to `.gitignore`, `EXCLUDE_FILE_NAMES`, `prohibited_names` |
| `*.dpapi` | Any named DPAPI store | **Missing** | **Missing** | **Missing** | Add `*.dpapi` to `.gitignore`; `".dpapi"` to `EXCLUDE_SUFFIXES` & `prohibited_suffixes` |
| `*.dpapi.*` | Temp/sidecar DPAPI files (`.dpapi.<pid>.<uuid>.tmp`, `.bak`, `.meta`) | Partial (`*.tmp`, `*.bak` only) | **Gap** (`fpath.suffix` misses `.dpapi.bak` / `.dpapi.json`) | **Gap** (`path_obj.suffix` misses `.dpapi.bak` / `.dpapi.json`) | Add `*.dpapi.*` to `.gitignore`; check `".dpapi" in [s.lower() for s in p.suffixes] or ".dpapi." in p.name.lower()` in both ZIP builder & ZIP scanner |
| `.credentials.dpapi.lock` | **Actual live C2.2.1 lock file** (`credential_store.py:512`) | Partial (`*.lock` wildcard) | **Missing** explicitly (`EXCLUDE_FILE_NAMES` lacks it) | **Missing** (`prohibited_names` and `prohibited_suffixes` lack `.lock`) | Add explicitly to `.gitignore`, `EXCLUDE_FILE_NAMES`, `prohibited_names`, and `".lock"` to `EXCLUDE_SUFFIXES`/`prohibited_suffixes` *(verify no tracked `.lock` test fixtures break)* |
| `.credentials.lock` | Alternate / legacy-spec DPAPI lock filename | Partial (`*.lock` wildcard) | **Missing** explicitly | **Missing** explicitly | Add explicitly to `.gitignore`, `EXCLUDE_FILE_NAMES`, `prohibited_names` |
| `*.session` | Telethon SQLite session | Excluded (`L3`) | Excluded (`L51`) | Excluded (`L335`) | Keep; retain regression test coverage |
| `*.session-journal` | Telethon SQLite rollback journal | Excluded (`L4`) | Excluded (`L52`) | Excluded (`L336`) | Keep; retain regression test coverage |
| `*.session-wal` | SQLite WAL sidecar for session | **Missing** | **Missing** | **Missing** | Add `*.session-wal` to `.gitignore`; `".session-wal"` to `EXCLUDE_SUFFIXES` & `prohibited_suffixes` |
| `*.session-shm` | SQLite shared-memory index for session | **Missing** | **Missing** | **Missing** | Add `*.session-shm` to `.gitignore`; `".session-shm"` to `EXCLUDE_SUFFIXES` & `prohibited_suffixes` |

*Additional hygiene check verified:* Backup/export modules (`src/udemy_scraper/backup_manager.py:123–146`, `src/udemy_link_manager/database/tracking_db.py:649–700`, and `analytics_*` / `export_service.py`) do **not** read or copy `.dpapi`, `.env`, or `.session*` files (`copy_data_root_non_destructive()` in `paths.py:442–446` copies `.session` only on explicit opt-in data-root relocation under `DEC-15`). Also verify before adding `".lock"` as a suffix filter in `build_distributable_zip.py`/`scan_secrets.py` that `requirements` / Poetry / UV lockfiles are not archived or exempted if needed (`pyproject.toml` repo has none tracked today — confirmed clean if checked against current 121-entry ZIP).

### 6.2 Required `tests/conftest.py` & `tests/test_security.py` Isolation Plan

Inspecting `tests/conftest.py:28–76`, `config/settings.py:54–103`, `src/udemy_scraper/cli.py:38–46`, `src/udemy_scraper/scanner.py:44–57`, `src/udemy_link_manager/config.py:25–49`, and `src/udemy_common/credential_store.py:390–393` shows **five unpatched pathways** that must be closed in `tests/conftest.py` (`isolate_production_data`) during C2.2.3:

1. **Credentials File Globals:** Patch `config.settings.CREDENTIALS_FILE`, `udemy_scraper.config.CREDENTIALS_FILE`, and `udemy_link_manager.config.CREDENTIALS_FILE` -> `isolated_data_root / "credentials.dpapi"`.
2. **Dynamic Default Path Resolution:** Patch `udemy_common.credential_store.default_credentials_store_path` (or redirect default `resolve_runtime_paths()` / `UDEMY_DATA_DIR` carefully when `runtime_paths is None`) so `CredentialStore()` or `TelegramAuthService()` instantiated with `store_path=None` / `session_stem=None` resolves into `tmp_path` rather than host `%LOCALAPPDATA%\UdemyLinkManager` or `APP_ROOT`.
   - *Subprocess test compatibility nuance:* Notice tests in `tests/test_link_manager/test_launcher_isolation.py:143–162` (`open_link_manager.py --test`), `tests/test_phase7_2_runtime_paths_config_logging.py`, and `tests/test_phase7_3_component1_frozen_dispatch.py` inherit `os.environ` or pass explicit `environ=` dicts; verify all `9`+ test suites stay green if setting `UDEMY_DATA_DIR` vs monkeypatching module/helper defaults cleanly.
3. **Complete `SESSION_NAME` & `SESSIONS_DIR` Coverage:** Currently `tests/conftest.py:55` patches only `udemy_scraper.config.SESSION_NAME`. Extend to patch:
   - `config.settings.SESSION_NAME`, `config.SESSION_NAME`
   - `udemy_scraper.cli.SESSION_NAME`, `udemy_scraper.scanner.SESSION_NAME`
   - `udemy_link_manager.config.SESSIONS_DIR`
4. **`ENV_FILE` Globals:** Patch `config.settings.ENV_FILE`, `config.ENV_FILE`, `udemy_scraper.config.ENV_FILE`, `udemy_scraper.cli.ENV_FILE`, and `udemy_link_manager.config.ENV_FILE` -> `isolated_data_root / ".env"`.
5. **Remaining Lock File Bindings:** Patch `config.settings.LOCK_FILE`, `config.LOCK_FILE`, `udemy_scraper.cli.LOCK_FILE`, and `udemy_link_manager.config.SCRAPER_LOCK_FILE` -> `isolated_lock` (complementing `udemy_scraper.file_lock.LOCK_FILE` and `udemy_scraper.config.LOCK_FILE` already patched at `conftest.py:47, 53`), while leaving `TRACKING_DB_FILE` unpatched so `test_launcher_isolation.py:59–62` continues its read-only baseline DB hash invariance assertion cleanly.
6. **`tests/test_security.py` Additions:** Add negative ZIP tests proving `scan_zip_archive()` rejects all 9 forbidden artifact patterns (`credentials.dpapi`, `custom.dpapi`, `custom.dpapi.bak`, `.credentials.dpapi.lock`, `.credentials.lock`, `t.session`, `t.session-journal`, `t.session-wal`, `t.session-shm`), plus build-filter unit tests proving `build_distributable_zip` excludes all 9 without mutating `dist/udemy_coupon_scraper_hardened.zip`.

---

## 7. Explicit Disposition of Prior C2.2.1 & C2.2.2 Review Findings

| Source | Original Severity | Summary | Classification | Justification |
|---|---|---|---|---|
| **C2.2.1 #1** (`credential_store.py:654–671`) | `LOW` | `_parse_envelope()` checks unexpected keys before `format != "dpapi-v1"`, reporting `INVALID_SCHEMA` instead of `UNSUPPORTED_VERSION` on hypothetical v2 envelopes with extra keys. | **Safe to defer** | Fails closed safely without decrypting or modifying disk; preserves accepted C2.2.1 `credential_store.py` hash unchanged during C2.2.3. |
| **C2.2.1 #2** (`credential_store.py:515–531`) | `LOW` | `_locked()` applies `lock_timeout_seconds` sequentially to `thread_lock.acquire()` and `_acquire_non_truncating_os_lock()` (up to `2x` ceiling under dual contention). | **Safe to defer** | Bounded deadlock-free timeout behavior; no correctness or security risk. Preserves accepted C2.2.1 `credential_store.py` hash unchanged. |
| **C2.2.1 #3** (`test_phase7_3_component2_2_dpapi_and_auth_service.py`) | `LOW` | Minor defensive branches (`is_dir()`, `delete_credentials()` `OSError`, temp `os.open` fail) & native `crypt32.dll` win32 execution outside mocks remain uncovered in unit mocks. | **Safe to defer** | Existing 13/13 C2.2.1 tests exercise real filesystem/locks; optional opt-in edge assertions can be added cleanly in C2.2.3 tests without touching `credential_store.py`. |
| **C2.2.2 L-1** (`env_config.py:61–62, 153–155, 183–189`) | `LOW` | `_ENV_INJECTED_VALUES` compares `tracked[0] == value` without matching target `.env` path; external callers invoking raw `dotenv.load_dotenv()` directly are untracked. | **Safe to defer** | No impact on `config/settings.py` reloads or real subprocesses; `clear_env_injection_tracking()` already handles multi-file callers cleanly, preserving C2.2.2 `env_config.py` hash. |
| **C2.2.2 L-2** (`config/__init__.py:8–88`, `udemy_common/__init__.py:11–73`) | `LOW` | New C2.2.2 diagnostic symbols & helpers (`CREDENTIALS_FILE`, `API_CREDENTIALS_SOURCE`, `CREDENTIAL_STORE_STATUS`, `CREDENTIAL_STORE_ERROR`, `resolve_telegram_credentials`, etc.) are not re-exported in package `__init__.py` barrels. | **Requires operator decision** *(or safe to defer)* | C2.2.3 can import explicit submodules (`config.settings`, `udemy_common.telegram_auth_service`) cleanly with zero barrel churn; expanding `__init__.py` barrels touches package roots outside C2.2.2 and requires operator preference if desired. |
| **C2.2.2 L-3** (`test_phase7_3_component2_2_configuration_precedence.py:331–416, 607–637` + `cli.py:202–213`) | `LOW` | `validate_telegram_credentials()` error paths and `cli.main()` exit `10` are each tested separately; no single subprocess test runs `main.py --non-interactive` against corrupt `credentials.dpapi` -> exit `10`. | **Safe to defer** *(recommend adding to C2.2.3 integration tests)* | `cli.py:202–213` directly forwards all errors to `validate_telegram_credentials()`; adding one subprocess integration test in C2.2.3's new test file closes end-to-end test coverage cleanly with zero C2.2.2 source edits. |
| **C2.2.2 I-1** (`conftest.py`, `.gitignore`, `scan_secrets.py`, `build_distributable_zip.py`, `test_security.py`) | `INFO` | Security exclusions for `.dpapi*`/`.session-wal`/`.session-shm`/`.credentials*.lock` and `tests/conftest.py` isolation for `CREDENTIALS_FILE` deferred out of C2.2.2 scope. | **Must fix before integration** | Mandatory safety prerequisite before live sessions or host `credentials.dpapi` stores exist on workstations. |

---

## 8. Exact Proposed File Inventory & Bounded Sequencing Plan *(Unimplemented)*

### 8.1 Proposed File Inventory for Component 2.2.3

| Action | File | Proposed C2.2.3 Responsibility | Preserves Earlier Components? |
|---|---|---|---|
| **Modify** | `tests/conftest.py` | Isolate `CREDENTIALS_FILE`, `ENV_FILE`, all bound `SESSION_NAME` / `SESSIONS_DIR` / `LOCK_FILE` refs, and default runtime store/session paths into `tmp_path`. | Yes |
| **Modify** | `.gitignore` | Add explicit exclusions for `credentials.dpapi`, `*.dpapi`, `*.dpapi.*`, `.credentials.dpapi.lock`, `.credentials.lock`, `*.session-wal`, `*.session-shm`. | Yes |
| **Modify** | `scripts/maintenance/build_distributable_zip.py` | Exclude all 9 patterns cleanly including multi-suffix `*.dpapi.*` matching. | Yes |
| **Modify** | `scripts/maintenance/scan_secrets.py` | Reject all 9 patterns cleanly in `scan_zip_archive()` (including `*.dpapi.*` multi-suffix matching). | Yes |
| **Modify** | `tests/test_security.py` | Add ZIP scanner & ZIP builder exclusion assertions across all 9 forbidden patterns. | Yes |
| **Create** | `src/udemy_common/telegram_auth_service.py` | Implement Qt-free read-only SQLite session inspector, `SessionOperationLock`, `TelegramAuthService` (`inspect_session`, `check_connection`, `start_phone_auth`, `submit_otp`, `submit_2fa_password`, `cancel_auth`, `logout`), `FloodWait`/retry bounds, and redacted diagnostics. | Yes |
| **Extend** | `tests/test_phase7_3_component2_2_dpapi_and_auth_service.py` *(or create `tests/test_phase7_3_component2_2_3_auth_service.py` — avoid modifying C2.2.1 file hash cleanly)* | Note: creating dedicated `tests/test_phase7_3_component2_2_3_auth_service.py` preserves C2.2.1's `tests/test_phase7_3_component2_2_dpapi_and_auth_service.py` byte-for-byte! Covers session inspection (`MISSING`, `CORRUPT`, `INCOMPATIBLE`, `UNINITIALIZED`, `LOCAL_VALID`, legacy `< 8`), `RPCError` classification (`ApiIdInvalidError`, revoked, `FloodWait`, 2FA, cancel), safe `log_out()` (`True` removes `.session` + sidecars; `False`/`RPCError`/network error preserves `.session`), `SessionOperationLock` contention against `file_lock` / `ScraperRunner`, and C2.1 corrupt-DPAPI -> exit `10` end-to-end check. | Yes *(preferred separate test file keeps C2.2.1 hash exact)* |
| **Create** | `LINK_MANAGER_PHASE7_3_COMPONENT2_2_3_IMPLEMENTATION_REPORT.md` | Document bounded C2.2.3 implementation and offline verification evidence. | Yes |
| **Preserve Unchanged** | `open_link_manager.py`, `scraper_runner.py`, `entry_dispatch.py`, `file_lock.py`, `cli.py`, `scanner.py`, `telegram_client.py`, `paths.py`, `credential_store.py`, `env_config.py`, `config/settings.py`, `udemy_scraper/config.py`, `udemy_link_manager/config.py` | Zero edits to Component 1, C2.1, C2.2.1, and C2.2.2 production source files (`config/__init__.py` & `udemy_common/__init__.py` also preserved unless operator opts into `L-2`). | Mandatory |

### 8.2 Dependency & Execution Sequence *(Upon Explicit Authorization)*

1. **Step 1 — Test Safety Gate First:** Harden `tests/conftest.py` isolation (`F-223-1` / `I-1`) and run baseline/regression tests to confirm zero isolation regressions across existing suites (`test_launcher_isolation.py`, `test_phase7_2_runtime_paths_config_logging.py`, C1, C2.1, C2.2.1, C2.2.2).
2. **Step 2 — Security Exclusions & Verification:** Update `.gitignore`, `scripts/maintenance/build_distributable_zip.py`, `scripts/maintenance/scan_secrets.py`, and `tests/test_security.py` (`F-223-2`); verify `test_security.py` and `scan_secrets.py` clean.
3. **Step 3 — Headless Auth Service (`src/udemy_common/telegram_auth_service.py`):** Implement read-only session inspector, `SessionOperationLock`, state machine, onboarding/2FA/cancel/retry/`FloodWait`, direct RPC online check (`F-223-3`), and safe server-first `log_out()` (`F-223-4`, `F-223-5`).
4. **Step 4 — Offline Tests & Full Gate Verification:** Add comprehensive mocked/offline test suite (`tests/test_phase7_3_component2_2_3_auth_service.py` keeping C2.2.1 tests hash-intact), run focused + combined regressions + `--test` offline entrypoints + `scan_secrets.py` + hash preservation checks, and stop for independent review before any GUI C2.3 UI work or GitHub publication.

---

## 9. Preservation Gate Evidence (`33/33` Verified)

Verified cleanly before and after this strictly read-only audit (`0` mismatches, `0` edits to existing files, `0` staged files, `0` commits, `0` pushes):

- **Git Branch / `HEAD` / Staged:** `phase-7.2` / `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb` / `''`
- **Five Protected Production Baselines (`5/5` Exact):**
  - `data/urls/udemy_links.txt`: `661634` B | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B`
  - `data/urls/latest_run_links.txt`: `0` B | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855`
  - `data/checkpoints/seen_messages.json`: `129853` B | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE`
  - `data/state/opened_links.sqlite3`: `106496` B | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C`
  - `dist/udemy_coupon_scraper_hardened.zip`: `299041` B | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4`
- **Component 1 Artifacts (`7/7` Exact):** `open_link_manager.py` (`4411` B), `scraper_runner.py` (`21632` B), `file_lock.py` (`4471` B), `entry_dispatch.py` (`4940` B), `test_phase7_3_component1_frozen_dispatch.py` (`23265` B), C1 implementation report (`14029` B), C1 independent review report (`15396` B).
- **Component 2.1 Artifacts (`9/9` Exact):** `cli.py` (`17019` B), `scanner.py` (`30782` B), `telegram_client.py` (`7665` B), `test_incremental.py` (`19404` B), `test_phase7_3_component2_1_auth_guard.py` (`31217` B), and all 4 C2.1 reports.
- **Component 2.2.1 Artifacts (`5/5` Exact):** `paths.py` (`20721` B), `credential_store.py` (`36429` B), `test_phase7_3_component2_2_dpapi_and_auth_service.py` (`31797` B), C2.2.1 implementation report (`16367` B), C2.2.1 independent review report (`14166` B).
- **Component 2.2.2 Artifacts (`7/7` Exact):** `env_config.py` (`19185` B), `config/settings.py` (`8732` B), `udemy_scraper/config.py` (`2267` B), `udemy_link_manager/config.py` (`2521` B), `test_phase7_3_component2_2_configuration_precedence.py` (`27435` B), C2.2.2 implementation report (`12238` B), C2.2.2 independent review report (`20383` B).

---

## 10. Authorization & Stop Confirmation

- **Implementation Authority:** **`NONE`** (this report authorizes **zero** implementation, edits, packaging, or Git publication).
- **Prohibited Actions Confirmed Untouched:** Zero source/test/config edits; zero Telegram network connections; zero DPAPI writes; zero `.session` creation, upgrade, logout, or deletion; zero test runs mutating production state; zero Git commits or pushes.
- **STOP:** Awaiting operator review and separate explicit authorization before beginning bounded Component 2.2.3 implementation.
