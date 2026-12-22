# Legacy project backup

A safe copy of source code and documentation from the older Udemy Telegram project, kept for reference. It is not the active code of this repository.

- **Archived:** 2026-12-22 (IST)
- **Files:** 317 archived files, listed with hashes in [LEGACY_BACKUP_MANIFEST.md](LEGACY_BACKUP_MANIFEST.md)
- **Old repository:** <https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram>. It was only read and stays the historical source.

## Where each file came from

| Folder | Origin | Files |
|---|---|---|
| `old-repository-main/` | Old GitHub repository, branch `main`, commit `23d2412` | 12 |
| `old-repository-phase-7.2/` | Old GitHub repository, branch `phase-7.2`, commit `8c278b4` | 259 |
| `local-project/` | Local project on 2026-12-22. Only files that are new or changed since `8c278b4`; these were never committed to the old repository. | 44 |
| `project-workspace/` | Two C2.2.3-A.1 reports that were delivered outside the local project folder | 2 |

Original relative paths are kept inside each folder. Some files appear in more than one folder because both old branches held them.

## What is included

Source code, tests, user and developer documentation, the Phase 1 to 7.3 reports, design decisions, maintenance scripts, build settings, and `.env.example` with placeholders only.

## What was deliberately excluded

| Category | Files | Reason |
|---|---|---|
| Legacy scripts from the old `main` branch | 5 | Excluded under the credential rule. Placeholder versions are in `old-repository-phase-7.2/`, in `archive/old_scripts/` and `archive/deprecated/`. |
| Test fixture `tests/fixtures/verified_historical_ids.json` | 1 | Real message IDs taken from runtime data |
| One security review report | 1 | It describes an open security issue in detail |
| Local files that the project's own `.gitignore` keeps out of public repositories | 79 | Scratch scripts, one-off Phase 5 verifiers and integrity manifests, `Resourses/`, and lowercase duplicates of reports that are already included. Some contain machine-specific paths. |
| C2.2.3-B deliverables | 3 | Published at the repository root instead |
| Private and runtime material | not opened for the archive | `.env`, session files, credential store, `data/`, `backups/`, `logs/`, `sessions/`, `dist/`, databases, caches, virtual environments, editor settings, validation logs, `.git` |

## Rebuilding the project as it was on 2026-12-22

1. Copy `old-repository-phase-7.2/` to an empty folder.
2. Copy `local-project/` over it.
3. Copy the two C2.2.3-B code files, `src/udemy_common/telegram_auth_service.py` and `tests/test_phase7_3_component2_2_3_b_auth_service.py`, from the root of this repository.

The rebuilt copy differs from the original in the sanitized and excluded files. On 2026-12-22 a rebuilt copy on Linux passed all 149 C2.2.3-B tests. In four other test files, 59 tests passed, 4 could not run because of the excluded fixture, and 1 failed because of the sanitized values. The full suite was not run on the rebuilt copy.

## Known limitations

- 8 files are sanitized. The manifest lists each one with its original hash.
- Tests that use the excluded fixture fail, and `tests/test_security.py` no longer checks the original values.
- The archived `scan_secrets.py` no longer recognises the specific historical values it used to look for. Its general rules still work.
- Some reports mention the local project path (`D:\Udemy-Coupon-Scraper-from-CourseFolder-Telegram`) or files that are not in the archive. Links inside reports may not work here.
- Reports are historical. Their status statements were true on their own dates; for the current status see [PROJECT_CONTEXT.md](../../PROJECT_CONTEXT.md).
- Git history was not copied.
- This is not a backup of private runtime data or credentials.
- `.gitattributes` in this folder turns off line-ending conversion, so that hashes also match on Windows.
