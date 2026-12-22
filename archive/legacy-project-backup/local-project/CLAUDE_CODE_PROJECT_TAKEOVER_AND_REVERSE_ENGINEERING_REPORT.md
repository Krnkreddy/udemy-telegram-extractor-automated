# Project Takeover & Reverse-Engineering Report
## Udemy Coupon Scraper + Telegram Link Manager

**Audit date:** 2026-12-20 (IST)
**Audit mode:** Strictly read-only takeover audit. No source, test, config, data, Git index, ref or remote was modified. The only file written to the project folder is this report.
**Implementation authority:** NONE. **C2.2.3-B authority:** NONE. **Packaging / publication authority:** NONE.

**Evidence labels used throughout**

| Label | Meaning |
|---|---|
| **[VERIFIED]** | Checked directly in this audit (file bytes, SHA-256, Git objects, code, test execution) |
| **[REPORT]** | Claimed by an existing project report; not re-executed here |
| **[UNVERIFIED]** | Assumption or claim that could not be checked with the access available |
| **[RECOMMENDATION]** | Proposal only; requires operator decision |

**Access limitation that shapes this audit.** This session reached the Windows machine through a file bridge that can *list* and *copy out* files, not run commands on the machine. Therefore Git, Python and pytest were **not** executed on `D:\Udemy-Coupon-Scraper-from-CourseFolder-Telegram`. Instead:
- Git state was reconstructed by cloning the public repository and reading the local `.git/HEAD`, refs, `config` and `index` files, then comparing them, plus every locally modified file, against the clone.
- Tests ran on a Linux copy (HEAD + all uncommitted overlays, Python 3.13, Telethon 1.45.0). Production data was deliberately **not** copied into it.
- Hashes were computed on byte-exact copies of the files.

---

## 1. Executive Summary

1. **Protected data is intact.** All five protected production baselines match their historical sizes and SHA-256 exactly, before and after this audit **[VERIFIED]**.
2. **Git is in sync with GitHub, but almost all Phase 7.3 work is uncommitted.** Local `phase-7.2` = `origin/phase-7.2` = `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`; `main` = `23d2412927f77d0045bfdc440742d22cb8aedba0`; nothing is staged or unpushed **[VERIFIED]**. However, the working tree holds **17 modified tracked files and 22 untracked files** belonging to *all* Phase 7.3 components (C1, C2.1, C2.2.1, C2.2.2, C2.2.3-A), not only C2.2.3-A. This matches DEC-23 ("publication NOT currently authorized"), but it means roughly 10 days of accepted work exists only on one local disk.
3. **C2.2.3-A already has an independent acceptance review.** `LINK_MANAGER_PHASE7_3_COMPONENT2_2_3_A_INDEPENDENT_REVIEW_REPORT.md` exists with verdict **PASS WITH NON-BLOCKING FINDINGS** (0 Blocker / 0 High / 1 Medium / 3 Low). This audit independently confirmed its hash claims, its Medium finding in code, and its exclusion matrix. **My evaluation: the review is accurate and its verdict is supportable.**
4. **All accepted artifact hashes recorded in Phase 7.3 reports match the current files** (39 of 40 distinct pairs), with the one exception historical by design (see §16) **[VERIFIED]**.
5. [Redacted for public archive: a security finding.]
6. **`CONTINUITY.md` is stale.** It is dated 2026-12-07 and says Phase 7.3 is "NOT started". None of the Phase 7.3 progress is recorded in it **[VERIFIED]**.
7. **The new development repository has not been identified.** No URL was supplied, and the local clone has only one remote (`origin` → old repo) **[VERIFIED]**.

**Recommended next bounded task:** an operator decision on a security finding (§21 Q1), then authorization of a scoped *publication-safety* task (§20). **C2.2.3-B should not start until C2.2.3-A acceptance is formally recorded by the operator.**

---

## 2. Verified Repository Identities

| Item | Value | Status |
|---|---|---|
| Local path | `D:\Udemy-Coupon-Scraper-from-CourseFolder-Telegram` | [VERIFIED] |
| Remote `origin` | `https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram.git` | [VERIFIED] (`.git/config`) |
| Visibility | Public (clone without authentication succeeded) | [VERIFIED] |
| Remote branches | `main`, `phase-7.2` (no others) | [VERIFIED] (`git ls-remote`) |
| `origin/HEAD` | → `origin/main` | [VERIFIED] |
| Other remotes | None configured | [VERIFIED] |
| New development repository | **Not supplied.** Not inspected, not guessed. | Operator input required |
| Git identity in local config | `user.name` / noreply `user.email` set; `branch.phase-7.2.vscode-merge-base = origin/main` | [VERIFIED] |
| `.git/config` last modified | 2026-12-17 19:53 IST (after the last review report) | [VERIFIED]; reason unknown, likely an IDE |

**Repository relationship (proposal, not decided).** [RECOMMENDATION] Treat the old repository as the historical/public record and do not modify `main`. Decide the new repository's role (successor vs. mirror) only after its URL and contents are known. [Redacted for public archive: one security remark.]

---

## 3. Branch and Commit History [VERIFIED]

`origin/phase-7.2` (newest first). All seven Phase 7.2 ledger SHAs from the handoff exist and are in this order:

| SHA | Subject |
|---|---|
| `8c278b4` | docs: record Phase 7.3 readiness audit commit and findings |
| `7b8efc1` | docs: publish Phase 7.3 read-only readiness audit report |
| `6b8d273` | docs: record Commit 4 independent Phase 7.2 review SHA and acceptance verdict |
| `0cab143` | docs: publish independent GitHub review of Phase 7.2 |
| `cfe92d7` | docs: add CONTINUITY.md project source-of-truth handover |
| `67c47c9` | docs: add GITHUB_WORKFLOW.md mandatory per-operation publication rules |
| `7cb6cbe` | Phase 7.2: runtime path externalization, config/logging hardening, and sanitized reports (257 files, +79,347 lines) |
| `23d2412` | **= `main`.** Create udemy_scraper.py … (original public history: ~30 small "Create/Update" commits) |

Observation: Phases 1–7.2 (the whole hardened architecture) were published as **one** squash-style commit, `7cb6cbe`, on top of the original script-era history. Granular history before Phase 7.2 lives only in local reports, not in Git.

**Local work timeline since HEAD** (from file modification times; [VERIFIED] mtimes, [REPORT] for meaning):

| IST | Event |
|---|---|
| 12-07 18:52 | Last commit `8c278b4` |
| 12-08 08:22–08:42 | C1 implementation + independent review; C2 readiness audit |
| 12-08 14:59–15:16 | C2.1 forensic incident (protected file overwritten by a test) → file restored 15:01 → C2.1 verification |
| 12-16 11:17–12:51 | C2.1 final acceptance; C2.2 readiness; C2.2.1 implementation + review |
| 12-17 12:01–13:01 | C2.2.2 implementation + review; C2.2.3 readiness; C2.2.3-A implementation + review |

---

## 4. Project Inventory

**Code size:** 4 packages, ~22,500 lines in `src/` + `config/`; 49 tracked test files; **803 tests collected** [VERIFIED].

| Path | Responsibility | Git |
|---|---|---|
| `main.py` | Scraper CLI entry; adds `src/` to path and runs `udemy_scraper.cli.main` | tracked |
| `open_link_manager.py` | GUI launcher; early `--run-scraper` dispatch before any Qt import; `--test` offline GUI smoke | tracked (modified, C1) |
| `src/udemy_common/` | Shared, Qt-free layer: `paths.py` (runtime paths), `env_config.py` (credential precedence), `logging_utils.py` (redaction, lazy rotating logs), `entry_dispatch.py` (C1), `credential_store.py` (DPAPI, C2.2.1) | 2 new files untracked |
| `src/udemy_scraper/` | Telethon scraper: `cli`, `scanner` (3 modes), `telegram_client`, `message_processor`, `url_extractor`/`url_utils`, `url_resolver` (Playwright), `storage`, `checkpoint_manager`, `gap_recovery`, `backup_manager`, `file_lock`, `logger`, `config` | 6 files modified |
| `src/udemy_link_manager/` | PySide6 desktop app: `app.run_app`, `database/tracking_db.py` (SQLite v2 + `InstanceLock`), `services/` (batch opening, browser discovery, analytics + CSV/JSON/PDF export, file watcher, `ScraperRunner` QProcess), `ui/` (main window, analytics dashboard, dialogs), `workers/` | 2 files modified |
| `src/link_manager/` | Thin compatibility shim re-exporting `udemy_link_manager` | tracked |
| `config/` | `settings.py`: single source of path and credential constants, built from `resolve_runtime_paths()` and `resolve_telegram_credentials()` | modified (C2.2.2) |
| `tests/` | Root `conftest.py` (production-data isolation, C2.2.3-A), per-phase suites, `test_link_manager/` (GUI/DB), `fixtures/verified_historical_ids.json` | 3 modified, 5 untracked |
| `scripts/maintenance/` | `scan_secrets.py`, `build_distributable_zip.py`, `create_backup.py`, `verify_data_integrity.py` | 2 modified (C2.2.3-A) |
| `scripts/diagnostics/`, `scripts/utilities/` | Telegram button inspection; legacy link opener | tracked |
| `docs/` | 8 user/dev docs (install, config, how-it-works, backup, troubleshooting, structure) | tracked |
| `archive/` | Deprecated scripts, old versions, LLM-era prototypes | tracked |
| Root `LINK_MANAGER_*.md` | 120 phase/audit reports (105 tracked; the 15 Phase 7.3 reports are untracked) | mixed |
| `data/`, `backups/`, `logs/`, `sessions/`, `dist/`, `scratch/`, `Resourses/` | Runtime/production data and local scratch | all git-ignored |
| Root legacy files | `udemy_links.txt` (1.26 MB), `seen_messages*.json`, `udemy_seen_ids.json`, `extractor.log`, 2× `*.session`, `=` (empty stray file), `verify_phase5_*.py`, `PHASE5_*_INTEGRITY_MANIFEST.*`, `link-manager-*.md` | all git-ignored |

**Not present:** `.github/` workflows, PyInstaller `.spec` files, `src/udemy_common/telegram_auth_service.py` (confirmed absent, consistent with C2.2.3-B not started) [VERIFIED]. The `.venv` directory named in the handoff is **not** present in the project root [VERIFIED]. `__pycache__` contains `cpython-312` and some older `cpython-315` bytecode, so at least two interpreters have been used [VERIFIED; actual interpreter UNVERIFIED].

---

## 5. Reconstructed Architecture [VERIFIED from code]

```
                 ┌──────────────────────── open_link_manager.py ───────────────────────┐
                 │ argv[1] == "--run-scraper" ?                                          │
                 │   yes → udemy_common.entry_dispatch (stdlib only, UTF-8 streams)      │
                 │          → asyncio.run(udemy_scraper.cli.main(args))   [no Qt loaded] │
                 │   no  → udemy_link_manager.app.run_app → QApplication + MainWindow    │
                 └──────────────────────────────────────────────────────────────────────┘
 main.py ──► udemy_scraper.cli.main
                 │
 config/settings.py ◄── udemy_common.paths.resolve_runtime_paths()      (all paths)
                    ◄── udemy_common.env_config.resolve_telegram_credentials()
                              └─ lazily ► udemy_common.credential_store (DPAPI)
 udemy_scraper.config / udemy_link_manager.config  re-export constants from config.settings
```

**Layering.** `udemy_common` imports nothing from the app packages (except lazy `entry_dispatch → udemy_scraper.cli`). `udemy_scraper` never imports Qt. `udemy_link_manager` talks to the scraper only by subprocess (`ScraperRunner` → `QProcess`) and by watching its output files (`ScraperFileWatcher`). There is no in-process coupling between the GUI and Telethon.

**Runtime path model (`RuntimePaths`, 25 fields).** Data-root precedence: `UDEMY_DATA_DIR` (env_override) > `portable.flag` or `UDEMY_APP_MODE=portable` > installed/frozen → `%LOCALAPPDATA%\UdemyLinkManager` > source checkout → repo root. Never uses `Path.cwd()` and never creates directories while resolving. On this machine (source checkout, no override) DATA_ROOT = the repo root, which is why production data lives in `data/` inside the repository folder.

**Threading model.** Scraper: single asyncio loop; SIGINT/SIGTERM set a cooperative shutdown flag (second Ctrl+C forces exit). GUI: Qt main thread; `OpeningWorker` (QThread) for batch opening; `AnalyticsCoordinator` worker plus `AbandonedWorkerReaper` for analytics; `QProcess` for the scraper; `QFileSystemWatcher`-based file watcher.

**Locking.** Scraper: `.extractor.lock` via `msvcrt`/`fcntl`, made non-truncating in C1, and shared with `ScraperRunner.check_external_scraper_lock`. GUI: `InstanceLock` (`.oslock`, PID-aware) for single-instance. DPAPI store: its own `.credentials.dpapi.lock` plus an in-process lock.

**Security boundaries.** Secrets enter only via OS env / DPAPI / `.env`; `redact_sensitive_text` and `SecretRedactingFilter` scrub logs, subprocess output and error messages; DPAPI is bound to the Windows user with no plaintext fallback; session files are excluded from backups, ZIPs and Git.

---

## 6. Major Execution Call Flows [VERIFIED from code]

**A. GUI startup.** `open_link_manager.main` → not `--run-scraper`, not `--test` → `run_app` → `QApplication` + dark QSS → `configure_rotating_logger` → `AbandonedWorkerReaper.ensure_hooked` → `InstanceLock.acquire()` (if already held: warning, exit 0) → `TrackingDatabase()` (WAL, schema v2, migration and downgrade guard) → `recover_abandoned_sessions()` → `MainWindow` → `app.exec()` → bounded worker drain on shutdown.

**B. CLI/headless scraper.** `cli.main` → signal handlers → `parse_args` (`--full | --fill-gaps | --test`, `--limit`, `--channel`, `--non-interactive`) → `validate_telegram_credentials` (exit 10) → `setup_logging` → `acquire_lock` (exit 1) → `connect()` (exit 10/11/1) → **only then** `clear_latest_run_urls()` → `create_timestamped_backup("pre_run")` + verification (exit 1 on failure) → `load_checkpoint` / `load_existing_urls` → scanner mode with the single authenticated `client=` → `finally`: disconnect once, `release_lock`.

**C. Frozen executable.** `UdemyLinkManager.exe --run-scraper …` → `entry_dispatch.dispatch_scraper_cli` (binds devnull for `None` streams in windowed builds; forces UTF-8 on pipes) → same as B. `ScraperRunner.build_scraper_command` uses `[exe, "--run-scraper", …]` when frozen and `[python, main.py, …]` in source mode; no shell interpolation.

**D. Telegram authentication (current, pre-C2.2.3-B).** `telegram_client.connect` → `client.connect()` + `is_user_authorized()` with 5 retries and exponential backoff (2/4/8/16 s) for network errors only; `ApiIdInvalidError` → configuration error; `AuthKeyError`/`UnauthorizedError` → auth-required; unauthorized + `--non-interactive` → exit 11 without reading stdin; otherwise interactive `client.start()` on the console (the GUI wizard does not exist yet).

**E/F/G. Scanning, extraction, deduplication.** `scanner._scan_messages` iterates messages → `message_processor.process_message` → `url_extractor` (button `type.url`/`url`, text entities, indirect "Enroll" buttons) → `url_utils.is_udemy_url` (lookalike/redirect rejection) → `storage.save_url` (set-based dedup against `load_existing_urls()`, append + flush + fsync to the permanent archive and the latest-run file). Indirect links are queued and resolved by `url_resolver.resolve_pending` (headless Chromium via Playwright, optional dependency).

**H. Checkpoint restoration.** `load_checkpoint` reads `seen_messages.json` (v2: processed/failed IDs, scanned ranges, contiguous HWM; v1 migration with fingerprint-verified historical IDs) with fallback to `seen_messages_backup.json`; `save_checkpoint` writes atomically with Windows retry and a companion backup. `gap_recovery.detect_gaps` derives `--fill-gaps` ranges.

**I. Shutdown.** Scraper: cooperative flag → save checkpoint → summary → disconnect → release lock. GUI: drain workers within `drain_timeout_ms`, stop QProcess, release `InstanceLock`, close DB.

**J. Errors and recovery.** Exit codes 0/1/10/11; secret-redacted stderr; backup manifest verification; `restore_backup`; DB `restore_database` and integrity errors; known gap: non-auth `RPCError` during connect can surface as a raw traceback (C2.1 finding 1) [REPORT].

---

## 7. Data-Flow and Persistence Map

| File (under DATA_ROOT unless stated) | Writer → Readers | Sensitive | Git / ZIP |
|---|---|---|---|
| `data/urls/udemy_links.txt` | `storage.save_url` (append-only) → `load_existing_urls`, LinkLoader, FileWatcher | Production data | Excluded / excluded |
| `data/urls/latest_run_links.txt` | `clear_latest_run_urls` (after auth), `save_url` → GUI loader/watcher | Production data | Excluded |
| `data/checkpoints/seen_messages.json` (+ `_backup`) | `save_checkpoint` → `load_checkpoint` | User state | Excluded |
| `data/checkpoints/failed_messages/` | scanner retry bookkeeping | User state | Excluded |
| `data/state/opened_links.sqlite3` (+ WAL/SHM) | `TrackingDatabase` → GUI, `AnalyticsService` (read-only URI) | User history | Excluded |
| `data/state/backups/` (766 entries) | `TrackingDatabase` backups | User history | Excluded |
| `backups/<ts>_<label>/` (9 sets incl. `local_evidence_pre_github_20261207`) | `create_timestamped_backup` → `restore_backup` | Production copies | Excluded |
| `sessions/udemy_session.session` | Telethon → `connect` | **Secret** (Telegram auth key) | Excluded; never in backups (DEC-13) |
| `credentials.dpapi` (+ `.credentials.dpapi.lock`) | `CredentialStore` (atomic, locked) → `env_config` | **Secret** (DPAPI-encrypted) | Excluded; not present on disk yet |
| `.env` (repo root, 76 B) | operator → `read_env_file_values` / `load_env_explicit` | **Secret** | Excluded; contents not read in this audit |
| `logs/extractor.log`, `link_manager.log` | rotating handlers (redacting) | May contain metadata | Excluded |
| `.extractor.lock`, `*.oslock` | lock modules | No | Excluded |
| `dist/udemy_coupon_scraper_hardened.zip` | `build_distributable_zip.py` (Phase 4-era build, 2026-11-23) | Protected artifact | Excluded |
| **Root legacy files**: `udemy_links.txt`, `seen_messages*.json`, `udemy_seen_ids.json`, `extractor.log`, `session_name.session`, `udemy_session.session` | Pre-Phase 4 layout; only read-only fallback probes in `scripts/` | Two **secret** session files | Git-ignored |

Observations [VERIFIED]: there are **four** Telethon session files on disk (two in `sessions/`, two legacy copies in the root). The root `udemy_links.txt` (1,256,535 B) is about twice the size of the protected `data/urls/udemy_links.txt` (661,634 B). The relationship between them is undocumented here; do not treat either as disposable.

---

## 8. Configuration Architecture [VERIFIED from code]

- **Credential precedence (C2.2.2):** original OS environment > valid DPAPI store > explicit `.env`. `capture_original_os_env()` filters out values injected by `load_env_explicit()`, so `.env` cannot pose as OS env. A tier that supplies only one field leaves the other `missing` (no cross-tier borrowing). A corrupt, unsupported, invalid or unavailable DPAPI store returns `source="dpapi_error"` with secret-free diagnostics and does **not** fall back to `.env`. OS env still wins over a broken store.
- **Validation:** `parse_telegram_api_id` / `parse_telegram_api_hash` reject placeholders; CLI maps configuration errors to exit 10.
- **Paths:** see §5; `UDEMY_DATA_DIR`, `UDEMY_ENV_FILE`, `UDEMY_APP_MODE`, `portable.flag`.
- **Non-credential settings** (channel, retry constants, file names) live in `config/settings.py` and are re-exported by `udemy_scraper.config` and `udemy_link_manager.config`.
- **GUI configuration:** browser preferences stored in the SQLite `app_settings` table (`PreferencesService`); export directory defaults to Documents.
- **Frozen behavior:** installed mode → `%LOCALAPPDATA%\UdemyLinkManager`; `BUNDLE_ROOT = sys._MEIPASS`.

---

## 9. Dependency Inventory

| Dependency | Declared | Constraint | Note |
|---|---|---|---|
| Telethon | `requirements.txt`, `pyproject` | **Unpinned** | Reports and design rely on **1.45.0** semantics (`is_user_authorized` masking RPC errors). Unpinned = drift risk. |
| python-dotenv | both | Unpinned | `.env` loading |
| playwright | `requirements.txt`; optional `resolver` extra | Unpinned | Required by 4 `test_error_handling` tests |
| PySide6-Essentials | `requirements.txt`; optional `gui` extra | Unpinned | GUI + many tests |
| pytest | `requirements.txt`; `dev` extra | Unpinned | Suite also needs **anyio** (`@pytest.mark.anyio`), which is **not declared** |
| Python | `requires-python >=3.10` | Established: 3.12.10 [REPORT] | Code uses Windows-only `ctypes.WinDLL`/`get_last_error` behind platform guards |
| Packaging | none declared | — | No PyInstaller config yet (Phase 7.4/7.5) |

[RECOMMENDATION] A future, separately authorized task should pin versions (at least `telethon==1.45.0`) and declare `anyio`. Not done here.

---

## 10. Security Model and Findings

### 10.1 Exclusion matrix: all nine required patterns [VERIFIED]

| Pattern | `.gitignore` | ZIP build exclusion | Repo scan | ZIP scan |
|---|---|---|---|---|
| `credentials.dpapi` | ✓ | ✓ name + suffix | ✓ (see M-1) | ✓ |
| `*.dpapi` | ✓ | ✓ | ✓ (M-1) | ✓ |
| `*.dpapi.*` | ✓ | ✓ multi-suffix | ✓ (M-1) | ✓ |
| `.credentials.dpapi.lock` | ✓ | ✓ | ✓ (M-1) | ✓ |
| `.credentials.lock` | ✓ | ✓ | ✓ (M-1) | ✓ |
| `*.session` | ✓ | ✓ | ✓ (M-1) | ✓ |
| `*.session-journal` | ✓ | ✓ | ✓ (M-1) | ✓ |
| `*.session-wal` | ✓ | ✓ | ✓ (M-1) | ✓ |
| `*.session-shm` | ✓ | ✓ | ✓ (M-1) | ✓ |

Checks run here: `git check-ignore` on all four local session files, `.env`, `data/`, `sessions/`, `backups/`, `logs/`, `dist/` and the root legacy files → all ignored. No sensitive file is tracked at either branch tip. `scan_secrets.py` on the working-tree copy: **0 findings, 280 files, exit 0**. `scan_zip_archive` on a copy of the protected ZIP: **0 findings across 121 entries**.

### 10.2 [Redacted for public archive: section on a security finding.]

### 10.3 Other security observations
- **Legacy root session files** `session_name.session` and `udemy_session.session` duplicate session material outside the managed `sessions/` directory [VERIFIED]. They are ignored by Git and the ZIP builder, but they are extra copies of secrets on disk. [RECOMMENDATION] Operator decides whether to keep them.
- **M-1 (from the C2.2.3-A review), confirmed in code:** `scan_repository()` prunes dot-directories, `EXCLUDE_DIRS` and any path containing a `dist` component *before* the prohibited-file check, and by default skips untracked, gitignored forbidden files when `.git` exists. The ZIP scanner and Git's ignore rules provide compensating controls. Non-blocking.

---

## 11. Phase 7.2 Status

**Accepted and published** (`7cb6cbe` … `8c278b4`) [VERIFIED in Git]. Recorded results: 60 focused, 732 full, 25 self-tests, independent review PASS with two non-blocking observations [REPORT]. The two observations (`restore_database` has no `immutable=1` fallback; `app.py` compares `db_path` without `.resolve()`) remain open [VERIFIED in code].

## 12. Phase 7.3 Status

| Component | Status (per reports) | Artifacts committed? |
|---|---|---|
| Readiness audit (phase-level) | Done, published `7b8efc1` | Yes |
| C1: Frozen executable dispatch | PASS WITH NON-BLOCKING FINDINGS | **No** |
| C2 readiness audit | Done | **No** |
| C2.1: CLI auth guard + client handoff | ACCEPT WITH NON-BLOCKING FINDINGS (after BLOCKED incident, §16) | **No** |
| C2.2 readiness audit | Done | **No** |
| C2.2.1: DPAPI store + `RuntimePaths.credentials_file` | PASS WITH FINDINGS (0 B/H/M, 3 L, 1 I) | **No** |
| C2.2.2: Config precedence | ACCEPTED (PASS WITH FINDINGS) | **No** |
| C2.2.3 readiness audit | READY WITH CONDITIONS; authority NONE | **No** |
| C2.2.3-A: Test isolation + exclusions | Implemented; **independent review PASS WITH NON-BLOCKING FINDINGS** | **No** |
| C2.2.3-B: `telegram_auth_service.py` | Not started (file absent) | — |
| Components 3–7 | Not started | — |

## 13. DEC-01 … DEC-26 Governance Summary [VERIFIED source]

The authoritative wording sits in §3.1 of `LINK_MANAGER_PHASE7_3_COMPONENT2_READINESS_AUDIT_REPORT.md` (and is repeated in the C2.2 and C2.2.3 readiness audits). **There is no standalone decision log.** The handoff summary matches that wording, with three details worth keeping exact:
- **DEC-03** = Option B cooperative cancellation (GUI Stop, safe checkpoints, preserve completed work, never interrupt atomic DB operations, clean resource release).
- **DEC-23** = separate verified GitHub publication commits, **"but GitHub publication is NOT currently authorized"**. This explicitly overrides the Phase 7.2 `GITHUB_WORKFLOW.md` rule "do NOT accumulate multiple completed operations locally". The current uncommitted state is therefore *compliant*, not a violation, but the two documents conflict and should be reconciled by the operator.
- **DEC-26** = authorized only the read-only Component 1 audit. Later authorizations (C1 implementation, C2.1, C2.2.1, C2.2.2, C2.2.3-A) are referenced in reports but have no DEC numbers of their own.

## 14. Accepted Components

C1, C2.1, C2.2.1, C2.2.2 [REPORT acceptance; VERIFIED artifact integrity in §16]. C2.2.3-A is **accepted by independent review** but awaits the operator's acceptance decision.

## 15. Pending Components

C2.2.3-B (authentication service foundation), then Components 3–7 from the roadmap. Per DEC-25, each needs separate authorization.

---

## 16. Protected Baseline and Accepted-Artifact Verification [VERIFIED]

### 16.1 Five protected production baselines (computed on exact byte copies)

| File | Size | SHA-256 | Result |
|---|---:|---|---|
| `data/urls/udemy_links.txt` | 661634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **EXACT** |
| `data/urls/latest_run_links.txt` | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **EXACT** |
| `data/checkpoints/seen_messages.json` | 129853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **EXACT** |
| `data/state/opened_links.sqlite3` | 106496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **EXACT** |
| `dist/udemy_coupon_scraper_hardened.zip` | 299041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **EXACT** |

Post-audit: sizes and modification times of all five were re-listed and are unchanged.

### 16.2 Report-recorded artifact hashes
Every `path + SHA-256` pair recorded in the 15 Phase 7.3 reports was extracted automatically and compared with the current file: **39 of 40 distinct path–hash pairs EXACT**. The one non-match is the C2.1 *forensic* report's record of the **corrupted** `latest_run_links.txt` state (57 B, `0317BA0A…`). That is historical evidence of the incident, not a current mismatch.

**Incident history [REPORT + VERIFIED mtimes]:** on 2026-12-08, an early C2.1 test bound `LATEST_RUN_OUTPUT_FILE` at import time and wrote a 57-byte synthetic URL into the real `data/urls/latest_run_links.txt`. Work stopped, a forensic audit was written (14:59), and the file was returned to 0 bytes at **15:01** (its current mtime). The current file is therefore a *restored* file whose content equals the baseline. C2.2.3-A's `conftest.py` isolation is the structural fix for this class of defect.

### 16.3 C2.2.3-A artifacts (6 files + report)
All match the implementation and review reports exactly: `tests/conftest.py` `5C8A782D…`, `tests/test_phase7_3_component2_2_3_a_test_isolation.py` `1DAAAB19…`, `.gitignore` `FEBE96AC…`, `build_distributable_zip.py` `856FAB47…`, `scan_secrets.py` `4CE99C51…`, `tests/test_security.py` `F8A029BB…`. Implementation report `7CADE2FC…` and readiness audit `8CF82D99…` match the handoff. Review report: `24273B9C6B8B5B7EB8206885646F4BF1B6C39006EEA2C397E245EF12BD944753` (20207 B).

---

## 17. Current Git Working-Tree Status [VERIFIED by reconstruction]

- Branch `phase-7.2`, HEAD `8c278b4…`, upstream `origin/phase-7.2` at the same SHA (0 ahead / 0 behind).
- **Index:** identical to HEAD (`git diff --cached` empty against the local index file). Nothing staged.
- **Modified (17):** `.gitignore`, `config/settings.py`, `open_link_manager.py`, `scripts/maintenance/build_distributable_zip.py`, `scripts/maintenance/scan_secrets.py`, `src/udemy_common/env_config.py`, `src/udemy_common/paths.py`, `src/udemy_link_manager/config.py`, `src/udemy_link_manager/services/scraper_runner.py`, `src/udemy_scraper/{cli,config,file_lock,scanner,telegram_client}.py`, `tests/conftest.py`, `tests/test_incremental.py`, `tests/test_security.py`. Total +1,258 / −175 lines.
- **Untracked, not ignored (22):** 15 Phase 7.3 reports; `src/udemy_common/credential_store.py`, `src/udemy_common/entry_dispatch.py`; 5 test files (`…component1_frozen_dispatch`, `…component2_1_auth_guard`, `…component2_2_3_a_test_isolation`, `…component2_2_configuration_precedence`, `…component2_2_dpapi_and_auth_service`). This report adds a 23rd.
- **Method caveat:** modifications were detected by comparing each tracked file's mtime with the index timestamp, then content-diffing the candidates. A tracked file edited while keeping an older mtime would be missed. That is unlikely but possible. Running `git status` on the Windows machine would settle it.
- **Line endings:** working files use LF while `core.autocrlf`-style normalization may apply on Windows. Expect CRLF warnings at staging time; content is unaffected.

**Component ownership of the uncommitted files** (from implementation reports): C1 → `entry_dispatch.py`, `file_lock.py`, `scraper_runner.py`, `open_link_manager.py`, C1 test. C2.1 → `cli.py`, `scanner.py`, `telegram_client.py`, `test_incremental.py`, C2.1 test. C2.2.1 → `credential_store.py`, `paths.py`, DPAPI test. C2.2.2 → `env_config.py`, `config/settings.py`, both `config.py` files, precedence test. C2.2.3-A → §16.3 files. Because each component touched separate files, **per-component commits remain possible without partial-file staging**, a strong point for a future authorized publication.

---

## 18. Independent Test Re-Execution (Linux copy; supplementary evidence)

Environment: Python 3.13.18, Telethon 1.45.0, PySide6-Essentials (offscreen), anyio; no Playwright; **no production data present**.

| Run | Result |
|---|---|
| Focused Phase 7.3 suites (C1, C2.1, C2.2.1, C2.2.2, C2.2.3-A, security, incremental) | **97 passed, 3 failed** |
| Full suite collection | **803 tests** (matches reported count) |
| Full suite | **788 passed, 15 failed**, 58 s |

All 15 failures were traced to the test environment, not code defects:
- **3, Windows-only:** `ctypes.get_last_error` (DPAPI backend test); `.cmd` wrapper subprocesses (2 frozen-dispatch tests).
- **8, production data intentionally absent:** baseline-hash and immutability tests that assert against the real `data/` files (`test_immutability_and_safety`, `test_launcher_isolation` ×2, 4× analytics isolation, Phase 6.4 scenario E).
- **4, Playwright not installed:** `test_error_handling::TestFailedMessageTracking` `resolve_pending` tests.

This independently supports, but does not replace, the reported Windows results (803/803). **The authoritative re-run must happen on the Windows machine** and was not possible from this session.

---

## 19. Technical Debt and Known Limitations

1. **Uncommitted accepted work** (§17): single-disk risk; no remote backup of about 10 days of accepted components.
2. **Stale continuity documentation:** `CONTINUITY.md` (12-07) and the `GITHUB_WORKFLOW.md` vs DEC-23 conflict.
3. [Redacted for public archive: a security finding.]
4. Open findings carried forward, none blocking: C1 non-blocking findings; C2.1 #1 (raw `RPCError` traceback during connect) and #2 (addressed by C2.2.3-A); C2.2.1 three LOW + one INFO; C2.2.2 three observations; C2.2.3-A M-1, L-1, L-2, L-3; Phase 7.2 two observations.
5. Unpinned dependencies; undeclared `anyio` test dependency.
6. Known flaky test: Phase 6.4 `test_scenario_d` stdout/stderr ordering under load [REPORT].
7. Repository hygiene: 120 root-level reports plus ~40 ignored legacy root files; the stray empty file `=` (likely from a mistyped shell redirect); duplicated legacy data and session files in the root.
8. Large modules: `tracking_db.py` (2,317 lines), `analytics_service.py` (2,284), `main_window.py` (1,749).
9. Authentication is still console-interactive (`client.start()`); the GUI wizard (DEC-02) is future work.
10. The distributable ZIP dates from 2026-11-23 and predates Phase 7.2/7.3; it is a protected artifact, not a current build.

---

## 20. Recommended Next Bounded Task

Do these in order, each needing its own operator authorization (DEC-25):

1. **Operator decision only, no code:** respond to the security finding (§21 Q1) and formally record C2.2.3-A acceptance (or not), based on its independent review and this evaluation.
2. **Proposed task "P-1: Publication-safety and continuity checkpoint"** (needs a publication authorization under DEC-23): verify `git status` on Windows, re-run the full suite on Windows, then create **separate per-component commits** in acceptance order (C1 → C2.1 → C2.2.1 → C2.2.2 → C2.2.3-A, each with its reports), update `CONTINUITY.md`, and push to the approved branch with remote SHA verification. This removes the single-disk risk.
3. **Then** C2.2.3-B (authentication service foundation), under the conditions in §6 of the C2.2.3-A review: dynamic path resolution, read-only `?mode=ro` + `query_only` session inspection, explicit RPC health checks, server-first logout, and a separate `SessionOperationLock`.

If publication stays unauthorized, the minimum alternative for step 2 is an operator-made offline backup of the working tree. I can't do that without write authority beyond this report.

---

## 21. Missing Information Requiring Operator Input

1. [Redacted for public archive: a security question for the operator.]
2. **New repository:** exact URL / `owner/repo`, and whether it is a successor, a mirror or independent.
3. **C2.2.3-A acceptance:** do you accept it on the basis of its independent review (PASS WITH NON-BLOCKING FINDINGS)?
4. **Publication:** is a DEC-23 publication authorization intended now, and for which repository, branch and file scope?
5. **Policy reconciliation:** should `GITHUB_WORKFLOW.md`'s per-operation rule be formally superseded by DEC-23, or the reverse?
6. **Environment:** which interpreter and venv are authoritative now? `.venv` is not in the project root.
7. **Legacy root files:** keep or retire the two root `.session` files and the larger root `udemy_links.txt`? Nothing will be changed without explicit instruction.

---

*End of report. This audit stops here and waits for operator review. No implementation, packaging, staging, commit or push was performed.*
