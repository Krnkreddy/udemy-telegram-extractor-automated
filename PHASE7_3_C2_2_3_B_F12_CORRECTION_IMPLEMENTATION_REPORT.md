# F-12: Rate-limit setting correction

## Implementation report

| Item | Value |
|---|---|
| Component | Phase 7.3, C2.2.3-B, Telegram authentication service |
| Date | 23 December 2026, updated 24 December 2026 |
| Status | **CLOSED on 24 December 2026: verified correction, accepted by the operator, with limitations.** See sections 10 and 11 |
| Earlier status, 23 December 2026 | Implemented and tested on Linux only. Not verified on Windows. F-12 stayed open until a Windows run passed and the operator accepted the result |
| Authorization | Operator approval of 23 December 2026, naming both design documents and accepting their limitations |

Design documents:

| Document | SHA-256 |
|---|---|
| `PHASE7_3_C2_2_3_B_F12_RATE_LIMIT_RACE_CORRECTION_DESIGN_AND_AUTHORIZATION_BRIEF.md` ("the brief") | `97996C974FAC939FEAF426DFAF753892DE6B5D833A62A1A25F7DC980AFB0B586` |
| `PHASE7_3_C2_2_3_B_F12_MARKER_COMPATIBILITY_DESIGN_CLARIFICATION.md` ("the clarification") | `50E4E942CB1D69683E4A488FCD7AA2A00310F05FE33A68774E5CCA09706B2ECF` |

**Update of 24 December 2026.** Sections 10 and 11 record the Windows verification and the operator's acceptance. Sections 1 to 9 describe the implementation as it was reported on 23 December 2026, before the Windows run. They are kept, and notes mark what has changed since. Documentation only.

## 1. Result

A setting that the caller changes during a health check is now kept in both conditions:

- **Condition A:** a change made before another overlapping check starts is saved again and restored.
- **Condition B:** a caller's explicit 0 is recognized and kept.

This is shown by tests on Linux with Telethon 1.45.0. No live Telegram request was made.

**Update of 24 December 2026:** the Windows run in section 10 has since passed with the same files.

## 2. Changed files

| File | Before | After |
|---|---|---|
| `src/udemy_common/telegram_auth_service.py` | `122849638F38FA578AC07BA86BCF1CC22D8003AF7EEABD02A62702666723A6B9` | `9C6B775AE2103D0E850AE47F80E04669DCE9BD3F1A10E89E760B375A310D7294` |
| `tests/test_phase7_3_component2_2_3_b_auth_service.py` | `A219973500D64AF0471D1C9847F70D3C31400CDBDC4462015D36B5C0D3E50139` | `A54335E40BFE1DFFFCBFD97248AE06AEE72EAED9AC03CCC6A0EB39E4EA846DA0` |

This report is the only other new file.

### Service

All changes are in the rate-limit block and in the description of `probe_client_health()` (now lines 697-783).

- `_SuspendedFloodSleep` is the marker. It equals 0, counts as true and is recognized by identity.
- `_FloodSleepSuspension` holds the caller's value, the marker and the number of running checks.
- `_flood_waits_raised()` follows the approved sketch. It saves the caller's value again when another check starts, and restores it only if the marker is still in place.
- The descriptions state the accepted limitations.

There are no new parameters, statuses or report fields, and no lock. No other part of the service changed.

### Tests

211 lines were added. No existing line was changed or removed. A small fake client, `_GatedClient`, lets each test decide which check finishes first.

## 3. The 26 new cases

| Plan | Test | Cases |
|---|---|---|
| A1 | `test_a_change_between_the_starts_of_two_checks_is_kept` | 4 |
| A2 | `test_a_change_after_both_checks_started_is_kept` | 4 |
| A3 | `test_the_last_of_several_changes_is_kept` | 1 |
| A4 | `test_a_change_survives_the_cancellation_of_one_overlapping_check` | 2 |
| B1 | `test_an_explicit_zero_is_kept` | 1 |
| B2 | `test_an_explicit_zero_is_kept_however_the_check_ends` | 4 |
| C1 | `test_an_unchanged_setting_returns_only_after_the_last_check` | 2 |
| C2 | `test_sequential_checks_do_not_remember_an_earlier_setting` | 1 |
| C3 | `test_checks_of_different_clients_are_independent` | 1 |
| R1 | `test_the_marker_works_with_telethons_own_client` | 2 |
| R2 | `test_a_remembered_rate_limit_is_reported_at_once` | 1 |
| S1 | `test_telethons_setter_keeps_the_marker` | 1 |
| S2 | `test_a_callers_zero_is_not_the_marker` | 2 |
| | **Total** | **26** |

In B2, the fake client sets the 0 while its request runs, instead of the test doing it from outside. This keeps the time-limit case independent of the computer's speed.

## 4. Test results (Linux workspace, not Windows evidence)

Environment: Python 3.12.3, pytest 9.2.0, Telethon 1.45.0. The workspace is a separate copy of the project's source and tests.

| Run | Result |
|---|---|
| New tests against the **unchanged** service | 19 failed and 7 passed, exactly as predicted in the design |
| Focused file, corrected service | **220 passed**, in each of three runs |
| Full suite, corrected service | **1089 passed, 3 failed, 0 skipped** of 1092 |

Of the 19 failures, 14 showed the lost setting itself (60 instead of 0 or 7). The other 5 failed because the unchanged service has no marker.

The full suite ran in four parallel parts of 541, 227, 181 and 143 tests.

**The three failures are not related to this change.** The same three fail with the original service in the same workspace, and they were already recorded as Linux-only in the earlier correction:

- `test_frozen_scraper_runner_executes_without_main_py_on_disk`
- `test_runtime_env_and_data_dir_inheritance_from_unrelated_cwd`
- `test_windows_backend_frees_memory_on_exception_and_handles_failures`

### Deliberate faults

Each fault was put into a temporary copy. The 35 rate-limit tests then ran. **All 10 faults were detected.**

| # | Fault | Failing tests |
|---|---|---|
| 1 | Compare by value when a check ends | 8 |
| 2 | Do not save the caller's value when another check starts | 7 |
| 3 | Save only values other than 0 | 3 |
| 4 | Marker counts as false | 7 |
| 5 | Restore after the first check instead of the last | 5 |
| 6 | Always restore the saved value | 11 |
| 7 | One shared entry for all clients | 3 |
| 8 | Telethon setter uses `int(value or 0)` | 7 |
| 9 | Telethon setter uses `max(0, value or 0)` | 7 |
| 10 | Telethon getter converts the value | 7 |

## 5. Acceptance criteria

Criteria 4, 8 and 9 were open on 23 December 2026 and have been met since.

| # | Criterion | Status |
|---|---|---|
| 1 | Predicted tests fail before and pass after the correction | Met on Linux |
| 2 | All other new tests pass on both versions | Met on Linux |
| 3 | The 194 existing focused tests pass unchanged | Met on Linux |
| 4 | Full suite passes on Windows | **Met:** 1092 of 1092 in run `7c791daf8306` (section 10) |
| 5 | All deliberate faults are detected | Met on Linux |
| 6 | Only the two files change, limited to the approved block | Met |
| 7 | No public interface, status or report field changes | Met |
| 8 | New Windows run on these exact hashes | **Met:** authorized and passed, run `7c791daf8306` (section 10) |
| 9 | Operator accepts the result | **Met:** accepted on 24 December 2026 (section 11) |
| 10 | The description contains the limitation | Met |

## 6. Accepted limitations

1. During a check the setting equals 0 but counts as true. Compare it with a number and do not test its truth.
2. Overlapping checks through both a client and its takeout wrapper are not supported.
3. The correction covers tasks on one event loop. It makes no claim for several threads.
4. Other requests on the same client also see 0 during a check, as before.

Section 11 lists the limitations that apply to the acceptance, including those of the Windows run.

## 7. What was still missing on 23 December 2026

**Status since then:** the Windows verification is complete (section 10), and the foundation report, the correction report and `PROJECT_CONTEXT.md` have been updated with the closure of F-12. The operator authorized the preparation of the publication on 24 December 2026. The publication log in `PROJECT_CONTEXT.md` records its progress. The original list of 23 December 2026 is kept below as a historical record.

- **Windows verification.** The run `24bee34099df` covers the previous hashes only. The REV5 runner expects those hashes and 194 and 1066 tests, so it will stop on the new files. A new revision needs the new hashes and 220 and 1092 tests. The revision and its run each need approval.
- **Existing documents.** The foundation and correction reports and `PROJECT_CONTEXT.md` still describe F-12 as not corrected. Updating them needs approval.
- **Publication.** GitHub `main` still holds the previous service and tests. Nothing was published.

F-4, F-5, F-6 and the `_UNCLOSED` thread observation are unchanged and remain open. This is still the case after the closure of F-12.

## 8. Backups and Git state

Before any change, exact copies of both original files were saved outside the repository, in the project's shared files. Their hashes were verified and equal the "Before" values in section 2. Both files are untracked in the local Git, so only these backups can undo the change.

| Item | Before and after |
|---|---|
| Branch | `phase-7.2` |
| HEAD | `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb` |
| `.git/index` SHA-256 | `2EDC9AFF2F0A64ED951F4E3855181A0BDC315B77D159A3E6AEDEE5945561955E` |

`git status` could not be run on the PC, so this report does not claim a clean working tree.

## 9. Confirmations

These apply to the implementation work of 23 December 2026, before the Windows run.

- Nothing was staged, committed, pushed, published or merged, and no pull request was created.
- No credentials, `.env`, DPAPI data or real session files were opened. The tests use synthetic ones.
- No Telegram connection was made.
- No Windows runner was changed or run.
- No existing report and not `PROJECT_CONTEXT.md` was changed.
- No application integration and no work on C2.2.3-C was done.

## 10. Windows verification with REV6

**Passed on 23 December 2026: 82 checks passed, 0 failed, exit code 0.** This was an offline verification, separate from the Linux tests in section 4.

### Verified files

| File | SHA-256 |
|---|---|
| `src/udemy_common/telegram_auth_service.py` | `9C6B775AE2103D0E850AE47F80E04669DCE9BD3F1A10E89E760B375A310D7294` |
| `tests/test_phase7_3_component2_2_3_b_auth_service.py` | `A54335E40BFE1DFFFCBFD97248AE06AEE72EAED9AC03CCC6A0EB39E4EA846DA0` |

### Run

| Item | Value |
|---|---|
| Runner, stored outside the repository | `C2_2_3_B_CORRECTION_WINDOWS_VERIFICATION_SAFE_RUNNER_REV6.ps1` |
| Runner SHA-256 | `58BCD111D9FA7609BBF20665551780E82E47BCDF8EF3233B461660DE2248AEFF` |
| Run ID | `7c791daf8306` |
| Time | 23 December 2026, 18:53:51 to 19:05:41 IST |
| Result | 82 checks passed, 0 failed, exit code 0 |
| Log, stored outside the repository | `C2_2_3_B_CORRECTION_WINDOWS_VERIFICATION_RUN_20261223_185351_7c791daf8306.log` |
| Log SHA-256 | `C52BAA6A3F27A736C1C81A826E1D4BC3CB1F9785CDB12EFE84699F5A8D2994A8` |
| Environment | Windows 11 build 10.0.26300, Windows PowerShell 5.1.26100.10248, Python 3.12.10 64-bit, pytest 9.2.0, Telethon 1.45.0, not administrator |

### Results

| Check | Result |
|---|---|
| Corrected C2.2.3-B focused tests | 220 of 220 passed |
| Full suite | 1092 of 1092 passed, none skipped |
| C2.2.3-A.1 (A1) | 28 of 28 passed |
| C2.2.3-A.2 (A2) | 41 of 41 passed |
| C2.2.3-A isolation | 5 of 5 passed |
| Security and ZIP | 18 of 18 passed |
| C2.2.1 and C2.2.2 | 23 of 23 passed |
| C1 and C2.1 | 54 of 54 passed |
| Checkpoint and Phase 7.2 | 36 of 36 passed |
| Three smoke checks | Passed |
| Secret scan | Passed: 390 repository files and 121 ZIP entries |
| Monitored opens of real files | `.env` 0, DPAPI 0, Telegram session files 0 |
| 14 implementation files and 5 protected baselines | Hashes unchanged |
| Git before and after | Identical: branch `phase-7.2`, HEAD `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`, 0 staged, 17 unstaged, 38 untracked |

### Linux and Windows evidence

| Environment | Focused | Full suite |
|---|---|---|
| Linux workspace (section 4) | 220 of 220, in each of three runs | 1089 of 1092, 3 Linux-only failures |
| Windows, run `7c791daf8306` | 220 of 220 | 1092 of 1092 |

The three tests that fail on Linux passed on Windows. The run with the unchanged service and the deliberate faults in section 4 were done on Linux only.

## 11. Operator acceptance and closure

**The operator accepted the F-12 correction on 24 December 2026, based on run `7c791daf8306`. F-12 is closed, with these limitations:**

1. **The setting is 0 but counts as true during a health check.** `flood_sleep_threshold` is numerically zero but truthy while a check runs. Callers must compare it numerically and must not test its truthiness.
2. **Overlapping checks through a Telethon client and its `takeout()` wrapper are not supported.**
3. **Concurrency support is limited to tasks on the same event loop.** Multi-thread safety is not claimed.
4. **Real Telegram login, logout and live network behavior were not tested.** REV6 did not monitor network traffic.
5. **The GUI smoke test ran in offline test mode,** because PySide6 was not installed. It did not verify the visible window.
6. **Runner documentation mismatch:** the REV6 synopsis still names only F-1, F-2 and F-3 and omits F-12. This is a traceability mismatch in the runner's description, not a failed verification check. The runner checked the hashes and test counts of the F-12 correction.
7. **The credential and session monitoring covers only Python processes that loaded the audit hook.** `.env` and session files were compared by size and modified time, not by reading their contents.

**What this closure does not cover:**

- Findings **F-4, F-5 and F-6 remain open.**
- The `_UNCLOSED` thread-safety observation **remains open and unverified.** Closing F-12 does not close it.
- C2.2.3-B is **not integrated** into the application, and C2.2.3-C is **not authorized and not started.**
