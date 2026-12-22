# Phase 7.3 — Read-Only Pre-Implementation Audit Report

**Project:** Udemy Coupon Scraper + Telegram Link Manager  
**Repository:** `https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram`  
**Audited Branch / Commit:** `phase-7.2` at `6b8d27370c66bee1e5a7150b8d2582b1f088c5ca`  
**Audit Date:** 2026-12-07  
**Operating Mode:** Strictly Read-Only Audit & Architecture Design (**Phase 7.3 implementation NOT started / NOT authorized**)

> **Evidence Classification Key Used Throughout This Document:**
> - **Verified Fact:** Directly observed in repository files at commit `6b8d27370c66bee1e5a7150b8d2582b1f088c5ca`, GitHub API/remote state, or read-only diagnostic commands executed on Windows 11 (`Python 3.12.10`, `Telethon 1.45.0`, `PySide6`).
> - **Recommendation / Design:** Proposed implementation architecture for Phase 7.3 derived from verified constraints.
> - **Assumption / Open Decision:** Environment behavior or product policy requiring explicit operator confirmation prior to implementation.

---

## 1. Verified Repository, Branch, and Baseline State

All opening checks succeeded prior to inspection:

| Check Item | Verified Result |
|---|---|
| Repository visibility | **PUBLIC** (`private=False`, `default_branch=main`) |
| `origin/main` commit | `23d2412927f77d0045bfdc440742d22cb8aedba0` (untouched) |
| Local & `origin/phase-7.2` HEAD | `6b8d27370c66bee1e5a7150b8d2582b1f088c5ca` (exact match) |
| Working tree cleanliness | Clean (`git status --porcelain` empty prior to authoring this report) |
| Phase 7.2 reports on GitHub | Confirmed HTTP `200` on `raw.githubusercontent.com`: `LINK_MANAGER_PHASE7_2_RUNTIME_PATH_EXTERNALIZATION_AND_CONFIG_LOGGING_REPORT.md` (`22,471` B) and `LINK_MANAGER_PHASE7_2_INDEPENDENT_GITHUB_REVIEW_REPORT.md` (`12,635` B) |
| Packaging artifacts in repo | `[]` (no `.spec`, `.iss`, `.wxs`, or PyInstaller configuration files exist yet; `pyproject.toml` lists optional `gui` / `resolver` / `dev` groups) |

### Protected Production Baseline Integrity (`5/5` Exact Match)

| Protected Baseline | Size (B) | Verified SHA-256 | Status |
|---|---:|---|---|
| `data/urls/udemy_links.txt` | `661,634` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **EXACT MATCH** |
| `data/urls/latest_run_links.txt` | `0` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **EXACT MATCH** |
| `data/checkpoints/seen_messages.json` | `129,853` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **EXACT MATCH** |
| `data/state/opened_links.sqlite3` | `106,496` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **EXACT MATCH** |
| `dist/udemy_coupon_scraper_hardened.zip` | `299,041` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **EXACT MATCH** |

---

## 2. Existing Architecture & Observed Code References

### 2.1 Entry Points & Frozen Execution Blockers (**Verified Facts**)
1. **`open_link_manager.py` (L26–34, L61–128):** Inserts `src/` and `<REPO_ROOT>` into `sys.path`, then **unconditionally imports `from udemy_link_manager.app import run_app` at module top level (L34)** before parsing CLI arguments (`if "--test" in sys.argv:` at L62).
   - Because `src/udemy_link_manager/app.py` (L15–30) imports `PySide6.QtCore`, `PySide6.QtWidgets`, `MainWindow`, `AbandonedWorkerReaper`, and `DARK_THEME_QSS` at import time, any invocation passing through `open_link_manager.py` currently loads the full Qt GUI stack unconditionally.
2. **`main.py` (L39–50):** Standalone CLI entry script adding `src/` and `_root` to `sys.path`, importing `udemy_scraper.cli.main`, and calling `asyncio.run(main())`. Zero `PySide6` dependency.
3. **`src/udemy_link_manager/services/scraper_runner.py`:**
   - L30: `DEFAULT_SCRAPER_ENTRY_SCRIPT: Path = APP_ROOT / "main.py"`.
   - L154–190 (`build_scraper_command()`): Sets `executable = str(python_executable or sys.executable)` and `args = [str(entry_script or DEFAULT_SCRAPER_ENTRY_SCRIPT), ...]`.
   - L337–340 (`ScraperRunner.start()`): Requires `Path(args[0]).exists()`, immediately aborting with `"Scraper entry script not found: ..."` if `args[0]` is a CLI dispatch flag (e.g. `--run-scraper`) or if `main.py` is absent in a frozen `--onedir` distribution.
   - L354: Calls `proc.setWorkingDirectory(str(self._project_root))` (`APP_ROOT`) and inherits parent environment (`QProcess` default when `setProcessEnvironment()` is not called).
   - **Why frozen mode breaks today:** In a PyInstaller `--onedir` build (`UdemyLinkManager.exe`), `sys.executable` is `UdemyLinkManager.exe`, not `python.exe`. Even if `main.py` were copied beside the `.exe`, passing `main.py` to `UdemyLinkManager.exe` would launch a second GUI instance, collide on `InstanceLock` (`app.py` L81), show the duplicate-instance warning dialog, and exit `0`.
   - **Regression test constraint (`tests/test_link_manager/test_phase6_3_2_scraper_runner.py` L76–95):** Existing tests explicitly assert that in source-dev mode `DEFAULT_SCRAPER_ENTRY_SCRIPT == PROJECT_ROOT / "main.py"` and `build_scraper_command()` returns `(sys.executable, [str(PROJECT_ROOT / "main.py")])`.

### 2.2 Shared Runtime Paths & Environment Resolution (**Verified Facts**)
- `src/udemy_common/paths.py` (`resolve_runtime_paths()` L238–360) separates `app_root`, `bundle_root`, `user_data_root`, `portable_root`, and `data_root` with precedence: `UDEMY_DATA_DIR` > `portable.flag`/`UDEMY_APP_MODE=portable` > `installed` (`%LOCALAPPDATA%\UdemyLinkManager`) > `source_dev` (`APP_ROOT`).
- `config/settings.py` (L43–87) binds `ENV_FILE`, `SESSION_NAME` (`sessions/udemy_session`), `SEEN_FILE`, `OUTPUT_FILE`, `LATEST_RUN_OUTPUT_FILE`, `LOG_FILE`, `LOCK_FILE`, and `SCRAPER_BACKUPS_DIR` to `RUNTIME_PATHS`, and calls `load_env_explicit(ENV_FILE, override=False)` before reading `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, and `TELEGRAM_CHANNEL`.
- **Important coupling observation:** `config/settings.py` parses `API_ID` and `API_HASH` once at import time (`L67–71`), and `src/udemy_scraper/cli.py` / `scanner.py` import those module constants (`L35–44`, `L43–56`). Any credential edits saved to `ENV_FILE` while the GUI runs will automatically be picked up by a *newly spawned* scraper subprocess (`--run-scraper`), **provided** parent OS env vars do not already shadow `TELEGRAM_API_ID` / `TELEGRAM_API_HASH`.

### 2.3 Telegram Client Auth & `QProcess` Stdin Behavior (**Verified Facts**)
- **`src/udemy_scraper/telegram_client.py` (L68–105):**
  1. Validates `api_id` / `api_hash` via `validate_telegram_credentials()` prior to creating `sessions/` or instantiating `TelegramClient(session, valid_api_id, valid_api_hash)`.
  2. Connects with up to `CONNECT_RETRIES = 5` retries on `(ConnectionError, OSError, asyncio.TimeoutError)`.
  3. At L77–80:
     ```python
     if not await client.is_user_authorized():
         await client.start()
     ```
- **`src/udemy_link_manager/services/scraper_runner.py` (L452):** Calls `self._process.closeWriteChannel()` inside `_on_process_started()`, closing child stdin immediately.
- **Empirical Windows 11 / PySide6 Probe (`python.exe` and `pythonw.exe` under `QProcess.closeWriteChannel()`):**
  - `sys.stdin is None` -> `False` (closed pipe handle exists).
  - `sys.stdin.isatty()` -> `False`.
  - Calling `input(...)` (as `TelegramClient.start()` does when unauthorized) immediately raises **`EOFError: EOF when reading a line`**, which is *not* caught by `telegram_client.py` L84, crashing the scraper subprocess with traceback/exit code `1`.
- **Empirical Windows 11 GUI-Subsystem (`pythonw.exe`, equivalent to PyInstaller `console=False`) Probe:**
  1. Redirected stdout/stderr pipes via `QProcess` work cleanly with `pythonw.exe`: `OUT_OK` and `ERR_OK` arrived on `readyReadStandardOutput`/`readyReadStandardError` with `NormalExit` code `0`.
  2. **CRITICAL DISCOVERY — Pipe Encoding Crash (`cp1252`):** Under a clean Win32 `QProcessEnvironment` lacking `PYTHONIOENCODING` / `PYTHONUTF8`, redirected pipes on Windows default `sys.stdout.encoding` to **`cp1252`**. Printing `'═'` (`U+2550`) raised an uncaught **`UnicodeEncodeError: 'charmap' codec can't encode character '\u2550'`** and exited with code `1`. Code paths in `scanner.py` (L427 `log.info("═" * 55)`), `cli.py` (L84 `"…"`), and `url_resolver.py` (L175 `"…"`) emit these characters directly.
- **Installed `Telethon 1.45.0` Auth API Verified:** `TelegramClient.send_code_request(phone, *, force_sms=False) -> SentCode` (`phone_code_hash`), `TelegramClient.sign_in(phone=..., code=..., *, password=..., phone_code_hash=...)`, and documented exceptions `SessionPasswordNeededError`, `PhoneNumberInvalidError`, `PhoneCodeInvalidError`, `PhoneCodeExpiredError`, `PasswordHashInvalidError`, `FloodWaitError`, `AuthKeyUnregisteredError`, and `ApiIdInvalidError`.

### 2.4 Process Lifecycle, Locking & Shutdown Contract (**Verified Facts**)
- **`src/udemy_scraper/file_lock.py` (L42–107):** Uses `msvcrt.locking(..., msvcrt.LK_NBLCK, 1)` on `LOCK_FILE` (`DATA_ROOT / ".extractor.lock"`). Notice `acquire_lock()` uses `open(path, "w")` (truncating if uncontested, failing with `OSError` when another handle locks byte `0`), whereas `check_external_scraper_lock()` in `scraper_runner.py` (L116) opens `"r+b"` so probing never truncates/deletes an active lock. OS kernel releases the byte lock automatically if the scraper crashes.
- **`src/udemy_scraper/cli.py` (L70–91, L169, L244–246):** Installs `SIGINT` / `SIGTERM` handlers (no Windows console `CTRL_BREAK_EVENT` / IPC stop mechanism) and releases `LOCK_FILE` inside `finally:`.
- **`src/udemy_link_manager/ui/main_window.py` (L565–613, L1727–1749):** `MainWindow.closeEvent()` refuses closing (`event.ignore()`) while `scraper_runner.is_running()` is `True`, defers `ScraperFileWatcher` notifications mid-run, waits up to `2000 ms` on `OpeningWorker` (delegating remaining workers to `AbandonedWorkerReaper`), and keeps `supports_graceful_stop = False` (`scraper_dialog.py` L153–159).

---

## 3. Proposed Phase 7.3 Architecture (**Recommendations**)

### 3.1 Frozen Executable Dispatch: `--run-scraper` Single Binary vs Companion Executable

#### Comparison Matrix

| Criterion | Option A: Single EXE + Early `--run-scraper` Dispatch (**Recommended Primary**) | Option B: Companion `UdemyScraper.exe` CLI Binary |
|---|---|---|
| Binary count in `--onedir` payload | **1 PE executable** (`UdemyLinkManager.exe`) | **2 PE executables** (`UdemyLinkManager.exe` + `UdemyScraper.exe`) |
| SmartScreen / AV false-positive & signing cost | **Lower** (single executable builds reputation / single signature) | **Higher** (two unsigned executables trigger separate Defender/SmartScreen warnings; risk of AV quarantining only `UdemyScraper.exe`) |
| PyInstaller spec complexity (Phase 7.4) | **Simpler** (single `Analysis` / `COLLECT`; no multi-target `MERGE` dedup) | Requires `MERGE` or duplicated `_internal/` dependencies |
| GUI exclusion & lock isolation | **Full** if dispatch runs *before* importing `udemy_link_manager.app` or `PySide6` | Natural OS process isolation (never includes `PySide6` unless merged) |
| `QProcess` pipe capture on Windows | **Verified working** (`pythonw.exe` probe succeeded cleanly on `stdout`/`stderr`) | Native CUI (`console=True` + `CREATE_NO_WINDOW`) |
| Interactive manual terminal CLI use (`cmd.exe`) | Limited if `console=False` (`stdout=None` unless redirected) | **Superior** if users invoke scraper directly from PowerShell without GUI |
| Source-dev compatibility | `frozen=False` preserves `[sys.executable, APP_ROOT / "main.py"]` unchanged | Requires locating `main.py` vs companion binary |

#### Recommended Design (Option A — Primary, Companion-Compatible Command Builder)
1. **Refactor `open_link_manager.py` Entry Dispatcher (`dispatch_before_qt`):**
   - Extract or call a tiny stdlib-only dispatcher (`src/udemy_common/entry_dispatch.py` or inline top of `open_link_manager.py` **strictly before any `udemy_link_manager` / `PySide6` import**):
     - If `len(sys.argv) >= 2 and sys.argv[1] == "--run-scraper"`:
       - Configure frozen `sys.path` only if `not getattr(sys, "frozen", False)`.
       - Guard `None` streams safely (if packaged `console=False` is launched unpiped from Explorer, bind `sys.stdout` / `sys.stderr` to `os.devnull` when `None`, and call `.reconfigure(encoding="utf-8", errors="replace")` when present).
       - Import `asyncio` and `udemy_scraper.cli.main`, execute `raise SystemExit(asyncio.run(main(sys.argv[2:])) or 0)` — guaranteeing `'PySide6' not in sys.modules` and zero `InstanceLock` (`opened_links.oslock`) acquisition!
     - Otherwise, import `from udemy_link_manager.app import run_app` inside the GUI path (`--test` or normal launch).
2. **Harden `build_scraper_command()` & `ScraperRunner.start()` (`scraper_runner.py`):**
   - Extend `build_scraper_command(..., frozen: Optional[bool] = None, non_interactive: bool = True)`:
     - Resolve `is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)`.
     - **Source mode (`is_frozen=False`, default):** Continues returning `(str(python_executable or sys.executable), [str(entry_script or DEFAULT_SCRAPER_ENTRY_SCRIPT), ...])` — preserving 100% compatibility with existing Phase 6.3.2 tests and CLI workflows.
     - **Frozen mode (`is_frozen=True`, unless an explicit `.py` `entry_script` is supplied):** Returns `(str(python_executable or sys.executable), ["--run-scraper", *cli_flags])` where CLI flags include `--non-interactive` when launched by `ScraperRunner` (leaving `--run-scraper` without `--non-interactive` capable of interactive TTY if attached to a console).
     - **Future companion compatibility:** If a custom companion executable (`companion_exe`) is ever explicitly supplied via configuration/Phase 7.4, allow running `(str(companion_exe), [*cli_flags])` without breaking callers.
   - Update `ScraperRunner.start()` validation:
     - When `args` starts with `"--run-scraper"` (subcommand dispatch mode): verify `executable` exists/resolves cleanly (`Path(executable).is_file()` or `shutil.which(executable)`), instead of checking `Path(args[0]).exists()` on `"--run-scraper"`.
     - When `args` starts with a `.py` script path: preserve existing `script_path.exists()` check identically.
   - Inject `PYTHONIOENCODING=utf-8` and `PYTHONUTF8=1` into the child `QProcessEnvironment` (cloned from `QProcessEnvironment.systemEnvironment()` so `UDEMY_DATA_DIR`, `UDEMY_ENV_FILE`, `UDEMY_APP_MODE`, and `LOCALAPPDATA` propagate untouched) plus UTF-8 `reconfigure()` inside `--run-scraper` startup to eliminate `cp1252` pipe crashes permanently.

#### Option A Failure Modes & Mitigations
- **Accidentally importing Qt before dispatch:** Mitigated by keeping `udemy_common` strictly stdlib-only and verifying `'PySide6' not in sys.modules` via automated subprocess tests.
- **Unpiped GUI-subsystem run (`sys.stdout is None`):** Mitigated by devnull fallback + safe `StreamHandler` checks inside `logging_utils.py`.
- **`cp1252` redirected pipe encoding crash (`UnicodeEncodeError`):** Mitigated at both parent (`QProcessEnvironment` UTF-8 vars) and child (`reconfigure(encoding="utf-8", errors="replace")`).
- **Missing or broken CLI self-test in frozen build:** Optionally support `UdemyLinkManager.exe --run-scraper --test` routing straight into `cli._run_self_tests()` without touching production data or Qt.

---

### 3.2 Telegram First-Authentication Onboarding Workflow (**Recommended Design**)

#### Architecture Overview (Zero Stdin Dependence, Strict Secret Hygiene)
Instead of relying on unavailable `QProcess` stdin or popping up an external `cmd.exe` window, split authentication safety into two cooperating layers:

1. **Layer 1 — Headless Guard & Explicit Auth-Required Failure in Scraper CLI (`telegram_client.py`, `cli.py`, `env_config.py`):**
   - Add `TelegramAuthenticationRequiredError(RuntimeError)` alongside `TelegramConfigurationError`.
   - Add `has_interactive_stdin()` (`sys.stdin is not None and not sys.stdin.closed and bool(getattr(sys.stdin, "isatty", lambda: False)())`) plus optional `--non-interactive` CLI flag (default passed by `ScraperRunner`).
   - In `telegram_client.connect(..., allow_interactive: Optional[bool] = None)`:
     - Validate API credentials first (already done in Phase 7.2).
     - After `await client.connect()`, check `if not await client.is_user_authorized():`.
     - If `allow_interactive is False` OR `not has_interactive_stdin()`:
       - **`await client.disconnect()` immediately inside cleanup** before raising `TelegramAuthenticationRequiredError` so `udemy_session.session` SQLite handles close cleanly!
       - `cli.py` catches `(TelegramConfigurationError, TelegramAuthenticationRequiredError)` and exits cleanly with distinct machine-checkable exit codes (recommended: **`10`** for `TelegramConfigurationError`, **`11`** for `TelegramAuthenticationRequiredError` — distinct from generic error `1`, `argparse` error `2`, and Ctrl+C abort) and a structured single-line prefix (e.g. `[AUTH_REQUIRED]` / `[CONFIG_ERROR]`) containing **zero credentials**.
       - Notice `cli.py` **only clears `latest_run_links.txt` and creates backups AFTER credentials check**, or better yet: verify auth status / handle `TelegramAuthenticationRequiredError` gracefully without overwriting/deleting persistent archives, releasing `.extractor.lock` unconditionally in `finally:`.
   - `ScraperRunner` recognizes exit codes `10`/`11` (and `[AUTH_REQUIRED]`/`[CONFIG_ERROR]`) and exposes an explicit `auth_required` / `config_error` signal or `ScraperRunResult` indicator so `ScraperRunnerDialog` highlights an actionable **"Setup / Sign In to Telegram..."** button automatically!

2. **Layer 2 — Modal GUI Telegram Setup & Onboarding Wizard (`TelegramAuthDialog` + `TelegramAuthService`):**
   - **Shared Testable State Machine (`src/udemy_common/telegram_auth.py`):**
     - Pure async state machine (`TelegramAuthController`) lazily importing `telethon` only inside async methods (preserving zero `telethon` import during normal Link Manager startup!), accepting an injectable `client_factory` for 100% offline/mock unit testing:
       - `CONFIG_CREDENTIALS` -> validates & atomically writes `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, `TELEGRAM_CHANNEL` to `RUNTIME_PATHS.env_file` (`.tmp` -> `fsync` -> `os.replace`, preserving unrelated `.env` keys if any, never echoing hashes, warning clearly if parent OS environment variables override `.env`).
       - `SEND_CODE` -> connects `TelegramClient(str(session_stem), api_id, api_hash)`, calls `send_code_request(phone)`, keeps `phone_code_hash` strictly in ephemeral in-memory state (never persisted to disk or logs!).
       - `VERIFY_CODE` -> calls `sign_in(phone=phone, code=otp, phone_code_hash=hash)`.
         - Handles `SessionPasswordNeededError` -> transitions cleanly to `VERIFY_2FA`.
         - Handles `PhoneCodeInvalidError` -> allows retry on `VERIFY_CODE` without resetting session.
         - Handles `PhoneCodeExpiredError` -> returns cleanly to `SEND_CODE` step.
       - `VERIFY_2FA` -> calls `sign_in(password=pwd)` with `PasswordHashInvalidError` retry support.
       - `AUTHORIZED` -> verifies `await client.is_user_authorized()` is `True`, disconnects cleanly (`await client.disconnect()`), freeing `.session` SQLite lock.
       - `FloodWaitError` / `PhoneNumberInvalidError` / `ApiIdInvalidError` -> surfaced as non-secret human guidance.
   - **Qt Thread & Wizard UI (`src/udemy_link_manager/ui/telegram_auth_dialog.py`, opened via `ScraperRunnerDialog` and/or `MainWindow` button):**
     - Uses a dedicated `QThread` worker running its own isolated `asyncio.new_event_loop()` (never blocking Qt UI event loop!).
     - **Mutual exclusion pre-check before touching `.env` or `.session`:** Refuses sign-in while `ScraperRunner.is_running()` or `check_external_scraper_lock(SCRAPER_LOCK_FILE)` is active, preventing concurrent Telethon SQLite `.session` write corruption!
     - **Secret-Handling Rules Strictly Enforced:**
       - `TELEGRAM_API_HASH`, OTP code, and 2FA password inputs use `QLineEdit.EchoMode.Password` (optional temporary reveal toggle only if operator approves, clearing widget text & Python refs immediately after sign-in/cancel).
       - Wizard errors/status call `redact_secrets(..., extra_secrets=[api_id, api_hash, phone, otp, password])` so typed secrets cannot leak even if `Telethon` reflects input inside an `RPCError` string!
       - Nothing sensitive is logged to `link_manager.log` or stored inside `opened_links.sqlite3` (`app_settings` keeps zero Telegram secrets!).
       - Closing or cancelling mid-flow cancels/disconnects Telethon gracefully and registers/waits cleanly (or hands slow socket teardown to `AbandonedWorkerReaper` on app shutdown) so `.session` is never left half-locked.

#### Alternative Onboarding Design Considered
- **JSON-Lines Over Stdin/Stdout Subprocess (`--auth-telegram`):** Keeps Telethon out of the GUI process completely via a child process speaking masked JSON commands over stdin/stdout pipes. Valid fallback if full process isolation for Telethon ever becomes necessary; carries higher protocol, pipe-buffering, and orphan-reap complexity than lazy-imported `TelegramAuthController` inside an isolated `QThread`, while sharing the exact same state machine logic.
- **Spawning Visible Terminal (`cmd.exe` / `AllocConsole`) for CLI `client.start()`:** Rejected as primary workflow due to jarring terminal popups, enterprise Group Policy terminal restrictions, lost validation/masking polish, and broken console attachment on windowed `--onedir` binaries. (Real interactive TTY CLI `client.start()` still stays active when a developer explicitly runs in a real terminal!)

---

## 4. Process Lifecycle, Windows Safety & Race Condition Analysis

| Lifecycle Area | Observed Behavior / Risk Identified | Recommended Mitigation in Phase 7.3 |
|---|---|---|
| **Process ownership & UI shutdown** | `MainWindow.closeEvent()` blocks exit while `scraper_runner.is_running()` (`main_window.py` L567). If GUI force-terminates externally, unattached child finishes cleanly & releases `.extractor.lock`. | Retain non-blocking parent shutdown refusal + clean worker/client disconnect in `TelegramAuthDialog.closeEvent()`. Avoid Windows `KILL_ON_JOB_CLOSE` (`TerminateProcess`), which risks mid-write checkpoint/backup corruption. |
| **Graceful cancellation (`supports_graceful_stop = False`)** | Windows GUI has no safe Stop button (`test_phase6_3_2_scraper_runner.py` L428 asserts no Stop button exists). | **Open decision (Section 7):** Keep `supports_graceful_stop = False` in Phase 7.3 (focus on dispatch + first-auth) *or* implement a cooperative Windows stop-token file / Win32 Event polling inside `scanner._scan_messages` if GUI cancellation is added to Phase 7.3 scope. |
| **Dual lock interaction (`opened_links.oslock` vs `.extractor.lock`)** | If `--run-scraper` runs after importing `app.py`, it collides with GUI `InstanceLock`. Meanwhile, `file_lock.acquire_lock()` uses `"w"` while `check_external_scraper_lock()` probes `"r+b"`. | Dispatch `--run-scraper` **before** importing `app.py` / `InstanceLock`; audit `file_lock.acquire_lock()` on Windows (`msvcrt.locking` holds byte 0) — optionally harden `open` mode (`"a+"` / `"r+b"` if existing, avoiding pre-lock truncation race under concurrent startup). |
| **Session & scan mutual exclusion** | Telethon `.session` uses SQLite; launching auth wizard while external CLI scraper runs causes `database is locked`. | Block `TelegramAuthDialog` sign-in execution whenever `ScraperRunner.is_running()` or `check_external_scraper_lock()` is True (and briefly acquire `LOCK_FILE` during session write/sign-in if appropriate). |
| **Env propagation & Python/Qt isolation** | `QProcess` inherits parent environment unless overridden; parent PyInstaller/Qt env vars or missing UTF-8 encoding break `cp1252` console/pipe prints (`\u2550` crash verified!). | Preserve `UDEMY_DATA_DIR`, `UDEMY_ENV_FILE`, `UDEMY_APP_MODE`, `LOCALAPPDATA`; inject `PYTHONUTF8=1` / `PYTHONIOENCODING=utf-8`; add safe `reconfigure()` at `--run-scraper` boot; keep PySide6 strictly unimported in child. |
| **Pre-backup timing on auth/config failure** | In `cli.py` L206–215, `validate_telegram_credentials()` runs *before* `clear_latest_run_urls()` / pre-run backup (good), **but** missing/expired Telethon session isn't checked until `scanner.run_*()` (`cli.py` L237), *after* clearing `latest_run_links.txt` and creating a pre-run backup directory! | **Important Phase 7.3 improvement:** Pre-verify session authorization (or catch `TelegramAuthenticationRequiredError` cleanly before destructive `clear_latest_run_urls()` / creating empty `backups/<ts>_pre_run/` folders on failed unauthenticated launches!). |

---

## 5. Planned Files for Eventual Phase 7.3 Implementation (**Not Modified Here**)

*(List of candidate source/test files when Phase 7.3 is later authorized — strictly zero files outside this report are created or modified in this audit.)*

| File | Planned Role in Phase 7.3 |
|---|---|
| `open_link_manager.py` | Dispatch `--run-scraper` cleanly before importing `udemy_link_manager.app` / `PySide6`; bind `None` stdio streams safely; UTF-8 reconfigure. |
| `src/udemy_common/entry_dispatch.py` *(new, stdlib-only)* | Testable helper normalizing `--run-scraper` argv dispatch without importing Qt or Telethon upfront. |
| `src/udemy_common/env_config.py` | Add `TelegramAuthenticationRequiredError`, `has_interactive_stdin()`, and atomic `.env` read/update helper writing strictly to `ENV_FILE`. |
| `src/udemy_common/telegram_auth.py` *(new)* | Async `TelegramAuthController` state machine (`CONFIG` -> `CODE_REQUESTED` -> `OTP` -> `2FA` -> `AUTHORIZED`) + injectable client factory + full secret masking. |
| `src/udemy_scraper/telegram_client.py` | Add `allow_interactive` / TTY guard; disconnect cleanly & raise `TelegramAuthenticationRequiredError` instead of crashing with `EOFError`. |
| `src/udemy_scraper/cli.py` | Support `--non-interactive`; return distinct exit codes (`10`/`11`) for config/auth errors; avoid clearing `latest_run_links.txt` or writing empty pre-run backups when Telegram auth fails. |
| `src/udemy_link_manager/services/scraper_runner.py` | Support frozen `--run-scraper` command generation cleanly alongside source-mode script execution; fix `Path(args[0]).exists()` check; inject UTF-8 env; surface structured auth-required status. |
| `src/udemy_link_manager/ui/telegram_auth_dialog.py` *(new)* | Non-stdin Qt onboarding wizard (`API_ID`, masked `API_HASH`, phone, masked OTP, masked 2FA) backed by `QThread` worker + lock check + safe close cleanup. |
| `src/udemy_link_manager/ui/scraper_dialog.py` & `main_window.py` | Add `"Telegram Setup..."` entry point and prompt action cleanly on auth/config failure (preserving existing layout & `supports_graceful_stop` test invariants unless changed by explicit decision). |
| `tests/test_phase7_3_frozen_dispatch_and_telegram_auth.py` *(new)* | Isolated temp-path test suite verifying all Phase 7.3 acceptance scenarios. |

---

## 6. Phase 7.3 Verification & Acceptance Test Plan

All proposed tests MUST execute strictly in isolated `tmp_path` directories with `UDEMY_DATA_DIR`, mocked Telethon clients (`AsyncMock`/stub `TelegramClient`), zero live Telegram network calls, and zero touches to production `data/` / `sessions/` / `.env`:

1. **Source-Mode Dispatch Verification:** Verify `build_scraper_command(frozen=False)` preserves `(sys.executable, [str(PROJECT_ROOT / "main.py"), ...])` and executes controlled script via `ScraperRunner` cleanly (existing Phase 6.3.2 regression + integration).
2. **Frozen-Mode Dispatch Simulation:** Verify `build_scraper_command(frozen=True, python_executable=fake_exe)` produces `(str(fake_exe), ["--run-scraper", "--non-interactive", ...])`, passes `ScraperRunner.start()` path validation without requiring `main.py` on disk, propagates exit codes & captures `stdout`/`stderr` containing Unicode box-drawing characters (`═`, `…`) cleanly without `UnicodeEncodeError`.
3. **Pre-Qt Early Dispatch & Lock Isolation:** Launch fresh subprocess `open_link_manager.py --run-scraper --test` (plus simulated frozen `sys.frozen = True` test harness) and assert inside child before return that `'PySide6' not in sys.modules`, `'PySide6.QtWidgets' not in sys.modules`, `InstanceLock` (`.oslock`) is NOT created, and `.extractor.lock` IS used.
4. **First-Time Telegram Onboarding (Full Mocked Flow):** Drive `TelegramAuthController` + `TelegramAuthDialog` through credentials save -> `send_code_request` -> `sign_in` -> `SessionPasswordNeededError` -> 2FA `sign_in` -> `AUTHORIZED` using a stub `TelegramClient` in `tmp_path`; verify atomic `ENV_FILE` creation in `tmp_path`, zero `.env` writes in CWD/`APP_ROOT`, clean `disconnect()`, and zero raw secrets echoed anywhere in signals/UI text/logs.
5. **Existing Session Reuse & Non-Interactive Headless Scrape:** Verify when session mock reports `is_user_authorized() == True`, `--run-scraper --non-interactive` connects without prompting and reuses session headlessly.
6. **Missing / Invalid / Placeholder Credentials:** Verify `--run-scraper` fails fast with non-zero exit code (`10`), triggers actionable UI notice/button in `ScraperRunnerDialog`, creates zero `sessions/` dirs, creates zero empty `pre_run` backups, and never echoes `API_ID`/`API_HASH`.
7. **Unauthorized Session, OTP & 2FA Failure Paths:**
   - Closed stdin (`QProcess.closeWriteChannel()`) + unauthorized session -> raises `TelegramAuthenticationRequiredError`, disconnects cleanly, exits code `11` (never `EOFError` traceback!).
   - Interactive wizard errors (`PhoneNumberInvalidError`, `PhoneCodeInvalidError` retry, `PhoneCodeExpiredError` reset, `PasswordHashInvalidError`, `FloodWaitError` wait seconds, `ApiIdInvalidError`) -> verify recovery, zero leaked phone/OTP/2FA strings in logs, and clean state reset.
8. **Subprocess Crashes, Cancel & Cleanup:** Simulate abrupt kill (`proc.kill()`), missing executable startup failure, dialog mid-auth Cancel/close (`disconnect()` called cleanly), duplicate run prevention (`check_external_scraper_lock`), and `MainWindow.closeEvent()` protection while running.
9. **Environment & Data-Directory Inheritance:** Spawn GUI `ScraperRunner` with non-default `UDEMY_DATA_DIR`, `UDEMY_ENV_FILE`, and `UDEMY_APP_MODE=portable`, launching child from unrelated CWD (`tmp_path / "System32"`), confirming child resolves exact parent `DATA_ROOT`, `ENV_FILE`, `OUTPUT_FILE`, `SEEN_FILE`, and `LOCK_FILE`.
10. **Production Isolation & Non-Regression:** Re-verify `732+` full test suite pass count, zero findings from `scan_secrets.py`, and byte-for-byte invariance of all `5` protected production baselines.

### Measurable Exit Criteria for Phase 7.3 Acceptance
- Zero `PySide6` module loads and zero `InstanceLock` creations in any `--run-scraper` subprocess.
- Zero `EOFError` or `UnicodeEncodeError` crashes across `QProcess.closeWriteChannel()` launches.
- Complete mocked GUI onboarding (Credentials + OTP + 2FA) succeeds with `0` exposed secrets in UI buffers, log files, crash dumps, or SQLite settings.
- Clean regression pass across all existing + new Phase 7.3 tests + `5/5` intact production baselines.

---

## 7. Dependencies, Open Decisions & Excluded Packaging Work

### Dependencies & Unresolved Decisions Requiring Operator Input Before Implementation
1. **Windowed vs Companion Console Tradeoff Decision:** Confirm whether single-EXE early `--run-scraper` dispatch (`Option A`, recommended primary) suffices for Phase 7.3/7.4, or whether manual PowerShell/Task Scheduler CLI usability warrants also planning a thin companion `UdemyScraperCLI.exe` wrapper in Phase 7.4.
2. **Cooperative Windows Stop in `ScraperRunner` (`supports_graceful_stop`):** Decide whether `supports_graceful_stop = False` remains unchanged in Phase 7.3 (focusing strictly on frozen dispatch + Telegram onboarding) or whether cooperative stop-token / Win32 Event cancellation should be added cleanly alongside updated `test_phase6_3_2_scraper_runner.py` UI assertions.
3. **OS Env Override Precedence UX in Auth Wizard:** Confirm desired wizard behavior when system/process environment already defines `TELEGRAM_API_ID`/`TELEGRAM_API_HASH` (since `load_env_explicit(..., override=False)` prioritizes OS env over `.env`, displaying a clear warning banner prevents user confusion when editing `.env`).
4. **Backup Retention & Test Artifact Hygiene:** Note Phase 7.1 `GAP-10` (existing `765` production backup files under `data/state/backups/` are frozen historical state cleanly isolated from tests as of Phase 7.2); confirm whether optional backup pruning belongs in a separate post-7.3 maintenance task rather than mixing into Phase 7.3.

### Explicitly Excluded Phase 7.4 / 7.5 Work (**Out of Phase 7.3 Scope**)
- Pinning exact dependency versions / creating lockfiles (`requirements.txt` / `pyproject.toml` `[project.scripts]` build metadata changes).
- Creating PyInstaller `.spec` files or executing `pyinstaller` builds (`UdemyLinkManager.exe` / `--onedir`).
- Creating Inno Setup / WiX Windows installer scripts or regenerating `dist/udemy_coupon_scraper_hardened.zip` / `build_distributable_zip.py`.
- Authenticode / code-signing setup, Defender SmartScreen testing, Playwright Chromium post-install bundling (`url_resolver.py`), or clean-VM Windows 11 install/uninstall validation (Phase 7.5).

---

## 8. Closure & Stop Boundary

This read-only pre-implementation audit changed **zero** application source files, tests, configs, dependencies, packaging specs, or production data files. Implementation of **Phase 7.3** awaits explicit operator review of the architecture and open decisions in Section 7.
