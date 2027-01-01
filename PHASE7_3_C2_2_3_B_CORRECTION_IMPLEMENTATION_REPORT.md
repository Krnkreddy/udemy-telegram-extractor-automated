# Phase 7.3 C2.2.3-B: Correction Implementation Report

Date: 22 December 2026. Publication authorized by the operator on 22 December 2026.

Updated 22 December 2026: the Windows verification with runner REV5 is recorded in section 15 and the operator's acceptance in section 16. The implementation and correction history below is kept.

Updated 23 December 2026: finding F-12, found by the automated Codex review of pull request 8, is recorded as **open** in section 12, and an inaccurate statement about F-3 in section 3 is corrected. F-12 covers two separate conditions, and only one of them needs overlapping health checks. Documentation only. No code or tests were changed for it. Section 12 also gained a network limitation (item 13) and an unverified observation about threads (item 14), both from the final review of pull request 8.

Updated 24 December 2026: F-12 is **closed**. The correction was verified on Windows with runner REV6 and accepted by the operator, see section 17. Documentation only.

| Question | Answer |
|---|---|
| Are F-1, F-2 and F-3 corrected? | **Yes,** in the two authorized files |
| Linux workspace tests | **194 of 194** focused, **1063 of 1066** full suite. The 3 failures are the known Linux-only ones |
| Windows verification | **PASSED, offline only.** Runner REV5, run `24bee34099df`, 82 of 82 checks. See section 15. The later F-12 correction passed separately with runner REV6, run `7c791daf8306`, 82 of 82 checks. See section 17 |
| Accepted by the operator? | **Yes, as a standalone module with limitations.** Not application integration or production validation. See section 16 |
| Is there an open defect in these corrections? | **No confirmed defect is open in the corrections of F-1, F-2 and F-3.** F-12, a defect in the F-3 correction, was closed on 24 December 2026, see sections 12 and 17. Findings F-4, F-5 and F-6 and the unverified thread observation remain open, see section 12 |

**All test results in sections 5 to 7 come from a separate Linux workspace. They are not Windows evidence.** The Windows evidence for these files is in section 15. The earlier Windows run `aebe205b9a0c` covers the old version of these files, not this one.

## 1. Authorization and scope

You authorized the implementation as described in the authorization brief, using **Option A for deferred cleanup**. The design basis is revision 2 of the design report, SHA-256 `A90F7D61CA7EA52F7ADB0CC6FEC8AAFEF8C02A445ABD77DD7C56170260DEAD02`.

**In scope:** F-1, F-2 and F-3 in one source file and one test file, this report, and a new Windows runner outside the project.

**Not done, as instructed:** C2.2.3-C, integration, findings F-4 to F-6, any other project file, live Telegram, running the runner, Git or GitHub operations, and formal acceptance.

## 2. Preflight

Everything matched, so work could start.

| Check | Result |
|---|---|
| Branch and HEAD | `phase-7.2`, `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb` |
| Index SHA-256 | `2EDC9AFF2F0A64ED951F4E3855181A0BDC315B77D159A3E6AEDEE5945561955E` |
| Status | 0 staged, 17 modified, 34 untracked. Listed in Appendix A |
| Service, original | `28A8281A4EF7AF774E5B2E0039F2B0C2169A55BDD74F2F74A668D584ACF99F22`, as expected |
| Test file, original | `2946FB75D7BB08CD6B06B871D06375F742133F6494FC60E93A85E26E94CCAC6E`, as expected |
| 12 other files checked by the runner | All match |
| 5 protected baselines | All match (section 8) |
| Design report and brief | Unchanged since the authorization |

**How the Git status was obtained.** I cannot run `git status` on your PC. I read the Git index and compared it with a fresh listing of the project's folders. No tracked file is missing. No file in the folders that hold tracked files was newer than the start of the last Windows run, except the three reports I added since. That run listed 17 modified and 31 untracked files, which gives 34 untracked now. The Windows run in section 15 recorded the status directly.

**Backups:** Before any change, exact copies of the original files were saved outside the repository, in the project's shared files. Their hashes were verified against the recorded original values.

## 3. Source changes

`src/udemy_common/telegram_auth_service.py`: 279 lines added, 50 removed.

### F-2: the lock follows the client

- `_OwnedClient` now holds the lock and decides when it is released.
- The disconnect runs in its own task. Cancellation is remembered, not passed on, until the result is known. It is then raised.
- One time limit covers everything (15 seconds by default). There are at most two attempts, one after the other. A second attempt is made only if the first ended with an error and time remains.
- If the client is not known to be closed, the client, its task and the lock are kept in `_UNCLOSED`, even if the service object is gone.
- A late disconnect frees the lock by itself. Otherwise the next service operation tries again first. If that fails, it returns `lock_busy` and creates no second client.
- **Decision 2:** if the client's event loop is closed, its session file is closed first. The lock is freed only if that succeeds.

### F-1: remembered logout

- `_remember_logout()` runs immediately after Telegram's confirmation.
- A later `logout(confirmed=True)` closes the client if needed, checks that the file is still the same one, and removes it. It sends nothing to Telegram and does not look up credentials.
- `LogoutResult.confirmed_by_earlier_call` is new, also in `to_dict()`.
- A session known to be logged out is not opened again. Health checks and `authenticated_client()` report `unauthorized`.
- A replaced session file is recognized and treated as a new session.
- **Decision 3:** if logout is cancelled after the confirmation and the client closes in time, the files are removed before the cancellation is raised.
- **Option A:** if the client closes only later, nothing is deleted in the background. The next `logout(confirmed=True)` call removes the files.

### F-3: rate limits

- `_flood_waits_raised()` lowers Telethon's client-wide setting to 0 during the check and restores it afterwards. Both kinds of client use it.
- Overlapping checks restore the value once, at the end.
- **Corrected on 23 December 2026:** this report used to say that a value the caller changes meanwhile is kept. That is not always true. The change is lost if another check of the same client starts before the running one ends (condition A), or if the new value is exactly 0, even without overlapping checks (condition B). The earlier value is then restored. Both conditions were recorded as finding F-12, see section 12. **Update of 24 December 2026:** F-12 has been corrected and closed, see section 17.
- The description of `probe_client_health()` states that the client should be idle.

## 4. Test changes

`tests/test_phase7_3_component2_2_3_b_auth_service.py`: 149 cases before, **194 now**. No test was removed or skipped.

### 4.1 Updated tests

| Test | Change |
|---|---|
| `test_failed_disconnect_is_reported_and_still_unlocks`, renamed to `test_failed_disconnect_is_reported_and_keeps_the_lock` | Lock is kept. Two attempts after an error, one when hanging |
| `test_failed_disconnect_preserves_every_file` | Lock is kept. All file checks unchanged |

**New fixture:** `no_retained_clients_left` closes retained clients after each test and checks that nothing remains. The fake client gained scripted disconnect results.

### 4.2 The 26 planned tests

| Plan | Test |
|---|---|
| 1 | `test_second_disconnect_attempt_completes_the_logout` |
| 2 | `test_repeated_logout_finishes_without_asking_telegram_again` |
| 3 | `test_repeated_logout_while_the_disconnect_still_hangs` |
| 4 | `test_last_writes_of_the_closing_client_do_not_block_the_cleanup`, `test_logout_is_finished_after_a_late_disconnect` |
| 5 | `test_newer_session_is_never_taken_for_the_logged_out_one` (2 cases) |
| 6 | `test_repeated_logout_waits_for_a_running_scraper` |
| 7, decision 3 | `test_cancelled_after_confirmation_removes_the_files_once_closed` |
| 8, Option A | `test_late_close_after_cancellation_defers_the_removal_to_the_next_call` |
| 9 | `test_cancelled_before_the_answer_remembers_nothing` |
| 10 | `test_logged_out_session_is_not_opened_again`, `test_new_sign_in_before_the_cleanup_is_checked_normally` |
| 11 | `test_repeated_cancellation_waits_for_the_disconnect` |
| 12 | `test_cancellation_neither_extends_nor_shortens_the_time_limit` |
| 13, decision 1 | `test_failed_disconnect_without_cancellation_keeps_the_lock` |
| 14 | `test_late_disconnect_frees_the_lock_by_itself` |
| 15 | `test_lock_survives_the_service_object_and_excludes_another_process` |
| 16 | `test_another_service_object_recovers_the_client` |
| 17 | `test_cancelling_every_task_keeps_the_lock` |
| 18 | `test_session_file_is_closed_before_the_lock_is_free` |
| 19, decision 2 | `test_closed_event_loop_frees_the_lock_after_the_session_is_closed` |
| 20, decision 2 | `test_closed_event_loop_keeps_the_lock_if_the_session_does_not_close` |
| 21 | `test_lease_reports_the_disconnect_after_cancellation` (2 cases) |
| 22 | `test_rate_limit_is_reported_by_telethons_own_request_code` |
| 23 | `test_the_callers_setting_is_restored` (5 cases) |
| 24 | `test_overlapping_checks_restore_the_setting_once`, `test_a_setting_changed_by_the_caller_meanwhile_is_kept` |
| 25 | `test_telethon_still_ignores_the_per_request_threshold` |
| 26, decision 4 | `test_result_field_is_reported_and_secret_free` |

### 4.3 Nine additional tests

These cover gaps I found while implementing and during the mutation checks:

- `test_repeated_logout_still_needs_confirmation`
- `test_unconfirmed_logout_never_leads_to_a_removal` (2 cases)
- `test_attempts_share_one_time_limit_and_never_overlap`
- `test_operation_is_refused_while_an_old_client_cannot_be_closed`
- `test_late_disconnect_of_a_refused_recovery_frees_the_lock`
- `test_cancelled_recovery_keeps_or_frees_the_lock_correctly`
- `test_client_of_another_running_loop_is_left_alone`
- `test_other_lock_files_are_not_affected`
- `test_logout_is_finished_in_a_new_event_loop` (real Telethon client object and session file)

## 5. Focused test results (Linux workspace)

| Run | Result |
|---|---|
| Corrected code, warnings treated as errors | **194 passed** |
| Eight more runs, four at a time, to look for unstable tests | 194 passed each time |
| An earlier version of the new tests against the **original** service | 45 of 191 failed, including all 5 updated cases |

The last row shows that the new tests detect the old behaviour. Some new tests also pass on the old code, because they protect behaviour that was already correct.

During development, one new test failed because of a mistake in the test itself: it expected a disconnect to finish after the time limit. I corrected the test. The service was not changed for it.

## 6. Full suite (Linux workspace)

The suite was run once, in four independent parts at the same time, each in its own copy.

| Part | Passed | Failed |
|---|---|---|
| Link Manager tests, 3 parts | 227, 181 and 143 | 0 |
| All other tests | 512 | 3 |
| **Total** | **1063 of 1066** | **3** |

The total matches: 1021 earlier tests plus 45 new cases.

**The 3 failures are the known Linux-only ones.** I ran the two affected files again with the original service and test file, and the same three fail there:

| Test | Reason on Linux |
|---|---|
| `test_frozen_scraper_runner_executes_without_main_py_on_disk` | Needs a Windows `.cmd` program |
| `test_runtime_env_and_data_dir_inheritance_from_unrelated_cwd` | Needs a Windows `.cmd` program |
| `test_windows_backend_frees_memory_on_exception_and_handles_failures` | Needs a Windows-only Python function |

They passed on Windows in run `aebe205b9a0c` and again in the REV5 run (section 15). There are no additional failures.

## 7. Mutation checks

I put 48 deliberate faults into the corrected service, one at a time, and ran the focused tests on each.

| Step | Detected |
|---|---|
| First round | 44 of 48 |
| The other 4, after improving the tests | 4 of 4 |
| **Final** | **48 of 48** |

One of the 48 was detected because the tests stopped finishing. An unmodified copy passed as a control.

**Two of the four missed faults mattered:** they would have allowed files to be removed after a logout that Telegram had *not* confirmed. The code was already correct, but no test protected it. `test_unconfirmed_logout_never_leads_to_a_removal` now does. The first 44 faults were not repeated after the tests were extended, because the service did not change and no check was removed.

| Area | Faults |
|---|---|
| F-2, including decision 1 | 23 |
| Decision 2 | 3 |
| F-1, including decision 4 | 13 |
| Decision 3 and Option A | 4 |
| F-3 | 5 |

## 8. Security and preservation

| Check | Result |
|---|---|
| Secret scan of both files | 0 findings |
| Telegram contact | None. Tests use fake clients, or real Telethon objects whose network layer is replaced. A fixture makes any real connection attempt fail |
| `.env`, credential storage, session files on your PC | Not opened. The folder listing showed only their names, sizes and dates |
| 12 other files checked by the runner | Match at preflight. Not written |
| Git index, HEAD, branch | Unchanged |

**Protected baselines, checked at preflight and again directly before writing:**

| File | SHA-256 |
|---|---|
| `data/urls/udemy_links.txt` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` |
| `data/urls/latest_run_links.txt` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` |
| `data/checkpoints/seen_messages.json` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` |
| `data/state/opened_links.sqlite3` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` |
| `dist/udemy_coupon_scraper_hardened.zip` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` |

**Write-back:** both originals still had their expected hashes and dates immediately before writing. Both writes succeeded, and the hashes on the PC match the workspace. No rollback was needed.

## 9. First Windows runner (superseded, never run)

**This is not the runner used for the successful Windows verification.** That was REV5, described in section 15. The details below are kept as history.

| Item | Value |
|---|---|
| File | `C2_2_3_B_CORRECTION_WINDOWS_VERIFICATION_SAFE_RUNNER.ps1`, delivered as an attachment |
| SHA-256 | `AE5FE0DC34A7EE1BA7416F16F20BF1FAED3F70B032922543A81BC27C3D7D7F0F` |
| Based on | The runner used for `aebe205b9a0c`, `6707FEF1...F27BCF` |

**Only these things changed:** two file hashes, two test counts (149 to 194, and 1021 to 1066), the name of the log file, and titles and comments. All safety checks are the same. It was never run, not even partly.

## 10. Original plan for the first runner (historical, do not follow)

**Windows verification is complete. It was done with REV5, see section 15.** The steps below are the original plan for the first runner. They are kept as history only, and that runner must not be used.

1. Save the runner **outside** the project folder, for example in `D:\C2_2_3_B_Correction`.
2. Do not edit the project or run the scraper meanwhile.
3. Open a normal PowerShell window, not as administrator, and check the file:

   ```powershell
   Get-FileHash "D:\C2_2_3_B_Correction\C2_2_3_B_CORRECTION_WINDOWS_VERIFICATION_SAFE_RUNNER.ps1"
   ```

4. If the hash matches section 9, run it:

   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -File "D:\C2_2_3_B_Correction\C2_2_3_B_CORRECTION_WINDOWS_VERIFICATION_SAFE_RUNNER.ps1"
   ```

5. The last run took about 13 minutes. Send me the new log from the same folder.

**Original status, now superseded:** at that time this report said "The correction is not Windows-verified until that run passes." REV5 has since completed the Windows verification (section 15).

The original plan also noted: Windows is where the kept lock, deletion after a late disconnect, and file numbers on your drive are tested for real.

## 11. Deviations from the design

The approved diff was used as written, with two small changes in `_OwnedClient`:

| Change | Why |
|---|---|
| The second attempt is skipped if the time limit has already passed | The design says "time remains", but the diff did not check it |
| `is_connected()` is now checked inside the disconnect task | If that call ever raised an error, it would have escaped and hidden the real result. It now counts as a failed attempt |

The confirmed decisions and Option A were followed without change. The nine additional tests go beyond the plan. They are in the permitted file.

## 12. Remaining limitations

1. **Nothing in the application calls this service yet.**
2. **No real Telegram connection has been tested.**
3. **A restart, or a different service object, loses the remembered logout.** The dead session file is then kept. Removing it needs the separate reset planned for finding F-4.
4. **Cancelling can take up to 15 seconds,** and so can recovering an old client before a new operation.
5. **A client that can never be closed blocks the scraper** until the application exits. The Link Manager would then say that another scraper is running, which is misleading.
6. **If a disconnect fails with an error, the lock is freed only by the next service call** or by closing the application.
7. **If an application stops its event loop by force,** the operation cannot finish its own cleanup.
8. **A cancellation in the same instant as Telegram's confirmation** can lose the confirmation. Files are then kept.
9. **The client passed to `check_health(client=...)` should be idle.** A scan running at the same time could end early on a rate limit.
10. **The correction relies on how Telethon 1.45.0 behaves.** Keep it pinned. Two tests would reveal a change.
11. Findings F-4, F-5 and F-6 are still open. F-12 was also open until 24 December 2026 and is now closed. It is described below and in section 17.
12. The same assistant wrote the design, code, tests and this report. No second person has reviewed them.
13. **If a client's event loop is already closed, its network connection may stay open briefly,** even after the lock is free. See "Lock release and the network connection" below.
14. **Use from several threads at the same time is not specified.** See the unverified observation below.

### Lock release and the network connection

| Situation | What the service does | When the lock is freed |
|---|---|---|
| The disconnect succeeds, in time or late | Telethon closes the connection and the session file | After the disconnect has completed |
| The disconnect fails or hangs, and the event loop is still open | Keeps the client and the lock | Only after a later disconnect succeeds |
| The client's event loop is already closed | The next service operation closes the session file. It cannot run a normal disconnect | Only if the session file closes without an error. Otherwise the lock stays held |

In the last case the service does not close the network connection, and it cannot guarantee when the connection closes. It may stay open briefly until Python or the operating system frees it. Without its event loop, the client can no longer send, receive or reconnect. The lock protects the session file, so its release depends on the session file and not on the network connection.

This was already named as a remaining risk in the approved design. It does not change Option A: session files are still never deleted in the background.

### Unverified observation: use from several threads

**This is not a confirmed defect.** It was inferred by reading the code during the final review of pull request 8. It was not reproduced in the service, and it has no finding ID or severity.

- **What the code shows:** `_UNCLOSED` holds the clients that could not be closed. It is a Python `set`, not a list. All service objects in the process share it, and it has no thread protection. `_acquire_lock()` iterates over it, while `release_or_retain()` adds entries and `_finish_late()` removes them.
- **Possible effect 1, an unexpected error:** Python raises `RuntimeError: Set changed size during iteration` if a set grows or shrinks while it is being iterated. A list does not do this. `_acquire_lock()` calls a Python function for each entry, so another thread can run in between. The error would not be handled there, and `check_health()` and `logout()` handle only the service's own error type, so it would reach the caller.
- **Possible effect 2, an outdated answer:** a thread can still see a client that another thread has just finished closing. If that client belongs to another running event loop, the operation reports `lock_busy` although the lock was just freed. Trying again should then work.
- **Evidence:** the rule about sets was confirmed with plain Python objects, outside the project. Neither effect was reproduced with the service, and how likely they are is unknown.
- **When it could matter:** only if several threads use the service at the same time, each with its own event loop, and a client could not be closed normally. Use from one thread is not affected.
- **Is such use supported?** It is currently unspecified. The service neither promises nor forbids it, and no test covers it. The audit says only that a GUI must call the service from a worker thread. A client that belongs to another running event loop is left alone, but the test for that uses a single thread.

Before application integration, the calling rules should either limit the service to one thread or the shared set should be protected and tested. No code or tests have been changed for this, and that work is not authorized.

### Finding F-12 (CLOSED on 24 December 2026): a health check can lose the caller's rate-limit setting

| Item | Value |
|---|---|
| Status | **CLOSED on 24 December 2026:** verified correction, accepted by the operator, with limitations. See section 17 |
| Earlier status, 23 December 2026 | OPEN. Not corrected and not reverified |
| Found by | Condition A: automated Codex review of pull request 8, on 22 December 2026, [review comment](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/pull/8#discussion_r5021256166). Condition B: found on 23 December 2026 while checking condition A |
| Location | `_flood_waits_raised()` in `src/udemy_common/telegram_auth_service.py` |
| Why F-12 | The audit report of C2.2.3-B already uses F-1 to F-11 |

Severity: P2, as rated by Codex for the original finding (Condition A). Condition B was subsequently confirmed as a related manifestation of the same defect; it was not separately rated by Codex.

**The rest of this section is the original record of 23 December 2026, from before the correction.** The service it describes is the version in section 14, not the current one.

**The defect.** During a health check, the service sets the client's rate-limit wait setting (`flood_sleep_threshold`) to 0. When the last running check ends and the setting is 0, the service assumes that the caller did not change it and restores the value it saved first. In two separate conditions that assumption is wrong and the caller's change is lost. **Overlapping health checks are needed for condition A only.**

**Condition A: overlapping health checks.** This is a race condition between two health checks on the same client:

1. The first check saves the caller's setting, for example 60, and sets it to 0.
2. The caller changes the setting, for example to 7, while the first check is running.
3. A second check starts before the first one ends. It sets the value to 0 again but does not save the 7.
4. When the last check ends, it finds 0 and restores the 60.

**Condition B: a change to exactly 0, without overlap.** A single health check is enough:

1. The check saves the caller's setting, for example 60, and sets it to 0.
2. The caller sets it to exactly 0 while the check is running.
3. When the check ends, it cannot tell the caller's 0 from its own and restores the 60.

**How it was confirmed.** Both conditions follow from the code. They were also reproduced by running only this function on its own, outside the test suite, without Telethon or a network connection. This is not Windows evidence.

**Effect.** The caller's change is lost without a message, and the client continues with the earlier setting. No session, login or local file is affected. The service currently has no application callers.

**Why the tests did not find it.** `test_overlapping_checks_restore_the_setting_once` and `test_a_setting_changed_by_the_caller_meanwhile_is_kept` cover overlapping checks and a changed setting separately, not together. The second test changes the setting to 7, so a change to exactly 0 is not covered either. The REV5 results in section 15 remain valid for what the tests cover, but they do not cover these two conditions.

**Required before application integration:**

- a correction of `_flood_waits_raised()` for both conditions
- regression tests for both conditions
- a new Windows verification, because the correction changes the verified file hashes

No code or tests have been changed for this finding. This work is not authorized yet.

**End of the original record.** All three requirements above have been met since, see section 17.

## 13. Final Git state

| Item | Value |
|---|---|
| Branch | `phase-7.2` |
| HEAD | `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb` |
| Index SHA-256 | `2EDC9AFF2F0A64ED951F4E3855181A0BDC315B77D159A3E6AEDEE5945561955E`, unchanged |
| Status | 0 staged, 17 modified, 35 untracked. The only new entry is this report |

Both corrected files were already untracked, so they do not appear as "modified". **Git cannot restore their old versions.** Use the backups from section 2.

## 14. Files changed or created

**Later versions:** the F-12 correction changed the service and the test file again. The current hashes are in section 17.

| File | Action | SHA-256 |
|---|---|---|
| `src/udemy_common/telegram_auth_service.py` | Changed | `122849638F38FA578AC07BA86BCF1CC22D8003AF7EEABD02A62702666723A6B9` |
| `tests/test_phase7_3_component2_2_3_b_auth_service.py` | Changed | `A219973500D64AF0471D1C9847F70D3C31400CDBDC4462015D36B5C0D3E50139` |
| `PHASE7_3_C2_2_3_B_CORRECTION_IMPLEMENTATION_REPORT.md` | Created | In the delivery message, also for later updates |
| `C2_2_3_B_CORRECTION_WINDOWS_VERIFICATION_SAFE_RUNNER.ps1` (first runner, superseded, never run) | Created, outside the project | `AE5FE0DC34A7EE1BA7416F16F20BF1FAED3F70B032922543A81BC27C3D7D7F0F` |

## 15. Windows verification with REV5

**Later version:** this section covers the files before the F-12 correction. The verification of the current files is in section 17.

**Passed on 22 December 2026: 82 of 82 checks, exit code 0.** This was an offline verification. It is not a test against real Telegram. The operator's acceptance is recorded separately in section 16.

### Verified files

REV5 checked these hashes before and after the tests. They are the corrected versions from section 14:

| File | SHA-256 |
|---|---|
| `src/udemy_common/telegram_auth_service.py` | `122849638F38FA578AC07BA86BCF1CC22D8003AF7EEABD02A62702666723A6B9` |
| `tests/test_phase7_3_component2_2_3_b_auth_service.py` | `A219973500D64AF0471D1C9847F70D3C31400CDBDC4462015D36B5C0D3E50139` |

### Run

| Item | Value |
|---|---|
| Runner | `C2_2_3_B_CORRECTION_WINDOWS_VERIFICATION_SAFE_RUNNER_REV5.ps1` |
| Runner SHA-256 | `9B64226576870EED47674FEC5131B25627F257C820B332CCB55264A9610C3238` |
| Run ID | `24bee34099df` |
| Windows PowerShell | 5.1.26100.10248 |
| Log SHA-256 | `79B8E75B357C44D2FB2D06E166564DCB9B979E3B122B8151F0CB557C97E2F9D4` |

### Results

| Check | Result |
|---|---|
| Runner checks | 82 of 82 passed |
| Focused C2.2.3-B tests | 194 of 194 passed |
| Full suite | 1066 of 1066 passed, including the 3 tests that fail on Linux |
| All other focused groups (A1, A2, B to F) | Passed with the expected counts |
| Three smoke tests and the secret scan | Passed |
| Monitored opens of the real `.env`, `credentials.dpapi` and session files | 0 |
| 5 protected baselines and 14 implementation files | Unchanged |
| Git branch, HEAD, status, refs and index | Unchanged |

### Runner versions

Only REV5 was run on Windows for the corrected files. The other versions must not be used.

| Version | SHA-256 | Change | Run on Windows |
|---|---|---|---|
| First runner (section 9) | `AE5FE0DC34A7EE1BA7416F16F20BF1FAED3F70B032922543A81BC27C3D7D7F0F` | New hashes and test counts | Never |
| Second version, same file name | `ED75988E7250FED8A8206F92D52670CC949BE31073527AB3A1AE1EB4040A27F0` | Session file opens detected in all folders | Never |
| REV3 | `BDE56E91C9BD4B2079985375B64826C5E8AB41C04B7765231C449C5C0AD4C123` | Session file snapshot covers all folders | Never |
| REV4 | `6C62CF4B92053317071C7F35764A647A1CA49ED7CD028924DF897D0F29628596` | No dependency on `LinkType` | Never |
| **REV5** | `9B64226576870EED47674FEC5131B25627F257C820B332CCB55264A9610C3238` | Any skipped linked folder fails the check | **Once, passed** |

The runner in the `aebe205b9a0c` run was an older one for the original files, `6707FEF1...F27BCF`.

### Limitations of this verification

1. **No real Telegram connection, login or logout was tested.** The tests replace Telegram's side.
2. **The monitor covered Python processes only.**
3. **`.env` and session files were compared by size and modified time,** not by content hashes.
4. **The GUI smoke test was offline.** It does not show that the full window works.
5. **Findings F-4, F-5 and F-6 are still open:** no local reset for a revoked session (F-4), only the link is removed if a session file is a link (F-5), and the reason for a credential failure is lost (F-6). Finding F-12 was found after this run. It was closed on 24 December 2026, see sections 12 and 17.
6. The remaining limitations in section 12 still apply. No part of the application calls the service yet.

## 16. Operator acceptance

**Accepted by the operator on 22 December 2026 as a standalone module, with limitations.**

- The basis is the Windows run `24bee34099df` with runner REV5, which was an offline verification.
- This is **not** application integration. No part of the application calls the service yet.
- This is **not** production validation. No real Telegram connection, login or logout has been tested.
- Findings F-4, F-5 and F-6 remain open, and all limitations in this report still apply.
- Finding F-12 was found after this acceptance. It is open and must be corrected and tested before application integration.

**Update of 24 December 2026:** the last point is history. F-12 has been corrected, verified on Windows and closed, see section 17. The other points still apply.

## 17. Closure of F-12: Windows verification with REV6 and acceptance

**F-12 is closed. The operator accepted the correction on 24 December 2026, based on the Windows run `7c791daf8306`.** The full record of the correction and its tests is in `PHASE7_3_C2_2_3_B_F12_CORRECTION_IMPLEMENTATION_REPORT.md`.

### What was corrected

`_flood_waits_raised()` now keeps a caller's change in both conditions:

- **Condition A:** the caller's value is saved again when another overlapping check starts.
- **Condition B:** the service uses its own marker instead of a plain 0, so it can tell the caller's explicit 0 from its own.

26 test cases were added, which gives 220 in the focused file.

### Current files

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
| Runner checks | 82 of 82 passed, exit code 0 |
| Focused C2.2.3-B tests | 220 of 220 passed |
| Full suite | 1092 of 1092 passed, none skipped |
| Other focused groups, three smoke checks and the secret scan | Passed |
| Monitored opens of the real `.env`, DPAPI and session files | 0 |
| 14 implementation files, 5 protected baselines and Git state | Unchanged |

Linux implementation testing came first and is separate: 220 of 220 focused tests, and 1089 of 1092 in the full suite with the same 3 Linux-only failures as in section 6. It is not Windows evidence.

REV6 is REV5 with four changed values: two file hashes and two test counts.

### Limitations of the F-12 closure

1. **The setting is 0 but counts as true during a health check.** `flood_sleep_threshold` is numerically zero but truthy while a check runs. Callers must compare it numerically and must not test its truthiness.
2. **Overlapping checks through a Telethon client and its `takeout()` wrapper are not supported.**
3. **Concurrency support is limited to tasks on the same event loop.** Multi-thread safety is not claimed.
4. **Real Telegram login, logout and live network behavior were not tested.** REV6 did not monitor network traffic.
5. **The GUI smoke test ran in offline test mode,** because PySide6 was not installed. It did not verify the visible window.
6. **Runner documentation mismatch:** the REV6 synopsis still names only F-1, F-2 and F-3 and omits F-12. This is a traceability mismatch in the runner's description, not a failed verification check. The runner checked the hashes and test counts of the F-12 correction.
7. **The credential and session monitoring covers only Python processes that loaded the audit hook.** `.env` and session files were compared by size and modified time, not by reading their contents.

### Still open

- Findings **F-4, F-5 and F-6 remain open.**
- The `_UNCLOSED` thread-safety observation **remains open and unverified.** Closing F-12 does not close it.
- C2.2.3-B is **not integrated** into the application, and C2.2.3-C is **not authorized and not started.**
- This closure is not production validation.

## Appendix A. Git status at preflight

**Modified (17):**

```text
.gitignore
config/settings.py
open_link_manager.py
scripts/maintenance/build_distributable_zip.py
scripts/maintenance/scan_secrets.py
src/udemy_common/env_config.py
src/udemy_common/paths.py
src/udemy_link_manager/config.py
src/udemy_link_manager/services/scraper_runner.py
src/udemy_scraper/cli.py
src/udemy_scraper/config.py
src/udemy_scraper/file_lock.py
src/udemy_scraper/scanner.py
src/udemy_scraper/telegram_client.py
tests/conftest.py
tests/test_incremental.py
tests/test_security.py
```

**Untracked (34):**

```text
CLAUDE_CODE_PROJECT_TAKEOVER_AND_REVERSE_ENGINEERING_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT1_IMPLEMENTATION_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT1_INDEPENDENT_REVIEW_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT2_1_FINAL_ACCEPTANCE_AUDIT_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT2_1_FORENSIC_AUDIT_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT2_1_TEST_SAFETY_AUDIT_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT2_1_VERIFICATION_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT2_2_1_IMPLEMENTATION_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT2_2_1_INDEPENDENT_REVIEW_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT2_2_2_IMPLEMENTATION_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT2_2_2_INDEPENDENT_REVIEW_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT2_2_3_A_IMPLEMENTATION_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT2_2_3_A_INDEPENDENT_REVIEW_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT2_2_3_READINESS_AUDIT_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT2_2_READINESS_AUDIT_REPORT.md
LINK_MANAGER_PHASE7_3_COMPONENT2_READINESS_AUDIT_REPORT.md
PHASE7_3_C2_2_3_A2_DPAPI_AND_TEST_ENVIRONMENT_ISOLATION_IMPLEMENTATION_REPORT.md
PHASE7_3_C2_2_3_A_FINAL_WINDOWS_VALIDATION_AND_ACCEPTANCE_REPORT.md
PHASE7_3_C2_2_3_B_AUTHENTICATION_SERVICE_FOUNDATION_IMPLEMENTATION_REPORT.md
PHASE7_3_C2_2_3_B_CORRECTION_IMPLEMENTATION_AUTHORIZATION_BRIEF.md
PHASE7_3_C2_2_3_B_INDEPENDENT_WINDOWS_VERIFICATION_AND_ACCEPTANCE_AUDIT_REPORT.md
PHASE7_3_C2_2_3_B_PRIORITY_DEFECT_CORRECTION_DESIGN_REPORT.md
PHASE7_3_TAKEOVER_RECONCILIATION_AND_SECURITY_REVIEW_REPORT.md
src/udemy_common/credential_store.py
src/udemy_common/entry_dispatch.py
src/udemy_common/telegram_auth_service.py
tests/test_phase7_3_component1_frozen_dispatch.py
tests/test_phase7_3_component2_1_auth_guard.py
tests/test_phase7_3_component2_2_3_a1_credential_isolation.py
tests/test_phase7_3_component2_2_3_a2_credential_store_isolation.py
tests/test_phase7_3_component2_2_3_a_test_isolation.py
tests/test_phase7_3_component2_2_3_b_auth_service.py
tests/test_phase7_3_component2_2_configuration_precedence.py
tests/test_phase7_3_component2_2_dpapi_and_auth_service.py
```
