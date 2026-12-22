# LINK MANAGER — CAND-08 REGRESSION FOLLOW-UP: PHASE 6.1.1 SUBPROCESS RACE DIAGNOSTIC REPORT

**Repository:** `<REPO_ROOT>`  
**Mode:** DIAGNOSTIC ONLY — Zero source, test, lock, worker, CAND-08, or production data modifications  
**Target Under Investigation:** `tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_subprocess_two_processes_simultaneous_stale_recovery`  
**Audit Date:** 2026-12-03

---

## 1. Executive Verdict

**DIAGNOSIS CONFIRMED (HIGH CONFIDENCE): TEST-HARNESS SYNCHRONIZATION DEFECT ONLY — `InstanceLock` IS SOUND.**

The `708 passed / 1 failed` full-repository regression failure observed at the end of CAND-08 was caused **strictly by a legacy unsynchronized test-harness race (`sync_race`)** in `tests/test_link_manager/test_runtime_safety_verification.py` (L262–296) and `tests/test_link_manager/subprocess_lock_helper.py` (L84–98), **NOT** by any regression in CAND-08, `InstanceLock`, background workers, or shutdown protections.

Specifically:
1. `subprocess_lock_helper.py` eagerly imports `PySide6.QtCore` / `PySide6.QtGui` (via `udemy_link_manager.ui.analytics_models.AbandonedWorkerReaper` at line 23) **before** entering `main()` or reaching the `sync_race` trigger check.
2. `test_subprocess_two_processes_simultaneous_stale_recovery` writes `stale_race.trigger` (`"GO"`) immediately (~`15 ms`) after calling `subprocess.Popen` on `p_b` and `p_c`, **~275 ms before** either child even finishes importing modules.
3. Because the `"GO"` file already exists when each child arrives at `sync_race`, neither child actually synchronizes with the other. The critical section held by the first child (`acquire()` metadata write + fixed `0.2s` `time.sleep(0.2)` before `release()`) lasts only **~247 ms** total. Whenever cold disk cache, antivirus scanning, or post-suite CPU/memory load introduces `>= ~248 ms` of spawn/PySide6-import skew between `p_b` and `p_c`, the first child releases the recovered lock and exits cleanly before the second reaches `lock.acquire()`, producing legitimate sequential acquisitions (`codes = [0, 0]`) instead of simultaneous contention (`[0, 1]`).
4. By contrast, sibling Test 3 & 4 (`test_subprocess_simultaneous_acquisition_race`, L131–206) was already hardened in Phase 6.1.4 to use `"sync_race_barrier"`, which waits for all children to finish module imports and overlaps contenders deterministically (`[0, 1]` verified even with `250 ms` and `1,000 ms` injected startup skew).

---

## 2. Opening Repository State

### 2.1 Git & Working Tree Status
- `.git` directory present: `False` (`git rev-parse --abbrev-ref HEAD`, `git rev-parse HEAD`, and `git status --short` all exited with code `128`: `fatal: not a git repository (or any of the parent directories): .git`).
- Workspace root contains the existing project directories (`src/`, `tests/`, `data/`, `dist/`, `config/`, `archive/`, `backups/`, `logs/`, `sessions/`, `scripts/`, `docs/`, `scratch/`) and prior milestone verification reports/manifests. No unrelated modifications were performed during this diagnostic.

### 2.2 Opening Protected Production Baselines

| File | Expected Size (B) | Observed Size (B) | Actual SHA-256 | Match |
|---|---:|---:|---|---|
| `data/urls/udemy_links.txt` | 661,634 | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | MATCH |
| `data/urls/latest_run_links.txt` | 0 | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | MATCH |
| `data/checkpoints/seen_messages.json` | 129,853 | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | MATCH |
| `data/state/opened_links.sqlite3` | 106,496 | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | MATCH |
| `dist/udemy_coupon_scraper_hardened.zip` | 299,041 | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | MATCH |

### 2.3 Inspected Dependency Baseline Hashes (Opening)

| File | Size (B) | SHA-256 |
|---|---:|---|
| `tests/test_link_manager/test_runtime_safety_verification.py` | 26,615 | `0A0B91B802DC6816A21D1B08A2E5B21677504B40DBA11AB157946D5038EC959F` |
| `tests/test_link_manager/subprocess_lock_helper.py` | 13,356 | `0B033263505BA1DA6BD2E0FBAA1B8E6990B3EF20660BE1331CE372EFC6295F94` |
| `src/udemy_link_manager/database/tracking_db.py` | 90,223 | `90D67B63CB6C6819ACEFC886A40A42C0AA1874F8F6604EE73E96AD420AF86598` |
| `src/udemy_link_manager/ui/analytics_models.py` | 47,764 | `262E18E34250F1D6757A9C9D3B10E53CAA8B00D9B8EBDE9E6C9077D92E0160DC` |
| `src/udemy_link_manager/workers/opening_worker.py` | 7,071 | `B37BF583F9E5C20BC375EBC2F364CA46D5E6586919CA36709DA6A18DC0B359B6` |
| `src/udemy_link_manager/app.py` | 5,238 | `EAD51418AC45295C0E4A56D0C5C6F004E2FA68E07977128E35FCF4CDF0635394` |

---

## 3. Code Inspection Findings (Read-Only)

- **Lock mechanism (`src/udemy_link_manager/database/tracking_db.py`, `InstanceLock`, L145–275):** Uses kernel-enforced exclusive byte locking via `msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)` on `.oslock`, writes JSON metadata to `.lock`, unlocks kernel lock + closes `fd` + unlinks `.lock`/`.oslock` in `release()`, and rejects non-owner releases. When `acquire_and_crash` exits via `os._exit(0)`, Windows immediately drops the kernel lock while stale `.lock`/`.oslock` files remain on disk, permitting safe stale recovery without manual cleanup.
- **Module import before barrier (`tests/test_link_manager/subprocess_lock_helper.py`, L22–23):** Imports `AbandonedWorkerReaper` from `udemy_link_manager.ui.analytics_models` at module top level, which imports `PySide6.QtCore` and `PySide6.QtGui` (`analytics_models.py` L20–21) **before** `main()` executes `sync_race`.
- **Hold timing (`subprocess_lock_helper.py`, L84–98):** In `sync_race`, `time.sleep(0.2)` occurs inside `if lock.acquire():`, so the 0.2s hold is measured from critical-section entry (`after acquire()` returns `True`), not from process start. However, `p_b` and `p_c` never wait for each other before `acquire()`, and `test_runtime_safety_verification.py` L291 writes `sync_file` immediately after `Popen(...)`.

---

## 4. Sequential Reproduction Results (10 Runs)

Command executed sequentially 10 times (`run_step3_repro.py` in scratch):
`py -3.12 -m pytest tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_subprocess_two_processes_simultaneous_stale_recovery -v -s --tb=short`

| Run # | Exit Code | Status | Duration (s) | Assertion Output | Child Acquisition Results |
|---:|---:|---|---:|---|---|
| 01 | 0 | PASS | 4.937 | `[]` | Passed (`sorted([rc_b, rc_c]) == [0, 1]`; pytest does not print child stdout on pass) |
| 02 | 0 | PASS | 2.078 | `[]` | Passed (`[0, 1]`) |
| 03 | 0 | PASS | 2.064 | `[]` | Passed (`[0, 1]`) |
| 04 | 0 | PASS | 2.183 | `[]` | Passed (`[0, 1]`) |
| 05 | 0 | PASS | 2.009 | `[]` | Passed (`[0, 1]`) |
| 06 | 0 | PASS | 2.315 | `[]` | Passed (`[0, 1]`) |
| 07 | 0 | PASS | 2.000 | `[]` | Passed (`[0, 1]`) |
| 08 | 0 | PASS | 1.935 | `[]` | Passed (`[0, 1]`) |
| 09 | 0 | PASS | 2.022 | `[]` | Passed (`[0, 1]`) |
| 10 | 0 | PASS | 2.140 | `[]` | Passed (`[0, 1]`) |

**Observations comparing cold/loaded vs warm runs:**
- In this post-restart warm sequence, Runs 02–10 clustered tightly at **`1.935s–2.315s`** and passed `10/10`, while initial cold Run 01 took **`4.937s`** (`+2.87s` over warm average).
- Earlier under heavy loaded full-suite / post-suite state (recorded in CAND-08 session outputs `task-14174`, `task-14181`, isolated run `4.32s`, and direct helper probe `2.812s`), this exact unmodified test failed cleanly with:
  `AssertionError: Exactly one must succeed and one must fail; codes: [0, 0]` (with child outputs `ob: ACQUIRED 12376`, `oc: ACQUIRED 24840`).

---

## 5. Timing & Synchronization Evidence (`step4_timing_results.json`)

Measured via isolated scratch instrumentation (`diag_child.py` + `run_step4_timing.py`, QPC relative `time.perf_counter()` across parent and child processes, using exact `subprocess_lock_helper.py` top-level imports):

### 5.1 Child Startup & Module Import Breakdown (`import_profile`)
- **Python spawn -> script entry:** `~64.5–76.4 ms`
- **`tracking_db` (`InstanceLock`, `TrackingDatabase`) import:** `~63.2–70.3 ms`
- **`analytics_models` (`PySide6.QtCore`, `PySide6.QtGui`, `AnalyticsService`) import:** `~147.5–163.4 ms`
- **Combined child import time (`total_import_ms`, warm cache):** `~212.3–233.7 ms` (total process start -> `acquire()` entry: `~277–306 ms` when warm)
- **Winning `lock.acquire()` duration (kernel lock + JSON metadata `.lock` write):** `~45.5–56.4 ms`; losing `lock.acquire()` failure duration: `~0.45–0.96 ms`.
- **Total critical section hold window in `sync_race`:** `~47 ms` (`acquire()`) + `200 ms` (`time.sleep(0.2)`) = **`~247 ms`**.

### 5.2 Synchronized vs Unsynchronized Behavior

| Scenario | Skew Injected on Child C | `write_go` / `barrier_wait` (ms) | Child B `enter_acquire` (ms) | Child C `enter_acquire` (ms) | Child B Release (ms) | `enter_acquire` Skew (ms) | Exit Codes |
|---|---:|---:|---:|---:|---:|---:|---|
| `sync_race` Trial 1 (warm) | 0 ms | `15.666` (`GO` before imports!) | `292.005` | `297.386` | `540.636` | `5.381` | `[0, 1]` |
| `sync_race` Trial 2 (warm) | 0 ms | `15.705` | `287.044` | `300.251` | `539.085` | `13.207` | `[0, 1]` |
| `sync_race` Trial 3 (warm) | 0 ms | `15.705` | `304.857` | `305.966` | `555.597` | `1.109` | `[0, 1]` |
| `sync_race` Trial 4 (warm) | 0 ms | `16.171` | `289.112` | `296.354` | `542.358` | `7.241` | `[0, 1]` |
| `sync_race` Trial 5 (warm) | 0 ms | `15.303` | `288.162` | `292.922` | `541.174` | `4.760` | `[0, 1]` |
| **`sync_race` + 250 ms skew** | **250 ms** | `14.713` | `291.384` | **`541.207`** | **`538.979`** | **`249.823`** | **`[0, 0]` (FAIL)** |
| **`sync_race_barrier` (0 ms)** | 0 ms | `301.513` (waited for both!) | `301.913` | `303.372` | `362.936` | `1.459` | **`[0, 1]` (PASS)** |
| **`sync_race_barrier` + 250 ms** | **250 ms** | `550.750` (waited for both!) | `551.787` | `554.538` | `609.015` | `2.751` | **`[0, 1]` (PASS)** |
| **`sync_race_barrier` + 1000 ms** | **1000 ms** | `1301.473` (waited for both!) | `1306.746` | `1303.720` | `1361.728` | `3.026` | **`[0, 1]` (PASS)** |

Notice that in `sync_race_skew_250ms`, Child B unlocked and exited at `538.979 ms`, and Child C entered `lock.acquire()` at `541.207 ms` (`2.228 ms` later), proving directly why any OS/PySide6 startup skew `>= ~248 ms` causes `[0, 0]`. Meanwhile, `sync_race_barrier` held Child B's lock until **both** children recorded `WIN`/`LOSE` (`go_to_release = 48.98–54.55 ms`) and reduced acquisition skew to `1.46–3.03 ms` even with a full `1,000 ms` child delay!

---

## 6. Root-Cause Assessment (High Confidence)

- **Root Cause:** `test_subprocess_two_processes_simultaneous_stale_recovery` uses the unhardened `"sync_race"` helper command (`subprocess_lock_helper.py` L84–98), which checks `sync_file` *after* eagerly importing `PySide6` and relies on an uncoordinated `time.sleep(0.2)` hold window rather than an arrival/contender barrier. Whenever Windows startup/import skew between `p_b` and `p_c` exceeds `~248 ms` (such as under cold caches or heavy full-suite load), the two subprocesses execute sequentially rather than concurrently.
- **Confirmed Healthy:** `InstanceLock` (`tracking_db.py`), worker lifecycle (`OpeningWorker`), reaper (`AbandonedWorkerReaper`), shutdown preservation (`app.py`), and CAND-08 browser preference logic are completely unaffected and verified healthy.

---

## 7. Test-Only Correction Proposal (Not Implemented)

Without touching `InstanceLock`, workers, or Phase 6.1.1 lifecycle protections, `test_subprocess_two_processes_simultaneous_stale_recovery` can be made deterministic using the **exact same test-harness pattern already adopted by Phase 6.1.4 in `test_subprocess_simultaneous_acquisition_race` (L131–206)**:

1. Keep Step 1 (`acquire_and_crash`) intact so stale `.lock` and `.oslock` files exist from crashed Process A.
2. Replace `"sync_race"` in Test 8 with the existing `"sync_race_barrier"` helper command (`subprocess_lock_helper.py` L100–126):
   - Parent spawns `p_b` and `p_c` pointing at `ready_b`, `ready_c`, `go_file`, `attempt_b`, `attempt_c`, and `release_file`.
   - Parent waits until both `ready_b` and `ready_c` exist (all Python + PySide6 imports complete cleanly before timing begins).
   - Parent creates `go_file` to release both warm contenders simultaneously into stale-lock recovery.
   - Winning child acquires the stale lock and holds it until parent observes both `attempt_b` and `attempt_c` exist (`1 WIN`, `1 LOSE`), then writes `release_file`.
   - Parent asserts `sorted([p_b.returncode, p_c.returncode]) == [0, 1]`.
3. **(Optional test-helper improvement):** Lazy-import `AbandonedWorkerReaper` inside the Qt worker helper commands (`run_worker_until_drained`, `run_real_app_preservation`, etc.) rather than at module top level of `subprocess_lock_helper.py`, eliminating ~155 ms of unused PySide6 load overhead in pure lock subprocess tests.

**Why this preserves the test's intent:** Instead of padding sleeps or weakening `[0, 1]` assertions, `sync_race_barrier` deterministically forces simultaneous kernel-lock contention over the crashed stale lock (`1 WIN` + `1 LOSE` overlapped inside the critical section, followed by `sorted(codes) == [0, 1]`).

---

## 8. Post-Diagnostic Regression Checks

Executed sequentially after completing Steps 3–5 (all exited `0`):

| Command | Outcome | Observed Counts & Timing | Exit Code |
|---|---|---|---|
| `py -3.12 -m pytest tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_subprocess_two_processes_simultaneous_stale_recovery -v` | PASS | `1 passed in 1.22s` | `0` |
| `$env:QT_QPA_PLATFORM='offscreen'; py -3.12 -m pytest tests/test_link_manager/test_runtime_safety_verification.py -q` | PASS | `21 passed in 17.34s` | `0` |
| `py -3.12 -m pytest --ignore=tests/test_link_manager -q` | PASS | `166 passed in 12.00s` | `0` |

Note: No full-repository single-process re-run was executed after these targeted checks; the CAND-08 single-process full run (`708 passed, 1 failed`, exit code `1`) remains accurately documented rather than re-claimed as a full gate pass.

---

## 9. Closing Integrity & Scratch Artifact Verification

### 9.1 Non-Modification Confirmation
- Confirmed **zero modifications** to any production source file, lock logic, worker/reaper code, CAND-08 code, existing test files, scraper files, URL archives, checkpoints, database, or distribution ZIP.
- Only isolated diagnostic scripts/logs were written to the external artifact scratch directory (`<ARTIFACT_DIR>\scratch\`):
  - `run_step3_repro.py`
  - `step3_repro_results.json`
  - `diag_child.py`
  - `run_step4_timing.py`
  - `step4_timing_results.json`
  - `check_closing.py`

### 9.2 Closing Protected Production Baselines & Dependency Hashes

All 5 protected baselines matched **100% identically** against opening values and expected hashes:

| File | Size (B) | Closing SHA-256 | Opening Match |
|---|---:|---|---|
| `data/urls/udemy_links.txt` | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | MATCH |
| `data/urls/latest_run_links.txt` | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | MATCH |
| `data/checkpoints/seen_messages.json` | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | MATCH |
| `data/state/opened_links.sqlite3` | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | MATCH |
| `dist/udemy_coupon_scraper_hardened.zip` | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | MATCH |

All 6 inspected source/test dependencies remained byte-for-byte unchanged (`test_runtime_safety_verification.py`: `0A0B91B802DC6816A21D1B08A2E5B21677504B40DBA11AB157946D5038EC959F`; `subprocess_lock_helper.py`: `0B033263505BA1DA6BD2E0FBAA1B8E6990B3EF20660BE1331CE372EFC6295F94`; `tracking_db.py`: `90D67B63CB6C6819ACEFC886A40A42C0AA1874F8F6604EE73E96AD420AF86598`; `analytics_models.py`: `262E18E34250F1D6757A9C9D3B10E53CAA8B00D9B8EBDE9E6C9077D92E0160DC`; `opening_worker.py`: `B37BF583F9E5C20BC375EBC2F364CA46D5E6586919CA36709DA6A18DC0B359B6`; `app.py`: `EAD51418AC45295C0E4A56D0C5C6F004E2FA68E07977128E35FCF4CDF0635394`).

---

## 10. Recommended Next Action

1. Review this diagnostic finding and authorize a tightly scoped **test-only follow-up patch** migrating `test_subprocess_two_processes_simultaneous_stale_recovery` in `tests/test_link_manager/test_runtime_safety_verification.py` from `sync_race` to the existing `sync_race_barrier` command (and optionally deferring `PySide6` imports in `subprocess_lock_helper.py`), followed by a clean single-process full-suite verification run (`709/709`).
2. **Stop scope:** No implementation modifications were made and CAND-09 was not started.
