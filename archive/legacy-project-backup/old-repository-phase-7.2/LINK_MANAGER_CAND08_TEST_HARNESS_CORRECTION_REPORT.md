# LINK MANAGER — CAND-08 REGRESSION CORRECTION REPORT

**Repository:** `<REPO_ROOT>`  
**Task:** Minimal test-only correction for Phase 6.1.1 subprocess stale-recovery test-harness race (`TestSubprocessLockAtomicity::test_subprocess_two_processes_simultaneous_stale_recovery`)  
**Opening Checkpoint Timestamp:** `2026-12-03T09:46:35.314436+05:30`

---

## 1. Executive Verdict

**PASS — FULL REPOSITORY REGRESSION GATE CLEARED (`709 passed, 0 failed, 0 skipped, 0 errors`, exit code `0`).**

A minimal, strictly test-only correction migrated `TestSubprocessLockAtomicity::test_subprocess_two_processes_simultaneous_stale_recovery` in `tests/test_link_manager/test_runtime_safety_verification.py` from the unsynchronized `sync_race` helper command to the already existing two-phase `sync_race_barrier` command in `tests/test_link_manager/subprocess_lock_helper.py`. Zero production source files, lock/worker/reaper modules, helper scripts, CAND-08 code, or protected data files were altered. Every targeted check (`1/1`, `10/10` consecutive runs, `21/21`, `543/543`, `166/166`) and the complete single-process repository suite (`709/709` across `40` test files) passed cleanly.

---

## 2. Opening Repository & Baseline State

- **Workspace path:** `<REPO_ROOT>`
- **Opening timestamp:** `2026-12-03T09:46:35.314436+05:30`
- **Git metadata status:** `.git` directory is absent (`IS_GIT_DIR: False`; `git rev-parse --abbrev-ref HEAD`, `git rev-parse HEAD`, and `git status --short` all exited with code `128`: `fatal: not a git repository (or any of the parent directories): .git`).
- **Scope snapshot:** Recorded SHA-256 hashes of all `97` `.py` files across `src/` and `tests/` prior to editing.

### 2.1 Opening Protected Baselines

| File | Expected Size (B) | Observed Size (B) | Actual SHA-256 | Match |
|---|---:|---:|---|---|
| `data/urls/udemy_links.txt` | 661,634 | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | MATCH |
| `data/urls/latest_run_links.txt` | 0 | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | MATCH |
| `data/checkpoints/seen_messages.json` | 129,853 | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | MATCH |
| `data/state/opened_links.sqlite3` | 106,496 | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | MATCH |
| `dist/udemy_coupon_scraper_hardened.zip` | 299,041 | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | MATCH |

### 2.2 Opening Target & Helper Hashes

| File | Size (B) | Opening SHA-256 |
|---|---:|---|
| `tests/test_link_manager/test_runtime_safety_verification.py` | 26,615 | `0A0B91B802DC6816A21D1B08A2E5B21677504B40DBA11AB157946D5038EC959F` |
| `tests/test_link_manager/subprocess_lock_helper.py` | 13,356 | `0B033263505BA1DA6BD2E0FBAA1B8E6990B3EF20660BE1331CE372EFC6295F94` |

---

## 3. Exact One-File Change & Rationale

### 3.1 Rationale
Previously, `test_subprocess_two_processes_simultaneous_stale_recovery` spawned `p_b` and `p_c` using `sync_race` and wrote `stale_race.trigger` (`"GO"`) immediately after `Popen(...)`. Because `subprocess_lock_helper.py` eagerly imports `PySide6.QtCore`/`QtGui` before checking the trigger file, `"GO"` existed before either child reached `sync_race`. With a fixed `0.2s` post-acquire sleep (`~247 ms` total critical section), any startup/import skew `>= ~248 ms` let the first child acquire, sleep, release, and exit before the second child called `InstanceLock.acquire()`, yielding sequential success (`[0, 0]`) instead of simultaneous contention (`[0, 1]`).

Switching exclusively this single test method to the existing `sync_race_barrier` protocol (`subprocess_lock_helper.py` L100–126) keeps stale crash setup (`acquire_and_crash`) and `InstanceLock` behavior unchanged while deterministically synchronizing both children after imports and holding the recovered lock until both contenders finish attempting acquisition.

### 3.2 Complete Diff (`tests/test_link_manager/test_runtime_safety_verification.py`)

```diff
--- a/tests/test_link_manager/test_runtime_safety_verification.py
+++ b/tests/test_link_manager/test_runtime_safety_verification.py
@@ -274,26 +274,84 @@
             capture_output=True,
             check=True,
         )
-
-        # Both B and C attempt simultaneous acquisition on the stale lock
-        sync_file = tmp_path / "stale_race.trigger"
-        p_b = subprocess.Popen(
-            [sys.executable, str(HELPER_SCRIPT), "sync_race", str(lock_file), str(sync_file)],
-            stdout=subprocess.PIPE,
-            text=True,
-        )
-        p_c = subprocess.Popen(
-            [sys.executable, str(HELPER_SCRIPT), "sync_race", str(lock_file), str(sync_file)],
-            stdout=subprocess.PIPE,
-            text=True,
-        )
-
-        sync_file.write_text("GO", encoding="utf-8")
-        out_b, _ = p_b.communicate(timeout=10)
-        out_c, _ = p_c.communicate(timeout=10)
-
-        codes = [p_b.returncode, p_c.returncode]
-        assert sorted(codes) == [0, 1], f"Exactly one must succeed and one must fail; codes: {codes}"
+        assert ready_file.exists(), "Crashed holder must record PID before exiting"
+        assert lock_file.exists() and lock_file.with_suffix(".oslock").exists(), (
+            "Stale lock files must exist prior to recovery contention"
+        )
+        crashed_pid = int(ready_file.read_text(encoding="utf-8").strip())
+
+        # Both B and C synchronize via warm barrier and attempt simultaneous stale recovery
+        go_file = tmp_path / "stale_race_go.trigger"
+        release_file = tmp_path / "stale_race_release.trigger"
+        ready_files = [tmp_path / "stale_ready_b.txt", tmp_path / "stale_ready_c.txt"]
+        attempt_files = [tmp_path / "stale_attempt_b.txt", tmp_path / "stale_attempt_c.txt"]
+
+        procs = []
+        for i in range(2):
+            p = subprocess.Popen(
+                [
+                    sys.executable,
+                    str(HELPER_SCRIPT),
+                    "sync_race_barrier",
+                    str(lock_file),
+                    str(ready_files[i]),
+                    str(go_file),
+                    str(attempt_files[i]),
+                    str(release_file),
+                ],
+                stdout=subprocess.PIPE,
+                stderr=subprocess.PIPE,
+                text=True,
+            )
+            procs.append(p)
+
+        try:
+            # 1. Wait until both B and C finish imports and reach the barrier
+            t0 = time.time()
+            while not all(f.exists() for f in ready_files):
+                if time.time() - t0 > 10.0:
+                    raise TimeoutError("Timed out waiting for both contenders to reach barrier")
+                time.sleep(0.01)
+
+            # 2. Release both warm contenders simultaneously against the stale lock
+            go_file.write_text("GO", encoding="utf-8")
+
+            # 3. Wait until both contenders record their acquisition attempts
+            #    while the winner still holds the recovered kernel lock
+            t1 = time.time()
+            while not all(f.exists() for f in attempt_files):
+                if time.time() - t1 > 10.0:
+                    raise TimeoutError("Timed out waiting for both stale-recovery attempts")
+                time.sleep(0.01)
+
+            attempts = [f.read_text(encoding="utf-8").strip() for f in attempt_files]
+            wins = [a for a in attempts if a.startswith("WIN")]
+            losses = [a for a in attempts if a.startswith("LOSE")]
+            assert len(wins) == 1, f"Expected exact 1 stale-recovery winner, got {attempts}"
+            assert len(losses) == 1, f"Expected exact 1 contender failure, got {attempts}"
+
+            # Stale lock metadata should now reflect the recovering winner rather than crashed Process A
+            winner_pid = int(wins[0].split()[1])
+            meta = json.loads(lock_file.read_text(encoding="utf-8"))
+            assert meta["pid"] == winner_pid and meta["pid"] != crashed_pid
+
+            # 4. Allow winner to release cleanly and collect outputs/exit codes
+            release_file.write_text("RELEASE", encoding="utf-8")
+            results = []
+            for p in procs:
+                out, _ = p.communicate(timeout=10)
+                results.append((p.returncode, out.strip()))
+
+            codes = [code for code, _ in results]
+            outputs = [out for _, out in results]
+            assert sorted(codes) == [0, 1], f"Exactly one must succeed and one must fail; codes: {codes}"
+            assert sum("ACQUIRED" in out for out in outputs) == 1, f"Unexpected outputs: {results}"
+            assert sum("FAILED" in out for out in outputs) == 1, f"Unexpected outputs: {results}"
+        finally:
+            release_file.write_text("RELEASE", encoding="utf-8")
+            for p in procs:
+                if p.poll() is None:
+                    p.kill()
```

---

## 4. Before / After Synchronization Behavior

| Aspect | Before (`sync_race`) | After (`sync_race_barrier`) |
|---|---|---|
| Stale setup | `acquire_and_crash` creates crashed `.lock` + `.oslock` | `acquire_and_crash` preserved + explicit existence check on `ready_file`, `.lock`, and `.oslock` |
| Child import ordering vs trigger | Trigger written at `t ≈ 15 ms` before Python/PySide6 imports (`~212–234 ms+`) finish | Parent blocks until both `ready_files` exist **after** all imports finish |
| Critical-section contention | Winner holds lock for fixed `0.2s` blindly; skew `>= ~248 ms` causes `[0, 0]` | Winner holds recovered lock until **both** `attempt_files` exist (`1 WIN`, `1 LOSE`), guaranteeing kernel contention regardless of startup skew |
| Stale metadata check | Checked exit codes `[0, 1]` only | Additionally asserts `.lock` JSON `pid == winner_pid != crashed_pid` and `"ACQUIRED"`/`"FAILED"` stdout counts |
| Process safety cleanup | Joined on `communicate()` only | Explicit `try ... finally` releases barrier and kills any hung child on failure/timeout |

---

## 5. Complete Targeted Verification Results (Sequential)

| Step | Command | Exit Code | Result | Duration |
|---|---|---:|---|---|
| Syntax & snapshot check | `py -3.12 .../review_patch_diff.py` (`py_compile` + `97`-file snapshot) | `0` | Only target file changed; `PY_COMPILE: OK` | `<1s` |
| Step 6.1 (Single run) | `py -3.12 -m pytest tests/test_link_manager/test_runtime_safety_verification.py::TestSubprocessLockAtomicity::test_subprocess_two_processes_simultaneous_stale_recovery -v` | `0` | `1 passed` | `3.64s` |
| Step 6.2 (10 consecutive runs) | Sequential runner (`run_patch_step6_2.py` invoking pytest 10 times) | `0` | `executed=10 passed=10 failed=0` | Total ~`75.4s` (individual runs below) |
| Step 6.3 (Phase 6.1.1 file) | `$env:QT_QPA_PLATFORM='offscreen'; py -3.12 -m pytest tests/test_link_manager/test_runtime_safety_verification.py -q` | `0` | `21 passed` | `34.34s` |
| Step 6.4 (Link Manager suite) | `$env:QT_QPA_PLATFORM='offscreen'; py -3.12 -m pytest tests/test_link_manager/ -q` | `0` | `543 passed` | `279.63s` (`0:04:39`) |
| Step 6.5 (Non-Link-Manager suite) | `py -3.12 -m pytest --ignore=tests/test_link_manager -q` | `0` | `166 passed` | `8.92s` |

### 5.1 Step 6.2 — 10 Consecutive Repetitions (`patch_step6_2_10x_results.json`)

| Run # | Exit Code | Status | Duration (s) |
|---:|---:|---|---:|
| 01 | 0 | PASS | 5.482 |
| 02 | 0 | PASS | 8.757 |
| 03 | 0 | PASS | 6.604 |
| 04 | 0 | PASS | 9.803 |
| 05 | 0 | PASS | 8.539 |
| 06 | 0 | PASS | 9.566 |
| 07 | 0 | PASS | 6.808 |
| 08 | 0 | PASS | 7.555 |
| 09 | 0 | PASS | 5.691 |
| 10 | 0 | PASS | 6.569 |

---

## 6. Full Repository Regression Gate

- **Command executed:** `$env:QT_QPA_PLATFORM='offscreen'; py -3.12 -m pytest -q`
- **Collected / Executed:** `709` tests across `40` test files (`543` in `tests/test_link_manager/` + `166` outside `tests/test_link_manager/`)
- **Passed / Failed / Skipped / Errors:** **`709 passed, 0 failed, 0 skipped, 0 errors`**
- **Duration:** `349.28s` (`0:05:49`)
- **Process Exit Code:** **`0`** (Gate Verdict: **PASS**)

---

## 7. Final Protected Baseline Hashes (Closing)

| File | Size (B) | Closing SHA-256 | Opening Match |
|---|---:|---|---|
| `data/urls/udemy_links.txt` | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | MATCH |
| `data/urls/latest_run_links.txt` | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | MATCH |
| `data/checkpoints/seen_messages.json` | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | MATCH |
| `data/state/opened_links.sqlite3` | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | MATCH |
| `dist/udemy_coupon_scraper_hardened.zip` | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | MATCH |

---

## 8. Final Test-File & Helper Hashes

| File | Size (B) | Closing SHA-256 | Opening Comparison |
|---|---:|---|---|
| `tests/test_link_manager/test_runtime_safety_verification.py` | 29,584 | `36FC442700F0C513D95346144E7A9663A003D70BD7034214EF3E74D1F9A2FF3B` | Modified (authorized single target) |
| `tests/test_link_manager/subprocess_lock_helper.py` | 13,356 | `0B033263505BA1DA6BD2E0FBAA1B8E6990B3EF20660BE1331CE372EFC6295F94` | UNCHANGED |

---

## 9. Exact Files Changed & Environment Confirmation

- **Only existing code/test file modified (verified across all `97` `.py` files in `src/` and `tests/`):**
  - `tests/test_link_manager/test_runtime_safety_verification.py`
- **Report artifact created:**
  - `LINK_MANAGER_CAND08_TEST_HARNESS_CORRECTION_REPORT.md` (and identical artifact copy in conversation brain directory)
- **External scratch scripts/logs used only for verification (outside repository):**
  - `patch_opening_check.py`, `cand08_patch_opening_snapshot.json`, `cand08_patch_original_target.py.bak`, `review_patch_diff.py`, `cand08_patch_diff.patch`, `run_patch_step6_2.py`, `patch_step6_2_10x_results.json`, `patch_closing_check.py` inside `<ARTIFACT_DIR>\scratch\`
- Confirmed: zero production source files (`src/`), zero helper scripts, zero protected data files modified; no real scraper launched; no Telegram network connection made; no browser launched; CAND-09 was not started.

---

## 10. Limitations & Git Metadata Availability

- **No Git repository:** Because `.git` is absent in `<REPO_ROOT>`, `git branch`, `git rev-parse HEAD`, and `git status` cannot be verified (`exit code 128`). Single-file change boundaries were verified deterministically instead via full pre/post SHA-256 snapshots across all `97` Python files in `src/` and `tests/` plus unified diff comparison against the opening byte backup.
- Stopped cleanly after report generation without starting CAND-09.
