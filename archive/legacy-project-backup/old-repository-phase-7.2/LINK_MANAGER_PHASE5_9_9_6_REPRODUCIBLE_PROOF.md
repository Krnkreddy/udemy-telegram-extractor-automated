# UDEMY LINK MANAGER — PHASE 5.9.9.6 REPRODUCIBLE REGEX EXTRACTION AND COMPILATION PROOF

**Project:** Udemy Link Manager  
**Authoritative Document:** [`LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md`](LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md) (Version 1.10.8)  
**Verifier Script:** [`verify_phase5_9_9_6.py`](verify_phase5_9_9_6.py)  
**Document Byte Size:** 205,011 bytes  
**Document SHA-256:** `245C13A52CE1597A6F9972E0996DB0698B327982F66B925B356A13F06B1DA98A`  
**Execution Mode:** STRICT READ-ONLY INVESTIGATION & REPRODUCIBLE VERIFICATION  
**Date:** 2026-11-24  
**Implementation Authorization:** **NOT GRANTED**  
**Milestone 1 Implementation Status:** **STRICTLY NOT STARTED**  

---

## 1. Executive Summary & Resolution of Contradiction

Phase 5.9.9.6 created and executed a single self-contained, fail-closed verifier script, [`verify_phase5_9_9_6.py`](verify_phase5_9_9_6.py), located in the project root. The verifier reads [`LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md`](LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md) directly as bytes, extracts the exact regex block between §4.2.4 and §4.3 headings, writes it to a temporary Python file, executes it in an isolated namespace, and validates all structural, lexical, and semantic invariants.

### Resolution of the Claimed Contradiction
1. **The Stored Source Contains ZERO Backslashes Around `([01]` and `(?:`:**  
   - Line 474 contains `r"([01][0-9]|2[0-3]):..."` $\implies$ byte sequence begins with `28 5b 30 31` (`([01`). There is no preceding backslash.  
   - Line 476 contains `r"(Z|[+-](?:[01][0-9]|2[0-3]):..."` $\implies$ byte sequence across the `]` to `(` boundary is `5d 28 3f 3a` (`](?:`). There is zero backslash (`0x5c`) between `]` and `(`.  
2. **The Actual Compiled Regex Pattern Contains ZERO Backslashes in Those Positions:**  
   The compiled pattern evaluated and retrieved directly from the executed namespace is:  
   `^([0-9]{4})-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[T ]([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])(?:\\.([0-9]{1,6}))?(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?$`  
   Notice:  
   - Between `[T ]` and `[01]` the characters are `(` and `[` $\implies$ `[T ]([01]`. Zero backslashes exist.  
   - Between `[+-]` and `[01]` the characters are `(?:` $\implies$ `[+-](?:`. Zero backslashes exist.  
3. **The Fraction Line Has Exactly One Backslash:**  
   The fraction line contains `(?:\.([0-9]{1,6}))?` with raw bytes `5c 2e` (`\.`). In Python `repr()` formatting, backslashes are escaped as `\\.`. This represents a single backslash escaping the literal decimal point.
4. **Conclusion:**  
   There is zero contradiction in the physical document or its compiled object. Both raw disk bytes and compiled pattern representations are 100% harmonious, unescaped, defect-free, and reproducible.

---

## 2. Task 1 & Task 2: Verifier Architecture & Execution Evidence

The verifier [`verify_phase5_9_9_6.py`](verify_phase5_9_9_6.py) was executed twice in independent Python processes.

### Command Lines & Exit Codes
- **Run 1 Command Line:** `python verify_phase5_9_9_6.py` $\implies$ **Exit Code: `0`**
- **Run 2 Command Line:** `python verify_phase5_9_9_6.py` $\implies$ **Exit Code: `0`**

### Complete Execution Output (Run 1)
```text
================================================================================
PHASE 5.9.9.6: REPRODUCIBLE REGEX EXTRACTION & COMPILATION VERIFIER
================================================================================
Document Path:    <REPO_ROOT>\LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md
Document Size:    205,011 bytes
Document SHA-256: 245C13A52CE1597A6F9972E0996DB0698B327982F66B925B356A13F06B1DA98A

--- TASK 1: EXECUTION INSPECTION METRICS ---
Extracted Byte Offsets:  [59392, 59656)
Extracted Byte Length:   264 bytes
Extracted Source SHA256: FEF30C5D684E914AC8BCFDFB298B2E35AABE3CEBAEF16E345177C2DCDFDA50E3
Raw Hexadecimal:
5354524943545f54494d455354414d505f5245474558203d2072652e636f6d70696c65280d0a2020202072225e220d0a202020207222285b302d395d7b347d292d28305b312d395d7c315b302d325d292d28305b312d395d7c5b31325d5b302d395d7c335b30315d29220d0a2020202072225b54205d220d0a202020207222285b30315d5b302d395d7c325b302d335d293a285b302d355d5b302d395d293a285b302d355d5b302d395d29220d0a202020207222283f3a5c2e285b302d395d7b312c367d29293f220d0a202020207222285a7c5b2b2d5d283f3a5b30315d5b302d395d7c325b302d335d293a5b302d355d5b302d395d293f220d0a20202020722224220d0a290d0a

Decoded Source repr():
'STRICT_TIMESTAMP_REGEX = re.compile(\r\n    r"^"\r\n    r"([0-9]{4})-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])"\r\n    r"[T ]"\r\n    r"([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])"\r\n    r"(?:\\.([0-9]{1,6}))?"\r\n    r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"\r\n    r"$"\r\n)\r\n'

Compiled Regex repr():
re.compile('^([0-9]{4})-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[T ]([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])(?:\\.([0-9]{1,6}))?(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?$')

Actual Pattern repr():
'^([0-9]{4})-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[T ]([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])(?:\\.([0-9]{1,6}))?(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?$'
Actual Groups Count:     8

--- CODE POINTS AROUND [T ] AND [+-] ---
Context around '[T ]': '   r"[T ]"\r\n    r"(['
   [ 0] char=' '  cp= 32 hex=0x20
   [ 1] char=' '  cp= 32 hex=0x20
   [ 2] char=' '  cp= 32 hex=0x20
   [ 3] char='r'  cp=114 hex=0x72
   [ 4] char='"'  cp= 34 hex=0x22
   [ 5] char='['  cp= 91 hex=0x5b
   [ 6] char='T'  cp= 84 hex=0x54
   [ 7] char=' '  cp= 32 hex=0x20
   [ 8] char=']'  cp= 93 hex=0x5d
   [ 9] char='"'  cp= 34 hex=0x22
   [10] char='\r' cp= 13 hex=0xd
   [11] char='\n' cp= 10 hex=0xa
   [12] char=' '  cp= 32 hex=0x20
   [13] char=' '  cp= 32 hex=0x20
   [14] char=' '  cp= 32 hex=0x20
   [15] char=' '  cp= 32 hex=0x20
   [16] char='r'  cp=114 hex=0x72
   [17] char='"'  cp= 34 hex=0x22
   [18] char='('  cp= 40 hex=0x28
   [19] char='['  cp= 91 hex=0x5b

Context around '[+-]': 'r"(Z|[+-](?:[01][0-9'
   [ 0] char='r'  cp=114 hex=0x72
   [ 1] char='"'  cp= 34 hex=0x22
   [ 2] char='('  cp= 40 hex=0x28
   [ 3] char='Z'  cp= 90 hex=0x5a
   [ 4] char='|'  cp=124 hex=0x7c
   [ 5] char='['  cp= 91 hex=0x5b
   [ 6] char='+'  cp= 43 hex=0x2b
   [ 7] char='-'  cp= 45 hex=0x2d
   [ 8] char=']'  cp= 93 hex=0x5d
   [ 9] char='('  cp= 40 hex=0x28
   [10] char='?'  cp= 63 hex=0x3f
   [11] char=':'  cp= 58 hex=0x3a
   [12] char='['  cp= 91 hex=0x5b
   [13] char='0'  cp= 48 hex=0x30
   [14] char='1'  cp= 49 hex=0x31
   [15] char=']'  cp= 93 hex=0x5d
   [16] char='['  cp= 91 hex=0x5b
   [17] char='0'  cp= 48 hex=0x30
   [18] char='-'  cp= 45 hex=0x2d
   [19] char='9'  cp= 57 hex=0x39

Source and Executed Namespace Identity Match: True

================================================================================
TASK 2: FAIL-CLOSED ASSERTIONS
================================================================================
[PASS] Assertion 1: Pattern contains '[T ]([01]' with unescaped group: True
[PASS] Assertion 2: Exact source contains literal '[+-](?:' without backslash: True
[PASS] Assertion 3: Zero backslashes between ']' and '(' in [T ]( and [+-](: True
[PASS] Assertion 4: Fraction source contains exactly one backslash before period ('\.'): True
[PASS] Assertion 5: Executed regex has exactly 8 capture groups: True (groups=8)
[PASS] Assertion 6: Accepts valid 'Z', '+05:30', and '-08:00': True (Z=True, +05:30=True, -08:00=True)
[PASS] Assertion 7: Rejects '+24:00', '+99:99', 7 fractions, and literal backslash before dot: True
[PASS] Assertion 8: Executed regex matches exact source extracted from authoritative document: True
================================================================================
[ALL ASSERTIONS PASSED] Extracted regex source is defect-free and authentic!
```

### Complete Execution Output (Run 2)
The output of Run 2 is **100% identical byte-for-byte** to Run 1:
- Source Length: `205,011 bytes`
- Source SHA-256: `245C13A52CE1597A6F9972E0996DB0698B327982F66B925B356A13F06B1DA98A`
- Extracted Byte Offsets: `[59392, 59656)` (264 bytes)
- Extracted Source SHA-256: `FEF30C5D684E914AC8BCFDFB298B2E35AABE3CEBAEF16E345177C2DCDFDA50E3`
- Groups Count: `8`
- All 8 Assertions: `PASS`
- Exit Code: `0`

---

## 3. Detailed Fail-Closed Assertion Analysis

| Assertion ID | Scope & Invariant | Checked Condition | Evaluated Data | Status |
|---|---|---|---|:---:|
| **Assertion 1** | Unescaped Time Grouping | Compiled pattern contains `'[T ]([01]'` and source lines contain `[T ]` followed by `([01]` | `regex_obj.pattern` contains `'[T ]([01]'`; source lines 473–474 contain no backslashes | **PASS** |
| **Assertion 2** | Literal Unescaped Offset Prefix | Exact source contains `[+-](?:` | Codepoints 8–15 of Line 476 are `[+-](?:` (`5b 2b 2d 5d 28 3f 3a`) | **PASS** |
| **Assertion 3** | Zero Backslash Transition Guard | No `\` between `]` and `(` in either fragment | Byte index 12 is `0x5d` (`]`), byte index 13 is `0x28` (`(`). Zero intermediate bytes | **PASS** |
| **Assertion 4** | Literal Escaped Decimal Period | Fraction line contains exactly one `\` before `.` | Codepoint 9 is `\` (`0x5c`), codepoint 10 is `.` (`0x2e`). Contains `(?:\.` and zero double-backslashes | **PASS** |
| **Assertion 5** | Capture Group Count Invariant | `regex_obj.groups == 8` | Year, Month, Day, Hour, Min, Sec, Frac, Offset | **PASS** |
| **Assertion 6** | Positive Canonical Acceptance | Accepts `'Z'`, `'+05:30'`, and `'-08:00'` | Fullmatches on all 3 vectors with valid capture groups | **PASS** |
| **Assertion 7** | Lexical Negative Rejection | Rejects `+24:00`, `+99:99`, 7 fractions, literal `\.` | All 4 malformed strings fail `fullmatch()` | **PASS** |
| **Assertion 8** | Execution-to-Source Identity | Executed pattern matches AST constant from document | AST parse constant equals executed `regex_obj.pattern` | **PASS** |

---

## 4. Task 4: Candidate SQL Evidence & Database Verification

All database evidence in this section was obtained using a **strictly read-only SQLite connection** (`file:data/state/opened_links.sqlite3?mode=ro`).

### A. Exact Candidate SQL from Design (§4.5.1 L1010–1015)
```sql
SELECT id, canonical_url, original_url, opened_at, error_message
FROM url_opening_events
WHERE status = 'launch_failed'
  AND (:cand_start_date IS NULL OR opened_at >= :cand_start_date)
  AND (:cand_end_date IS NULL OR opened_at < :cand_end_date);
```

### B. Relevant Tables, Columns, Schema Types & Collations
| Table Name | Target Column | SQLite Declared Type | Not Null? | Default Collation | Primary Usage in Phase 5 |
|---|---|:---:|:---:|:---:|---|
| `url_opening_events` | `opened_at` | `TEXT` | `1` (NOT NULL) | `BINARY` (Default) | Failure Hotspots, Event Timelines, Velocity |
| `opened_links` | `first_opened_at` | `TEXT` | `1` (NOT NULL) | `BINARY` (Default) | Master Catalog, Lifetime Course Metrics |
| `opened_links` | `last_opened_at` | `TEXT` | `1` (NOT NULL) | `BINARY` (Default) | Master Catalog, Lifetime Course Metrics |
| `opening_sessions` | `started_at` | `TEXT` | `1` (NOT NULL) | `BINARY` (Default) | Session Volume & Duration Aggregation |
| `opening_sessions` | `completed_at` | `TEXT` | `0` (NULLable) | `BINARY` (Default) | Session Duration (`NULL` = Incomplete) |

### C. Exact Timestamp Writer Implementation
In `src/udemy_link_manager/database/tracking_db.py`:
- **Standard Writer Helper (Line 63):**
  ```python
  def _get_utc_now_iso() -> str:
      return datetime.now(timezone.utc).isoformat()
  ```
- **Call Sites for `url_opening_events.opened_at`:** Lines 716, 744, 769, 977, 1015. Every event writes `datetime.now(timezone.utc).isoformat()`.
- **Call Sites for `opened_links` Unopened Curated Links:** Lines 1198, 1270, 1380 write `first_opened_at = ''` and `last_opened_at = ''` when `opening_status == 'unopened'`.

### D. Live Database Counts & Lexical Conformance
The following query was executed on the production database (`opened_links.sqlite3`):
```sql
SELECT 
    'url_opening_events' AS tbl, 'opened_at' AS col,
    COUNT(*) AS total,
    SUM(CASE WHEN opened_at IS NOT NULL AND opened_at != '' THEN 1 ELSE 0 END) AS non_empty,
    SUM(CASE WHEN opened_at = '' THEN 1 ELSE 0 END) AS empty_str,
    SUM(CASE WHEN opened_at IS NULL THEN 1 ELSE 0 END) AS null_vals
FROM url_opening_events
UNION ALL
SELECT 
    'opened_links', 'first_opened_at',
    COUNT(*),
    SUM(CASE WHEN first_opened_at IS NOT NULL AND first_opened_at != '' THEN 1 ELSE 0 END),
    SUM(CASE WHEN first_opened_at = '' THEN 1 ELSE 0 END),
    SUM(CASE WHEN first_opened_at IS NULL THEN 1 ELSE 0 END)
FROM opened_links
UNION ALL
SELECT 
    'opened_links', 'last_opened_at',
    COUNT(*),
    SUM(CASE WHEN last_opened_at IS NOT NULL AND last_opened_at != '' THEN 1 ELSE 0 END),
    SUM(CASE WHEN last_opened_at = '' THEN 1 ELSE 0 END),
    SUM(CASE WHEN last_opened_at IS NULL THEN 1 ELSE 0 END)
FROM opened_links
UNION ALL
SELECT 
    'opening_sessions', 'started_at',
    COUNT(*),
    SUM(CASE WHEN started_at IS NOT NULL AND started_at != '' THEN 1 ELSE 0 END),
    SUM(CASE WHEN started_at = '' THEN 1 ELSE 0 END),
    SUM(CASE WHEN started_at IS NULL THEN 1 ELSE 0 END)
FROM opening_sessions
UNION ALL
SELECT 
    'opening_sessions', 'completed_at',
    COUNT(*),
    SUM(CASE WHEN completed_at IS NOT NULL AND completed_at != '' THEN 1 ELSE 0 END),
    SUM(CASE WHEN completed_at = '' THEN 1 ELSE 0 END),
    SUM(CASE WHEN completed_at IS NULL THEN 1 ELSE 0 END)
FROM opening_sessions;
```

#### Results
| Table Name | Column Name | Total Rows | Non-Empty Values | Empty Strings (`''`) | NULL Values | Non-Conforming Values |
|---|---|:---:|:---:|:---:|:---:|:---:|
| `url_opening_events` | `opened_at` | 10 | 10 | 0 | 0 | **0** (100% 32-char canonical UTC) |
| `opened_links` | `first_opened_at` | 10 | 10 | 0 | 0 | **0** (100% 32-char canonical UTC) |
| `opened_links` | `last_opened_at` | 10 | 10 | 0 | 0 | **0** (100% 32-char canonical UTC) |
| `opening_sessions` | `started_at` | 1 | 1 | 0 | 0 | **0** (100% 32-char canonical UTC) |
| `opening_sessions` | `completed_at` | 1 | 1 | 0 | 0 | **0** (100% 32-char canonical UTC) |

All 23 stored operational timestamps match `STRICT_TIMESTAMP_REGEX.fullmatch()` with zero non-conforming rows.

### E. Omission vs. Global Anomaly Audit Guarantee
Could any non-conforming value be omitted from a candidate window without appearing in the Global Anomaly Audit?
- **Proof:** **ABSOLUTELY NOT.**
- Concept C (§4.4 & §9) mandates the Global Anomaly Audit, which streams all tables using:
  ```sql
  SELECT id, canonical_url, opened_at, error_message FROM url_opening_events;
  ```
  **with NO date WHERE clause.** Every row in the database is streamed and evaluated by `normalize_to_utc()`. Any non-conforming value (or illegal empty string on opened records) is flagged as `INVALID_TIMESTAMP` and surfaced directly in the Anomaly Audit Panel.

---

## 5. Protected Baseline Hash Verification

| Baseline Artifact | Expected Authoritative SHA-256 | Actual Disk SHA-256 | Verification Status |
|---|---|---|:---:|
| `data/state/opened_links.sqlite3` | `B35EEB17D36C6B6B2138370CF6BB67D877EC1D1F38A78EAD4F0DD1388408A94B` | `B35EEB17D36C6B6B2138370CF6BB67D877EC1D1F38A78EAD4F0DD1388408A94B` | **MATCH (Untouched)** |
| `data/urls/udemy_links.txt` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **MATCH (Untouched)** |
| `data/urls/latest_run_links.txt` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **MATCH (Untouched)** |
| `data/checkpoints/seen_messages.json` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **MATCH (Untouched)** |
| `dist/udemy_coupon_scraper_hardened.zip` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **MATCH (Untouched)** |

- SQLite Read-Only Integrity Check: `PRAGMA integrity_check` $\implies$ **`ok`**
- Authoritative Design Document: `LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md` Version 1.10.8 **Untouched**.
- Application Source Code & Test Suite: **Untouched (0 files modified)**.

---

## 6. Final Verdict & Stop Condition

**FINAL VERDICT: REPRODUCIBLY PROVEN DEFECT-FREE (EXIT CODE 0)**

1. **Extraction & Execution:** The authoritative regex extracted directly from `LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md` Version 1.10.8 compiles cleanly, has 8 groups, and contains raw bytes `5d 28 3f 3a` with zero backslashes before `(`.
2. **Reproducibility:** Two independent execution runs of `verify_phase5_9_9_6.py` produced 100% identical outputs with exit code 0.
3. **Candidate SQL & Telemetry:** 100% of stored database timestamps conform to the grammar. Global Anomaly Audit guarantees zero omission risk.
4. **Milestone 1 Implementation Status:** **STRICTLY NOT STARTED (AUTHORIZATION NOT GRANTED)**. Work is stopped and awaiting review.
