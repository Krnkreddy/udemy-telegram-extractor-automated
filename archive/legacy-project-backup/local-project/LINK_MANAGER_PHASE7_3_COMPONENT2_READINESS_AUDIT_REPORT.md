# Phase 7.3 — Component 2: Authentication Foundation & GUI Onboarding Readiness Audit

**Project:** Udemy Coupon Scraper + Telegram Link Manager  
**Phase / Component:** Phase 7.3 — Component 2 (Read-Only Readiness Audit)  
**Repository:** `https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram`  
**Branch:** `phase-7.2`  
**Base Commit (`HEAD`):** `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`  
**Operating Mode:** Strictly Read-Only Audit & Design Synthesis (Implementation NOT Authorized)  
**Overall Readiness Verdict:** **WARN — Ready Only for Proposed Bounded Sequential Implementation (`C2.1` → `C2.2` → `C2.3`, Subject to Separate Authorization per `DEC-25`)**

---

## 1. Executive Summary

Component 2 transitions Telegram configuration and session onboarding from manual `.env` editing and terminal stdin prompts (`await client.start()`) into a DPAPI-protected, GUI-guided, fail-safe authentication workflow compatible with frozen console-less Windows executables (`PySide6` + `Telethon 1.45.0`).

Read-only code inspection and controlled runtime probes confirm that **all technical primitives are present** (`Telethon 1.45.0` auth/session/logout APIs, stdlib Windows DPAPI via `ctypes.windll.crypt32` with zero external packages, `AbandonedWorkerReaper` GUI thread shutdown governance, and `udemy_common.paths` / `env_config` separation from Phase 7.2 and Component 1). However, **five concrete architectural hazards prevent direct monolithic implementation** and justify an overall readiness verdict of **`WARN`**, requiring sequential execution (`C2.1` → `C2.2` → `C2.3`) under `DEC-22` and separate per-component operator authorization under `DEC-25`:

1. **Destructive Auth-Before-Preparation Ordering (`cli.py`):** `src/udemy_scraper/cli.py` clears `latest_run_links.txt` to 0 bytes (`L206`) and creates a `pre_run` safety backup (`L214`) *before* `src/udemy_scraper/scanner.py` establishes or verifies Telegram authentication (`L436`, `L565`, `L672`). Unauthenticated runs silently wipe latest-run outputs.
2. **Headless GUI Deadlock Hazard (`telegram_client.py` + `scraper_runner.py`):** `connect()` calls blocking interactive `await client.start()` when unauthorized (`L77–80`). Under `QProcess` or windowed frozen execution (`sys.stdout`/`sys.stderr` rebound to `os.devnull`, stdin non-interactive), an unauthenticated run stalls or aborts mid-run rather than failing fast cleanly.
3. **Absent DPAPI Store & Artifact Exclusions:** No Windows DPAPI encrypted credential store (`credentials.dpapi`) exists yet, and `.gitignore`, `scripts/maintenance/scan_secrets.py`, and `scripts/maintenance/build_distributable_zip.py` do not yet explicitly exclude `*.dpapi` / `*.dpapi.*`.
4. **Offline Self-Test (`--test`) & Shutdown Isolation Constraints:** `open_link_manager.py --test` creates a live `MainWindow` offscreen during `tests/test_link_manager/test_launcher_isolation.py`. Any future startup Telegram session check (`DEC-08`) must be disabled under `--test` (`enable_telegram_startup_check=False`) to preserve offline hermeticity.
5. **Log/UI Secret Redaction Parity Gap:** `udemy_common.logging_utils.redact_sensitive_text()` scrubs international phone numbers (`_INTL_PHONE_RE`), OTP codes (`_OTP_CODE_RE`), and JSON auth keys (`_JSON_SECRET_RE`), whereas `udemy_link_manager.services.scraper_runner.redact_secrets()` (`L77–102`) currently lacks phone, OTP, and JSON redaction parity.

---

## 2. Repository State, Component 1 Preservation & Protected Baselines

All Component 1 uncommitted working-tree edits and all five protected production baselines were verified intact prior to, during, and after the Component 2 readiness audit. No source, test, configuration, dependency, packaging, Git index, or production data file was modified.

### 2.1 Git & Component 1 Working Tree Status

- **Branch:** `phase-7.2`
- **HEAD:** `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`
- **Staged Changes:** None (`git diff --cached` empty)
- **Modified Component 1 Files (3):**
  - `open_link_manager.py` (`4411` bytes, SHA-256 `BE9E9E7867950511A9519E3095D338EFFC961F3A294145063E578D37964F5F18`)
  - `src/udemy_link_manager/services/scraper_runner.py` (`21632` bytes, SHA-256 `CAA303F57E855D4207986E8708CB1E26D0B7753DD470F2890C6F3B28ED983C6D`)
  - `src/udemy_scraper/file_lock.py` (`4471` bytes, SHA-256 `3614F1CDC7A3C56D071F2213862B3875D189968526C7CCD59D18A5DC853896F6`)
- **Untracked Component 1 Files (4):**
  - `src/udemy_common/entry_dispatch.py` (`4940` bytes, SHA-256 `B270036FA0844C603E6ECB066EFD6CB4A33EF04E1F0C3223F2770D7A8880C155`)
  - `tests/test_phase7_3_component1_frozen_dispatch.py` (`23265` bytes, SHA-256 `3FEFAEAC2A945E547EBD3E236005886D40E7B6F58B3A4CE93F909285D40D7E0E`)
  - `LINK_MANAGER_PHASE7_3_COMPONENT1_IMPLEMENTATION_REPORT.md` (`14029` bytes, SHA-256 `F1128F497DC49BE34093E24ABB6B37249EE5E3FABD293C75750B6777072222EB`)
  - `LINK_MANAGER_PHASE7_3_COMPONENT1_INDEPENDENT_REVIEW_REPORT.md` (`15396` bytes, SHA-256 `633A75323E6B29F61080172C9E92CCA7D8CC3697768DA95B968C614BBB108CCE`)

### 2.2 Protected Production Baseline Integrity (`5/5` Verified)

| Artifact | Size (Bytes) | SHA-256 |
| --- | ---: | --- |
| `data/urls/udemy_links.txt` | 661634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` |
| `data/urls/latest_run_links.txt` | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` |
| `data/checkpoints/seen_messages.json` | 129853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` |
| `data/state/opened_links.sqlite3` | 106496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` |
| `dist/udemy_coupon_scraper_hardened.zip` | 299041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` |

*(All five protected baseline hashes and sizes remain untouched on disk.)*

---

## 3. Governing Authority & Component 2 Technical Design Requirements

This section strictly separates **(A) previously approved Phase 7.3 governing decisions (`DEC-01` – `DEC-26`)**, which are authoritative and unmodified, from **(B) Component 2 technical design requirements and audit recommendations (`C2-REQ-01` – `C2-REQ-24`)**, which remain unimplemented proposals awaiting explicit per-component authorization.

### 3.1 Previously Approved Governing Decisions (`DEC-01` – `DEC-26` — Authoritative)

- **`DEC-01`:** Single frozen executable architecture with early `--run-scraper` dispatch (implemented and independently reviewed in Component 1).
- **`DEC-02`:** Integrated GUI authentication wizard using phone, OTP and optional 2FA, with asynchronous `QThread` controller.
- **`DEC-03`:** **Option B: Cooperative cancellation.**
  - GUI Stop action.
  - Safe checkpoints.
  - Preserve completed work.
  - Do not interrupt atomic database operations.
  - Cleanly release resources.
- **`DEC-04`:** Windows DPAPI protection for sensitive credentials, bound to the current Windows user.
- **`DEC-05`:** Automatic session recovery with user confirmation.
- **`DEC-06`:** GUI logout with server-side authorization revocation.
- **`DEC-07`:** Telegram connection status indicator and Authenticate, Retry and Log Out actions.
- **`DEC-08`:** Restore saved sessions asynchronously at application startup.
- **`DEC-09`:** Bounded exponential-backoff network reconnection.
- **`DEC-10`:** Respect Telegram `FloodWait` durations.
- **`DEC-11`:** Never persist or log OTP or 2FA passwords.
- **`DEC-12`:** Safe cancellation of authentication.
- **`DEC-13`:** Never include Telethon session files in ordinary backups, exports or GitHub.
- **`DEC-14`:** Validate session integrity and preserve recoverable sessions.
- **`DEC-15`:** Keep sessions in the resolved user-data directory across upgrades.
- **`DEC-16`:** Privacy-safe structured diagnostics.
- **`DEC-17`:** GUI API ID/API hash settings with DPAPI protection.
- **`DEC-18`:** Explicit credential update and preservation of old working credentials on failure.
- **`DEC-19`:** One shared Telegram authentication coordinator.
- **`DEC-20`:** Graceful shutdown and bounded resource cleanup.
- **`DEC-21`:** Offline-first tests using mocked Telegram APIs.
- **`DEC-22`:** Incremental implementation with acceptance gates.
- **`DEC-23`:** Separate verified GitHub publication commits, **but GitHub publication is NOT currently authorized**.
- **`DEC-24`:** Operator-controlled final release (final release requires explicit operator approval).
- **`DEC-25`:** Separate explicit authorization for every implementation component (`C2.1`, `C2.2`, and `C2.3` each require independent authorization).
- **`DEC-26`:** Authorized only the read-only Component 1 pre-implementation audit.

### 3.2 Component 2 Technical Design Requirements (Proposals — Not New `DEC` Decisions)

The following `C2-REQ-*` items are technical implementation requirements and readiness recommendations derived from this audit. **None of `C2-REQ-01` – `C2-REQ-24` are approved or implemented yet; each requires implementation authorization inside its respective bounded stage (`C2.1`, `C2.2`, or `C2.3`):**

| ID | Proposed Technical Requirement | Related Governing Decision(s) / Origin | Target Stage | Status |
| --- | --- | --- | --- | --- |
| `C2-REQ-01` | **Single-Client Handoff:** `cli.main()` creates, authorizes, and disconnects one `TelegramClient` and hands `client=client` (`Optional[TelegramClient] = None`) to `run_full_scan`, `run_fill_gaps`, and `run_incremental`. | Audit priority §3; preserves direct scanner callers (`owns_client = client is None`) | `C2.1` | Proposed (Not Authorized) |
| `C2-REQ-02` | **Auth-Before-Preparation Execution Order:** Move credential validation, lock acquisition, and connected Telegram authorization verification strictly *before* `clear_latest_run_urls()` and `create_timestamped_backup(label="pre_run")`. | Audit priority §3 (prevents silent wipe of `latest_run_links.txt`) | `C2.1` | Proposed (Not Authorized) |
| `C2-REQ-03` | **Non-Interactive Scraper CLI Guard:** Add `--non-interactive` to `udemy_scraper.cli` and `non_interactive: bool = False` to `telegram_client.connect()`; raise `TelegramAuthenticationRequiredError` without stdin blocking on `client.start()`. | Audit §4 recommendation; prevents `QProcess`/windowed EOF hangs (`DEC-01`) | `C2.1` | Proposed (Not Authorized) |
| `C2-REQ-04` | **Proposed Auth Exit Codes (`10` / `11`):** Return exit code `10` for missing/invalid/rejected API credentials (`TelegramConfigurationError` / `ApiIdInvalidError`) and exit code `11` for missing, unauthorized, expired, or revoked Telegram sessions under `--non-interactive`. | Audit §4 recommendation (not yet implemented behavior) | `C2.1` / `C2.3` | Recommended Default (Awaiting `C2.1`) |
| `C2-REQ-05` | **Legacy Scanner Test Preservation:** Retain default `client=None` on scanner entry points so existing direct `tests/test_incremental.py` & `tests/test_gap_recovery.py` tests remain compatible; update only the two `cli.main()` tests (`L414–460`) + add unauthenticated preservation tests. | `DEC-21` / Audit recommendation | `C2.1` | Proposed (Not Authorized) |
| `C2-REQ-06` | **Dedicated DPAPI Store Location:** Store encrypted API credentials at `RUNTIME_PATHS.data_root / "credentials.dpapi"` (separate from `opened_links.sqlite3`, `.env`, and `APP_ROOT`, honoring `portable.flag` and `UDEMY_DATA_DIR`). | `DEC-04`, `DEC-15`, `DEC-17` | `C2.2` | Proposed (Not Authorized) |
| `C2-REQ-07` | **CurrentUser Windows DPAPI Flags & Cleanup:** Encrypt/decrypt UTF-8 JSON credential payload with `CryptProtectData` / `CryptUnprotectData` using `CRYPTPROTECT_UI_FORBIDDEN = 0x01` (without `CRYPTPROTECT_LOCAL_MACHINE`), freeing native buffers with `LocalFree`. | `DEC-04`, `DEC-17` | `C2.2` | Proposed (Not Authorized) |
| `C2-REQ-08` | **Deterministic Secret Precedence:** Resolve effective Telegram credentials cleanly without polluting `os.environ`: `OS Environment > Encrypted DPAPI Store (credentials.dpapi) > Explicit ENV_FILE (.env)` via non-mutating `.env` reading (`dotenv_values` or explicit pre-env check). | Audit §5 compatibility recommendation | `C2.2` | Proposed (Not Authorized) |
| `C2-REQ-09` | **Fail-Closed Encryption Policy:** Raise `CredentialProtectionError` whenever Windows DPAPI encryption/decryption is unavailable or fails — never silently downgrade to plaintext files or auto-write `.env`. | `DEC-04`, `DEC-11`, `DEC-17` | `C2.2` | Proposed (Not Authorized) |
| `C2-REQ-10` | **Atomic Replace & Preservation on Update Failure:** Validate new API ID/Hash and run an in-memory DPAPI encrypt/decrypt check before atomic temp + `fsync` + `os.replace()`; failed updates leave existing working `credentials.dpapi` intact. | `DEC-18` | `C2.2` | Proposed (Not Authorized) |
| `C2-REQ-11` | **Pure-Python `TelegramAuthService` State Machine:** Implement Qt-free service encapsulating credentials, phone submit, OTP verify, optional `SessionPasswordNeededError` 2FA submit, `FloodWaitError` handling, retries (`DEC-09`), and cancellation (`DEC-12`). | `DEC-02`, `DEC-09`, `DEC-10`, `DEC-12`, `DEC-21` | `C2.2` | Proposed (Not Authorized) |
| `C2-REQ-12` | **Non-Destructive Read-Only Session Probe:** Inspect `.session` via SQLite read-only URI (`?mode=ro`), `PRAGMA quick_check`, schema table checks, and `auth_key` presence without silently deleting recoverable sessions. | `DEC-05`, `DEC-14` | `C2.2` | Proposed (Not Authorized) |
| `C2-REQ-13` | **Server Revocation & Residual Cleanup on Logout:** Execute `await client.log_out()` first, then remove residual local `.session` / `-journal` artifacts while reporting server revocation errors separately from local cleanup. | `DEC-06` | `C2.2` | Proposed (Not Authorized) |
| `C2-REQ-14` | **Scraper Lock Mutual Exclusion for Session Access:** Check / acquire non-blocking `SCRAPER_LOCK_FILE` (`.extractor.lock`) before GUI connect, auth, recovery, or logout mutates `udemy_session.session`. | Audit §7 concurrency safeguard | `C2.2` / `C2.3` | Proposed (Not Authorized) |
| `C2-REQ-15` | **`.gitignore`, Secret Scanner & ZIP Exclusions for `*.dpapi`:** Exclude `credentials.dpapi`, `*.dpapi`, `*.dpapi.*`, and `*.dpapi.bak` in `.gitignore`, `scripts/maintenance/scan_secrets.py`, and `scripts/maintenance/build_distributable_zip.py`. | `DEC-13`, `DEC-16` | `C2.2` | Proposed (Not Authorized) |
| `C2-REQ-16` | **Unified Log & GUI Secret Redaction Parity:** Align `scraper_runner.redact_secrets()` with `udemy_common.logging_utils.redact_sensitive_text()` so phone numbers, OTP codes, passwords, API ID/Hash, and JSON auth fields never appear in GUI logs or diagnostics. | `DEC-11`, `DEC-16` | `C2.2` / `C2.3` | Proposed (Not Authorized) |
| `C2-REQ-17` | **Zero New Third-Party Dependencies:** Rely solely on Python stdlib `ctypes` DPAPI, `Telethon 1.45.0`, and `PySide6`. | Audit scope constraint | All (`C2.1`–`C2.3`) | Proposed Baseline |
| `C2-REQ-18` | **Shared `TelegramAuthCoordinator` (`QThread` + Reaper):** Execute Telethon RPCs inside per-operation `QThread(parent=None)` workers owning a dedicated `asyncio` event loop, registered via `AbandonedWorkerReaper.register_and_start()`, shutting down without `QThread.terminate()`. | `DEC-02`, `DEC-12`, `DEC-19`, `DEC-20` | `C2.3` | Proposed (Not Authorized) |
| `C2-REQ-19` | **`TelegramAuthDialog` Onboarding & Management Modal:** Implement multi-step UI (API Credentials, Phone, OTP, Conditional 2FA Password, Connected Status + Authenticate/Retry/Confirm Recovery/Log Out) wired strictly to the single `TelegramAuthCoordinator`. | `DEC-02`, `DEC-05`, `DEC-06`, `DEC-07`, `DEC-17`, `DEC-18`, `DEC-19` | `C2.3` | Proposed (Not Authorized) |
| `C2-REQ-20` | **`MainWindow` Status Bar & Safe Startup Restore:** Add Telegram status badge + button to `MainWindow` status bar, run asynchronous startup session restoration (`DEC-08`) with user-confirmed recovery (`DEC-05`), and hook coordinator shutdown into `closeEvent()`. | `DEC-05`, `DEC-07`, `DEC-08`, `DEC-19`, `DEC-20` | `C2.3` | Proposed (Not Authorized) |
| `C2-REQ-21` | **Offline `--test` Hermeticity Switch:** Add `enable_telegram_startup_check: bool = True` to `MainWindow.__init__()` and pass `False` from `open_link_manager.py --test` so offline smoke tests make zero network calls. | Audit §6 & `test_launcher_isolation.py` protection | `C2.3` | Proposed (Not Authorized) |
| `C2-REQ-22` | **GUI `--non-interactive` Dispatch & Exit `10`/`11` Recovery:** Keep `build_scraper_command(..., non_interactive: bool = False)` backward-compatible for unit tests, pass `non_interactive=True` from `ScraperRunner.start()`, and surface guided Telegram setup/sign-in prompts on exit `10` / `11` in `ScraperRunnerDialog`. | `DEC-01`, `DEC-02`, Component 1 preservation | `C2.3` | Recommended Default (Awaiting `C2.3`) |
| `C2-REQ-23` | **Offline-First Multi-Layer Test Suite:** Build mocked tests covering every credential, OTP, 2FA, expiration, corruption, FloodWait, reconnect, duplicate-attempt, cancel, DPAPI, logout, shutdown, handoff, and non-destructive failure scenario without live Telegram traffic. | `DEC-21`, Audit §8 | `C2.1`–`C2.3` | Proposed (Not Authorized) |
| `C2-REQ-24` | **Bounded Sub-Component Acceptance Gates:** Gate completion strictly at `C2.1` → `C2.2` → `C2.3`; defer packaging (`.spec`, PyInstaller, Inno Setup) to later components and defer commits/publication per `DEC-23` and `DEC-24`. | `DEC-22`, `DEC-23`, `DEC-24`, `DEC-25` | All | Mandatory Process Rule |

---

## 4. Current Authentication Architecture & Auth-Before-Preparation Trace

### 4.1 Observed Current Defect Path (`cli.py` + `scanner.py` + `telegram_client.py`)

Inspecting `src/udemy_scraper/cli.py` (`L168–247`), `src/udemy_scraper/scanner.py` (`L436–474`, `L565–592`, `L672–740`), `src/udemy_scraper/storage.py` (`L34–53`), `src/udemy_scraper/backup_manager.py` (`L123–127`), and `src/udemy_scraper/telegram_client.py` (`L40–100`) traces the exact execution defect today:

1. `cli.main()` parses args (`L171`), handles `--test` (`L174–176`), validates static `API_ID` / `API_HASH` format (`L180–188`), initializes logging (`L191`), and acquires `.extractor.lock` (`L197`). **No Telegram network check or `.session` authorization check occurs here.**
2. `cli.main()` immediately executes **`clear_latest_run_urls()`** (`L206`), truncating `LATEST_RUN_OUTPUT_FILE` (`data/urls/latest_run_links.txt`) to `0` bytes (`"w"` + `fsync`).
3. `cli.main()` immediately executes **`create_timestamped_backup(label="pre_run")`** (`L214`) across `SEEN_FILE`, `seen_messages_backup.json`, and `OUTPUT_FILE` (`backup_manager.py` `L123–127`).
4. Only *after* steps 2 and 3 does `cli.main()` load checkpoints/URLs (`L225–226`) and dispatch to `run_full_scan` (`L238`), `run_fill_gaps` (`L240`), or `run_incremental` (`L242`).
5. Each scanner entry point independently calls `await connect(SESSION_NAME, API_ID, API_HASH)` (`scanner.py` `L436`, `L565`, `L672`).
6. Inside `telegram_client.py` (`L77–80`), if `not await client.is_user_authorized()`, `connect()` invokes interactive `await client.start()`, attempting terminal stdin prompts for phone number and OTP codes.

**Impact:**
- Running without an active Telegram session, or with revoked keys or rejected API ID/hash (`ApiIdInvalidError`), wipes `latest_run_links.txt` to 0 bytes and writes an unnecessary `pre_run` backup snapshot before authentication even begins.
- Invoking the scraper from `ScraperRunner` (`QProcess`) or a windowed frozen binary (`console=False` with streams routed to `os.devnull`) stalls waiting on stdin or aborts with an unhandled EOF error instead of reporting an actionable exit code.

### 4.2 Proposed `C2.1` Corrected Execution & Single-Client Handoff Flow (`C2-REQ-01` – `C2-REQ-05`)

Under the proposed `C2.1` design (awaiting operator authorization):

```
parse_args(argv) [--non-interactive supported]
   │
   ├─► --test ─► offline self-tests ─► exit 0
   │
   ▼
Resolve + validate API credentials (OS env / DPAPI [added in C2.2] / .env)
   │  └─ missing/placeholder/invalid ──► stderr + clean SystemExit(10) [proposed]
   ▼
setup_logging() + acquire_lock()
   │  └─ lock held ──► SystemExit(1)
   ▼
try:
   connect(SESSION_NAME, api_id, api_hash, non_interactive=args.non_interactive)
      │  ├─ invalid API ID/Hash (ApiIdInvalidError) ──► disconnect + exit(10) [proposed]
      │  ├─ non_interactive & unauthorized / AuthKey*Error / SessionRevokedError ──► disconnect + exit(11) [proposed]
      │  └─ network retries exhausted (DEC-09) ──► non-zero error exit (data untouched!)
      ▼
   [AUTH CONFIRMED — NO EARLIER WRITES HAPPENED]
   clear_latest_run_urls()
   create_timestamped_backup(label="pre_run") + verify_backup_integrity()
   load_checkpoint() + load_existing_urls()
   await run_full_scan / run_fill_gaps / run_incremental(..., client=client)
finally:
   await safe disconnect(client) [if created by cli.main()]
   release_lock()
```

### 4.3 Direct Scanner Callers & Existing Test Compatibility

All direct scanner tests in `tests/test_incremental.py` and `tests/test_gap_recovery.py` mock `udemy_scraper.scanner.connect` and call `run_incremental`, `run_full_scan`, or `run_fill_gaps` without passing `client`. Retaining `client: Optional[TelegramClient] = None` with `owns_client = client is None` (`C2-REQ-01`, `C2-REQ-05`) keeps all direct scanner unit tests **100% compatible with zero signature breakage**.

Only two existing `cli.main()` tests in `tests/test_incremental.py` (`test_cli_main_clears_latest_run_file_before_scan` `L414–437` and `test_cli_main_aborted_safety_backup_does_not_leave_stale_latest_run_file` `L439–460`) invoke `cli.main()` without mocking `connect()`. Under `C2.1`, those two tests will patch `udemy_scraper.cli.connect` with an authorized mock client, alongside new `C2.1` tests asserting that missing credentials (`10` proposed) and unauthorized/revoked sessions (`11` proposed) leave `latest_run_links.txt` byte-for-byte unchanged and create zero `pre_run` backups.

---

## 5. Telethon `1.45.0` Runtime Verification & Error Mapping

Read-only runtime inspection against the workspace Python 3.12 environment (`Telethon 1.45.0`) verified exact method signatures and `telethon.errors` classes:

| Verified API / Attribute | Observed Signature / Schema (`Telethon 1.45.0`) | Component 2 Role (`C2.1` – `C2.3`) |
| --- | --- | --- |
| `TelegramClient.is_user_authorized(self) -> bool` | Async boolean check | Pre-scan auth verification (`C2.1`) and startup/wizard state inspection (`C2.2`/`C2.3`) |
| `TelegramClient.get_me(self, input_peer=False)` | Returns signed-in `User` entity | Status display (`username`/masked identity) & health confirmation (`DEC-07`, `DEC-14`) |
| `TelegramClient.send_code_request(self, phone, *, force_sms=False, _retry_count=0)` | Returns `SentCode` (`phone_code_hash`) | Step 2 phone submission (`DEC-02`, `C2.2`) |
| `TelegramClient.sign_in(self, phone=None, code=None, *, password=None, bot_token=None, phone_code_hash=None)` | Supports OTP code & `SessionPasswordNeededError` -> `password=...` | Step 3 OTP verification & Step 4 2FA unlock (`DEC-02`, `C2.2`) |
| `TelegramClient.log_out(self) -> bool` | Server auth revocation + local session removal | Clean GUI Logout button (`DEC-06`, `C2.2`) |
| `SQLiteSession` schema tables | Verified 5 tables: `['version', 'sessions', 'entities', 'sent_files', 'update_state']` | Read-only SQLite session integrity inspection (`DEC-14`, `C2.2`) |
| Verified `telethon.errors` classes | `ApiIdInvalidError`, `PhoneNumberInvalidError`, `PhoneNumberBannedError`, `PhoneCodeInvalidError`, `PhoneCodeExpiredError`, `SessionPasswordNeededError`, `PasswordHashInvalidError`, `FloodWaitError`, `AuthKeyUnregisteredError`, `AuthKeyDuplicatedError`, `SessionRevokedError`, `UserDeactivatedBanError`, `RPCError` | Clean mapping to proposed exit codes (`10`/`11`), retry/backoff (`DEC-09`), `FloodWait` timers (`DEC-10`), 2FA prompts (`DEC-02`), and re-auth (`DEC-05`, `DEC-14`) |

---

## 6. Windows DPAPI & Credential Protection Architecture (`DEC-04`, `DEC-17`, `DEC-18`)

### 6.1 Verified Stdlib DPAPI Mechanism (`C2-REQ-06` – `C2-REQ-10`)

A controlled read-only probe in Python 3.12 (`ctypes.windll.crypt32.CryptProtectData` and `CryptUnprotectData` with `CRYPTPROTECT_UI_FORBIDDEN = 0x01`, zero `CRYPTPROTECT_LOCAL_MACHINE`, and `ctypes.windll.kernel32.LocalFree`) completed a full memory encryption/decryption roundtrip (`out_len=288`, `DPAPI_ROUNDTRIP_OK=True`) without external dependencies (`C2-REQ-17`).

### 6.2 Proposed Credential Store & Precedence Rules (`C2.2`)

- **Storage Path (`DEC-04`, `DEC-15`):** `RUNTIME_PATHS.data_root / "credentials.dpapi"`, remaining isolated from `APP_ROOT`, `.env`, and `opened_links.sqlite3` while automatically honoring `portable.flag`, `UDEMY_DATA_DIR`, and installed `%LOCALAPPDATA%\UdemyLinkManager`.
- **Encrypted Envelope Structure:** UTF-8 JSON wrapper holding metadata only (`{"format": "dpapi-v1", "scope": "CurrentUser", "ciphertext_b64": "..."}`) protecting an encrypted JSON payload (`{"schema_version": 1, "api_id": <int>, "api_hash": "<str>"}`).
- **Resolution Precedence (`C2-REQ-08`):** `OS Environment > Encrypted DPAPI Store (credentials.dpapi) > Explicit ENV_FILE (.env)`.
  > **Important `config/settings.py` Compatibility Finding:** Currently `config/settings.py` (`L58`) calls `load_env_explicit(ENV_FILE, override=False)`, mutating `os.environ` from `.env` at import time. In `C2.2`, resolving `.env` via a non-mutating reader (`dotenv_values(ENV_FILE)`) or evaluating `os.environ` *before* loading `.env` ensures DPAPI cleanly outranks `.env` while OS environment overrides continue taking top precedence.
- **Preservation on Failure & Fail-Closed Guarantee (`DEC-18`, `C2-REQ-09`, `C2-REQ-10`):** Saving new API credentials validates `api_id`/`api_hash` via `udemy_common.env_config`, performs an in-memory DPAPI encrypt/decrypt check, writes a temp sibling file with `flush` + `os.fsync()`, and swaps atomically via `os.replace()`. Existing working credentials are never overwritten on invalid input or DPAPI failure, and unavailability raises `CredentialProtectionError` instead of falling back to plaintext files.
- **Profile Portability Behavior:** `CurrentUser` DPAPI keys bind to the active Windows user security principal. Copying a portable folder (`portable.flag`) to another Windows account or machine fails decryption cleanly (`CredentialProtectionError`) and guides the user to re-enter API credentials once on the new profile without corrupting session data.

---

## 7. Session Storage, Integrity, Lock Coordination, Logout & Worker Shutdown

### 7.1 Session Locations, Permissions & Non-Destructive Recovery (`DEC-05`, `DEC-14`, `DEC-15`)

- **Path Resolution:** `RUNTIME_PATHS.session_file_stem` resolves to `DATA_ROOT / "sessions" / "udemy_session"` (`udemy_common/paths.py` `L332, L354`), keeping session files under the writable user-data root across application upgrades.
- **Read-Only Health Probe (`C2-REQ-12`):** Before connecting or advising deletion, read-only SQLite inspection (`file:<path>?mode=ro`, `uri=True`, `PRAGMA quick_check`) checks existence, non-empty size, required Telethon tables (`version`, `sessions`, `entities`, `sent_files`, `update_state`), and presence of a non-empty `auth_key` row (`DEC-14`). Corrupt or unreadable files are surfaced for explicit user confirmation (`DEC-05`) rather than silently deleted.
- **Lock Mutual Exclusion (`C2-REQ-14`):** `SCRAPER_LOCK_FILE` (`.extractor.lock`, `file_lock.py`) is checked / non-blockingly acquired before GUI authentication, session recovery, or logout mutates `udemy_session.session`. If a background scrape holds the lock, GUI auth actions advise waiting until completion.
- **Logout Cleanup (`DEC-06`, `C2-REQ-13`):** Executes `await client.log_out()` for server-side authorization revocation, disconnects cleanly, removes any residual `.session` / `-journal` file left behind, and distinguishes server revocation failure (e.g., offline) from local file state.

### 7.2 GUI Authentication Architecture & Shutdown Safety (`DEC-02`, `DEC-19`, `DEC-20`)

Inspecting `AnalyticsCoordinator` (`src/udemy_link_manager/ui/analytics_models.py` `L1189–1270`), `MainWindow` (`src/udemy_link_manager/ui/main_window.py` `L102–116`, `L230–257`, `L565–614`), `ScraperRunner` (`src/udemy_link_manager/services/scraper_runner.py` `L155–204`, `L340–380`), `ScraperRunnerDialog` (`src/udemy_link_manager/ui/scraper_dialog.py` `L276–288`), and `open_link_manager.py` (`L73–95`) yields the minimal safe GUI design (`C2.3`):

1. **One Shared Coordinator (`DEC-19`):** `TelegramAuthCoordinator` (`QObject`) owned/wired cleanly in `MainWindow`, executing discrete Telethon steps via single-purpose `QThread(parent=None)` workers (strictly `parent=None` per `analytics_models.py` `L1198`) registered with `AbandonedWorkerReaper.register_and_start(worker)`. Each worker owns and cleanly closes its own `asyncio` event loop and `TelegramClient` in `try ... finally`. Holding discrete short-lived RPC calls with `(phone, phone_code_hash)` kept strictly in worker/service memory (never disk or logs per `DEC-11`) prevents lingering open sockets while a user types an OTP or 2FA password and makes cancellation/shutdown instantaneous (`DEC-12`, `DEC-20`).
2. **Shutdown Governance (`DEC-20`):** `MainWindow.closeEvent()` shuts down `telegram_auth_coordinator` cleanly via cooperative cancel + `worker.wait(timeout_ms)` + `AbandonedWorkerReaper.mark_abandoned(worker)` — never calling `QThread.terminate()`.
3. **`MainWindow` Status & Offline `--test` Isolation (`DEC-07`, `DEC-08`, `C2-REQ-21`):** Status bar adds Telegram status badge + Authenticate / Retry / Log Out action entry next to `lbl_browser_preference` / `btn_preferences` (`main_window.py` `L236–256`). Adding `enable_telegram_startup_check: bool = True` to `MainWindow.__init__()` and passing `False` in `open_link_manager.py --test` keeps [test_launcher_isolation.py](file:///d:/Udemy-Coupon-Scraper-from-CourseFolder-Telegram/tests/test_link_manager/test_launcher_isolation.py) fast and 100% network-free.
4. **Runner Onboarding & Component 1 Compatibility (`C2-REQ-22`):** Extending `build_scraper_command(..., non_interactive: bool = False)` preserves existing Component 1 unit assertions while `ScraperRunner.start()` explicitly passes `non_interactive=True`. `ScraperRunnerDialog` intercepts proposed exit codes `10` (API Credentials) and `11` (Telegram Login Required) to offer direct onboarding via `TelegramAuthDialog` and guided retry.

---

## 8. Security, Secret Redaction & Archive/Backup Privacy (`DEC-11`, `DEC-13`, `DEC-16`)

- **Backup & Export Exclusion Audit (Verified Clean):** Inspection of `src/udemy_scraper/backup_manager.py`, `src/udemy_link_manager/services/export_service.py`, `analytics_export_service.py`, `analytics_json_export_service.py`, `analytics_pdf_export_service.py`, `tracking_db.py`, and `dialogs.py` confirms **zero** inclusion of `.session`, `.env`, API credentials, phone numbers, OTPs, or 2FA secrets (`opening_sessions` in analytics refers strictly to batch link-opening runs).
- **Redaction Parity Fix (`DEC-11`, `DEC-16`, `C2-REQ-16`):** `udemy_common.logging_utils.redact_sensitive_text()` (`L76–105`) scrubs `_INTL_PHONE_RE`, `_OTP_CODE_RE`, `_JSON_SECRET_RE`, `_KV_SECRET_RE`, and `_BOT_TOKEN_RE`. `scraper_runner.redact_secrets()` (`L77–102`) should reuse or delegate to that same shared scrubber before forwarding child-process output lines to `ScraperRunnerDialog`.
- **Exclusion Hardening (`DEC-13`, `C2-REQ-15`):** `.gitignore` (`L1–66`), `scripts/maintenance/scan_secrets.py`, and `scripts/maintenance/build_distributable_zip.py` already exclude `.env`, `*.session`, `*.session-journal`, `sessions/`, and `backups/`, and should add explicit exclusions for `credentials.dpapi`, `*.dpapi`, `*.dpapi.*`, and `*.dpapi.bak`.

---

## 9. File Inventory, Offline Test Design & Proposed Component 2 Sequence

### 9.1 Proposed Sub-Component Breakdown & Acceptance Criteria (`DEC-22`, `DEC-25`)

#### Stage `C2.1` — Headless Auth Guard, `--non-interactive`, Exit Recommendations & Single-Client Handoff *(NOT AUTHORIZED)*
- **Files Modified:** `src/udemy_scraper/telegram_client.py`, `src/udemy_scraper/scanner.py`, `src/udemy_scraper/cli.py`, `tests/test_incremental.py` (`L414–460` only).
- **Files Created:** `tests/test_phase7_3_component2_1_auth_guard.py`.
- **Acceptance Criteria:** `--non-interactive` supported; `connect()` never blocks on `client.start()` when `non_interactive=True`; missing/rejected API credentials exit `10` (proposed) and missing/expired/revoked sessions exit `11` (proposed); failed auth/connect leaves `latest_run_links.txt` byte-for-byte unchanged and creates zero `pre_run` backups; single `TelegramClient` handed to `run_incremental`, `run_full_scan`, `run_fill_gaps` and disconnected once in `finally`; all existing tests + `main.py --test` + `open_link_manager.py --test` pass; independent review completes before `C2.2`.

#### Stage `C2.2` — Windows DPAPI Store, Session Inspector, Logout, Exclusions & `TelegramAuthService` *(NOT AUTHORIZED)*
- **Files Created:** `src/udemy_common/credential_store.py`, `src/udemy_common/telegram_auth_service.py`, `tests/test_phase7_3_component2_2_dpapi_and_auth_service.py`.
- **Files Modified:** `config/settings.py`, `src/udemy_scraper/config.py`, `src/udemy_common/env_config.py`, `.gitignore`, `scripts/maintenance/scan_secrets.py`, `scripts/maintenance/build_distributable_zip.py`, `tests/test_security.py`.
- **Acceptance Criteria:** Controlled Windows DPAPI roundtrip tests pass + mocked DPAPI-unavailable tests raise `CredentialProtectionError` fail-closed; failed credential updates preserve prior `credentials.dpapi` (`DEC-18`); `OS env > DPAPI > .env` precedence verified; read-only session inspector detects valid/missing/corrupt/uninitialized sessions without destructive deletion (`DEC-14`); mocked `TelegramAuthService` covers phone submit, OTP success/invalid/expired, 2FA `SessionPasswordNeededError`/invalid password, `FloodWaitError`, network retry (`DEC-09`), duplicate attempts, cancellation (`DEC-12`), `.extractor.lock` contention, logout revocation & cleanup (`DEC-06`); `scan_secrets.py` reports 0 findings including negative ZIP/repo `*.dpapi` checks.

#### Stage `C2.3` — GUI Coordinator, Onboarding Wizard, `MainWindow` Status & Runner Integration *(NOT AUTHORIZED)*
- **Files Created:** `src/udemy_link_manager/ui/telegram_auth_coordinator.py`, `src/udemy_link_manager/ui/telegram_auth_dialog.py`, `tests/test_phase7_3_component2_3_gui_onboarding.py`.
- **Files Modified:** `src/udemy_link_manager/ui/main_window.py`, `open_link_manager.py`, `src/udemy_link_manager/services/scraper_runner.py`, `src/udemy_link_manager/ui/scraper_dialog.py`.
- **Acceptance Criteria:** Single shared `TelegramAuthCoordinator` runs off UI thread via `QThread(parent=None)` + `AbandonedWorkerReaper`; async startup session restore (`DEC-08`) + user-confirmed recovery (`DEC-05`) work cleanly while `open_link_manager.py --test` skips network checks; `closeEvent()` shuts down safely during in-flight auth without `QThread.terminate()` (`DEC-20`); `ScraperRunner.start()` forwards `--non-interactive`; `ScraperRunnerDialog` intercepts proposed exit codes `10`/`11` with onboarding action & retry; `redact_secrets` masks OTP/2FA/phone/API credentials in UI logs (`DEC-11`, `DEC-16`); all Qt offscreen, Component 1, and `test_launcher_isolation.py` suites pass.

### 9.2 Offline-First Test Matrix (`DEC-21`, `C2-REQ-23`)

All Component 2 tests will run completely offline using mocked Telethon clients and temporary directories (zero real credentials or live Telegram accounts):
- **Auth & CLI Non-Destructive Suite (`C2.1`):** Missing/invalid/placeholder API credentials, missing/unauthorized/expired/revoked sessions, authorized session handoff across all 3 scan modes (`incremental`, `full`, `fill_gaps`), verification that auth failure preserves `latest_run_links.txt` byte-for-byte and creates no `pre_run` backup.
- **DPAPI & Service Suite (`C2.2`):** Windows CurrentUser DPAPI roundtrip (requiring controlled Windows environment for native `crypt32` verification), unavailable/tampered DPAPI fail-closed error, credential update success vs failure preservation, OTP success/failure, 2FA success/failure, session expiration/revocation/corruption, `FloodWaitError`, network interruption & backoff reconnect, duplicate auth guard, cancellation, logout success & server-offline local cleanup, secret redaction, and `.dpapi`/`.session` exclusion assertions.
- **Qt GUI & Lifetime Suite (`C2.3`):** Offscreen `TelegramAuthCoordinator` signal delivery, shutdown during active auth worker without `QThread.terminate()`, startup session restore vs `--test` isolation (`open_link_manager.py --test`), `ScraperRunnerDialog` exit `10`/`11` guidance flow, and production baseline hash invariance.

---

## 10. Proposed `C2.1` / `C2.2` / `C2.3` Design Defaults, Unresolved Technical Questions & Authorization Status

*(Note: Approved governing decisions `DEC-01` – `DEC-26` remain in force and do not require re-approval. Only the narrow technical implementation defaults below await operator confirmation alongside per-component authorization.)*

### 10.1 Proposed Technical Design Defaults Awaiting Component Authorization

1. **Proposed `C2.1` Exit Codes (`10` and `11`):** Confirm using exit code `10` for missing/invalid/rejected API credentials (`TelegramConfigurationError` / `ApiIdInvalidError`) and exit code `11` for missing/expired/revoked user session in `--non-interactive` mode (`C2-REQ-04`).
2. **Proposed `C2.1` Legacy `connect()` Parameter Default:** Confirm adding `non_interactive: bool = False` as an optional keyword parameter on `connect()` so existing `connect(session, api_id, api_hash)` callers remain unaffected unless `--non-interactive` / `non_interactive=True` is supplied.
3. **Proposed `C2.3` `build_scraper_command()` Parameter Default:** Confirm keeping `non_interactive: bool = False` on `build_scraper_command()` (preserving Component 1 unit tests unchanged) while `ScraperRunner.start()` explicitly passes `non_interactive=True` (`C2-REQ-22`).
4. **Proposed `C2.2`/`C2.3` Two-Step Auth Reconnect Verification:** Confirm validating in `C2.2` mocked/protocol tests that discrete short-lived RPC workers passing `(phone, phone_code_hash)` purely in memory cleanly transition `send_code_request` -> OTP `sign_in` -> `SessionPasswordNeededError` -> `sign_in(password=...)` on `.session` without keeping an idle socket open while waiting for user input (`C2-REQ-18`).

### 10.2 Component Authorization Status Matrix

| Work | Status |
|---|---|
| Component 1 implementation | Complete |
| Component 1 independent review | PASS WITH NON-BLOCKING FINDINGS |
| Component 2 readiness audit | Complete |
| C2.1 implementation | NOT AUTHORIZED |
| C2.2 implementation | NOT AUTHORIZED |
| C2.3 implementation | NOT AUTHORIZED |
| GitHub publication | NOT AUTHORIZED |
| Packaging | NOT AUTHORIZED |

---

## 11. Explicit Exclusions (Remains Prohibited / Out of Scope)

- **No Component 2 Code Edits Without Authorization (`DEC-25`):** `C2.1`, `C2.2`, and `C2.3` remain **NOT AUTHORIZED**. Zero application, test, configuration, dependency, or database files were altered during this audit.
- **No Packaging Work:** PyInstaller `.spec` files, frozen executable bundling, icon/UPX settings, Inno Setup installers, and Windows clean-VM packaging remain **NOT AUTHORIZED**.
- **No GitHub Publication (`DEC-23`):** Staging, committing, pushing, tagging, or modifying remote `main` / `phase-7.2` remains **NOT AUTHORIZED**.
- **No Live Telegram Auth or Production Data Access:** Real phone numbers, OTP/2FA inputs, live Telegram network scans, and edits to any of the five protected baselines remain strictly prohibited.

---

## 12. Final Readiness Verdict

**Audit Verdict: `WARN` — Technically Ready for Bounded Sequential Implementation Starting with `C2.1` Upon Explicit Operator Authorization.**

With `DEC-01` – `DEC-26` preserved as the governing baseline and `C2-REQ-01` – `C2-REQ-24` separating technical design proposals cleanly from approved decisions, executing `C2.1` → `C2.2` → `C2.3` incrementally resolves the auth-before-preparation data-wipe bug, eliminates headless `QProcess` stdin stalls, secures API credentials fail-closed under Windows DPAPI, keeps Component 1 dispatch and `open_link_manager.py --test` intact, and leaves all five protected baselines unchanged.
