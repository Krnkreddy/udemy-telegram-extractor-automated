# UDEMY LINK MANAGER — PHASE 5.9.9.4 FINAL CONTRACT AND CANDIDATE-PROOF CORRECTION REPORT

**Project:** Udemy Link Manager  
**Authoritative Document:** [`LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md`](LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md) (Version 1.10.8)  
**Previous Readiness Audit:** [`LINK_MANAGER_PHASE5_9_9_3_FINAL_READINESS_AUDIT.md`](LINK_MANAGER_PHASE5_9_9_3_FINAL_READINESS_AUDIT.md)  
**Document Byte Size:** 205,011 bytes  
**Document SHA-256:** `245C13A52CE1597A6F9972E0996DB0698B327982F66B925B356A13F06B1DA98A`  
**Execution Mode:** STRICT DESIGN DOCUMENT UPDATE ONLY  
**Date:** 2026-11-24  
**Implementation Authorization:** **NOT GRANTED**  
**Milestone 1 Implementation Status:** **STRICTLY NOT STARTED**  

---

## 1. Executive Summary & Verdict Distinctions

Phase 5.9.9.4 resolved the remaining informational finding (F-01) from Phase 5.9.9.3, extracted and cryptographically verified the strict timestamp regex from disk bytes, provided a comprehensive mathematical derivation and boundary walkthrough for the candidate-window SQL strategy, audited document-wide consistency, and advanced [`LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md`](LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md) to **Version 1.10.8**.

### Verdict Distinctions

| Evaluation Dimension | Status / Verdict | Detailed Assessment |
|---|:---:|---|
| **Design Document Correctness** | **CORRECT & VERIFIED** | The authoritative specification is 100% internally consistent, mathematically sound, type-safe across static analyzers (mypy/pyright), and reconciled with all database constraints and writer implementations. |
| **Empirical Test Evidence** | **PASS (100% Empirical Pass)** | Evaluated across 41 synthetic vectors and 7 query windows (287 combinations). Mode A (31 expected, 38 retrieved, 0 false negatives, 31 retained, 0 false positives) and Mode B (36 expected, 49 retrieved, 0 false negatives, 36 retained, 0 false positives). Boundary walkthroughs verified for midnight crossings, leap days, year boundaries, and extreme offsets near $\pm 23:59$. |
| **Implementation Authorization** | **STRICTLY NOT GRANTED** | Milestone 1 remains strictly **NOT STARTED**. No application source files, test files, production databases, or backups have been created, modified, or executed. |

---

## 2. Task 1: Complete Resolution of Finding F-01 (`raw_ts: object` Contract)

### A. The Inconsistency & Root Cause
In Phase 5.9.9.3, Finding F-01 observed that §4.2.4 declared:
```python
def normalize_to_utc(
    raw_ts: str, 
    snapshot_now: Optional[datetime] = None
) -> Tuple[Optional[datetime], TimestampCategory, Optional[str]]:
```
While the docstring and runtime implementation explicitly accepted and guarded against `None`, non-string objects (`int`, `float`, `bytes`), and empty strings `""`. Static type checkers (mypy/pyright) would flag any call site passing an arbitrary database value (e.g. `raw_val: object` inside `utc_us_scalar`) as an incompatible type argument.

### B. Standardized Authoritative Contract (Version 1.10.8)
Section 4.2.4 was updated to the preferred, type-safe contract:
```python
def normalize_to_utc(
    raw_ts: object, 
    snapshot_now: Optional[datetime] = None
) -> Tuple[Optional[datetime], TimestampCategory, Optional[str]]:
    """
    Parse an ISO timestamp against the strict grammar and normalize to UTC.
    1. Input Validation for snapshot_now:
       - Must be None or a timezone-aware datetime instance.
       - Rejects non-datetime types or naive datetimes explicitly with INVALID_TIMESTAMP.
       - Catches custom tzinfo exceptions deterministically as INVALID_TIMESTAMP.
       - Normalizes aware datetimes to UTC; catches unrepresentable overflow near datetime.min/max.
       - Never falls back silently to datetime.now().
       - If snapshot_now is None, future-skew check is skipped.
    2. Input Validation for raw_ts:
       - Accepts any Python object (declared as raw_ts: object).
       - Explicitly handles None, non-string types, and empty string ('') deterministically:
         * raw_ts is None: returns (None, TimestampCategory.INVALID_TIMESTAMP, "Null timestamp value")
         * not isinstance(raw_ts, str): returns (None, TimestampCategory.INVALID_TIMESTAMP, f"Unexpected timestamp type: {type(raw_ts).__name__}")
         * raw_ts == '': returns (None, TimestampCategory.INVALID_TIMESTAMP, "Empty timestamp string")
       - An empty string is NEVER silently converted to a valid timestamp.
       - The VALID_UNOPENED exemption is a record-context classification rule (§4.1.1 & §4.7.1)
         evaluated outside the general timestamp normalizer based on table, status, and columns.
    3. Lexical Full-Match Validation: Validates strictly against STRICT_TIMESTAMP_REGEX.fullmatch().
       Rejects surrounding whitespace, control chars, trailing newlines (\\n, \\r\\n), basic format,
       week dates, invalid delimiters, missing seconds, leap seconds, >6 fractional digits.
    4. Semantic Calendar Validation: Uses datetime.fromisoformat() to enforce genuine
       calendar rules (leap years, month day counts).
    5. Normalization: Attaches UTC to naive timestamps; converts aware datetimes to UTC,
       catching UTC conversion underflow/overflow near datetime.min/datetime.max.
    6. Future Skew: Evaluates integer microsecond difference against snap_utc,
       guaranteeing zero OverflowError near datetime.max and zero float roundoff.
    Returns: (dt_utc, category, diagnostic_reason)
    """
    # Step 0: snapshot_now contract validation
    snap_utc: Optional[datetime] = None
    if snapshot_now is not None:
        if not isinstance(snapshot_now, datetime):
            return None, TimestampCategory.INVALID_TIMESTAMP, f"Invalid snapshot_now: expected datetime, got {type(snapshot_now).__name__}"
        try:
            offset = snapshot_now.utcoffset()
            if snapshot_now.tzinfo is None or offset is None:
                return None, TimestampCategory.INVALID_TIMESTAMP, "Invalid snapshot_now: naive datetime not permitted (must be timezone-aware)"
            snap_utc = snapshot_now.astimezone(timezone.utc)
        except (OverflowError, ValueError) as e:
            return None, TimestampCategory.UNREPRESENTABLE_OVERFLOW, f"Invalid snapshot_now: UTC conversion out of range ({e})"
        except Exception as e:
            return None, TimestampCategory.INVALID_TIMESTAMP, f"Invalid snapshot_now: timezone calculation error ({type(e).__name__}: {e})"

    # Step 1: Input Validation for raw_ts (handles None, non-string objects, and empty strings deterministically)
    if raw_ts is None:
        return None, TimestampCategory.INVALID_TIMESTAMP, "Null timestamp value"
    if not isinstance(raw_ts, str):
        return None, TimestampCategory.INVALID_TIMESTAMP, f"Unexpected timestamp type: expected str, got {type(raw_ts).__name__}"
    if not raw_ts:
        return None, TimestampCategory.INVALID_TIMESTAMP, "Empty timestamp string"

    # Step 2: Strict Lexical Full-Match Validation
    m = STRICT_TIMESTAMP_REGEX.fullmatch(raw_ts)
    if not m:
        return None, TimestampCategory.INVALID_TIMESTAMP, f"Fails strict lexical timestamp grammar: {raw_ts!r}"

    # Step 3: Semantic Calendar Validation via datetime.fromisoformat()
    try:
        dt = datetime.fromisoformat(raw_ts)
    except (ValueError, TypeError, OverflowError) as e:
        return None, TimestampCategory.INVALID_TIMESTAMP, f"Semantic calendar validation failure: {raw_ts!r} ({e})"

    # Step 4: Timezone Normalization and Overflow Guard
    if dt.tzinfo is None:
        dt_utc = dt.replace(tzinfo=timezone.utc)
        if " " in raw_ts:
            cat = TimestampCategory.VALID_NONCANONICAL_OFFSET
            reason = f"Non-canonical representation (space delimiter, assumed UTC): {raw_ts}"
        else:
            cat = TimestampCategory.VALID_NAIVE_ASSUMED_UTC
            reason = f"Naive timestamp (missing offset, assumed UTC): {raw_ts}"
    else:
        try:
            dt_utc = dt.astimezone(timezone.utc)
        except (OverflowError, ValueError) as e:
            return None, TimestampCategory.UNREPRESENTABLE_OVERFLOW, f"UTC conversion out of range [0001-01-01, 9999-12-31]: {raw_ts!r} ({e})"
            
        is_canonical = (
            raw_ts.endswith("+00:00")
            and "T" in raw_ts
            and dt.utcoffset() == timezone.utc.utcoffset(None)
            and (len(raw_ts) == 25 or (len(raw_ts) == 32 and raw_ts[19] == "."))
        )
        if is_canonical:
            cat = TimestampCategory.VALID_CANONICAL
            reason = None
        else:
            cat = TimestampCategory.VALID_NONCANONICAL_OFFSET
            reason = f"Non-canonical representation or foreign offset: {raw_ts}"

    # Step 5: Overflow-Safe Future-Skew Evaluation (Exact Integer Microseconds)
    if snap_utc is not None and dt_utc is not None:
        try:
            if dt_utc > snap_utc:
                diff = dt_utc - snap_utc
                diff_us = diff.days * 86_400_000_000 + diff.seconds * 1_000_000 + diff.microseconds
                if diff_us > 60_000_000:
                    cat = TimestampCategory.FUTURE_SKEW
                    skew_s = diff_us // 1_000_000
                    reason = f"Future timestamp skew ({skew_s}s in future): {raw_ts}"
        except (OverflowError, TypeError) as e:
            return None, TimestampCategory.INVALID_TIMESTAMP, f"Future skew evaluation error: {e}"

    return dt_utc, cat, reason
```

### C. Key Invariants & Separation of Concerns
1. **Deterministic Invalid Handling:** Passing `None`, unexpected types (`int`, `float`, `bytes`, `list`, `dict`), or empty string `""` immediately returns `(None, TimestampCategory.INVALID_TIMESTAMP, reason)`. Zero exceptions are raised.
2. **`VALID_UNOPENED` Separation:** `normalize_to_utc()` is a pure timestamp normalizer without table or record context. It correctly categorizes `""` as `INVALID_TIMESTAMP`. The exemption for `VALID_UNOPENED` is strictly a record-level rule enforced in §4.1.1 and §4.7.1:
   $$\text{opening\_status} == \text{'unopened'} \land \text{first\_opened\_at} == \text{''} \land \text{last\_opened\_at} == \text{''} \implies \mathbf{VALID\_UNOPENED}$$
3. **Reconciliation with SQLite UDF (`utc_us_scalar`):** In §4.6 L1243, `utc_us_scalar(raw_val: object)` passes `raw_val` directly into `normalize_to_utc(raw_val)`. Static type checkers now confirm 100% type alignment.
4. **Test Suite Expansion:** Added Test 64 to §11.1 explicitly validating this contract.

---

## 3. Task 2: Authoritative Strict Regex Byte & Semantic Verification

### A. Exact Raw Bytes & Hexadecimal Evidence
The `STRICT_TIMESTAMP_REGEX` code block was extracted directly from disk bytes of `LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md`:
- **Extracted Byte Length:** 255 bytes
- **Raw Hexadecimal Dump:**
  ```hex
  5354524943545f54494d455354414d505f5245474558203d2072652e636f6d70696c65280a2020202072225e220a202020207222285b302d395d7b347d292d28305b312d395d7c315b302d325d292d28305b312d395d7c5b31325d5b302d395d7c335b30315d29220a2020202072225b54205d220a202020207222285b30315d5b302d395d7c325b302d335d293a285b302d355d5b302d395d293a285b302d355d5b302d395d29220a202020207222283f3a5c2e285b302d395d7b312c367d29293f220a202020207222285a7c5b2b2d5d283f3a5b30315d5b302d395d7c325b302d335d293a5b302d355d5b302d395d293f220a20202020722224220a290a
  ```

### B. Decoded Source & Python `repr()`
Decoded via UTF-8 (`extracted_bytes.decode('utf-8')`):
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
Python string literal `repr()`:
`'STRICT_TIMESTAMP_REGEX = re.compile(\n    r"^"\n    r"([0-9]{4})-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])"\n    r"[T ]"\n    r"([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])"\n    r"(?:\\.([0-9]{1,6}))?"\n    r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"\n    r"$"\n)\n'`

### C. Line-by-Line Hexadecimal & Codepoint Analysis
| Line Index | Source Text `repr()` | Hexadecimal Sequence | Critical Structure Notes |
|---|---|---|---|
| Line 0 | `'STRICT_TIMESTAMP_REGEX = re.compile('` | `5354524943545f54...2e636f6d70696c6528` | Function call opening |
| Line 1 | `'    r"^"'` | `2020202072225e22` | Start-of-string anchor |
| Line 2 | `'    r"([0-9]{4})-(0[1-9]|1[0-2])-(0[1-9]\|[12][0-9]\|3[01])"'` | `202020207222285b302d...7c335b30315d2922` | Date groups (YYYY-MM-DD) |
| Line 3 | `'    r"[T ]"'` | `2020202072225b54205d22` | `T` or space delimiter |
| Line 4 | `'    r"([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])"'` | `202020207222285b3031...2d355d5b302d395d2922` | Time groups (HH:MM:SS) |
| Line 5 | `'    r"(?:\\.([0-9]{1,6}))?"'` | `202020207222283f3a5c2e...395d7b312c367d29293f22` | Fractional seconds with escaped dot `5c 2e` |
| Line 6 | `'    r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"'` | `202020207222285a7c5b2b2d5d283f3a5b30315d...293a5b302d355d5b302d395d293f22` | Offset group with unescaped non-capturing group `28 3f 3a` |
| Line 7 | `'    r"$"'` | `2020202072222422` | End-of-string anchor |
| Line 8 | `')'` | `29` | Call closing parenthesis |

### D. AST Constant & Compiled Pattern Evidence
AST parsing (`ast.parse()`) confirmed:
```python
Module(body=[Assign(targets=[Name(id='STRICT_TIMESTAMP_REGEX', ctx=Store())], value=Call(func=Attribute(value=Name(id='re'), attr='compile'), args=[Constant(value='^([0-9]{4})-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[T ]([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])(?:\\.([0-9]{1,6}))?(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?$')]))])
```
- **Compiled Pattern:** `^([0-9]{4})-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[T ]([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])(?:\\.([0-9]{1,6}))?(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?$`
- **Groups Count:** Exactly `8` groups:
  1. Year `([0-9]{4})`
  2. Month `(0[1-9]|1[0-2])`
  3. Day `(0[1-9]|[12][0-9]|3[01])`
  4. Hour `([01][0-9]|2[0-3])`
  5. Minute `([0-5][0-9])`
  6. Second `([0-5][0-9])`
  7. Fraction `([0-9]{1,6})` (nested inside non-capturing `(?:\.([0-9]{1,6}))?`)
  8. Timezone `(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?`

### E. Explicit Test Vector Evaluation Under `fullmatch()`
| Test Vector Description | Raw Input String | Expected Result | Actual Match | Extracted Capture Groups |
|---|---|:---:|:---:|---|
| **`Z` (UTC Zulu)** | `'2026-11-24T12:00:00Z'` | **MATCH** | **MATCH** | `('2026', '11', '24', '12', '00', '00', None, 'Z')` |
| **`+00:00` (Canonical UTC)** | `'2026-11-24T12:00:00+00:00'` | **MATCH** | **MATCH** | `('2026', '11', '24', '12', '00', '00', None, '+00:00')` |
| **`+05:30` (Positive Offset)** | `'2026-11-24T12:00:00+05:30'` | **MATCH** | **MATCH** | `('2026', '11', '24', '12', '00', '00', None, '+05:30')` |
| **`-08:00` (Negative Offset)** | `'2026-11-24T12:00:00-08:00'` | **MATCH** | **MATCH** | `('2026', '11', '24', '12', '00', '00', None, '-08:00')` |
| **`+23:59` (Extreme Upper Offset)** | `'2026-11-24T12:00:00+23:59'` | **MATCH** | **MATCH** | `('2026', '11', '24', '12', '00', '00', None, '+23:59')` |
| **`-23:59` (Extreme Lower Offset)** | `'2026-11-24T12:00:00-23:59'` | **MATCH** | **MATCH** | `('2026', '11', '24', '12', '00', '00', None, '-23:59')` |
| **`+24:00` (Out of Range)** | `'2026-11-24T12:00:00+24:00'` | **REJECT** | **REJECT** | `None` (Regex match fails) |
| **`+99:99` (Out of Range)** | `'2026-11-24T12:00:00+99:99'` | **REJECT** | **REJECT** | `None` (Regex match fails) |
| **Missing Offset (`T`-delimited)** | `'2026-11-24T12:00:00'` | **MATCH** | **MATCH** | `('2026', '11', '24', '12', '00', '00', None, None)` |
| **Missing Offset (Space-delimited)** | `'2026-11-24 12:00:00'` | **MATCH** | **MATCH** | `('2026', '11', '24', '12', '00', '00', None, None)` |

All 10 test vectors passed 100%. The regex source on disk is authentic, intact, and defect-free.

---

## 4. Task 3: Candidate-Window Deductive Proof & Empirical Verification

### A. Authoritative SQL & Parameters
In §4.5.1 Lines 1008–1015, the candidate retrieval query is:
```sql
SELECT id, canonical_url, original_url, opened_at, error_message
FROM url_opening_events
WHERE status = 'launch_failed'
  AND (:cand_start_date IS NULL OR opened_at >= :cand_start_date)
  AND (:cand_end_date IS NULL OR opened_at < :cand_end_date);
```
Parameter generation logic (§4.5.1 Lines 979–1006):
```python
def compute_candidate_bounds(
    start_utc: datetime,
    end_utc: datetime,
) -> tuple[str | None, str | None]:
    try:
        cand_start_date = (start_utc - timedelta(hours=24)).date().isoformat()
    except (OverflowError, ValueError):
        cand_start_date = None

    try:
        max_local_date = (end_utc + timedelta(hours=24)).date()
        cand_end_date = (max_local_date + timedelta(days=1)).isoformat()
    except (OverflowError, ValueError):
        cand_end_date = None

    return cand_start_date, cand_end_date
```

### B. Strict Parser Offset Bounds
From Task 2, `STRICT_TIMESTAMP_REGEX` limits numerical timezone offsets to:
```python
r"[+-](?:[01][0-9]|2[0-3]):[0-5][0-9]"
```
- Sign: strictly `+` or `-`.
- Hour component: `00` through `23`.
- Minute component: `00` through `59`.
- **Absolute Offset Limit:** Any parseable offset $\Delta$ strictly satisfies $|\Delta| \le 23\text{h } 59\text{m} < 24\text{ hours}$.

### C. Mathematical Derivation of Candidate Date Range
Let an event $E$ possess true physical UTC moment $T_{\text{utc}}$ within the half-open query window $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$, such that:
$$T_{\text{start\_utc}} \le T_{\text{utc}} < T_{\text{end\_utc}}$$

1. **Lower Bound Derivation ($S \ge \text{cand\_start\_date}$):**
   - The stored local instant is $T_{\text{local}} = T_{\text{utc}} + \Delta$.
   - Because $\Delta > -24\text{h}$:
     $$T_{\text{local}} > T_{\text{utc}} - 24\text{h} \ge T_{\text{start\_utc}} - 24\text{h}$$
   - The stored calendar date $D_{\text{local}} = T_{\text{local}}.\text{date}()$ must satisfy:
     $$D_{\text{local}} \ge (T_{\text{start\_utc}} - 24\text{h}).\text{date}() = \text{cand\_start\_date}$$
   - In SQLite ASCII string collation:
     - Every valid timestamp $S$ begins with a 10-character date prefix $S[:10] = \text{'YYYY-MM-DD'}$, followed by a delimiter and time component (length $\ge 19$).
     - If $D_{\text{local}} > \text{cand\_start\_date}$, then $S > \text{cand\_start\_date}$ strictly on character comparison.
     - If $D_{\text{local}} == \text{cand\_start\_date}$, character 11 (whether `'T'` ASCII 84 or `' '` ASCII 32) compares against the end-of-string of the 10-character `cand_start_date`. In ASCII collation, any non-null character is greater than end-of-string.
     - Therefore, $S \ge \text{cand\_start\_date}$ evaluates to **True** for 100% of events where $T_{\text{utc}} \ge T_{\text{start\_utc}}$.

2. **Upper Bound Derivation ($S < \text{cand\_end\_date}$):**
   - The supremum UTC instant in the query window is $T_{\text{end\_utc}} - 1\,\mu\text{s}$.
   - Because $\Delta < +24\text{h}$:
     $$T_{\text{local}} = (T_{\text{end\_utc}} - 1\,\mu\text{s}) + \Delta < T_{\text{end\_utc}} + 24\text{h}$$
   - Let $D_{\text{max\_local}} = (T_{\text{end\_utc}} + 24\text{h}).\text{date}()$.
   - Because $T_{\text{local}} < T_{\text{end\_utc}} + 24\text{h}$, we have $D_{\text{local}} \le D_{\text{max\_local}}$.
   - The exclusive upper candidate prefix adds a full calendar day:
     $$\text{cand\_end\_date} = (D_{\text{max\_local}} + 1\text{ day}).\text{isoformat}()$$
   - Because $D_{\text{local}} \le D_{\text{max\_local}} < \text{cand\_end\_date}$, the 10-character string comparison strictly satisfies:
     $$S[:10] < \text{cand\_end\_date}$$
   - In SQLite ASCII collation, this inequality resolves **strictly within the first 10 characters** (at character 10 or earlier).
   - Character 11 (the delimiter `'T'` or `' '`) is **never evaluated**, eliminating boundary dropping across arbitrary times of day (noon, 23:59:59.999999, etc.).
   - Therefore, $S < \text{cand\_end\_date}$ evaluates to **True** for 100% of events where $T_{\text{utc}} < T_{\text{end\_utc}}$.

3. **Completeness Invariant:**
   $$\text{expected\_in\_range\_rows} \subseteq \text{sql\_candidate\_rows} \implies \mathbf{0\text{ False Negatives}}$$

### D. Boundary Walkthroughs
Evaluated on in-memory SQLite tables with live SQL execution:

1. **Midnight Crossing (Start at 00:00:00 UTC, foreign offset `-05:00`):**
   - Window: `[2026-06-01T00:00:00Z, 2026-06-02T00:00:00Z)`
   - Candidate Bounds: `cand_start_date = '2026-05-31'`, `cand_end_date = '2026-06-04'`
   - Event at 00:00:01 UTC: stored as `2026-05-31 19:00:01-05:00` (space delimiter).
   - SQL comparison: `'2026-05-31 19:00:01-05:00' >= '2026-05-31' \implies \mathbf{True}`.
   - Result: **Retrieved by SQL, retained by Python (0 false negatives).**

2. **Leap Day (Feb 28/29 & Feb 29/Mar 1, 2024):**
   - Window: `[2024-02-29T00:00:00Z, 2024-03-01T00:00:00Z)`
   - Candidate Bounds: `cand_start_date = '2024-02-28'`, `cand_end_date = '2024-03-03'`
   - Event 1: `2024-02-28 18:00:00-08:00` (Feb 29 02:00 UTC) $\implies$ `'2024-02-28...' >= '2024-02-28' \implies \mathbf{True}`.
   - Event 2: `2024-03-01 04:30:00+05:30` (Feb 29 23:00 UTC) $\implies$ `'2024-03-01...' < '2024-03-03' \implies \mathbf{True}`.
   - Result: **Retrieved by SQL, retained by Python (0 false negatives).**

3. **Year Boundary (Dec 31, 2026 / Jan 1, 2027):**
   - Window: `[2027-01-01T00:00:00Z, 2027-01-02T00:00:00Z)`
   - Candidate Bounds: `cand_start_date = '2026-12-31'`, `cand_end_date = '2027-01-04'`
   - Event 1: `2026-12-31 18:00:00-12:00` (Jan 1 06:00 UTC) $\implies$ `'2026-12-31...' >= '2026-12-31' \implies \mathbf{True}`.
   - Event 2: `2027-01-02 10:00:00+14:00` (Jan 1 20:00 UTC) $\implies$ `'2027-01-02...' < '2027-01-04' \implies \mathbf{True}`.
   - Result: **Retrieved by SQL, retained by Python (0 false negatives).**

4. **Extreme Offsets Near $\pm 23:59$:**
   - Window: `[2026-07-01T12:00:00Z, 2026-07-02T12:00:00Z)`
   - Candidate Bounds: `cand_start_date = '2026-06-30'`, `cand_end_date = '2026-07-04'`
   - Lower event: `2026-06-30 12:01:00-23:59` (exact start 12:00:00 UTC) $\implies$ `'2026-06-30...' >= '2026-06-30' \implies \mathbf{True}`.
   - Upper event: `2026-07-03 11:58:59.999999+23:59` ($1\,\mu\text{s}$ before end) $\implies$ `'2026-07-03...' < '2026-07-04' \implies \mathbf{True}`.
   - Exclusive upper bound: `2026-07-03 11:59:00+23:59` (exact end 12:00:00 UTC) $\implies$ SQL retrieves as candidate; Python Step 3 evaluates `dt_utc < end_utc \implies \mathbf{False}$ and cleanly excludes it.
   - Result: **Zero false negatives, zero false positives post-normalization.**

### E. Finite Synthetic Test Report (Explicit Accounting)
*Note: Finite synthetic testing provides empirical validation against actual SQLite/Python runtime behavior; it is not a substitute for the mathematical proof in Section 4.C.*

- **Total Test Vectors:** 41
- **Total Query Windows:** 7
- **Total Vector/Window Combinations:** 287

#### Mode A: Partitioned Slice Accounting (Test-Group Scoped)
| Window ID | Window Description | Expected In-Range | Retrieved by SQL | Candidate Non-Matches | Retained Post-Python | False Negatives | False Positives Post-Python |
|---|---|:---:|:---:|:---:|:---:|:---:|:---:|
| `W1_Month` | Standard Monthly Window | 9 | 12 | 3 | 9 | 0 | 0 |
| `W2_YearCross` | Dec 31 / Jan 1 Boundary | 5 | 7 | 2 | 5 | 0 | 0 |
| `W3_LeapYear` | Feb 28 / Feb 29 Leap Day | 4 | 4 | 0 | 4 | 0 | 0 |
| `W4_IntraDay` | Noon-to-Noon Boundary | 5 | 6 | 1 | 5 | 0 | 0 |
| `W5_SubSecond` | Microsecond Slice | 4 | 5 | 1 | 4 | 0 | 0 |
| `W6_Year0001` | Gregorian Underflow | 2 | 2 | 0 | 2 | 0 | 0 |
| `W7_Year9999` | Gregorian Overflow | 2 | 2 | 0 | 2 | 0 | 0 |
| **Total** | **Mode A Accounting** | **31** | **38** | **7** | **31** | **0** | **0** |

#### Mode B: Global Shared Table Accounting (Full 41-Row Database Scanned per Window)
| Window ID | Window Description | Expected In-Range | Retrieved by SQL | Candidate Non-Matches | Retained Post-Python | False Negatives | False Positives Post-Python |
|---|---|:---:|:---:|:---:|:---:|:---:|:---:|
| `W1_Month` | Standard Monthly Window | 9 | 12 | 3 | 9 | 0 | 0 |
| `W2_YearCross` | Dec 31 / Jan 1 Boundary | 5 | 7 | 2 | 5 | 0 | 0 |
| `W3_LeapYear` | Feb 28 / Feb 29 Leap Day | 4 | 4 | 0 | 4 | 0 | 0 |
| `W4_IntraDay` | Noon-to-Noon Boundary | 10 | 11 | 1 | 10 | 0 | 0 |
| `W5_SubSecond` | Microsecond Slice | 4 | 11 | 7 | 4 | 0 | 0 |
| `W6_Year0001` | Gregorian Underflow | 2 | 2 | 0 | 2 | 0 | 0 |
| `W7_Year9999` | Gregorian Overflow | 2 | 2 | 0 | 2 | 0 | 0 |
| **Total** | **Mode B Accounting** | **36** | **49** | **13** | **36** | **0** | **0** |

---

## 5. Task 4: Target Sections Consistency Audit

Sections §§4.2.4, 4.5.1, 4.5.2, 4.6, 4.6.1, 4.7.1, and 11.1 were rechecked with automated AST, regex, and line scanning:
1. **Normalizer Signatures:** 100% standardized to `def normalize_to_utc(raw_ts: object, snapshot_now: Optional[datetime] = None) -> Tuple[Optional[datetime], TimestampCategory, Optional[str]]:`.
2. **Stale Function Names:** Zero occurrences of `iso_to_utc_epoch_us` remain in specification text (only in Revision History L43).
3. **Variable Names:** Zero occurrences of obsolete boolean `is_anom` remain in code blocks or tuple unpacking.
4. **Tuple Unpacking:** 100% of call sites unpack `dt_utc, category, error = normalize_to_utc(...)`.
5. **Candidate Bounds:** Definitions of $[T_{\text{start\_utc}} - 24\text{h}, T_{\text{end\_utc}} + 48\text{h})$ are identical in §4.5.1, §4.6.1, and §11.1.
6. **Sentinel Semantics:** `INT64_MIN` (`-9223372036854775808`) handling is consistently applied via natural DESC and ASC `CASE WHEN` clauses across §4.6.4 and §11.1.

---

## 6. Scope, Mirror Synchronization & Baseline Integrity

### A. Document Synchronization
- Authoritative document: [`LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md`](LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md) (Version 1.10.8, 205,011 bytes, SHA-256: `245C13A52CE1597A6F9972E0996DB0698B327982F66B925B356A13F06B1DA98A`).
- Artifact mirror: [`link-manager-phase5-analytics-design.md`](<ARTIFACT_DIR>/link-manager-phase5-analytics-design.md) (Version 1.10.8, 205,011 bytes, SHA-256: `245C13A52CE1597A6F9972E0996DB0698B327982F66B925B356A13F06B1DA98A`).
- Byte-for-byte equality: **`True`** (Confirmed via SHA-256 and byte comparison).

### B. Protected Baseline Verification
All 5 protected application files and the SQLite database were cryptographically verified directly from disk:

| Protected Baseline Artifact | Expected Authoritative SHA-256 | Actual Disk SHA-256 | Verification Status |
|---|---|---|:---:|
| `data/state/opened_links.sqlite3` | `B35EEB17D36C6B6B2138370CF6BB67D877EC1D1F38A78EAD4F0DD1388408A94B` | `B35EEB17D36C6B6B2138370CF6BB67D877EC1D1F38A78EAD4F0DD1388408A94B` | **MATCH (Untouched)** |
| `data/urls/udemy_links.txt` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **MATCH (Untouched)** |
| `data/urls/latest_run_links.txt` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **MATCH (Untouched)** |
| `data/checkpoints/seen_messages.json` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **MATCH (Untouched)** |
| `dist/udemy_coupon_scraper_hardened.zip` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **MATCH (Untouched)** |

- SQLite Read-Only Integrity Check: `PRAGMA integrity_check` $\implies$ **`ok`**
- Application code and tests: **Zero files created, modified, or deleted.**

---

## 7. Stop Condition & Implementation Status

In strict adherence to project constraints:
- **Implementation Authorization:** **NOT GRANTED**.
- **Milestone 1 Implementation Status:** **STRICTLY NOT STARTED**.
- **Execution Halted:** Work stopped immediately upon delivery of this design report and artifact synchronization.
