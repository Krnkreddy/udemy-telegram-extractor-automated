# Phase 7.3 - C2.2.3-A.1 Independent Audit and Acceptance Report

**Date:** 2026-12-22 (IST)
**Project:** `D:\Udemy-Coupon-Scraper-from-CourseFolder-Telegram`, branch `phase-7.2`
**Type:** read-only audit

| Label | Meaning |
|---|---|
| **[CODE]** | Read directly from the current files on the Windows PC |
| **[WIN]** | Shown in the complete Windows log, run `dfd00891a512` |
| **[PROBE]** | Reproduced on a throwaway Linux copy with synthetic data. Not Windows evidence |
| **[USER]** | Supplied by the operator |

This report contains no credential values, session strings or phone numbers.

## 1. Executive summary

**Verdict: ACCEPTED WITH DOCUMENTED LIMITATIONS**

Finding N-1 is remediated. Tests no longer load Telegram credentials from the real `.env` or from operating-system variables, and child processes do not inherit them. The code shows why, and the Windows log confirms it.

There is one Medium finding. **The isolation does not cover the third credential source, the DPAPI store.** If `credentials.dpapi` existed in the project folder, importing the tests would load real credentials from it into the test process. No such file was found on this PC, so nothing is exposed today. It should be fixed before C2.2.3-B, or before anyone saves credentials to that store.

| Severity | Count |
|---|---:|
| Critical | 0 |
| High | 0 |
| Medium | 1 |
| Low | 4 |
| Informational | 5 |

**Independence:** this audit was done by the same AI assistant that wrote the runner and the implementation report, in a project where it also made the fix. I re-derived the conclusions from code and log, but this is not a review by a separate party.

## 2. Scope and authorization boundary

**Done:** read the two implementation files, the related configuration code and all 53 Python files under `tests/`; read the full Windows log; listed file names, sizes and dates; ran small probes on a throwaway copy with synthetic credentials.

**Not done:** no project file was changed. The Windows runner, the scraper and the project test suite were not run. `.env` and session files were not opened or copied. There was no Telegram contact and no Git write. C2.2.3-B was not started.

## 3. Implementation file hashes [CODE]

| File | Bytes | SHA-256 | Reported value |
|---|---:|---|---|
| `tests/conftest.py` | 14157 | `D2DF663BCEA54D506A75EC69DC25283F18781815A5DAAA3B8C3A99825EFF7926` | Match |
| `tests/test_phase7_3_component2_2_3_a1_credential_isolation.py` | 15951 | `D909F3656F10B82D4EED99A5A8A3FA71B508B0FD1F0400C16F80CC860FF3F707` | Match |

Both also match the hashes logged before and after the Windows run.

- **The `conftest.py` change only adds code.** Removing the new block and its two imports reproduces the previous file exactly (`5C8A782D...FEC28`).
- **Related production files are unchanged.** `config/settings.py`, `env_config.py`, `paths.py`, `credential_store.py`, `entry_dispatch.py` and `cli.py` match the abbreviated hashes recorded before this fix.

## 4. Static review

| Question | Result | Basis |
|---|---|---|
| Are the two variables removed before test modules are imported? | **Yes** | `tests/conftest.py:86` runs at import, before collection. The root `conftest.py` only edits the import path [CODE] |
| Is the real `.env` prevented from being selected? | **Yes** | `UDEMY_ENV_FILE` points to a unique path that is never created. The loader stops when the file is absent, so it does not open anything [CODE, PROBE] |
| Are original values restored? | **Yes** | `pytest_unconfigure`, lines 91-93. Worked after a normal session and after a collection error [PROBE] |
| Do credentials leak between tests? | **No real ones** | Per-test fixture, lines 96-109. One edge case with synthetic values: F-3 |
| Do credentials reach child processes? | **No** | See 4.2 |
| Are failures handled safely? | **Yes** | The change affects only the pytest process, so a crash cannot alter the user's environment |
| Is production behaviour unchanged? | **Yes** | No production file changed. Precedence remains OS environment, then DPAPI, then `.env` [CODE] |
| Are there side effects outside the test process? | **None found** | The absent path is only a name; no file is created |
| Is the DPAPI store isolated during collection? | **No** | F-1 |

### 4.1 Import order and reloads

`config.settings` reads the environment, then `.env`, then resolves credentials, all at import. By then the isolation is in place.

A reload helper exists in `test_phase7_2_runtime_paths_config_logging.py:67`, but nothing calls it. The only active reload runs in a child process with its own synthetic data folder.

If a pytest plugin imported `config.settings` before `conftest.py`, the isolation would be too late. One test detects this, but nothing prevents it (F-6).

### 4.2 Child processes

I checked all 48 direct `subprocess` calls in the tests.

- **32 pass no environment.** They inherit the cleaned one.
- **16 pass an environment.** Five are derived from the cleaned one. The other 11 are built from scratch, and each sets `UDEMY_DATA_DIR` to a temporary folder.
- **The scraper runner** starts children through Qt with the process environment, which is also the cleaned one.

No current call can reach the real `.env`. The automatic check meant to keep it that way is weaker than it looks (F-2).

### 4.3 Test quality

The 14 tests exercise real behaviour. Several start real child processes, and the simulated developer setups include a control that proves the leak would occur without the fix.

Two gaps: no scenario covers a DPAPI store, and the collection check accepts `dpapi` as a source. `test_collection_time_configuration_captured_no_credentials` rejects only `os_env` and `env_file`.

## 5. Windows verification evidence [WIN]

Log SHA-256 `02C3485E8EDABE22892AAA8DE766E25154091D4123A79A464756B9A3E66D48A8`. The runner hash in the log matches the reviewed runner.

| Claim | Supported by the log? |
|---|---|
| 48 checks passed | Yes: 48 PASS, 0 FAIL |
| Full suite 817/817 | Yes: exit 0, 363.55 s |
| Second full suite 817/817 | Yes: exit 0, 356.04 s |
| No skipped tests | Yes: neither summary reports any skipped, failed or deselected test |
| 14 focused tests passed | Yes: exit 0 |
| Zero `.env` opens in the suite | Yes, within the limits in section 6 |
| Three `.env` opens in the control | Yes |
| Baselines unchanged | Yes: 5 exact before, after each group, and at the end |
| Git state unchanged | Yes: the before and after blocks are identical, including the index hash |
| `.pytest_cache` unchanged | Yes: contents and timestamps |
| Offline smoke tests passed | Yes: 3 of 3, exit 0 |
| Secret scan passed | Yes: 378 files and 121 ZIP entries, 0 findings |

Other groups: C2.2.3-A isolation 5, security and ZIP 18, C2.2.1 and C2.2.2 23, C1 and C2.1 54, checkpoint and Phase 7.2 36. All exited 0.

## 6. `.env` audit-hook assessment

**Conclusion: the zero-open result is strong evidence, but does not prove it alone. Together with the code, it establishes that the tests did not load the real `.env`.**

**Why it is credible**
- The hook uses Python's audit events, which cover `open()` and `os.open()`, the routes used by the `.env` loader.
- The control recorded 3 opens with the same hook. My synthetic reproduction also gave 3 without isolation and 0 with it [PROBE].
- The hook was active in 64 Python processes during the suite.
- The code gives an independent reason for zero: the real path is never selected.

**What it cannot see**
- **Children without the hook.** The 11 from-scratch environments omit `PYTHONPATH`, and one more replaces it. The 11 use temporary data folders. The twelfth inherits the cleaned environment.
- **Non-Python file access.** In Python 3.12 on Windows, `shutil.copy2` uses a native copy that does not raise an `open` event. I found no test that copies the real `.env`.
- **Other credential files.** The hook watched only `.env`, not `credentials.dpapi`.
- **Existence checks**, which do not read contents.

## 7. Protected baselines

| File | Size | SHA-256 [WIN] | Before and after | Last modified |
|---|---:|---|---|---|
| `data/urls/udemy_links.txt` | 661634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | Exact | 16 Nov 2026 |
| `data/urls/latest_run_links.txt` | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | Exact | 8 Dec 2026 |
| `data/checkpoints/seen_messages.json` | 129853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | Exact | 16 Nov 2026 |
| `data/state/opened_links.sqlite3` | 106496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | Exact | 25 Nov 2026 |
| `dist/udemy_coupon_scraper_hardened.zip` | 299041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | Exact | 23 Nov 2026 |

During this audit I confirmed the current sizes and modified dates by listing the folders. I did not copy these files or recompute their hashes, so the hashes rest on the Windows log.

## 8. Session-file preservation limitation

**The runner did not prove that the files in `sessions\` were preserved.** It checked only the project root and `data\`, and so covered the two legacy copies in the root.

| File in `sessions\` | Size | Last modified [USER] |
|---|---:|---|
| `session_name.session` | 28672 | 20 Oct 2026, 14:31:36 |
| `udemy_session.session` | 28672 | 16 Nov 2026, 22:36:41 |

My own listing agrees with these values.

**There is no comparison taken immediately before the run.** An earlier record does exist, though: the reconciliation report of 20 December lists both files with the same size and the same modified time, to the minute. That is supporting evidence only. Dates can be reset, contents were never hashed, and reading a file does not change its modified date.

There is **no evidence of modification**. This is a gap in the evidence, not a sign of a problem.

## 9. Security assessment

| Check | Result |
|---|---|
| Credentials in test output | None found. The log has no 32-digit hex value, and no line needed masking |
| Credentials in reports | None in this report or the implementation report |
| Precedence weakened | No. Production code is unchanged |
| Telethon or session behaviour changed | No |
| Network access introduced | No. The new tests make no network calls |
| Existing Telegram clients in tests | Replaced with fakes wherever a client would be created. The command-line test that uses placeholders exits before connecting |
| Network monitored during the run | No (F-8) |

The exposed Telegram credentials remain a separate issue. Replacing them and ending old sessions is the operator's responsibility.

## 10. Findings

### Medium

**F-1. The DPAPI credential store is not isolated during collection.**
- **Where:** `tests/conftest.py:59-88`. It handles two variables and the `.env` path, but not the data folder. `config/settings.py:73-77` then checks `credentials.dpapi` in the real project folder.
- **Effect:** if that file held valid credentials, `API_ID` and `API_HASH` in `config.settings` would hold real values for the whole session. The per-test fixture replaces the store's path but not those loaded values. They would not enter `os.environ`, so child processes would not inherit them.
- **Evidence:** with a synthetic store in place, the isolated import opened it, and a simulated valid store was accepted as the source [PROBE].
- **Today:** not active. A search of the project folder by name found no `.dpapi` file. The search could not enter one folder, but the store's own location, the project root, was visible.
- **Why Medium:** no current exposure, but C2.2.3-B concerns authentication and could lead to this file being created.
- **Recommendation:** in a separately authorized change, also isolate the store during collection, add a DPAPI scenario to the tests, and make the collection test require the source `none`.
- **N-1:** this does not reopen N-1, which concerned `.env` and environment variables.

### Low

**F-2. The static check on child environments can be bypassed.** It accepts any environment whose code mentions `os.environ`. It would accept one that copies only `PATH`, or one that removes both isolation settings [PROBE]. All 48 current calls are safe, but a future unsafe one might not be caught.

**F-3. A synthetic value can leak between tests in one case.** If a test writes a credential variable directly and then changes it with `monkeypatch`, the direct value returns after the cleanup [PROBE]. No current test does this, and only a value set by a test could leak.

**F-4. The audit hook has blind spots.** See section 6.

**F-5. Session-file evidence is incomplete.** See section 8.

### Informational

**F-6.** Early import of `config.settings` by a plugin is detected by one test but not blocked. A run that leaves out that test would not notice.

**F-7.** The tests cover the restore helper but not the `pytest_unconfigure` hook that calls it. I confirmed the hook works [PROBE].

**F-8.** Network traffic was not monitored. The no-access conclusion rests on code review and offline commands.

**F-9.** The implementation report overstates two points: that results are the same whether or not credentials are configured (not true for a DPAPI store), and that the static check fails for any unsafe environment (F-2). This audit corrects both.

**F-10.** The audit was not done by a separate party. See section 1.

## 11. Acceptance decision

**ACCEPTED WITH DOCUMENTED LIMITATIONS**

**Reasons**
- Both routes in N-1, the real `.env` and OS variables, are closed at the right point in startup.
- The Windows log supports every reported result.
- Production code and protected data are unchanged.
- No Critical or High finding exists.

**Why not plain ACCEPTED:** F-1 leaves one credential source outside the isolation, and the session-file and network evidence is incomplete.

**Condition:** fix F-1 before C2.2.3-B starts, and before a DPAPI credential store is created on this PC. F-2 and F-3 can be fixed in the same small change.

**Unresolved**

| Item | What would close it |
|---|---|
| F-1 | A separately authorized test-only change, then a Windows run |
| F-2, F-3 | The same change, or formal acceptance |
| F-4, F-8 | Accept as limits of the method |
| F-5 | A before-and-after check of `sessions\` in the next Windows run |

This verdict does not authorize any further work. The final decision is the operator's.
