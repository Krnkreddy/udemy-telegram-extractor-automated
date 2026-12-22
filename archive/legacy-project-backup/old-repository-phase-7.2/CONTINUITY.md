# Project Continuity State

**Last Updated:** 2026-12-07  
**Repository URL:** `https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram`  
**Active Branch:** `phase-7.2` *(created cleanly from `origin/main` commit `23d2412927f77d0045bfdc440742d22cb8aedba0`)*  
**Base (`main`) Commit:** `23d2412927f77d0045bfdc440742d22cb8aedba0` *(preserved untouched; do not force-push)*  
**Latest Verified Commits on `phase-7.2` Prior to This Document:**
- `7cb6cbe661f99cecadfe246f775f9205d1cc0e96` — Phase 7.2 implementation, tests, sanitized architecture/audit reports, `.gitignore`, and `README.md`
- `67c47c9312f74df12d061b4674ebee90ac5835a0` — `GITHUB_WORKFLOW.md` (mandatory per-operation publication rules)
- `cfe92d7d58ed5504211bbb900fb202c1bdd5f133` — Initial `CONTINUITY.md` state record
- `0cab1436a1d8aeec5b6b96b509d49736ee1c56c9` — `LINK_MANAGER_PHASE7_2_INDEPENDENT_GITHUB_REVIEW_REPORT.md` (Independent GitHub Review Verdict: **`PASS`**)
- `6b8d27370c66bee1e5a7150b8d2582b1f088c5ca` — `CONTINUITY.md` updated after Phase 7.2 review acceptance
- `7b8efc19ae3450a2511eca6ebf0ccf75c1096916` — `LINK_MANAGER_PHASE7_3_READINESS_AUDIT_REPORT.md` (Read-Only Pre-Implementation Audit; Phase 7.3 NOT started)

---

## 1. Completed Milestones

- **Phases 1 – 4:** Hardened Telegram Udemy coupon scraper (`src/udemy_scraper/`), two-file storage (`udemy_links.txt` + `latest_run_links.txt`), checkpoint v2, gap recovery, backups, initial Desktop Link Manager (`src/udemy_link_manager/`).
- **Phase 5 (Milestones M1–M5 + Closure):** Read-only SQLite Analytics Dashboard (`AnalyticsService`), telemetry charts, CSV ZIP / JSON / PDF exports, cross-format reconciliation.
- **Phase 6 (6.1–6.6, CAND-05..CAND-09, Accepted):** Runtime single-instance `.oslock` hardening, process lifetime safety, numeric sorting & bulk unskip, `ScraperFileWatcher`, in-app `ScraperRunner` (`QProcess`), browser selection preferences (`PreferencesDialog`), and Analytics custom date-range filtering.
- **Phase 7.1 (Deployment Requirements & Architecture Audit):** Completed read-only deployment readiness audit identifying path, subprocess, first-auth, config, and packaging gaps.
- **Phase 7.2 (Runtime Path Externalization & Config/Logging Hardening):** Implemented `src/udemy_common/` (`paths.py`, `env_config.py`, `logging_utils.py`), unified scraper/Link Manager writable paths, safe API ID placeholder handling, explicit CWD-independent `.env` loading, lazy rotating secret-redacting logging, `QStandardPaths.DocumentsLocation` export defaults, SQLite schema-downgrade guard (`DatabaseSchemaDowngradeError`), and test isolation.

---

## 2. Current Implementation State

- **Runtime Path Precedence:** `UDEMY_DATA_DIR` (`env_override`) > adjacent `portable.flag` (`portable`) > frozen/installed mode (`%LOCALAPPDATA%\UdemyLinkManager`, `installed`) > editable source checkout (`source_dev`).
- **Verification Recorded in Phase 7.2 Report:** `60/60` focused tests passed, `732/732` full repository pytest run passed (after an earlier `731/732` load-timing flake on pre-existing Phase 6.4 `test_scenario_d` which passed `5/5` standalone), `25/25` CLI self-tests passed (`main.py --test`), `open_link_manager.py --test` passed, and `scan_secrets.py` reported `0` findings.
- **Independent GitHub-Hosted Phase 7.2 Review:** **COMPLETED — Verdict `PASS`** (see `LINK_MANAGER_PHASE7_2_INDEPENDENT_GITHUB_REVIEW_REPORT.md`, commit `0cab1436a1d8aeec5b6b96b509d49736ee1c56c9`; independently re-verified `60/60` focused tests, `25/25` CLI self-tests, GUI offline test, `5/5` production baselines, and `0` secret scan findings across `350` files + `121` ZIP entries).

---

## 3. Outstanding Issues & Next Planned Milestone

- **Next Planned Milestone:** **Phase 7.3 — Frozen Scraper Subprocess & Interactive First-Authentication Onboarding** *(Read-Only Readiness Audit completed at `7b8efc19ae3450a2511eca6ebf0ccf75c1096916`; implementation NOT authorized)*
  - Recommended dispatch: unified `open_link_manager.py` / `.exe` early `--run-scraper` subcommand strictly **before** importing `udemy_link_manager.app` / `PySide6` / `InstanceLock`, preserving source-mode `[sys.executable, PROJECT_ROOT / "main.py"]`.
  - Recommended auth: zero-stdin GUI `TelegramAuthDialog` + isolated `QThread` async `TelegramAuthController` (`send_code_request` / `sign_in` / 2FA `SessionPasswordNeededError`), paired with fail-fast `TelegramAuthenticationRequiredError` in headless `ScraperRunner` (`closeWriteChannel()`), preventing `EOFError` and preventing pre-run backups/truncation before auth check.
  - Empirically identified Windows pipe risk: `QProcess` clean pipes default to `cp1252` and crash on Unicode box-drawing characters (`═`, `…`), requiring `PYTHONUTF8=1`/`PYTHONIOENCODING=utf-8` + `reconfigure(encoding="utf-8")` at `--run-scraper` boot.
  - Maintain strict separation from Phase 7.4/7.5 packaging (`PyInstaller`, Inno Setup/WiX, signing, ZIP release) until explicitly authorized.
- **Pre-existing Intermittent Test Note:** Phase 6.4 `test_scenario_d_failures_secrets_large_output_and_post_failure_recovery` has an exit-time stdout-vs-stderr flush ordering sensitivity inside its `400`-line bounded deque when CPU load is high.
- **Phase 7.2 Non-Blocking Hardening Observations:** `TrackingDatabase.restore_database()` uses `?mode=ro` (no `&immutable=1` fallback for WAL-marked backups on read-only media) and `app.py` checks `db.db_path == TRACKING_DB_FILE` without `.resolve()`; neither blocks Phase 7.2 acceptance.
- **Dev Utility Fallbacks:** Legacy dev CLI utilities in `scripts/` retain read-only fallback probes for legacy root filenames after checking resolved `OUTPUT_FILE` / `SESSION_NAME`.

---

## 4. Protected Production Data & Public Repository Rules

Never commit, delete, overwrite, or expose:
- `data/urls/udemy_links.txt` (`661,634` B, SHA-256 `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B`)
- `data/urls/latest_run_links.txt` (`0` B, SHA-256 `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855`)
- `data/checkpoints/seen_messages.json` (`129,853` B, SHA-256 `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE`)
- `data/state/opened_links.sqlite3` (`106,496` B, SHA-256 `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C`)
- `dist/udemy_coupon_scraper_hardened.zip` (`299,041` B, SHA-256 `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4`)
- Local `.env`, `*.session`, `sessions/`, `backups/`, `logs/`, `scratch/`, or unsanitized host paths.

---

## 5. Authorization Boundaries

- Repository `Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram` intentionally remains **PUBLIC**.
- Follow `GITHUB_WORKFLOW.md` for every completed operation: secret scan, staged diff review, separate commit, safe push to active branch (`NEVER --force`, `NEVER direct push to main`), remote SHA verification, and deliverable retrieval comparison.
- Do NOT implement Phase 7.3 or packaging/deployment until explicit user authorization is given for Phase 7.3 after reviewing `LINK_MANAGER_PHASE7_3_READINESS_AUDIT_REPORT.md`. *(Phase 7.2 independent review: `0cab1436a1d8aeec5b6b96b509d49736ee1c56c9`; Phase 7.3 read-only audit: `7b8efc19ae3450a2511eca6ebf0ccf75c1096916`.)*

---

## 6. Key Report & Reference Paths

- Workflow Policy: `GITHUB_WORKFLOW.md`
- Phase 7.1 Audit Report: `LINK_MANAGER_PHASE7_1_DEPLOYMENT_REQUIREMENTS_AND_ARCHITECTURE_AUDIT_REPORT.md`
- Phase 7.2 Implementation Report: `LINK_MANAGER_PHASE7_2_RUNTIME_PATH_EXTERNALIZATION_AND_CONFIG_LOGGING_REPORT.md`
- Phase 7.2 Independent GitHub Review: `LINK_MANAGER_PHASE7_2_INDEPENDENT_GITHUB_REVIEW_REPORT.md`
- Phase 7.3 Pre-Implementation Audit: `LINK_MANAGER_PHASE7_3_READINESS_AUDIT_REPORT.md`
- Phase 6 Closure Audit: `LINK_MANAGER_PHASE6_FINAL_INTEGRATION_AND_CLOSURE_AUDIT_REPORT.md`
- Phase 5 Architecture & Closure: `LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md`, `LINK_MANAGER_PHASE5_FINAL_CLOSURE_AND_HANDOVER_AUDIT.md`
- Documentation Index: `README.md`, `docs/PROJECT_STRUCTURE.md`, `docs/CONFIGURATION.md`, `docs/INSTALLATION.md`
