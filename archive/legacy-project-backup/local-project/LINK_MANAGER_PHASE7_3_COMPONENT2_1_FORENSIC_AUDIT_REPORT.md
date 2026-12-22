# Phase 7.3 — C2.1 Protected Baseline Incident: Read-Only Forensic Audit Report

**Project:** Udemy Coupon Scraper + Telegram Link Manager  
**Phase / Component:** Phase 7.3 — C2.1 Protected Baseline Incident Audit  
**Repository:** `D:\Udemy-Coupon-Scraper-from-CourseFolder-Telegram` (`https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram`)  
**Branch:** `phase-7.2`  
**HEAD:** `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`  
**Operating Mode:** Strict Read-Only Forensic Audit (No Code Edits, No Test Execution, No Baseline Repair)  
**Overall Incident Verdict:** **BLOCKED — Mismatched Protected Baseline (`data/urls/latest_run_links.txt`, 57 Bytes Written by Pre-Fix C2.1 Test Isolation Defect); C2.1 Completion NOT Claimed**

---

## 1. Incident Summary

During the verification phase of Phase 7.3 Component 2.1, the full-repository `pytest` suite (`py -3.12 -m pytest tests/ -q`) failed with `1 failed, 770 passed` at:

- `tests/test_link_manager/test_phase6_4_end_to_end_workflow.py::TestPhase64EndToEndDesktopWorkflow::test_scenario_e_shutdown_cleanup_phase614_and_production_integrity` (`L616–624`)

Specifically, the test's pre-run integrity check (`assert before_hashes == PROTECTED_BASELINES`) detected that `data/urls/latest_run_links.txt` was **57 bytes** instead of the expected **0-byte empty baseline**.

Per project preservation rules, **all implementation and acceptance reporting halted immediately**, `data/urls/latest_run_links.txt` was **left completely untouched on disk**, and this read-only forensic audit was conducted to verify the affected file's exact state, establish root cause, inspect all baselines and Component 1 artifacts, audit the full C2.1 diff, and assess whether the subsequent isolation fix in `tests/test_phase7_3_component2_1_auth_guard.py` is complete.

---

## 2. Verified Affected File State (`data/urls/latest_run_links.txt`)

Direct read-only metadata and byte inspection on `data/urls/latest_run_links.txt` confirmed:

| Property | Observed Value | Historical Baseline |
| --- | --- | --- |
| **Path** | `data/urls/latest_run_links.txt` | `data/urls/latest_run_links.txt` |
| **Size** | `57` bytes | `0` bytes |
| **SHA-256** | `0317BA0A6E4AAC0C8AB806BB1C336521777EC241306340EA88C94442397BDCC8` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` |
| **Raw Escaped Content (`repr`)** | `b'https://www.udemy.com/course/lock-held/?couponCode=LOCK1\n'` | `b''` |
| **Contains Secrets / Credentials** | None (synthetic test sentinel string matching `LOCK1`) | — |
| **Filesystem `ctime`** | `2026-11-16T22:33:01.856452` | Original creation timestamp |
| **Filesystem `mtime`** | `2026-12-08T14:54:10.679599` | Mutated during prior unfixed test run |

**Direct Verification Confirmation:** The exact 57-byte content (`b'https://www.udemy.com/course/lock-held/?couponCode=LOCK1\n'`) matches the synthetic sentinel written by `test_lock_held_exits_1_without_connecting_or_releasing_foreign_lock` in the pre-fix version of `tests/test_phase7_3_component2_1_auth_guard.py`.

---

## 3. Root-Cause Investigation & Forensic Timeline

### 3.1 Exact Root Cause (`tests/test_phase7_3_component2_1_auth_guard.py` Collection-Time Import)

Static inspection of the git state, prior test behavior, and `tests/conftest.py` (`L28–60`) establishes the exact causal mechanism:

1. In `tests/conftest.py` (`L28–60`), the `autouse=True` fixture `isolate_production_data(tmp_path, monkeypatch)` redirects runtime path constants per test function (`udemy_scraper.storage.LATEST_RUN_OUTPUT_FILE`, `udemy_scraper.config.LATEST_RUN_OUTPUT_FILE`, `udemy_scraper.backup_manager.SCRAPER_BACKUPS_DIR`, etc.).
2. In the **initial version** of `tests/test_phase7_3_component2_1_auth_guard.py` (created during C2.1 before the `14:55:27` fix), `L49` executed at module top level:
   `from udemy_scraper.config import LATEST_RUN_OUTPUT_FILE, TelegramConfigurationError`
3. Because Python evaluates module-level imports during **pytest collection time**—strictly **before** per-test `isolate_production_data` fixture setup runs—the test module's local binding `test_phase7_3_component2_1_auth_guard.LATEST_RUN_OUTPUT_FILE` captured the unpatched production `Path` (`D:\Udemy-Coupon-Scraper-from-CourseFolder-Telegram\data\urls\latest_run_links.txt`) permanently.
4. When `TestCliAuthBeforePreparationAndLifecycle` ran (`test_missing_credentials...`, `test_api_id_invalid...`, `test_unauthorized_session...`, `test_network_error...`, and `test_lock_held_exits_1_without_connecting_or_releasing_foreign_lock`), each test invoked `LATEST_RUN_OUTPUT_FILE.write_bytes(stale_content)` directly against the real repository baseline file instead of `tmp_path`.
5. `test_lock_held_exits_1_without_connecting_or_releasing_foreign_lock` ran last among those five tests, leaving `b'https://www.udemy.com/course/lock-held/?couponCode=LOCK1\n'` (`57` bytes) inside `data/urls/latest_run_links.txt`. Because `cli.main()` under lock failure does not call `clear_latest_run_urls()`, the 57-byte sentinel persisted on disk.

### 3.2 Forensic Execution Timeline (Observed Evidence vs Inferred Mechanics)

| Time (Local IST) | Verified Event |
| --- | --- |
| `14:45:49` – `14:47:02` | Initial C2.1 test file `tests/test_phase7_3_component2_1_auth_guard.py` created and edited; initial focused test runs (`25` items) executed `TestCliAuthBeforePreparationAndLifecycle`, writing sentinel strings directly to `data/urls/latest_run_links.txt`. |
| `14:47:17` – `14:48:06` | Regression batch (`109 passed`) included pre-fix `test_phase7_3_component2_1_auth_guard.py`, leaving `LOCK1` in `data/urls/latest_run_links.txt`. |
| `14:48:15` – `14:54:24` | Full-suite run executed tests alphabetically; at `~65%`, `test_scenario_e_shutdown_cleanup_phase614_and_production_integrity` failed its `before_hashes == PROTECTED_BASELINES` assertion (`57` B vs `0` B). Near `[95%]` (`14:54:10.679599`, matching filesystem `mtime`), the full suite reached still-unfixed `test_phase7_3_component2_1_auth_guard.py` and re-wrote `LOCK1`, updating `mtime` to `14:54:10.679599`. |
| `14:55:27` | Test isolation fix applied to `tests/test_phase7_3_component2_1_auth_guard.py` (top-level `LATEST_RUN_OUTPUT_FILE` import removed; replaced with `_isolated_latest_file(tmp_path)`). |
| `14:55:35` – `14:55:53` | Re-run of fixed `tests/test_phase7_3_component2_1_auth_guard.py` passed (`26 passed in 7.27s`); `mtime` of `data/urls/latest_run_links.txt` remained unchanged (`14:54:10.679599`). |

### 3.3 Static Assessment of the Isolation Fix & Sibling Test Audit

Static AST + code inspection of `tests/test_phase7_3_component2_1_auth_guard.py` (`L1–675`) and all sibling files in `tests/` confirms:

1. **Is the isolation fix complete in `tests/test_phase7_3_component2_1_auth_guard.py`?**
   - **Verified Complete Against Production Writes:**
     - Module-level `LATEST_RUN_OUTPUT_FILE` import was removed (`L47–53`).
     - `_isolated_latest_file(tmp_path)` (`L59–63`) resolves `storage.LATEST_RUN_OUTPUT_FILE` *inside test execution* (after `isolate_production_data` fixture runs) and explicitly asserts `target.parent == tmp_path` before writing any sentinel bytes in all five sentinel tests (`L275–420`).
     - All `connect` / `cli.main()` tests explicitly patch `cli.LOCK_FILE`, `cli.SESSION_NAME`, and `file_lock.LOCK_FILE` to `tmp_path` (`backups_dir = tmp_path / "isolated_scraper_backups"`, mocked `create_timestamped_backup` / `load_checkpoint` / `load_existing_urls` / `save_checkpoint`).
     - Both `TestScannerOwnershipContract` tests explicitly patch `udemy_scraper.scanner.LATEST_RUN_OUTPUT_FILE` to `tmp_path` (`L542`, `L566`).
     - Both `TestSubprocessCliAndDispatchIntegration` subprocess tests isolate `UDEMY_DATA_DIR` under `tmp_path` (`L601`, `L641`).
   - **Minor Defense-in-Depth Static Observation (`Low`):**
     - `test_single_client_handoff_to_each_scanner_and_single_disconnect` (`L422–463`) does not patch `udemy_scraper.scanner.LATEST_RUN_OUTPUT_FILE`, so `_print_summary` (`scanner.py:370`) logs the unpatched constant string (`latest_run_file`) even though `clear_latest_run_urls()` / `save_urls()` strictly use patched `storage.LATEST_RUN_OUTPUT_FILE` inside `tmp_path`.

2. **Do any other files in `tests/` exhibit the same top-level path-capture defect?**
   - AST scan of every file under `tests/` (`tests/**/*.py`) identified **only three** other test files importing path constants at module level:
     - `tests/test_link_manager/test_immutability_and_safety.py:15` (`LATEST_RUN_FILE`, `PERMANENT_ARCHIVE_FILE`) — verified read-only (`LinkLoader` + `_file_sha256` immutability checks).
     - `tests/test_link_manager/test_launcher_isolation.py:26` (`TRACKING_DB_FILE`) — verified read-only (`hashlib.sha256` check against `ACCEPTED_PRODUCTION_DB_HASH`).
     - `tests/test_link_manager/test_runtime_hardening.py:31` (`TRACKING_DB_FILE`) — verified read-only path inequality check (`tmp_db != TRACKING_DB_FILE`).
   - Zero other test files capture writable `udemy_scraper` constants at module import time.
   - **Notable `conftest.py` Pre-Existing Gap (`Medium`):** Static AST inspection of `src/udemy_scraper/` shows `cli.py` (`L30–31`) imports `LOCK_FILE` and `SESSION_NAME` directly by value from `udemy_scraper.config`, and `scanner.py` (`L47, L49`) imports `LATEST_RUN_OUTPUT_FILE` and `SESSION_NAME` directly by value, whereas `tests/conftest.py` (`L41–55`) currently patches `udemy_scraper.file_lock.LOCK_FILE`, `udemy_scraper.storage.LATEST_RUN_OUTPUT_FILE`, and `udemy_scraper.config.SESSION_NAME` without patching `udemy_scraper.cli.LOCK_FILE`, `udemy_scraper.cli.SESSION_NAME`, `udemy_scraper.scanner.SESSION_NAME`, or `udemy_scraper.scanner.LATEST_RUN_OUTPUT_FILE`. Current C2.1 tests avoid this gap by patching `cli.LOCK_FILE` and `cli.SESSION_NAME` explicitly per test, though future CLI tests could hit unpatched `cli.SESSION_NAME` / `cli.LOCK_FILE` unless `conftest.py` or `cli.py` config resolution is hardened later.

---

## 4. Protected Production Baselines Verification (`4/5` Match, `1/5` Mismatched)

Calculated strictly via read-only `hashlib.sha256` inspection:

| Artifact | Size (Bytes) | Verified SHA-256 | Expected SHA-256 | Result |
| --- | ---: | --- | --- | --- |
| `data/urls/udemy_links.txt` | 661634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **MATCH** |
| `data/urls/latest_run_links.txt` | 57 | `0317BA0A6E4AAC0C8AB806BB1C336521777EC241306340EA88C94442397BDCC8` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **MISMATCH** *(untouched)* |
| `data/checkpoints/seen_messages.json` | 129853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **MATCH** |
| `data/state/opened_links.sqlite3` | 106496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **MATCH** |
| `dist/udemy_coupon_scraper_hardened.zip` | 299041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **MATCH** |

---

## 5. Component 1 Preservation Verification (`7/7` Byte-for-Byte Match)

| Component 1 Artifact | Size (Bytes) | Verified SHA-256 | Matches Baseline |
| --- | ---: | --- | --- |
| `open_link_manager.py` | 4411 | `BE9E9E7867950511A9519E3095D338EFFC961F3A294145063E578D37964F5F18` | **YES** |
| `src/udemy_link_manager/services/scraper_runner.py` | 21632 | `CAA303F57E855D4207986E8708CB1E26D0B7753DD470F2890C6F3B28ED983C6D` | **YES** |
| `src/udemy_scraper/file_lock.py` | 4471 | `3614F1CDC7A3C56D071F2213862B3875D189968526C7CCD59D18A5DC853896F6` | **YES** |
| `src/udemy_common/entry_dispatch.py` | 4940 | `B270036FA0844C603E6ECB066EFD6CB4A33EF04E1F0C3223F2770D7A8880C155` | **YES** |
| `tests/test_phase7_3_component1_frozen_dispatch.py` | 23265 | `3FEFAEAC2A945E547EBD3E236005886D40E7B6F58B3A4CE93F909285D40D7E0E` | **YES** |
| `LINK_MANAGER_PHASE7_3_COMPONENT1_IMPLEMENTATION_REPORT.md` | 14029 | `F1128F497DC49BE34093E24ABB6B37249EE5E3FABD293C75750B6777072222EB` | **YES** |
| `LINK_MANAGER_PHASE7_3_COMPONENT1_INDEPENDENT_REVIEW_REPORT.md` | 15396 | `633A75323E6B29F61080172C9E92CCA7D8CC3697768DA95B968C614BBB108CCE` | **YES** |

---

## 6. Git Repository State Verification

- **Current Branch:** `phase-7.2`
- **Current `HEAD`:** `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`
- **Staged Changes (`git diff --cached --name-only`):** None (`''`)
- **Commits / Pushes Performed:** None
- **Modified Tracked Files (`7`):**
  - Component 1 (`3`): `open_link_manager.py`, `src/udemy_link_manager/services/scraper_runner.py`, `src/udemy_scraper/file_lock.py`
  - C2.1 (`4`): `src/udemy_scraper/cli.py`, `src/udemy_scraper/scanner.py`, `src/udemy_scraper/telegram_client.py`, `tests/test_incremental.py`
- **Untracked Files (`6` + this audit report):**
  - Component 1 (`2`): `src/udemy_common/entry_dispatch.py`, `tests/test_phase7_3_component1_frozen_dispatch.py`
  - Documentation (`3` existing + `1` created): `LINK_MANAGER_PHASE7_3_COMPONENT1_IMPLEMENTATION_REPORT.md`, `LINK_MANAGER_PHASE7_3_COMPONENT1_INDEPENDENT_REVIEW_REPORT.md`, `LINK_MANAGER_PHASE7_3_COMPONENT2_READINESS_AUDIT_REPORT.md`, plus `LINK_MANAGER_PHASE7_3_COMPONENT2_1_FORENSIC_AUDIT_REPORT.md`
  - C2.1 (`1`): `tests/test_phase7_3_component2_1_auth_guard.py`

---

## 7. C2.1 Implementation Diff Review (`git diff` & New Test Inspection)

### 7.1 Functional & Architectural Assessment

- **Non-Interactive Guard (`telegram_client.py` `L439–600`, `cli.py` `L60–68`, `L134–149`):** Backward-compatible `connect(..., non_interactive: bool = False)` avoids breaking existing positional or keyword callers. When `non_interactive=True`, unauthorized sessions immediately raise `TelegramAuthenticationRequiredError` without calling `client.start()` or reading `stdin`, and partial clients are disconnected cleanly in `finally`. Interactive (`non_interactive=False`) `EOFError` and unavailable-stdin `OSError` also fail fast rather than sleeping through `CONNECT_RETRIES=5` network retries.
- **Exit Codes `0`, `1`, `10`, `11` (`cli.py` `L47–50`, `L104–154`, `L172–179`):** `EXIT_INVALID_CREDENTIALS=10` covers missing/placeholder credentials and `ApiIdInvalidError`; `EXIT_AUTH_REQUIRED=11` covers missing/unauthorized/revoked sessions (`AuthKeyError`, `UnauthorizedError`, `TelegramAuthenticationRequiredError`); `EXIT_GENERAL_ERROR=1` covers lock contention, network errors (`ConnectionError`, `OSError`, `asyncio.TimeoutError`), and backup errors; secrets are scrubbed via `redact_sensitive_text`.
- **Auth-Before-Preparation (`cli.py` `L132–179`):** `validate_telegram_credentials()`, `setup_logging()`, `acquire_lock()`, and `await connect(...)` execute **strictly before** `clear_latest_run_urls()` (`L157`) and `create_timestamped_backup(label="pre_run")` (`L162–166`). Failure on any pre-auth step leaves `latest_run_links.txt`, `backups/`, and checkpoints untouched and starts zero scanner operations.
- **Single-Client Handoff & Ownership (`cli.py` `L191–218`, `scanner.py` `L237–256`, `L264`, `L555`, `L657`):** CLI connects once and passes `client=client` (`Optional[TelegramClient] = None`) into `run_full_scan`, `run_fill_gaps`, and `run_incremental`. Scanner `_acquire_client` sets `owns_client = (client is None)`, preventing redundant `connect()` calls and guaranteeing `_release_owned_client` never disconnects caller-owned clients. Preserves all direct scanner unit tests untouched. Pre-existing `UnboundLocalError` bugs on early `FloodWaitError`/`RPCError` before `scan_complete` / `old_hwm` assignment (`scanner.py` `L272–273`, `L323`) were also eliminated cleanly.
- **Exactly-Once Disconnect & Lock Release:** `connect()` tracks `handed_off` so partially constructed/authenticated clients disconnect once before raising; once handed off, `cli.main()` `finally:` disconnects `client` once (supporting awaitable or sync mocks cleanly) and always releases `.extractor.lock` once when acquired.

### 7.2 Categorized Findings

| Severity | Finding | Location |
| --- | --- | --- |
| **BLOCKER** | **Protected Baseline Mutated on Disk:** `data/urls/latest_run_links.txt` holds `57` bytes (`0317BA0A...`) written prior to the `14:55:27` test-isolation fix, causing `test_scenario_e_shutdown_cleanup_phase614_and_production_integrity` to fail pre-run integrity checks and blocking C2.1 acceptance until operator-approved restoration. | `data/urls/latest_run_links.txt` |
| **HIGH** | None remaining in current code after removal of collection-time `LATEST_RUN_OUTPUT_FILE` import *(note: pre-`14:55:27` collection-time import was a High/Blocker root cause, now fixed statically)*. | `tests/test_phase7_3_component2_1_auth_guard.py` (remediated) |
| **MEDIUM** | **Unhandled `RPCError` / `FloodWaitError` Outside Connect Classification:** If `connect()` encounters a non-auth, non-network `RPCError` (e.g., `FloodWaitError` during `client.connect()`), `cli.main()` disconnects and releases lock cleanly before prep writes, **but** lets the raw `RPCError` traceback propagate instead of catching `RPCError`, scrubbing via `redact_sensitive_text()`, logging concisely, and exiting with code `1`. | `src/udemy_scraper/cli.py` (`L133–154`) |
| **MEDIUM** | **`tests/conftest.py` Module-Bound Constants Gap:** `conftest.py` (`L41–55`) does not patch `cli.LOCK_FILE`, `cli.SESSION_NAME`, `scanner.SESSION_NAME`, or `scanner.LATEST_RUN_OUTPUT_FILE`. C2.1 tests compensate with explicit `patch()` calls, but adding those targets to `conftest.py` (or reading via `config.*` module namespace) would prevent future test isolation oversights. | `tests/conftest.py` (`L41–55`), `src/udemy_scraper/cli.py` (`L30–31`), `src/udemy_scraper/scanner.py` (`L47, L49`) |
| **LOW** | **Unpatched `scanner.LATEST_RUN_OUTPUT_FILE` in Log Output Line:** In `test_single_client_handoff_to_each_scanner_and_single_disconnect`, `_print_summary()` logs the unpatched `scanner.LATEST_RUN_OUTPUT_FILE` path (`L370`) as informational text without performing any file I/O. | `tests/test_phase7_3_component2_1_auth_guard.py` (`L422–463`) |

---

## 8. Confirmed Facts vs Unresolved Hypotheses

- **Confirmed Facts (Directly Verified):**
  1. `data/urls/latest_run_links.txt` is exactly `57` bytes (`0317BA0A6E4AAC0C8AB806BB1C336521777EC241306340EA88C94442397BDCC8`), contents `b'https://www.udemy.com/course/lock-held/?couponCode=LOCK1\n'`, `mtime` `2026-12-08T14:54:10.679599`.
  2. All four other protected baselines and all seven Component 1 artifacts remain byte-for-byte identical to their baseline hashes.
  3. The `57`-byte string matches line 393 of the pre-fix C2.1 test (`test_lock_held_exits_1_without_connecting_or_releasing_foreign_lock`), where collection-time `from udemy_scraper.config import LATEST_RUN_OUTPUT_FILE` bypassed `conftest.py` monkeypatching.
  4. The current version of `tests/test_phase7_3_component2_1_auth_guard.py` has removed that module-level import and guards all five sentinel tests with `_isolated_latest_file(tmp_path)`.
  5. Branch `phase-7.2`, HEAD `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`, zero staged files, zero commits/pushes.
- **Unresolved Questions / Deferred Until Next Authorized Action:**
  1. Static analysis proves `tests/test_phase7_3_component2_1_auth_guard.py` no longer touches `data/urls/latest_run_links.txt`, and `test_phase7_3_component2_1_auth_guard.py` left `mtime` unchanged during `task-15807`, **but full-repository suite re-execution remains blocked/unrun** until `data/urls/latest_run_links.txt` restoration is explicitly authorized by the operator.
  2. Operator preference on whether `cli.main()` should catch non-auth `RPCError` at `connect()` time and map cleanly to exit code `1` with redacted `stderr` output before re-running C2.1 acceptance.

---

## 9. Recommended Safe Next Steps (Awaiting Operator Authorization)

1. **Operator Decision on Baseline Restoration:** Explicitly authorize restoring `data/urls/latest_run_links.txt` (`57` bytes, test artifact `LOCK1`) back to its empty `0`-byte production state (`SHA-256 E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855`) and verify `5/5` protected baselines match before continuing.
2. **Optional Hardening Before Final C2.1 Acceptance:** Confirm whether to add clean `RPCError` catch/redaction (exit `1`) inside `cli.main()` (`src/udemy_scraper/cli.py`) and explicit `scanner.LATEST_RUN_OUTPUT_FILE` patch inside `test_single_client_handoff_to_each_scanner_and_single_disconnect` (and optionally harden `tests/conftest.py` if within authorized test scope).
3. **Resume C2.1 Final Acceptance Gates (Only After Baseline Restoration Authorization):** Re-run full `py -3.12 -m pytest tests/ -q`, offline CLI/launcher smoke tests, `scan_secrets.py`, final hash checks (`5/5` baselines + `7/7` Component 1), and then generate `LINK_MANAGER_PHASE7_3_COMPONENT2_1_IMPLEMENTATION_REPORT.md` for independent C2.1 review (`C2.2`, `C2.3`, and GitHub publication remain **NOT AUTHORIZED**).

---

**STOP:** No source/test modifications, test runs, baseline repairs, commits, or C2.2/C2.3 work were performed during this read-only forensic audit.
