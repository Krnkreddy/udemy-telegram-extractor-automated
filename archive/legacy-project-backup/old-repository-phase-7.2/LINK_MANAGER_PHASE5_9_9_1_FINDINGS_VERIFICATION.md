# UDEMY LINK MANAGER — PHASE 5.9.9.1 TARGETED FINDINGS VERIFICATION

**Project:** Udemy Link Manager  
**Authoritative Document:** [`LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md`](LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md) (Version 1.10.6)  
**Previous Audit:** [`LINK_MANAGER_PHASE5_9_9_TIMESTAMP_PIPELINE_AUDIT.md`](LINK_MANAGER_PHASE5_9_9_TIMESTAMP_PIPELINE_AUDIT.md)  
**Mode:** STRICT READ-ONLY AUDIT  
**Audit Date:** 2026-11-24  
**Audit Verdict:** **PASS WITH FINDINGS**  
**Milestone 1 Implementation Status:** **STRICTLY NOT STARTED (AUTHORIZATION NOT GRANTED)**  

---

## 1. Executive Summary & Verdict

Phase 5.9.9.1 independently inspected and verified findings C9-01 through C9-04 identified in the Phase 5.9.9 consistency audit, established unambiguous function contracts, audited empty-string timestamp semantics across all database queries, and executed an exhaustive boundary-focused synthetic test suite proving the delimiter-agnostic candidate-window mathematical completeness theorem.

**FINAL VERDICT: PASS WITH FINDINGS**

- **Function Contracts (C9-01):** The design document currently contains an overloaded function name `iso_to_utc_epoch_us` with two incompatible type signatures (§4.2.4 Line 565 accepts `datetime`; §4.6 Line 1196 accepts `str` and returns `INT64_MIN`). Disambiguation into `dt_to_utc_epoch_us(dt)` and `utc_us_scalar(raw_val)` is formally defined.
- **Tuple Unpacking Naming (C9-02):** In §4.6 Line 1201, the second unpacked variable of `normalize_to_utc()` is erroneously named `is_anom` instead of `category` (`TimestampCategory`).
- **Empty Timestamp Semantics (C9-03):** When unopened courses are curated (favorited, tagged, or annotated), `src/udemy_link_manager/database/tracking_db.py` inserts `first_opened_at = ''` and `last_opened_at = ''` to satisfy the table's `NOT NULL` constraint. Anomaly auditing in §4.7 must explicitly recognize this legitimate unlaunched state (`opening_status == 'unopened'`) to prevent false-positive anomaly reports.
- **Scraper Writer (C9-04):** `src/udemy_scraper/backup_manager.py:119` writes naive timestamps (`datetime.datetime.now().isoformat()`) into backup JSON manifests, confirming that SQLite writers remain 100% UTC-aware (`+00:00`).
- **Candidate-Window Mathematical Verification:** Formally derived and empirically verified across 7 distinct windows (34 in-range vectors, 41 candidate rows) on an isolated in-memory SQLite database, demonstrating 100.0% candidate completeness (**0 false negatives**) and 100.0% Python filtering exactness (**0 false positives**).
- **Milestone 1 Status:** Strictly **NOT STARTED**. No files were modified.

---

## 2. Part A — C9-01: Timestamp Function Contracts & Disambiguation

### 2.1 The Duplicate Signature Defect in Version 1.10.6
Inspection of [`LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md`](LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md) reveals two conflicting definitions of the same function name:

1. **Definition 1 (§4.2.4, Line 565):**
   ```python
   def iso_to_utc_epoch_us(dt_utc: datetime) -> int:
       """Converts a normalized UTC datetime to exact integer microseconds since Unix epoch."""
       epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
       delta = dt_utc - epoch
       return delta.days * 86_400_000_000 + delta.seconds * 1_000_000 + delta.microseconds
   ```
2. **Definition 2 (§4.6, Line 1196):**
   ```python
   def iso_to_utc_epoch_us(ts_str: str) -> int:
       """Convert ISO timestamp to exact integer microseconds since Unix epoch..."""
       dt_utc, is_anom, _ = normalize_to_utc(ts_str)
       if dt_utc is None:
           return -9223372036854775808  # INT64_MIN for sorting malformed to bottom
       epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
       delta = dt_utc - epoch
       return delta.days * 86_400_000_000 + delta.seconds * 1_000_000 + delta.microseconds
   ```
3. **Usage Hazard in §4.5.2 (Line 1091):**
   The Failure Hotspot candidate pipeline states:
   > *"For each candidate row, parse `opened_at` using `normalize_to_utc(opened_at)`. If parsing succeeds and the resulting `dt_utc` falls within the exact half-open window ... compute exact integer microseconds: `epoch_us = iso_to_utc_epoch_us(opened_at)`."*
   - If the implementation uses Definition 1 (which expects `datetime`), passing `opened_at` (`str`) raises `TypeError: unsupported operand type(s) for -: 'str' and 'datetime.datetime'`.
   - If the implementation uses Definition 2 (which accepts `str`), it re-parses the raw string from scratch via `normalize_to_utc()`, discarding the already-parsed `dt_utc` and incurring a 2x parsing performance penalty across all candidates.

### 2.2 Unambiguous Function Contract Specification
To eliminate implementation confusion, the functions are separated into three distinct, unambiguous contracts:

| Function Identifier | Execution Environment | Input Parameter & Type | Return Type | Invalid / Malformed Behavior | NULL / Non-Text Behavior | Exception Policy | Role & Operational Responsibility |
|---|---|---|---|---|---|---|---|
| `normalize_to_utc` | Pure Python | `raw_ts: str`, `snapshot_now: Optional[datetime] = None` | `Tuple[Optional[datetime], TimestampCategory, Optional[str]]` | Returns `(None, TimestampCategory.INVALID_TIMESTAMP, reason)` | Returns `(None, TimestampCategory.INVALID_TIMESTAMP, reason)` | Catches `OverflowError` $\rightarrow$ `UNREPRESENTABLE_OVERFLOW`; zero unhandled exceptions | Primary parser, semantic calendar validator, and future-skew classifier |
| `dt_to_utc_epoch_us` | Pure Python | `dt_utc: datetime` (Must have `tzinfo == timezone.utc`) | `int` (Signed 64-bit microsecond integer) | Raises `TypeError` if naive or not datetime | Raises `TypeError` if `None` | Pure integer arithmetic (`days * 86_400_000_000 + ...`); raises `TypeError` on invalid caller types | High-performance integer microsecond converter from pre-parsed `datetime` objects |
| `utc_us_scalar` | SQLite UDF Callback (`create_function`) | `raw_val: Any` (Value passed directly from SQLite C engine) | `int` (SQLite signed integer) | Returns `-9223372036854775808` (`INT64_MIN`) | Returns `-9223372036854775808` (`INT64_MIN`) | Catches all exceptions internally; returns `INT64_MIN`; never crashes SQLite table scans | Registered as `conn.create_function("utc_us", 1, utc_us_scalar, deterministic=True)` |

#### Canonical Reference Implementation of `utc_us_scalar`:
```python
def dt_to_utc_epoch_us(dt_utc: datetime) -> int:
    """Pure integer microsecond converter from normalized UTC datetime."""
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    delta = dt_utc - epoch
    return delta.days * 86_400_000_000 + delta.seconds * 1_000_000 + delta.microseconds

def utc_us_scalar(raw_val: object) -> int:
    """SQLite UDF callback for deterministic chronological ordering and filtering."""
    if not isinstance(raw_val, str) or not raw_val:
        return -9223372036854775808  # INT64_MIN
    try:
        dt_utc, category, _ = normalize_to_utc(raw_val)
        if dt_utc is None:
            return -9223372036854775808
        return dt_to_utc_epoch_us(dt_utc)
    except Exception:
        return -9223372036854775808
```

---

## 3. Part B — C9-02: Tuple Unpacking Audit

A complete scan of all tuple unpackings of `normalize_to_utc()` in [`LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md`](LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md) was performed:

| Section & Line No. | Text / Code Snippet in Design Document | Unpacked Variable 1 | Unpacked Variable 2 | Unpacked Variable 3 | Correctness Assessment |
|---|---|:---:|:---:|:---:|---|
| **§4.2.4 (Line 467)** | `def normalize_to_utc(...) -> Tuple[Optional[datetime], TimestampCategory, Optional[str]]:` | `dt_utc` | `category` | `reason` | **Authoritative Contract Definition** |
| **§4.4 Concept B (Line 705)** | `Semantic validation evaluates... via normalize_to_utc(raw_ts, snapshot_now=...)` | N/A | N/A | N/A | Correct descriptive prose |
| **§4.5.1 Step 1 (Line 1054)** | `dt_utc, category, _ = normalize_to_utc(opened_at, snapshot_now=ctx.snapshot_utc)` | `dt_utc` | `category` | `_` | **CORRECT** (Variable matches `TimestampCategory`) |
| **§4.5.2 Step 2 (Line 1090)** | `For each candidate row, parse opened_at using normalize_to_utc(opened_at)...` | N/A | N/A | N/A | Correct descriptive prose |
| **§4.6 (Line 1201)** | `dt_utc, is_anom, _ = normalize_to_utc(ts_str)` | `dt_utc` | `is_anom` | `_` | **DEFECTIVE:** Unpacks `TimestampCategory` into `is_anom`. |
| **§4.6.1 Step 2 (Line 1246)** | `Convert raw candidate strings to offset-aware UTC datetimes via normalize_to_utc()...` | N/A | N/A | N/A | Correct descriptive prose |

### 3.1 Severity & Impact of C9-02
In Python, any non-empty Enum instance evaluates to `True` in a boolean context (`bool(TimestampCategory.VALID_CANONICAL) == True`). If an implementation copied the snippet from §4.6 and evaluated `if is_anom:`, every valid canonical timestamp would evaluate as an anomaly!  
**Remedy:** In Milestone 1, line 1201 must be unpacked as `dt_utc, category, _ = normalize_to_utc(ts_str)`.

---

## 4. Part C — C9-03: Empty Timestamp Semantics Across Analytics Queries

### 4.1 Database Representation of Unopened Curated Links
In `data/state/opened_links.sqlite3`, `opened_links` defines:
```sql
first_opened_at TEXT NOT NULL,
last_opened_at TEXT NOT NULL
```
Because both columns have a `NOT NULL` constraint, when an unlaunched course is curated via `set_favorite()`, `set_tags()`, or `set_notes()` in `src/udemy_link_manager/database/tracking_db.py` (Lines 1200, 1268, 1378), SQLite rejects `NULL`. The application writes literal empty strings:
```python
first_opened_at = ""
last_opened_at = ""
opening_status = "unopened"
open_count = 0
```

### 4.2 Required Semantics by Input Type

| Column Name | Stored Value Type | Example Value | Semantic Meaning | Query Handling & Lifecycle Rule |
|---|---|---|---|---|
| `opened_links.last_opened_at` | SQL `NULL` | `NULL` | Legacy / unpopulated | Filtered out in date queries (`WHERE col IS NOT NULL AND col != ''`). Flagged as anomaly if `opening_status != 'unopened'`. |
| `opened_links.last_opened_at` | Empty String | `""` | **Legitimate Unopened State** | Excluded from date-filtered queries. **Must NOT be flagged as an anomaly** if `opening_status == 'unopened'`. |
| `opened_links.last_opened_at` | Valid Timestamp | `2026-11-23T05:18:31.147810+00:00` | Legitimate Launch Moment | Included in catalog date filtering, sorting, and metrics. |
| `opened_links.last_opened_at` | Malformed Non-Empty | `'INVALID'` or `'2026-02-30'` | Corrupted Record | Excluded from date queries; flagged as `INVALID_TIMESTAMP` in Anomaly Audit Panel. |
| `url_opening_events.opened_at` | Empty String or `NULL` | `""` or `NULL` | Corrupted Event Record | An event must record an operational launch moment. Always flagged as `INVALID_TIMESTAMP` anomaly. |
| `opening_sessions.started_at` | Empty String or `NULL` | `""` or `NULL` | Corrupted Session Record | A session must have a start time. Always flagged as `INVALID_TIMESTAMP` anomaly. |
| `opening_sessions.completed_at` | SQL `NULL` | `NULL` | **Active / Interrupted Session** | Legitimate operational state (§5.1). Evaluates `duration = None`. Never flagged as an anomaly. |
| `opening_sessions.completed_at` | Empty String | `""` | Non-Canonical Missing Value | Treated identically to `NULL` (`duration = None`). Flagged as minor format deviation in audit. |

### 4.3 Query Inventory Requiring Explicit Empty-String Handling

| Analytics Query / View | Affected Column | SQL Hazard if Empty String Not Handled | Required SQL / Python Defensive Handling |
|---|---|---|---|
| **Concept A Fast-Path Disqualification Check (§4.4)** | `opened_links.last_opened_at`, `first_opened_at` | `length('') = 0 != 32`. Rows with `''` cause the check to return $>0$, disqualifying the table to defensive candidate retrieval. | Desired behavior: accurately identifies that `opened_links` contains non-32-char data and enforces Python post-normalization. |
| **Tracked Course Library Master Catalog (§4.5)** | `opened_links.last_opened_at` | In SQLite string collation, `'' < '2026-05-31'` evaluates to `True`, so `''` naturally does not enter `>= :cand_start`. However, if filtering for unopened links, query must check `WHERE opening_status = 'unopened' OR last_opened_at = ''`. | Include explicit condition: `WHERE last_opened_at != '' AND last_opened_at >= :cand_start AND last_opened_at < :cand_end`. |
| **Course Insights & Top-Opened Rankings (§7.3)** | `opened_links.last_opened_at` | `MAX(last_opened_at)` on a set containing only empty strings returns `''`. | Enforce `WHERE last_opened_at != ''` before evaluating `MAX()`. |
| **Global Anomaly Audit Panel (§4.7)** | `opened_links.first_opened_at`, `last_opened_at` | `normalize_to_utc("")` returns `(None, INVALID_TIMESTAMP, ...)`. All unlaunched curated courses would falsely display as critical data corruption anomalies! | **Mandatory Exception:** In §4.7 audit loop, if `row["opening_status"] == 'unopened'` and `row["first_opened_at"] == ''` and `row["last_opened_at"] == ''`, classify as `VALID_UNOPENED` and do not log to Anomaly Registry. |
| **CSV / JSON Master Export (§9)** | `opened_links.first_opened_at`, `last_opened_at` | Emitting `""` as a date field can cause external data analytics pipelines to crash on date parsing. | Export as explicit null / empty field: `"first_opened_at": null` in JSON, empty column in CSV. |

---

## 5. Part D — Candidate-Window Mathematical Derivation & Proof

### 5.1 Formal Derivation
Let $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$ be the half-open target reporting window in UTC.  
Let an arbitrary stored timestamp string $S$ correspond to UTC instant $T_{\text{utc}}$ with signed offset $O$.  
The event belongs to the reporting window if and only if:
$$T_{\text{start\_utc}} \le T_{\text{utc}} < T_{\text{end\_utc}}$$

The stored string has the structure:
$$S = D_{\text{local}} \, \text{sep} \, \text{time} \, \text{offset}$$
where $D_{\text{local}} = \text{"YYYY-MM-DD"}$ is the local calendar date of instant $T_{\text{local}} = T_{\text{utc}} + O$, and $\text{sep} \in \{\text{'T'}, \text{' '}\}$.

**Strict Parser Invariant on Offset:**
By `STRICT_TIMESTAMP_REGEX`, offset hours are $[00, 23]$ and minutes are $[00, 59]$. Therefore:
$$-23\text{h } 59\text{m} \le O \le +23\text{h } 59\text{m} \implies |O| < 24\text{ hours}$$

#### Lower Boundary Proof:
$$T_{\text{local}} = T_{\text{utc}} + O \ge T_{\text{start\_utc}} + O > T_{\text{start\_utc}} - 24\text{h}$$
Let $\text{cand\_start\_date} = \text{date}(T_{\text{start\_utc}} - 24\text{h}).\text{isoformat}()$.  
Because $T_{\text{local}} > T_{\text{start\_utc}} - 24\text{h}$, the calendar date $D_{\text{local}} = \text{date}(T_{\text{local}})$ satisfies:
$$D_{\text{local}} \ge \text{cand\_start\_date}$$
In SQLite string comparison:
- If $D_{\text{local}} > \text{cand\_start\_date}$, then $S > \text{cand\_start\_date}$.
- If $D_{\text{local}} == \text{cand\_start\_date}$, $S$ has 10 identical date characters followed by character 11 ($\text{sep} \in \{\text{'T'}, \text{' '}\}$). Because $\text{cand\_start\_date}$ terminates after 10 characters, in SQLite string collation any string beginning with that 10-character prefix is strictly greater than the prefix alone ($S > \text{cand\_start\_date}$).
- Therefore:
  $$\mathbf{S \ge \text{cand\_start\_date} \equiv True}$$
  **Zero in-range events can fall below $\text{cand\_start\_date}$. The lower bound is complete.**

#### Upper Boundary Proof:
$$T_{\text{local}} = T_{\text{utc}} + O < T_{\text{end\_utc}} + O < T_{\text{end\_utc}} + 24\text{h}$$
Let $\text{max\_local\_date} = \text{date}(T_{\text{end\_utc}} + 24\text{h})$.  
Because $T_{\text{local}} < T_{\text{end\_utc}} + 24\text{h}$, $D_{\text{local}} \le \text{max\_local\_date}$.  
Now define:
$$\text{cand\_end\_date} = (\text{max\_local\_date} + \text{timedelta}(\text{days}=1)).\text{isoformat}()$$
Because $\text{cand\_end\_date}$ advances by exactly 1 full calendar day beyond $\text{max\_local\_date}$:
$$D_{\text{local}} \le \text{max\_local\_date} < \text{cand\_end\_date}$$
In SQLite string comparison, the mismatch occurs within the first 10 characters where $D_{\text{local}} < \text{cand\_end\_date}$.  
Therefore:
$$\mathbf{S < \text{cand\_end\_date} \equiv True}$$
for all possible times of day (including $23:59:59.999999$).  
**Zero in-range events can exceed $\text{cand\_end\_date}$. The upper bound is complete.**

---

## 6. Synthetic Boundary Test Suite Results

The test suite in [`scratch/exhaustive_boundary_candidate_suite.py`](<ARTIFACT_DIR>/scratch/exhaustive_boundary_candidate_suite.py) executed on an isolated in-memory SQLite database across 7 diverse windows:

```
================================================================================
EXHAUSTIVE TEST SUITE RESULT:
  Total windows evaluated:       7
  Total in-range events tested:  34
  Total candidate rows fetched:  41
  Completeness invariant:        100.0% (ZERO FALSE NEGATIVES)
  Python exactness invariant:    100.0% (ZERO FALSE POSITIVES)
  ALL TEST SUITE CHECKS:         PASSED
================================================================================
```

### Breakdown by Window:
1. **Window W1 (Standard Month Window `[2026-06-01, 2026-06-02)`):**
   - Candidate bounds: `[2026-05-31, 2026-06-04)`.
   - Verified: Exact start boundary (25-char & 32-char), `Z` suffix, space delimiter on previous date (`2026-05-31 19:00:00-05:00`), maximum negative offset (`-23:59`), mid-day naive space delimiter, 3-digit fractional milliseconds, extreme positive offset (`+23:59`), Line Islands (`+14:00`), exact last microsecond (`23:59:59.999999`), and 1-microsecond boundary exclusions.
   - Result: 11 / 11 in-range rows retrieved (**100% completeness**); 3 out-of-range rows pruned by Python (**0 false positives**).
2. **Window W2 (Year Crossover Window `[2026-12-31T12:00:00Z, 2027-01-01T12:00:00Z)`):**
   - Candidate bounds: `[2026-12-30, 2027-01-03)`.
   - Verified: Events occurring across calendar years (Dec 31, 2026 $\rightarrow$ Jan 1, 2027), US Eastern (`-05:00`), Baker Island (`-12:00`), Line Islands (`+14:00`), and India (`+05:30`).
   - Result: 7 / 7 in-range rows retrieved (**100% completeness**); 2 boundary exclusions pruned (**0 false positives**).
3. **Window W3 (Leap Year 2024 `[2024-02-28T18:00:00Z, 2024-03-01T06:00:00Z)`):**
   - Candidate bounds: `[2024-02-27, 2024-03-03)`.
   - Verified: Seamless transition across leap day (`2024-02-29`), noon, and microsecond boundaries into March 1.
   - Result: 6 / 6 in-range rows retrieved (**100% completeness**).
4. **Window W4 (Non-Leap Year 2025 `[2025-02-28T18:00:00Z, 2025-03-01T06:00:00Z)`):**
   - Candidate bounds: `[2025-02-27, 2025-03-03)`.
   - Verified: Non-leap transition directly from Feb 28 to March 1 (no Feb 29).
   - Result: 4 / 4 in-range rows retrieved (**100% completeness**).
5. **Window W5 (Single-Microsecond Window `[12:00:00.000000Z, 12:00:00.000001Z)`):**
   - Candidate bounds: `[2026-05-31, 2026-06-03)`.
   - Verified: Exact capture of 25-char and 32-char representations of a single microsecond; rejection of $+1\,\mu\text{s}$.
   - Result: 2 / 2 in-range rows retrieved (**100% completeness**).
6. **Window W6 (Year 0001 Underflow `[0001-01-01T00:00:00Z, 0001-01-02T00:00:00Z)`):**
   - Candidate bounds: `[None, 0001-01-04)`.
   - Verified: `cand_start_date` evaluates to `None` on underflow; SQL evaluates `:cand_start IS NULL OR opened_at >= :cand_start` without crashing.
   - Result: 2 / 2 in-range rows retrieved (**100% completeness**).
7. **Window W7 (Year 9999 Overflow `[9999-12-30T00:00:00Z, 9999-12-31T23:59:59Z)`):**
   - Candidate bounds: `[9999-12-29, None)`.
   - Verified: `cand_end_date` evaluates to `None` on overflow; SQL evaluates `:cand_end IS NULL OR opened_at < :cand_end` without crashing.
   - Result: 2 / 2 in-range rows retrieved (**100% completeness**).

---

## 7. Recommended Design-Only Corrections

When updating the design document to target version 1.10.7, the following targeted, design-only corrections should be incorporated:

1. **Disambiguate `iso_to_utc_epoch_us` (§4.2.4, §4.5.2, §4.6):**
   - Rename the pure datetime converter in §4.2.4 to `dt_to_utc_epoch_us(dt_utc: datetime) -> int`.
   - In §4.5.2 Line 1091, change `epoch_us = iso_to_utc_epoch_us(opened_at)` to `epoch_us = dt_to_utc_epoch_us(dt_utc)`.
   - In §4.6 Line 1196, rename the UDF helper to `utc_us_scalar(raw_val: object) -> int`, documenting that it delegates to `normalize_to_utc()` and `dt_to_utc_epoch_us()`.
2. **Correct Tuple Unpacking in §4.6 Line 1201:**
   - Change `dt_utc, is_anom, _ = normalize_to_utc(ts_str)` to `dt_utc, category, _ = normalize_to_utc(ts_str)`.
3. **Formalize Empty-String Semantics for Unopened Courses (§4.1, §4.7):**
   - In §4.1, document that `first_opened_at` and `last_opened_at` store empty strings `''` on unlaunched curated courses to satisfy SQLite's `NOT NULL` constraint.
   - In §4.7, specify that the Global Anomaly Audit recognizes `(opening_status == 'unopened' AND first_opened_at == '' AND last_opened_at == '')` as a valid unlaunched state, preventing false-positive anomaly reports.
4. **Note Scraper Manifest Timestamps (§4.1):**
   - Document that `backup_manager.py:119` generates naive local-time ISO timestamps solely for JSON backup manifests outside the SQLite database schema.

---

## 8. Final Safety & Baseline Invariant Confirmation

All protected files and database baselines were verified unchanged:

| Protected Target | Expected Baseline Hash | Actual Measured Hash | Safety Invariant |
|---|---|---|:---:|
| `LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md` | `DD50851EC6AF87592DEC7D7E21B69EE04F017576D0AC22087FA7445D7E066248` | `DD50851EC6AF87592DEC7D7E21B69EE04F017576D0AC22087FA7445D7E066248` | **UNCHANGED** |
| `data/urls/udemy_links.txt` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **UNCHANGED** |
| `data/urls/latest_run_links.txt` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **UNCHANGED** |
| `data/checkpoints/seen_messages.json` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **UNCHANGED** |
| `data/state/opened_links.sqlite3` | `B35EEB17D36C6B6B2138370CF6BB67D877EC1D1F38A78EAD4F0DD1388408A94B` | `B35EEB17D36C6B6B2138370CF6BB67D877EC1D1F38A78EAD4F0DD1388408A94B` | **UNCHANGED** |
| `dist/udemy_coupon_scraper_hardened.zip`| `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **UNCHANGED** |

- **SQLite Integrity Check:** Verified in read-only mode (`mode=ro`): `ok`.
- **Application Source Code & Tests:** 100% untouched.
- **Milestone 1 Implementation:** **STRICTLY NOT STARTED.** Implementation authorization remains **NOT GRANTED**.
