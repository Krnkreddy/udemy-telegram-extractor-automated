# Phase 7.3 — C2.2.3-A Final Windows Validation, Independent Findings Verification and Acceptance Readiness

**Component:** C2.2.3-A: Test isolation (F-223-1) and security exclusions (F-223-2)
**Date:** 2026-12-22 (IST)
**Project:** `D:\Udemy-Coupon-Scraper-from-CourseFolder-Telegram`
**Task type:** verification, audit and reporting only. No source, test, configuration, dependency, credential, Git or GitHub changes. C2.2.3-B not started.

| Label | Meaning |
|---|---|
| **[WIN]** | Observed on the actual Windows machine (operator-executed script; log and console transcript both read) |
| **[VERIFIED]** | Checked directly by the auditor: file bytes and SHA-256, code inspection, executed probes in an isolated workspace copy |
| **[REPORT]** | Claimed by an existing project report; not re-executed |
| **[INFERENCE]** | Conclusion drawn from verified evidence; reasoning stated |
| **[UNRESOLVED]** | Open question |

**Execution model.** The auditor has no command shell on the Windows machine; computer use allows only clicks in terminals. All Windows commands were therefore run **by the operator** from one read-only PowerShell script supplied by the auditor, with output captured to `C2_2_3_A_WINDOWS_VALIDATION_RUN.log`. That file sits in the project root, is gitignored by `*.log`, and is an operator artifact. The operator also supplied the console transcript, which matches the log line for line. Probes that needed synthetic files ran in an isolated Linux copy of the workspace, never on the Windows machine.

**No credential values, session strings or secrets appear in this report.**

---

## 1. Executive Summary

**Final verdict: ACCEPTED WITH DOCUMENTED LIMITATIONS**, with one condition that must be met before C2.2.3-B (§14).

1. **Windows tests reproduce every reported count [WIN]:**
   - Focused 23/23, targeted regression 158/158, full suite **803/803** (0 failed, 0 skipped, 0 deselected).
   - All 3 offline smoke checks pass; the secret scan is clean.
   - The full suite took 320.56 s, against 291.46 s reported.
2. **The cached `test_checkpoint` failure is a stale ghost, not a regression [WIN + VERIFIED]:**
   - The cached node ID `tests/test_checkpoint.py::TestAtomicSave::test_total_failure_uses_fallback` **does not exist** in the current code; Windows collection returns "not found" (exit 4).
   - pytest 9.2.0 never removes failed entries for tests that are no longer collected, so the entry is permanent.
   - Confidence: high.
3. **Review findings:** M-1 valid (Medium, non-blocking). L-1 valid. L-2 valid. **L-3 valid but narrow:** this corrects the takeover reconciliation report, which called it "overstated".
4. **New finding N-1 (Medium) [WIN + VERIFIED], not covered by the review:**
   - Test isolation redirects credential *paths*, not credential *values*.
   - During every pytest run on this machine, `config.settings` loads the real data-root `.env` at import time. [Redacted for public archive: one security remark.]
   - Its values land in the test process's `os.environ` and in subprocesses that inherit it.
   - No test makes a network call and no data was written. It still means real secrets are present in test processes. That must be corrected before C2.2.3-B adds authentication-service tests.
5. **Protected baselines:** 5/5 exact; pre-flight, post-flight and post-report.
6. **pytest cache:** byte-identical before and after.
7. **Git:** branch, HEAD, index and remotes unchanged; nothing staged, committed or pushed.

---

## 2. Environment Details [WIN]

| Item | Value |
|---|---|
| OS | Microsoft Windows 11 Home Single Language, version 10.0.26300, build 26300 |
| Interpreters (`py -0p`) | 3.15 (`C:\Python315\python.exe`, default `*`); 3.12 (`…\AppData\Local\Python\pythoncore-3.12-64\python.exe`) |
| Python used | **3.12.10** (tags/v3.12.10:0cc8128, MSC v.1943 64-bit) via `py -3.12` |
| Virtual environment | **None** (`.venv` absent); global per-user 3.12 install, consistent with `docs/INSTALLATION.md` |
| pytest | 9.2.0 |
| Telethon | 1.45.0 |
| anyio | 4.15.1 (installed; not declared in requirements) |
| playwright | 1.64.0 |
| python-dotenv | 1.2.4 |
| PySide6 | Present (Qt loaded in F2 smoke from `site-packages\PySide6`); **version not captured**, because the script's `pip list` filter did not match the package name |
| Run window | 2026-12-22 08:58:13 → 09:07:34 IST |

Run-wide settings: `-p no:cacheprovider` (no cache writes), `PYTHONDONTWRITEBYTECODE=1`, `GIT_OPTIONAL_LOCKS=0`, `PYTHONUTF8=1`.

---

## 3. Preflight Git State [WIN]

- **Repository root:** `D:\Udemy-Coupon-Scraper-from-CourseFolder-Telegram`
- **Branch:** `phase-7.2`; **HEAD:** `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`
- **Staged:** none (`git diff --cached --name-only` empty).
- **Unstaged (17 modified):** `.gitignore`, `config/settings.py`, `open_link_manager.py`, `scripts/maintenance/build_distributable_zip.py`, `scripts/maintenance/scan_secrets.py`, `src/udemy_common/env_config.py`, `src/udemy_common/paths.py`, `src/udemy_link_manager/config.py`, `src/udemy_link_manager/services/scraper_runner.py`, `src/udemy_scraper/{cli,config,file_lock,scanner,telegram_client}.py`, `tests/conftest.py`, `tests/test_incremental.py`, `tests/test_security.py`.
- **Untracked (24):** the 22 Phase 7.3 files already inventoried, plus the two earlier audit reports from this engagement.
- Git printed LF→CRLF normalization warnings for all 17 modified files. They are informational; line endings will be converted at staging time.

### 3.1 C2.2.3-A files and hashes (current, [VERIFIED]; all equal the implementation and review reports)

| File | Bytes | SHA-256 |
|---|---:|---|
| `tests/conftest.py` | 10158 | `5C8A782DAA0D41D487638EC4E6E9D50CA04C7BF30CD63D4760A1BEA5831FEC28` |
| `tests/test_phase7_3_component2_2_3_a_test_isolation.py` | 8006 | `1DAAAB1959108B4F42C2EECCDEB362C0673D135BE9A13C1ADCAB07A857E1A705` |
| `.gitignore` | 977 | `FEBE96ACC36DE2D480A4C4674BF8A96026BE6F73627BFCBC1A2A887E85EDBDE8` |
| `scripts/maintenance/build_distributable_zip.py` | 4116 | `856FAB4790A94FEE8348D86D26CFE35719086E360602E811C956F0764B494F37` |
| `scripts/maintenance/scan_secrets.py` | 20259 | `4CE99C512BAE5A2D63E21C21762032464DE630ECAD97463002A1E7F0366B8A01` |
| `tests/test_security.py` | 17537 | `F8A029BB06B2B1AA4105E533712484B86BC7FE82ABA2F36EFC24800AFC9CFD85` |
| `LINK_MANAGER_PHASE7_3_COMPONENT2_2_3_A_IMPLEMENTATION_REPORT.md` | 13017 | `7CADE2FC78C1E90B862200504BD8C371D00B33FAA1746C66B7FFC6455762A560` |
| `LINK_MANAGER_PHASE7_3_COMPONENT2_2_3_A_INDEPENDENT_REVIEW_REPORT.md` | 20207 | `24273B9C6B8B5B7EB8206885646F4BF1B6C39006EEA2C397E245EF12BD944753` |
| `PHASE7_3_TAKEOVER_RECONCILIATION_AND_SECURITY_REVIEW_REPORT.md` | 41612 | `4927EBD9E942B7AF76537C38B42E4B9AB6861D4ECE1FE5526CD317E91D27FB80` (matches the `4927EBD9…FB80` you cited) |

Related prior-component files read for this audit, current hashes: `env_config.py` `63291CF1…E105`, `config/settings.py` `57C40C22…B308`, `credential_store.py` `6D30696A…8AAD`, `paths.py` `69A07519…0D4B`, `entry_dispatch.py` `B270036F…C155`, `cli.py` `4E14CBF7…4E48`. Their modification times are identical to the 2026-12-20 listing.

---

## 4. Protected Baseline Verification [WIN]

| File | Size | SHA-256 | Pre | Post-tests |
|---|---:|---|---|---|
| `data/urls/udemy_links.txt` | 661634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | EXACT | EXACT |
| `data/urls/latest_run_links.txt` | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | EXACT | EXACT |
| `data/checkpoints/seen_messages.json` | 129853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | EXACT | EXACT |
| `data/state/opened_links.sqlite3` | 106496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | EXACT | EXACT |
| `dist/udemy_coupon_scraper_hardened.zip` | 299041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | EXACT | EXACT |

The post-report check is in §12.

---

## 5. Cached `test_checkpoint` Investigation

| Question | Evidence | Answer |
|---|---|---|
| Exact node ID | `.pytest_cache/v/cache/lastfailed` (90 B) | `tests/test_checkpoint.py::TestAtomicSave::test_total_failure_uses_fallback` |
| Does the test exist now? | `tests/test_checkpoint.py` (unchanged since 2026-11-16) has 12 `TestAtomicSave` tests and none by this name [VERIFIED]. Windows: `pytest --collect-only <node>` → `ERROR: not found … (no match in any of [<Class TestAtomicSave>])`, **exit 4** [WIN] | **No** |
| Origin | The same test name exists in the pre-refactor monolith (`archive/old_versions/test_extractor_monolith.py`, and in the backup copy `backups/2026-11-15_141938/tests/test_extractor.py`). The cumulative `nodeids` cache (927 IDs vs 803 collectable today) also lists `tests/test_extractor.py::TestAtomicSave::test_total_failure_uses_fallback`, and both `test_checkpoint.py::TestAtomicSave` names [VERIFIED] | Left over from the monolith → `test_checkpoint.py` split (≤ 2026-11-16) |
| Failure message / traceback | pytest's cache stores only `{nodeid: true}`; no traceback is retained anywhere in `.pytest_cache` | **Not recoverable** [UNRESOLVED, and cannot be resolved] |
| Why it never clears | pytest 9.2.0 `LFPlugin`: an entry is removed only when that node passes or is skipped (`pytest_runtest_logreport`), and the file is rewritten only when the dict changes (`pytest_sessionfinish`) [VERIFIED in the 9.2.0 wheel source] | A node that can never be collected stays forever |
| Timestamp meaning | `lastfailed` mtime 2026-12-17 12:49:21, during the C2.2.3-A work window (12:44–12:57). That write recorded the *removal of some other* failed entry; which one is not recoverable. The ghost was already present and survived. After 12:49 the dict holds only the ghost, so the 803-pass run at ~12:57 left it unchanged and did not rewrite the file. That fully explains the mismatch flagged in the reconciliation report [INFERENCE from verified pytest logic] | Not evidence of a C2.2.3-A failure |
| Current state of the real class | Windows group D ran all of `tests/test_checkpoint.py` (75 passed incl. its 12 `TestAtomicSave` tests); full suite 803/803 [WIN] | Passing |
| Reproducible without modifying files? | Yes: the collect-only "not found" result | — |
| Classification | | **Stale cache entry (ghost node)**. Not a regression, not environmental, not flaky. **Confidence: high.** The original failure, from before 2026-11-16 in a test that no longer exists, cannot be examined |

**Correction:** the reconciliation report (§6.4 item 2) inferred that "the final 803-pass run either did not include that test or did not use the cache". That inference was wrong. The correct mechanism is above. The cache was **not altered** by this task (§7).

---

## 6. Complete Test Execution Matrix [WIN]

Every command was prefixed `py -3.12`. Common pytest arguments: `-m pytest -p no:cacheprovider -q -rfEs --tb=short`.

| Step | Target | Collected / result | Exit | Duration |
|---|---|---|---:|---:|
| Ghost | `--collect-only tests/test_checkpoint.py::TestAtomicSave::test_total_failure_uses_fallback` | not found, 0 collected | 4 (expected) | 1 s |
| **A** C2.2.3-A focused | `tests/test_phase7_3_component2_2_3_a_test_isolation.py tests/test_security.py` | **23 passed** | 0 | 27.77 s |
| **B** Targeted regression (11 suites, the report's exact list incl. launcher isolation and Phase 6.3.2 runner) | see §6.1 | **158 passed** | 0 | 138.15 s |
| **C** C2.2.1 + C2.2.2 + Phase 7.2 | `…dpapi_and_auth_service.py …configuration_precedence.py test_phase7_2_runtime_paths_config_logging.py` | **38 passed** | 0 | 23.69 s |
| **D** C1 + C2.1 + checkpoint | `…component1_frozen_dispatch.py …component2_1_auth_guard.py test_incremental.py test_checkpoint.py` | **75 passed** | 0 | 18.71 s |
| E0 Collection | `--collect-only -q tests/` | **803 collected** | 0 | 1.29 s |
| **E** Full suite | `tests/` | **803 passed**, 0 failed, 0 skipped, 0 deselected, 0 errors | 0 | 320.56 s |
| F1 Smoke | `main.py --test` | `All 25 self-tests passed.` | 0 | 3 s |
| F2 Smoke | `open_link_manager.py --test` | `[OK] Udemy Link Manager v1.0.0 initialized successfully in offline test mode.` | 0 | 5 s |
| F3 Smoke | `open_link_manager.py --run-scraper --test` | `All 25 self-tests passed.` | 0 | 3 s |
| F4 Secret scan | `scripts/maintenance/scan_secrets.py` | `[PASS]`, 376 repo files + 121 ZIP entries, 0 findings | 0 | 2 s |

### 6.1 Group B suite list
`test_phase7_3_component2_2_3_a_test_isolation.py`, `test_security.py`, `test_phase7_2_runtime_paths_config_logging.py`, `test_link_manager/test_runtime_hardening.py`, `test_phase7_3_component1_frozen_dispatch.py`, `test_phase7_3_component2_1_auth_guard.py`, `test_incremental.py`, `test_phase7_3_component2_2_dpapi_and_auth_service.py`, `test_phase7_3_component2_2_configuration_precedence.py`, `test_link_manager/test_launcher_isolation.py`, `test_link_manager/test_phase6_3_2_scraper_runner.py`.

### 6.2 Safety of what was run
- `--test` exits before credential validation, lock acquisition or any data access (`cli.py` `--test` branch) [VERIFIED].
- No live Telegram scraping, authentication or destructive preparation was run.
- No test was deselected or modified.

---

## 7. Windows Test Results — Interpretation

- **All reported C2.2.3-A evidence reproduced on Windows:** 23 / 158 / 803 / 25 + GUI + 25 / scan clean. The 1-second drift in focused timing and the +29 s on the full suite are not significant.
- **Smoke stderr [WIN]:** F2 printed Qt messages (`QObject::connect … unique connections`, missing font directory, `propagateSizeHints`). These are environment and Qt warnings with exit 0, and are pre-existing in nature. Not a C2.2.3-A concern.
- **pytest cache untouched [WIN]:** `lastfailed` (90 B, 2026-12-17T12:49:21, `9F92759E…4712`) and `nodeids` (114737 B, 2026-12-17T12:57:14, `B60496FB…6B28`) are byte-identical before and after the run.
- **Production data untouched during 803 tests** (§4). This supports F-223-1 path isolation for writers.

---

## 8. Independent Security-Control Verification

| # | Control | Source (lines) | Test(s) | Observed behavior | Result |
|---|---|---|---|---|---|
| 1 | Isolation of credential **environment variables** | `tests/conftest.py:61–62` sets `UDEMY_DATA_DIR`/`UDEMY_ENV_FILE`; **no `delenv` of `TELEGRAM_API_ID/HASH`**. `config/settings.py:46,54,62,66,73–83` resolves paths and **loads the data-root `.env` into `os.environ` at import** | `test_…isolation.py:59–192` checks paths only | See **N-1** (§9). [WIN] probe: `source=env_file`, `process_env_has_TELEGRAM_API_ID=True`; User/Machine-scope OS variables absent. [VERIFIED] Linux reproduction with a synthetic `.env`: during a test, `os.environ` and `settings.API_ID` hold the `.env` values; an inheriting child process also sees them; `settings.ENV_FILE` points to tmp (path-only) | **PARTIAL** |
| 2 | Session, lock and auth-related **paths** | `conftest.py:65–115` (storage, checkpoint, backup, lock, logger, cli `ENV_FILE`/`LOCK_FILE`/`SESSION_NAME`, scanner, `config.settings`, `config`, `udemy_scraper.config`, `CREDENTIALS_FILE`, `ScraperRunner.DEFAULT_SCRAPER_LOCK_FILE`, LM log) | `test_…isolation.py:59–111, 113–138, 160–164, 166–192` | All five isolation tests pass [WIN]; 803 tests leave baselines exact [WIN] | **PASS** |
| 3 | ZIP builder exclusions | `build_distributable_zip.py:24–35` (dirs), `37–52` (names), `56–73` (suffixes), `76–104` (`is_excluded_archive_path`), `120–131` (walk) | `test_security.py:221–249` (real `build_zip` end-to-end) | Pass [WIN]. Name-only simulation over the real Windows tree: from `data/`, `sessions/` and `logs/` only `README.md` would be archived; the 11 excluded files outside pruned folders are all intended (4 `.session`, production JSON/TXT, logs, `.env`) [VERIFIED] | **PASS** |
| 4 | Secret-scanner exclusions | `scan_secrets.py:337–442` (`scan_repository`), `445–551` (`scan_zip_archive`), `277–295` | `test_security.py:251–288` | Pass [WIN]; repository-walk blind spots per **M-1** | **PARTIAL** |
| 5 | DPAPI credential-file exclusions (`credentials.dpapi`, `*.dpapi`, `*.dpapi.*`, `.credentials.dpapi.lock`, `.credentials.lock`) | `.gitignore` 2–11; ZIP `41–43, 57, 94–100`; scanner `262–267, 288–291` | `test_security.py:221–348` | Detected or excluded on all four surfaces [WIN tests + VERIFIED probes] | **PASS** |
| 6 | Session exclusions incl. `-journal`/`-wal`/`-shm` | ZIP `58–61, 99–100`; scanner `269–274, 292–294`; `.gitignore` | same | Same | **PASS** |
| 7 | Nested archive paths | ZIP uses `rel_path.name` + suffixes; scanner `Path(arc_name)` | fixtures `nested/…` | `nested/.credentials.lock`, `nested/user_store.dpapi`, `nested/credentials.dpapi.999.tmp` caught [VERIFIED/WIN tests] | **PASS** |
| 8 | Forward-slash and backslash handling | scanner `Path(arc_name)` (~L504) | none for backslash | `/` PASS. `\`: suffix-based names caught on POSIX; **`app\.env` and the directory entry `SUB\DIR.DPAPI\` missed on POSIX** [VERIFIED probe]. Windows splits `\` natively [REPORT: reviewer's Windows probe 5/6; not re-run here] | **PARTIAL** (L-3) |
| 9 | Multi-suffix filenames | ZIP `94–100`; scanner `284–291` | `credentials.dpapi.bak`, `…dpapi.999.tmp`, `store.dpapi.json` fixtures | Caught [WIN tests] | **PASS** |
| 10 | Case sensitivity | Names and suffixes lower-cased (ZIP `87–100`, scanner `283–284`); **directory pruning is case-sensitive** (ZIP `84, 122`; scanner `~368`) | No upper-case fixtures | `UPPER/CREDENTIALS.DPAPI`, `Sessions/Udemy.SESSION-WAL` caught [VERIFIED probe]. A folder named e.g. `Backups` or `DIST` would *not* be pruned by name, but its sensitive files would still be caught by name/suffix rules [VERIFIED by code] | **PASS** for files; dir-prune case noted |
| 11 | Symlink / path traversal | `os.walk(root_dir)` default `followlinks=False` (L120); `zf.write(fpath, arcname=rel)` follows a **file** symlink and stores the target's bytes | none | By code: a symlinked file with an innocuous name pointing at a session file would be archived. Arcnames are always relative (no `../` produced). Not probed (Windows symlinks need elevated or Developer Mode) | **NOT TESTED** (code observation only) |
| 12 | Over-exclusion of ordinary files | `.lock/.bak/.tmp/.db/.log/.orig` suffixes; any suffix starting `.session`/`.dpapi`; dot-dirs | `test_security.py:221–249` (6 safe files incl. `credential_store.py`, `test_…dpapi_and_auth_service.py`, `.env.example`) | Real tree: no ordinary source, doc or test file excluded [VERIFIED simulation]. Hypothetical names like `notes.sessions.md` would be excluded; conservative by design | **PASS** |
| 13 | Can generated archives contain credential/session material? | §3 + names + suffixes | `test_security.py:221–264` + scan F4 | Existing ZIP: 0 findings in 121 entries [WIN]. Fresh build of the current tree by names: none [VERIFIED]. Residual paths: file symlinks (#11), and content-level secrets inside ordinary files, which the scanner's content rules check separately (F4 clean) | **PASS** (residual: #11) |
| 14 | Do tests exercise the implementation? | — | `test_security.py:221–348` call real `build_zip`, `is_excluded_archive_path`, `scan_zip_archive`, `run_all_scans`, `scan_repository`, and real `git check-ignore`; isolation tests import real modules and spawn a real child | Genuine behavioral tests, not constant assertions [VERIFIED]. Gaps: no upper-case fixtures, no `enforce_all_forbidden_files=True` test, no tracked-secret test, **no test asserting credential *values* are absent** (N-1) | **PASS** with gaps |

### 8.1 Precedence contract (unchanged) [VERIFIED code + WIN tests]
`env_config.resolve_telegram_credentials` (L391–505): OS env (`source="os_env"`) → valid DPAPI (`"dpapi"`) → corrupt store (`"dpapi_error"`, no fall-through) → `.env` via the non-mutating `read_env_file_values` (`"env_file"`) → `"none"`. Partial tiers do not borrow. `config/settings.py:62` snapshots the original OS env **before** `.env` injection (L66). C2.2.2 precedence tests pass on Windows (group C 38/38). On this machine the effective tier is **`env_file`**, with no User/Machine OS overrides [WIN probe].

---

## 9. Review Finding-by-Finding Disposition

Review: `LINK_MANAGER_PHASE7_3_COMPONENT2_2_3_A_INDEPENDENT_REVIEW_REPORT.md` (20207 B, `24273B9C…4753`). Verdict PASS WITH NON-BLOCKING FINDINGS; 0 Blocker, 0 High, 1 Medium, 3 Low. The review's verdict is not altered here; the dispositions below are recommendations.

| ID | Sev. | Original claim (summary) | File:line | Reproduction | On Windows? | Valid? | Over/understated | Actual risk | Recommended disposition |
|---|---|---|---|---|---|---|---|---|---|
| **M-1** | Medium | `scan_repository()` prunes dot-dirs, `EXCLUDE_DIRS` and any `dist` path component before checks; with `.git` present, default mode skips gitignored untracked forbidden files | `scan_secrets.py:368, 375, 401–419` | Synthetic tree probe: missed `.hidden_dir/credentials.dpapi`, `backups/leaked.dpapi`, `dist/nested_bad.dpapi`, `src/dist/x.session`; default skipped `src/ignored_leak.dpapi`, strict mode flagged it [VERIFIED, Linux] | No (logic is platform-independent pure Python) | **Yes** | Slightly **understated**: *any* path component named `dist` is pruned, not only nested `dist/` | Low in practice: ZIP builder plus ZIP scan and Git ignore rules are independent compensating controls, verified clean on Windows | **Accept as known limitation**; schedule hardening (scan `git ls-files` directly; CI uses `enforce_all_forbidden_files=True`) as a separately authorized maintenance task |
| **L-1** | Low | Link Manager GUI/DB defaults (`LINK_MANAGER_LOG_FILE` at `app.py:21,58`; `_DEFAULT_BACKUPS_DIR`, `INSTANCE_LOCK_FILE` at `tracking_db.py:25–26,43,187`) not globally patched | as cited | Lines confirmed [VERIFIED]. Existing tests inject `db_path`/`lock_file`; real `run_app()` tests pass explicit tmp lock and DB paths (e.g. `test_shutdown_race_and_resource_lifetime.py` ~L870) | 803 pass + baselines exact [WIN] | **Yes** | Accurate | Low: only a future test calling bare `run_app()`/`InstanceLock()` would touch real defaults | **Accept**; require explicit injection in C2.2.3-B+ tests |
| **L-2** | Low | Subprocess tests building a stripped `env={…}` must pass `UDEMY_DATA_DIR` | `conftest.py:61–62` | AST scan of all 15 subprocess `env=` calls: dict-literal envs set `UDEMY_DATA_DIR`; inheriting envs carry the conftest value [VERIFIED] | — | **Yes** | Accurate. Note: inheriting envs also carry `.env` credentials (N-1) | Low | **Accept** |
| **L-3** | Low | On POSIX, `scan_zip_archive()` does not treat `\` as a separator; uppercase and tracked-file cases untested | `scan_secrets.py:~504`, `build_distributable_zip.py:76`, `test_security.py:198–289` | Probe of 12 ZIP entries [VERIFIED, Linux]: caught `nested\secret.dpapi`, `sessions\a.session-wal`, `cfg\.credentials.lock`, `x\credentials.dpapi`; **missed `app\.env`** and dir entry `SUB\DIR.DPAPI\` | Not re-run; review's Windows probe [REPORT] | **Yes, narrow** | **Accurate as written.** The reconciliation report's "overstated" label is withdrawn: suffix rules mask most cases, but exact-name rules (`.env`) fail on POSIX | Minimal: Python's `zipfile` always writes `/`, project ZIPs never contain `\`, and the target platform is Windows | **Accept**; optional `replace("\\","/")` normalization and upper-case fixtures later |
| **N-1** (new) | **Medium** | — | `config/settings.py:46–83` (import-time `.env` load); `tests/conftest.py:31–173` (no `delenv`/value isolation) | Linux probe with synthetic `.env` (§8 #1) [VERIFIED]; Windows import probe shows `source=env_file`, process env has `TELEGRAM_API_ID` [WIN] | Import-time behavior yes; in-pytest effect inferred from the identical code path [INFERENCE] | **Yes** | Not covered by the readiness audit's F-223-1 list (paths only) or by the review | Real, in-use and publicly exposed credentials are present in every test process and in env-inheriting children; test results depend on the developer's `.env`. No network use found (no unmocked `TelegramClient`; several tests already `pop` these variables manually). The risk grows once C2.2.3-B adds authentication-service tests | **Must fix before C2.2.3-B** (separately authorized corrective task); not blocking acceptance of C2.2.3-A's specified scope |

---

## 10. Cross-Component Regression Results [WIN]

| Component | Evidence on Windows | Result |
|---|---|---|
| C1 Frozen dispatch | Group D + B include `test_phase7_3_component1_frozen_dispatch.py`; F3 `--run-scraper --test` exit 0 | No regression |
| C2.1 CLI/headless auth guard | `test_phase7_3_component2_1_auth_guard.py` + `test_incremental.py` in B and D | No regression |
| C2.2.1 DPAPI store | `…dpapi_and_auth_service.py` in B and C (includes the Windows-only `ctypes` tests that failed on Linux) | No regression |
| C2.2.2 precedence | `…configuration_precedence.py` in B and C; contract re-read (§8.1) | No regression; contract intact |
| Runtime behavior vs isolation | Isolation is test-only (`conftest.py` autouse); production modules unchanged by C2.2.3-A (its 6 files are tests, `.gitignore`, and 2 maintenance scripts). F1–F3 smoke and the import probe show normal runtime resolution | No interference |

---

## 11. Git Safety Verification [WIN + VERIFIED]

| Check | Result |
|---|---|
| Branch / HEAD | `phase-7.2` / `8c278b4…` before and after |
| Staged | None before and after |
| Working tree | Identical pre and post: 17 modified, 24 untracked. The run log is gitignored and not listed |
| Commits / pushes | None. `git ls-remote` today: old repo `main 23d2412…`, `phase-7.2 8c278b4…`; new repo `main a6c6a65…`, all unchanged from 2026-12-20. New-repo `daily.yml` last changed in commit `7937634` (2025-10-19) |
| Branch changes | None |
| GitHub Actions / history | Not touched |
| Report content | No credential values, hashes of credentials, session strings or secrets (exact-pattern check, §12) |

---

## 12. Postflight Hashes

The post-tests baseline result is in §4 [WIN]. The post-report re-verification on byte-exact copies, the Git state, and this report's own size and SHA-256 are recorded in the closing block below.

---

## 13. Limitations and Unresolved Risks

1. **Operator-executed run.** Windows commands were run by the operator from the supplied script. Integrity rests on the log and the console transcript, which agree line for line.
2. The original pre-2026-11-16 failure of the ghost test cannot be examined; pytest retains no traceback.
3. N-1's in-pytest effect on Windows is inferred from the identical code path plus the Windows import probe; no Windows probe *inside* pytest was run, since that would need a new test file.
4. L-3 and control #8 were not re-run on Windows by this audit; the review's Windows probe is relied on [REPORT].
5. Control #11 (symlinks) was not tested.
6. PySide6 version not captured.
7. Line-ending conversion (LF→CRLF) will occur at staging time. Hashes recorded here are of the LF working files.
8. Carried forward and outside C2.2.3-A scope: [Redacted for public archive: one security item]; unpinned Telethon; undeclared anyio; no `.venv`.

---

## 14. Final Acceptance Recommendation

**Verdict: ACCEPTED WITH DOCUMENTED LIMITATIONS.**

**Basis:**
- Every claimed C2.2.3-A result reproduced on the target Windows environment.
- The cached failure is explained as a ghost entry with high confidence.
- All artifact hashes match.
- Protected data was intact across 803 tests and all smoke checks.
- All four review findings are valid and none creates a path by which credentials or sessions would be committed or packaged.
- C2.2.3-A met the scope the readiness audit specified for F-223-1 (path bindings) and F-223-2 (exclusions).

**Documented limitations:** M-1, L-1, L-2, L-3 (accepted as known limitations) and **N-1**.

**Condition before C2.2.3-B:** N-1 must be resolved by a separately authorized corrective task. Its objective is to ensure test processes never hold data-root `.env` or OS credential values. One option is to stop the data-root `.env` and `TELEGRAM_*` variables from loading at import during tests, for example by setting `UDEMY_DATA_DIR` before any project import and removing `TELEGRAM_API_ID`/`TELEGRAM_API_HASH` from the environment. Add a regression test asserting their absence. Implementation choices are for that task.

**Recommended next bounded task:** "C2.2.3-A.1 — Credential-value test isolation (N-1)". Scope: `tests/conftest.py` (plus a root-level early hook if needed) and one new test. Acceptance: the full Windows suite passes; a probe shows no `TELEGRAM_*` values inside tests; baselines exact. This sits alongside the credential replacement task (SEC-1) from the reconciliation report. Doing SEC-1 first reduces the impact of N-1 but does not remove the need to fix it.

### 12.1 Closing verification (after writing this report) [VERIFIED]

| Check | Result |
|---|---|
| Protected baselines (5) | **5/5 EXACT**: sizes, SHA-256 and modification times identical to pre-flight |
| Git | `HEAD` → `phase-7.2` = `8c278b4…` = `origin/phase-7.2`; index unchanged (same bytes and mtime, 2026-12-07); `git diff --cached` vs HEAD **empty**; reflog unchanged since 2026-12-07; `.git/config` unchanged |
| Source / tests / configuration | Unchanged: the C2.2.3-A artifacts and related component files hash-identical to the reports (§3.1); modification times identical to the 2026-12-20 listing |
| Commits / pushes / remotes | None; both GitHub repositories' heads unchanged (§11) |
| Secrets in this report | Exact-value check against the exposed API ID and hash: **absent**; no session-like long tokens; no `.env` content |
| Files created by this task in the project folder | This report only. The operator-created `C2_2_3_A_WINDOWS_VALIDATION_RUN.log` is gitignored and may be deleted by the operator |

A report cannot contain its own final checksum. Its size and SHA-256 are given in the delivery message.

**Stop.** C2.2.3-B, credential replacement, repository migration and packaging have **not** been started.
