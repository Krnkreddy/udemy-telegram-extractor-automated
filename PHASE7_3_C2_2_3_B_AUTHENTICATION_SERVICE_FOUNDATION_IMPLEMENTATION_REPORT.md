# Phase 7.3 C2.2.3-B: Authentication Service Foundation, Implementation Report

Date: 2026-12-22. Project: `D:\Udemy-Coupon-Scraper-from-CourseFolder-Telegram`

| Status | |
|---|---|
| Implemented | B1 to B4 and safe logout, in one new module. No existing file was edited. |
| Locally tested | Linux workspace copy: 149 of 149 new tests pass; full suite 1018 of 1021. The 3 failures are Linux-only and predate this change. |
| Not tested | Real Telegram, a real session file, real credentials, Windows |
| Windows verification | **DEFERRED / NOT RUN** |
| Acceptance | Not claimed. Waiting for your review. |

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

**Not run:** real Telegram, real sessions and real credentials, because you prohibited them; Windows, because it is deferred. Off Windows, the Windows lock branch ran only against an emulated `msvcrt`.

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

## 10. Windows verification plan (NOT RUN)

A runner is prepared for review: `C2_2_3_B_WINDOWS_VERIFICATION_SAFE_RUNNER.ps1`, SHA-256 `6707FEF18AD93471A01B5695017424CB5FFF24DCA17A234EEC202C76F4F27BCF`. It is the A.2 runner with new file hashes, groups and counts. I exercised it only against a fake project (pass, test failure, credential access, baseline drift, wrong baseline). That is not a Windows result.

1. Check branch, HEAD, nothing staged, baselines, and the hashes of 14 files. Stop on any mismatch.
2. Run the new tests: 149 expected, 0 skipped.
3. Run the A.2 groups again, then the full suite: 1021 expected.
4. Run the smoke checks and the secret scan.
5. Confirm 0 opens of the real `.env`, `credentials.dpapi` and session files.
6. Confirm that Git, baselines, `.pytest_cache` and session file metadata are unchanged.

Windows is where the real `msvcrt` lock, deletion of closed session files, and drive-letter paths are tested for the first time. If you change any of the 14 files before then, the runner needs new hashes.

## 11. Next step

Review this component. The recommended next bounded task is the Windows verification above, once you approve it. C2.2.3-C has not been started.
