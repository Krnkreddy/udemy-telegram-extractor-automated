# Phase 7.3 - C2.2.3-A.1 Test Credential Isolation: Implementation Report

**Date:** 2026-12-22 (IST)
**Project:** `D:\Udemy-Coupon-Scraper-from-CourseFolder-Telegram`
**Scope:** test-support code only, to fix finding N-1

| Label | Meaning |
|---|---|
| **[WIN]** | Observed on the real Windows machine: operator-run script, complete log read |
| **[WORKSPACE]** | Observed earlier on a Linux copy with synthetic credentials. Not Windows evidence |
| **[RECORD]** | Taken from the implementation record of this task; not re-inspected while writing this report |

This report contains no credential values, session strings or phone numbers.

## 1. Executive summary

**Recommendation: accept C2.2.3-A.1, once the one open check on the active Telegram session file (section 16, item 1) is done.**

- All 48 checks in the Windows run passed [WIN].
- The full suite passed twice: 817 of 817, with no failures or skips [WIN].
- During an audited full suite, the real `.env` was opened **0 times**. A normal app import opened it 3 times in the same setup, so the counter works [WIN].
- All five protected baselines, `.env`, `.pytest_cache` and the Git state were unchanged [WIN].
- The runner's session-file check covered only 2 of the 4 known session files. It missed the active one.

## 2. Original finding N-1 (Medium)

Test isolation redirected credential file *paths*, but not credential *values*. Each test run loaded the developer's real `.env` into the test process, and child processes could inherit the values. No test was found that contacts Telegram.

## 3. Root cause

`config.settings` loads the data-root `.env` into the process environment when it is first imported. Test modules import it during collection, before any fixture runs. A fixture alone is therefore too late.

## 4. pytest initialization timeline [RECORD]

1. pytest starts. The process environment is inherited from the shell.
2. pytest imports `tests/conftest.py`. **The new isolation code runs here, at module level.**
3. pytest collects and imports the test modules. Some import `config.settings`, which resolves the `.env` path and reads credentials. After the fix it finds none.
4. For each test, fixtures run. The existing fixture redirects paths, and the new one stops credential variables leaking between tests.
5. When the session ends, the original environment values are restored.

The new tests assert that `config.settings` had not been imported before step 2, and take a snapshot of what collection captured in step 3.

## 5. Files changed

| File | Change | SHA-256 [WIN] |
|---|---|---|
| `tests/conftest.py` | Modified, +82 lines, none removed [RECORD] | `D2DF663BCEA54D506A75EC69DC25283F18781815A5DAAA3B8C3A99825EFF7926` |
| `tests/test_phase7_3_component2_2_3_a1_credential_isolation.py` | New, 14 tests | `D909F3656F10B82D4EED99A5A8A3FA71B508B0FD1F0400C16F80CC860FF3F707` |

`tests/conftest.py` was previously `5C8A782DAA0D41D487638EC4E6E9D50CA04C7BF30CD63D4760A1BEA5831FEC28`. Both files had the same hashes before and after the Windows run. No production source, configuration or dependency was changed [RECORD].

## 6. Design [RECORD]

- Remove `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` from the test process environment before any project import.
- Point the existing `UDEMY_ENV_FILE` setting at a path that never exists, so the real `.env` is never selected.
- Restore the original values when the session ends.
- Use a per-test fixture to undo any credential variable a test sets directly.

This uses a setting the application already had, so production code did not need to change.

## 7. Environment isolation behaviour

Tests start with no Telegram credentials. A test that needs credentials supplies synthetic ones. A test about missing credentials sees them as missing. The outcome is the same whether or not the developer has credentials configured.

## 8. Subprocess isolation behaviour

- Children that inherit the test environment receive the cleaned one.
- Children given an explicit environment must derive it from the cleaned one, or point `UDEMY_DATA_DIR` or `UDEMY_ENV_FILE` at an isolated location. A static test scans the test files and fails if one does not.
- In the audited run the hook was active in 64 Python processes, with 0 opens of the real `.env` [WIN].

## 9. Regression tests added (14)

| Required test | Coverage |
|---|---|
| 1. Real `.env` isolation | Real path never selected or injected |
| 2. Isolation during collection | Collection snapshot, plus two simulated developer setups (`.env` file, OS variables) |
| 3. Subprocess isolation | Inheriting child sees nothing; static guard on explicit environments |
| 4. Synthetic credentials | Work from OS variables and from a file |
| 5. Missing credentials | Detected without loading the real `.env` |
| 6. Precedence | OS variables beat `.env`; partial values are not mixed |
| 7. Restoration | Helpers restore exactly; no leak between tests |
| 8. No dependency on real credentials | Same outcome in four developer setups |

One further test checks that isolation is in place before configuration is imported.

With the old `conftest.py`, 10 of the 14 failed. With the new one, all 14 passed [WORKSPACE].

## 10. Existing tests affected

None were modified, skipped or deselected for this task [RECORD]. The suite grew from 803 to 817, which is exactly the 14 new tests [WIN].

## 11. Windows test results [WIN]

Windows 10.0.26300, PowerShell 5.1.26100, Python 3.12.10, pytest 9.2.0, Telethon 1.45.0. Not run as administrator.
Run ID `dfd00891a512`, started 10:27:56 IST, 14.2 minutes.

Commands were `py -3.12 -m pytest -p no:cacheprovider -q -rfEs --tb=short --basetemp <run folder> <files>`. The exact commands are in the log.

| Group | Result | Exit | Seconds |
|---|---|---:|---:|
| A. New C2.2.3-A.1 tests | 14 passed | 0 | 15.3 |
| B. C2.2.3-A isolation | 5 passed | 0 | 4.9 |
| C. Security scanner and ZIP | 18 passed | 0 | 27.1 |
| D. C2.2.1 and C2.2.2 | 23 passed | 0 | 18.0 |
| E. C1 and C2.1 | 54 passed | 0 | 23.3 |
| F. Checkpoint and Phase 7.2 | 36 passed | 0 | 12.0 |
| G0. Collection | 817 collected | 0 | 4.5 |
| H1. `main.py --test` | 25 self-tests passed | 0 | 1.7 |
| H2. `open_link_manager.py --test` | Offline start OK | 0 | 6.6 |
| H3. `open_link_manager.py --run-scraper --test` | 25 self-tests passed | 0 | 1.7 |
| I. Secret scanner | 378 files and 121 ZIP entries, 0 findings | 0 | 2.8 |

H2 printed the same Qt font and signal warnings as the previous run. They did not affect the result.

## 12. Full-suite result [WIN]

| Run | Collected | Passed | Failed | Skipped | Deselected | Time |
|---|---:|---:|---:|---:|---:|---:|
| G. Full suite | 817 | 817 | 0 | 0 | 0 | 363.55 s |
| J2. Full suite with the `.env` audit hook | 817 | 817 | 0 | 0 | 0 | 356.04 s |

## 13. Security verification

| Requirement | Result | Evidence |
|---|---|---|
| Real `.env` not read by tests | Met | 0 opens in J2; 3 in the control [WIN] |
| Values not passed to children | Met | Group A child-process tests; hook in 64 processes [WIN] |
| Synthetic and missing credentials work | Met | Group A [WIN] |
| Precedence unchanged | Met | Groups A and D [WIN]; no production change [RECORD] |
| Isolation before configuration import | Met | Group A [WIN] |
| Environment restored | Met | Group A [WIN] |
| No credentials in the log | Met as far as patterns can show | No line needed masking; a separate search found no 32-digit hex value |
| No Telegram network access | No sign of it, not monitored | Only offline commands were run. The earlier audit found no unmocked client |
| No session file opened or modified | **Partly verified** | 2 of 4 files unchanged by size and time [WIN]. Opens were not monitored |

## 14. Protected baselines [WIN]

| File | Size | SHA-256 | Before | After |
|---|---:|---|---|---|
| `data/urls/udemy_links.txt` | 661634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | Exact | Exact |
| `data/urls/latest_run_links.txt` | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | Exact | Exact |
| `data/checkpoints/seen_messages.json` | 129853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | Exact | Exact |
| `data/state/opened_links.sqlite3` | 106496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | Exact | Exact |
| `dist/udemy_coupon_scraper_hardened.zip` | 299041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | Exact | Exact |

They were also re-checked after every group.

## 15. Git state [WIN]

| Item | Before and after |
|---|---|
| Branch and HEAD | `phase-7.2`, `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb` |
| Staged | Nothing |
| Working tree | 17 modified, 26 untracked, identical lists |
| Index file | Identical SHA-256 |
| Local refs | Identical |

The 26 untracked files are the 24 from the previous validation, plus that validation's report and the new test file. Nothing was committed or pushed by this task. The remote repositories were not re-queried for this report.

## 16. Limitations

1. **Session-file check gap.** The runner looked for session files in the project root and `data\`, but not in `sessions\`. It therefore missed two of the four recorded files, including the active `sessions/udemy_session.session`. Comparing its modified time with the recorded 2026-11-16 22:36 closes this gap for modification.
2. The audit hook counts opens made through Python. It would not see a native library opening the file directly. It also does not load in children that a test starts with a fully explicit environment; the isolation tests cover those with synthetic data.
3. `.env` was compared by size and modified time, not by content, to avoid reading it.
4. Network traffic was not monitored.
5. The run was performed by the operator from a supplied script, runner SHA-256 `26974617C5682616D4E83351DB0E805F631BC126DC1AD34195EA4AAF19419693`, which matches the reviewed file.
6. The copy of the new test file in the project Library has a different hash (`6D9B822F...A35C`) from the file on the PC. The PC file is the one tested. The Library copy should not be used.
7. The design details marked [RECORD] were not re-inspected in the code for this report.

## 17. Remaining risks

- [Redacted for public archive: one security remark.] (SEC-1)
- The new repository's daily GitHub workflow was still active at the last check.
- All Phase 7.3 work, including this fix, is uncommitted and exists only on one PC.
- M-1, L-1, L-2 and L-3 from C2.2.3-A remain accepted limitations.

## 18. Acceptance recommendation

The section 18 acceptance criteria of the task are met by the evidence above, with network access assessed from the commands and code rather than by monitoring. I recommend acceptance once section 16 item 1 is closed. The decision is the operator's.

## 19. Recommended next task

**SEC-1: replace the exposed Telegram credentials**, before C2.2.3-B and before anything is published. C2.2.3-B has not been started and needs separate authorization.

---

**Evidence:** `C2_2_3_A1_WINDOWS_VERIFICATION_RUN_20261222_102756_dfd00891a512.log`, SHA-256 `02C3485E8EDABE22892AAA8DE766E25154091D4123A79A464756B9A3E66D48A8`
