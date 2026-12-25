# Project context

Last updated: 2026-12-24 (IST). Read this file first, then [DEVELOPMENT_WORKFLOW.md](DEVELOPMENT_WORKFLOW.md).

## Purpose

The project collects Udemy coupon links from Telegram channels. The older project adds a desktop Link Manager for opening and tracking them. Phase 7.3 prepares that desktop application for packaging and for signing in to Telegram safely.

## Repositories

| | |
|---|---|
| Primary repository | <https://github.com/Krnkreddy/udemy-telegram-extractor-automated> |
| Old repository, read-only historical source | <https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram> |
| Local project | `D:\Udemy-Coupon-Scraper-from-CourseFolder-Telegram`, branch `phase-7.2`, HEAD `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`, with uncommitted Phase 7.3 work |

Both repositories are public. The local folder is a clone of the **old** repository, so never push from it to publish new work.

### Branches in this repository

| Branch | Use |
|---|---|
| `main` | Existing scheduled extractor. Changed only when the operator approves a merge. |
| `publication/<phase>-<component>` | One branch for each authorized publication, started from `main` |

Branch for the current work (2026-12-24): `publication/phase7-3-f12-rate-limit-correction`. The F-12 correction is being prepared on it. It is based on `main` at `01d343a8775ce5f1a21f39a258eb88708398fb69`, the merge of pull request 8.

Earlier branch: `publication/phase7-3-c2-2-3-b-and-legacy-archive`. It was fully merged with pull request 8.

## What is in this repository

| Path | Contents |
|---|---|
| `main.py`, `.github/workflows/daily.yml` | The original small extractor and its daily scheduled run. Separate from the Phase 7.3 code. |
| `src/udemy_common/telegram_auth_service.py` | C2.2.3-B authentication service |
| `tests/` | Tests for C2.2.3-B |
| `archive/legacy-project-backup/` | Safe copy of the older project, including Phase 7.3 work before C2.2.3-B |

**The service, its tests and the reports in this version include the F-12 correction.** The version before it is commit `931c094`. The [publication log](#publication-log) records the progress of the publication.

**The C2.2.3-B files do not run from this repository's root yet.** They import `udemy_common.env_config` and `udemy_common.paths`, and the tests also use the project's `conftest.py`. Those files are only in the archive. The full project exists in the local folder. Moving the current source to the root needs its own authorization.

## Architecture of the Phase 7.3 application

| Part | Role |
|---|---|
| `src/udemy_common/` | Shared code without any GUI: runtime paths, credential order, protected credential store, logging, command dispatch, authentication service |
| `src/udemy_scraper/` | Telegram scraper with checkpoints, gap recovery and backups |
| `src/udemy_link_manager/` | PySide6 desktop application. It starts the scraper as a separate process and watches its output files. |
| `config/settings.py` | One place for paths and credential settings |

- Credentials are resolved in this order: operating system environment, protected store (Windows DPAPI), `.env`.
- The scraper and the authentication service share one lock file, `.extractor.lock`, so only one of them uses the Telegram session at a time.

## Status

Current phase: **7.3, Component 2.2.3**.

| Component | Implementation | Windows evidence | Acceptance |
|---|---|---|---|
| Phases 1 to 7.2 | Done, in the old repository | Recorded in their reports | Accepted, per reports |
| C1 frozen dispatch | Done | Recorded in its reports | Accepted, per reports |
| C2.1 authentication guard | Done | Recorded in its reports | Accepted, per reports |
| C2.2.1 credential store | Done | Recorded in its reports | Accepted, per reports |
| C2.2.2 configuration order | Done | Recorded in its reports | Accepted, per reports |
| C2.2.3-A test isolation, with A.1 and A.2 | Done | A.2 run `fd47988184c5`: 872 of 872 tests, 60 of 60 checks | No separate operator acceptance is recorded here |
| **C2.2.3-B authentication service** | **Done and corrected, not integrated into any call site** | **REV6 run `7c791daf8306`, with the F-12 correction: 82 of 82 checks, 220 of 220 focused tests, 1092 of 1092 full suite.** Earlier version: REV5 run `24bee34099df`, 82 of 82, 194 of 194, 1066 of 1066 | **Accepted by the operator as a standalone module, with limitations (2026-12-22). F-12 correction accepted and F-12 closed (2026-12-24)** |
| C2.2.3-C and later | Not started | None | Not authorized |

### C2.2.3-B test results

**Windows, current version with the F-12 correction:** passed on 2026-12-23 with runner REV6, run ID `7c791daf8306`, exit code 0.

| Check | Result |
|---|---|
| Runner checks | 82 of 82 passed, exit code 0 |
| Focused C2.2.3-B tests | 220 of 220 passed |
| Full suite | 1092 of 1092 passed, none skipped |
| Other focused groups, three smoke checks and the secret scan | Passed |
| Monitored opens of the real `.env`, DPAPI and session files | 0 |
| 14 implementation files, 5 protected baselines and Git state | Unchanged |

| Item | SHA-256 |
|---|---|
| `src/udemy_common/telegram_auth_service.py` | `9C6B775AE2103D0E850AE47F80E04669DCE9BD3F1A10E89E760B375A310D7294` |
| `tests/test_phase7_3_component2_2_3_b_auth_service.py` | `A54335E40BFE1DFFFCBFD97248AE06AEE72EAED9AC03CCC6A0EB39E4EA846DA0` |
| Runner REV6 | `58BCD111D9FA7609BBF20665551780E82E47BCDF8EF3233B461660DE2248AEFF` |
| Log of the run | `C52BAA6A3F27A736C1C81A826E1D4BC3CB1F9785CDB12EFE84699F5A8D2994A8` |

This was an offline run in the full local project. Environment: Windows 11 build 10.0.26300, Windows PowerShell 5.1.26100.10248, Python 3.12.10 64-bit, pytest 9.2.0, Telethon 1.45.0. All details are in the [F-12 report](PHASE7_3_C2_2_3_B_F12_CORRECTION_IMPLEMENTATION_REPORT.md).

**Linux workspace, version with the F-12 correction (implementation testing, not Windows evidence):** 220 of 220 focused tests passed, and 1089 of 1092 in the full suite. The 3 failures are Linux-only.

**Windows, version before the F-12 correction (earlier):** passed on 2026-12-22 with runner REV5, run ID `24bee34099df`.

| Check | Result |
|---|---|
| Runner checks | 82 of 82 passed |
| Focused C2.2.3-B tests | 194 of 194 passed |
| Full test suite | 1066 of 1066 passed |

This was an offline run in the full local project, not in this repository. No live Telegram login or logout was performed. This version of the implementation and tests is published in commit [`931c0949c80c3f783eac1475654ffb47e9cc08e7`](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/commit/931c0949c80c3f783eac1475654ffb47e9cc08e7).

**Linux workspace, original version (earlier):** 149 of 149 new tests passed, and 1018 of 1021 in the full suite. The 3 failures are Linux-only and were there before this component. None of this is Windows evidence. The tests ran in a copy of the full project, not in this repository.

### C2.2.3-B acceptance and open findings

The operator accepted C2.2.3-B on 2026-12-22 as a standalone authentication module, with limitations. This is not acceptance of application integration and not production validation.

These findings from the audit are open:

| Finding | Subject |
|---|---|
| F-4 | There is no local reset for a revoked session |
| F-5 | If a session file is a link, only the link is removed |
| F-6 | The reason for a credential failure is lost |

**F-12 is CLOSED (2026-12-24): verified correction, accepted by the operator.** It comes from the automated Codex review of pull request 8 and the check that followed it. A caller's change to the rate-limit wait setting during a health check could be lost, in two separate conditions. The correction covers both and passed the Windows run `7c791daf8306`.

Limitations of the closure:

1. **The setting is 0 but counts as true during a health check.** `flood_sleep_threshold` is numerically zero but truthy while a check runs. Callers must compare it numerically and must not test its truthiness.
2. **Overlapping checks through a Telethon client and its `takeout()` wrapper are not supported.**
3. **Concurrency support is limited to tasks on the same event loop.** Multi-thread safety is not claimed.
4. **Real Telegram login, logout and live network behavior were not tested.** REV6 did not monitor network traffic.
5. **The GUI smoke test ran in offline test mode,** because PySide6 was not installed. It did not verify the visible window.
6. **Runner documentation mismatch:** the REV6 synopsis still names only F-1, F-2 and F-3 and omits F-12. This is a traceability mismatch in the runner's description, not a failed verification check. The runner checked the hashes and test counts of the F-12 correction.
7. **The credential and session monitoring covers only Python processes that loaded the audit hook.** `.env` and session files were compared by size and modified time, not by reading their contents.

**Original record of F-12, 2026-12-23, from before the correction:** when a health check ends, the service can restore an earlier rate-limit wait setting over a change that the caller made meanwhile. This happens in two separate conditions:

- **Condition A, overlapping health checks:** the caller changes the setting while a first check is running, and a second check of the same client starts before the first one ends.
- **Condition B, no overlap needed:** the caller changes the setting to exactly 0 during a single health check.

Severity: P2, as rated by Codex for the original finding (Condition A). Condition B was subsequently confirmed as a related manifestation of the same defect; it was not separately rated by Codex.

No session, login or local file is affected, and no application code calls the service yet. No code or tests have been changed for F-12. The tests cover overlapping checks and caller changes separately, but not together, and not a change to exactly 0, so the REV5 run did not cover these conditions. (End of the original record.) See the [review comment](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/pull/8#discussion_r5021256166) and section 12 of the [correction report](PHASE7_3_C2_2_3_B_CORRECTION_IMPLEMENTATION_REPORT.md).

**Unverified observation, still open, not a confirmed defect:** the service keeps unclosed clients in a shared Python `set` without thread protection. If several threads use the service at the same time, an operation could in theory fail with an unexpected `RuntimeError`, or report `lock_busy` although the lock was just freed. This was inferred from the code and not reproduced in the service. Whether such use is supported is currently unspecified. See section 12 of the correction report.

## Decisions

- **Recorded decisions:** DEC-01 to DEC-26 are listed in section 3.1 of the [Component 2 readiness audit](archive/legacy-project-backup/local-project/LINK_MANAGER_PHASE7_3_COMPONENT2_READINESS_AUDIT_REPORT.md).
- **Set by the operator on 2026-12-22:** this repository is the primary source of truth, completed authorized work is published here, and the old repository stays unchanged.
- **Superseded:** DEC-23 said that GitHub publication was not authorized. The operator has since authorized it under the workflow in this repository.
- **Accepted by the operator on 2026-12-22:** C2.2.3-B as a standalone authentication module, with limitations. Its design choices are described in its two reports.
- **Accepted by the operator on 2026-12-24:** the F-12 correction, based on the Windows run `7c791daf8306`. F-12 is closed, with the limitations listed under [Status](#c223-b-acceptance-and-open-findings).

## Pending verification

1. Live Telegram login and logout with C2.2.3-B. Not performed and not authorized.
2. C2.2.3-B inside the application. The service is not integrated into any application caller, and integration is not authorized.
3. Use of C2.2.3-B from several threads. Before application integration, decide whether it is supported. If it is, the shared set of unclosed clients needs protection and tests. This work is not authorized yet.

## Security boundaries

- Never publish credentials, session files, account data or runtime data. The full list is in [DEVELOPMENT_WORKFLOW.md](DEVELOPMENT_WORKFLOW.md#never-publish).
- Earlier public history of both repositories contains exposed credentials. A clean new commit does not remove them. Replacing credentials, ending sessions and any history cleanup are operator tasks.
- Tests never use real credentials, real sessions or Telegram.

## Protected data

These local files must not change or be published. Stop and report if a hash differs; do not restore them.

| File | SHA-256 |
|---|---|
| `data/urls/udemy_links.txt` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` |
| `data/urls/latest_run_links.txt` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` |
| `data/checkpoints/seen_messages.json` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` |
| `data/state/opened_links.sqlite3` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` |
| `dist/udemy_coupon_scraper_hardened.zip` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` |

## Tests and environment

- Windows 11 with Python 3.12 is the reference environment. Linux results do not replace it.
- Packages: `telethon` (tested with 1.45.0), `python-dotenv`, `PySide6-Essentials`, `pytest`. `playwright` is needed only for resolving links.
- Run these from the full local project, not from this repository's root:

```powershell
py -3.12 -m pytest tests/test_phase7_3_component2_2_3_b_auth_service.py -q
py -3.12 -m pytest -q
py -3.12 scripts/maintenance/scan_secrets.py
```

The Windows verification of the current C2.2.3-B version is complete (run `7c791daf8306`, runner REV6). Another run of a verification runner needs new approval from the operator.

## Known limitations

- The authentication service is not used by the application yet and has no sign-in flow.
- It has not been tested with real Telegram or a real session. Its Windows verification was offline.
- C2.2.3-B findings F-4, F-5 and F-6 and the unverified thread observation are open. F-12 is closed with limitations. See [Status](#c223-b-acceptance-and-open-findings).
- If a client's event loop is already closed, its network connection may stay open briefly, even after the session lock is free. See section 12 of the [correction report](PHASE7_3_C2_2_3_B_CORRECTION_IMPLEMENTATION_REPORT.md).
- The archive leaves out some files and sanitizes others. See its [README](archive/legacy-project-backup/README.md).
- Package versions are not pinned in the older project.

## Next authorized task

None. Live Telegram validation, work on F-4 to F-6 and on the thread observation, integration, C2.2.3-C and moving the source to the root each need separate authorization.

## Publication log

| Date | Work | Branch | Commit | Tests | Report |
|---|---|---|---|---|---|
| 2026-12-22 | C2.2.3-B and legacy archive | `publication/phase7-3-c2-2-3-b-and-legacy-archive` | Given in the publication report | 149 of 149 new, 1018 of 1021 full (Linux) | [Publication report](GITHUB_C2_2_3_B_PUBLICATION_AND_LEGACY_ARCHIVE_REPORT.md) |
| 2026-12-22 | C2.2.3-B corrected implementation, tests and reports | `publication/phase7-3-c2-2-3-b-and-legacy-archive` | [`931c094`](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/commit/931c0949c80c3f783eac1475654ffb47e9cc08e7) | 194 of 194 focused, 1066 of 1066 full (Windows) | [Correction report](PHASE7_3_C2_2_3_B_CORRECTION_IMPLEMENTATION_REPORT.md) |
| 2026-12-24 | F-12 correction, regression tests, reports and design documents. **Prepared for review only.** If published, the publication commit and verification results will be recorded in a later entry. | `publication/phase7-3-f12-rate-limit-correction`, based on `main` at `01d343a` | None yet | 220 of 220 focused, 1092 of 1092 full (Windows, run `7c791daf8306`) | [F-12 report](PHASE7_3_C2_2_3_B_F12_CORRECTION_IMPLEMENTATION_REPORT.md) |

## Detailed reports

- [C2.2.3-B implementation report](PHASE7_3_C2_2_3_B_AUTHENTICATION_SERVICE_FOUNDATION_IMPLEMENTATION_REPORT.md)
- [C2.2.3-B correction report](PHASE7_3_C2_2_3_B_CORRECTION_IMPLEMENTATION_REPORT.md)
- [F-12 correction report](PHASE7_3_C2_2_3_B_F12_CORRECTION_IMPLEMENTATION_REPORT.md)
- [F-12 design and authorization brief](PHASE7_3_C2_2_3_B_F12_RATE_LIMIT_RACE_CORRECTION_DESIGN_AND_AUTHORIZATION_BRIEF.md), historical record from before the implementation
- [F-12 marker compatibility clarification](PHASE7_3_C2_2_3_B_F12_MARKER_COMPATIBILITY_DESIGN_CLARIFICATION.md), historical record from before the implementation
- [C2.2.3 readiness audit](archive/legacy-project-backup/local-project/LINK_MANAGER_PHASE7_3_COMPONENT2_2_3_READINESS_AUDIT_REPORT.md)
- [C2.2.3-A Windows validation](archive/legacy-project-backup/local-project/PHASE7_3_C2_2_3_A_FINAL_WINDOWS_VALIDATION_AND_ACCEPTANCE_REPORT.md)
- [C2.2.3-A.1 audit](archive/legacy-project-backup/project-workspace/PHASE7_3_C2_2_3_A1_INDEPENDENT_AUDIT_AND_ACCEPTANCE_REPORT.md)
- [C2.2.3-A.2 report](archive/legacy-project-backup/local-project/PHASE7_3_C2_2_3_A2_DPAPI_AND_TEST_ENVIRONMENT_ISOLATION_IMPLEMENTATION_REPORT.md)
- [Project takeover and architecture report](archive/legacy-project-backup/local-project/CLAUDE_CODE_PROJECT_TAKEOVER_AND_REVERSE_ENGINEERING_REPORT.md)
- [Phase 7.1 deployment and architecture audit](archive/legacy-project-backup/old-repository-phase-7.2/LINK_MANAGER_PHASE7_1_DEPLOYMENT_REQUIREMENTS_AND_ARCHITECTURE_AUDIT_REPORT.md)
