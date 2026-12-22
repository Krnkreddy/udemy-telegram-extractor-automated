# C2.2.3-B publication and legacy archive report

Date: 2026-12-22 (IST)

| | |
|---|---|
| Result | Published and verified |
| Destination | <https://github.com/Krnkreddy/udemy-telegram-extractor-automated> |
| Branch | [`publication/phase7-3-c2-2-3-b-and-legacy-archive`](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/tree/publication/phase7-3-c2-2-3-b-and-legacy-archive) |
| **Publication commit** | [`14539dd0e7e21082cf2548d9bd9ed47fc2335150`](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/commit/14539dd0e7e21082cf2548d9bd9ed47fc2335150) |
| Parent | `a6c6a6556697cfdb64fc1245d422f5afb01f7733`, the head of `main` |
| Old repository, not modified | <https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram> |

This report is the only change in a second commit on the same branch. A commit cannot contain its own SHA, so that one is not given here.

## 1. Status of C2.2.3-B

| | |
|---|---|
| Acceptance | **Not accepted.** Waiting for operator review. |
| Integration | **Not integrated.** No application code calls the service. |
| Windows verification | **Not run.** Deferred. |
| Linux results | 149 of 149 new tests, 1018 of 1021 in the full suite. The 3 failures are Linux-only and were there before this component. |

**The Linux results do not count as Windows verification.** They come from the component's implementation work; no test suite was run for this push.

## 2. Published files

The publication commit adds 325 files. It changes and deletes none.

| File | SHA-256 |
|---|---|
| [`src/udemy_common/telegram_auth_service.py`](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/blob/publication/phase7-3-c2-2-3-b-and-legacy-archive/src/udemy_common/telegram_auth_service.py) | `28A8281A4EF7AF774E5B2E0039F2B0C2169A55BDD74F2F74A668D584ACF99F22` |
| [`tests/test_phase7_3_component2_2_3_b_auth_service.py`](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/blob/publication/phase7-3-c2-2-3-b-and-legacy-archive/tests/test_phase7_3_component2_2_3_b_auth_service.py) | `2946FB75D7BB08CD6B06B871D06375F742133F6494FC60E93A85E26E94CCAC6E` |
| [`PHASE7_3_C2_2_3_B_AUTHENTICATION_SERVICE_FOUNDATION_IMPLEMENTATION_REPORT.md`](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/blob/publication/phase7-3-c2-2-3-b-and-legacy-archive/PHASE7_3_C2_2_3_B_AUTHENTICATION_SERVICE_FOUNDATION_IMPLEMENTATION_REPORT.md) | `32480651FDE9F9011B85203C2EF545CC092490C60A7C04C586010109E1ABA5A2` |

| Group | Files |
|---|---|
| C2.2.3-B deliverables, listed above | 3 |
| [`PROJECT_CONTEXT.md`](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/blob/publication/phase7-3-c2-2-3-b-and-legacy-archive/PROJECT_CONTEXT.md) and [`DEVELOPMENT_WORKFLOW.md`](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/blob/publication/phase7-3-c2-2-3-b-and-legacy-archive/DEVELOPMENT_WORKFLOW.md) | 2 |
| **Archived legacy files** | **317** |
| Archive [`README.md`](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/blob/publication/phase7-3-c2-2-3-b-and-legacy-archive/archive/legacy-project-backup/README.md), `LEGACY_BACKUP_MANIFEST.md` and `.gitattributes` | 3 |
| **Total** | **325** |

**Backup manifest:** [`archive/legacy-project-backup/LEGACY_BACKUP_MANIFEST.md`](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/blob/publication/phase7-3-c2-2-3-b-and-legacy-archive/archive/legacy-project-backup/LEGACY_BACKUP_MANIFEST.md). It lists the source, destination, SHA-256, size and status of every archived file. 309 files are unchanged and 8 are sanitized, each with its original hash.

## 3. Checks before the push

| Check | Result |
|---|---|
| GitHub account and access | `Krnkreddy`, with write access to the destination |
| Existing branches | Only `main`. The publication branch did not exist. |
| Ancestry | One commit ahead of `main`, none behind. Its parent is the head of `main`. |
| Paths | 325 added. They equal the 317 manifest entries plus the 8 other files above. |
| Hashes and sizes | All 317 manifest entries and all 3 deliverables match |
| Secret scan of the exact commit | Pass, see section 4 |
| Protected local files, local Git and working tree | Unchanged, see section 5 |
| Old repository | Unchanged, see section 5 |

## 4. Secret scan

| Scan of all 325 files | Result |
|---|---|
| The project's own scanner rules | 0 findings |
| Exact and split-string search for the known exposed values | 0 matches |
| Private keys, bot and API tokens, session strings, passwords, cookies, phone numbers, email addresses | 0 matches |
| File names of credentials, sessions, databases, logs and protected runtime data | 0 matches |

The broader patterns also matched file hashes, long file paths, table borders, and one example path without a user name. These are harmless.

**No credentials or real session data were published by this work.** This statement covers the files added here, not the existing history of either repository; see section 7.

### Excluded from the archive

- Credentials, `.env`, session files and credential-store contents
- Runtime data, databases, checkpoints, logs, backups and build output
- Five legacy scripts, under the credential rule
- One test fixture with real message IDs
- One security review report
- 79 local files that the project's `.gitignore` keeps out of public repositories
- Caches, virtual environments, editor settings and the old `.git` directory

## 5. Preservation

**Protected local files**, read from the PC again before the push. All match their baselines:

| File | SHA-256 |
|---|---|
| `data/urls/udemy_links.txt` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` |
| `data/urls/latest_run_links.txt` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` |
| `data/checkpoints/seen_messages.json` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` |
| `data/state/opened_links.sqlite3` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` |
| `dist/udemy_coupon_scraper_hardened.zip` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` |

**Local Git:** branch `phase-7.2`, HEAD `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`, index SHA-256 `2EDC9AFF2F0A64ED951F4E3855181A0BDC315B77D159A3E6AEDEE5945561955E`. All unchanged.

**Local working tree:** the 17 modified files, the 9 other uncommitted code and test files and the 3 deliverables have the same hashes as when the archive was prepared. The uncommitted reports in the project root have the same sizes and modified times. `git status` could not be run on the PC. This work wrote nothing to the local project.

**Old repository:** not modified. Its branches before and after the push are `main` at `23d2412927f77d0045bfdc440742d22cb8aedba0` and `phase-7.2` at `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`.

## 6. Checks after the push

| Check | Result |
|---|---|
| Remote branch head | Equal to the prepared commit `14539dd0e7e21082cf2548d9bd9ed47fc2335150` |
| Fresh clone of the remote branch | 325 added paths, and the complete file tree is identical to the prepared commit |
| Manifest and deliverables in the fresh clone | 320 of 320 hashes match |
| Direct downloads from GitHub | 3 files checked, all match |
| `main` | Still at `a6c6a6556697cfdb64fc1245d422f5afb01f7733` |
| GitHub Actions | No workflow run was started |

**No Git history was rewritten.** The push created a new branch without force. No pull request was created and nothing was merged.

## 7. Limitations

1. **Earlier public history of both repositories contains exposed credentials.** This branch starts from `main` and inherits its existing files and history. The publication adds no further copy and does not remove the earlier ones. Replacing credentials, ending sessions and cleaning history are operator tasks.
2. The C2.2.3-B files do not run from this repository's root, because the modules they import are only in the archive.
3. The archive is not a full backup. Excluded and sanitized files are described in its README and manifest.
4. The archive was not tested as a complete project. The limited check that was done is described in its README.

There were no conflicts with existing files.

## 8. Workflow from now on

[`DEVELOPMENT_WORKFLOW.md`](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/blob/publication/phase7-3-c2-2-3-b-and-legacy-archive/DEVELOPMENT_WORKFLOW.md) makes this repository the primary source of truth. Completed, authorized work goes to a dedicated branch after tests, a secret scan and a file review, and stops for operator review. [`PROJECT_CONTEXT.md`](https://github.com/Krnkreddy/udemy-telegram-extractor-automated/blob/publication/phase7-3-c2-2-3-b-and-legacy-archive/PROJECT_CONTEXT.md) holds the current status.

## 9. Next step

Operator review of C2.2.3-B and of this publication. C2.2.3-C, Windows verification and application integration have not been started and need separate authorization.
