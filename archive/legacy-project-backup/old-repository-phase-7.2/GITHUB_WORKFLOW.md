# GitHub Publication & Continuity Workflow

**Repository:** `https://github.com/Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram`  
**Visibility:** Intentionally Public — strict secret, private-data, and path-sanitization hygiene is mandatory on every commit.  
**Protected Local Baselines:** `data/urls/udemy_links.txt`, `data/urls/latest_run_links.txt`, `data/checkpoints/seen_messages.json`, `data/state/opened_links.sqlite3`, `dist/udemy_coupon_scraper_hardened.zip`

---

## 1. Mandatory Per-Operation Publication Rule

**Do NOT accumulate multiple completed operations locally.** Every completed operation — including implementation, testing, documentation, audit, bug-fix, or milestone closure — MUST have its own separate, identifiable commit pushed and remotely verified before moving on.

### Required 14-Step Operation Checklist

1. **Record Starting State:** Capture current branch, `git rev-parse HEAD`, `git status --short`, and expected sizes/SHA-256 hashes of all five protected production baselines.
2. **Execute Only Authorized Scope:** Perform only the currently authorized operation without bundling unrelated refactors or next-phase work.
3. **Run Applicable Tests & Verification:** Execute focused tests, security tests, and/or full regression tests as appropriate; record exact counts, exit codes, and any failures.
4. **Inspect Complete Change List:** Review `git status` and every modified, added, or deleted path. Ensure no machine-specific paths (`<USER_PROFILE>`, local temp dirs, local drive paths) or private information leak into public files; sanitize publication copies while keeping original local evidence untouched in ignored backup/artifact storage.
5. **Verify Protected Baselines:** Recompute size and SHA-256 for all five protected production files and confirm exact invariance against opening values.
6. **Run Secret & Exclusion Scan:** Execute `py -3.12 scripts/maintenance/scan_secrets.py` and verify zero secrets, `.env`, `.session`, URL archives, checkpoints, SQLite databases, backups, or private logs exist in proposed staged files. If any secret or protected data appears, **stop immediately** — never bypass secret scanning or GitHub push protection.
7. **Stage Operation-Scoped Files Only:** Stage strictly the files belonging to that operation (`git add <paths>`).
8. **Review Staged Diff:** Inspect `git diff --cached --stat` and `git diff --cached` before committing.
9. **Commit Separately:** Create one clean commit with a descriptive subject explaining the exact completed operation.
10. **Push Safely:** Push to the active working branch (`git push origin <branch>`). **NEVER use `--force` or `--force-with-lease` to overwrite remote history, and NEVER push directly to `main` without review.**
11. **Verify Remote Commit:** Confirm `git ls-remote origin refs/heads/<branch>` and GitHub API commit metadata match the pushed commit SHA.
12. **Verify Remote File Accessibility:** Confirm all committed files appear in the remote commit/tree.
13. **Retrieve & Compare Important Deliverables:** Download key reports or source artifacts directly from GitHub (`https://raw.githubusercontent.com/.../<sha>/<path>`) into a temporary location outside the working tree and verify byte-for-byte / SHA-256 equality against the committed copy.
14. **Report in Chat:** Report Operation Name, Result (`PASS` / `PASS WITH LIMITATIONS` / `FAIL` / `BLOCKED`), files changed, tests executed, baseline status, GitHub URL, branch, commit SHA, remote verification result, retrieved file links, remaining limitations, and next operation.

---

## 2. Failure & Disconnected-Network Handling

- **Failed Operation:** Never commit a misleading success message. Publish a clearly labelled diagnostic/incident report commit only when it contains no secrets/private data and aids continuity.
- **GitHub Unavailable / Offline / Auth Error:**
  - Preserve all local commits and working tree state intact (do NOT `reset --hard`, discard, or delete work).
  - Explicitly report publication as **pending/failed** with the exact error reason.
  - Retry push and remote verification only after connectivity/authentication is restored.
- **Public Repository Safeguards:**
  - Never commit `.env`, `*.session`, `data/`, `sessions/`, `backups/`, `logs/`, `dist/`, legacy root files (`udemy_links.txt`, `seen_messages*.json`, `extractor.log`), or `scratch/`.
  - Keep `.gitignore` exclusions additive unless a change is explicitly audited and justified.

---

## 3. Session Continuity Startup Protocol

Future sessions MUST begin by:
1. Checking the latest remote branch & commit SHA (`git fetch origin`, `git status`, `git log`).
2. Reading `CONTINUITY.md` and relevant remote reports/source files from the verified commit.
3. Verifying the five protected local production baselines before editing any file.
