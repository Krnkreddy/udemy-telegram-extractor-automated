# Phase 7.3 C2.2.3-B: Authentication Service Foundation, Implementation Report

Date: 2026-12-22. Project: `D:\Udemy-Coupon-Scraper-from-CourseFolder-Telegram`

Updated 2026-12-22: Windows verification recorded in section 12 and operator acceptance in section 13. Sections 1 to 11 describe the original version of the service and are otherwise kept as written.

Updated 2026-12-23: open finding F-12 recorded in section 12. Documentation only.

Updated 2026-12-24: F-12 is **closed**. The correction was verified on Windows and accepted by the operator, see section 14. Documentation only.

| Status | |
|---|---|
| Implemented | B1 to B4 and safe logout, in one new module. No existing file was edited. |
| Locally tested | Linux workspace copy: 149 of 149 new tests pass; full suite 1018 of 1021. The 3 failures are Linux-only and predate this change. |
| Not tested | Real Telegram, a real session file, real credentials |
| Windows verification | **PASSED, offline only.** The version with the F-1 to F-3 corrections passed 82 of 82 checks in run `24bee34099df`, see section 12. The current version, with the F-12 correction, passed 82 of 82 checks in run `7c791daf8306`, see section 14. |
| Acceptance | **Accepted by the operator as a standalone module with limitations.** Not application integration or production validation. See section 13. The F-12 correction was accepted on 2026-12-24, see section 14. |

## 1. Preflight

| Check | Result |
|---|---|
| Branch and HEAD | `phase-7.2`, `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`, as expected |
| Git index | SHA-256 `2EDC9AFF...1955E`, the same as in the A.2 Windows log |
| Working tree | 17 modified, 28 untracked, nothing staged, from your A.2 Windows log (run `fd47988184c5`). I cannot run Git on your PC. Before I edited anything, file sizes and modified times had not changed since A.2. |
| Five protected baselines | All match (section 7) |
| A.2 F-1 fix | Present in the actual `tests/conftest.py`: SHA-256 `D4380DFC...9A1C7`. It isolates `UDEMY_DATA_DIR` when conftest is imported and installs the audit hook. |
| A.1 audit findings | F-1, F-2 and F-3 are fixed by A.2. The new tests follow its rules, and the guard recorded no violation. |

## 2. Existing contracts found

- **Design basis:** `LINK_MANAGER_PHASE7_3_COMPONENT2_2_3_READINESS_AUDIT_REPORT.md` already proposed the module name, session states and lock approach. I followed it except where section 5 says otherwise.
- **Lock (`udemy_scraper/file_lock.py`):** `.extractor.lock` in the data root. It is opened without truncation, byte 0 is locked (`msvcrt.locking` on Windows, `flock` elsewhere), the PID is written only after locking, and the file is removed on release. The handle is one module global. The Link Manager checks the same byte with `check_external_scraper_lock()`.
- **Client (C2.1):** `cli.main()` validates credentials, takes the lock, connects once, and hands the client to `scanner.py`. The scanner never disconnects a client it was given.
- **Credentials (C2.2.2):** `resolve_telegram_credentials()` decides the order: original OS environment, DPAPI store, `.env`.
- **Sessions:** `sessions/udemy_session.session` in the data root. Telethon 1.45.0, schema version 8.

## 3. Files

| File | Change | SHA-256 |
|---|---|---|
| `src/udemy_common/telegram_auth_service.py` | New | `28A8281A4EF7AF774E5B2E0039F2B0C2169A55BDD74F2F74A668D584ACF99F22` |
| `tests/test_phase7_3_component2_2_3_b_auth_service.py` | New | `2946FB75D7BB08CD6B06B871D06375F742133F6494FC60E93A85E26E94CCAC6E` |
| This report | New | |

The Windows runner is outside the project, in the thread's files. Nothing in the application calls the new module yet.

## 4. Implementation

### B1. Read-only inspection: `inspect_session(stem)`

It returns a `SessionInspection` and never raises for a bad file.

| State | Meaning |
|---|---|
| `missing` | No file. Neither the file nor its folder is created. |
| `inaccessible` | Busy, no permission, WAL mode, or an interrupted write that would need a repair |
| `corrupt` | Not SQLite, damaged, or the wrong tables, columns or values |
| `incompatible` | Schema version outside 1 to 8 |
| `uninitialized` | Valid, but no authorization key |
| `local_valid` | A key is present. This does not say that Telegram still accepts it. |

Other fields: `reason` (a fixed identifier), `schema_version`, `needs_schema_upgrade`, `upgrade_supported`, `auth_key_present`, `sidecars_present`.

- The database is opened with `mode=ro` and `PRAGMA query_only = ON`. Inspection stops if `query_only` did not take effect.
- Paths are percent-encoded, so `#` or `?` in a folder name cannot remove `mode=ro`.
- Tables and column order are checked for each version from 1 to 8.
- Only `length(auth_key)` leaves SQLite. A valid key is 256 bytes.

### B2. Session lock: `SessionOperationLock`

It uses the same file, byte and order as `file_lock.py`, so each excludes the other and the Link Manager sees it. I did not call `file_lock.acquire_lock()`, because its single global handle belongs to the scraper and `udemy_common` does not import `udemy_scraper`.

Lifecycle of one operation:

1. Resolve credentials.
2. Take the lock (2 seconds by default, then `lock_busy`).
3. Inspect the session.
4. Create and connect the client, and do the work.
5. Disconnect.
6. Release the lock, also after errors and cancellation.

The credential-store lock and the session lock are never held together, so they cannot deadlock. A second operation in the same process gets `lock_busy`.

### B3. Client lifecycle: `authenticated_client()`

`async with service.authenticated_client() as lease:` gives one connected client that Telegram has confirmed as authorized. The service owns it and always disconnects it. `lease.client` can be passed to the scanner under the C2.1 rule. If the session is missing or unusable, no client is created. The service never prompts or signs in.

Failures raise `TelegramAuthServiceError`, which carries a `HealthReport`. Credentials come from `resolve_telegram_credentials()`, so the order is unchanged. A broken DPAPI store does not fall back to `.env`.

### B4. Health check: `check_health(client=None)`

It sends one read-only `updates.getState` request. With a client passed in, it uses that client and leaves connecting, locking and disconnecting to the caller. Without one, it opens and closes its own.

It distinguishes: `authorized`, `unauthorized`, `revoked_or_expired`, `invalid_credentials`, `credentials_unavailable`, `connection_failed`, `timeout`, `rate_limited` (with seconds), `rpc_error`, and the session and lock states. `to_dict()` returns plain data for the UI or CLI.

### Safe logout: `logout(confirmed=True)`

| Situation | Result | Local files |
|---|---|---|
| `confirmed` is not exactly `True` | `not_confirmed` | Kept |
| Telegram refuses, or the connection fails or times out | `failed` | Kept |
| Logged out, but the disconnect fails | `logged_out_disconnect_failed` | Kept |
| Logged out and disconnected | `logged_out` | Session file and sidecars removed |
| As above, but a file is in use | `logged_out_cleanup_incomplete` | The rest is removed by calling again |
| No session | `no_local_session` | None exist |

`server_logged_out` is `None` when the request may have arrived but no answer came back. A retry of an incomplete removal does not delete a newer session created in the meantime.

## 5. Findings and deviations from the readiness audit

1. **`mode=ro` is not enough for WAL databases.** SQLite created `-wal` and `-shm` files even with `mode=ro` (reproduced). The audit assumed this was safe. Such a database is now reported as `inaccessible` and not opened. Telethon does not use WAL.
2. **Telethon 1.45.0 cannot upgrade a version 1 session.** It drops a table that version 1 does not have, and fails (reproduced). Version 1 is recognised and reported with `upgrade_supported = False`, and no client is opened on it.
3. **Logout sends the request directly instead of calling `client.log_out()`.** That method deletes the session file itself and hides whether the server or the disconnect failed, which conflicts with your logout rules.
4. **Telethon 1.45.0 ignores a per-request rate-limit setting.** The service sets it on its own client and restores it before handing the client over.
5. **One connection attempt per operation,** because Telethon already retries internally. The audit proposed an extra retry loop.
6. **Existing behaviour, not changed:** `telegram_client.connect()` uses `is_user_authorized()`, which turns every Telegram error into "not authorized". A rate limit can therefore appear as exit code 11.
7. **Existing behaviour, not changed:** outside Windows, `file_lock.py` can briefly lock a file that was just deleted. Windows is not affected.

## 6. Tests

All in the Linux workspace, on Python 3.12.3, pytest 9.2.0 and Telethon 1.45.0. **None of this is Windows evidence.**

| Run | Result |
|---|---|
| New tests | 149 passed |
| Full suite before | 869 of 872 |
| Full suite after | 1018 of 1021, 0 skipped, same 3 failures |
| Secret scan, including this report | Pass |
| Coverage of the new module | 95% (statements and branches). Uncovered lines are mainly defensive error paths. |

- **The 3 failures:** two frozen-dispatch tests and one Windows DPAPI backend test. All passed in your A.2 Windows run.
- **First full run:** 3 security tests also failed, because the scanner took a synthetic test value for a credential. I renamed the value and re-ran the affected part of the suite.
- **Do the tests detect faults?** I broke the module in 24 ways, one at a time, such as selecting the key, skipping the lock, or deleting files after a failed logout. The tests failed every time.
- **Covered:** every item in section 6 of your request, including a scraper lock held by a separate process, the CLI being refused while the service holds the session, and Telethon's real client with its network layer replaced.
- **Existing tests:** none were changed, skipped or removed.

**Not run:** real Telegram, real sessions and real credentials, because you prohibited them; Windows, because it was deferred at that time (completed since, see section 12). Off Windows, the Windows lock branch ran only against an emulated `msvcrt`.

## 7. Protected data

SHA-256, read from your PC before and after the change:

| File | Before | After |
|---|---|---|
| `data/urls/udemy_links.txt` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | Same |
| `data/urls/latest_run_links.txt` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | Same |
| `data/checkpoints/seen_messages.json` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | Same |
| `data/state/opened_links.sqlite3` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | Same |
| `dist/udemy_coupon_scraper_hardened.zip` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | Same |

- I did not open, copy or read your `.env`, `credentials.dpapi` or any session file.
- No Telegram connection, login, logout or revocation took place.
- No commit, push, staging or publication took place. HEAD, the branch and the index are unchanged. The three new files should appear as untracked.

## 8. Security and privacy

- Results, exceptions and log lines contain only fixed text, status names, exception class names, numbers and session file names.
- Original exceptions are not attached to the service's own errors, because their text can contain database values.
- Tests check that a synthetic key, server address, API ID and API hash never appear in results, errors or logs.
- With a counting hook and synthetic credential and session files in a project copy, the new tests opened none of them.

## 9. Risks and limitations

1. **Opening a client writes to the session file.** Telethon upgrades older schemas and saves its own state. After a failed logout the session is therefore kept and never deleted, but it may not be byte-identical. Only inspection is strictly read-only.
2. **If a disconnect fails, the lock is still released,** because otherwise the scraper would stay blocked. The result reports the failed disconnect.
3. **An unfinished file removal is remembered only while the application runs.** After a restart, a leftover session is treated as a normal session that Telegram rejects, and it is kept.
4. **Windows can report a permission problem on the lock file as `lock_busy`,** because it looks the same as a file being deleted.
5. **`unauthorized` can also mean revoked.** Telegram gives the same answer for both in some cases.
6. **Code that already holds the scraper lock must pass its own client** to `check_health(client=...)`.
7. **Outside Windows only:** do not inspect a session that the same process has open, because that can drop SQLite's file locks.

## 10. Windows verification plan (original version)

**Superseded by section 12.** This is the original plan, kept for the record. Runner REV5 subsequently completed the Windows verification, so nothing in this section remains to be done. Its file hashes and test counts apply to the original version only.

A runner is prepared for review: `C2_2_3_B_WINDOWS_VERIFICATION_SAFE_RUNNER.ps1`, SHA-256 `6707FEF18AD93471A01B5695017424CB5FFF24DCA17A234EEC202C76F4F27BCF`. It is the A.2 runner with new file hashes, groups and counts. I exercised it only against a fake project (pass, test failure, credential access, baseline drift, wrong baseline). That is not a Windows result.

1. Check branch, HEAD, nothing staged, baselines, and the hashes of 14 files. Stop on any mismatch.
2. Run the new tests: 149 expected, 0 skipped.
3. Run the A.2 groups again, then the full suite: 1021 expected.
4. Run the smoke checks and the secret scan.
5. Confirm 0 opens of the real `.env`, `credentials.dpapi` and session files.
6. Confirm that Git, baselines, `.pytest_cache` and session file metadata are unchanged.

**Original note, now superseded:** Windows is where the real `msvcrt` lock, deletion of closed session files, and drive-letter paths are tested for the first time. If you change any of the 14 files before then, the runner needs new hashes.

## 11. Next step (as originally written)

Review this component. The recommended next bounded task is the Windows verification above, once you approve it. C2.2.3-C has not been started.

**Status since then:** the Windows verification is complete (section 12). C2.2.3-C has still not been started.

## 12. Windows verification of the corrected version (REV5)

**Later version:** this section covers the version before the F-12 correction. The verification of the current version is in section 14.

**Passed on 2026-12-22: 82 of 82 checks, exit code 0.** This was an offline verification. It is not a live Telegram test. The operator's acceptance is recorded separately in section 13.

### What was verified

The run covered the version with the corrections for audit findings F-1, F-2 and F-3, not the original files listed in section 3:

| File | SHA-256 of the verified version |
|---|---|
| `src/udemy_common/telegram_auth_service.py` | `122849638F38FA578AC07BA86BCF1CC22D8003AF7EEABD02A62702666723A6B9` |
| `tests/test_phase7_3_component2_2_3_b_auth_service.py` | `A219973500D64AF0471D1C9847F70D3C31400CDBDC4462015D36B5C0D3E50139` |

The corrections are described in `PHASE7_3_C2_2_3_B_CORRECTION_IMPLEMENTATION_REPORT.md`. Where they differ from sections 4 and 9, that report applies. For example, the session lock is now kept after a failed disconnect, unlike in section 9, item 2.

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
| Full suite | 1066 of 1066 passed |
| All other focused groups (A1, A2, B to F) | Passed with the expected counts |
| Three smoke tests (H1 to H3) | Passed |
| Secret scan | Passed |
| Monitored opens of the real `.env`, `credentials.dpapi` and Telegram session files | 0 |
| Five protected baselines (section 7) | Unchanged |
| 14 implementation files | Unchanged |
| Git branch, HEAD, status, refs and index | Unchanged |

### Linux and Windows evidence

| Environment | Version of the service | Focused | Full suite |
|---|---|---|---|
| Linux workspace (section 6) | Original | 149 of 149 | 1018 of 1021, 3 Linux-only failures |
| Windows, run `24bee34099df` | Corrected | 194 of 194 | 1066 of 1066 |

The Linux results in section 6 remain valid for the original version and are not Windows evidence.

### Limitations

1. **No real Telegram login or logout was performed.** The tests replace Telegram's side, so live behaviour is still unverified.
2. **The GUI smoke test was offline.** It does not show that the full window works.
3. **The open monitor covered Python processes only.**
4. **`.env` and session files were compared by size and modified time,** not by content hashes.
5. **Audit findings F-4, F-5 and F-6 remain open.** Finding F-12 was found after this run and has been closed since. See below and section 14.
6. **The service has no application callers yet.**

### Finding F-12 (CLOSED on 24 December 2026)

**F-12 is closed: verified correction, accepted by the operator, with limitations. See section 14.** The text below is the original record of 23 December 2026, from before the correction. It describes the version verified in this section.

The corrected version can lose a change that a caller makes to the client's rate-limit wait setting during a health check. There are two separate conditions:

- **Condition A, overlapping health checks:** the caller changes the setting while a first check is running, and a second check of the same client starts before the first one ends.
- **Condition B, no overlap needed:** the caller changes the setting to exactly 0 during a single health check.

Severity: P2, as rated by Codex for the original finding (Condition A). Condition B was subsequently confirmed as a related manifestation of the same defect; it was not separately rated by Codex.

F-12 is not fixed. Before application integration it needs a correction, regression tests for both conditions and a new Windows verification. None of this is authorized yet. The details are in section 12 of `PHASE7_3_C2_2_3_B_CORRECTION_IMPLEMENTATION_REPORT.md`.

## 13. Operator acceptance

**Accepted by the operator on 22 December 2026 as a standalone module, with limitations.**

- The basis is the Windows run `24bee34099df` with runner REV5, which was an offline verification.
- This is **not** application integration. No part of the application calls the service yet.
- This is **not** production validation. No real Telegram connection, login or logout has been tested.
- Findings F-4, F-5 and F-6 remain open, and all limitations in this report still apply.
- Finding F-12 was found after this acceptance. It is open and must be corrected and tested before application integration.

**Update of 24 December 2026:** the last point is history. F-12 has been corrected, verified on Windows and closed, see section 14. The other points still apply.

## 14. Closure of F-12: Windows verification with REV6 and acceptance

**F-12 is closed. The operator accepted the correction on 24 December 2026, based on the Windows run `7c791daf8306`.** The full record is in `PHASE7_3_C2_2_3_B_F12_CORRECTION_IMPLEMENTATION_REPORT.md`.

### Current files

These versions replace those in section 12:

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

Linux implementation testing came first and is separate: 220 of 220 focused tests, and 1089 of 1092 in the full suite with 3 Linux-only failures. It is not Windows evidence.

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
