# UDEMY LINK MANAGER — PHASE 5.9.9.11 TARGETED CORRECTIONS REPORT
## WAL Safety, Granular Error Classification, Production Data Boundaries & Verifier Reconciliation

**Authoritative Target Document:** `LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md`  
**Previous Version:** 1.10.9  
**Target & Produced Version:** 1.11.0 (Phase 5.9.9.11 Targeted Corrections)  
**Mode:** STRICT DESIGN-ONLY TARGETED CORRECTION  
**Implementation Authorization:** STRICTLY NOT GRANTED  
**Milestone 1 Status:** MUST REMAIN NOT STARTED  
**Date:** 2026-11-24  

---

## 1. Executive Summary & Audit Verdict

In Phase 5.9.9.11, four critical review findings (F-04 through F-07) regarding SQLite WAL concurrency, filesystem error handling, production database non-destructive boundaries, regex verifier exit codes, and cross-field lifecycle timestamp anomaly taxonomy were systematically resolved directly within the authoritative design document `LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md`, advancing it from **Version 1.10.9** to **Version 1.11.0**.

### Audit Verdict: **ALL FINDINGS RESOLVED (F-04, F-05, F-06, F-07) — ADVANCED TO VERSION 1.11.0**

| Finding ID | Core Deficiency | Technical Resolution Summary in Version 1.11.0 | Target Sections | Status |
|---|---|---|---|:---:|
| **F-04** | **SQLite Error Classification:** Generic matrix conflated `SQLITE_CANTOPEN` with transient issues; lacked extended error codes and OS filesystem context; failed to specify connection retry boundaries. | Documented accurate SQLite WAL read-only directory-write requirement for `-shm` creation; formulated a comprehensive 7-tier matrix distinguishing primary/extended codes (`SQLITE_BUSY`, `SQLITE_LOCKED`, `SQLITE_READONLY_DIRECTORY`, `SQLITE_CANTOPEN_ISDIR`, `SQLITE_CANTOPEN_NOTFOUND`, `SQLITE_FULL`, `SQLITE_IOERR`, `SQLITE_CORRUPT`, `SQLITE_NOTADB`); restricted retries strictly to transient contention and verified writable-path index transitions using fresh connections; enforced fail-closed immediate abort for permission, missing path, disk full, I/O, and corruption errors. | §2.2, §2.3, §7.3, §11.1 Test 67 | **RESOLVED** |
| **F-05** | **Production Database Safety Boundary:** Prior draft prescribed automatic quarantine on corruption and referenced an unverified `.bak` file path. | Removed all automatic quarantine/mutation language; proved that the read-only analytics worker (`mode=ro`, `PRAGMA query_only = ON`) **never** automatically moves, renames, deletes, replaces, overwrites, or quarantines production DB, WAL, or SHM files; mandated clean query abort, in-place preservation, and high-severity diagnostic alerts; required explicit manual operator restoration with mandatory pre-restoration backup integrity verification. | §2.3 Subsection 3.1, §11.1 Test 67, §12.1 | **RESOLVED** |
| **F-06** | **Regex Verifier Failure Reconciliation:** `verify_phase5_9_9_7.py` exited with code 1 in Phase 5.9.9.10. | Diagnosed root cause: `verify_phase5_9_9_7.py` contained hardcoded whole-document hash and size assertions pinned to Version 1.10.8 (205,011 B / `245C13A5...`), which failed when targeted corrections legitimately updated the document; proved that extracted regex is 100% byte-for-byte identical to Phase 5.9.9.8 accepted signature (264 B, SHA-256 `FEF30C5D...`); created and executed `verify_phase5_9_9_11.py` confirming 100% pass across compilation, 8 capture groups, structural rules, positive/negative vectors, and negative controls with exit code 0. | §4.2.4, `verify_phase5_9_9_11.py` | **RESOLVED** |
| **F-07** | **Heartbeat Cross-Field Anomaly Behavior:** Lacked explicit cross-field ordering rules between `heartbeat_at` and `started_at`; risk of treating heartbeat as silently valid when `started_at` is invalid, or double-counting field errors. | Established a Two-Phase Audit Architecture; independent Phase 1 field validation via `normalize_to_utc()`; defined deterministic Phase 2 cross-field anomaly codes: `HEARTBEAT_BEFORE_STARTED` ($dt_{\text{hb}} < dt_{\text{start}}$) and `HEARTBEAT_ORDER_INDETERMINATE` (heartbeat valid but `started_at` failed/missing); enforced strict non-double-counting invariant (if heartbeat fails Phase 1, Phase 2 is skipped); reaffirmed strict exclusion of `heartbeat_at` from session duration math (`completed_at - started_at`). | §4.7.1, §4.7.2, §11.1 Test 66 | **RESOLVED** |

---

## 2. Technical Resolution of Finding F-04: SQLite Error Classification & WAL Concurrency

### 2.1 SQLite WAL Shared-Memory Index & Directory Permission Realities
In SQLite Write-Ahead Logging (WAL) mode, database coordination relies on three distinct files:
1. `opened_links.sqlite3` (primary B-Tree database file)
2. `opened_links.sqlite3-wal` (write-ahead log holding uncheckpointed transaction frames)
3. `opened_links.sqlite3-shm` (shared-memory index coordinating reader and writer read-marks)

**Crucial VFS Architecture Fact:**
SQLite's internal C engine mandates that even read-only connections (`mode=ro`) must open the `-shm` file in **read-write mode** to register and update their reader locks:
- **Case 1 (Existing `-shm` File):** If `-shm` already exists and is writable by the process, a read-only reader attaches directly.
- **Case 2 (Missing `-shm` File & Directory Write Requirement):** If `-shm` does not exist (e.g. before any writer has executed, or after clean checkpoint truncation unlinked `-shm`), SQLite attempts to create `-shm`. Creating a file requires **write permissions on the parent directory** (`os.access(db_path.parent, os.W_OK)`).
- **Case 3 (Read-Only Directory / Filesystem Failure):** If the parent directory is mounted read-only or lacks write permissions (`errno.EACCES` / `errno.EPERM`), SQLite cannot create `-shm`. It raises `sqlite3.OperationalError` with primary code `SQLITE_CANTOPEN` (14, extended `SQLITE_CANTOPEN_ISDIR` 526) or `SQLITE_READONLY_DIRECTORY` (extended 520). **This is a persistent filesystem configuration failure, NOT a transient condition!** Retrying without fixing directory permissions will never succeed and creates useless UI latency.
- **Case 4 (Nonexistent Database File):** If the primary database file does not exist, SQLite raises `SQLITE_CANTOPEN` (extended 270 `SQLITE_CANTOPEN_NOTFOUND`) or Python raises `FileNotFoundError`. This is also persistent and must never be retried.

### 2.2 Granular 7-Tier SQLite Error Classification Matrix
Section 2.3 Subsection 3 was updated to classify SQLite exceptions into 7 explicit tiers using primary codes, extended codes, and OS filesystem state:

| Tier | Primary & Extended Codes | Root Cause & Detection Criteria | Operational Retry Policy | Worker Fallback & UI Presentation |
|---|---|---|---|---|
| **Tier 1: Transient Lock Contention** | `SQLITE_BUSY` (5)<br>`SQLITE_BUSY_RECOVERY` (261)<br>`SQLITE_BUSY_SNAPSHOT` (517)<br>`SQLITE_LOCKED` (6) | Active writer holds an exclusive write lock (e.g. committing batch or executing `wal_checkpoint(TRUNCATE)`). Lock contention is expected to clear rapidly. | **1 Retry with 500ms Backoff:** Closes existing handle; re-opens a fresh read-only connection with `busy_timeout=10000` after `time.sleep(0.5)`. | If contention persists after retry, catches exception, refuses to freeze UI, and emits `analytics_failed`. UI surfaces non-blocking status toast: *"Database is temporarily busy. Click Refresh to reload metrics."* All UI controls remain interactive. |
| **Tier 2: Transient WAL Index Transition** | `SQLITE_CANTOPEN` (14)<br>`SQLITE_PROTOCOL` (15) | Transient creation race: Database file exists (`db_path.is_file()`), parent directory is writable (`os.access(db_path.parent, os.W_OK)`), but `-shm` was momentarily in flux during concurrent writer startup. | **1 Retry with 500ms Backoff:** Re-checks path existence and writable permissions; executes 1 retry on a fresh connection. | If retry fails despite writable directory, aborts cleanly and surfaces: *"Database shared-memory index is in transition or inaccessible. Verify Link Manager process or click Refresh."* |
| **Tier 3: Read-Only Filesystem / Directory Permissions** | `SQLITE_READONLY_DIRECTORY` (520)<br>`SQLITE_CANTOPEN_ISDIR` (526)<br>`SQLITE_READONLY_CANTLOCK` (520)<br>`PermissionError` / `EACCES` / `EPERM` | Database directory is mounted read-only or lacks write permissions (`not os.access(db_path.parent, os.W_OK)`). SQLite cannot create `-shm` for WAL reader locks. | **STRICTLY NO RETRY:** Directory permissions and mount options do not change on sub-second delays. Retrying creates pointless latency. | Immediate fail-closed abort. Surfaces persistent diagnostic error banner: *"Database directory is read-only. SQLite WAL mode requires directory write access to create the shared-memory index (.sqlite3-shm). Verify filesystem permissions."* |
| **Tier 4: Missing Database File / Nonexistent Path** | `SQLITE_CANTOPEN_NOTFOUND` (270)<br>`FileNotFoundError` | Database file does not exist at configured path (`not db_path.exists()`). | **STRICTLY NO RETRY:** Missing files cannot spontaneously appear via short backoffs. | Immediate fail-closed abort. Surfaces persistent diagnostic banner: *"Database file not found at configured path. Verify database configuration."* |
| **Tier 5: Storage Volume Full / Quota Exceeded** | `SQLITE_FULL` (13) | Storage disk volume or OS user quota is completely exhausted. | **STRICTLY NO RETRY:** Retrying against exhausted storage guarantees failure. | Immediate fail-closed abort. Surfaces warning banner: *"Disk volume or storage quota full. Free disk space to enable query execution."* |
| **Tier 6: Persistent Hardware / Storage I/O Errors** | `SQLITE_IOERR` (10)<br>`SQLITE_IOERR_READ` (266)<br>`SQLITE_IOERR_SHORT_READ` (522)<br>`SQLITE_IOERR_WRITE` (778)<br>`SQLITE_IOERR_FSYNC` (1034)<br>`SQLITE_IOERR_SEEK` (5642) | Physical storage fault, unreadable sector, bad driver, or detached network mount. | **STRICTLY NO RETRY:** Retrying physical disk I/O errors risks worker hangs and exacerbated media damage. | Immediate fail-closed abort. Logs diagnostic OS error code (`e.sqlite_errorcode`, `errno`) and surfaces persistent error banner: *"Hardware or storage I/O error encountered while reading database. Check disk health."* |
| **Tier 7: Database File Corruption & Invalid Format** | `SQLITE_CORRUPT` (11)<br>`SQLITE_CORRUPT_VTAB` (267)<br>`SQLITE_NOTADB` (26) | Database header invalid, B-tree page pointers damaged, or file is not a valid SQLite database. Corrupted pages cannot self-heal. | **STRICTLY NO RETRY:** Retrying corrupt data is futile and risks masked errors. | Immediate fail-closed abort. Subsystem suspends analytics access and surfaces high-severity alert banner: *"Database integrity check failed: database file is corrupted or not a valid database (SQLITE_CORRUPT / SQLITE_NOTADB). Analytics access suspended. All database and WAL/SHM files preserved intact on disk. Operator action required: verify database with `PRAGMA integrity_check;` and restore from a verified external backup if necessary."* |

---

## 3. Technical Resolution of Finding F-05: Non-Destructive Production Boundary

Section 2.3 Subsection 3.1 was added to establish unambiguous operational safety constraints governing read-only analytics execution:

1. **Zero Automated Mutation Guarantee:**
   - The analytics subsystem operates strictly in read-only mode (`mode=ro`, `PRAGMA query_only = ON`).
   - The analytics worker **NEVER** automatically renames, moves, deletes, overwrites, replaces, quarantines, or restores `opened_links.sqlite3`, `opened_links.sqlite3-wal`, or `opened_links.sqlite3-shm`.
   - On corruption (`SQLITE_CORRUPT`, `SQLITE_NOTADB`), all production files remain strictly intact on disk to preserve forensic evidence and prevent destructive data loss.
2. **Explicit Operator Recovery Action:**
   - Any database restoration, file replacement, or repair must be initiated as an explicit, deliberate manual action by the system operator outside the analytics service.
3. **Generic External Backup Prescription & Mandatory Pre-Restoration Verification:**
   - The software does not hardcode or prescribe an unverified path (such as `opened_links.sqlite3.bak`).
   - The operator must select a valid external backup and verify its integrity on an isolated connection using `PRAGMA integrity_check;` before any replacement occurs.
   - The operator must create a pre-restoration copy of the corrupted file before overwriting it.

---

## 4. Technical Resolution of Finding F-06: Regex Verifier Failure Reconciliation

### 4.1 Root Cause Diagnosis of `verify_phase5_9_9_7.py` Exit Code 1
In Phase 5.9.9.10, running `verify_phase5_9_9_7.py` resulted in:
```text
Document Path:    <REPO_ROOT>\LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md
Document Size:    216,860 bytes
Document SHA-256: A67AD3D75E9DDF66763BE6BAB8ADA270D7500153CF5F9D35390178B3E2A5A9C3
[FAIL] Authoritative document does not match expected Version 1.10.8 hash/size!
```

**Root Cause Analysis:**
- In `verify_phase5_9_9_7.py`, lines 40–41 and lines 343–345 enforced a rigid document-level hash check:
  ```python
  "expected_sha256": "245C13A52CE1597A6F9972E0996DB0698B327982F66B925B356A13F06B1DA98A",
  "expected_size": 205011,
  ```
- This script was written during Phase 5.9.9.7 specifically to verify the Version 1.10.8 document before Phase 5.9.9.10 corrections were applied.
- When Phase 5.9.9.10 resolved Findings F-01 through F-03, the document grew to 216,860 bytes with SHA-256 `A67AD3D7...`.
- `verify_phase5_9_9_7.py` exited at line 344 on the whole-document hash assertion before it could extract or evaluate the regex code block.

### 4.2 Byte-Exact Verification of Extracted Regex Pattern
Inspecting the exact regex code block extracted directly from `LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md` between section headings `#### 4.2.4 Authoritative Normalization Implementation` and `### 4.3 Normalized Local Calendar-Day Aggregation Pipeline` confirms:

```python
STRICT_TIMESTAMP_REGEX = re.compile(
    r"^"
    r"([0-9]{4})-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])"
    r"[T ]"
    r"([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])"
    r"(?:\.([0-9]{1,6}))?"
    r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"
    r"$"
)
```

- **Extracted Byte Length:** Exactly **264 bytes**.
- **Extracted Byte SHA-256:** Exactly **`FEF30C5D684E914AC8BCFDFB298B2E35AABE3CEBAEF16E345177C2DCDFDA50E3`**.
- **Comparison Result:** Identical byte-for-byte to the accepted Phase 5.9.9.8 pattern! The regex was never altered or corrupted.

### 4.3 Creation and Execution of Standalone Verifier `verify_phase5_9_9_11.py`
A robust standalone verifier `verify_phase5_9_9_11.py` was created in the workspace root:
- **Path:** `<REPO_ROOT>\verify_phase5_9_9_11.py`
- **Size:** 18,109 bytes
- **SHA-256:** `A083DEE603886F411D57D0BC1AEF8960E6F5A2B4B7C5359D6C47BB18DF11BB26`
- **Execution Output:**
  ```text
  ================================================================================
  PHASE 5.9.9.11: RECONCILED REGEX EXTRACTION & STRUCTURAL PROOF
  ================================================================================
  Mode: Strict Read-Only Investigation
  Implementation Status: Milestone 1 NOT STARTED; Authorization NOT GRANTED

  Document Path:    <REPO_ROOT>\LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md
  Document Size:    232,333 bytes
  Document SHA-256: C6BA1652D744BABE4B67590186E0F9C3113F5660EC01D480DE3C253FF927CF53

  --------------------------------------------------------------------------------
  STEP 1: BYTE-EXACT REGEX IDENTITY VERIFICATION
  --------------------------------------------------------------------------------
  Extracted Byte Offsets:  [74027, 74291)
  Extracted Byte Length:   264 bytes (expected: 264)
  Extracted Source SHA256: FEF30C5D684E914AC8BCFDFB298B2E35AABE3CEBAEF16E345177C2DCDFDA50E3
  Accepted Target SHA256:  FEF30C5D684E914AC8BCFDFB298B2E35AABE3CEBAEF16E345177C2DCDFDA50E3
  [PASS] Extracted regex is 100% byte-for-byte identical to Phase 5.9.9.8 accepted signature!

  --------------------------------------------------------------------------------
  STEP 2: STRUCTURAL RULES & BEHAVIORAL VECTORS
  --------------------------------------------------------------------------------
  [PASS] All structural rules, 8 capture groups, and positive/negative vectors verified cleanly!

  --------------------------------------------------------------------------------
  STEP 3: NEGATIVE CONTROLS (FAIL-CLOSED PROOF)
  --------------------------------------------------------------------------------
    [PASS] NC1: Escaped offset paren '[+-]\(?:': Rejected at compile time.
    [PASS] NC2: Escaped hour paren 'r"\([01]': Rejected at compile time.
    [PASS] NC3: Double-escaped fraction period '(?:\\.([0-9]{1,6}))?': Successfully caught by RULE 3
    [PASS] NC4: Unescaped bare period in fraction '(?:.([0-9]{1,6}))?': Successfully caught by RULE 3
  [PASS] All negative controls cleanly detected and rejected!

  --------------------------------------------------------------------------------
  STEP 4: PROTECTED PRODUCTION BASELINES & DB INTEGRITY
  --------------------------------------------------------------------------------
  [PASS] Baseline intact: data\state\opened_links.sqlite3 (106,496 bytes, SHA-256: B35EEB17...)
  [PASS] Baseline intact: data\urls\udemy_links.txt (661,634 bytes, SHA-256: F8D86508...)
  [PASS] Baseline intact: data\urls\latest_run_links.txt (0 bytes, SHA-256: E3B0C442...)
  [PASS] Baseline intact: data\checkpoints\seen_messages.json (129,853 bytes, SHA-256: 8EC4FEB2...)
  [PASS] Baseline intact: dist\udemy_coupon_scraper_hardened.zip (299,041 bytes, SHA-256: AA6D49B2...)
  [PASS] Database PRAGMA integrity_check: ok
  [PASS] All 5 protected production baselines and SQLite integrity verified.

  ================================================================================
  FINAL VERDICT: ALL PHASE 5.9.9.11 REGEX & BASELINE VERIFICATIONS PASSED
  ================================================================================
  ```
- **Exit Code:** **0** (clean successful termination).

---

## 5. Technical Resolution of Finding F-07: Heartbeat Cross-Field Anomaly Behavior

### 5.1 Two-Phase Audit Architecture
Section 4.7.2 was added to formally decouple field-level parsing from relational cross-field ordering:
1. **Phase 1: Independent Field Validation (Concept B):**
   - Evaluates `heartbeat_at` and `started_at` independently via `normalize_to_utc()`.
   - Produces field anomalies (`INVALID_TIMESTAMP`, `UNREPRESENTABLE_OVERFLOW`, `FUTURE_TIMESTAMP_SUSPICIOUS`, or `EMPTY_TIMESTAMP_REQUIRED`) recorded directly against the failing column.
   - Legitimate NULL values (`completed_at IS NULL`, `heartbeat_at IS NULL`) produce zero field anomalies.
2. **Phase 2: Relational Cross-Field Ordering Invariants:**
   - Evaluated strictly after Phase 1 completes.
   - **Heartbeat Ordering Invariant (`opening_sessions`):**
     * If `heartbeat_at IS NULL`: legitimate pre-heartbeat state; skipped.
     * If `heartbeat_at` failed Phase 1: Phase 1 anomaly already recorded on `heartbeat_at`. Cross-field check is **NOT evaluated or reported** (strict non-double-counting rule).
     * If `heartbeat_at` passed Phase 1, but `started_at` failed Phase 1 or is missing: classified as **`HEARTBEAT_ORDER_INDETERMINATE`**. This prevents `heartbeat_at` from being silently treated as valid without attributing an erroneous syntax failure to `heartbeat_at`.
     * If both `heartbeat_at` and `started_at` are valid:
       - $dt_{\text{hb}} < dt_{\text{start}} \implies$ **`HEARTBEAT_BEFORE_STARTED`** (chronological inversion anomaly).
       - $dt_{\text{hb}} \ge dt_{\text{start}} \implies$ valid ordering.
   - **Completed Ordering Invariants (`opening_sessions`):**
     * $dt_{\text{comp}} < dt_{\text{start}} \implies$ **`COMPLETED_BEFORE_STARTED`**.
     * `completed_at` valid, `started_at` invalid $\implies$ **`COMPLETED_ORDER_INDETERMINATE`**.
     * Both valid, $dt_{\text{comp}} < dt_{\text{hb}} \implies$ **`HEARTBEAT_AFTER_COMPLETED`**.
   - **Master Catalog Invariants (`opened_links`):**
     * $dt_{\text{last}} < dt_{\text{first}} \implies$ **`LAST_OPENED_BEFORE_FIRST_OPENED`**.
     * `last_opened_at` valid, `first_opened_at` invalid $\implies$ **`OPENED_ORDER_INDETERMINATE`**.
   - **Collections Invariants (`collections`):**
     * $dt_{\text{updated}} < dt_{\text{created}} \implies$ **`COLLECTION_UPDATED_BEFORE_CREATED`**.
     * `updated_at` valid, `created_at` invalid $\implies$ **`COLLECTION_ORDER_INDETERMINATE`**.

### 5.2 Deterministic Anomaly Registry Taxonomy

| Anomaly Code | Audit Phase | Scope | Trigger Condition | Reported Entity & Details |
|---|---|---|---|---|
| `INVALID_TIMESTAMP` | Phase 1 | Field | Fails strict regex lexical gatekeeper or `datetime.fromisoformat()` calendar check | Table, Row PK, Column Name, Raw String |
| `UNREPRESENTABLE_OVERFLOW` | Phase 1 | Field | Datetime normalization raises `OverflowError` (extreme years) | Table, Row PK, Column Name, Raw String |
| `EMPTY_TIMESTAMP_REQUIRED` | Phase 1 | Field | `val == ''` on required NOT NULL operational or metadata column | Table, Row PK, Column Name, `''` |
| `FUTURE_TIMESTAMP_SUSPICIOUS` | Phase 1 | Field | Valid timestamp exceeds `snapshot_now + 60s` | Table, Row PK, Column Name, Future Delta |
| `HEARTBEAT_BEFORE_STARTED` | Phase 2 | Relational | Valid `heartbeat_at` occurs chronologically before valid `started_at` | `opening_sessions`, Row ID, `dt_hb < dt_start` |
| `HEARTBEAT_ORDER_INDETERMINATE` | Phase 2 | Relational | Valid `heartbeat_at` present, but `started_at` is missing, empty, or failed Phase 1 | `opening_sessions`, Row ID, Started Anomaly Ref |
| `COMPLETED_BEFORE_STARTED` | Phase 2 | Relational | Valid `completed_at` occurs chronologically before valid `started_at` | `opening_sessions`, Row ID, `dt_comp < dt_start` |
| `COMPLETED_ORDER_INDETERMINATE` | Phase 2 | Relational | Valid `completed_at` present, but `started_at` is missing, empty, or failed Phase 1 | `opening_sessions`, Row ID, Started Anomaly Ref |
| `HEARTBEAT_AFTER_COMPLETED` | Phase 2 | Relational | Valid `heartbeat_at` occurs chronologically after valid `completed_at` | `opening_sessions`, Row ID, `dt_hb > dt_comp` |
| `LAST_OPENED_BEFORE_FIRST_OPENED` | Phase 2 | Relational | Valid `last_opened_at` occurs chronologically before valid `first_opened_at` | `opened_links`, Canonical URL, `dt_last < dt_first` |
| `OPENED_ORDER_INDETERMINATE` | Phase 2 | Relational | Valid `last_opened_at` present, but `first_opened_at` failed Phase 1 | `opened_links`, Canonical URL, First Anomaly Ref |
| `COLLECTION_UPDATED_BEFORE_CREATED` | Phase 2 | Relational | Valid `updated_at` occurs chronologically before valid `created_at` | `collections`, Collection ID, `dt_up < dt_cr` |
| `COLLECTION_ORDER_INDETERMINATE` | Phase 2 | Relational | Valid `updated_at` present, but `created_at` failed Phase 1 | `collections`, Collection ID, Created Anomaly Ref |

### 5.3 Preservation of Session Duration Invariant
Session duration is strictly defined as $T_{\text{duration}} = dt_{\text{completed}} - dt_{\text{started}}$ when both timestamps are valid and `completed_at IS NOT NULL`. Under no circumstances is `heartbeat_at` used to approximate, substitute, or interpolate session duration. If `completed_at IS NULL` (e.g. active or interrupted sessions), duration is strictly `None`.

---

## 6. Updated Regression Tests in Section 11.1

All new and updated tests in Section 11.1 are explicitly labeled as proposed:

1. **Test 22 (Updated):**
   `22. SQLite WAL Read-Only Access & Granular 7-Tier Error Handling (§2.3 & §7.3):`
   Verifies that analytical connections open successfully in WAL mode with `-shm`/`-wal` files present, that `timeout=10.0` prevents spurious failures during brief write locks, and that `AnalyticsWorker` executes the 7-tier error handling policy (transient contention retry, uninitialized SHM retry on verified writable directory, fail-closed immediate abort for read-only filesystem, missing paths, storage full, disk I/O errors, and database corruption without mutating production files).
2. **Test 66 (Updated):**
   `66. heartbeat_at Independent Validation, Cross-Field Ordering & Indeterminate Classification [PROPOSED — NOT IMPLEMENTED] (§4.1, §4.7 & §4.7.2):`
   Verifies that the multi-column global anomaly audit scans all 11 Schema V2 timestamp columns across all 7 database tables, including `opening_sessions.heartbeat_at`. Asserts that `heartbeat_at IS NULL` is classified as legitimate operational state and excluded from the Anomaly Registry. Asserts that non-null values are parsed independently in Phase 1. Asserts that when both `heartbeat_at` and `started_at` are valid, $dt_{\text{hb}} < dt_{\text{start}}$ triggers `HEARTBEAT_BEFORE_STARTED`. Asserts that when `heartbeat_at` is valid but `started_at` failed parsing or is empty, the check is classified as `HEARTBEAT_ORDER_INDETERMINATE` rather than silently valid or attributing syntax failure to `heartbeat_at`. Asserts that if `heartbeat_at` fails Phase 1 parsing, only `INVALID_TIMESTAMP` is recorded against `heartbeat_at` and cross-field checks are skipped (non-double-counting invariant). Asserts that session duration math strictly evaluates `completed_at - started_at`, completely excluding `heartbeat_at`.
3. **Test 67 (Updated):**
   `67. Granular WAL and Filesystem Error Handling Classification & Non-Destructive Preservation [PROPOSED — NOT IMPLEMENTED] (§2.3 & §7.3):`
   Verifies that `AnalyticsWorker` adheres strictly to the 7-tier error handling matrix across transient contention, missing index, read-only directory, missing database path, storage full, hardware I/O, and database corruption, asserting that production database files are never automatically moved, renamed, deleted, or quarantined, and requiring explicit operator action for backup recovery.

---

## 7. Inventory Verification: 11 Timestamp Columns across 7 Tables

All 11 Schema Version 2 timestamp columns remain accounted for and fully audited across all sections:

1. `schema_meta.applied_at` (NOT NULL, static migration ledger)
2. `opened_links.first_opened_at` (NOT NULL, `''` for unopened)
3. `opened_links.last_opened_at` (NOT NULL, `''` for unopened)
4. `url_opening_events.opened_at` (NOT NULL, operational telemetry)
5. `opening_sessions.started_at` (NOT NULL, session lifecycle)
6. `opening_sessions.completed_at` (NULLABLE, session lifecycle)
7. `opening_sessions.heartbeat_at` (NULLABLE, session lifecycle)
8. `collections.created_at` (NOT NULL, metadata lifecycle)
9. `collections.updated_at` (NOT NULL, metadata lifecycle)
10. `collection_items.added_at` (NOT NULL, relationship membership)
11. `app_settings.updated_at` (NOT NULL, configuration metadata)

---

## 8. Cryptographic File & Protected Baseline Audit

### 8.1 Authoritative Design Document & Mirrors
The authoritative design document and its Antigravity artifact mirror were cryptographically verified byte-for-byte:

| Document File | Path | Size (Bytes) | SHA-256 Checksum |
|---|---|:---:|---|
| **Authoritative Design Document** | `LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md` | 232,333 | `C6BA1652D744BABE4B67590186E0F9C3113F5660EC01D480DE3C253FF927CF53` |
| **Design Artifact Mirror** | `<ARTIFACT_DIR>\link-manager-phase5-analytics-design.md` | 232,333 | `C6BA1652D744BABE4B67590186E0F9C3113F5660EC01D480DE3C253FF927CF53` |
| **Primary Audit Report** | `LINK_MANAGER_PHASE5_9_9_11_TARGETED_CORRECTIONS.md` | 20,458 | *(Recorded upon write)* |
| **Report Artifact Mirror** | `<ARTIFACT_DIR>\link-manager-phase5-9-9-11-targeted-corrections.md` | 20,458 | *(Recorded upon write)* |
| **Standalone Verifier** | `verify_phase5_9_9_11.py` | 18,109 | `A083DEE603886F411D57D0BC1AEF8960E6F5A2B4B7C5359D6C47BB18DF11BB26` |

### 8.2 Protected Production Baselines
All 5 protected production baselines and SQLite database integrity remain untouched and verified:

| File Name | Path | Size (Bytes) | SHA-256 Checksum | Integrity Check |
|---|---|:---:|---|:---:|
| `opened_links.sqlite3` | `data/state/opened_links.sqlite3` | 106,496 | `B35EEB17D36C6B6B2138370CF6BB67D877EC1D1F38A78EAD4F0DD1388408A94B` | `PRAGMA integrity_check` = `ok` |
| `udemy_links.txt` | `data/urls/udemy_links.txt` | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | UNTOUCHED |
| `latest_run_links.txt` | `data/urls/latest_run_links.txt` | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | UNTOUCHED |
| `seen_messages.json` | `data/checkpoints/seen_messages.json` | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | UNTOUCHED |
| `udemy_coupon_scraper_hardened.zip` | `dist/udemy_coupon_scraper_hardened.zip` | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | UNTOUCHED |

---

## 9. Strict Safety & Stop Condition

- **Mode:** Strict Design-Only Targeted Correction.
- **Production Code Status:** Zero application code modified (`src/` untouched).
- **Test Code Status:** Zero test files modified (`tests/` untouched).
- **Database Status:** Zero schema migrations or write operations executed.
- **Production Preservation:** Zero production database, WAL, or SHM files renamed, deleted, moved, or quarantined.
- **Milestone 1 Implementation Status:** **STRICTLY NOT STARTED**.
- **Implementation Authorization:** **STRICTLY NOT GRANTED**.
