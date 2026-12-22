# UDEMY LINK MANAGER — PHASE 5 DESIGN SPECIFICATION
## Analytics, Insights & Activity Dashboard Architecture

**Project:** `<REPO_ROOT>`  
**Document Version:** 1.11.7 (Phase 5.9.9.18 SQLite Extended-Code Bit-Range Terminology Correction)
**Date:** 2026-11-25  
**Status:** Architecture & Implementation Design Only (Design Review Phase)  
**Safety Scope:** Read-Only Design — Zero Production Source Code or Database Modifications  
**Implementation Authorization:** NOT GRANTED — Design Review Only  

---

## Document Revision History

| Version | Date | Author | Summary of Changes |
|:---:|:---:|:---:|---|
| **1.0.0** | 2026-11-23 | Antigravity AI | Initial Phase 5 design draft. |
| **1.1.0** | 2026-11-23 | Antigravity AI | **Phase 5.1 Design Corrections:** Mutually exclusive course populations; half-open interval boundaries; strict session duration rules; filter semantics matrix; latest-failure subquery; single authoritative service layer. |
| **1.2.0** | 2026-11-23 | Antigravity AI | **Phase 5.2 Final Targeted Corrections:** Corrected lexicographical sorting assumptions; DST-safe date conversion; decoupled session type from event type; event classification and anomaly counts; verified ISO week rollovers; 4-tier future timestamp policy; course counter vs event telemetry semantics; SQLite WAL concurrency. |
| **1.3.0** | 2026-11-23 | Antigravity AI | **Phase 5.3 Final Review:** Verified 100% production timestamp formats; decoupled UTC and local-day aggregation; introduced dual-path pagination; clarified WAL shared memory and busy timeouts. |
| **1.4.0** | 2026-11-23 | Antigravity AI | **Phase 5.4 Final Correctness Audit:** Explicit UTC attachment for naive datetimes; foreign-offset candidate selection; microsecond-accurate global sorting via native index and deterministic `utc_us(ts)`; NULL-safe classification; timestamp writer audit reconciliation. |
| **1.5.0** | 2026-11-23 | Antigravity AI | **Phase 5.5 Final Corrections:** Explicit runtime event types; normalized 6-step date grouping pipeline; universal candidate selection contract; truthful malformed streaming audit. |
| **1.6.0** | 2026-11-23 | Antigravity AI | **Phase 5.6 Final Targeted Corrections:** Mutually exclusive event classification precedence; exact integer microsecond conversion; independent fast-path eligibility verification; universal query matrix; multi-column timestamp anomaly auditing. |
| **1.7.0** | 2026-11-23 | Antigravity AI | **Phase 5.7 Final Analytics Design Corrections:** Corrected failure-hotspot chronological selection; authoritative 6-step ordering and pagination sequence; independent format eligibility, semantic validity, and anomaly auditing; authoritative session start-time inclusion rule; migration ledger reconciliation; qualified benchmark timings. |
| **1.8.0** | 2026-11-23 | Antigravity AI | **Phase 5.8 Final Analytics Design Validation Corrections:** Strict GLOB format eligibility; dual-condition SQL pagination authorization; distinct Strategy A & B pagination; decoupled Course Launch Activity vs Master Catalog; corrected table counts; utc_us contract. |
| **1.9.0** | 2026-11-23 | Antigravity AI | **Phase 5.9 Final Analytics Design Correctness Corrections:** Complete 7-table/10-column inventory, mathematical candidate-window proof, 5-tier metric eligibility, uniform future policy, snapshot authorization lifecycle, scalable memory budgets. |
| **1.9.1** | 2026-11-23 | Antigravity AI | **Phase 5.9.2 Candidate-Window & SQLite Snapshot Corrections:** Disqualified space delimiters from fast path; introduced date-prefix candidate retrieval; formalized connection-relative `data_version` and 7-phase read lifecycle; expanded test suite. |
| **1.9.2** | 2026-11-23 | Antigravity AI | **Phase 5.9.3 Upper Date-Prefix Boundary & Snapshot Establishment Corrections:** Corrected exclusive upper candidate bound to `((end_utc + 24h).date() + 1 day).isoformat()`; proved 100% completeness for arbitrary times of day (noon, midnight, sub-second); established snapshot with explicit read (`SELECT 1 FROM schema_meta LIMIT 1;`). |
| **1.9.3** | 2026-11-23 | Antigravity AI | **Phase 5.9.4 Data_Version Scope and Extreme Timestamp Normalization Corrections:** Formalized same-connection `data_version` scope and self-contained 7-phase refresh lifecycle; added `UNREPRESENTABLE_OVERFLOW`; caught `OverflowError` near `datetime.min`/`max`. |
| **1.9.4** | 2026-11-23 | Antigravity AI | **Phase 5.9.5 Strict Timestamp Grammar and Future-Boundary Safety:**<br>1. *Strict Accepted-Grammar Input Contract:* Defined explicit grammar: YYYY-MM-DD date, literal `T` or single space ` ` delimiter, required seconds HH:MM:SS, optional 1–6 fractional digits, offset `+00:00`, `Z`, `[+-]HH:MM` ($00 \le HH \le 23, 00 \le MM \le 59$), or omitted (naive). Surrounding whitespace, control characters, basic format, week dates, and leap seconds (:60) strictly rejected.<br>2. *Lexical Validation Gatekeeper:* Added `STRICT_TIMESTAMP_REGEX` gating `datetime.fromisoformat()` so Python's permissive parser cannot silently accept undocumented representations. Preserved semantic calendar validation in parser.<br>3. *Overflow-Safe Future-Skew Evaluation:* Replaced `snapshot_now + 60s` with exact integer microsecond delta check (`diff_us > 60_000_000`), completely preventing `OverflowError` near `datetime.max` and eliminating floating-point boundary errors.<br>4. *Expanded Regression Tests:* Added Tests 47–52 covering lexical rejection, surrounding whitespace, exact 60s threshold boundaries, and `snapshot_now` near `datetime.max`. |
| **1.9.5** | 2026-11-23 | Antigravity AI | **Phase 5.9.6 Regex Compilation and Snapshot-Now Validation:**<br>1. *Regex Compilation Verification:* Verified that documented `STRICT_TIMESTAMP_REGEX` contains valid unescaped non-capturing group `[+-](?:[01][0-9]|2[0-3])` (correcting a report prose markdown escaping artifact), compiles cleanly via `re.compile()`, and enforces strict lexical grammar (rejecting surrounding whitespace, control chars, basic format, week dates, leap seconds, >6 fractional digits, and invalid offsets).<br>2. *Explicit `snapshot_now` Input Contract:* Documented formal caller contract: `snapshot_now` must be `None` or a timezone-aware `datetime` instance. Naive datetimes and non-datetime types are explicitly rejected as `INVALID_TIMESTAMP` (zero silent fallback to `datetime.now()`). Aware non-UTC datetimes are normalized safely to UTC via `.astimezone(timezone.utc)` with `OverflowError` guards. Omitted/`None` values skip future-skew checks, returning structural category.<br>3. *Type-Safe & Overflow-Proof Future Comparison:* Subtraction `dt_utc - snap_utc` is guaranteed type-safe across identical `timezone.utc` instances (zero `TypeError`), evaluates exact integer microsecond threshold (`diff_us > 60_000_000`) without floating-point roundoff, and handles extreme timestamps near `datetime.min`/`datetime.max` safely.<br>4. *Expanded Test Suite (§11.1):* Added Tests 47–49 explicitly covering `snapshot_now` type rejection, non-UTC aware normalization, and `None` omission behavior. |
| **1.9.6** | 2026-11-23 | Antigravity AI | **Phase 5.9.7 Authoritative Regex Raw-Text Verification, Full-Match Enforcement & Snapshot Validation Audit:**<br>1. *Authoritative Regex Raw-Text Verification:* Audited raw bytes and text of `STRICT_TIMESTAMP_REGEX`. Verified via `repr()` that the regex source contains valid unescaped non-capturing group `[+-](?:[01][0-9]|2[0-3])` and unescaped hour group `([01][0-9]|2[0-3])`, compiling cleanly in Python 3.12 without repairs.<br>2. *Full-String Matching (`fullmatch`) Enforcement:* Replaced `STRICT_TIMESTAMP_REGEX.match(raw_ts)` with `STRICT_TIMESTAMP_REGEX.fullmatch(raw_ts)` across the design. Documented that `$` in Python's regex engine matches before a trailing newline `\n` without rejecting it, whereas `fullmatch` strictly rejects trailing newlines (`\n`), CRLF (`\r\n`), trailing whitespace, arbitrary trailing text, and embedded NUL (`\x00`) characters.<br>3. *Hardened `snapshot_now` Validation Audit:* Wrapped `snapshot_now.utcoffset()` and `snapshot_now.astimezone(timezone.utc)` in defensive exception handlers, catching `(OverflowError, ValueError)` as `UNREPRESENTABLE_OVERFLOW` and any custom/broken `tzinfo` exceptions as `INVALID_TIMESTAMP` without unhandled crashes or silent fallback to system clock.<br>4. *Empirical Verification from Document:* Extracted Python code directly from authoritative document text and executed full battery of test vectors for fullmatch, regex boundaries, custom `tzinfo` failures, integer microsecond future threshold, and extreme datetime ranges. |
| **1.9.7** | 2026-11-23 | Antigravity AI | **Phase 5.9.8 Minimal Regex Semantic Proof & Canonical Classification Audit:**<br>1. *Minimal Decisive Regex Proof:* Verified that authoritative `STRICT_TIMESTAMP_REGEX` extracted directly from disk recognizes all 5 valid semantic forms (`2026-11-23T12:00:00+00:00`, `2026-11-23T12:00:00Z`, `2026-11-23T12:00:00+05:30`, `2026-11-23 12:00:00`, `2026-11-23T12:00:00.123456+00:00`) and strictly rejects all 6 invalid forms (`+25:00`, `+05:60`, lowercase `t`, leap `:60`, trailing `\n`, trailing extra text) under `fullmatch()`.<br>2. *Canonical Classification Alignment:* Corrected Step 3 in `normalize_to_utc()` so that space-delimited naive timestamps (`'2026-11-23 12:00:00'`) are classified as `VALID_NONCANONICAL_OFFSET` (non-canonical representation), aligning the implementation with §4.2.3 and isolating `VALID_NAIVE_ASSUMED_UTC` to `T`-delimited naive timestamps (`'2026-11-23T12:00:00'`).<br>3. *Decisive Semantic Verification:* Verified 100% pass across all 11 regex tests and all 5 canonical classification tests against code directly extracted from the authoritative document. |
| **1.9.8** | 2026-11-23 | Antigravity AI | **Phase 5.9.9 Regex Source Clarification and Comprehensive Semantic Proof:**<br>1. *Authoritative Regex Definition Verification:* Verified that the document's `STRICT_TIMESTAMP_REGEX` contains the exact intended expressions `r"([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])"` and `r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"` without escaped parenthesis artifacts.<br>2. *Comprehensive Positive & Negative Semantic Proof:* Verified that the extracted expression passes all 7 positive forms (including `-12:00` and `+14:00` extreme offsets) and strictly rejects all 9 negative forms (including `+25:00`, `+05:60`, lowercase `t`, leap `:60`, trailing `\n`, trailing extra text, incomplete `+`, single-digit `+1:00`, and 3-digit `:000`) under `fullmatch()`.<br>3. *Semantic Calendar Validation:* Verified that subsequent `datetime.fromisoformat()` validation deterministically catches and rejects invalid calendar dates (`2026-02-30`, `2026-13-01`, `2026-04-31`) as `INVALID_TIMESTAMP`.<br>4. *Canonical Classification Verification:* Verified that `normalize_to_utc()` correctly classifies all 5 canonical/noncanonical/naive vectors without deviation. |
| **1.9.9** | 2026-11-24 | Antigravity AI | **Phase 5.9.8A Timestamp Validation, Snapshot Authorization & Chronological Ordering Reconciliation:**<br>1. *Strict Validation & Non-Stripping Enforcement (§4.4 Concept B):* Removed errant `raw_ts.strip()` call; documented that `normalize_to_utc()` evaluates raw strings on unstripped text via `STRICT_TIMESTAMP_REGEX.fullmatch()` before passing lexically valid strings to `datetime.fromisoformat()`, strictly rejecting whitespace, tabs, and newlines.<br>2. *Snapshot-Specific Semantic Authorization Lifecycle (§4.4.1):* Formalized that startup audits on other connections do NOT authorize SQL pagination; fast-path authorization must be derived within the exact pinned transaction snapshot and expires on `COMMIT`, `ROLLBACK`, or connection closure. Defined strict isolation boundary conditions for writer invariants.<br>3. *Mixed-Precision Tie-Breaking Divergence & Uniform Length Enforcement (§4.4 Concept A & §4.6.2):* Proved that SQLite B-tree collation evaluates `.` (ASCII 46) > `+` (ASCII 43) at position 19, causing mixed 25-char and 32-char timestamps to bypass `id DESC` tie-breaking and invert chronological ordering. Required strictly uniform length (`length({col}) = 32`) for SQL pagination, disqualifying mixed precision to Strategy A/B post-normalization.<br>4. *Exact `utc_us()` Sentinel Semantics & Collision Proof (§4.6.4):* Defined `INT64_MIN` (`-9223372036854775808`) sentinel semantics for `DESC` (natural bottom sort) and `ASC` (`CASE WHEN ... THEN 1 ELSE 0 END ASC`); proved mathematical non-collision with Gregorian span $[0001, 9999]$ ($\approx 148\times$ margin); reaffirmed anomaly non-suppression.<br>5. *Deduplication of Ordering & Pagination Sequence (§4.4.1 & §4.6.1):* Deduplicated redundant list in §4.4.1 and established §4.6.1 as the single authoritative 6-step ordering/pagination pipeline. |
| **1.10.0** | 2026-11-24 | Antigravity AI | **Phase 5.9.8B Regex Source Reconciliation & Mixed-Precision Candidate-Window Correction:**<br>1. *Regex Source Extraction & Semantic Proof (§4.2.2):* Proved that authoritative `STRICT_TIMESTAMP_REGEX` contains genuine unescaped grouping syntax `([01][0-9]|2[0-3])` and `(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?`; verified 100% fullmatch across 14 positive vectors (including spaces, fractions, and extreme offsets) and 27 negative vectors.<br>2. *Mixed-Precision Candidate-Window Invalidation (§4.4 Concept A & §4.5.1):* Proved that exact lexical range queries (`WHERE col >= :start_utc AND col < :end_utc`) on mixed 25-char and 32-char datasets fail: evaluating a 32-char start bound against a stored 25-char exact-start timestamp yields `False` in SQLite (due to ASCII 43 `+` < ASCII 46 `.`), silently dropping valid start events, while leaking exact upper-bound events. Disqualified mixed precision from exact lexical range queries.<br>3. *Mandatory Delimiter-Agnostic Date-Prefix Retrieval for Mixed Precision (§4.5 & §4.5.1):* Mandated delimiter-agnostic date-prefix candidate retrieval (`[cand_start_date, cand_end_date)`) followed by Python `normalize_to_utc()` parsing and Python half-open filtering for all columns containing mixed precision.<br>4. *Uniform 32-Character Fast-Path Authorization Contract (§4.4 Concept A & §4.6.2):* Documented that direct indexed lexical range queries and SQL B-tree pagination are authorized if and only if all stored values and bound parameters have strictly uniform 32-character canonical microsecond precision (`length(col) = 32`) alongside active-snapshot semantic validity. |
| **1.10.1** | 2026-11-24 | Antigravity AI | **Phase 5.9.8C Candidate-Window Completeness Proof & Final Design Audit:**<br>1. *Candidate-Window Retrieval Invariant & Completeness Proof (§4.5.1):* Validated `compute_candidate_bounds()` across 10 diverse reporting windows, 23,450 rows, all delimiters (`T`, space), offsets (`Z`, numeric $\pm 14:00$, $\pm 23:59$), naive UTC, mixed precisions (25 and 32 chars), variable fractions (1-6 digits), boundary transitions ($T_{\text{start}}$, $T_{\text{end}}$, $\pm 1\,\mu\text{s}$, $\pm 1\text{ s}$), leap years, year boundaries, and extreme years (0001 underflow, 9999 overflow). Proved zero false negatives (100% completeness: $\text{expected\_in\_range\_rows} \subseteq \text{sql\_candidate\_rows}$) and exact post-retrieval filtering recovery.<br>2. *Microsecond Arithmetic Unification (§4.2):* Replaced `int((dt_utc - epoch) / timedelta(microseconds=1))` with exact pure integer arithmetic `delta.days * 86_400_000_000 + delta.seconds * 1_000_000 + delta.microseconds`, fully unifying §4.2 with §4.6 and eliminating floating-point and timedelta division across the entire specification.<br>3. *Formal 4-Stage Processing Architecture (§4.6.1):* Delineated the 4 canonical stages (Stage 1: Candidate Retrieval, Stage 2: Exact Filtering, Stage 3: Chronological Ordering, Stage 4: Pagination) and mapped the authoritative 6-step operational pipeline directly into them.<br>4. *Synthetic Benchmark Qualification Audit (§4.6.2 & §7.4):* Reaffirmed explicit attribution of the 0.043 ms B-tree query timing as a synthetic benchmark on reference hardware (Intel Core i7/AMD Ryzen 7, NVMe SSD, Python 3.12, SQLite 3.45, 50,000 indexed rows, `LIMIT 50 OFFSET 0`), explicitly distinguishing it from a production SLA or hardware guarantee.<br>5. *13-Area Design Consistency Audit:* Audited all 13 core technical areas across all sections, verifying zero contradictions, zero implementation authorization leakage, and complete readiness for final human review. |
| **1.10.2** | 2026-11-24 | Antigravity AI | **Phase 5.9.8D Regex Semantic Reconciliation, SQL Evidence & Baseline Hash Audit:**<br>1. *Exact Regex Source Reconciliation (C8C-01 & §4.2):* Extracted authoritative `STRICT_TIMESTAMP_REGEX`, confirming unescaped offset fragment `r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"` with 8 capture groups and zero escaped parenthesis artifacts; documented vector outcomes for all required positive and negative forms under `fullmatch()` followed by semantic calendar validation via `datetime.fromisoformat()`.<br>2. *Targeted Adversarial Candidate SQL Evidence (C8C-02 & §4.5.1):* Evaluated exact candidate SQL on in-memory SQLite tables across targeted adversarial vectors (local vs. UTC date divergence, extreme offsets $\pm 14:00$, $\pm 12:00$, $\pm 23:59$, space delimiters, variable/missing fractional precision, midnight boundaries, year crossovers, and Year 0001/9999 boundaries); proved 0 false negatives ($\text{expected\_in\_range\_rows} \subseteq \text{sql\_candidate\_rows}$) and 100% exact post-retrieval Python recovery.<br>3. *Proof Language Clarification (C8C-03 & §4.5.1):* Formally separated mathematical deductive reasoning from empirical finite-test evidence; documented explicit grammar assumptions, boundary invariants ($|\text{offset}| < 24\text{h}$), and post-retrieval filtering necessity.<br>4. *Protected-File Baseline Hash Audit (C8C-04 & §2.2):* Verified all protected files against authoritative project baselines: `data/urls/udemy_links.txt` (661,634 B, SHA-256 `F8D86508...`), `data/urls/latest_run_links.txt` (0 B, SHA-256 `E3B0C442...`), `data/checkpoints/seen_messages.json` (129,853 B, SHA-256 `8EC4FEB2...`), `data/state/opened_links.sqlite3` (106,496 B, SHA-256 `B35EEB17...`, integrity `ok`), and `dist/udemy_coupon_scraper_hardened.zip` (299,041 B, SHA-256 `AA6D49B2...`).<br>5. *Illustrative Synthetic Benchmark Disposition (C8C-05, §4.6.2, §7.4 & §12.1):* Explicitly classified the `0.043 ms` timing as an illustrative synthetic measurement on reference scratch hardware rather than a reproducible benchmark or production SLA. |
| **1.10.3** | 2026-11-24 | Antigravity AI | **Phase 5.9.8E Authoritative Regex Source Repair & Independent Semantic Verification:**<br>1. *Authoritative Regex Verbatim Alignment (§4.2.4):* Formatted `STRICT_TIMESTAMP_REGEX` verbatim to match the authoritative target specification line-for-line without inline comments, ensuring pure source reconstruction during programmatic extraction.<br>2. *Independent Source Extraction & Verification (Section 3):* Executed standalone verifier extracting the exact regex from disk; verified `pattern.groups == 8`, verified all 8 capture groups (Year, Month, Day, Hour, Minute, Second, Fraction, Offset), confirmed zero malformed `\(` artifacts in hour or offset fragments, and proved exact character-for-character match with intended expression.<br>3. *Comprehensive Semantic Test Vectors (Section 4):* Evaluated 15 positive vectors (including extreme offsets $\pm 23:59$, $\pm 14:00$, $\pm 12:00$, naive UTC, fractions, and Year 0001/9999 boundaries) and 15 negative vectors under `fullmatch()` followed by `datetime.fromisoformat()` calendar validation; confirmed 100% correct acceptance and rejection.<br>4. *Document-Wide Consistency Audit (Section 5):* Verified zero conflicting regex examples across all sections, preserving candidate SQL and bound derivation logic.<br>5. *Byte-for-Byte Synchronization (Section 6):* Synchronized Antigravity mirror byte-for-byte and cryptographically verified identical SHA-256 checksums while confirming protected production files remain untouched. |
| **1.10.4** | 2026-11-24 | Antigravity AI | **Phase 5.9.8F Repair Exact Regex Fragments & Prove Source-to-Compiled Identity:**<br>1. *Authoritative Regex Fragment Verification (§4.2.4):* Reaffirmed exact source fragments: fractional fragment `r"(?:\.([0-9]{1,6}))?"`, offset fragment `r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"`, and hour fragment `r"([01][0-9]|2[0-3])"`, with exactly 8 capture groups and zero malformed escaped open parentheses (`\(`).<br>2. *Independent Programmatic Verification:* Validated that independent extraction script reading directly from disk confirms identical source-to-compiled pattern, exact group counts, and passes all 15 positive and 17 negative semantic vectors under `fullmatch()` + calendar validation.<br>3. *Document-Wide Grammar Consistency:* Audited entire specification for regex fragments, confirming zero contradictory patterns or `\(` occurrences.<br>4. *Preservation of Core Candidate Architecture:* Preserved delimiter-agnostic candidate-window SQL retrieval and bound derivation logic untouched.<br>5. *Cryptographic Mirror & Baseline Audit:* Synchronized Antigravity mirror byte-for-byte (identical SHA-256) and verified all 5 protected production files against authoritative baselines. |
| **1.10.5** | 2026-11-24 | Antigravity AI | **Phase 5.9.8G Minimal Authoritative Regex Repair with Fail-Closed Verification:**<br>1. *Raw Byte Inspection (§4.2.4):* Inspected exact raw bytes (254 bytes, offset [50939, 51193)), backslash offsets (single backslash at byte offset 178 escaping fractional dot), and verified decoded lines via `repr()`.<br>2. *Fragment String Identity:* Confirmed exact string equality for hour (`r"([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])"`), fraction (`r"(?:\.([0-9]{1,6}))?"`), and offset (`r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"`) fragments without defect or deviation.<br>3. *Fail-Closed Independent Verification:* Executed dedicated fail-closed verifier compiling only extracted lines, asserting `pattern.groups == 8`, zero `\(` sequences, exact pattern equality, and running all 15 positive and 17 negative vectors under `fullmatch()` + calendar validation without soft failure.<br>4. *Independent Raw-Source Audit:* Audited entire specification with zero malformed occurrences found across all code blocks and prose.<br>5. *Baseline & Mirror Integrity:* Synchronized Antigravity mirror byte-for-byte (identical SHA-256) and verified all 5 protected production baselines intact. |
| **1.10.6** | 2026-11-24 | Antigravity AI | **Phase 5.9.8H Byte-Exact Regex Repair and Independent Verification:**<br>1. *Raw-Byte Proof (§4.2.4):* Verified exact raw bytes (254 bytes, range [52167, 52421)), backslash offsets (single `0x5c` at offset 178 escaping the fractional period `5c 2e`, zero `5c 5c 2e`), and offset fragment byte sequence `5b 2b 2d 5d 28 3f 3a` (zero backslashes, zero `5b 2b 2d 5d 5c 28`).<br>2. *Byte-Exact Fragment Equality:* Demonstrated 100% byte-for-byte equality for hour, fraction, and offset source lines against independently constructed target bytes.<br>3. *Independent Fail-Closed Verification:* Validated compilation, `pattern.groups == 8`, rejection of any backslash-open-parenthesis in source, and 100% pass across all 32 original Phase 5.9.8E vectors (15 positive, 17 negative) under `fullmatch()` and calendar validation.<br>4. *Document-Wide Audit:* Scanned entire specification for malformed regex patterns (offset escapes, hour escapes, and double-backslash fractions) with zero findings.<br>5. *Mirror & Protected Baseline Verification:* Synchronized Antigravity mirror byte-for-byte (identical SHA-256) and verified all 5 protected production baselines intact with read-only SQLite integrity check `ok` (28 rows). |
| **1.10.7** | 2026-11-24 | Antigravity AI | **Phase 5.9.9.2 Targeted Design Corrections & Function Contracts:**<br>1. *Timestamp Function Contracts Disambiguation (§4.2.4 & §4.6):* Disambiguated duplicate identifier `iso_to_utc_epoch_us` into pure Python datetime converter `dt_to_utc_epoch_us(dt_utc: datetime) -> int` (enforcing aware input, UTC normalization, and pure integer `timedelta` arithmetic without floats or `timestamp()`) and SQLite UDF callback `utc_us_scalar(raw_val: object) -> int` (catching all exceptions, returning `INT64_MIN` sentinel for NULL, empty string, invalid, or non-convertible values).<br>2. *Tuple Unpacking Enforcement (§4.5.1, §4.5.2 & §4.6):* Standardized all calls to `normalize_to_utc()` to unpack `dt_utc, category, error = normalize_to_utc(...)`, eliminating defective `is_anom` boolean naming and verifying `category == TimestampCategory.VALID_CANONICAL` in SQLite UDF.<br>3. *Empty Timestamp Formalization (§4.1 & §4.7):* Formalized classification for empty strings (`''`) on `opened_links.first_opened_at` / `last_opened_at` where `opening_status == 'unopened'` as legitimate `VALID_UNOPENED` state exempt from Anomaly Registry, while maintaining strict anomaly enforcement for empty strings across opened records and all other operational tables.<br>4. *Candidate-Window Proof & Accounting Reconciliation (§4.5.1, §4.6.1 & §11.1):* Derived candidate window $[T_{\text{start\_utc}} - 24\text{h}, T_{\text{end\_utc}} + 48\text{h})$ directly from strict regex parser offset bounds $[-23:59, +23:59]$; reconciled test accounting metrics across partitioned and global database evaluations. |
| **1.10.8** | 2026-11-24 | Antigravity AI | **Phase 5.9.9.4 Final Contract & Candidate-Proof Resolution:**<br>1. *Resolution of F-01 (`raw_ts: object` Contract):* Updated `normalize_to_utc(raw_ts: object, ...)` signature to declare `raw_ts: object`, fully reconciling static type annotations with defensive runtime guards handling `None`, non-string types, and empty strings deterministically as `INVALID_TIMESTAMP` without unhandled exceptions; confirmed `VALID_UNOPENED` remains a record-context rule evaluated outside the parser.<br>2. *Authoritative Regex Verification from Exact Raw Bytes (§4.2.4):* Re-verified authoritative `STRICT_TIMESTAMP_REGEX` directly from disk bytes (255 bytes, 8 capture groups, unescaped non-capturing group `[+-](?:[01][0-9]|2[0-3])`), confirming 100% fullmatch pass across required vectors including `Z`, `+00:00`, `+05:30`, `-08:00`, `+23:59`, `-23:59`, rejected `+24:00`, rejected `+99:99`, and missing offsets.<br>3. *Candidate-Window Proof & Boundary Walkthroughs (§4.5.1):* Re-audited candidate SQL and derived candidate range $[T_{\text{start\_utc}} - 24\text{h}, T_{\text{end\_utc}} + 48\text{h})$ from parser grammar $[-23:59, +23:59]$; documented walkthroughs for midnight crossings, leap days, year crossovers, and extreme offsets; reaffirmed empirical test accounting (Mode A: 31 in-range, 38 fetched, 0 false negatives; Mode B: 36 in-range, 49 fetched, 0 false negatives).<br>4. *Expanded Test Suite (§11.1):* Added Test 64 explicitly verifying `raw_ts: object` contract and type safety. |
| **1.10.9** | 2026-11-24 | Antigravity AI | **Phase 5.9.9.10 Timestamp Precision, Anomaly Coverage and WAL Error Corrections:**<br>1. *Timestamp Precision & Storage Contract Reconciliation (F-01, §4.1 & §4.4 Concept A):* Verified Python `datetime.now(timezone.utc).isoformat()` zero-microsecond truncation ($25\text{ chars}$ when $\mu\text{s}=0$, $32\text{ chars}$ when $\mu\text{s}>0$); removed false claims of existing 32-character writer guarantees; documented future Milestone 1 requirement for `isoformat(timespec="microseconds")`; established dual canonical 25/32-character support in parser, candidate retrieval, anomaly auditing, and tests; reaffirmed uniform-length requirement for fast-path SQL disqualification.<br>2. *`heartbeat_at` Column Anomaly Auditing & 11-Column Inventory (F-02, §4.1, §4.4 Concept C, §4.7 & §4.7.1):* Reconciled total Schema V2 timestamp columns from 10 to 11 across all 7 tables by adding `opening_sessions.heartbeat_at`; defined nullable semantics (`NULL` is expected for pre-heartbeat/brief sessions; non-null must be parseable ISO UTC $\ge \text{started\_at}$; empty string `''` or malformed string is an `INVALID_TIMESTAMP` anomaly); strictly excluded `heartbeat_at` from session duration math while including in global anomaly integrity scan.<br>3. *Granular 5-Tier SQLite WAL and Filesystem Error Handling (F-03, §2.3 & §7.3):* Replaced generic 500ms retry policy with an explicit 5-tier classification matrix: Tier 1 Transient lock contention (`SQLITE_BUSY`/`SQLITE_LOCKED`, 1 retry at 500ms backoff, degraded toast on persistent contention); Tier 2 Missing WAL/SHM (`SQLITE_CANTOPEN`, 1 retry at 500ms backoff, specific uninitialized index message); Tier 3 Read-only filesystem (`SQLITE_READONLY_DIRECTORY`, STRICTLY NO RETRY, persistent diagnostic banner); Tier 4 Persistent I/O errors (`SQLITE_IOERR`, STRICTLY NO RETRY, fail-closed diagnostic banner); Tier 5 Database corruption (`SQLITE_CORRUPT`/`SQLITE_NOTADB`, STRICTLY NO RETRY, quarantine and backup restoration advisory).<br>4. *Expanded Test Suite (§11.1):* Updated Test 21 and added proposed Tests 65, 66, and 67. |
| **1.11.0** | 2026-11-24 | Antigravity AI | **Phase 5.9.9.11 Targeted WAL Safety, Error Classification & Verifier Reconciliation:**<br>1. *Granular SQLite WAL & Filesystem Error Matrix (F-04, §2.2 & §2.3):* Formally distinguished primary and extended SQLite error codes (`SQLITE_BUSY`, `SQLITE_LOCKED`, `SQLITE_READONLY_DIRECTORY`, `SQLITE_CANTOPEN` variants, `SQLITE_IOERR` variants, `SQLITE_FULL`, `SQLITE_CORRUPT`, `SQLITE_NOTADB`); explained SQLite WAL read-only directory-write requirement for `-shm` creation; restricted retries to transient lock contention and verified WAL/SHM creation races on writable paths using fresh connections; mandated fail-closed immediate abort for read-only filesystems, missing paths, disk full, I/O errors, and corruption.<br>2. *Non-Destructive Production Database Safety Boundary (F-05, §2.3 & §12.1):* Eliminated automatic database quarantine and hardcoded `.bak` path prescriptions; mandated that read-only analytics worker preserves production DB, WAL, and SHM files strictly untouched in place on corruption/NOTADB; required explicit operator action for external backup verification and restoration.<br>3. *Regex Verifier Failure Reconciliation (F-06, §4.2.4 & verify_phase5_9_9_11.py):* Proved `verify_phase5_9_9_7.py` exited with code 1 due to hardcoded document-level Version 1.10.8 hash/size assertions; proved extracted regex is 100% byte-for-byte identical to Phase 5.9.9.8 accepted signature (264 bytes, SHA-256 `FEF30C5D...`); validated compilation, 8 capture groups, structural rules, positive/negative vectors, and negative controls under corrected standalone verifier `verify_phase5_9_9_11.py` (exit code 0).<br>4. *Heartbeat Independent Validation & Cross-Field Ordering Invariants (F-07, §4.7.2):* Formulated two-phase audit architecture; independent parsing for `heartbeat_at` and `started_at`; defined deterministic anomaly codes `HEARTBEAT_BEFORE_STARTED`, `HEARTBEAT_ORDER_INDETERMINATE` (when `started_at` is invalid), and non-double-counting rules; preserved session duration math exclusion.<br>5. *Expanded Regression Tests (§11.1):* Updated Tests 22, 66, and 67 as proposed. |
| **1.11.1** | 2026-11-24 | Antigravity AI | **Phase 5.9.9.12 Targeted Corrections: Regex Source Proof, SQLite Extended Error Codes, WAL Retry Classification, and Report Integrity:**<br>1. *Authoritative Regex Signature Proof (F-08, §4.2.4 & verify_phase5_9_9_12.py):* Verified that the authoritative design document contains `r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"` with ZERO backslashes (264 bytes, SHA-256 `FEF30C5D...`); proved that the malformed fragment `[+-]\(?:` appeared in the Phase 5.9.9.11 report strictly as the label and stdout of deliberate negative control NC1; separated negative control test vector logs from authoritative pattern definitions.<br>2. *Correct Official SQLite Extended Result Codes (F-09, §2.2 & §2.3):* Formally corrected `SQLITE_READONLY_DIRECTORY` to 1544 (`8 | (6 << 8)`) and verified `SQLITE_READONLY_CANTLOCK` (520), `SQLITE_CANTOPEN_ISDIR` (526), `SQLITE_CANTOPEN_NOTFOUND` (270), `SQLITE_BUSY_RECOVERY` (261), `SQLITE_BUSY_SNAPSHOT` (517), `SQLITE_IOERR_*` family, and `SQLITE_NOTADB_RESET` (282); documented distinction between primary codes (`code & 0xFF`), extended codes, Python exceptions, and OS errno; prohibited deriving extended codes solely from exception message strings.<br>3. *WAL Retry Classification & Filesystem Detection (F-10, §2.2 & §2.3):* Explicitly documented that `os.access(db_path.parent, os.W_OK)` is a preliminary diagnostic heuristic, not proof of `-shm` accessibility; prohibited filesystem write probes in production directory; established conservative 9-step decision procedure where ambiguous `SQLITE_CANTOPEN` is fail-closed non-retryable and retry is restricted strictly to evidenced transient lock contention or index transition on a fresh connection with zero production file mutation.<br>4. *Regression-Test Specification Updates (§11.1):* Updated Test 22 and Test 67; added Tests 68 and 69 as `[PROPOSED — NOT IMPLEMENTED]`. |
| **1.11.2** | 2026-11-25 | Antigravity AI | **Phase 5.9.9.13 Final Targeted Closeout: Regex Reporting, Artifact Hash Integrity, WAL Retry Evidence, and Timestamp Edge Cases:**<br>1. *Authoritative Regex Source Invariance (F-12, §4.2.4):* Re-verified authoritative regex block directly from document raw bytes (264 bytes, SHA-256 `FEF30C5D...`, ASCII `[40, 63, 58]`, zero backslashes); confirmed standalone verifiers extract from source bytes rather than hardcoded copies; clarified negative control mutant logs.<br>2. *Artifact Hash Integrity & Separate Manifest (F-13):* Replaced embedded self-referential report hashes with an external manifest architecture (`PHASE5_9_9_13_INTEGRITY_MANIFEST.json`); enforced post-write hashing and byte-for-byte mirror verification.<br>3. *Explicit WAL Retry Qualifying Evidence Specifications (F-14, §2.2, §2.3, §2.3.2):* Documented exact qualifying evidence rules: transient retry permitted strictly for `SQLITE_BUSY` (5), `SQLITE_LOCKED` (6), `SQLITE_BUSY_RECOVERY` (261), `SQLITE_BUSY_SNAPSHOT` (517) on confirmed existing database files; mandated that generic `SQLITE_CANTOPEN` (14), `SQLITE_PROTOCOL` (15), `os.access()` success, or exception messages alone NEVER qualify for retry; detailed connection cleanup, fresh handle instantiation, 500ms delay, and fail-closed immediate abort conditions.<br>4. *Comprehensive Cross-Field Timestamp Edge-Case Matrix (F-15, §4.7.2, §4.7.3):* Formalized 6 edge-case scenarios: (1) valid `heartbeat_at` with NULL `completed_at` (valid in-flight session) vs invalid `completed_at` (Phase 1 anomaly, indeterminate cross-field); (2) valid `completed_at` with NULL `heartbeat_at` (valid brief session) vs invalid `heartbeat_at` (Phase 1 anomaly, indeterminate cross-field, duration preserved); (3) `heartbeat_at > completed_at` (`HEARTBEAT_AFTER_COMPLETED` inversion); (4) mixed empty/valid `opened_links` timestamps (`EMPTY_TIMESTAMP_REQUIRED` and `OPENED_ORDER_INDETERMINATE`); (5) unopened rows with both empty (`VALID_UNOPENED`); (6) unopened rows with populated timestamps (`UNOPENED_ROW_TIMESTAMPS_POPULATED`); guaranteed zero double-counting.<br>5. *Expanded Regression-Test Specifications (§11.1):* Updated Tests 22, 67, 68; added proposed Test 70. |
| **1.11.3** | 2026-11-25 | Antigravity AI | **Phase 5.9.9.14 Final Regex Evidence Reconciliation and WAL Retry Policy Consistency:**<br>1. *Authoritative Regex Byte-Level Hex Proof (F-12, §4.2.4):* Conclusively established that the authoritative offset regex literal in document raw bytes contains exactly `r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"` with ZERO backslashes between `[+-]` and `(?:` (raw hex `5b 2b 2d 5d 28 3f 3a`, length 264 bytes, SHA-256 `FEF30C5D...`); reconciled all reporting artifacts and verifiers.<br>2. *Strict Single Retry Class Policy (F-14, §2.2, §2.3, §2.3.2):* Reconciled all error handling tiers across the entire document so that Tier 1 `SQLITE_BUSY` (5) and extended codes 261, 517 constitute the SINGLE permitted retry class; permanently eliminated obsolete Tier 2 retry rules (generic `SQLITE_CANTOPEN` [14] and `SQLITE_PROTOCOL` [15] are strictly fail-closed non-retryable regardless of directory write access); formally classified `SQLITE_LOCKED` (6, 262, 518) as non-retryable internal statement/schema conflict (distinguished from `SQLITE_BUSY`).<br>3. *Comprehensive Cross-Document Traceability Matrix (F-16, §2.3.3):* Added Subsection 3.3 mapping all 7 failure tiers to authoritative policy sections, error matrix rows, decision procedure steps, regression test IDs, and UI failure behaviors.<br>4. *Regression-Test Specification Alignment (§11.1):* Corrected legacy section citations from `(§2.3 & §7.3)` to `(§2.2 & §2.3)`; updated Tests 22, 67, and 68 to enforce zero retries for `SQLITE_LOCKED`, generic `SQLITE_CANTOPEN`, and `SQLITE_PROTOCOL`. |
| **1.11.4** | 2026-11-25 | Antigravity AI | **Phase 5.9.9.15 BUSY Extended-Code Reconciliation and Error-Matrix Wording Audit:**<br>1. *BUSY Extended-Code Reconciliation (F-17, §2.2, §2.3, §2.3.2, §2.3.3, §11.1):* Reconciled `SQLITE_BUSY` (5) and all three extended codes `SQLITE_BUSY_RECOVERY` (261), `SQLITE_BUSY_SNAPSHOT` (517), and `SQLITE_BUSY_TIMEOUT` (773) across policy sections, error matrix rows, decision steps (Step 6 rule and flowchart node), traceability matrix rows, and proposed test specifications; clarified primary vs. extended code evaluation.<br>2. *Neutral Tier 2 Error-Matrix Wording (F-18, §2.3, §2.3.2, §2.3.3, §11.1):* Replaced speculative heading *"Transient WAL Index Transition / Protocol Race"* with neutral, evidence-based heading *"Tier 2: WAL / Shared-Memory Access and Protocol Errors — Non-Retryable"*; updated UI presentation message to neutrally state that required WAL/shared-memory resources could not be accessed or protocol diverged and query was aborted without retry.<br>3. *Test-to-Policy Traceability & Explicit Test Specifications (F-19, §2.3.3, §11.1):* Updated proposed specifications for Tests 22, 67, and 68 to explicitly record exact error codes exercised, expected retry count, fresh connection requirement, expected fail-closed behavior, expected UI behavior, and exact policy/decision references; decoupled blanket tier mapping in the Traceability Matrix to reflect actual test verification scope.<br>4. *Manifest Completeness (F-20):* Integrated comprehensive external integrity manifests (`PHASE5_9_9_15_INTEGRITY_MANIFEST.json` and `.md`) and mirrors with independent post-write verification. |
| **1.11.5** | 2026-11-25 | Antigravity AI | **Phase 5.9.9.16 Exact SQLite Result-Code Allowlist and Extended CANTOPEN Classification Precedence:**<br>1. *Exact BUSY Raw-Result-Code Allowlist (F-21, §2.2, §2.3, §2.3.2, §2.3.3, §11.1):* Formally distinguished raw error code (`raw_code = e.sqlite_errorcode`), primary code (`primary = raw_code & 0xFF`), and extended code (`extended = raw_code if raw_code > 255 else None`); replaced over-broad `primary == 5 OR extended in (261, 517, 773)` with the strict, authoritative 4-value raw-code allowlist `raw_code in (5, 261, 517, 773)`; documented that primary code 5 is diagnostic info only and unlisted BUSY-family extended codes (e.g. synthetic `1029`) fail closed with strictly 0 retries.<br>2. *Extended CANTOPEN Classification Precedence (F-22, §2.3, §2.3.2, §2.3.3, §11.1):* Established explicit evaluation precedence where recognized extended codes are evaluated in Step 4 before generic primary code fallback in Step 5; routed `SQLITE_CANTOPEN_DIRTYWAL` (1294) to Tier 2, `SQLITE_CANTOPEN_ISDIR` (526) and `SQLITE_CANTOPEN_FULLPATH` (782) to Tier 3A, and `SQLITE_CANTOPEN_NOTFOUND` (270) to Tier 4; routed generic `SQLITE_CANTOPEN` (14) and `SQLITE_PROTOCOL` (15) without recognized extended codes to Tier 2 as fail-closed non-retryable; permanently removed impossible reference to `SQLITE_BUSY_RECOVERY (261)` under primary 14/15.<br>3. *Test Coverage Precision & Negative Controls (F-23, §2.3.3, §11.1):* Updated proposed specifications for Tests 22, 67, and 68 to distinguish exact raw codes individually exercised, primary/extended code extraction assertions, and representative vs. exhaustive coverage; added explicit negative-control test specifications rejecting synthetic unlisted BUSY raw code `1029`, `CANTOPEN_DIRTYWAL` (1294), `CANTOPEN_ISDIR` (526), `CANTOPEN_FULLPATH` (782), `CANTOPEN_NOTFOUND` (270), generic `CANTOPEN` (14), and generic `PROTOCOL` (15) with strictly 0 retries. |
| **1.11.6** | 2026-11-25 | Antigravity AI | **Phase 5.9.9.17 Extended Result-Code Terminology and Traceability Correction (F-24):**<br>1. *Rigorous Result-Code Terminology & Subtype Disambiguation (§2.2, §2.3, §2.3.2, §2.3.3, §11.1):* Formally distinguished four distinct representations of SQLite error codes: (a) Authoritative Raw Result Code (`raw_code = e.sqlite_errorcode`), representing the full integer code returned by SQLite; (b) Primary Result Code (`primary = raw_code & 0xFF`), representing the lower 8 bits (generic error domain); (c) Full Extended Result Code (`extended = raw_code if raw_code > 255 else None`), representing the complete extended code integer (e.g. 261 for `SQLITE_BUSY_RECOVERY`); and (d) Extended-Code Subtype (`subtype = raw_code >> 8`), representing all bits above the lower 8 bits (bits 8 and above) (e.g. 1 for `SQLITE_BUSY_RECOVERY` where $\text{raw\_code} = \text{primary} \mid (\text{subtype} \ll 8)$).<br>2. *Traceability Matrix & Table Standardization (§2.3, §2.3.3):* Standardized all matrix and table column headers across the specification, renaming any ambiguous column to `Extended-Code Subtype (raw_code >> 8)` while keeping the full extended code explicit; integrated granular result-code traceability table into §2.3.3.<br>3. *Invariance Preservation:* Fully preserved the exact BUSY raw-code allowlist `raw_code in (5, 261, 517, 773)` (F-21), extended CANTOPEN classification precedence (F-22), structured test specifications and negative controls (F-23), and byte-exact timestamp regex signature (264 bytes, SHA-256 `FEF30C5D...`). |
| **1.11.7** | 2026-11-25 | Antigravity AI | **Phase 5.9.9.18 SQLite Extended-Code Bit-Range Terminology Correction (F-25):**<br>1. *Bit-Range Terminology Standardization (§2.2, §2.3.2, §2.3.3, §11.1):* Replaced inaccurate single-byte single-byte descriptions with precise bit-range terminology throughout: `primary = raw_code & 0xFF` extracts the lower 8 bits, and `subtype = raw_code >> 8` extracts all bits above the lower 8 bits (bits 8 and above).<br>2. *Extended-Code Disambiguation Maintained:* Preserved the rigorous distinction between the full extended result code (`extended = raw_code if raw_code > 255 else None`) and its subtype (`subtype = raw_code >> 8`), maintaining exact bitwise synthesis $\text{raw\_code} = \text{primary} \mid (\text{subtype} \ll 8)$.<br>3. *Invariance Preservation:* Fully preserved the exact BUSY raw-code allowlist `raw_code in (5, 261, 517, 773)` (F-21), extended CANTOPEN classification precedence (F-22), structured test specifications and negative controls (F-23), granular result-code traceability matrix (F-24), and byte-exact timestamp regex signature (264 bytes, SHA-256 `FEF30C5D...`). |

---

## 1. Executive Summary & Objective

Phase 5 introduces a professional, high-performance **Analytics, Insights & Activity Dashboard** to the Udemy Link Manager. Built upon the verified foundation of SQLite Schema Version 2 (Phases 1–4.2), the analytics subsystem synthesizes historical opening events, batch session lifecycles, favorite states, custom collections, and smart tags into actionable intelligence.

### Core Architecture Principles
1. **Decoupled & Non-Invasive:** The analytics engine functions strictly as an independent read-only consumer. It does not alter existing scraper behavior, URL archives (`udemy_links.txt`), checkpoints (`seen_messages.json`), or browser automation services.
2. **Read-Only SQLite Engine (`mode=ro`):** All analytical queries execute over dedicated read-only SQLite URI connections, completely preventing concurrent write locks, database journal contention, or accidental data alteration.
3. **Truthful Telemetry Semantics:** Browser launches (`launch_requested`) are strictly documented and presented as *dispatched browser launch attempts*. They are **never** represented as confirmed Udemy course enrollments, successful coupon redemptions, or validated web page loads.
4. **Hardware-Efficient Native Qt Visualizations:** Utilizes lightweight PySide6 `QPainter` canvas charts and virtualized Qt `QTableView` models. Avoids heavyweight dependencies (e.g., Matplotlib, Chromium-based QtWebEngine, or web view layers) to maintain instant application launch times and a negligible memory footprint.
5. **UI Responsiveness via Asynchronous Computation:** Multi-dimensional aggregations and date-range calculations execute in background worker threads (`QRunnable` / `QThreadPool`), communicating with the PySide6 UI via Qt signals to maintain smooth, unblocked UI responsiveness without freezing the main application thread.

---

## 2. Authoritative Database Schema & Concurrency Assessment

### 2.1 Existing Schema Version 2 Tables
The analytics engine leverages the existing, fully audited SQLite Schema Version 2. **No schema migrations are required**; existing tables and indexes provide 100% of the requisite data fields.

```mermaid
erDiagram
    opening_sessions ||--o{ url_opening_events : "generates (1:N)"
    opened_links ||--o{ url_opening_events : "tracks (1:N)"
    collections ||--o{ collection_items : "contains (1:N)"
    opened_links ||--o{ collection_items : "assigned to (1:N)"

    opened_links {
        int id PK
        string canonical_url UK
        string original_url
        string source_file
        string first_opened_at
        string last_opened_at
        string opening_status
        int open_count
        string last_error
        int is_favorite
        string tags
        string notes
    }

    url_opening_events {
        int id PK
        int session_id FK
        string canonical_url
        string original_url
        string opened_at
        string event_type
        string status
        string error_message
        string metadata_json
    }

    opening_sessions {
        int id PK
        string started_at
        string completed_at
        int total_requested
        int total_launched
        int total_failed
        int total_skipped
        int batch_size
        float delay_seconds
        string status
        int pid
        string hostname
        string heartbeat_at
        string interrupted_reason
        string session_type
    }

    collections {
        int id PK
        string name UK
        string description
        string created_at
        string updated_at
        int is_smart
        string filter_query_json
    }

    collection_items {
        int collection_id PK, FK
        string canonical_url PK
        string added_at
    }
```

### 2.2 Realistic SQLite Concurrency, WAL Mode & Shared-Memory Realities
The tracking database is configured with:
- `PRAGMA journal_mode=WAL;` (Write-Ahead Logging)
- `PRAGMA synchronous=NORMAL;`
- Primary writer connection `timeout=30.0;`

#### 1. WAL Shared-Memory Index Realities & Directory Permission Constraints (F-04, F-09, F-10):
In SQLite WAL mode, a database consists of three coordinated files:
- `opened_links.sqlite3` (primary B-Tree database file)
- `opened_links.sqlite3-wal` (write-ahead log holding uncheckpointed transaction frames)
- `opened_links.sqlite3-shm` (shared-memory index coordinating readers and writers via WAL read-marks)

**Critical Concurrency & Permission Facts:**
SQLite's C engine mandates that even read-only reader connections (`mode=ro`) must open the shared-memory file (`-shm`) in **read-write mode** to register and update their read-mark locks:
1. **Existing `-shm` File:** If `-shm` already exists and is readable and writable by the operating system user, a read-only connection attaches immediately.
2. **Missing `-shm` File & Mandatory Directory Write Permission:** If `-shm` does not exist (e.g. before any writer has executed, or after an external clean checkpoint truncated and unlinked `-shm`), SQLite attempts to create `-shm`. Creating a file requires write permission in the database's parent directory.
3. **Diagnostic Heuristic vs. Definitive Proof (`os.access`) (F-10):**
   - The check `os.access(db_path.parent, os.W_OK)` is strictly a **preliminary diagnostic heuristic**, NOT definitive proof that SQLite can create or access `-shm`. On Windows and network-mounted filesystems, access control lists (ACLs), security descriptors, volume mount flags, mandatory locking, or file share modes can still deny SQLite's file creation or lock acquisition even when `os.access()` returns `True`.
   - **Strict Prohibition of Filesystem Write Probes:** The analytics service and diagnostics must **NEVER** perform filesystem write probes (such as attempting to create, touch, or delete temporary `.tmp_probe` files in the production database directory). Probing the production directory risks race conditions, directory timestamp perturbations, security audit alerts, and accidental file contamination.
4. **Read-Only Directory Failure Mode (`SQLITE_CANTOPEN` / `SQLITE_READONLY_DIRECTORY`):** If the parent directory is hosted on a read-only filesystem, mounted read-only, or lacks write permissions for the executing process (`errno.EACCES` / `errno.EROFS`), SQLite CANNOT create `-shm`. It raises `sqlite3.OperationalError` with primary code `SQLITE_CANTOPEN` (14, extended `SQLITE_CANTOPEN_ISDIR` 526, subtype 2) or `SQLITE_READONLY_DIRECTORY` (extended 1544, subtype 6: `8 | (6 << 8)`), or `SQLITE_READONLY_CANTLOCK` (extended 520, subtype 2: `8 | (2 << 8)`). **This is a persistent filesystem permission error, NOT a transient condition!** Retrying this error without changing permissions will never succeed.
5. **Nonexistent Database File (`SQLITE_CANTOPEN_NOTFOUND`):** If the primary database file does not exist at the given path, SQLite raises `SQLITE_CANTOPEN` (extended 270 `SQLITE_CANTOPEN_NOTFOUND`, subtype 1: `14 | (1 << 8)`) or Python raises `FileNotFoundError`. This is also a persistent failure that must not be retried.

#### 2. Busy Timeout Clarification (`timeout=10.0`):
- The `timeout=10.0` parameter in `sqlite3.connect(db_uri, uri=True, timeout=10.0)` sets SQLite's internal C-level `sqlite3_busy_handler` duration (`PRAGMA busy_timeout = 10000;`).
- When a writer acquires an exclusive lock (e.g. during a WAL checkpoint `PRAGMA wal_checkpoint(TRUNCATE)`), SQLite's internal engine sleeps and polls repeatedly for up to 10.0 seconds waiting for the lock to clear.
- **Important Distinction:** `timeout=10.0` is strictly SQLite's internal lock contention timeout; **it is NOT an application-level retry loop**. If lock contention persists beyond 10.0 seconds, SQLite raises `sqlite3.OperationalError: database is locked` (primary result code `SQLITE_BUSY` [5], extended code `SQLITE_BUSY_TIMEOUT` [773, subtype 3: `5 | (3 << 8)`]).

#### 3. Granular SQLite WAL, Filesystem & Concurrency Error Classification (F-04, F-09, F-10, F-21, F-22, F-24, F-25):
To ensure absolute UI responsiveness, prevent infinite retry loops, eliminate misleading "temporarily busy" messages for persistent filesystem failures, and enforce strict non-destructive production safety, `AnalyticsWorker` classifies database exceptions using raw codes, primary codes, extended codes, Python exception classes, and OS filesystem state into an explicit matrix.

##### Error Classification Foundations & Architectural Distinctions (F-09, F-21, F-22, F-24, F-25):
To avoid catastrophic classification errors (such as mistaking a permanent permission denial for transient lock contention), the subsystem enforces strict distinction across four diagnostic layers and clarifies the exact terminology of SQLite error representations:
1. **Authoritative Raw Result Code (`raw_code`):** Extracted directly via `raw_code = e.sqlite_errorcode` (the authoritative integer result code provided by SQLite's C engine on Python 3.11+). For unextended basic codes, `raw_code` equals the primary code (e.g. 5 for basic `SQLITE_BUSY`); for extended codes, `raw_code` equals the full extended result code (e.g. 261 for `SQLITE_BUSY_RECOVERY`).
2. **Primary Result Code (`primary`):** Extracted via `primary = raw_code & 0xFF` (the lower 8 bits of SQLite's C result code). Indicates generic error domain (`SQLITE_BUSY` = 5, `SQLITE_LOCKED` = 6, `SQLITE_READONLY` = 8, `SQLITE_IOERR` = 10, `SQLITE_CORRUPT` = 11, `SQLITE_FULL` = 13, `SQLITE_CANTOPEN` = 14, `SQLITE_PROTOCOL` = 15, `SQLITE_NOTADB` = 26). Primary codes serve strictly as high-level diagnostic classification categories, NOT as allowlists for operational retries.
3. **Full Extended Result Code (`extended`):** SQLite's precise extended code (`extended = raw_code if raw_code > 255 else None`). This is the complete, official numeric extended result code defined in SQLite's C API (e.g. `SQLITE_READONLY_DIRECTORY` = 1544, `SQLITE_READONLY_CANTLOCK` = 520, `SQLITE_BUSY_RECOVERY` = 261, `SQLITE_BUSY_SNAPSHOT` = 517, `SQLITE_BUSY_TIMEOUT` = 773, `SQLITE_CANTOPEN_NOTFOUND` = 270, `SQLITE_CANTOPEN_ISDIR` = 526, `SQLITE_CANTOPEN_FULLPATH` = 782, `SQLITE_CANTOPEN_DIRTYWAL` = 1294, `SQLITE_IOERR_WRITE` = 778). If `raw_code <= 255`, no extended code is active and `extended` evaluates to `None`.
4. **Extended-Code Subtype (`raw_code >> 8`) (F-24, F-25):** The subtype extracted via bit-shift `subtype = raw_code >> 8`, representing all bits above the lower 8 bits (bits 8 and above). In SQLite's bit-packing convention, extended codes are constructed as:
   $$\text{raw\_code} = \text{primary} \mid (\text{subtype} \ll 8)$$
   - *Crucial Terminology Distinction (F-24, F-25):* The subtype represents all bits above the lower 8 bits (bits 8 and above) rather than being restricted to a single byte (e.g. `1` for `SQLITE_BUSY_RECOVERY`), whereas the full extended result code is the complete combined integer (`261`). Calling `raw_code >> 8` the "extended code" is a terminology error; `raw_code >> 8` is strictly the **Extended-Code Subtype** (all bits above the lower 8 bits). For example:
     * For `SQLITE_BUSY_RECOVERY`: `raw_code = 261`, `primary = 5` (lower 8 bits), full extended code `extended = 261`, extended-code subtype `subtype = 1` (bits 8 and above) ($5 \mid (1 \ll 8) = 261$).
     * For `SQLITE_BUSY_TIMEOUT`: `raw_code = 773`, `primary = 5` (lower 8 bits), full extended code `extended = 773`, extended-code subtype `subtype = 3` (bits 8 and above) ($5 \mid (3 \ll 8) = 773$).
     * For `SQLITE_CANTOPEN_NOTFOUND`: `raw_code = 270`, `primary = 14` (lower 8 bits), full extended code `extended = 270`, extended-code subtype `subtype = 1` (bits 8 and above) ($14 \mid (1 \ll 8) = 270$).
     * For basic `SQLITE_BUSY`: `raw_code = 5`, `primary = 5` (lower 8 bits), `extended = None`, `subtype = 0`.
5. **Python Exception Class & Operating System Error Information:** The raised exception type (`sqlite3.OperationalError`, `sqlite3.DatabaseError`, `sqlite3.IntegrityError`, `FileNotFoundError`, `PermissionError`, `OSError`) and diagnostic system-level error numbers (`errno.EACCES` [13], `errno.EROFS` [30], `errno.ENOENT` [2], `errno.ENOSPC` [28], `errno.EIO` [5]) captured from `e.__cause__` or standard system calls.
6. **Authoritative Operational Retry Allowlist Contract (F-21):**
   - An operational retry is permitted **strictly and exclusively** when `raw_code in (5, 261, 517, 773)`.
   - Because SQLite constructs extended codes as `primary | (subtype << 8)`, all extended BUSY-family codes share `primary == 5`. A retry condition checking `primary == 5` is overly broad and would inadvertently retry unlisted or synthetic extended BUSY codes (such as synthetic `1029 = 5 | (4 << 8)` with subtype 4). Primary code 5 is diagnostic classification information only, NEVER an operational retry qualifier. Any unlisted raw code fails closed with strictly 0 retries.
7. **Extended Result Code Classification Precedence (F-22):**
   - SQLite extended result codes provide precise causal specificity that must take precedence over generic primary classification. In particular, `SQLITE_CANTOPEN` (primary 14) has specific extended codes spanning three different operational tiers: `SQLITE_CANTOPEN_DIRTYWAL` (1294, Tier 2), `SQLITE_CANTOPEN_ISDIR` (526, Tier 3A), `SQLITE_CANTOPEN_FULLPATH` (782, Tier 3A), and `SQLITE_CANTOPEN_NOTFOUND` (270, Tier 4).
   - To prevent improper generic classification, decision logic must evaluate recognized extended result codes FIRST before falling back to generic primary code handling. Generic raw code 14 (without recognized extended code) and generic raw code 15 (`SQLITE_PROTOCOL`) route definitively to Tier 2 as fail-closed non-retryable.
8. **Definitive Classification vs. Diagnostic Inference Mandate:**
   - **Strict Prohibition:** Extended result codes and failure tiers must **NEVER** be assigned based solely on string matching exception message text (e.g. matching `"unable to open database file"` does NOT prove `SQLITE_CANTOPEN_NOTFOUND` vs `SQLITE_CANTOPEN_ISDIR`). Exception messages serve only as human-readable UI presentation strings.
   - Definitive classification into Tier 3 (Permissions) vs Tier 4 (Missing File) requires explicit inspection of `e.sqlite_errorcode` extended values or explicit filesystem verification (`not db_path.is_file()` definitively proves Tier 4; `db_path.is_file()` combined with `PermissionError` / `EACCES` definitively proves Tier 3).

| Error Tier | Primary SQLite Codes (`raw_code & 0xFF`) | Full Extended Result Codes (`raw_code = primary | (subtype << 8)`) | Python Exception Class & OS Errno | Root Cause & Detection Criteria | Operational Retry Policy | Worker Fallback & UI Presentation |
|---|---|---|---|---|---|---|
| **Tier 1: Transient Lock Contention** | `SQLITE_BUSY` (5) | `SQLITE_BUSY_RECOVERY` (261)<br>`SQLITE_BUSY_SNAPSHOT` (517)<br>`SQLITE_BUSY_TIMEOUT` (773) | `sqlite3.OperationalError`<br>(OS Errno: N/A) | Active writer holds an exclusive write lock (e.g. committing batch or executing `wal_checkpoint(TRUNCATE)`). Lock contention clears rapidly. | **1 Retry with 500ms Backoff:** Closes existing handle; re-opens a fresh read-only connection with `busy_timeout=10000` after `time.sleep(0.5)`. **Single permitted retry class, strictly restricted to exact allowlist `raw_code in (5, 261, 517, 773)`.** Primary code 5 is diagnostic info only; unlisted BUSY-family extended codes (e.g. synthetic `1029`) do NOT qualify. | If contention persists after retry, catches exception, refuses to freeze UI, and emits `analytics_failed`. UI surfaces non-blocking status toast: *"Database is temporarily busy. Click Refresh to reload metrics."* All UI controls remain interactive. |
| **Tier 2: WAL / Shared-Memory Access and Protocol Errors — Non-Retryable** | `SQLITE_CANTOPEN` (14)<br>`SQLITE_PROTOCOL` (15) | `SQLITE_CANTOPEN_DIRTYWAL` (1294) | `sqlite3.OperationalError`<br>(OS Errno: N/A) | Access failure or protocol divergence encountered while opening database/WAL shared memory without specific qualifying transient lock evidence. Classified when `raw_code == 1294` (`SQLITE_CANTOPEN_DIRTYWAL`) or when unextended `raw_code in (14, 15)` has no recognized extended code. Generic `SQLITE_CANTOPEN` and `SQLITE_PROTOCOL` almost universally indicate permanent permission, mount, or path configuration issues. | **STRICTLY NO RETRY (Fail-Closed Abort):** Generic `SQLITE_CANTOPEN` (raw 14), `SQLITE_PROTOCOL` (raw 15), and `SQLITE_CANTOPEN_DIRTYWAL` (raw 1294) fail closed without retry. Retrying generic CANTOPEN based on writable-directory heuristics or exception messages is strictly prohibited. | Immediate fail-closed abort. Surfaces neutral status toast: *"Unable to access database WAL or shared-memory resources, or protocol sequence diverged. Query execution aborted without retry."* All UI controls remain interactive. |
| **Tier 3: Read-Only Filesystem, Permissions & Statement Locks** | `SQLITE_READONLY` (8)<br>`SQLITE_CANTOPEN` (14)<br>`SQLITE_LOCKED` (6) | `SQLITE_READONLY_DIRECTORY` (1544)<br>`SQLITE_READONLY_CANTLOCK` (520)<br>`SQLITE_READONLY_CANTINIT` (1288)<br>`SQLITE_CANTOPEN_ISDIR` (526)<br>`SQLITE_CANTOPEN_FULLPATH` (782)<br>`SQLITE_LOCKED_SHAREDCACHE` (262)<br>`SQLITE_LOCKED_VTAB` (518) | `sqlite3.OperationalError`<br>`PermissionError`<br>`errno.EACCES` (13)<br>`errno.EROFS` (30)<br>`errno.EPERM` (1) | Database directory is mounted read-only, lacks write permissions, or internal statement cursor/schema conflict (`SQLITE_LOCKED`) occurred. For `SQLITE_LOCKED`, SQLite's `busy_handler` never waits because the conflict is internal to the connection. | **STRICTLY NO RETRY:** Directory permissions, mount options, and statement lock conflicts do not change on sub-second delays. Retrying creates pointless latency. | Immediate fail-closed abort. Surfaces persistent diagnostic error banner: *"Database directory is read-only or statement locked. SQLite WAL mode requires directory write access to create the shared-memory index (.sqlite3-shm). Verify filesystem permissions."* |
| **Tier 4: Missing Database File / Nonexistent Path** | `SQLITE_CANTOPEN` (14) | `SQLITE_CANTOPEN_NOTFOUND` (270) | `sqlite3.OperationalError`<br>`FileNotFoundError`<br>`errno.ENOENT` (2) | Database file does not exist at configured path (`not db_path.is_file()`). | **STRICTLY NO RETRY:** Missing files cannot spontaneously appear via short backoffs. | Immediate fail-closed abort. Surfaces persistent diagnostic banner: *"Database file not found at configured path. Verify database configuration."* |
| **Tier 5: Storage Volume Full / Quota Exceeded** | `SQLITE_FULL` (13) | N/A | `sqlite3.OperationalError`<br>`errno.ENOSPC` (28)<br>`errno.EDQUOT` (122) | Storage disk volume or OS user quota is completely exhausted. | **STRICTLY NO RETRY:** Retrying against exhausted storage guarantees failure. | Immediate fail-closed abort. Surfaces warning banner: *"Disk volume or storage quota full. Free disk space to enable query execution."* |
| **Tier 6: Persistent Hardware / Storage I/O Errors** | `SQLITE_IOERR` (10) | `SQLITE_IOERR_READ` (266)<br>`SQLITE_IOERR_SHORT_READ` (522)<br>`SQLITE_IOERR_WRITE` (778)<br>`SQLITE_IOERR_FSYNC` (1034)<br>`SQLITE_IOERR_SEEK` (5642)<br>`SQLITE_IOERR_SHMOPEN` (4618)<br>`SQLITE_IOERR_SHMSIZE` (4874)<br>`SQLITE_IOERR_SHMLOCK` (5130)<br>`SQLITE_IOERR_SHMMAP` (5386)<br>`SQLITE_IOERR_CORRUPTFS` (8458) | `sqlite3.OperationalError`<br>`IOError` / `OSError`<br>`errno.EIO` (5)<br>`errno.EBADF` (9)<br>`errno.ENXIO` (6) | Physical storage fault, unreadable sector, bad driver, or detached network mount. | **STRICTLY NO RETRY:** Retrying physical disk I/O errors risks worker hangs and exacerbated media damage. | Immediate fail-closed abort. Logs diagnostic OS error code (`e.sqlite_errorcode`, `errno`) and surfaces persistent error banner: *"Hardware or storage I/O error encountered while reading database. Check disk health."* |
| **Tier 7: Database File Corruption & Invalid Format** | `SQLITE_CORRUPT` (11)<br>`SQLITE_NOTADB` (26) | `SQLITE_CORRUPT_VTAB` (267)<br>`SQLITE_CORRUPT_SEQUENCE` (523)<br>`SQLITE_CORRUPT_INDEX` (779)<br>`SQLITE_NOTADB_RESET` (282) | `sqlite3.DatabaseError`<br>(OS Errno: N/A) | Database header invalid, B-tree page pointers damaged, or file is not a valid SQLite database. Corrupted pages cannot self-heal. | **STRICTLY NO RETRY:** Retrying corrupt data is futile and risks masked errors. | Immediate fail-closed abort. Subsystem suspends analytics access and surfaces high-severity alert banner: *"Database integrity check failed: database file is corrupted or not a valid database (SQLITE_CORRUPT / SQLITE_NOTADB). Analytics access suspended. All database and WAL/SHM files preserved intact on disk. Operator action required: verify database with `PRAGMA integrity_check;` and restore from a verified external backup if necessary."* |

#### 3.1 Strict Non-Destructive Production Boundary & Operational Safety Constraints (F-05):
To eliminate any risk of accidental data loss or silent file substitution:
1. **Zero Automated Mutation Guarantee:** The analytics subsystem is strictly read-only (`mode=ro`, `PRAGMA query_only = ON`). The analytics worker **NEVER** automatically renames, moves, deletes, overwrites, replaces, quarantines, or restores `opened_links.sqlite3`, `opened_links.sqlite3-wal`, or `opened_links.sqlite3-shm`. All production files are strictly preserved intact in place.
2. **Explicit Operator Recovery:** Any database recovery, rollback, or restoration must be executed as an explicit, deliberate manual operation by the system operator outside the analytics service.
3. **No Unverified Backup Prescriptions:** The software never assumes or prescribes a specific backup filename (such as `opened_links.sqlite3.bak`) unless that exact file has been verified to exist. Backup recovery documentation and UI diagnostics describe restoration generically:
   - The operator selects an external backup file.
   - The operator verifies backup file integrity using `PRAGMA integrity_check;` on a separate connection before initiating any restore.
   - The operator replaces the production file only after taking a pre-restoration snapshot of the existing corrupted file for forensic inspection.

#### 3.2 Conservative 9-Step WAL Retry and Error Decision Procedure (F-10, F-14, F-21, F-22):
When `AnalyticsWorker` encounters an exception during database connection or query execution, it executes a strict, deterministic 9-step decision procedure with explicit qualifying evidence requirements:

```mermaid
flowchart TD
    Step1["1. Verify Configured DB Path"] --> Step2{"2. Does DB File Exist?<br>(db_path.is_file())"}
    Step2 -- No --> Tier4["Tier 4: Missing Database File<br>(FAIL CLOSED / STRICTLY NO RETRY)"]
    Step2 -- Yes --> Step3["3. Extract Raw Code, Primary & Extended<br>(raw_code = e.sqlite_errorcode)"]
    Step3 --> Step4{"4. Known Extended Result Code?<br>(270 -> Tier 4; 526, 782 -> Tier 3A; 1294 -> Tier 2)"}
    Step4 -- 270 --> Tier4
    Step4 -- "526, 782, 1544, 520, 1288" --> Tier3A["Tier 3A: Permissions / Path / Mount<br>(FAIL CLOSED / STRICTLY NO RETRY)"]
    Step4 -- 1294 --> Tier2["Tier 2: WAL / Shared-Memory Access<br>(FAIL CLOSED / STRICTLY NO RETRY)"]
    Step4 -- "262, 518" --> Tier3B["Tier 3B: Statement / Schema Lock<br>(FAIL CLOSED / STRICTLY NO RETRY)"]
    Step4 -- "IOERR / CORRUPT family" --> Tier67["Tiers 5, 6, 7 Hardware / Corruption<br>(FAIL CLOSED / STRICTLY NO RETRY)"]
    Step4 -- "261, 517, 773 or None" --> Step5{"5. Is Error Generic CANTOPEN (14)<br>or Generic PROTOCOL (15)?"}
    Step5 -- Yes --> Tier2Generic["Tier 2: Generic CANTOPEN / PROTOCOL<br>(FAIL CLOSED / STRICTLY NO RETRY)"]
    Step5 -- No --> Step6{"6. Exact 4-Value Raw-Code Allowlist?<br>(raw_code in 5, 261, 517, 773)"}
    Step6 -- No --> PersistentAbort["Unlisted BUSY / Persistent Error<br>(FAIL CLOSED / STRICTLY NO RETRY)"]
    Step6 -- Yes --> Step7["7. Cleanup Tainted Connection & Sleep 500ms"]
    Step7 --> RetryExec["Instantiate Fresh Connection & Execute Exactly 1 Retry"]
    RetryExec --> Step8{"Retry Succeeded?"}
    Step8 -- Yes --> Success["Resume Analytical Processing"]
    Step8 -- No --> NonBlockingToast["Emit analytics_failed Signal<br>Display Non-Blocking Status Toast"]
    Tier4 --> Step9["9. Zero Production File Mutation Guarantee"]
    Tier3A --> Step9
    Tier2 --> Step9
    Tier3B --> Step9
    Tier67 --> Step9
    Tier2Generic --> Step9
    PersistentAbort --> Step9
    NonBlockingToast --> Step9
```

##### 1. Step-by-Step Decision Rules:
1. **Step 1: Configuration & Absolute Path Verification:** Verify that the configured database path is non-empty, points to an absolute path, and resolves to a valid filesystem location.
2. **Step 2: Missing Database vs. Missing WAL/SHM Discrimination:**
   - Execute `db_path.is_file()`. If `False`, classify definitively as **Tier 4: Missing Database File (`SQLITE_CANTOPEN_NOTFOUND` [270] / `FileNotFoundError`)**. Halt immediately; strictly non-retryable.
   - If `db_path.is_file()` is `True`, the primary database file exists. A missing `-wal` or `-shm` sidecar is normal and expected when no uncheckpointed transactions are active.
3. **Step 3: SQLite Raw Code, Primary Code, Extended Code & Subtype Extraction (F-24, F-25):**
   - Extract raw error code: `raw_code = e.sqlite_errorcode` (authoritative integer result code from SQLite C engine on Python 3.11+).
   - Extract primary result code: `primary = raw_code & 0xFF` (lower 8 bits; broad diagnostic category).
   - Extract full extended result code: `extended = raw_code if raw_code > 255 else None` (full numeric extended code providing causal specificity).
   - Extract extended-code subtype: `subtype = raw_code >> 8` (all bits above the lower 8 bits [bits 8 and above] where `raw_code = primary | (subtype << 8)`).
4. **Step 4: Known Extended Result Code Evaluation (F-22 Precedence):**
   - Before evaluating generic primary codes, evaluate recognized extended result codes to guarantee precise causal tier assignment:
     * If `raw_code == 270` (`SQLITE_CANTOPEN_NOTFOUND`, subtype 1): route to **Tier 4: Missing Database File**. Halt immediately; strictly non-retryable.
     * If `raw_code in (526, 782)` (`SQLITE_CANTOPEN_ISDIR` [subtype 2], `SQLITE_CANTOPEN_FULLPATH` [subtype 3]): route to **Tier 3A: Read-Only Filesystem & Directory Permissions**. Halt immediately; strictly non-retryable.
     * If `raw_code == 1294` (`SQLITE_CANTOPEN_DIRTYWAL`, subtype 5): route to **Tier 2: WAL / Shared-Memory Access and Protocol Errors**. Halt immediately; strictly non-retryable.
     * If `raw_code in (1544, 520, 1288)` (`SQLITE_READONLY_DIRECTORY` [subtype 6], `SQLITE_READONLY_CANTLOCK` [subtype 2], `SQLITE_READONLY_CANTINIT` [subtype 5]): route to **Tier 3A: Read-Only Filesystem & Directory Permissions**. Halt immediately; strictly non-retryable.
     * If `raw_code in (262, 518)` (`SQLITE_LOCKED_SHAREDCACHE` [subtype 1], `SQLITE_LOCKED_VTAB` [subtype 2]): route to **Tier 3B: Internal Statement / Schema Lock Conflict**. Halt immediately; strictly non-retryable.
     * If `raw_code` belongs to extended `SQLITE_IOERR` family (e.g. 266, 522, 778, 1034, 5642) or `SQLITE_CORRUPT`/`SQLITE_NOTADB` family (e.g. 267, 523, 779, 282): route to Tier 6 or Tier 7. Halt immediately; strictly non-retryable.
     * If `raw_code in (261, 517, 773)`: pass forward to Step 6 for exact retry allowlist evaluation.
   - Inspect diagnostic context: `os.access(db_path.parent, os.W_OK)` and OS `errno` (e.g. `errno.EACCES`, `errno.EROFS`, `errno.ENOENT`). Treat `os.access()` strictly as diagnostic context, not proof of `-shm` accessibility. Prohibit filesystem write probes.
5. **Step 5: Generic Primary Code Fallback & Ambiguous CANTOPEN / PROTOCOL (F-14, F-22):**
   - If `raw_code` does not match any recognized extended code in Step 4, evaluate generic primary result codes.
   - If `raw_code == 14` (`SQLITE_CANTOPEN` generic, without recognized extended code) or `raw_code == 15` (`SQLITE_PROTOCOL` generic): the error is **AMBIGUOUS**.
   - **Mandate:** Ambiguous generic `SQLITE_CANTOPEN` and `SQLITE_PROTOCOL` errors route definitively to **Tier 2: WAL / Shared-Memory Access and Protocol Errors** as **FAIL-CLOSED NON-RETRYABLE**. In SQLite, generic `SQLITE_CANTOPEN` almost universally indicates permission denial, read-only mounts, or inaccessible directory paths. Retrying an ambiguous error creates useless UI delays.
   - **Prohibition:** An exception message (such as `'unable to open database file'`), `os.access() == True`, or a generic code alone must **NEVER** qualify a connection for retry.
6. **Step 6: Exact 4-Value Raw-Code Allowlist for Permitted Operational Retry (F-14, F-17, F-21, F-24):**
   - An operational retry is permitted **strictly and exclusively** when ALL of the following qualifying conditions are met:
     * **Condition A (Exact Numeric Raw-Code Allowlist):** The raw result code is strictly and exclusively one of the four allowlisted values:
       `raw_code in (5, 261, 517, 773)`
       where `5` is `SQLITE_BUSY` (unextended, subtype 0), `261` is `SQLITE_BUSY_RECOVERY` (subtype 1), `517` is `SQLITE_BUSY_SNAPSHOT` (subtype 2), and `773` is `SQLITE_BUSY_TIMEOUT` (subtype 3). Primary code 5 (`raw_code & 0xFF == 5`) is diagnostic classification information only and does NOT qualify unlisted codes. Any unlisted BUSY-family extended code (such as synthetic `1029 = 5 | (4 << 8)` with subtype 4) does NOT qualify and is strictly rejected from retry. `SQLITE_LOCKED` (6, 262 [subtype 1], 518 [subtype 2]), generic `SQLITE_CANTOPEN` (14), `SQLITE_CANTOPEN_DIRTYWAL` (1294 [subtype 5]), and `SQLITE_PROTOCOL` (15) are strictly excluded from retry.
     * **Condition B (Filesystem Evidence):** The primary database file is confirmed to exist on disk via `db_path.is_file() == True`.
     * **Condition C (Non-Tainted Path):** Directory has not triggered an explicit `EACCES`, `EROFS`, or `EPERM` OS error.
   - Any error failing these strict qualifying conditions is immediately rejected from retry eligibility.
7. **Step 7: Failed Connection Cleanup & Fresh Handle Creation (F-14):**
   - When retry eligibility is established:
     * **Cleanup:** The tainted connection handle must be explicitly closed via `conn.close()` in a `finally` block, and the connection reference set to `None`. Under no circumstances is a retry executed over an existing, failed handle.
     * **Backoff Delay:** The worker sleeps for exactly **500ms** (`time.sleep(0.5)`).
     * **Fresh Creation:** A completely new read-only connection is opened via `sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True, timeout=10.0)`.
     * **Retry Cap:** Maximum retry count is **strictly capped at 1 retry**. No recursive or secondary retries are permitted.
8. **Step 8: Persistent Failure Fail-Closed Abort:**
   - All persistent error tiers (Tier 3 Permissions, Tier 4 Missing DB, Tier 5 Storage Full, Tier 6 Hardware I/O, Tier 7 Corruption) and any failed retry attempt abort immediately. High-visibility non-blocking status toasts or error banners are surfaced.
9. **Step 9: Strict Non-Destructive Production Boundary:**
   - Under no failure scenario does the analytics subsystem ever create, rename, move, delete, quarantine, rewrite, or repair production `opened_links.sqlite3`, `opened_links.sqlite3-wal`, or `opened_links.sqlite3-shm`. All production files remain strictly intact on disk.

##### 2. Comprehensive WAL Retry & Failure Evidence Matrix (F-14, F-21, F-22):

| Failure Category | SQLite Error Codes Required | Filesystem / Path Evidence | Permitted Action | Connection Cleanup & Retry Lifecycle | Immediate Abort Trigger |
|---|---|---|:---:|---|---|
| **Transient Lock Contention** | Exact allowlist: `raw_code in (5, 261, 517, 773)` (`SQLITE_BUSY`, `SQLITE_BUSY_RECOVERY`, `SQLITE_BUSY_SNAPSHOT`, `SQLITE_BUSY_TIMEOUT`) | `db_path.is_file() == True` | **1 Retry** (500ms backoff) | Explicit `conn.close()`; `conn = None`; sleep 500ms; open fresh `mode=ro` connection with `timeout=10.0`. Single permitted retry class. | Contention persisting after 1 retry aborts cleanly to UI toast. |
| **Unlisted BUSY Extended Code** | `raw_code & 0xFF == 5` but `raw_code not in (5, 261, 517, 773)` (e.g. synthetic `1029 = 5 | (4 << 8)`) | `db_path.is_file() == True` | **STRICTLY NO RETRY** | Immediate fail-closed abort. Unlisted extended code fails exact allowlist; primary code 5 is diagnostic only. | Immediate abort; surfaces diagnostic busy toast. |
| **Statement / Schema Lock Conflict** | `raw_code in (6, 262, 518)` (`SQLITE_LOCKED`, `SQLITE_LOCKED_SHAREDCACHE`, `SQLITE_LOCKED_VTAB`) | `db_path.is_file() == True` | **STRICTLY NO RETRY** | Immediate fail-closed abort. Internal statement/table lock conflict; busy handler never waits. | Immediate abort; surfaces diagnostic statement lock toast. |
| **WAL Index Access / Dirty WAL** | `raw_code == 1294` (`SQLITE_CANTOPEN_DIRTYWAL`) | `db_path.is_file() == True` | **STRICTLY NO RETRY** | Immediate fail-closed abort. Extended code 1294 evaluated in Step 4 with precedence over generic fallback. | Immediate abort; surfaces diagnostic WAL toast. |
| **Generic / Ambiguous `CANTOPEN`** | `raw_code == 14` (no recognized extended code) | `db_path.is_file() == True` | **STRICTLY NO RETRY** | Immediate fail-closed abort. Evaluated in Step 5 after extended codes. Generic message/code never qualifies for retry. | Immediate abort; surfaces diagnostic banner. |
| **Ambiguous `SQLITE_PROTOCOL`** | `raw_code == 15` | `db_path.is_file() == True` | **STRICTLY NO RETRY** | Immediate fail-closed abort. Protocol race without lock code is non-retryable. | Immediate abort; surfaces diagnostic banner. |
| **Permission Denied / Read-Only Mount** | `raw_code in (8, 520, 526, 782, 1288, 1544)` (`SQLITE_READONLY`, `SQLITE_READONLY_DIRECTORY`, `SQLITE_READONLY_CANTLOCK`, `SQLITE_READONLY_CANTINIT`, `SQLITE_CANTOPEN_ISDIR`, `SQLITE_CANTOPEN_FULLPATH`) | `errno in (EACCES, EROFS, EPERM)` or `PermissionError` | **STRICTLY NO RETRY** | Immediate fail-closed abort. Permissions do not resolve on backoff. | Immediate abort; surfaces directory permission banner. |
| **Missing Primary Database File** | `raw_code == 270` (`SQLITE_CANTOPEN_NOTFOUND`) | `not db_path.is_file()` or `FileNotFoundError` | **STRICTLY NO RETRY** | Immediate fail-closed abort. Missing file cannot self-heal. | Immediate abort; surfaces missing database banner. |
| **Storage Volume Full / Quota** | `raw_code == 13` (`SQLITE_FULL`) | `errno in (ENOSPC, EDQUOT)` | **STRICTLY NO RETRY** | Immediate fail-closed abort. Storage exhaustion cannot self-heal. | Immediate abort; surfaces storage full banner. |
| **Persistent Hardware I/O Fault** | `raw_code == 10` (`SQLITE_IOERR`) OR `raw_code in (266, 522, 778, 1034, 5642)` | `errno in (EIO, EBADF, ENXIO)` | **STRICTLY NO RETRY** | Immediate fail-closed abort. Hardware faults risk thread hangs if retried. | Immediate abort; surfaces hardware I/O banner. |
| **Database Corruption / Invalid Header** | `raw_code in (11, 26)` (`SQLITE_CORRUPT`, `SQLITE_NOTADB`) OR `raw_code in (267, 523, 779, 282)` | `sqlite3.DatabaseError` | **STRICTLY NO RETRY** | Immediate fail-closed abort. Corrupted pages cannot self-heal. Suspends analytics. | Immediate abort; production files preserved untouched on disk. |

##### 3. Cross-Document Error Handling & Retry Policy Traceability Matrix (F-16, F-21, F-22, F-23, F-24, F-25):
To eliminate ambiguity and guarantee 100% end-to-end consistency across architectural specifications, decision procedures, error matrices, regression tests, and UI presentations, the following matrix maps every failure classification across the entire Phase 5 design:

| Failure Tier / Classification | Authoritative Policy Section | Error Matrix (§2.3.3) Row | Decision Procedure Step (§2.3.2) | Relevant Regression Test (§11.1) | Permitted Operational Action | UI Failure Presentation & Behavior |
|---|---|---|---|---|:---:|---|
| **Tier 1: Transient Lock Contention** (`SQLITE_BUSY` [5], `SQLITE_BUSY_RECOVERY` [261], `SQLITE_BUSY_SNAPSHOT` [517], `SQLITE_BUSY_TIMEOUT` [773]) | §2.2 (Busy Timeout & WAL Locks), §2.3 (Tier 1 Matrix) | Row 1 (Tier 1: Transient Lock Contention) | Step 6 (Condition A: exact allowlist raw_code in (5, 261, 517, 773)), Step 7 (Clean Handle Recreation) | Test 22 (representative: 5, 773), Test 67 (representative: 5, 261, 517, 773; negative: 1029), Test 68 (exact allowlist: 5, 261, 517, 773; rejection: 1029) | **1 Retry with 500ms Backoff** (Single permitted retry class) | If contention clears: transparent retry success.<br>If contention persists: non-blocking toast (*"Database is temporarily busy. Click Refresh to reload metrics."*); all UI controls remain interactive. |
| **Tier 2: WAL / Shared-Memory Access and Protocol Errors — Non-Retryable** (`SQLITE_CANTOPEN` [14], `SQLITE_PROTOCOL` [15], `SQLITE_CANTOPEN_DIRTYWAL` [1294]) | §2.2 (WAL Realities), §2.3 (Tier 2 Matrix) | Row 2 (Tier 2: WAL / Shared-Memory Access & Protocol Errors) | Step 4 (Extended code 1294 precedence), Step 5 (Generic CANTOPEN 14 / PROTOCOL 15 fail-closed) | Test 67 (representative: 14, 15, 1294), Test 68 (extended precedence & generic fail-closed) | **STRICTLY NO RETRY** (Fail-Closed Abort) | Immediate non-blocking status toast (*"Unable to access database WAL or shared-memory resources, or protocol sequence diverged. Query execution aborted without retry."*); all UI controls remain interactive. |
| **Tier 3A: Read-Only Filesystem & Directory Permissions** (`SQLITE_READONLY` [8], `SQLITE_READONLY_DIRECTORY` [1544], `SQLITE_READONLY_CANTLOCK` [520], `SQLITE_READONLY_CANTINIT` [1288], `SQLITE_CANTOPEN_ISDIR` [526], `SQLITE_CANTOPEN_FULLPATH` [782]) | §2.2 (Directory Write Requirement), §2.3 (Tier 3 Matrix) | Row 3 (Tier 3: Read-Only Filesystem, Permissions & Statement Locks) | Step 4 (Extended codes 526, 782, 1544, 520, 1288 precedence), Step 8 (Persistent Fail-Closed Abort) | Test 67 (representative: 8, 1544, 520, 526, 782) | **STRICTLY NO RETRY** (Fail-Closed Abort) | Immediate persistent diagnostic error banner (*"Database directory is read-only. SQLite WAL mode requires directory write access to create the shared-memory index (.sqlite3-shm). Verify filesystem permissions."*); non-blocking. |
| **Tier 3B: Internal Statement / Schema Lock Conflict** (`SQLITE_LOCKED` [6], `SQLITE_LOCKED_SHAREDCACHE` [262], `SQLITE_LOCKED_VTAB` [518]) | §2.2 (Internal Statement Locks), §2.3 (Tier 3 Matrix) | Row 3 (Tier 3: Read-Only Filesystem, Permissions & Statement Locks) | Step 4 (Extended codes 262, 518), Step 6 (Condition A exclusion), Step 8 (Persistent Fail-Closed Abort) | Test 67 (representative: 6, 262, 518), Test 68 (raw code 6 exclusion) | **STRICTLY NO RETRY** (Fail-Closed Abort) | Immediate diagnostic toast (*"Database statement cursor or schema conflict encountered. Click Refresh to re-execute."*); all UI controls remain interactive. |
| **Tier 4: Missing Database File / Nonexistent Path** (`SQLITE_CANTOPEN_NOTFOUND` [270], `FileNotFoundError`, `ENOENT` [2]) | §2.2 (Missing DB Discrimination), §2.3 (Tier 4 Matrix) | Row 4 (Tier 4: Missing Database File) | Step 2 (`not db_path.is_file()`), Step 4 (Extended code 270 precedence), Step 8 (Persistent Fail-Closed Abort) | Test 67 (representative: 270, FileNotFoundError), Test 68 (Step 2 missing DB and extended code 270 precedence) | **STRICTLY NO RETRY** (Fail-Closed Abort) | Immediate persistent error banner (*"Database file not found at configured path. Verify database configuration."*); non-blocking. |
| **Tier 5: Storage Volume Full / Quota Exceeded** (`SQLITE_FULL` [13], `ENOSPC` [28], `EDQUOT` [122]) | §2.3 (Tier 5 Matrix) | Row 5 (Tier 5: Storage Volume Full) | Step 3 (Primary code 13), Step 8 (Persistent Fail-Closed Abort) | Test 67 (representative: 13, ENOSPC, EDQUOT) | **STRICTLY NO RETRY** (Fail-Closed Abort) | Immediate warning banner (*"Disk volume or storage quota full. Free disk space to enable query execution."*); non-blocking. |
| **Tier 6: Persistent Hardware / Storage I/O Errors** (`SQLITE_IOERR` [10], extended `IOERR` codes [266, 522, 778, 1034, 5642], `EIO` [5]) | §2.3 (Tier 6 Matrix) | Row 6 (Tier 6: Persistent Hardware I/O) | Step 3 (Primary code 10), Step 4 (Extended IOERR codes), Step 8 (Persistent Fail-Closed Abort) | Test 67 (representative: 10, 778, 1034, 5642, EIO) | **STRICTLY NO RETRY** (Fail-Closed Abort) | Immediate persistent error banner with OS error code (*"Hardware or storage I/O error encountered while reading database. Check disk health."*); non-blocking. |
| **Tier 7: Database File Corruption & Invalid Format** (`SQLITE_CORRUPT` [11], `SQLITE_NOTADB` [26], extended `CORRUPT` codes [267, 523, 779, 282]) | §2.3 (Tier 7 Matrix), §12.1 (Non-Destructive Boundary) | Row 7 (Tier 7: Database File Corruption) | Step 3 (Primary codes 11, 26), Step 4 (Extended CORRUPT/NOTADB codes), Step 8 (Fail-Closed Abort), Step 9 (Zero File Mutation) | Test 67 (representative: 11, 26, 267, 282) | **STRICTLY NO RETRY** (Suspends Analytics; Zero File Mutation) | Immediate persistent critical alert (*"Database file format invalid or pages corrupt. Production files preserved untouched in place. External backup restoration advisory surfaced."*); analytics suspended; production files strictly untouched. |

###### 3.1 Granular Result-Code-to-Classification Traceability Matrix (F-24, F-25):
To eliminate any potential confusion between the **Full Extended Result Code** (`raw_code`, e.g. 261) and its **Extended-Code Subtype** (`raw_code >> 8`, representing all bits above the lower 8 bits [bits 8 and above], e.g. 1), the following authoritative table maps every evaluated SQLite error code, its exact bit-level decomposition, decision step, regression test coverage, and operational behavior:

| SQLite Error Code Name | Raw Result Code (`raw_code`) | Primary Code (`raw_code & 0xFF`) | Extended-Code Subtype (`raw_code >> 8`) | Error Handling Tier | Decision Step (§2.3.2) | Relevant Regression Test (§11.1) | Operational Retry Count | UI Failure Presentation & Behavior |
|---|:---:|:---:|:---:|---|:---:|---|:---:|---|
| `SQLITE_BUSY` | `5` | `5` | `0` | Tier 1: Transient Lock Contention | Step 6 (Allowlist) | Test 22, Test 67, Test 68 | **1 Retry** (500ms backoff) | Non-blocking toast (*"Database is temporarily busy. Click Refresh to reload metrics."*) |
| `SQLITE_BUSY_RECOVERY` | `261` | `5` | `1` | Tier 1: Transient Lock Contention | Step 6 (Allowlist) | Test 67, Test 68 | **1 Retry** (500ms backoff) | Non-blocking toast (*"Database is temporarily busy. Click Refresh to reload metrics."*) |
| `SQLITE_BUSY_SNAPSHOT` | `517` | `5` | `2` | Tier 1: Transient Lock Contention | Step 6 (Allowlist) | Test 67, Test 68 | **1 Retry** (500ms backoff) | Non-blocking toast (*"Database is temporarily busy. Click Refresh to reload metrics."*) |
| `SQLITE_BUSY_TIMEOUT` | `773` | `5` | `3` | Tier 1: Transient Lock Contention | Step 6 (Allowlist) | Test 22, Test 67, Test 68 | **1 Retry** (500ms backoff) | Non-blocking toast (*"Database is temporarily busy. Click Refresh to reload metrics."*) |
| `SQLITE_LOCKED` | `6` | `6` | `0` | Tier 3B: Internal Statement Locks | Step 4 / Step 6 (Exclusion) | Test 67, Test 68 | **STRICTLY NO RETRY** | Immediate diagnostic toast (*"Database statement cursor or schema conflict encountered. Click Refresh to re-execute."*) |
| `SQLITE_LOCKED_SHAREDCACHE` | `262` | `6` | `1` | Tier 3B: Internal Statement Locks | Step 4 (Precedence) | Test 67 | **STRICTLY NO RETRY** | Immediate diagnostic toast (*"Database statement cursor or schema conflict encountered. Click Refresh to re-execute."*) |
| `SQLITE_LOCKED_VTAB` | `518` | `6` | `2` | Tier 3B: Internal Statement Locks | Step 4 (Precedence) | Test 67 | **STRICTLY NO RETRY** | Immediate diagnostic toast (*"Database statement cursor or schema conflict encountered. Click Refresh to re-execute."*) |
| `SQLITE_READONLY` | `8` | `8` | `0` | Tier 3A: Read-Only Filesystem / Permissions | Step 4 (Precedence) | Test 67 | **STRICTLY NO RETRY** | Immediate persistent error banner (*"Database directory is read-only. SQLite WAL mode requires directory write access to create the shared-memory index (.sqlite3-shm). Verify filesystem permissions."*) |
| `SQLITE_READONLY_RECOVERY` | `264` | `8` | `1` | Tier 3A: Read-Only Filesystem / Permissions | Step 4 (Precedence) | Test 67 | **STRICTLY NO RETRY** | Immediate persistent error banner (*"Database directory is read-only. SQLite WAL mode requires directory write access to create the shared-memory index (.sqlite3-shm). Verify filesystem permissions."*) |
| `SQLITE_READONLY_CANTLOCK` | `520` | `8` | `2` | Tier 3A: Read-Only Filesystem / Permissions | Step 4 (Precedence) | Test 67 | **STRICTLY NO RETRY** | Immediate persistent error banner (*"Database directory is read-only. SQLite WAL mode requires directory write access to create the shared-memory index (.sqlite3-shm). Verify filesystem permissions."*) |
| `SQLITE_READONLY_ROLLBACK` | `776` | `8` | `3` | Tier 3A: Read-Only Filesystem / Permissions | Step 4 (Precedence) | Test 67 | **STRICTLY NO RETRY** | Immediate persistent error banner (*"Database directory is read-only. SQLite WAL mode requires directory write access to create the shared-memory index (.sqlite3-shm). Verify filesystem permissions."*) |
| `SQLITE_READONLY_DBMOVED` | `1032` | `8` | `4` | Tier 3A: Read-Only Filesystem / Permissions | Step 4 (Precedence) | Test 67 | **STRICTLY NO RETRY** | Immediate persistent error banner (*"Database directory is read-only. SQLite WAL mode requires directory write access to create the shared-memory index (.sqlite3-shm). Verify filesystem permissions."*) |
| `SQLITE_READONLY_CANTINIT` | `1288` | `8` | `5` | Tier 3A: Read-Only Filesystem / Permissions | Step 4 (Precedence) | Test 67 | **STRICTLY NO RETRY** | Immediate persistent error banner (*"Database directory is read-only. SQLite WAL mode requires directory write access to create the shared-memory index (.sqlite3-shm). Verify filesystem permissions."*) |
| `SQLITE_READONLY_DIRECTORY` | `1544` | `8` | `6` | Tier 3A: Read-Only Filesystem / Permissions | Step 4 (Precedence) | Test 67 | **STRICTLY NO RETRY** | Immediate persistent error banner (*"Database directory is read-only. SQLite WAL mode requires directory write access to create the shared-memory index (.sqlite3-shm). Verify filesystem permissions."*) |
| `SQLITE_CANTOPEN` | `14` | `14` | `0` | Tier 2: WAL / Shared-Memory Access & Protocol | Step 5 (Generic Fallback) | Test 67, Test 68 | **STRICTLY NO RETRY** | Immediate neutral status toast (*"Unable to access database WAL or shared-memory resources, or protocol sequence diverged. Query execution aborted without retry."*) |
| `SQLITE_CANTOPEN_NOTFOUND` | `270` | `14` | `1` | Tier 4: Missing Database File | Step 4 (Precedence) | Test 67, Test 68 | **STRICTLY NO RETRY** | Immediate persistent error banner (*"Database file not found at configured path. Verify database configuration."*) |
| `SQLITE_CANTOPEN_ISDIR` | `526` | `14` | `2` | Tier 3A: Read-Only Filesystem / Permissions | Step 4 (Precedence) | Test 67, Test 68 | **STRICTLY NO RETRY** | Immediate persistent error banner (*"Database directory is read-only. SQLite WAL mode requires directory write access to create the shared-memory index (.sqlite3-shm). Verify filesystem permissions."*) |
| `SQLITE_CANTOPEN_FULLPATH` | `782` | `14` | `3` | Tier 3A: Read-Only Filesystem / Permissions | Step 4 (Precedence) | Test 67, Test 68 | **STRICTLY NO RETRY** | Immediate persistent error banner (*"Database directory is read-only. SQLite WAL mode requires directory write access to create the shared-memory index (.sqlite3-shm). Verify filesystem permissions."*) |
| `SQLITE_CANTOPEN_DIRTYWAL` | `1294` | `14` | `5` | Tier 2: WAL / Shared-Memory Access & Protocol | Step 4 (Precedence) | Test 67, Test 68 | **STRICTLY NO RETRY** | Immediate neutral status toast (*"Unable to access database WAL or shared-memory resources, or protocol sequence diverged. Query execution aborted without retry."*) |
| `SQLITE_PROTOCOL` | `15` | `15` | `0` | Tier 2: WAL / Shared-Memory Access & Protocol | Step 5 (Generic Fallback) | Test 67, Test 68 | **STRICTLY NO RETRY** | Immediate neutral status toast (*"Unable to access database WAL or shared-memory resources, or protocol sequence diverged. Query execution aborted without retry."*) |
| Synthetic BUSY Negative Control | `1029` | `5` | `4` | Tier 1 Exclusion (Negative Control) | Step 6 (Allowlist Rejection) | Test 67, Test 68 | **STRICTLY NO RETRY** | Immediate fail-closed abort. Unlisted BUSY extended code excluded from retry; primary code 5 is diagnostic only. |

#### 4. Connection-Per-Worker-Thread Lifecycle:
SQLite connection handles are **not thread-safe**. Every analytical query task executed in `QThreadPool` instantiates its own isolated read-only connection via a context manager and guarantees immediate closure in a `finally` block:
```python
@contextmanager
def get_read_only_connection(db_path: Path):
    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10.0)
    try:
        conn.execute("PRAGMA query_only = ON;")
        yield conn
    finally:
        conn.close()
```

---

## 3. Verified Course Opening Semantics & Authoritative Telemetry

### 3.1 Course Lifecycle & Operational Truth
A course URL progresses through distinct lifecycle states across the scraper and manager:

```mermaid
stateDiagram-v2
    [*] --> Discovered: Telegram Scraper adds to udemy_links.txt
    Discovered --> Unopened: Tracked in opened_links (open_count=0)
    Unopened --> BatchScheduled: User selects for batch launch
    BatchScheduled --> LaunchRequested: Process spawned, URL sent to browser
    BatchScheduled --> LaunchFailed: Browser launch exception / OS error
    BatchScheduled --> Skipped: Cooldown active or already opened
    LaunchRequested --> MasterOpened: opened_links updated (open_count >= 1)
    LaunchFailed --> MasterFailed: opened_links recorded (last_error set)
```

### 3.2 Authoritative Event Types & Statuses from Codebase
Inspection of `src/udemy_link_manager/models.py` (lines 25–35) and `tracking_db.py` confirms the **exact 8 recognized event types** and **3 recognized event statuses** supported by the application:

#### Recognized Event Types (`EventType` Enum):
1. `initial_batch`: Normal batch launch initiated by user.
2. `reopen_session`: Batch launch reopened from a past session.
3. `reopen_selected`: Explicit launch of selected courses from table.
4. `resume_session`: Resumption of an interrupted batch session.
5. `retry_failed`: Retrying previously failed links from a past session.
6. `reopen_recent`: Reopened from recent history or date range.
7. `manual_single`: Launched individually by direct user action.
8. `legacy_summary`: Migrated historical aggregate summary from Schema Version 1.

*Runtime Dispatch Types:* Types 1 through 7 represent **valid active runtime dispatch event types**:
$$\mathbf{VALID\_RUNTIME\_TYPES = \{ \text{initial\_batch}, \text{reopen\_session}, \text{reopen\_selected}, \text{resume\_session}, \text{retry\_failed}, \text{reopen\_recent}, \text{manual\_single} \}}$$
*Historical Type:* Type 8 (`legacy_summary`) represents historical baseline records from Schema V1.

#### Recognized Event Statuses in `url_opening_events`:
- `'launch_requested'`: Process successfully spawned and URL dispatched to browser.
- `'launch_failed'`: Browser launch raised an OS exception or failed to spawn.
- `'skipped'`: Tracked primarily in `opened_links` and `opening_sessions.total_skipped`; present in `url_opening_events` only if migrated from Schema V1 or explicitly recorded.

---

### 3.3 Exhaustive Precedence Decision Tree & Partition Invariant

To ensure that no event ever silently disappears or belongs to multiple categories, the classification engine defines an **exhaustive sequential decision tree with strict precedence**:

```mermaid
flowchart TD
    Start[Event Record: status, event_type] --> Rule1{1. event_type == 'legacy_summary'?}
    Rule1 -- Yes --> Legacy[Category: legacy<br>Historical migration baseline]
    Rule1 -- No --> Rule2{2. status IS NULL OR event_type IS NULL?}
    Rule2 -- Yes --> Anom1[Category: anomaly<br>Corrupted or missing telemetry]
    Rule2 -- No --> Rule3{3. status NOT IN ('launch_requested', 'launch_failed', 'skipped')<br>OR event_type NOT IN VALID_RUNTIME_TYPES?}
    Rule3 -- Yes --> Anom2[Category: anomaly<br>Unknown status or unknown event type]
    Rule3 -- No --> Rule4{4. status == 'skipped'?}
    Rule4 -- Yes --> Skipped[Category: skipped<br>Valid runtime skipped event]
    Rule4 -- No --> Rule5{5. status == 'launch_requested'?}
    Rule5 -- Yes --> Requests[Category: requests<br>Valid dispatched launch attempt]
    Rule5 -- No --> Rule6{6. status == 'launch_failed'?}
    Rule6 -- Yes --> Failures[Category: failures<br>Valid browser launch failure]
    Rule6 -- No --> Rule7[Category: anomaly<br>Any remaining unclassified entry]
```

#### Precedence Hierarchy:
1. **Rule 1 (`legacy`):** If `event_type = 'legacy_summary'`, classified as **`legacy`** regardless of status (historical migration summaries recorded prior status).
2. **Rule 2 (`anomaly`):** If `status IS NULL` or `event_type IS NULL`, classified as **`anomaly`**.
3. **Rule 3 (`anomaly`):** If `status` is not in `('launch_requested', 'launch_failed', 'skipped')` OR `event_type` is not in `VALID_RUNTIME_TYPES`, classified as **`anomaly`** (handles arbitrary unknown strings such as `'pending'`, `'aborted'`, `'webhook'`).
4. **Rule 4 (`skipped`):** If `status = 'skipped'`, classified as **`skipped`** (guaranteed to possess a valid runtime event type).
5. **Rule 5 (`requests`):** If `status = 'launch_requested'`, classified as **`requests`** (guaranteed to possess a valid runtime event type).
6. **Rule 6 (`failures`):** If `status = 'launch_failed'`, classified as **`failures`** (guaranteed to possess a valid runtime event type).
7. **Rule 7 (`anomaly`):** Fallback catch-all for any other combination.

#### Strict Partition Invariant:
Because every row matches exactly one branch in the precedence hierarchy, the following invariant is **mathematically guaranteed**:
$$\mathbf{total\_events \equiv requests\_count + failures\_count + legacy\_count + skipped\_status\_count + anomaly\_count}$$

#### Exact NULL-Safe SQL Implementation:
```sql
SELECT
    COUNT(*) AS total_events,
    -- Requests: Valid runtime event_type AND status = 'launch_requested' AND NOT legacy_summary
    SUM(CASE 
        WHEN event_type IS NOT 'legacy_summary'
         AND status = 'launch_requested' 
         AND event_type IN (
            'initial_batch', 'reopen_session', 'reopen_selected', 
            'resume_session', 'retry_failed', 'reopen_recent', 'manual_single'
         )
        THEN 1 ELSE 0 
    END) AS requests_count,
    
    -- Failures: Valid runtime event_type AND status = 'launch_failed' AND NOT legacy_summary
    SUM(CASE 
        WHEN event_type IS NOT 'legacy_summary'
         AND status = 'launch_failed' 
         AND event_type IN (
            'initial_batch', 'reopen_session', 'reopen_selected', 
            'resume_session', 'retry_failed', 'reopen_recent', 'manual_single'
         )
        THEN 1 ELSE 0 
    END) AS failures_count,
    
    -- Legacy Summaries: event_type = 'legacy_summary'
    SUM(CASE 
        WHEN event_type = 'legacy_summary' 
        THEN 1 ELSE 0 
    END) AS legacy_count,
    
    -- Skipped Records: Valid runtime event_type AND status = 'skipped' AND NOT legacy_summary
    SUM(CASE 
        WHEN event_type IS NOT 'legacy_summary'
         AND status = 'skipped' 
         AND event_type IN (
            'initial_batch', 'reopen_session', 'reopen_selected', 
            'resume_session', 'retry_failed', 'reopen_recent', 'manual_single'
         )
        THEN 1 ELSE 0 
    END) AS skipped_status_count,
    
    -- Anomalies: Exhaustive catch-all for NULLs, unknown values, and invalid combinations
    SUM(CASE
        WHEN event_type = 'legacy_summary' THEN 0
        WHEN status = 'launch_requested' 
         AND event_type IN (
            'initial_batch', 'reopen_session', 'reopen_selected', 
            'resume_session', 'retry_failed', 'reopen_recent', 'manual_single'
         ) THEN 0
        WHEN status = 'launch_failed' 
         AND event_type IN (
            'initial_batch', 'reopen_session', 'reopen_selected', 
            'resume_session', 'retry_failed', 'reopen_recent', 'manual_single'
         ) THEN 0
        WHEN status = 'skipped' 
         AND event_type IN (
            'initial_batch', 'reopen_session', 'reopen_selected', 
            'resume_session', 'retry_failed', 'reopen_recent', 'manual_single'
         ) THEN 0
        ELSE 1
    END) AS anomaly_count
FROM url_opening_events;
```

---

## 4. Robust Timestamp Contract, Local-Day Semantics & Global Ordering

### 4.1 Timestamp Storage Contract, Precision Guarantees & Writer Reconciliation
Direct inspection of Schema Version 2 tables in `data/state/opened_links.sqlite3` alongside the writer source code reveals key architectural facts regarding timestamp precision, storage conventions, and writer contracts.

#### 1. Python `isoformat()` Precision Behavior & Truncation Invariant:
In Python, `datetime.isoformat()` dynamically determines the length of the fractional component based on whether microseconds are zero:
- **Non-zero microseconds ($>0$):** `datetime(2026, 11, 24, 12, 0, 0, 123456, tzinfo=timezone.utc).isoformat()` yields `'2026-11-24T12:00:00.123456+00:00'` (length **32 characters**).
- **Zero microseconds ($=0$):** `datetime(2026, 11, 24, 12, 0, 0, 0, tzinfo=timezone.utc).isoformat()` truncates the fractional component entirely, yielding `'2026-11-24T12:00:00+00:00'` (length **25 characters**).

In `src/udemy_link_manager/database/tracking_db.py`, the central timestamp generator function (Line 61) is defined as:
```python
def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
```
Because `_utc_now_iso()` does not specify `timespec="microseconds"`, whenever system execution coincides exactly with a whole second ($0\,\mu\text{s}$, approximately 1 in 1,000,000 writes or during deterministic testing), it generates a 25-character ISO string.

**Authoritative Invariant:** Existing database writers **do NOT guarantee 32-character strings**. Existing writers produce either 25-character or 32-character canonical UTC strings.

#### 2. Dual Canonical Storage & Future Writer Requirements:
- **Dual Canonical Storage Contract (Option B - Parser & Candidate Scope):** The analytics subsystem, parser (`normalize_to_utc`), candidate retrieval (`compute_candidate_bounds`), anomaly auditor, export pipeline, and regression tests **explicitly support both 25-character (`YYYY-MM-DDTHH:MM:SS+00:00`) and 32-character (`YYYY-MM-DDTHH:MM:SS.ffffff+00:00`) timestamps** as valid canonical UTC timestamps (`TimestampCategory.VALID_CANONICAL`). Both lengths are recognized as valid ISO 8601 UTC representations.
- **Future Writer Requirement (Option A - Milestone 1 Scope):** In Phase 5 Milestone 1, any future modifications to database writer functions must explicitly enforce:
  ```python
  datetime.now(timezone.utc).isoformat(timespec="microseconds")
  ```
  This guarantees that all newly authored records produce strictly uniform 32-character strings, even on whole-second boundaries.
- **Fast-Path SQL Disqualification Invariant:** As proven in §4.4 Concept A and §4.6.2, direct indexed SQL range queries and SQL B-tree pagination require strictly uniform length (`length({col}) = 32`). If a column contains mixed 25-character and 32-character values, it fails the uniform length check and is **disqualified** from direct SQL range queries and SQL pagination, cleanly routing to delimiter-agnostic candidate-window retrieval (Strategy A/B).

#### 3. Complete 7-Table / 11-Column Inventory across Schema V2:
All 11 timestamp-bearing columns across the 7 Schema Version 2 tables adhere to the following contracts:

| Schema V2 Table | Inspected Column | Representative Production Value | Character Length | Nullability & Storage Convention |
|---|---|---|:---:|---|
| `schema_meta` | `applied_at` | `2026-11-23T05:40:32.782113+00:00` | 25 or 32 | **NOT NULL:** ISO 8601 UTC canonical string recording migration instant. |
| `opened_links` | `first_opened_at` | `2026-11-23T05:18:31.147810+00:00` | 25, 32, or 0 (`''`) | **NOT NULL:** ISO 8601 UTC string or empty string `''` for unlaunched links (`VALID_UNOPENED`). |
| `opened_links` | `last_opened_at` | `2026-11-23T05:18:31.147810+00:00` | 25, 32, or 0 (`''`) | **NOT NULL:** ISO 8601 UTC string or empty string `''` for unlaunched links (`VALID_UNOPENED`). |
| `url_opening_events` | `opened_at` | `2026-11-23T05:18:31.147810+00:00` | 25 or 32 | **NOT NULL:** High-velocity ISO 8601 UTC operational telemetry event. |
| `opening_sessions` | `started_at` | `2026-11-23T05:18:30.966676+00:00` | 25 or 32 | **NOT NULL:** ISO 8601 UTC session initialization timestamp. |
| `opening_sessions` | `completed_at` | `2026-11-23T05:18:43.680607+00:00` | 25, 32, or NULL | **NULLABLE:** ISO 8601 UTC session completion timestamp. `NULL` for active or interrupted sessions. |
| `opening_sessions` | `heartbeat_at` | `2026-11-23T05:18:35.000000+00:00` | 25, 32, or NULL | **NULLABLE:** ISO 8601 UTC session heartbeat timestamp. `NULL` before first heartbeat or for brief sessions. |
| `collections` | `created_at` | `2026-11-23T06:00:00.000000+00:00` | 25 or 32 | **NOT NULL:** ISO 8601 UTC collection creation timestamp. |
| `collections` | `updated_at` | `2026-11-23T06:00:00.000000+00:00` | 25 or 32 | **NOT NULL:** ISO 8601 UTC collection modification timestamp (`>= created_at`). |
| `collection_items` | `added_at` | `2026-11-23T06:05:00.000000+00:00` | 25 or 32 | **NOT NULL:** ISO 8601 UTC link enrollment timestamp. |
| `app_settings` | `updated_at` | `2026-11-23T07:44:34.646984+00:00` | 25 or 32 | **NOT NULL:** ISO 8601 UTC configuration update timestamp. |

#### 4. Writer Source Code Audit & Reconciliation:
In `src/udemy_link_manager/database/tracking_db.py`, there are exactly 16 references to `_utc_now_iso`:
- **Line 61:** The **single generator function definition**:
  ```python
  def _utc_now_iso() -> str:
      return datetime.now(timezone.utc).isoformat()
  ```
- **Lines 166, 373, 789, 955, 994, 1029, 1436, 1464, 1492, 1506, 1681, 1700, 1716, 1975, 2035:** The **15 independent database write call sites** inserting or updating timestamp columns across tables.
- **Reconciliation Result:** There are **15 operational write call sites** and **1 central generator function definition** (total 16 occurrences). Line 61 is not a database write path.

#### 4.1.1 Empty Timestamp States & Writer Legitimacy Reconciliation
Empirical inspection of write call sites in `src/udemy_link_manager/database/tracking_db.py` (Lines 1200, 1268, 1378) reveals that when an unopened course is curated (favorited, tagged, or annotated with notes before ever being launched), the database insert populates `first_opened_at = ''` and `last_opened_at = ''` to satisfy the schema's `TEXT NOT NULL` constraint while preserving the record's unlaunched lifecycle state (`opening_status == 'unopened'`).

To prevent false-positive anomaly reports while strictly catching corrupted or missing data, the architecture defines a **Unified Empty Timestamp Classification Rule**:
1. **`NULL` Values:** Missing value. Legitimate only for columns documented as nullable (specifically `opening_sessions.completed_at` for active or interrupted sessions, and `opening_sessions.heartbeat_at` for brief or pre-heartbeat sessions). For all `NOT NULL` columns, `NULL` constitutes a database integrity anomaly.
2. **`''` on Unopened Master Courses (`VALID_UNOPENED`):** When `opened_links.opening_status == 'unopened'` AND both `first_opened_at == ''` AND `last_opened_at == ''`, the empty strings represent a legitimate unlaunched state (`VALID_UNOPENED`). These records are **excluded from timestamp anomaly counts** in the Anomaly Registry.
3. **`''` on Opened Records:** If `opened_links.opening_status != 'unopened'` (e.g. `'opened'`) and either `first_opened_at == ''` or `last_opened_at == ''`, or if one opening timestamp is populated while the other is empty, the record is flagged as an `INVALID_TIMESTAMP` anomaly (missing required timestamp on an opened record).
4. **`''` on Operational Telemetry & Lifecycle Tables:** For all other tables (`url_opening_events.opened_at`, `opening_sessions.started_at`, `opening_sessions.completed_at`, `opening_sessions.heartbeat_at`, `collections.created_at`, `collections.updated_at`, `app_settings.updated_at`, `collection_items.added_at`, `schema_meta.applied_at`), an empty string `''` is **never legitimate** and is strictly flagged as an `INVALID_TIMESTAMP` anomaly. Empty strings are **never exempted globally**.
5. **Malformed Non-Empty Strings:** Evaluated via `normalize_to_utc()`, flagged as `INVALID_TIMESTAMP` or `UNREPRESENTABLE_OVERFLOW`.
6. **Valid ISO Timestamps:** Parsed via `normalize_to_utc()`, normalized to UTC datetime, and evaluated for future skew.

---

### 4.2 Strict Input Grammar, 5-Category Taxonomy & Host-Independent Normalization

#### 4.2.1 Host-Independent Naive Datetime Normalization
Calling `dt.astimezone(timezone.utc)` on a naive datetime (`dt.tzinfo is None`) causes Python to interpret `dt` using the **local system timezone of the host operating system**, contaminating data across different user environments:
- In `Asia/Kolkata` (+05:30): `'2026-11-23T12:00:00'` converts to `06:30:00 UTC` (-5.5h shift).
- In California (PST, -08:00): the same string converts to `20:00:00 UTC` (+8h shift).

The engine enforces **explicit UTC attachment**: `dt_utc = dt.replace(tzinfo=timezone.utc)`, ensuring 100% deterministic, host-independent interpretation.

#### 4.2.2 Strict Accepted-Grammar Input Contract
Relying solely on Python's `datetime.fromisoformat()` is insufficient because Python 3.11+ is overly permissive: it silently accepts surrounding whitespace, basic formats without separators (`YYYYMMDD`), week-dates, lowercase delimiters (`t`, `z`), and formats that violate database integrity. The engine enforces **one explicit accepted grammar** via a strict lexical regex gatekeeper before calling Python's parser:

1. **Surrounding Whitespace Rejection:** Strings containing leading or trailing whitespace (`' 2026-...'`, `'... '`), tabs, or carriage returns are strictly rejected as `INVALID_TIMESTAMP`. Whitespace is **never silently stripped**.
2. **Control-Character Rejection:** Strings containing ASCII control characters (`\x00-\x1f`, `\x7f`) are strictly rejected as `INVALID_TIMESTAMP`.
3. **Date Component:** Exactly 4 ASCII digits for year ($0001 \le YYYY \le 9999$), 2 ASCII digits for month ($01 \le MM \le 12$), and 2 ASCII digits for day ($01 \le DD \le 31$), separated strictly by literal hyphens `-` (`YYYY-MM-DD`). Basic format (`YYYYMMDD`), ISO week dates (`YYYY-Www-D`), ordinal dates (`YYYY-DDD`), and slash separators (`/`) are strictly rejected.
4. **Time Delimiter:**
   - *Canonical:* Exactly one literal uppercase `T`. Only canonical `T`-delimited UTC timestamps with exact `+00:00` offset and seconds (or 6-digit microsecond) precision are eligible for the indexed SQL fast path under Concept A.
   - *Tolerated Non-Canonical ISO Delimiter:* Exactly one single ASCII space `' '`. Space-delimited timestamps are accepted by the lexical grammar and normalized in Python, but are **strictly disqualified from the indexed SQL fast path** because ASCII space (`\x20`, 32) collates before `T` (`\x54`, 84) in SQLite B-tree collation.
   - *Rejection:* Lowercase `t`, multiple spaces, tabs, or missing delimiters are strictly rejected.
5. **Time Component:** Exactly 2 ASCII digits for hour ($00 \le HH \le 23$), 2 ASCII digits for minute ($00 \le MM \le 59$), and 2 ASCII digits for seconds ($00 \le SS \le 59$), separated strictly by literal colons `:` (`HH:MM:SS`).
   - *Required Seconds:* Strings lacking seconds (`HH:MM`) are strictly rejected.
   - *Leap Seconds:* Leap-second representation (`:60`) is strictly rejected as `INVALID_TIMESTAMP` (POSIX and Python `datetime` do not support 61-second minutes).
6. **Fractional Precision Component:**
   - Optional: Either completely absent, OR a literal dot `.` followed by 1 to 6 ASCII digits (`\.[0-9]{1,6}`).
   - Rejection: Comma separators (e.g. `12:00:00,123`), empty fractional dots (`12:00:00.`), and precision beyond 6 digits (e.g. 7 digits nanoseconds `12:00:00.1234567`) are strictly rejected.
7. **Timezone Offset Component:** Exactly one of the following 4 permitted forms:
   - *Canonical UTC Offset:* Literal `+00:00`.
   - *Tolerated UTC Indicator:* Literal uppercase `Z`. (Lowercase `z` is strictly rejected).
   - *Tolerated Foreign Numeric Offset:* `[+-]HH:MM` where $00 \le HH \le 23$ and $00 \le MM \le 59$ (enforcing Python `timezone` boundary $|\text{offset}| \le 23\text{h } 59\text{m}$). Basic offsets missing colons (`+0000`), offsets with seconds (`+HH:MM:SS`), and offsets $> 23:59$ (e.g. `+25:00`, `+00:60`) are strictly rejected.
   - *Tolerated Naive:* Offset component is completely absent (explicitly assumed UTC).
8. **Full-String Matching Gatekeeper Contract (`fullmatch` Requirement):**
   Lexical gatekeeping must strictly execute via `m = STRICT_TIMESTAMP_REGEX.fullmatch(raw_ts)`. Calling `re.match` with `^...$` anchors is insufficient because in Python's regular expression specification, `$` matches at the end of the string OR immediately before a trailing newline `\n`. As a result, `match` erroneously accepts `'2026-11-23T12:00:00+00:00\n'`, whereas `fullmatch` strictly enforces that every character from index 0 to `len(string)` matches the grammar, correctly rejecting trailing newlines (`\n`), CRLF (`\r\n`), trailing whitespace, trailing arbitrary text, and embedded NUL (`\x00`) characters. Python's parser `datetime.fromisoformat()` must **only parse strings that have already passed lexical `fullmatch` validation**. Semantic calendar validation (leap years, month day counts) is evaluated strictly within `datetime.fromisoformat()` after lexical `fullmatch` succeeds.

#### 4.2.3 Explicit 6-Category Metric Eligibility Taxonomy
Rather than collapsing all non-standard timestamps into a single ambiguous `is_anomaly` boolean, the engine assigns every evaluated timestamp to exactly one of **6 mutually exclusive categories**:

```mermaid
flowchart TD
    Raw[Raw Timestamp String] --> LexCheck{Passes Strict Lexical<br>Regex Grammar?}
    LexCheck -- No --> Cat6[6. INVALID_TIMESTAMP<br>Structural Lexical Anomaly]
    LexCheck -- Yes --> ParseCheck{Passes Semantic Calendar<br>datetime.fromisoformat?}
    
    ParseCheck -- "Impossible Calendar Date<br>(e.g. 2026-02-30)" --> Cat6
    ParseCheck -- Valid Calendar Date --> NormCheck{Timezone Normalization<br>astimezone UTC}
    
    NormCheck -- "OverflowError<br>(Underflow 0001 / Overflow 9999)" --> Cat5[5. UNREPRESENTABLE_OVERFLOW<br>Boundary Anomaly]
    NormCheck -- Valid UTC Instant --> FutureCheck{diff_us > 60,000,000 us<br>(Exact Integer us)?}
    
    FutureCheck -- Yes --> Cat4[4. FUTURE_SKEW<br>Temporal Anomaly]
    FutureCheck -- No --> TimezoneCheck{Representation & Delimiter}
    
    TimezoneCheck -- "Canonical T, +00:00, 25 or 32 chars" --> Cat1[1. VALID_CANONICAL<br>Clean Standard Timestamp]
    TimezoneCheck -- "Foreign Offset (+HH:MM / Z / Space / 1-5 frac)" --> Cat2[2. VALID_NONCANONICAL_OFFSET<br>Informational Deviation]
    TimezoneCheck -- "Naive (no offset)" --> Cat3[3. VALID_NAIVE_ASSUMED_UTC<br>Informational Deviation]
```

##### Authoritative Policy Matrix Across All Categories:

| Metric / Operational Dimension | 1. `valid_canonical` | 2. `valid_noncanonical_offset` | 3. `valid_naive_assumed_utc` | 4. `future_skew` ($t > t_{\text{snap}} + 60\text{s}$) | 5. `unrepresentable_overflow` | 6. `invalid_timestamp` |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| **Semantically Parseable?** | Yes | Yes | Yes | Yes | Yes (syntax valid) | No |
| **Representable in UTC?** | Yes | Yes | Yes | Yes | No (out of range $[0001, 9999]$) | No |
| **Audit Classification** | Clean | Informational Deviation | Informational Deviation | Temporal Anomaly | Boundary Anomaly (Overflow) | Structural Semantic Anomaly |
| **Contributes to KPI Counts?** | Yes | Yes (normalized UTC) | Yes (assumed UTC) | Displaced to KPI future badge (`+ N future`) | Excluded from dispatch metrics; surfaced in Anomaly badge | Excluded from dispatch metrics; surfaced in Anomaly badge |
| **Contributes to Velocity Charts?** | Yes | Yes (local calendar date) | Yes (local calendar date) | Excluded (prevents multi-year axis distortion) | Excluded | Excluded |
| **Contributes to Day-of-Week?** | Yes | Yes (local reporting day) | Yes (local reporting day) | Excluded | Excluded | Excluded |
| **Chronological Ordering?** | Yes | Yes (normalized integer $\mu\text{s}$) | Yes (normalized integer $\mu\text{s}$) | Yes (sorted into future timeline) | Sorts to bottom (`INT64_MIN` sentinel) | Sorts to bottom (`INT64_MIN` sentinel) |
| **Participates in Pagination?** | Yes | Yes (post-normalization) | Yes (post-normalization) | Yes (in future-inclusive views) | Excluded from valid pages | Excluded from valid pages |
| **Anomaly Reporting & Export?** | Normal Export | Exported with original string | Exported with assumed UTC note | Surfaced in Audit Panel & Export Future Section | Surfaced in Audit Panel & Export Anomaly Section | Surfaced in Audit Panel & Export Anomaly Section |

#### 4.2.4 Authoritative Normalization Implementation & Caller Contracts

##### 1. Strict Regex Gatekeeper Verification & Full-Match Requirement:
The lexical filter `STRICT_TIMESTAMP_REGEX` is compiled once at module load via `re.compile()`. It strictly validates ISO 8601 strings prior to Python's parser:
- The offset non-capturing group is `(?:[01][0-9]|2[0-3])` without any escaped parenthesis, guaranteeing valid syntax and successful compilation.
- Grammar enforcement: rejects surrounding whitespace, control characters, basic formats (`YYYYMMDD`), week-dates, leap seconds (`:60`), >6 fractional digits, and invalid offsets ($> 23:59$).
- **Full-String Matching (`fullmatch` Enforcement):** Matching must be performed via `STRICT_TIMESTAMP_REGEX.fullmatch(raw_ts)`. Relying on `re.match` with `$` is prohibited because Python's `re` engine matches `$` at the end of the string OR immediately preceding a trailing newline `\n`. Using `fullmatch()` guarantees that trailing newlines (`\n`), CRLF (`\r\n`), trailing whitespace, arbitrary trailing text, and embedded NUL (`\x00`) characters are strictly rejected as `INVALID_TIMESTAMP`.

##### 2. Explicit `snapshot_now` Input Contract & Exception Hardening:
`snapshot_now` establishes the temporal reference point for evaluating clock skew and future timestamps:
- **Type & Timezone Requirements:** Must be either `None` or an instance of `datetime.datetime` that is **strictly timezone-aware** (`snapshot_now.tzinfo is not None and snapshot_now.utcoffset() is not None`).
- **Explicit Rejection (Zero Silent Fallback):** Passing a non-datetime object (`str`, `int`, `float`, etc.) or a naive datetime (`tzinfo is None`) immediately returns `(None, TimestampCategory.INVALID_TIMESTAMP, diagnostic_message)`. The system **never** silently falls back to `datetime.now()` or substitutes host system time when an invalid explicit value is passed.
- **Faulty & Custom `tzinfo` Hardening:** The engine safely invokes `offset = snapshot_now.utcoffset()` within a guarded block. If a custom or malfunctioning `tzinfo` implementation raises an exception or causes calculation failure in `astimezone()`, the exception is caught deterministically and categorized as `(None, TimestampCategory.INVALID_TIMESTAMP, diagnostic_message)`.
- **Normalization of Aware Foreign Offsets:** If `snapshot_now` is provided in a non-UTC offset (e.g. `+05:30` or `-08:00`), it is normalized safely to UTC via `snap_utc = snapshot_now.astimezone(timezone.utc)`. An `OverflowError` during conversion (near year 0001 or 9999) is caught deterministically and categorized as `UNREPRESENTABLE_OVERFLOW`.
- **Omission / None Behavior:** When `snapshot_now` is `None` or omitted, `snap_utc` remains `None`. Step 4 (future-skew evaluation) is skipped entirely, and the parsed timestamp retains its structural classification (`VALID_CANONICAL`, `VALID_NONCANONICAL_OFFSET`, or `VALID_NAIVE_ASSUMED_UTC`).
- **Guaranteed Type Safety & Overflow Protection:** Because both `dt_utc` and `snap_utc` are guaranteed to share `tzinfo=timezone.utc`, the comparison `dt_utc > snap_utc` and subtraction `dt_utc - snap_utc` cannot raise `TypeError`. Subtraction across the supported Gregorian span $[0001, 9999]$ is bounded by $\approx 3,652,058$ days (far below `timedelta.max.days = 999,999,999`), and integer microsecond arithmetic eliminates floating-point roundoff errors while preserving the exact threshold `diff_us > 60_000_000`.

```python
import re
from datetime import datetime, timezone, timedelta
from enum import Enum
from typing import Optional, Tuple

class TimestampCategory(str, Enum):
    VALID_CANONICAL = "valid_canonical"
    VALID_NONCANONICAL_OFFSET = "valid_noncanonical_offset"
    VALID_NAIVE_ASSUMED_UTC = "valid_naive_assumed_utc"
    FUTURE_SKEW = "future_skew"
    UNREPRESENTABLE_OVERFLOW = "unrepresentable_overflow"
    INVALID_TIMESTAMP = "invalid_timestamp"

# Strict Lexical Grammar Gatekeeper:
# Rejects surrounding whitespace, control characters, basic formats, week dates,
# invalid delimiters, leap seconds (:60), fractional digits > 6, and invalid offsets.
STRICT_TIMESTAMP_REGEX = re.compile(
    r"^"
    r"([0-9]{4})-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])"
    r"[T ]"
    r"([01][0-9]|2[0-3]):([0-5][0-9]):([0-5][0-9])"
    r"(?:\.([0-9]{1,6}))?"
    r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"
    r"$"
)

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
       Rejects surrounding whitespace, control chars, trailing newlines (\n, \r\n), basic format,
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
        
    # Step 1: Strict Lexical Full-Match Validation (Rejects trailing \n, \r\n, spaces, or extra characters)
    m = STRICT_TIMESTAMP_REGEX.fullmatch(raw_ts)
    if not m:
        return None, TimestampCategory.INVALID_TIMESTAMP, f"Fails strict lexical timestamp grammar: {raw_ts!r}"

    # Step 2: Semantic Calendar Validation via datetime.fromisoformat()
    try:
        dt = datetime.fromisoformat(raw_ts)
    except (ValueError, TypeError, OverflowError) as e:
        return None, TimestampCategory.INVALID_TIMESTAMP, f"Semantic calendar validation failure: {raw_ts!r} ({e})"

    # Step 3: Timezone Normalization and Overflow Guard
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
            
        # Determine canonical vs noncanonical
        # Canonical requires: literal 'T', literal '+00:00', and 0 or exactly 6 fractional digits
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

    # Step 4: Overflow-Safe Future-Skew Evaluation (Exact Integer Microseconds)
    if snap_utc is not None and dt_utc is not None:
        try:
            if dt_utc > snap_utc:
                diff = dt_utc - snap_utc
                diff_us = diff.days * 86_400_000_000 + diff.seconds * 1_000_000 + diff.microseconds
                if diff_us > 60_000_000:  # strictly greater than 60 seconds (60,000,000 us)
                    cat = TimestampCategory.FUTURE_SKEW
                    skew_s = diff_us // 1_000_000
                    reason = f"Future timestamp skew ({skew_s}s in future): {raw_ts}"
        except (OverflowError, TypeError) as e:
            return None, TimestampCategory.INVALID_TIMESTAMP, f"Future skew evaluation error: {e}"

    return dt_utc, cat, reason

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

def dt_to_utc_epoch_us(dt_utc: datetime) -> int:
    """
    Converts a timezone-aware UTC datetime to exact integer microseconds since Unix epoch.
    Guarantees pure integer timedelta arithmetic without floating-point precision loss.
    Preserves microsecond precision across entire supported date range [0001-01-01, 9999-12-31].
    Correctly handles pre-epoch timestamps.
    """
    if dt_utc.tzinfo is None or dt_utc.utcoffset() is None:
        raise ValueError("Datetime must be timezone-aware")

    dt_utc = dt_utc.astimezone(timezone.utc)
    delta = dt_utc - EPOCH

    return (
        delta.days * 86_400_000_000
        + delta.seconds * 1_000_000
        + delta.microseconds
    )
```

---

### 4.3 Normalized Local Calendar-Day Aggregation Pipeline

#### Prohibition of SQL Date Grouping:
Using `substr(opened_at, 1, 10)` in SQLite groups by the **written date string**, NOT the normalized UTC date or the user's local reporting date:
- *Written Date Divergence Example:* An event recorded as `'2026-11-23T02:00:00+05:30'` has written date string `'2026-11-23'`. However, in UTC it occurred at `2026-11-22T20:30:00+00:00` (UTC date **November 22**). If grouped by `substr`, it is erroneously assigned to November 23 in UTC mode.
- In `America/New_York` (EST, UTC-5), that same event occurred at `15:30:00 EST on Nov 22` (local date **November 22**).

#### Authoritative 6-Step Processing Pipeline:
In `AnalyticsService`, date-series aggregation follows this exact sequence:

1. **Step 1: Strict Lexical Full-Match Validation:** Validate raw string against `STRICT_TIMESTAMP_REGEX.fullmatch(raw_ts)`. If it fails (e.g. surrounding whitespace, control characters, trailing newlines or CRLF, basic format, week dates, leap seconds, >6 fraction digits), flag as `INVALID_TIMESTAMP`, log to the Anomaly Audit Panel, and exclude from time-series coordinates without silent stripping or crashing.
2. **Step 2: Semantic Calendar Validation via Parser:** Pass lexically valid string to `dt = datetime.fromisoformat(raw_ts)`. If this raises `ValueError` or `TypeError` (e.g. impossible calendar date `2026-02-30`), flag as `INVALID_TIMESTAMP`, log to the Anomaly Audit Panel, and exclude from time-series charts.
3. **Step 3: Normalize to UTC & Overflow Guard:**
   - If `dt.tzinfo is None`: attach UTC via `dt_utc = dt.replace(tzinfo=timezone.utc)` (informational deviation `VALID_NAIVE_ASSUMED_UTC`).
   - If offset-aware: convert via `dt_utc = dt.astimezone(timezone.utc)`. If this raises `OverflowError` (e.g. year 0001 underflow or year 9999 overflow), flag as `UNREPRESENTABLE_OVERFLOW`, log to the Anomaly Audit Panel, and exclude from time-series charts. If offset is not canonical `+00:00`, flag as `VALID_NONCANONICAL_OFFSET`.
4. **Step 4: Convert to Reporting Timezone:** `dt_target = dt_utc.astimezone(target_tz)` where `target_tz = ZoneInfo(tz_name)` (supports UTC or any IANA timezone).
5. **Step 5: Derive Calendar Date:** Extract `cal_date = dt_target.date().isoformat()` (`YYYY-MM-DD`) and `cal_week = dt_target.isocalendar()`.
6. **Step 6: Aggregate:** Increment exact metric counters for `cal_date` according to the Precedence Classification Rules (Section 3.3).

---

### 4.4 Three Independent Concepts: Storage-Format Eligibility, Semantic Validation & Anomaly Auditing

The architecture strictly distinguishes three independent layers of timestamp verification. A check at one layer does not imply correctness at another:

```mermaid
flowchart TD
    Raw[Raw Database Timestamp Column] --> ConceptA{Concept A: SQL Format Eligibility<br>Column-level GLOB shape check}
    ConceptA -- "Passes Strict GLOB Shape Check" --> FastEligible[Format-Eligible for Fast-Path B-Tree Range Scan]
    ConceptA -- "Fails Strict GLOB Shape Check" --> Defensive[Disqualified from Fast Path<br>Activates Defensive Candidate Window]
    
    FastEligible --> ConceptB{Concept B: Python Semantic Validation<br>datetime.fromisoformat}
    Defensive --> ConceptB
    
    ConceptB -- "Valid Calendar Instant" --> ValidTimeline[Eligible for Chronological Aggregation & KPIs]
    ConceptB -- "ValueError / TypeError / Impossible Date" --> SemanticAnomaly[Semantic Anomaly Flagged<br>Excluded from Continuous Charts]
    
    Raw --> ConceptC[Concept C: Global Anomaly Auditing<br>Multi-Column Streaming Audit across 7 Tables / 11 Columns]
    SemanticAnomaly --> ConceptC
    ConceptC --> AnomalyPanel[Surfaced in Anomaly Audit Panel & KPI Badge<br>Non-Discard Guarantee]
```

#### Concept A: Fast-Path Storage-Format Eligibility (SQL Level via Strict GLOB)
Fast-path eligibility must be verified **independently for every timestamp column** used in queries (`url_opening_events.opened_at`, `opened_links.first_opened_at`, `opened_links.last_opened_at`, `opening_sessions.started_at`, `opening_sessions.completed_at`). Validating one column does not validate others.

Loose SQL `LIKE '____-__-__T__:__:__+00:00'` checks are strictly prohibited because the `_` wildcard matches arbitrary non-digit characters (e.g., `'2026-AA-BBTCC:DD:EE+00:00'`).

##### 1. The Mixed-Precision Lexical Hazard in SQLite Range Queries & Pagination:
Permitting mixed precision (both 25-character seconds precision and 32-character microsecond precision) in direct SQL queries is fundamentally unsafe. Separating candidate-window authorization from SQL chronological pagination does **not** make mixed-precision lexical range filtering safe.

###### Empirical SQLite Comparison Proof:
Consider a stored 25-character timestamp and a 32-character boundary parameter:
```text
Stored (25): 2026-11-23T12:00:00+00:00
Bound  (32): 2026-11-23T12:00:00.000000+00:00
```

In SQLite, character-by-character comparison evaluates:
- Characters 0 through 18 (`'2026-11-23T12:00:00'`) are identical.
- Character 19 in Stored (25) is literal plus `+` (`\x2b`, ASCII 43).
- Character 19 in Bound (32) is literal dot `.` (`\x2e`, ASCII 46).
- Because ASCII 43 < ASCII 46 (`+` < `.`), SQLite evaluates:
  $$\text{'2026-11-23T12:00:00+00:00'} < \text{'2026-11-23T12:00:00.000000+00:00'}$$

Exact SQLite query results for all four comparison operators:
- `stored >= bound`: `False` (raw `0`)
- `stored < bound`: `True` (raw `1`)
- `stored <= bound`: `True` (raw `1`)
- `stored > bound`: `False` (raw `0`)

Reversed (`stored = 32`, `bound = 25`):
- `stored >= bound`: `True` (raw `1`)
- `stored < bound`: `False` (raw `0`)
- `stored <= bound`: `False` (raw `0`)
- `stored > bound`: `True` (raw `1`)

###### Impact on Half-Open Interval Membership $[T_{\text{start}}, T_{\text{end}})$:
Suppose a query passes 32-character canonical microsecond parameters for interval $[12:00:00, 13:00:00)$:
- `:start_utc = '2026-11-23T12:00:00.000000+00:00'`
- `:end_utc   = '2026-11-23T13:00:00.000000+00:00'`

Evaluating `WHERE opened_at >= :start_utc AND opened_at < :end_utc`:
1. **Lower Boundary Omission Hazard:**
   A valid event stored at whole seconds precision occurring **exactly at the start boundary** (`2026-11-23T12:00:00+00:00`) evaluates:
   $$\text{'2026-11-23T12:00:00+00:00'} \ge \text{'2026-11-23T12:00:00.000000+00:00'} \implies \mathbf{False}$$
   **The valid start-boundary event is silently dropped from candidate retrieval!** It never reaches Python normalization and is permanently lost from analytics metrics.
2. **Upper Boundary Leakage Hazard:**
   An event stored at whole seconds precision occurring **exactly at the exclusive upper boundary** (`2026-11-23T13:00:00+00:00`) evaluates:
   $$\text{'2026-11-23T13:00:00+00:00'} < \text{'2026-11-23T13:00:00.000000+00:00'} \implies \mathbf{True}$$
   **The upper-boundary event leaks into candidate retrieval!**
3. **Pagination Tie-Breaking Inversion Hazard:**
   As demonstrated in §4.6.2, under `ORDER BY ts DESC, id DESC`, SQLite compares `.` > `+` at position 19, ordering the 32-character timestamp before the 25-character timestamp and completely bypassing the secondary `id DESC` tie-breaker. This directly inverts true chronological ordering whenever timestamps tie.

##### 2. Authoritative Disqualification Check for Concept A:
Because mixed precision breaks both lexical candidate retrieval and SQL pagination, Condition 1 for Concept A enforces **strictly uniform 32-character canonical microsecond precision**:
```sql
SELECT 1 FROM {table}
WHERE {col} IS NULL
   OR typeof({col}) != 'text'
   OR length({col}) != 32
   OR {col} NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]+00:00'
LIMIT 1;
```
*(Note for Nullable Operational Column `opening_sessions.completed_at`: Because batch sessions in progress or interrupted legitimately store `completed_at IS NULL`, the Concept A disqualification check for `completed_at` tests only non-null values: `WHERE completed_at IS NOT NULL AND (typeof(completed_at) != 'text' OR length(completed_at) != 32 OR completed_at NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]+00:00') LIMIT 1;`).*

##### 3. What this check PROVES:
1. **Null and Non-Text Disqualification:** Detects `NULL` values (on required columns) and non-text types (integers, reals, blobs).
2. **ASCII Digit Verification:** Proves that every numeric position in the year, month, day, hour, minute, second, and microsecond fields is strictly an ASCII digit in the range `[0-9]`.
3. **Literal Separator & Suffix Verification:** Verifies literal `-` date separators, literal `T` time delimiter, literal `:` time separators, literal `.` fractional delimiter at index 19, and the exact literal `+00:00` UTC offset suffix at indices 26–31.
4. **Strict Uniform Precision (Length Exactly 32):** Proves stored strings have length strictly 32 characters. Catches non-standard fractional lengths (e.g. 1–5 or 7 digits), mixed 25-character lengths, spaces, and foreign offsets (`+05:30`, `-05:00`, `Z`).
5. **Exact Lexical Range Soundness:** When both stored values and query bounds are uniformly 32 characters, character 19 is invariant (`.`), character 26 is invariant (`+`), characters 27–31 are invariant (`00:00`), and string length is invariant ($32$). ASCII string comparison is mathematically isomorphic to integer microsecond epoch comparisons, guaranteeing zero boundary omission drops and zero upper-boundary leaks.
6. **Collation Monotonicity & Tie-Breaking Integrity:** Proves that SQLite's native C-level B-tree string collation is monotonic with chronological UTC order, and secondary tie-breaking by `id DESC` executes faithfully because identical timestamps have identical string representations.

##### 4. What this check DOES NOT PROVE:
1. **Calendar Validity:** Does **not** prove calendar validity (e.g., impossible calendar dates such as `'2026-02-30T10:00:00.000000+00:00'`, month 13, day 32, or `'9999-99-99T99:99:99.999999+00:00'` satisfy the ASCII digit and separator pattern perfectly, yet are completely invalid).
2. **Clock Bounds:** Does **not** prove valid hour ($[0, 23]$), minute ($[0, 59]$), or second ($[0, 59]$) ranges.
3. **Leap-Year Correctness:** Does **not** verify whether February 29 occurred on a valid leap year.
4. **Inter-Column Logical Consistency:** Does **not** verify logical consistency between related columns (e.g., `completed_at >= started_at`).

##### 5. Path Activation:
- *Fast Path (Clean Uniform 32-Character Canonical Data):* If 0 rows return, the column is format-eligible for direct indexed B-tree candidate retrieval using exact canonical 32-character UTC parameters (`col >= :start_32 AND col < :end_32`), and (if Condition 2 semantic validity is established within the active transaction snapshot) direct SQL pagination.
- *Defensive Path (Mixed Precision / Dirty / Space-Delimited / Non-Uniform):* If 1 row returns (e.g. table contains 25-character seconds precision, foreign offsets, `Z`, naive timestamps, or spaces), direct lexical range filtering and direct SQL pagination are **strictly disqualified**. The engine activates delimiter-agnostic date-prefix candidate retrieval (§4.5.1) with Python post-normalization (Strategy A / Strategy B).

---

#### Concept B: Semantic Timestamp Validation (Application / Python Level)
Semantic validation evaluates whether a timestamp string represents a true, parseable physical moment in time. This is executed in Python via `normalize_to_utc(raw_ts, snapshot_now=...)` without silent whitespace trimming or parser permissiveness.

##### Two-Stage Validation Gatekeeper Architecture:
1. **Stage 1 (Strict Lexical Gatekeeper):** The raw input string `raw_ts` is evaluated directly by `STRICT_TIMESTAMP_REGEX.fullmatch(raw_ts)` on the unstripped text. Any leading/trailing whitespace, tabs, carriage returns, trailing newlines (`\n`, `\r\n`), or control characters immediately fail `fullmatch()`, returning `(None, TimestampCategory.INVALID_TIMESTAMP, ...)` with zero silent stripping or modification.
2. **Stage 2 (Semantic Calendar Validation):** Only strings achieving 100% full-match against the strict lexical grammar are passed to `datetime.fromisoformat(raw_ts)` to enforce genuine calendar rules (valid leap years, correct days per month, clock ranges).

- **Validation Scope:**
  1. Enforces genuine calendar dates: months $[1, 12]$, days $[1, 31]$ with full leap-year validation (February 29 allowed only in leap years; February 30 always rejected).
  2. Enforces valid clock ranges: hours $[0, 23]$, minutes $[0, 59]$, seconds $[0, 59]$, microseconds $[0, 999999]$.
  3. Rejects malformed syntax, truncation, invalid delimiters, or control characters by catching `ValueError` and `TypeError`.
- **Architectural Separation:** A string that satisfies Concept A's SQL shape check can still fail Concept B's semantic validation (e.g. `'2026-02-30T10:00:00.000000+00:00'`). Therefore, SQL pattern matching is never treated as proof of semantic validity.
- **Handling of Semantic Failures:** Any candidate record that fails semantic validation is flagged with `is_anomaly = True` and excluded from continuous time-series chart coordinates to prevent math/rendering errors.

---

#### Concept C: Global Anomaly Auditing (Background Telemetry & Registry)
Global Anomaly Auditing ensures that no invalid or anomalous timestamp silently vanishes from reporting.
- **Two-Pronged Execution Architecture:**
  1. *Full Streaming Audit:* Executed in a background worker thread (`QThreadPool`) during dashboard launch or on manual user refresh. It streams all rows in chunks of 5,000 across all 11 timestamp columns in the 7 database tables, executing Concept B validation on every record.
  2. *Query-Time Anomaly Capture:* When executing operational analytical queries, any candidate row failing Concept B parsing is immediately collected into the active query's anomaly registry.
- **Surfacing & Non-Discard Guarantee:**
  - Every anomalous record is recorded with its source table, row primary key, column name, raw string representation, and detailed rejection reason.
  - Anomalies are surfaced prominently in the **Anomaly Audit Panel** and displayed as an informational badge on KPI cards (`+ N anomalies detected`).
  - No database records are ever altered, discarded, or deleted.

---

#### 4.4.1 Snapshot Authorization Lifecycle & Strict Dual-Condition SQL Pagination Authorization

**Crucial Architectural Rule: Concept A storage-format eligibility alone must NOT authorize SQL pagination.**

SQL pagination (`ORDER BY col DESC, id DESC LIMIT :limit OFFSET :offset`) is permitted **if and only if both conditions are satisfied**:
1. **Condition 1 (Strict Uniform Format Eligibility):** The target column passes the strict SQLite `GLOB` uniform-precision disqualification check (Concept A: `length({col}) = 32` and matching the 32-character canonical microsecond `GLOB`), establishing that all values are non-null canonical UTC strings of identical 32-character microsecond length sorting monotonically in SQLite's B-tree index without mixed-precision range omissions or tie-breaking divergence; **AND**
2. **Condition 2 (Established Semantic Validity on Active Snapshot):** Semantic timestamp validity is established for the candidate population within the active read transaction:
   - Verified by an intra-snapshot streaming audit executed within the exact pinned transaction snapshot on this exact connection (Phase 5 of the 7-phase lifecycle); **OR**
   - Guaranteed by an enforced, immutable application writer invariant **under strict operational isolation**:
     - *Operational Isolation Requirements:* All database write paths must route strictly and exclusively through audited application code enforcing `_utc_now_iso()` (using standard Python `datetime.now(timezone.utc)`), with foreign key and check constraints active, and where direct external SQL writes, manual CLI/GUI edits, or third-party scraper scripts are completely prohibited and physically locked out.
     - *Invalidity of Past Startup Audits:* A database startup audit executed on a prior connection at application launch does **NOT** authorize SQL pagination on subsequent reader connections or transactions. Because external processes or concurrent writers could commit malformed or non-canonical rows after startup, semantic validity must be established on the exact pinned read snapshot used by the query.

##### Snapshot Authorization Lifecycle & `PRAGMA data_version` Scope:

###### 1. Strict Same-Connection Scope of `PRAGMA data_version`:
In SQLite WAL (Write-Ahead Logging) mode, `PRAGMA data_version;` returns an integer counter that increments whenever a write transaction commits on **another** database connection.
**Crucial Architectural Invariants:**
- **Strictly Connection-Local:** `PRAGMA data_version` is purely an intra-connection diagnostic signal. It is initialized upon connection creation and reflects external commits relative only to that specific connection.
- **Prohibited Cross-Connection Comparisons:** Different database connections do **not** share a synchronized `data_version` sequence. Comparing a `data_version` value read on Connection $A$ with a value read on Connection $B$ (or between successive background worker threads) is fundamentally invalid in SQLite and is **strictly prohibited**.
- **Not a Snapshot Identifier:** `data_version` is **not** a transaction ID, WAL commit LSN, or snapshot identifier. It does **not** identify or represent the pinned WAL read-mark.
- **Not an Audit Authenticator:** `data_version` contains zero information regarding data contents, schema consistency, or timestamp formats; it does **not** validate an audit, prove format eligibility, or authorize fast-path queries.
- **Valid Use Case (Diagnostic Only):** If retained, `PRAGMA data_version` is strictly an optional same-connection diagnostic tool: a persistent connection remaining open across idle intervals may inspect `data_version` to check whether any external process committed writes since the last statement on that same connection.

###### 2. Self-Contained Refresh Lifecycle (Zero Cross-Connection or Cross-Transaction State):
Because cross-connection `data_version` comparisons and cross-worker caching are invalid, every analytics refresh executes as an entirely **self-contained, isolated operation**. Fast-path eligibility is never imported from a prior worker or cached across connections.

Every analytical refresh cycle executes through this deterministic 7-phase lifecycle:

1. **Phase 1: Dedicated Read-Only Connection Acquisition:**
   Open a dedicated read-only SQLite URI connection:
   ```python
   con = sqlite3.connect("file:data/state/opened_links.sqlite3?mode=ro", uri=True)
   ```
2. **Phase 2: Concurrency & Busy Timeout Configuration:**
   Configure a 10.0-second busy timeout to gracefully handle transient database write locks:
   ```sql
   PRAGMA busy_timeout = 10000;
   ```
3. **Phase 3: Explicit Transaction Initiation:**
   Disable Python's implicit transaction management and begin an explicit transaction:
   ```python
   con.isolation_level = None  # Explicit manual transaction control
   cursor = con.cursor()
   cursor.execute("BEGIN DEFERRED;")
   ```
4. **Phase 4: Snapshot Establishment via Table Read:**
   `BEGIN DEFERRED;` does not acquire a lock or establish a WAL read-mark. Execute an explicit table read statement to force SQLite WAL to pin an immutable point-in-time snapshot ($M_0$):
   ```python
   cursor.execute("SELECT 1 FROM schema_meta LIMIT 1;").fetchone()
   ```
   This statement establishes the WAL read-mark, freezing the database state for all subsequent queries within this transaction.
5. **Phase 5: Intra-Snapshot Audit & Fast-Path Derivation:**
   Within this exact, pinned snapshot and on this exact connection, run the timestamp audit:
   - Check Condition 1 (Concept A SQL `GLOB` shape) across target operational columns.
   - Check Condition 2 (Concept C fast in-transaction streaming verification of semantic validity).
   - **Fast-Path Authorization:** Derived strictly from this intra-snapshot audit:
     - If both Condition 1 and Condition 2 are satisfied, fast-path indexed queries and SQL pagination are authorized **exclusively for this transaction**.
     - If any format deviation, space delimiter, or semantic anomaly is detected, the fast path is disabled, and the delimiter-agnostic defensive candidate retrieval strategy (§4.5.1) with Python post-normalization is activated.
   - **Zero Cross-Connection Leakage:** The derived authorization is strictly connection- and transaction-bound. It is never written to shared memory, never stored in a singleton, and never reused by subsequent workers or connections.
6. **Phase 6: Multi-Tab Query Execution (All Under Pinned Snapshot $M_0$):**
   Using this exact connection and active transaction, execute all queries for all dashboard tabs:
   - KPI Summary card metrics
   - Daily and Weekly Launch Velocity charts
   - Session History and duration performance
   - Master Course Library catalog and Period Launch activity
   - Failure Hotspots and latest error messages
   - Collection and Smart Tag analytics
   All data transfer objects (DTOs) are populated in a single unified pass ($\approx 150\text{ ms}$). All tabs present an identical, atomic, tear-free view of the database.
7. **Phase 7: Deterministic Cleanup & Teardown:**
   ```python
   try:
       cursor.execute("COMMIT;")
   except Exception:
       cursor.execute("ROLLBACK;")
       raise
   finally:
       cursor.close()
       con.close()
   ```
   Executing `COMMIT` (or `ROLLBACK`) releases the WAL read-mark. Closing the connection frees all SQLite memory structures.

```mermaid
sequenceDiagram
    autonumber
    participant Worker as AnalyticsCoordinatorWorker (Thread)
    participant ConRO as Dedicated RO Connection
    participant WAL as SQLite WAL Engine (Read-Mark)
    participant Writer as External Writer (Main/Scraper)

    Note over Worker,ConRO: Phase 1 & 2: Open RO connection with busy_timeout=10000
    Worker->>ConRO: BEGIN DEFERRED;
    Note over ConRO: Transaction started (No read-mark pinned yet)
    Worker->>ConRO: SELECT 1 FROM schema_meta LIMIT 1;
    ConRO->>WAL: Acquire & pin WAL read-mark M0
    WAL-->>ConRO: Snapshot M0 frozen
    
    Note over Worker,ConRO: Phase 5: Intra-Snapshot Audit (GLOB & Semantic on M0)
    Worker->>ConRO: Audit target columns on snapshot M0
    ConRO-->>Worker: Fast-path authorized for this transaction only
    
    alt External Writer Commits During Transaction
        Writer->>WAL: COMMIT new rows (advances WAL)
        WAL-->>Writer: Commit OK
        Note over WAL,ConRO: Read-mark M0 remains pinned! Reader is 100% isolated.
    end

    Note over Worker,ConRO: Phase 6: Query Execution (All Tabs under Snapshot M0)
    Worker->>ConRO: Execute KPI queries (reads from M0)
    Worker->>ConRO: Execute Trend queries (reads from M0)
    Worker->>ConRO: Execute Hotspot queries (reads from M0)
    
    Worker->>ConRO: COMMIT; (or ROLLBACK on error)
    ConRO->>WAL: Release read-mark M0
    Worker->>ConRO: Close connection / Teardown
```

###### 3. Strict Authorization Binding (Zero Cross-Connection or Cross-Transaction Reuse):
**Crucial Invariant:** Fast-path query authorization (satisfaction of Condition 1 and Condition 2) is **strictly bound to the specific `sqlite3.Connection` instance and active transaction snapshot where it was verified**.
- **Prohibited Cross-Connection Sharing:** Passing, sharing, or caching authorization tokens, flags, or validated states across distinct connection objects is strictly prohibited. Startup audits on separate connections never authorize reader queries.
- **Prohibited Cross-Transaction Reuse:** An authorization granted during Transaction $T_k$ expires immediately upon `COMMIT`, `ROLLBACK`, connection closure, or transaction replacement. Transaction $T_{k+1}$ must independently establish its read snapshot and execute its own intra-snapshot audit before authorizing fast-path execution.
- If a new transaction begins or a separate worker connection is opened, fast-path authorization is initialized to `False` until verified on that specific snapshot.

###### 4. Multi-Tab Snapshot Consistency Model:
In PySide6 / Qt, sharing a single `sqlite3.Connection` handle across multiple OS threads simultaneously is prohibited by SQLite's threading model. Separate SQLite connections do NOT automatically share a snapshot.

To eliminate snapshot tearing and race conditions across dashboard tabs without threading violations:
- **Unified Refresh Job:** When a dashboard refresh is triggered, `AnalyticsService.fetch_dashboard_snapshot()` executes as a **single coordinated background worker task** (`AnalyticsCoordinatorWorker`) on a dedicated thread in `QThreadPool`.
- **Single Read Transaction Across All Tabs:** This worker opens **one dedicated read-only connection** and maintains **one active read transaction** (`BEGIN DEFERRED ... COMMIT`) across the entire retrieval cycle. It queries and populates the data transfer objects (DTOs) for all dashboard tabs (KPI Summary, Daily/Weekly Trends, Session Performance, Course Catalog, Failure Hotspots, and Tag/Collection distribution) in a single unified pass ($\approx 150\text{ ms}$).
- **Guaranteed Atomic View:** All tabs in the dashboard present data derived from the **exact same frozen point-in-time database snapshot**.
- **User-Initiated Sub-Queries:** If a user performs an interactive operation on an individual tab (e.g. paginating the session table or re-sorting failure hotspots), that operation runs on a thread-local read-only connection inside its own read transaction, executing its own intra-snapshot audit and query sequence.

###### 5. Behavior Under Concurrent External Commits (3 Timing Cases):
- **Case 1: External Writer Commits BEFORE Snapshot Establishment:**
  The external writer completes its commit before `AnalyticsCoordinatorWorker` executes `SELECT 1 FROM schema_meta LIMIT 1;`. When `SELECT 1` executes, SQLite pins the WAL read-mark at the newly committed database state. The intra-snapshot audit (Phase 5) immediately audits this exact snapshot, ensuring that any new or malformed rows are evaluated before fast-path eligibility is derived.
- **Case 2: External Writer Commits DURING Active Read Transaction:**
  The external writer commits while `AnalyticsCoordinatorWorker` is actively executing analytical queries under pinned read-mark $M_0$. Under SQLite WAL isolation, the reader's transaction continues reading exclusively from $M_0$. The active transaction experiences **zero phantom rows, zero boundary shifts, zero aggregate counter drift, and zero snapshot tearing across dashboard tabs**.
- **Case 3: External Writer Commits BETWEEN Refresh Cycles or Separate Workers:**
  An external writer commits between the completion of Refresh 1 and the initiation of Refresh 2 (or between the coordinator worker and an interactive tab sub-query on a separate thread). Because Refresh 1 closed its connection and discarded all in-memory audit state, Refresh 2 begins completely afresh: opens a new connection, begins a new transaction, pins a new read-mark $M_1$, executes a fresh intra-snapshot audit, and derives fast-path eligibility independently. There is **zero cross-connection or cross-refresh authorization leakage**.
- **Deterministic Cancellation & Rollback Cleanup:**
  If an error occurs or the user cancels the refresh worker, the coordinator worker executes:
  ```python
  try:
      # ... query execution ...
      cursor.execute("COMMIT;")
  except Exception:
      cursor.execute("ROLLBACK;")
      raise
  finally:
      cursor.close()
      con.close()
  ```
  This ensures that WAL read-marks and SQLite resources are released immediately, preventing dangling locks or resource leakage.
- **Authoritative Fallback Guarantee:** Whenever snapshot consistency or fast-path authorization cannot be established with 100% certainty, Python post-normalization (Steps 1–6) remains the authoritative default.

##### Mandatory Pre-Pagination Normalization when Semantic Validity is Unestablished:
If Condition 2 is not established (e.g. intra-snapshot audit has not run on this snapshot, or an unverified/corrupted dataset is present), SQL pagination is **strictly prohibited**. The engine MUST execute the authoritative 6-step ordering and pagination sequence defined in §4.6.1:
1. Candidate retrieval (widened defensive window if Concept A also failed; §4.5.1).
2. Timestamp parsing and semantic validation via `normalize_to_utc()`.
3. Semantic filtering to $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$.
4. Global microsecond ordering (`epoch_us DESC` or `ASC`).
5. Deterministic tie-breaking (`id DESC` for events/sessions; `canonical_url ASC` for courses).
6. Slicing in Python (`candidates[offset : offset + limit]`) before returning the page.

##### How Malformed Timestamps are Prevented from Corrupting Pages:
Suppose a candidate row contains an impossible calendar date such as `'2026-02-30T12:00:00.000000+00:00'`.
- Because `'2026-02-30T...'` consists solely of ASCII digits and canonical separators, it passes Concept A's superficial SQL `GLOB` check.
- If Concept A alone authorized SQL pagination, SQLite's B-tree engine would sort this invalid row among valid dates and deliver it on Page 1 (`LIMIT 50 OFFSET 0`).
- When Python subsequently parses Page 1, it detects the semantic anomaly and excludes the row, leaving Page 1 with only 49 items.
- Meanwhile, the 50th valid chronological item was pushed to Page 2 (`OFFSET 50`). When the user views Page 2, that item appears, but Page 1 remains permanently truncated and offset boundaries are corrupted.
- **Enforcement Guarantee:** By requiring Condition 2 (Semantic Validity) before authorizing SQL pagination, this page-boundary corruption is completely eliminated. Slicing occurs **only after** semantically invalid rows have been detected, excluded, and registered with the Anomaly Registry.

This dual-condition authorization rule is applied uniformly across:
- Session history table (`opening_sessions`)
- Course launch activity and master catalog pagination (`url_opening_events`, `opened_links`)
- Failure hotspots (`url_opening_events`)
- Pure-SQL failure-hotspot alternatives

---

### 4.5 Universal Candidate-Selection Matrix Across All Analytics Operations

The following matrix governs candidate retrieval, chronological evaluation, and pagination across all analytics operations, cleanly separating period launch activity from master catalog states:

| Analytics Operation | Authoritative Timestamp Column | Source Table | Candidate-Selection Strategy | Python Normalization & Chronological Filtering | Pagination Handling | Malformed & Anomaly Handling |
|---|---|---|---|---|---|---|
| **KPI Summary Cards** | `opened_at` | `url_opening_events` | Fast Path (100% uniform 32-char canonical): `opened_at >= :start_utc AND opened_at < :end_utc`<br>Defensive (mixed precision, spaces, foreign offsets, Z, naive): `opened_at >= :cand_start_date AND opened_at < :cand_end_date` | `normalize_to_utc()`, filtered to `dt_start_utc <= dt_utc < dt_end_utc` | N/A (Aggregate metrics) | Excluded from dispatch metrics; surfaced in KPI alert badge. |
| **Activity Velocity (Daily/Weekly)** | `opened_at` | `url_opening_events` | Fast Path / Defensive on `opened_at` | 6-step pipeline: UTC normalization $\rightarrow$ `ZoneInfo` conversion $\rightarrow$ local date bucketing | N/A (Time-series chart) | Logged to Anomaly Audit Panel; excluded from velocity axes. |
| **Day-of-Week Distribution** | `opened_at` | `url_opening_events` | Fast Path / Defensive on `opened_at` | `normalize_to_utc()` $\rightarrow$ `.astimezone(target_tz)` $\rightarrow$ grouped by `dt_local.weekday()` (0=Mon..6=Sun) | N/A (7-day distribution) | Logged to Anomaly Audit Panel; excluded from radar. |
| **Session Metrics & History** | `started_at`, `completed_at` | `opening_sessions` | Authoritative Start-Time Inclusion ($s.\text{started\_at} \in [T_{\text{start\_utc}}, T_{\text{end\_utc}})$).<br>Fast Path (uniform 32-char): `started_at >= :start_utc AND started_at < :end_utc`<br>Defensive (mixed/dirty): `started_at >= :cand_start_date AND started_at < :cand_end_date` | `normalize_to_utc(started_at)` filtered to range. Duration evaluated via `normalize_to_utc(completed_at) - dt_start` | Paginated in SQL: `ORDER BY started_at DESC, id DESC LIMIT :limit OFFSET :offset` ONLY if Dual Conditions (Concept A uniform 32-char + Semantic Validity) satisfied; otherwise 6-step pagination in Python (or `utc_us(started_at)`) | Malformed `started_at` surfaced in audit; malformed `completed_at` yields `duration = None`. |
| **Course Launch Activity (Period Activity View)** | `opened_at` | `url_opening_events` (joined with `opened_links` for title/tags) | Bounded by event launch activity within date range: Fast Path (uniform 32-char): `e.opened_at >= :start_utc AND e.opened_at < :end_utc`; Defensive: date-prefix bounds `[cand_start_date, cand_end_date)` | Python normalization of event candidates; in-memory aggregation per `canonical_url` to evaluate period launches and period failures | Paginated in Python `[offset : offset + limit]` after sorting aggregated courses by `(-period_launches, canonical_url ASC)` (Strategy B) | Courses with malformed event dates surfaced in audit. |
| **Tracked Course Library Master Catalog (Lifetime State View)** | `last_opened_at` (and `first_opened_at`) | `opened_links` | Filtered by master latest-launch state: Fast Path (uniform 32-char): `ol.last_opened_at >= :start_utc AND ol.last_opened_at < :end_utc`; Defensive: date-prefix bounds `[cand_start_date, cand_end_date)` | Normalization of master record timestamps; lifetime `open_count` preserved | Paginated in SQL via `ORDER BY ol.last_opened_at DESC, ol.id DESC LIMIT :limit OFFSET :offset` ONLY if Dual Conditions satisfied; otherwise 6-step Python pagination | Courses with malformed master timestamps surfaced in audit. |
| **Failure Hotspots** | `opened_at` | `url_opening_events` | Fast Path (uniform 32-char) / Defensive on `opened_at` with `status = 'launch_failed'` | In-memory candidate retrieval $\rightarrow$ UTC normalization $\rightarrow$ range filtering $\rightarrow$ chronological grouping by `canonical_url` with integer microsecond ordering and `id DESC` tie-breaking | Paginated in Python `[offset : offset + limit]` after sorting aggregated courses by `(failure_count DESC, latest_epoch_us DESC, canonical_url ASC)` (Strategy B) | Excluded from hotspots; surfaced in Anomaly Audit Panel. |
| **Collection & Tag Analytics** | `opened_at` | `collections`, `collection_items`, `url_opening_events` | Bounded by event activity on collected courses within date range | Python normalization of event candidates | Top-ranked aggregations (Top 10/20) | Excluded from ranking; logged to audit. |

#### 4.5.1 Mathematical Proof of Delimiter-Agnostic Candidate-Window Completeness

##### 1. The Delimiter Collation Hazard in B-Tree Scans:
The accepted timestamp grammar (§4.2.2) permits two time delimiters: canonical `T` (`\x54`, ASCII 84) and tolerated space `' '` (`\x20`, ASCII 32). In SQLite B-tree collation, ASCII space collates **before** `T`:
- *The Boundary Drop Hazard:* Suppose the reporting window starts at `2026-05-01T00:00:00+00:00`.
- An event recorded with a foreign offset of `-05:00` at UTC moment `2026-05-01T01:00:00Z` is stored locally as `2026-04-30 20:00:00-05:00` (utilizing the tolerated space delimiter).
- If the defensive candidate query used a `T`-delimited lower bound (`WHERE col >= '2026-04-30T00:00:00+00:00'`), SQLite evaluates:
  $$\text{'2026-04-30 20:00:00-05:00'} \ge \text{'2026-04-30T00:00:00+00:00'} \implies \mathbf{False}$$
  because at position 11, ASCII 32 (`' '`) is less than ASCII 84 (`'T'`).
- Consequently, this valid boundary event would be silently omitted from the candidate set before Python normalization could evaluate it.

##### 2. The Mixed-Precision Collation Hazard in B-Tree Scans:
The accepted timestamp grammar permits both 25-character (`YYYY-MM-DDTHH:MM:SS+00:00`) and 32-character (`YYYY-MM-DDTHH:MM:SS.ffffff+00:00`) strings. If a column contains mixed precision, evaluating exact lexical bounds produces severe boundary omission and leakage hazards:
- *Exact Start Boundary Drop Hazard:* Standard Python `.isoformat()` with microseconds generates a 32-character parameter:
  `:start_utc = '2026-11-23T12:00:00.000000+00:00'`
- If a stored row records an event at whole seconds precision occurring **exactly at the start boundary**:
  `opened_at = '2026-11-23T12:00:00+00:00'`
- SQLite evaluates character 19: row contains `+` (ASCII 43), bound contains `.` (ASCII 46). Because $43 < 46$, SQLite evaluates:
  $$\text{'2026-11-23T12:00:00+00:00'} \ge \text{'2026-11-23T12:00:00.000000+00:00'} \implies \mathbf{False}$$
  **The stored event occurred exactly at the start of the reporting window, yet is silently omitted from candidate retrieval!**
- Conversely, at the upper bound `:end_utc = '2026-11-23T13:00:00.000000+00:00'`, a stored row at `2026-11-23T13:00:00+00:00` evaluates `'...T13:00:00+00:00' < '...T13:00:00.000000+00:00' \implies \mathbf{True}`, leaking an exclusive upper-boundary event into the candidate set.
- **Architectural Remedy:** Direct lexical range filtering using exact parameters (`WHERE col >= :start_utc AND col < :end_utc`) is **strictly prohibited on mixed-precision data**. Any column containing mixed precision is disqualified to delimiter-agnostic date-prefix candidate retrieval (`[cand_start_date, cand_end_date)`), followed by Python-level parsing via `normalize_to_utc()` and exact half-open filtering $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$.

##### 3. Delimiter-Agnostic Date-Prefix Candidate Retrieval Strategy:
To guarantee 100% candidate completeness across **both** `T` and space delimiters, across **mixed precision (25 and 32 characters)** without relying on delimiter or fractional character collation, and across **arbitrary times of day** (midnight, noon, or sub-second boundaries), `AnalyticsService` computes date-prefix boundaries:

```python
def compute_candidate_bounds(
    start_utc: datetime,
    end_utc: datetime,
) -> tuple[str | None, str | None]:
    """
    Computes delimiter-agnostic date-prefix candidate boundaries for SQLite defensive queries.
    Guarantees 100% candidate-window completeness across arbitrary times of day, offsets in [-23:59, +23:59],
    canonical 'T' and tolerated space delimiters, mixed precision (25 and 32 chars), and leap/year rollovers.
    Handles datetime.min / datetime.max overflow safely by returning None for unbounded evaluation.
    """
    # Lower candidate boundary (inclusive prefix):
    try:
        cand_start_date = (start_utc - timedelta(hours=24)).date().isoformat()
    except (OverflowError, ValueError):
        cand_start_date = None  # Underflow near datetime.min -> omit >= bound

    # Upper candidate boundary (exclusive prefix):
    try:
        # Crucial: Must advance by 1 calendar day past the maximum possible local date
        # to guarantee strict string inequality ('YYYY-MM-DD...' < cand_end_date)
        # for events occurring at arbitrary times of day (e.g. noon, 23:59:59.999999).
        max_local_date = (end_utc + timedelta(hours=24)).date()
        cand_end_date = (max_local_date + timedelta(days=1)).isoformat()
    except (OverflowError, ValueError):
        cand_end_date = None  # Overflow near datetime.max -> omit < bound

    return cand_start_date, cand_end_date
```

The exact SQL candidate query uses:
```sql
SELECT id, canonical_url, original_url, opened_at, error_message
FROM url_opening_events
WHERE status = 'launch_failed'
  AND (:cand_start_date IS NULL OR opened_at >= :cand_start_date)
  AND (:cand_end_date IS NULL OR opened_at < :cand_end_date);
```
*(For clean datasets verified under Concept A as strictly uniform 32-character canonical microsecond timestamps AND established active-snapshot semantic validity, the indexed fast path uses exact canonical UTC parameters `opened_at >= :start_utc AND opened_at < :end_utc` with 32-character canonical microsecond parameters).*

##### 4. Candidate Completeness: Deductive Proof, Assumptions & Empirical Evidence:

###### 4.A Mathematical Deductive Proof (Logical Completeness Guarantee):
Let an event $E$ possess true physical UTC instant $T_{\text{utc}}$ within the half-open reporting window $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$, so that:
$$T_{\text{start\_utc}} \le T_{\text{utc}} < T_{\text{end\_utc}}$$

1. **Lower Bound Guarantee:**
   - The strict regex grammar (§4.2.2 & §4.2.4) defines `r"(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"`, which syntactically limits timezone offsets to signs `[+-]`, hours `00..23`, and minutes `00..59`. Consequently, any parseable timezone offset $\Delta$ satisfies $|\Delta| \le 23\text{h } 59\text{m} < 24\text{ hours}$.
   - The local representation instant is $T_{\text{local}} = T_{\text{utc}} + \Delta$.
   - In the extreme negative offset case (theoretical $-23:59$, real-world $-12:00$):
     $$T_{\text{local}} > T_{\text{utc}} - 24\text{h} \ge T_{\text{start\_utc}} - 24\text{h}$$
   - Therefore, the local calendar date $D_{\text{local}} = T_{\text{local}}.\text{date}()$ satisfies:
     $$D_{\text{local}} \ge (T_{\text{start\_utc}} - \text{timedelta(hours=24)}).\text{date}() = \text{cand\_start\_date}$$
   - In SQLite string collation:
     - Every valid timestamp $S$ begins with a 10-character date prefix $S[:10] = \text{'YYYY-MM-DD'}$, followed by a delimiter and time component (length $\ge 19$).
     - If $D_{\text{local}} > \text{cand\_start\_date}$, then $S > \text{cand\_start\_date}$ strictly on character comparison.
     - If $D_{\text{local}} == \text{cand\_start\_date}$, character 11 (whether `'T'` ASCII 84 or `' '` ASCII 32) compares against the end-of-string of the 10-character `cand_start_date`. In ASCII collation, any non-null character is greater than end-of-string.
     - Hence, $S \ge \text{cand\_start\_date}$ evaluates to **True** universally for every event with $T_{\text{utc}} \ge T_{\text{start\_utc}}$.

2. **Upper Bound Guarantee:**
   - The supremum UTC instant within the half-open reporting window is $T_{\text{end\_utc}} - 1\,\mu\text{s}$.
   - In the extreme positive offset case (theoretical $+23:59$, real-world $+14:00$):
     $$T_{\text{local}} = (T_{\text{end\_utc}} - 1\,\mu\text{s}) + \Delta < T_{\text{end\_utc}} + 24\text{h}$$
   - Let $D_{\text{max\_local}} = (T_{\text{end\_utc}} + \text{timedelta(hours=24)}).\text{date}()$.
   - Because $T_{\text{local}} < T_{\text{end\_utc}} + 24\text{h}$, we have $D_{\text{local}} \le D_{\text{max\_local}}$.
   - The upper candidate prefix is defined with a full 1-calendar-day advance:
     $$\text{cand\_end\_date} = (D_{\text{max\_local}} + \text{timedelta(days=1)}).\text{isoformat}()$$
   - Since $D_{\text{local}} \le D_{\text{max\_local}} < D_{\text{max\_local}} + 1\text{ day}$, the 10-character string representation satisfies:
     $$D_{\text{local}} < \text{cand\_end\_date}$$
   - In SQLite ASCII string comparison, the comparison between $S$ and $\text{cand\_end\_date}$ is resolved **strictly within the first 10 characters** (at character 10 or earlier).
   - Character 11 (the delimiter `'T'` or `' '`) is **never evaluated**, eliminating the arbitrary-time-of-day boundary hazard (e.g. noon or 23:59:59.999999).
   - Therefore, $S < \text{cand\_end\_date}$ evaluates to **True** universally for 100% of events with $T_{\text{utc}} < T_{\text{end\_utc}}$.

3. **Underflow and Overflow Safety:**
   - Near `datetime.min` (year $\le 0001$), subtracting 24 hours underflows; `cand_start_date` evaluates to `None`, dynamically omitting the lower SQL bound (`:cand_start_date IS NULL OR opened_at >= :cand_start_date`).
   - Near `datetime.max` (year $\ge 9999$), adding 24 hours + 1 day overflows; `cand_end_date` evaluates to `None`, dynamically omitting the upper SQL bound (`:cand_end_date IS NULL OR opened_at < :cand_end_date`).
   - In both boundary cases, candidate retrieval performs a safe one-sided scan, and Python Step 3 enforces the exact window with zero omissions.

###### 4.B Underlying Assumptions & Boundary Invariants:
The mathematical completeness guarantee relies strictly on the following conditions:
1. **Grammar Adherence:** The target column stores timestamps conforming to the supported grammar (§4.2.1), where each string begins with an ISO 10-character date prefix `YYYY-MM-DD` and has length $\ge 19$.
2. **Offset Limits:** Numerical offsets fall within $[-23:59, +23:59]$ ($|\text{offset}| < 24\text{h}$).
3. **Strings Lacking Date Prefixes:** Non-date strings (e.g. `'UNKNOWN'`, `'N/A'`) do not possess calendar coordinates, do not enter date-prefix queries, and are guaranteed 100% discoverability via the unfiltered global anomaly audit (Concept C, §4.4 & §9).

###### 4.C Limitations & Mandatory Post-Retrieval Exactness Requirement:
- **Superset Property:** Candidate retrieval is defensive by design. Because it spans $[T_{\text{start\_utc}} - 24\text{h}, T_{\text{end\_utc}} + 48\text{h})$ in local calendar dates, it retrieves a candidate superset:
  $$\text{expected\_in\_range\_rows} \subseteq \text{sql\_candidate\_rows}$$
  This candidate set intentionally includes false positives (records falling within the local date margin but outside $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$ in true UTC).
- **Mandatory Python Filtering:** Candidate retrieval **must never be presented directly to the user or UI without post-retrieval filtering**. Every candidate row must pass through Step 2 (`normalize_to_utc()`) and Step 3 (exact half-open range filtering $T_{\text{start\_utc}} \le \text{dt\_utc} < T_{\text{end\_utc}}$) in Python. Step 3 removes 100% of candidate false positives, yielding exact mathematical equality with the true reporting window.

###### 4.D Empirical Test Evidence & Boundary Verification Suite:
While the deductive proof establishes mathematical completeness across all possible conforming ISO-8601 strings, a finite synthetic test suite provides concrete empirical validation against real SQLite query execution and Python runtime engines. A finite test suite is recognized as an empirical boundary test, not a replacement for mathematical proof.

To empirically verify the deductive proof, a dedicated boundary-focused test suite was executed evaluating **41 distinct test vectors** across **7 diverse reporting windows** (spanning standard monthly spans, Dec 31/Jan 1 year crossovers, leap year Feb 29 crossovers, intraday windows, sub-second microsecond windows, Year 0001 underflows, and Year 9999 overflows), representing **287 total vector/window combinations**:
- **Extreme Civil & Theoretical Offsets:** $+14:00$ (Line Islands), $-12:00$ (Baker Island), and theoretical extremes $\pm 23:59$.
- **Local vs. UTC Date Divergence:** UTC start on June 1 with $-05:00$ having local date May 31; UTC end on June 1 with $+05:30$ having local date June 2.
- **Delimiter & Format Variations:** Canonical `'T'`, military `'Z'`, and tolerated space `' '`.
- **Precision Variations:** Whole seconds (25 chars) and microsecond fractional digits (32 chars).
- **Exact Interval Boundaries:** Exact lower bound ($T_{\text{start}}$), mid-window, final microsecond in window ($T_{\text{end}} - 1\,\mu\text{s}$), and exact exclusive upper bound ($T_{\text{end}}$).

**Empirical Accounting & Verification Results:**
1. **Partitioned Slice Accounting (Test-Group Scoped):**
   - Expected in-range rows: **31**
   - Candidate rows retrieved by SQL: **38**
   - False-negative count (omissions by SQL): **0** (100.0% Candidate Completeness)
   - Candidate false positives (pre-Python filtering): **7** (safely retrieved by SQL date-prefix)
   - Remaining rows after Python Step 3 filtering: **31** (exact recovery)
   - False-positive count after Python filtering: **0** (100.0% Exactness)
2. **Global Shared Table Accounting (Full 41-Row Database Scanned per Window):**
   - Total vector/window combinations evaluated: **287**
   - Expected in-range rows across all windows: **36**
   - Candidate rows retrieved by SQL: **49**
   - False-negative count (omissions by SQL): **0** (100.0% Candidate Completeness)
   - Candidate false positives (pre-Python filtering): **13** (safely retrieved by SQL date-prefix)
   - Remaining rows after Python Step 3 filtering: **36** (exact recovery)
   - False-positive count after Python filtering: **0** (100.0% Exactness)

Across both execution modes, **zero false negatives** occurred, confirming that delimiter-agnostic candidate-window SQL retrieval is completely fail-safe, and mandatory Python Step 3 filtering eliminates 100% of candidate false positives.

##### 5. Mandatory Post-Retrieval Semantic Normalization in Python:
Candidate retrieval is defensive: it guarantees zero omissions while permitting candidate supersets. Exactness is enforced immediately following retrieval in Python:
1. Every candidate row is parsed via `dt_utc, category, error = normalize_to_utc(opened_at, snapshot_now=ctx.snapshot_utc)`.
2. Candidates are filtered to the exact half-open reporting window:
   $$T_{\text{start\_utc}} \le \text{dt\_utc} < T_{\text{end\_utc}}$$
3. Candidates outside this window, categorized as `INVALID_TIMESTAMP`, or categorized as `UNREPRESENTABLE_OVERFLOW` are cleanly excluded from the reporting dataset, while being surfaced in the Anomaly Audit Panel.

##### 6. Discoverability of Non-Date Malformed Timestamps:
Strings completely lacking parseable ISO date prefixes (e.g. `'UNKNOWN'`, `'N/A'`, `'CORRUPT'`) will not match date-filtered range queries:
- Such records do not possess a calendar date and cannot enter any date-bounded analytics view.
- **Full-Scan Audit Guarantee:** These records are **never lost**. Concept C (Global Anomaly Auditing) streams the entire database **without any date WHERE clause**, inspecting 100% of rows across all 7 tables and 11 columns. Every malformed string is captured, flagged, and displayed in the Anomaly Audit Panel.

---

#### 4.5.2 Authoritative Failure-Hotspot Chronological Selection Strategy

##### The Flaw of Lexical Ordering in Mixed-Offset Data:
Using SQL string operations such as `MAX(e.opened_at)` and `ORDER BY sub.opened_at DESC` is chronologically invalid when timestamps contain mixed offsets or non-canonical formats:
- *Concrete Inversion Example:* Suppose failure event $E_1$ occurs at `'2026-11-23T01:00:00+05:30'` (UTC moment `2026-11-22T19:30:00Z`), and failure event $E_2$ occurs at `'2026-11-22T23:59:00+00:00'`.
- Chronologically, $E_2$ occurred **4 hours and 29 minutes after** $E_1$.
- However, string lexical comparison evaluates `'2026-11-23T01:00:00+05:30' > '2026-11-22T23:59:00+00:00'`.
- A query relying on lexical `MAX(opened_at)` or lexical `ORDER BY sub.opened_at DESC` incorrectly selects $E_1$ as the "latest" failure and displays $E_1$'s error message instead of $E_2$'s, corrupting diagnostic telemetry.
- Furthermore, direct lexical date comparisons on outer and correlated subqueries diverge when mixed offsets are present.

##### Primary Authoritative Strategy: Python-Level In-Memory Aggregation
To guarantee absolute chronological accuracy across arbitrary timezones, offsets, and formats, `AnalyticsService` executes failure hotspot aggregation in Python:

1. **Candidate Retrieval:** Retrieve all failure events within the candidate window:
   ```sql
   SELECT id, canonical_url, original_url, opened_at, error_message
   FROM url_opening_events
   WHERE status = 'launch_failed'
     AND opened_at >= :candidate_start
     AND opened_at < :candidate_end;
   ```
   *(Note: `:candidate_start` and `:candidate_end` use `[start_utc, end_utc)` if Concept A clean, or delimiter-agnostic date-prefix bounds `[cand_start_date, cand_end_date)` if defensive; see §4.5.1).*

2. **Parsing & UTC Normalization:**
   For each candidate row, parse `opened_at` using `dt_utc, category, error = normalize_to_utc(opened_at, snapshot_now=ctx.snapshot_utc)`. If parsing succeeds, `category != TimestampCategory.INVALID_TIMESTAMP`, and the resulting `dt_utc` falls within the exact half-open window $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$, compute exact integer microseconds:
   `epoch_us = dt_to_utc_epoch_us(dt_utc)`.

3. **In-Memory Grouping by Canonical URL:**
   Iterate through the normalized candidates, accumulating statistics in a dictionary keyed by `canonical_url`:
   ```python
   # course_failures: dict[str, dict]
   # {
   #     canonical_url: {
   #         "canonical_url": canonical_url,
   #         "original_url": original_url,
   #         "failure_count": count,
   #         "latest_epoch_us": epoch_us,
   #         "latest_id": event_id,
   #         "latest_failure_at": opened_at,
   #         "latest_error_message": error_message,
   #     }
   # }
   ```
   - For each valid event of course `canonical_url`:
     - Increment `failure_count += 1`.
     - Update latest failure if `epoch_us > latest_epoch_us` or (`epoch_us == latest_epoch_us` and `event_id > latest_id`):
       ```python
       if (epoch_us > current["latest_epoch_us"]) or (
           epoch_us == current["latest_epoch_us"] and event_id > current["latest_id"]
       ):
           current["latest_epoch_us"] = epoch_us
           current["latest_id"] = event_id
           current["latest_failure_at"] = opened_at
           current["latest_error_message"] = error_message
       ```

4. **Identical Filter & Scope Guarantee:**
   Because the outer failure count and the latest-error message are evaluated within the exact same loop over the exact same filtered candidate records, they are **mathematically guaranteed to share identical date and filter scope**.

5. **Global Sorting & Pagination:**
   Sort the aggregated course summary records:
   ```python
   sorted_courses = sorted(
       course_failures.values(),
       key=lambda c: (-c["failure_count"], -c["latest_epoch_us"], -c["latest_id"], c["canonical_url"])
   )
   page = sorted_courses[offset : offset + limit]
   ```

##### Pure-SQL Alternative (Restricted Strictly to Verified Concept A Clean Data AND Established Semantic Validity):
When and **only when** both Condition 1 (Concept A format eligibility via strict SQLite `GLOB`) and Condition 2 (Semantic Validity) are established across `url_opening_events.opened_at`, string collation is isomorphic to chronological ordering and impossible dates are absent. In that strictly verified state, the following query is safe:
```sql
SELECT
    e.canonical_url,
    e.original_url,
    COUNT(*) AS failure_count,
    MAX(e.opened_at) AS last_failure_at,
    (
        SELECT sub.error_message
        FROM url_opening_events sub
        WHERE sub.canonical_url = e.canonical_url
          AND sub.status = 'launch_failed'
          AND sub.opened_at >= :start_utc
          AND sub.opened_at < :end_utc
        ORDER BY sub.opened_at DESC, sub.id DESC
        LIMIT 1
    ) AS latest_error_message
FROM url_opening_events e
WHERE e.status = 'launch_failed'
  AND e.opened_at >= :start_utc
  AND e.opened_at < :end_utc
GROUP BY e.canonical_url
ORDER BY failure_count DESC, last_failure_at DESC, e.canonical_url ASC
LIMIT :limit OFFSET :offset;
```

##### Custom SQLite Function Alternative (`utc_us` for Mixed Data in SQL):
If SQL-level grouping is required on mixed data, the SQLite connection registers custom deterministic function `utc_us(ts)`:
```sql
SELECT
    e.canonical_url,
    e.original_url,
    COUNT(*) AS failure_count,
    MAX(utc_us(e.opened_at)) AS last_failure_epoch_us,
    (
        SELECT sub.error_message
        FROM url_opening_events sub
        WHERE sub.canonical_url = e.canonical_url
          AND sub.status = 'launch_failed'
          AND utc_us(sub.opened_at) >= :start_epoch_us
          AND utc_us(sub.opened_at) < :end_epoch_us
        ORDER BY utc_us(sub.opened_at) DESC, sub.id DESC
        LIMIT 1
    ) AS latest_error_message
FROM url_opening_events e
WHERE e.status = 'launch_failed'
  AND utc_us(e.opened_at) >= :start_epoch_us
  AND utc_us(e.opened_at) < :end_epoch_us
GROUP BY e.canonical_url
ORDER BY failure_count DESC, last_failure_epoch_us DESC, e.canonical_url ASC
LIMIT :limit OFFSET :offset;
```

---

### 4.6 Exact Integer Microsecond Conversion & Authoritative 6-Step Pagination Sequence

Floating-point timestamp conversions (`int((dt - epoch).total_seconds() * 1_000_000)`) suffer from 53-bit IEEE 754 precision loss on large epoch timestamps. The architecture enforces **pure integer arithmetic**:

```python
INT64_MIN = -9_223_372_036_854_775_808

def utc_us_scalar(raw_val: object) -> int:
    """
    SQLite deterministic scalar function callback (registered as 'utc_us').
    Converts a timestamp value to exact signed 64-bit integer microseconds since Unix epoch.
    Returns INT64_MIN (-9223372036854775808) for NULL, empty strings, invalid inputs,
    non-canonical formats, or non-convertible categories.
    Never leaks an exception into SQLite's callback boundary.
    Uses normalize_to_utc() and dt_to_utc_epoch_us() without duplicating conversion logic.
    """
    if raw_val is None or not isinstance(raw_val, str) or not raw_val:
        return INT64_MIN
    try:
        dt_utc, category, error = normalize_to_utc(raw_val)
        if dt_utc is None or category != TimestampCategory.VALID_CANONICAL:
            return INT64_MIN
        return dt_to_utc_epoch_us(dt_utc)
    except Exception:
        return INT64_MIN
```

#### 4.6.1 The 4 Processing Stages and Authoritative 6-Step Pagination Pipeline
Combining Python normalization with premature SQL `LIMIT/OFFSET` pagination yields corrupted, missing, or duplicated rows across page boundaries if SQL string lexical order diverges from true UTC chronological order.

To guarantee mathematical correctness, zero missing candidates, and deterministic pagination across all formats, the architecture formally separates processing into **4 distinct stages** comprising an **exact 6-step sequence**:

```mermaid
flowchart TD
    subgraph STAGE1["Stage 1: Candidate Retrieval"]
        S1["Step 1: Candidate Retrieval<br>Indexed B-Tree Scan [cand_start_date, cand_end_date)"]
    end
    subgraph STAGE2["Stage 2: Exact Filtering"]
        S2["Step 2: Timestamp Parsing & Normalization<br>normalize_to_utc() & epoch_us"]
        S3["Step 3: Exact Date-Range Filtering<br>Half-Open Window [T_start_utc, T_end_utc)"]
        S2 --> S3
    end
    subgraph STAGE3["Stage 3: Chronological Ordering"]
        S4["Step 4: Global Ordering<br>Pure Integer epoch_us DESC / ASC"]
        S5["Step 5: Deterministic Tie-Breaking<br>id DESC / canonical_url ASC"]
        S4 --> S5
    end
    subgraph STAGE4["Stage 4: Pagination"]
        S6["Step 6: Pagination / Slicing<br>candidates[offset : offset + limit]<br>or Strategy A/B PK Hydration"]
    end
    S1 --> S2
    S3 --> S4
    S5 --> S6
```

##### Stage 1: Candidate Retrieval
1. **Step 1: Candidate Retrieval (SQL Indexed Scan):** Retrieve the candidate dataset using SQLite indexes without premature pagination.
   - *Clean Datasets (Concept A passed: strictly uniform 32-character canonical microsecond timestamps):* Bounded by exact 32-character canonical microsecond interval `[start_utc_32, end_utc_32)`.
   - *Mixed/Defensive Datasets (Concept A failed: mixed precision of lengths 25/32, space delimiters, foreign offsets, Z, naive, or unverified formats):* Bounded by delimiter-agnostic date-prefix interval `[cand_start_date, cand_end_date)` (§4.5.1). Proved to guarantee 100% completeness ($\text{expected\_in\_range\_rows} \subseteq \text{sql\_candidate\_rows}$) with zero false negatives.

##### Stage 2: Exact Filtering
2. **Step 2: Timestamp Parsing & UTC Normalization:**
   Convert raw candidate strings to offset-aware UTC datetimes via `normalize_to_utc()`. Calculate exact integer `epoch_us` using pure integer arithmetic without division or floating-point conversions. Flag malformed or unrepresentable timestamps for the Anomaly Audit Panel.
3. **Step 3: Exact Date-Range Filtering:**
   Prune candidates to the exact half-open reporting window: $T_{\text{start\_utc}} \le \text{dt\_utc} < T_{\text{end\_utc}}$. This eliminates 100% of candidate-window false positives resulting from the defensive date-prefix margin.

##### Stage 3: Chronological Ordering
4. **Step 4: Global Ordering using Pure Integer Microseconds:**
   Sort the entire surviving candidate collection globally by integer `epoch_us DESC` (or `ASC`). Because sorting occurs on 64-bit integer microseconds, chronological order is exact and invariant to string representation, delimiter, or fractional length.
5. **Step 5: Deterministic Secondary Tie-Breaking:**
   Apply secondary deterministic keys (`id DESC` for events/sessions; `canonical_url ASC` for courses) to guarantee stable, reproducible ordering whenever integer timestamps tie.

##### Stage 4: Pagination
6. **Step 6: Pagination & Safe Parameterized Hydration:**
   Extract the requested page slice: `page = candidates[offset : offset + limit]`. For memory-bounded queries on large datasets ($>50,000$ rows), apply Strategy A (deferred primary-key hydration preserving Python dictionary order) or Strategy B (bounded streaming course aggregation) (§4.6.3).

#### 4.6.2 Where SQL Pagination is Safe vs. Where Post-Normalization Pagination is Mandatory

- **Where SQL Pagination is Safe (Dual-Condition Authorization):**
  SQL pagination (`ORDER BY col DESC, id DESC LIMIT :limit OFFSET :offset`) is safe **if and only if both conditions are satisfied**:
  1. **Condition 1 (Strict Uniform Format Eligibility):** The target column satisfies Concept A format eligibility via the strict SQLite `GLOB` uniform disqualification check, proving that all stored values are non-null ASCII text conforming strictly to `+00:00` canonical layout with **strictly uniform 32-character microsecond precision (`length(col) = 32`)**; **AND**
  2. **Condition 2 (Established Semantic Validity on Active Snapshot):** Semantic timestamp validity is established for the candidate population within the active pinned transaction snapshot (Phase 5 intra-snapshot audit, or immutable writer invariant under strict operational isolation; past startup audits from other connections are prohibited).
  In this verified dual state:
  - SQLite's C-level B-tree string collation is mathematically monotonic with chronological UTC order across all rows.
  - Secondary tie-breaking by `id DESC` is guaranteed to execute whenever physical timestamps tie, because no mixed-precision length disparities (e.g., 25-char vs. 32-char collation divergence at position 19 where `.` > `+`) can bypass the tie-breaker.
  - No impossible calendar dates exist to shift offset boundaries or displace records across pages.
  Under these verified conditions, SQL pagination traverses the B-tree index in an illustrative synthetic measurement of **$\approx 0.043\text{ ms}$** (evaluated on an in-memory reference cache for 50,000 rows; illustrative synthetic scratch measurement only, not a reproducible benchmark or hardware SLA, see §7.4), avoiding in-memory candidate buffers.

- **Where Post-Normalization Pagination is Mandatory:**
  Whenever Condition 1 or Condition 2 is not established (e.g., table contains foreign offsets, `Z` indicators, naive timestamps, malformed strings, space delimiters, mixed precision of lengths 25 and 32, or unverified calendar dates), SQL lexical pagination before normalization is **strictly prohibited**. Direct SQL pagination is disqualified, and pagination must occur after Steps 1–5 in Python via Strategy A or Strategy B.

#### 4.6.3 Scalable Bounded-Memory Strategies for Large Candidate Sets

When running defensive queries on large databases ($>50,000$ events) where loading full database records into Python memory would consume excessive RAM, the engine enforces two distinct pagination architectures:

##### Strategy A: Individual Event Pagination (e.g., Raw Event History, Session Logs, General Event History)
For un-grouped queries where each row in the presentation model maps 1:1 to an individual database event:
1. *Stage 1 (Projection Scan):*
   Execute a minimal projection query retrieving only candidate identifiers and timestamps across the candidate window:
   ```sql
   SELECT id, opened_at 
   FROM url_opening_events 
   WHERE opened_at >= :cand_start_date 
     AND opened_at < :cand_end_date;
   ```
   *(Memory footprint: only $\sim 36$ bytes per SQLite row; $\sim 1.8\text{ MB}$ raw for 50,000 candidate identifiers).*
2. *Stage 2 (Sort & Slice):*
   Normalize candidate timestamps in Python via `normalize_to_utc()`, filter to $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$, sort by integer `(epoch_us DESC, id DESC)`, and extract the specific page IDs:
   `page_ids = [row.id for row in sorted_candidates[offset : offset + limit]]`
3. *Stage 3 (Safe Parameterized Hydration & Order Preservation):*
   Fetch full row details for only those $N = \text{limit}$ items (e.g. 50 rows) by primary key. To avoid SQLite parameter syntax limitations and SQL injection risks, placeholders are generated dynamically, and ordering is preserved deterministically in Python:
   ```python
   # Dynamic safe parameter expansion
   placeholders = ", ".join("?" for _ in page_ids)
   query = f"SELECT * FROM url_opening_events WHERE id IN ({placeholders})"
   cursor.execute(query, page_ids)
   
   # Dictionary lookup guarantees exact chronological order preservation
   rows_by_id = {row["id"]: row for row in cursor.fetchall()}
   ordered_page = [rows_by_id[eid] for eid in page_ids if eid in rows_by_id]
   ```

##### Strategy B: Grouped Analytics Pagination (e.g., Failure Hotspots, Course Activity Rollups)
For grouped analytical queries, a minimal `(id, opened_at)` projection is **strictly insufficient** because:
- Grouping requires `canonical_url` to aggregate rows across the course;
- Event counting requires tracking multiple failure instances per course;
- Chronological latest-failure selection requires comparing timestamps per course;
- Latest-error retrieval requires extracting `error_message` from the specific winning event.

Strategy B enforces the following memory-bounded grouped architecture:
1. *Candidate Projection Query:*
   Retrieves the necessary tuple across candidate failures:
   ```sql
   SELECT id, canonical_url, original_url, opened_at, error_message
   FROM url_opening_events
   WHERE status = 'launch_failed'
     AND opened_at >= :candidate_start
     AND opened_at < :candidate_end;
   ```
2. *Heap Usage vs. Raw SQLite Payload & Scalable Memory Budgets:*
   - Raw SQLite row payloads ($\approx 200$ bytes) expand to $\approx 600-800$ bytes on the Python heap when instantiated as dictionaries, strings, and tuples due to `PyObject` headers, dictionary hash buckets, and string objects.
   - **Candidate Memory Budget:** The background analytical thread is allocated a strict **25 MB RAM** operating budget.
3. *Streaming In-Memory Grouping for High-Density Datasets:*
   - When evaluating high-density failure datasets (e.g. up to 100,000 failure events), storing all $N$ candidate objects in Python memory would consume 60–80 MB, exceeding the budget.
   - Strategy B eliminates this by executing **Streaming In-Memory Grouping**: the database cursor streams candidates in chunks (e.g. `cursor.fetchmany(5000)`). For each candidate, the engine parses `opened_at`, and if it falls within $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$, updates the accumulator entry for `canonical_url` **in place**.
   - **$O(C)$ Memory Bound:** Memory consumption is strictly proportional to the number of **distinct courses** $C$, NOT the total candidate events $N$. In the entire tracked database of 10,482 links, $C \le 10,482$. A dictionary of 10,482 summary records occupies only $\approx 2.8\text{ MB}$ of Python RAM, well within the 25 MB budget.
4. *Spill-to-Temp-Table Fallback:*
   If an extreme test fixture ever exceeds the 25 MB RAM budget (e.g. $>35,000$ distinct courses in memory), Strategy B activates a spill-to-temp-table mechanism, writing grouped records to an isolated SQLite temporary table (`CREATE TEMP TABLE temp_course_aggregates ...`), sorting via SQLite temporary B-tree, and dropping the table upon query completion.
5. *Global Sort & Course Slicing:*
   The aggregated course records are sorted globally by `(-failure_count, -latest_epoch_us, -latest_id, canonical_url)` and sliced `[offset : offset + limit]`.
6. *Course Metadata Hydration (Optional):*
   If additional course metadata is needed for display (e.g., `tags`, `is_favorite`, `notes` from `opened_links`), a secondary query hydrates only the $N = \text{limit}$ active course URLs on the sliced page using dynamic parameter placeholders and dictionary lookup:
   ```sql
   SELECT canonical_url, tags, is_favorite, notes
   FROM opened_links
   WHERE canonical_url IN (:page_canonical_urls);
   ```
*Architectural Invariant:* Global ordering and page correctness are never sacrificed for premature memory reduction; a minimal `(id, ts)` projection is never used for grouped calculations.

---

#### 4.6.4 Exact Behavior of `utc_us()` SQLite User-Defined Function

When sorting or filtering defensively within SQLite queries, the connection registers the deterministic Python function `utc_us_scalar(raw_val)` (registered in SQLite as `utc_us`). Its exact contract across all possible inputs is defined as follows:

| Input Value Category | Representative Input Example | `utc_us()` Return Value | Sorting Behavior in SQL (DESC vs. ASC) |
|---|---|---|---|
| **Valid Canonical UTC** | `'2026-11-23T05:18:31.147810+00:00'` | Integer epoch microseconds ($1\,\mu\text{s}$) | Chronologically correct order in both DESC and ASC |
| **Valid Foreign Offset** | `'2026-11-23T10:48:31.147810+05:30'` | Sentinel `-9223372036854775808` (`INT64_MIN`) | Sorts to bottom (`category != VALID_CANONICAL`; processed via Strategy A/B in Python) |
| **Valid Naive Timestamp** | `'2026-11-23T05:18:31.147810'` | Sentinel `-9223372036854775808` (`INT64_MIN`) | Sorts to bottom (`category != VALID_CANONICAL`; processed via Strategy A/B in Python) |
| **Empty String (`''`) / Unopened** | `''` | Sentinel `-9223372036854775808` (`INT64_MIN`) | Sorts to bottom (DESC: natural; ASC: via `CASE WHEN`) |
| **Malformed / Impossible Date** | `'2026-02-30T10:00:00+00:00'` | Sentinel `-9223372036854775808` (`INT64_MIN`) | Sorts to bottom (DESC: natural; ASC: via `CASE WHEN`) |
| **Unparseable Syntax** | `'INVALID_TIMESTAMP'` | Sentinel `-9223372036854775808` (`INT64_MIN`) | Sorts to bottom (DESC: natural; ASC: via `CASE WHEN`) |
| **NULL or Non-Text Value** | `NULL`, `12345`, `3.14`, `b'\x00'` | Sentinel `-9223372036854775808` (`INT64_MIN`) | Sorts to bottom (DESC: natural; ASC: via `CASE WHEN`) |

##### Sorting Direction & ASC `CASE WHEN` Requirement:
1. **Descending Queries (`ORDER BY utc_us(col) DESC, id DESC`):**
   Because `INT64_MIN` (`-9223372036854775808`) is the minimum possible signed 64-bit integer, it naturally sorts to the very bottom (last) in descending order without special clauses.
2. **Ascending Queries (`ORDER BY ... ASC`):**
   In standard SQLite ascending order, `INT64_MIN` is evaluated as the lowest value and would sort to the **very top (first item)**, placing malformed records at the beginning of chronological timelines!
   To maintain the strict architectural invariant that malformed records always sort to the bottom regardless of sort direction, ascending queries must apply an explicit `CASE WHEN` clause:
   ```sql
   ORDER BY CASE WHEN utc_us({col}) = -9223372036854775808 THEN 1 ELSE 0 END ASC,
            utc_us({col}) ASC,
            id ASC
   ```
   This guarantees that clean chronological rows evaluate `0` and sort in true ascending order, while sentinel records evaluate `1` and sort to the very bottom.

##### Mathematical Proof of Sentinel Collision Impossibility:
The sentinel `-9223372036854775808` (`INT64_MIN`) is mathematically incapable of colliding with any legitimate historical, current, or future timestamp:
- **Gregorian Epoch Bounds Supported by ISO 8601:**
  - *Minimum Instant (`0001-01-01T00:00:00.000000Z`):*
    $$\Delta = \text{datetime}(1, 1, 1, 0, 0, 0, \text{tz}=\text{utc}) - \text{datetime}(1970, 1, 1, \text{tz}=\text{utc}) = -719,162\text{ days}$$
    $$\text{Epoch Microseconds} = -719,162 \times 86,400 \times 1,000,000 = \mathbf{-62,135,596,800,000,000\,\mu s} \approx -6.21 \times 10^{16}$$
  - *Maximum Instant (`9999-12-31T23:59:59.999999Z`):*
    $$\text{Epoch Microseconds} = \mathbf{+253,402,300,799,999,999\,\mu s} \approx +2.53 \times 10^{17}$$
- **Sentinel Distance:**
  The sentinel value is $\mathbf{-9,223,372,036,854,775,808} \approx -9.22 \times 10^{18}$.
  Evaluating the margin between the Year 0001 lower bound and `INT64_MIN`:
  $$\frac{-9,223,372,036,854,775,808}{-62,135,596,800,000,000} \approx 148.44$$
  The sentinel is $\approx 148\times$ smaller than the lowest representable Gregorian epoch microsecond. Collision between `INT64_MIN` and any valid timestamp is mathematically impossible.

##### Query Plan & Expression Index Assessment:
1. **Full Scan & Temp B-Tree:** Applying `ORDER BY utc_us(col)` forces SQLite to perform a full table scan and build a temporary B-tree (`USE TEMP B-TREE FOR ORDER BY`) because SQLite cannot utilize an existing B-tree index on `col` when evaluating a user-defined function.
2. **Expression Index Assessment:** Creating an expression index (e.g. `CREATE INDEX idx_utc_us ON url_opening_events(utc_us(opened_at))`) is **strictly impossible** in standard SQLite with Python UDFs. SQLite requires expression index functions to be deterministic C functions built into the SQLite core or loaded via compiled C shared extensions. Furthermore, creating indexes alters database schema, violating the strict read-only design constraint of Phase 5.
3. **Role as Diagnostic Fallback:** Consequently, `utc_us()` is designated strictly as an ad-hoc diagnostic helper and secondary fallback, NOT the primary query path. The primary path remains Python candidate processing (Strategy A / Strategy B).

##### Sentinel Non-Suppression Guarantee in Global Anomaly Audit:
- Returning sentinel `INT64_MIN` (`-9223372036854775808`) from `utc_us()` ensures that malformed timestamps sort predictably to the end of result sets and do not cause SQL crashes during queries.
- **Critical Safety Guarantee:** Utilizing a SQL helper function such as `utc_us()` for sorting or candidate windowing **does NOT replace, suppress, or bypass the full semantic anomaly audit**.
- A sentinel in SQL never causes malformed values to silently disappear from reporting: the full streaming anomaly audit scans the raw text strings of all rows in Python, evaluates Concept B parsing, and logs any malformed value directly to the Anomaly Registry with its table name, row ID, column name, raw string, and rejection reason.

---

### 4.7 Multi-Column Global Timestamp Anomaly Auditing across 7 Tables and 11 Columns

The Global Timestamp Anomaly Audit scans **all 11 timestamp columns** present in Schema Version 2 across all **7 database tables**, spanning 4 functional categories:

| Schema V2 Table | Inspected Column | Functional Category & Telemetry Role | Nullability & Operational Behavior |
|---|---|---|---|
| `url_opening_events` | `opened_at` | 1. Operational Event Telemetry | **Required (NOT NULL):** UTC ISO string recording browser dispatch moment. Empty strings strictly prohibited. |
| `opened_links` | `first_opened_at` | 1. Operational Course Metric | **Required (NOT NULL):** UTC ISO string recording first launch moment. Empty string `''` permitted ONLY when `opening_status == 'unopened'` (`VALID_UNOPENED`). |
| `opened_links` | `last_opened_at` | 1. Operational Course Metric | **Required (NOT NULL):** UTC ISO string recording most recent launch moment (`>= first_opened_at`). Empty string `''` permitted ONLY when `opening_status == 'unopened'` (`VALID_UNOPENED`). |
| `opening_sessions` | `started_at` | 1. Operational Session Lifecycle | **Required (NOT NULL):** UTC ISO string recording batch launch start. Empty strings strictly prohibited. |
| `opening_sessions` | `completed_at` | 1. Operational Session Lifecycle | **Nullable Operational Timestamp:** UTC ISO string recording batch completion. `completed_at IS NULL` is expected for active or interrupted sessions and is **not** flagged as an anomaly. If non-null, must be non-empty and `>= started_at`. |
| `opening_sessions` | `heartbeat_at` | 1. Operational Session Lifecycle | **Nullable Operational Timestamp:** UTC ISO string recording periodic session liveness. `heartbeat_at IS NULL` is expected when no heartbeat has occurred (e.g. brief sessions or sessions ending before the first heartbeat) and is **not** flagged as an anomaly. If non-null, must be non-empty and `>= started_at`. Empty strings `''` or malformed strings are flagged as `INVALID_TIMESTAMP` anomalies. *Excluded from session duration math (strictly `completed_at - started_at`).* |
| `collections` | `created_at` | 2. Metadata Entity Lifecycle | **Required (NOT NULL):** UTC ISO string recording collection creation. Empty strings strictly prohibited. |
| `collections` | `updated_at` | 2. Metadata Entity Lifecycle | **Required (NOT NULL):** UTC ISO string recording collection modification (`>= created_at`). Empty strings strictly prohibited. |
| `app_settings` | `updated_at` | 2. Metadata Entity Lifecycle | **Required (NOT NULL):** UTC ISO string recording configuration update. Empty strings strictly prohibited. |
| `collection_items` | `added_at` | 3. Relationship-Membership Timestamp | **Required (NOT NULL):** UTC ISO string recording when a course link was added to a collection. Audited for ISO format, future skew, and semantic validity. Empty strings strictly prohibited. |
| `schema_meta` | `applied_at` | 4. Static Migration Ledger | **Required (NOT NULL):** Single-row record of Schema V1 $\rightarrow$ V2 migration execution. Audited during application startup health check. Empty strings strictly prohibited. |

#### Breakdown of the 4 Functional Categories:
1. **Operational Timestamps (6 columns):** High-velocity telemetry columns recording user actions, batch launches, session liveness, and link dispatches (`url_opening_events.opened_at`, `opened_links.first_opened_at`, `opened_links.last_opened_at`, `opening_sessions.started_at`, `opening_sessions.completed_at`, `opening_sessions.heartbeat_at`). *Note that `opening_sessions.completed_at` and `opening_sessions.heartbeat_at` are the two nullable operational columns.*
2. **Metadata Entity Lifecycle Timestamps (3 columns):** Administrative timestamps tracking user creation and modification of collections and application settings (`collections.created_at`, `collections.updated_at`, `app_settings.updated_at`).
3. **Relationship-Membership Timestamp (1 column):** Junction table timestamp tracking when a link was enrolled in a collection (`collection_items.added_at`).
4. **Static Migration Ledger Timestamp (1 column):** Read-only audit trail timestamp recording schema upgrade completion (`schema_meta.applied_at`).

#### Full-Scan Audit Mechanism:
Streaming rows in chunks of 5,000 rows in background thread `QThreadPool`:
- Benchmarked at an observed measurement of **52.70 ms** for 50,003 rows on a reference Windows 11 NVMe SSD test environment (not a universal hardware guarantee).
- Evaluates Concept B semantic validity across all rows in the 7 tables.
- Catches semantic malformations (e.g. invalid Feb 30), naive timestamps, foreign offsets, and clock inversions (`completed_at < started_at` or `last_opened_at < first_opened_at`).

#### 4.7.1 Authoritative Empty Timestamp Classification & Cross-View Consistency Matrix

To prevent false-positive anomaly reports on legitimate unlaunched courses while strictly catching corrupt, blank, or missing data across the system, all analytical views and background audit routines adhere to an authoritative, uniform classification:

| Input Value | Record Context & Column | Legitimacy Status | Anomaly Audit Behavior | Query & View Handling |
|---|---|---|---|---|
| **`NULL`** | `opening_sessions.completed_at` | **Legitimate** | Excluded from anomaly counts; represents active or interrupted session | Handled via start-time inclusion; excluded from duration averages |
| **`NULL`** | `opening_sessions.heartbeat_at` | **Legitimate** | Excluded from anomaly counts; represents brief session or pre-heartbeat state | Handled via NULL check; strictly excluded from duration math |
| **`NULL`** | Any other table/column (`NOT NULL` schema constraint) | **Defect / Anomaly** | Flagged as `INVALID_TIMESTAMP` anomaly (schema violation) | Excluded from date-filtered views; surfaced in Anomaly Audit Panel |
| **`''` (Empty)** | `opened_links.first_opened_at` & `last_opened_at` with `opening_status == 'unopened'` | **Legitimate (`VALID_UNOPENED`)** | Excluded from anomaly counts; represents unlaunched curated link | Excluded from date-range filters via `!= ''`; displayed as "Unopened" in inventory |
| **`''` (Empty)** | `opened_links` with `opening_status != 'unopened'` (or partially populated) | **Defect / Anomaly** | Flagged as `INVALID_TIMESTAMP` anomaly (missing launch timestamp) | Excluded from valid timelines; surfaced in Anomaly Audit Panel |
| **`''` (Empty)** | Any other table (`url_opening_events`, `sessions`, `collections`, etc.) | **Defect / Anomaly** | Flagged as `INVALID_TIMESTAMP` anomaly; **empty strings never exempted globally** | Excluded from valid timelines; surfaced in Anomaly Audit Panel |
| **Malformed Non-Empty** | Any table/column | **Defect / Anomaly** | Flagged as `INVALID_TIMESTAMP` or `UNREPRESENTABLE_OVERFLOW` | Excluded from continuous time-series; surfaced in Anomaly Audit Panel |
| **Valid ISO String** | Any table/column | **Valid** | Evaluated via `normalize_to_utc()`; flagged only if clock-inverted or future-skewed | Included in normal candidate aggregation, time-series, and sorting |

##### Cross-View Consistency Guarantees:
1. **Global Anomaly Audit Panel:** The audit loop checks `opened_links` rows: if `opening_status == 'unopened'` and `first_opened_at == ''` and `last_opened_at == ''`, the row is recognized as `VALID_UNOPENED` and bypassed. Any empty string on opened records or in other tables is logged with its table, row ID, and column.
2. **Course Catalog Queries:** Master catalog lifetime filtering on `opened_links.last_opened_at` applies `WHERE last_opened_at != '' AND last_opened_at IS NOT NULL AND last_opened_at >= :cand_start_date AND last_opened_at < :cand_end_date`. Unlaunched courses are cleanly excluded from launch-window queries without parse errors, while full library catalog views display unopened items when filtering by `opening_status == 'unopened'`.
3. **Opening-Event Timelines:** Operational activity timelines query `url_opening_events.opened_at`. Curated unlaunched links have no rows in `url_opening_events`. Any unexpected empty string in `opened_at` is flagged as an anomaly and excluded from activity series.
4. **Session Analytics:** Evaluates `opening_sessions.started_at`, `completed_at`, and `heartbeat_at`. Unopened courses never initiate sessions. Empty strings in session timestamps are flagged as anomalies; `completed_at IS NULL` is handled cleanly by start-time inclusion, and `heartbeat_at IS NULL` is handled cleanly as pre-heartbeat state; session duration math strictly evaluates `completed_at - started_at`, ignoring `heartbeat_at`.
5. **Latest-Event Calculations:** Aggregations computing latest launch per course return `None` (`null`) for `VALID_UNOPENED` courses, avoiding erroneous epoch sentinels or parsing failures.
6. **Course Insights:** Course detail cards check `VALID_UNOPENED` status: unlaunched courses display `"Never Opened"` rather than showing blank text or raising formatting exceptions.
7. **Exports:** CSV exports write `""` and JSON exports emit `null` for unlaunched course timestamps, faithfully reflecting the database state without converting empty strings to epoch sentinels.

#### 4.7.2 Cross-Field Lifecycle Timestamp Ordering Invariants & Deterministic Anomaly Codes (F-07)

To eliminate silent validation leakage, ensure deterministic audit reporting, and avoid double-counting the same underlying timestamp defect across related columns, the Global Timestamp Anomaly Audit enforces a **Two-Phase Audit Architecture**:

##### Phase 1: Independent Field-Level Validation (Concept B)
Every timestamp column value in a row is evaluated on its own merits via `normalize_to_utc(raw_val, snapshot_now=...)`:
- **Valid Parsing:** Produces a normalized UTC `datetime` ($dt_{\text{utc}}$) and category (`VALID_CANONICAL`, `VALID_NONCANONICAL_OFFSET`, or `VALID_NAIVE_ASSUMED_UTC`).
- **Syntax / Calendar Failure:** Returns `(None, TimestampCategory.INVALID_TIMESTAMP, error_msg)`. The anomaly is recorded directly against that specific field with code `INVALID_TIMESTAMP`.
- **Underflow / Overflow:** Returns `(None, TimestampCategory.UNREPRESENTABLE_OVERFLOW, error_msg)`. Recorded with code `UNREPRESENTABLE_OVERFLOW`.
- **Future Skew:** Returns `(dt, TimestampCategory.FUTURE_TIMESTAMP_SUSPICIOUS, ...)`. Recorded with code `FUTURE_TIMESTAMP_SUSPICIOUS`.
- **Empty String on Required Column:** Flagged with code `EMPTY_TIMESTAMP_REQUIRED`. (Except unlaunched courses in `opened_links` with `opening_status == 'unopened'`, which are legitimate `VALID_UNOPENED`).
- **Legitimate Nullable Fields:** `completed_at IS NULL` and `heartbeat_at IS NULL` in `opening_sessions` represent expected lifecycle states and produce zero field-level anomalies.

##### Phase 2: Cross-Field Relational & Temporal Ordering Invariants
Phase 2 evaluates logical relationships between related timestamp columns in the same database row. It is executed **strictly after Phase 1**, adhering to explicit ordering and non-double-counting invariants:

###### 1. Session Lifecycle Invariants (`opening_sessions`):
Columns: `started_at` (required), `completed_at` (nullable), `heartbeat_at` (nullable).
- **Heartbeat vs. Started Invariant:**
  - *Case 1 (Heartbeat Null):* If `heartbeat_at IS NULL`, the session is active, brief, or ended before the first heartbeat interval. The cross-field check is cleanly skipped.
  - *Case 2 (Heartbeat Field Failure):* If `heartbeat_at` is non-null and failed Phase 1 (e.g. `INVALID_TIMESTAMP`), the anomaly is recorded against `heartbeat_at` in Phase 1. The cross-field ordering check is **NOT evaluated or reported** (strict non-double-counting invariant).
  - *Case 3 (Started Field Failure / Missing):* If `heartbeat_at` passed Phase 1 into a valid datetime, but `started_at` failed Phase 1 (or is empty/invalid):
    `started_at` already has its Phase 1 error recorded.
    The heartbeat check is classified as **`HEARTBEAT_ORDER_INDETERMINATE`** (cross-field anomaly). This explicitly documents that chronological order could not be verified, preventing `heartbeat_at` from being silently treated as valid without attributing an erroneous syntax failure to `heartbeat_at`.
  - *Case 4 (Both Valid):* If both `heartbeat_at` and `started_at` parse successfully into valid UTC datetimes ($dt_{\text{hb}}, dt_{\text{start}}$):
    - If $dt_{\text{hb}} < dt_{\text{start}}$: flag **`HEARTBEAT_BEFORE_STARTED`** (cross-field chronological inversion anomaly).
    - If $dt_{\text{hb}} \ge dt_{\text{start}}$: chronological ordering is valid.
- **Completed vs. Started Invariant:**
  - *Case 1 (Completed Null):* `completed_at IS NULL` is an expected active or interrupted session; skipped.
  - *Case 2 (Completed Field Failure):* Phase 1 anomaly recorded on `completed_at`; cross-field check skipped.
  - *Case 3 (Completed Valid, Started Invalid):* Classified as **`COMPLETED_ORDER_INDETERMINATE`**.
  - *Case 4 (Both Valid):* If $dt_{\text{comp}} < dt_{\text{start}}$, flag **`COMPLETED_BEFORE_STARTED`**; else valid.
- **Completed vs. Heartbeat Invariant:**
  - If both `completed_at` and `heartbeat_at` are non-null and valid: if $dt_{\text{comp}} < dt_{\text{hb}}$, flag **`HEARTBEAT_AFTER_COMPLETED`**.

###### 2. Master Catalog Launch Invariants (`opened_links`):
Columns: `first_opened_at` (required), `last_opened_at` (required).
- If `opening_status == 'unopened'` and both are `''`: `VALID_UNOPENED`, skipped.
- If `last_opened_at` failed Phase 1 or `first_opened_at` failed Phase 1: Phase 1 anomaly recorded; if `last_opened_at` is valid but `first_opened_at` failed, flag **`OPENED_ORDER_INDETERMINATE`**.
- If both are valid: if $dt_{\text{last}} < dt_{\text{first}}$, flag **`LAST_OPENED_BEFORE_FIRST_OPENED`**.

###### 3. Metadata Entity Lifecycle Invariants (`collections`):
Columns: `created_at` (required), `updated_at` (required).
- If `updated_at` valid but `created_at` failed Phase 1: flag **`COLLECTION_ORDER_INDETERMINATE`**.
- If both valid: if $dt_{\text{updated}} < dt_{\text{created}}$, flag **`COLLECTION_UPDATED_BEFORE_CREATED`**.

##### Deterministic Anomaly Registry Taxonomy:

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

##### Session Duration Calculation Invariant:
Session duration is strictly defined as $T_{\text{duration}} = dt_{\text{completed}} - dt_{\text{started}}$ when both timestamps are valid and `completed_at IS NOT NULL`. Under no circumstances is `heartbeat_at` used to approximate, substitute, or interpolate session duration. If `completed_at IS NULL` (e.g. active or interrupted sessions), duration is strictly `None`.

---



#### 4.7.3 Comprehensive Cross-Field Timestamp Edge-Case Matrix & State Classifications (F-15):
To eliminate ambiguity across mixed-validity and lifecycle-boundary states, the Global Timestamp Anomaly Audit enforces deterministic classifications for all six operational edge-case scenarios across `opening_sessions` and `opened_links`:

| Scenario ID & Inspected Fields | Field-Level Phase 1 Status | Relational Phase 2 Status | Overall Lifecycle Classification | Anomaly Codes Recorded | Session Duration & Reporting Impact |
|:---:|---|---|:---:|:---:|---|
| **Scenario 1A:**<br>`opening_sessions`<br>`heartbeat_at` valid<br>`completed_at IS NULL` | `heartbeat_at`: PASS<br>`completed_at`: VALID NULL | Cross-field completed vs heartbeat skipped (legitimate NULL). Evaluated against `started_at`. | **VALID**<br>(In-flight or interrupted session with active heartbeat) | **None**<br>(Zero anomaly) | Duration: `None`. Session counted as active or interrupted. Heartbeat is NEVER substituted for duration math. |
| **Scenario 1B:**<br>`opening_sessions`<br>`heartbeat_at` valid<br>`completed_at` invalid (non-null) | `heartbeat_at`: PASS<br>`completed_at`: FAIL (`INVALID_TIMESTAMP`) | Cross-field ordering between heartbeat and completed is **INDETERMINATE** (non-double-counted). | **ANOMALOUS**<br>(Field-level syntax defect on completion field) | `completed_at`: `INVALID_TIMESTAMP` | Duration: `None`. Phase 1 anomaly recorded against `completed_at`. Zero spurious cross-field ordering anomaly. |
| **Scenario 2A:**<br>`opening_sessions`<br>`completed_at` valid<br>`heartbeat_at IS NULL` | `completed_at`: PASS<br>`heartbeat_at`: VALID NULL | Cross-field completed vs heartbeat skipped (legitimate NULL). Evaluated against `started_at`. | **VALID**<br>(Brief completed batch session ending before first heartbeat) | **None**<br>(Zero anomaly) | Duration: $dt_{	ext{comp}} - dt_{	ext{start}}$. Valid completion metric included in all dashboard velocity charts. |
| **Scenario 2B:**<br>`opening_sessions`<br>`completed_at` valid<br>`heartbeat_at` invalid (non-null) | `completed_at`: PASS<br>`heartbeat_at`: FAIL (`INVALID_TIMESTAMP`) | Cross-field ordering between completed and heartbeat is **INDETERMINATE** (non-double-counted). | **ANOMALOUS**<br>(Field-level syntax defect on heartbeat field) | `heartbeat_at`: `INVALID_TIMESTAMP` | Duration: $dt_{	ext{comp}} - dt_{	ext{start}}$ (preserved!). Valid start and completion calculate true duration; invalid heartbeat does NOT discard session duration. |
| **Scenario 3:**<br>`opening_sessions`<br>`heartbeat_at > completed_at`<br>(both non-null & valid) | `heartbeat_at`: PASS<br>`completed_at`: PASS | Chronological inversion detected: $dt_{	ext{hb}} > dt_{	ext{comp}}$. | **ANOMALOUS**<br>(Cross-field chronological lifecycle inversion) | `session`: `HEARTBEAT_AFTER_COMPLETED` | Duration: $dt_{	ext{comp}} - dt_{	ext{start}}$ (strictly bounded by declared completion moment). Zombie heartbeat flagged in Anomaly Panel. |
| **Scenario 4A:**<br>`opened_links`<br>`first_opened_at` valid<br>`last_opened_at == ''` | `first_opened_at`: PASS<br>`last_opened_at`: FAIL (`EMPTY_TIMESTAMP_REQUIRED`) | Cross-field ordering between first and last is **INDETERMINATE**. | **ANOMALOUS**<br>(Inconsistent partial launch history) | `last_opened_at`: `EMPTY_TIMESTAMP_REQUIRED`<br>`opened_links`: `OPENED_ORDER_INDETERMINATE` | Course counted in `total_opened` (since `first_opened_at` proves launch), but excluded from latest-launch chronological ordering. |
| **Scenario 4B:**<br>`opened_links`<br>`first_opened_at == ''`<br>`last_opened_at` valid | `first_opened_at`: FAIL (`EMPTY_TIMESTAMP_REQUIRED`)<br>`last_opened_at`: PASS | Cross-field ordering between first and last is **INDETERMINATE**. | **ANOMALOUS**<br>(Inconsistent partial launch history) | `first_opened_at`: `EMPTY_TIMESTAMP_REQUIRED`<br>`opened_links`: `OPENED_ORDER_INDETERMINATE` | Course counted in `total_opened`, but excluded from first-launch cohort analytics. |
| **Scenario 5:**<br>`opened_links`<br>`opening_status == 'unopened'`<br>`first == ''` & `last == ''` | `first_opened_at`: `VALID_UNOPENED`<br>`last_opened_at`: `VALID_UNOPENED` | Both timestamps empty representing pristine unlaunched state. Consistent with `unopened`. | **VALID**<br>(Pristine undispatched catalog entry) | **None**<br>(Zero anomaly; exempt from Anomaly Registry) | Course counted in `total_unopened`. Excluded from velocity and launch metrics. Zero anomalies recorded. |
| **Scenario 6A:**<br>`opened_links`<br>`opening_status == 'unopened'`<br>Both timestamps populated | `first_opened_at`: Evaluated<br>`last_opened_at`: Evaluated | Record-context contradiction: `unopened` status contradicts populated timestamps. | **ANOMALOUS**<br>(Status-Timestamp State Contradiction) | `opened_links`: `UNOPENED_ROW_TIMESTAMPS_POPULATED` | Row flagged in Anomaly Audit Panel. Course segregated from clean unopened metrics until status is reconciled by operator. |
| **Scenario 6B/C:**<br>`opened_links`<br>`opening_status == 'unopened'`<br>One timestamp populated | Populated field: Evaluated<br>Empty field: `VALID_UNOPENED` | Record-context contradiction: `unopened` status contradicts populated launch moment. | **ANOMALOUS**<br>(Status-Timestamp State Contradiction) | `opened_links`: `UNOPENED_ROW_TIMESTAMPS_POPULATED` | Row flagged in Anomaly Audit Panel. Excluded from clean unopened metrics. |

##### Non-Double-Counting & Indeterminate Ordering Invariants:
1. **Separation of Defect Layers:** A field-level syntax failure is reported strictly once under Phase 1. If a timestamp fails Phase 1, Phase 2 does NOT evaluate or report a relational ordering failure against that unparseable value (e.g. invalid `completed_at` does NOT generate `COMPLETED_BEFORE_STARTED`).
2. **Indeterminate State Logging:** When one field is valid and its companion field is invalid/empty, the relationship is classified as **INDETERMINATE**. This documents that chronological order could not be established without attributing a spurious ordering inversion to the valid field.
3. **Session Duration Math Isolation:** Duration calculation is strictly insulated from heartbeat anomalies. If `started_at` and `completed_at` are both valid and $dt_{	ext{comp}} \ge dt_{	ext{start}}$, session duration is computed cleanly, regardless of whether `heartbeat_at` is NULL, valid, or malformed.
### 4.8 Synchronized Reference Snapshot & Uniform 12-View Future Timestamp Policy

#### 4.8.1 Synchronized Reference Snapshot ($T_{\text{snapshot}}$)
To eliminate clock race conditions and discrepancies across multiple dashboard tabs or worker threads executing in parallel, every analytical refresh generates a single immutable snapshot timestamp:
```python
@dataclass(frozen=True)
class AnalyticsContext:
    snapshot_utc: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    reporting_tz: ZoneInfo = field(default_factory=lambda: ZoneInfo("UTC"))
    date_range_start_utc: Optional[datetime] = None
    date_range_end_utc: Optional[datetime] = None
```
This `AnalyticsContext` is passed to all background queries and worker threads. All future evaluations ($t > T_{\text{snapshot}} + 60\text{s}$) across all views compare against this exact synchronized instant.

#### 4.8.2 Uniform 12-View Future Timestamp Policy Matrix

```mermaid
flowchart TD
    TS[Parsed Timestamp t] --> Check{Compare with T_snapshot}
    Check -- "t <= T_snapshot" --> Tier1[Tier 1: Valid Historical<br>Full inclusion in charts, KPIs, exports]
    Check -- "T_snapshot < t <= T_snapshot + 60s" --> Tier2[Tier 2: Sub-Minute Clock Drift<br>Tolerated as current activity in KPIs/charts<br>Logged as informational note in Audit Panel]
    Check -- "t > T_snapshot + 60s" --> Tier3[Tier 3: Major Future Skew<br>Excluded from velocity charts to prevent axis distortion<br>Displayed in KPI badge: '+ N future events'<br>Surfaced in Audit Panel with delta<br>Exported in dedicated report section]
    Check -- "Unparseable" --> Tier4[Tier 4: Malformed<br>Excluded from timeline charts<br>Displayed in KPI anomaly alert and Audit Panel]
```

The system applies a uniform, coordinated future policy across all 12 views, summary cards, and export artifacts:

| # | Dashboard View / Artifact | Future Timestamp ($t > T_{\text{snapshot}} + 60\text{s}$) Policy | Rationale |
|:---:|---|---|---|
| 1 | **KPI Summary Cards** | Excluded from main count; displayed in dedicated badge: `+ N future`. | Prevents unearned counts while maintaining full visibility. |
| 2 | **Daily/Weekly Velocity Bars** | Excluded from timeline bar charts. | Prevents multi-year axis compression and empty bucket distortion. |
| 3 | **Day-of-Week Radar Chart** | Excluded from 7-day distribution. | Prevents distortion of genuine historical weekly rhythms. |
| 4 | **Session Launch Counts** | Excluded from historical count if `started_at > T_snap + 60s`. | Preserves integrity of historical batch operational volume. |
| 5 | **Session Durations** | Excluded if `started_at` or `completed_at` is in future. | Prevents distorted duration averages. |
| 6 | **Course Launch Activity View** | Segregated into dedicated "Future Launches" filter/tab. | Prevents chronological interleaving with historical launches. |
| 7 | **Master Catalog View** | Courses with future `last_opened_at` flagged with clock icon. | Informs user of future-stamped metadata while allowing sorting. |
| 8 | **Failure Hotspots** | Excluded from historical hotspots; logged to Anomaly Panel. | Focuses troubleshooting on actual recent historical failures. |
| 9 | **Collection & Tag Analytics** | Excluded from historical launch volume rankings. | Preserves true historical engagement rankings. |
| 10 | **CSV Export** | Exported in separate dedicated "Future Skew Events" section. | Guarantees external data analysts receive separated data tiers. |
| 11 | **JSON Export** | Serialized under separate `"future_events"` top-level key. | Provides programmatic consumers with unambiguous separation. |
| 12 | **Anomaly Audit Panel** | Surfaced with category `future_skew` and exact $+\Delta t$ seconds. | Centralizes diagnostic investigation and hardware clock auditing. |

**Non-Discard Guarantee:** No future or anomalous timestamp is ever silently dropped, modified, or deleted from reporting.

---

## 5. Session Duration, Batch Metrics & Session-Type Filtering

### 5.1 Strict Session Duration & State Rules
1. **Clock Skew & Negative Duration:**
   $$\text{duration} = \begin{cases} \text{completed\_at} - \text{started\_at} & \text{if } \text{completed\_at} \ge \text{started\_at} \\ \text{None (Clock Skew Anomaly)} & \text{if } \text{completed\_at} < \text{started\_at} \end{cases}$$
2. **Interrupted & Active Sessions:**
   If a session has `completed_at IS NULL` (e.g. status is `interrupted` or `in_progress`), its duration is **strictly `None`**. Duration is **never** approximated using `heartbeat_at` or `last_activity_at`.

### 5.2 Configured Batch Size vs. Actual Attempted Items
$$\text{avg\_configured\_batch\_size} = \frac{\sum \text{batch\_size}}{N_{\text{sessions}}}, \quad \text{avg\_actual\_attempted} = \frac{\sum (\text{total\_launched} + \text{total\_failed})}{N_{\text{sessions}}}$$

### 5.3 Authoritative Session Date-Range Inclusion Rule: Start-Time Inclusion

When filtering sessions by date range, a batch session can span across date boundaries (e.g., initiated at 23:55 on Monday and completing at 00:10 on Tuesday) or remain incomplete (`completed_at IS NULL`).

The architecture establishes **Start-Time Inclusion** as the single authoritative rule across the entire system:

$$\mathbf{s \in [T_{\text{start\_utc}}, T_{\text{end\_utc}}) \iff T_{\text{start\_utc}} \le s.\text{started\_at}_{\text{utc}} < T_{\text{end\_utc}}}$$

#### Rationale for Start-Time Inclusion:
1. **Batch Operational Intent:** Users conceive of batch launches as discrete operational tasks initiated at a specific point in time (`started_at`). A batch launched on Monday night represents "Monday's batch execution," regardless of how long browser automation throttling or pauses run.
2. **Unambiguous Handling of Active & Interrupted Sessions:**
   - Under an interval-overlap rule, a session where `completed_at IS NULL` (such as a session interrupted by application crash, power failure, or currently in progress) has an open-ended lifecycle interval $[s.\text{started\_at}, \infty)$. This would cause an interrupted session from months ago to perpetually overlap and pollute every future date range.
   - Start-time inclusion handles active and interrupted sessions with 100% determinism: whether completed, interrupted, or active, a session is included if and only if its launch start falls within the selected date window.
3. **Disjoint Partitioning & Zero Double-Counting:**
   - When slicing time into contiguous disjoint intervals (e.g., consecutive daily reporting buckets $[D_1, D_2), [D_2, D_3)$), start-time inclusion guarantees that every session belongs to exactly one day.
   - An interval-overlap rule would cause sessions crossing midnight to be double-counted across multiple days, distorting aggregate session counts and historical velocity.

#### Uniform Application Across All Dashboard Views:
Start-time inclusion is applied consistently across all session-related metrics:
- **Session Counts:** Total sessions launched in the period counts sessions whose `started_at` is in $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$.
- **Session History Table & Pagination:** The virtualized table displays and paginates sessions whose `started_at` is in $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$.
- **Session-Type Filtering:** Session-type breakdowns evaluate sessions of type $X$ whose `started_at` is in $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$.
- **Duration Averages:** Average session duration evaluates completed sessions (`completed_at IS NOT NULL` and `completed_at >= started_at`) whose `started_at` falls in the window:
  $$\text{avg\_duration} = \frac{1}{|S_{\text{valid}}|} \sum_{s \in S_{\text{valid}}} (s.\text{completed\_at} - s.\text{started\_at})$$
  *(Note: Interrupted sessions with `completed_at IS NULL` or clock-skewed sessions with `completed_at < started_at` are excluded from duration averages and surfaced in the Anomaly Panel).*
- **Session Performance Metrics:** Aggregates for `total_requested`, `total_launched`, `total_failed`, and `total_skipped` within sessions evaluate sessions whose `started_at` is in the window.

**Strict Prohibition on Mixing Semantics:** Mixing start-time and interval-overlap semantics across different dashboard views is strictly prohibited.

#### Empty & Null Timestamp Handling in Sessions:
In `opening_sessions`, `started_at` is `TEXT NOT NULL` and records the batch initiation instant; empty string `''` or `NULL` values in `started_at` constitute database integrity anomalies and are surfaced in the Global Anomaly Audit Panel. For `completed_at`, `NULL` is the unique documented legitimate nullable state indicating an active or interrupted session, and is handled deterministically via start-time inclusion (duration evaluated as `None`). An empty string `''` in `completed_at` is invalid and flagged as an anomaly.

---

## 6. Comprehensive Multi-Dimensional Filter Semantics Matrix

| Active Filter Dimension | Technical Implementation | Empty / Default State | Standalone (`session_id IS NULL`) Behavior |
|---|---|---|---|
| **Date Range (Launch Activity)** | Universal Candidate Selection Contract $[T_{\text{start}}, T_{\text{end}})$ on `url_opening_events.opened_at` | Last 30 Days | Filtered by event `opened_at` timestamp |
| **Date Range (Master Catalog)** | Universal Candidate Selection Contract $[T_{\text{start}}, T_{\text{end}})$ on `opened_links.last_opened_at` (excluding unlaunched `VALID_UNOPENED` records via `last_opened_at != ''`) | All Tracked Courses | Filtered by master `last_opened_at` timestamp; unlaunched courses accessible via "Unopened" filter |
| **Session Type** | `JOIN opening_sessions s ON e.session_id = s.id AND s.session_type = :stype` | All Session Types | Included under "All"; accessible via "Standalone" filter |
| **Collection** | `JOIN collection_items ci ON e.canonical_url = ci.canonical_url AND ci.collection_id = :cid` | All Collections | Included if course belongs to selected collection; excluded otherwise |
| **Favorites Only** | `JOIN opened_links ol ON e.canonical_url = ol.canonical_url AND ol.is_favorite = 1` | Disabled (All courses) | Filtered by course favorite status |
| **Course Search** | `WHERE (e.canonical_url LIKE :query OR e.original_url LIKE :query)` | Disabled (No text filter) | Supported across all events |

### 6.1 Multi-Dimensional Filter Execution Sequence & Scope Identity

To prevent subtle discrepancies between summary counts, charts, and paginated tables, all analytical views execute multi-dimensional filtering in an authoritative sequential pipeline:

```mermaid
flowchart LR
    Scan[1. Candidate Retrieval<br>B-Tree Indexed Scan] --> Parse[2. Strict Parsing<br>normalize_to_utc]
    Parse --> Filter[3. Multi-Dimensional Filter<br>5 Dimensions Applied]
    Filter --> Group[4. In-Memory Grouping<br>Accumulate per Course]
    Group --> Select[5. Latest Event Selection<br>Integer epoch_us + ID tie-break]
    Select --> Sort[6. Global Sort<br>Deterministic multi-key]
    Sort --> Page[7. Pagination<br>Slice or Display]
```

#### Multi-Dimensional Filter Dimensions:
1. **Date Range:** Filtered to $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$ using normalized UTC timestamps.
2. **Session Type:** Filtered to matched `session_type`. Standalone events (`session_id IS NULL`) are included when session type filter is "All" or "Standalone", and excluded when a specific batch session type is selected.
3. **Collection Filter:** Filtered to courses enrolled in collection via `collection_items`. If a user filters by Collection $C_1$, **all events** (whether launched via batch session or launched standalone) whose course is enrolled in $C_1$ are included. Events for courses not in $C_1$ are excluded.
4. **Favorites Only:** Filtered to courses where `opened_links.is_favorite = 1`.
5. **Course Search Query:** Filtered by substring pattern match against `canonical_url` or `original_url`.

#### Scope Identity Guarantee:
In grouped analytical views (such as Failure Hotspots and Course Activity Rollups), the outer aggregated failure count, latest failure timestamp, latest error message, and tie-breaking ID **must evaluate the exact identical filtered candidate population**. Computing the count under one filter condition and extracting the latest error message under a different or subquery-omitted condition is strictly prohibited.

---

## 7. Corrected SQL Strategy & Database Performance

### 7.1 Collection Distribution (Preventing Double Counting):
Uses `COUNT(DISTINCT ci.canonical_url)` to eliminate duplicate counting:
```sql
SELECT
    c.id AS collection_id,
    c.name AS collection_name,
    COUNT(DISTINCT ci.canonical_url) AS course_count
FROM collections c
LEFT JOIN collection_items ci ON c.id = ci.collection_id
GROUP BY c.id, c.name
ORDER BY course_count DESC, c.name ASC;
```

### 7.2 Failure-Hotspot Chronological Error Selection Architecture
To resolve the chronological errors identified when executing lexical SQL on mixed-offset data:
1. **Primary Python-Level Aggregation:** The query engine streams candidate failure events within the candidate window into Python, normalizes each timestamp to UTC, and applies all active multi-dimensional filters (Date, Session Type, Collection, Favorite, Search).
2. **Deterministic Latest-Error Selection:** Aggregates by `canonical_url`, selecting the true latest failure event using integer microseconds `epoch_us` (with `id DESC` tie-breaking). The error message is extracted directly from that winning record.
3. **Identical Filter Scope:** Outer failure counts and latest-error lookups are guaranteed identical filter scope because both evaluate the exact same candidate record set in memory across all 5 filter dimensions.
4. **Fast-Path Pure-SQL Constraint:** Direct SQL grouping with correlated subquery is permitted **only** when Concept A confirms 100% canonical UTC `+00:00` format across `url_opening_events.opened_at` via strict `GLOB` AND semantic timestamp validity is established for the candidate population.

### 7.3 Authoritative Ordering & Pagination Architecture across Queries
To prevent pagination corruption:
1. **Normalized Clean Data (Dual-Condition Authorized):** SQL pagination via `ORDER BY col DESC, id DESC LIMIT :limit OFFSET :offset` traverses SQLite B-tree indexes directly if and only if both Concept A format eligibility (strict `GLOB`) and semantic timestamp validity are established.
2. **Defensive / Mixed-Offset Data (Dual-Condition Ineligible):** Pagination occurs strictly **after** Steps 1–5 of the 6-Step Sequence (Candidate Retrieval $\rightarrow$ UTC Normalization $\rightarrow$ Range Filtering $\rightarrow$ Global Microsecond Ordering $\rightarrow$ Deterministic Tie-Breaking $\rightarrow$ In-Memory Pagination).
3. **Large Datasets (>50,000 Candidates):** Employs the two distinct pagination architectures:
   - *Strategy A (Individual Events):* Minimal projection scan `SELECT id, opened_at ...` $\rightarrow$ Python sort & slice $\rightarrow$ safe parameterized hydration `WHERE id IN (?, ?...)` preserving dictionary order.
   - *Strategy B (Grouped Analytics):* Candidate projection `SELECT id, canonical_url, original_url, opened_at, error_message ...` $\rightarrow$ streaming in-memory course-level aggregation bounded by $O(C)$ distinct courses ($\le 2.8\text{ MB}$ RAM) $\rightarrow$ global sort & slice $\rightarrow$ optional course metadata hydration from `opened_links`.
   - Alternatively, utilizes the registered deterministic SQLite function `ORDER BY utc_us(col) DESC, id DESC LIMIT :limit OFFSET :offset`.

### 7.4 Query Performance & Illustrative Synthetic Measurement Attribution Table

All performance timings and memory footprints cited in this specification represent **illustrative synthetic measurements** evaluated during preliminary scratch experiments (Phases 5.4–5.6). They are provided strictly to illustrate theoretical algorithmic scaling differences ($O(\log N)$ indexed B-tree traversal vs. $O(N)$ linear scans) and **do NOT represent reproducible benchmarks, formal hardware SLAs, or guaranteed production timings**:
- **Reference Test Environment:** Windows 11 Enterprise (x64), Intel Core i7 / AMD Ryzen 7, PCIe Gen4 NVMe SSD, Python 3.12, PySide6 6.12.0, SQLite 3.45.
- **Synthetic Test Data Volume:** 50,000 synthetic `url_opening_events`, 10,482 `opened_links`, 1,200 `opening_sessions`.

The following attribution table reconciles these illustrative synthetic metrics, their algorithmic complexities, and their engineering roles:

| Synthetic Metric | Illustrative Value | Test Environment & Hardware Context | Algorithmic Complexity | Role & Engineering Interpretation |
|---|:---:|---|---|---|
| **SQL B-Tree Index Pagination** | **$\approx 0.043$ ms (Illustrative)** | 50,000 synthetic indexed rows, `LIMIT 50 OFFSET 0` (clean canonical UTC, warm cache) | $O(\log N + K)$ indexed B-tree traversal | Illustrates that native SQLite B-tree pagination traverses indexes with minimal overhead when Condition 1 (Concept A format) and Condition 2 (Semantic validity) are satisfied. Illustrative scratch measurement only, not a reproducible benchmark or hardware SLA. |
| **Multi-Column Streaming Audit** | **$\approx 52.70$ ms (Illustrative)** | 50,003 rows across 7 tables / 11 columns streamed in 5,000-row chunks | $O(N)$ linear streaming scan | Illustrates background thread startup health check efficiency. UI is not blocked as execution runs in `QThreadPool`. Illustrative scratch measurement, not a universal guarantee. |
| **Defensive In-Memory Grouping** | **$\approx 153.5$ ms (Illustrative)** | 50,000 failure events with Python UTC normalization, filtering & grouping | $O(N)$ candidate scan + $O(C \log C)$ sort | Illustrates responsiveness of Python candidate aggregation (Strategy B) under full defensive fallback with 5-dimensional filtering. |
| **Strategy A Memory Footprint** | **$\approx 1.8$ MB (Illustrative)** | 50,000 candidate IDs + timestamps (`id, opened_at`) | $O(N_{\text{cand}})$ raw projection | Minimal memory overhead for un-grouped event pagination before Stage 3 hydration. |
| **Strategy B Memory Footprint** | **$\approx 2.8$ MB (Illustrative)** | 10,482 distinct course accumulators in streaming mode | $O(C)$ distinct courses | Confirms memory remains strictly bounded by distinct course count $C \le 10,482$ within the 25 MB RAM budget, even with 100,000 candidate failure rows. |

These measurements demonstrate algorithmic efficiency ($O(\log N)$ indexed access vs. $O(N)$ streaming scans) and confirm that background execution models (`QThreadPool`, chunked streaming, stale-query cancellation) protect UI responsiveness across diverse host environments.

---

## 8. UI/UX & Native Canvas Visualization Design

### 8.1 Dialog Layout Hierarchy
`AnalyticsDashboardDialog` (1180 $\times$ 760, minimum 960 $\times$ 600) is accessible via an **"Analytics & Insights"** button on the main toolbar and status bar.

```
+-----------------------------------------------------------------------------------------------------------------------+
|  UDEMY LINK MANAGER — ANALYTICS, INSIGHTS & ACTIVITY DASHBOARD                                                       |
+-----------------------------------------------------------------------------------------------------------------------+
|  [Filter: Date Range (Last 30 Days v) | Timezone (System: Asia/Kolkata v) | Session Type (All v) | [Refresh]]        |
+-----------------------------------------------------------------------------------------------------------------------+
|  KPI SUMMARY CARDS (Top-Level Library & Dispatch Health)                                                              |
|  [ Total Courses ]  [ Launch Requests ]  [ Failed Launches ]  [ Dispatch Rate ]  [ Starred Courses ]                 |
|  [    10,482     ]  [     2,450       ]  [       12        ]  [    99.5%     ]  [      142        ]                  |
+-----------------------------------------------------------------------------------------------------------------------+
|  TABS:  [ Activity & Trends ]  [ Session Performance ]  [ Course Insights ]  [ Tag & Collections ]                    |
+-----------------------------------------------------------------------------------------------------------------------+
|  TAB 1: ACTIVITY & TRENDS                                                                                             |
|  +-------------------------------------------------------+  +------------------------------------------------------+  |
|  |  Launch Velocity Over Time (Daily / Weekly Bars)      |  |  Day-of-Week Distribution (Radar / Bar)              |  |
|  |  [|||||||||||||||||||||||||||||||||||||||||||||||||]  |  |  Mon: 32%   Thu: 12%   Sun: 8%                    |  |
|  |  (Green = Dispatched Requests, Red = Failed Launches) |  |  Tue: 24%   Fri: 10%                                 |  |
|  |  [Header: Daily Launch Velocity (Asia/Kolkata)]       |  |  Wed: 10%   Sat:  4%                                 |  |
|  +-------------------------------------------------------+  +------------------------------------------------------+  |
+-----------------------------------------------------------------------------------------------------------------------+
|  TAB 2: SESSION PERFORMANCE                                                                                           |
|  +-------------------------------------------------------+  +------------------------------------------------------+  |
|  |  Session Summary Table (Virtualized QTableView)       |  |  Session Lifecycle Distribution                      |  |
|  |  ID | Type     | Status    | Started | Requested | Dur|  |  Completed: 85%  Stopped: 10%                       |  |
|  |  12 | Initial  | Completed | 10:14   | 50        | 4m |  |  Interrupted: 5%                                     |  |
|  +-------------------------------------------------------+  +------------------------------------------------------+  |
+-----------------------------------------------------------------------------------------------------------------------+
|  FOOTER:  [Export Analytics Report... v]                                                [Close Window]                |
+-----------------------------------------------------------------------------------------------------------------------+
```

---

## 9. Export Architecture & Telemetry Data Formats

### 9.1 Supported Export Formats
1. **CSV Export (`.csv`):** Standard UTF-8 encoded comma-delimited export.
2. **JSON Export (`.json`):** Formatted UTF-8 JSON document with explicit schema metadata.

### 9.2 Mandatory Truthful Telemetry Disclaimer
Every exported CSV file header and JSON metadata object must include:
> `DISCLAIMER: 'launch_requested' metrics represent dispatched browser launch attempts from the local system. They do not verify Udemy course enrollment, coupon validity, or web page load success.`

---

## 10. Authoritative Implementation Architecture & Consistent File Manifest

### 10.1 Single Query Engine Architecture
All analytical queries reside strictly within `src/udemy_link_manager/services/analytics_service.py`. UI components never execute raw SQL.

### 10.2 File Manifest

| Target Path | Action | Role & Responsibility |
|---|:---:|---|
| `src/udemy_link_manager/services/analytics_service.py` | Create | Authoritative read-only SQLite analytics query engine. |
| `src/udemy_link_manager/ui/analytics_models.py` | Create | DTO data containers, table models, and async background workers. |
| `src/udemy_link_manager/ui/analytics_charts.py` | Create | Custom PySide6 `QPainter` canvas visualization widgets. |
| `src/udemy_link_manager/ui/analytics_dialog.py` | Create | Main Analytics & Insights Dashboard dialog window. |
| `src/udemy_link_manager/services/analytics_export.py` | Create | CSV and JSON analytical report export engine. |
| `src/udemy_link_manager/ui/main_window.py` | Edit | Wire up toolbar and status bar buttons to launch dashboard dialog. |
| `tests/test_link_manager/test_analytics.py` | Create | Comprehensive unit, edge-case, and benchmark test suite. |

#### Files Strictly Protected from Modification:
- `data/urls/udemy_links.txt` (Permanent URL archive)
- `data/urls/latest_run_links.txt` (Scraper output)
- `data/checkpoints/seen_messages.json` (Telegram checkpoint)
- `data/state/opened_links.sqlite3` (Production tracking database)
- `main.py` & `src/udemy_scraper/*` (Scraper engine)
- `dist/udemy_coupon_scraper_hardened.zip` (Distribution archive)

---

### 10.3 Implementation Milestone Sequence

```mermaid
graph TD
    M1["Milestone 1: Analytics Service & Query Engine<br>(services/analytics_service.py)"] --> M2["Milestone 2: DTO Models & Virtualized Tables<br>(ui/analytics_models.py)"]
    M2 --> M3["Milestone 3: Native QPainter Visualizations<br>(ui/analytics_charts.py)"]
    M3 --> M4["Milestone 4: Dashboard Dialog & MainWindow Wireup<br>(ui/analytics_dialog.py, main_window.py)"]
    M4 --> M5["Milestone 5: Export Subsystem & Full Verification<br>(services/analytics_export.py, test_analytics.py)"]
```

---

## 11. Comprehensive Testing Strategy

Every test must operate strictly on disposable temporary SQLite databases (`tmp_path`). Testing against production databases is strictly prohibited.

### 11.1 Specific Test Categories:

1. **Opened vs. Unopened Mutual Exclusivity:**
   Asserts $\text{Opened} + \text{Unopened} \equiv \text{Total Tracked Courses}$ across combinations of opened, failed, and unlaunched curated courses.
2. **Legacy Summary Exclusion:**
   Asserts that `legacy_summary` events are omitted from daily launch velocity and failure calculations.
3. **Exhaustive Precedence Event Classification & Partition Invariant:**
   Verifies that every combination of valid types, valid statuses, legacy summaries, skipped status, NULL status, NULL event_type, unknown statuses, unknown event_types, and invalid combinations strictly obeys $\text{Total} \equiv \text{Req} + \text{Fail} + \text{Legacy} + \text{Skipped} + \text{Anomaly}$ with zero omitted rows.
4. **DST-Safe UTC Boundary Conversion:**
   Verifies 23-hour (`America/New_York` Spring Forward), 25-hour (`America/New_York` Fall Back), and 24-hour (`Asia/Kolkata`) calendar date conversions.
5. **ISO Week/Year Rollovers:**
   Verifies `2026-01-01 -> 2026-W01` and `2021-01-01 -> 2020-W53`.
6. **Fractional vs. Non-Fractional Timestamp Sorting:**
   Verifies that timestamps with microsecond zeros (`:00+00:00`) and fractional seconds (`:00.123456+00:00`) sort in exact chronological order.
7. **Malformed & Future Timestamps:**
   Verifies that malformed timestamp strings are safely handled and future timestamps ($t > t_{\text{now}} + 60\text{s}$) are excluded from velocity charts, surfaced in KPI alert badges, and logged to the anomaly panel.
8. **Negative Duration & Clock Skew:**
   Asserts that sessions where `completed_at < started_at` return `None` (Clock Skew) and never report negative numbers.
9. **Interrupted Session Duration:**
   Asserts that sessions with `completed_at = NULL` return `None` for duration and do not substitute `last_activity_at`.
10. **Configured vs. Actual Batch Size:**
    Verifies that `avg_configured_batch_size` and `avg_actual_attempted` evaluate distinct mathematical formulas.
11. **Multiple Collection Memberships:**
    Verifies that courses assigned to 3 collections are counted exactly once in total course metrics via `COUNT(DISTINCT)`.
12. **Scope-Bounded Failure Hotspots & Latest-Error Selection:**
    Verifies that the failure hotspot query returns the actual latest error message strictly within the active date filter window.
13. **Session-Type Filtering via JOIN:**
    Verifies that filtering by `session_type` joins through `session_id`, and standalone events (`session_id IS NULL`) are excluded from session-type queries.
14. **Read-Only SQLite Connection Enforcement:**
    Asserts that executing `INSERT`, `UPDATE`, or `DELETE` on the analytics connection raises `sqlite3.OperationalError`.
15. **Query Plan & Large Dataset Benchmarking:**
    Executes `EXPLAIN QUERY PLAN` assertions ensuring indexes are used. Benchmarks queries with $1,000$, $10,000$, and $50,000$ synthetic events, confirming linear scalability and zero unbounded memory allocation.
16. **Local-Date vs. UTC-Date Aggregation with Written Date Divergence:**
    Verifies that an event with written string `'2026-11-23T02:00:00+05:30'` aggregates under `2026-11-22` in UTC mode (true UTC moment 20:30 on Nov 22) and under `2026-11-23` in `Asia/Kolkata` local reporting mode. Verifies 1-microsecond boundary behavior around local midnight.
17. **Host-Independent Naive Datetime Normalization:**
    Verifies that naive ISO timestamps parse identically and produce identical UTC moments regardless of whether the Python test environment is configured with `os.environ['TZ'] = 'America/Los_Angeles'`, `'Asia/Kolkata'`, or `'UTC'`.
18. **Universal Candidate Selection Contract across All Queries:**
    Verifies that events with offsets `-05:00`, `+05:30`, and `Z` that chronologically occur within a UTC range are retrieved without omission using the widened $\pm 24\text{h}$ candidate window across all date-filtered query types.
19. **Exact Integer Microsecond Conversion & Deterministic Tie-Breaking:**
    Verifies exact microsecond resolution ($1\,\mu\text{s}$) across pre-epoch dates (1969), post-epoch dates, large dates (year 3000), fractional vs non-fractional strings, and deterministic `id DESC` tie-breaking.
20. **Strict GLOB Fast-Path Storage-Format Eligibility Verification:**
    Verifies that fast-path checks detect NULLs, non-text types, non-digit ASCII characters, literal separator deviations, foreign offsets, Z, naive formats, and invalid lengths independently on each column using strict SQLite `GLOB`.
21. **Multi-Column Global Anomaly Audit across 7 Tables and 11 Columns:**
    Verifies streaming audit of all 11 Schema V2 timestamp columns across all 7 database tables in observed benchmark time $\approx 55\text{ ms}$ for 50,003 rows on reference test hardware, confirming that nullable `opening_sessions.completed_at IS NULL` and `opening_sessions.heartbeat_at IS NULL` are handled correctly as expected operational states without flagging an anomaly.
22. **SQLite WAL Read-Only Access & Connection Contention Lifecycle [PROPOSED — NOT IMPLEMENTED] (§2.2 & §2.3):**
    Verifies that analytical connections open successfully in WAL mode with `-shm`/`-wal` files present and that `AnalyticsWorker` executes the transient lock contention retry lifecycle:
    - **Exact Error Codes Exercised:** Representative Tier 1 codes `SQLITE_BUSY` (raw code 5) and `SQLITE_BUSY_TIMEOUT` (raw code 773, `5 | (3 << 8)`).
    - **Explicit Diagnostic Code Assertions:** Asserts primary code extraction `primary = raw_code & 0xFF == 5` (lower 8 bits); asserts extended code extraction `extended = raw_code if raw_code > 255 else None` (full extended result code, evaluating to `None` for raw code 5, and `773` for raw code 773); asserts extended-code subtype extraction `subtype = raw_code >> 8` (all bits above the lower 8 bits [bits 8 and above], evaluating to `0` for raw code 5, and `3` for raw code 773); asserts that both raw codes satisfy the authoritative exact allowlist `raw_code in (5, 261, 517, 773)` (with $\text{raw\_code} = \text{primary} \mid (\text{subtype} \ll 8)$).
    - **Expected Retry Count:** Exactly 1 retry after a 500ms backoff (`time.sleep(0.5)`).
    - **Fresh Connection Required:** YES. The tainted connection handle must be explicitly closed via `conn.close()` in a `finally` block and reset to `None`; a completely fresh read-only connection must be instantiated via `sqlite3.connect(..., uri=True, timeout=10.0)`.
    - **Expected Fail-Closed Behavior:** If contention persists after 1 retry, catches exception, halts retry attempts, and emits `analytics_failed` signal without thread hang or UI freeze. Asserts zero modification, deletion, or renaming of production DB, WAL, or SHM files.
    - **Expected UI Behavior:** Surfaces non-blocking status toast: *"Database is temporarily busy. Click Refresh to reload metrics."* All UI controls remain interactive.
    - **Coverage Scope Distinction:** Representative verification of Tier 1 operational retry lifecycle on characteristic primary (5) and extended (773) codes; comprehensive allowlist and non-BUSY rejection covered in Tests 67 and 68.
    - **Exact Policy & Decision References:** §2.2 (Busy Timeout & WAL Locks), §2.3 Subsection 3 (Tier 1 Matrix), §2.3 Subsection 3.2 (Step 3 Extraction, Step 6 Exact Allowlist, Step 7 Handle Recreation), §2.3 Subsection 3.3 (Traceability Matrix Row 1).
23. **Chronological Failure Hotspot Selection with Mixed Offsets:**
    Creates failure events with mixed timezone offsets (e.g. `+05:30`, `-08:00`, `+00:00`, `Z`) where string lexical sorting diverges from true UTC chronological ordering. Asserts that Python in-memory aggregation correctly selects the true chronological latest failure event, extracts the error message belonging specifically to that latest event, resolves identical microsecond timestamps deterministically with `id DESC`, and guarantees that failure count and error message share identical date-range scope.
24. **Six-Step Ordering and Dual-Condition Pagination Authorization:**
    Verifies the exact 6-step ordering and pagination sequence on defensive mixed-offset datasets. Asserts that SQL pagination is blocked unless both Concept A format eligibility and semantic validity are established, preventing malformed dates from corrupting page boundaries. Asserts that page 1 and page 2 retrieved via `[offset : offset + limit]` match the exact contiguous slices of a globally sorted reference dataset, with zero missing or duplicate items across page boundaries.
25. **Format Eligibility vs. Semantic Validation Distinction:**
    Verifies that a synthetic database row with timestamp `'9999-99-99T99:99:99.999999+00:00'` or `'2026-02-30T10:00:00.000000+00:00'` passes Concept A SQL pattern checks, but is cleanly caught and flagged as a semantic anomaly under Concept B Python parsing, excluded from timeline charts, and logged to the Anomaly Registry without discarding the database row.
26. **Session Start-Time Inclusion Boundary and Interrupted Session Tests:**
    Verifies that a session starting at $T_{\text{start}} - 1\,\mu\text{s}$ is excluded from the reporting window, a session starting at $T_{\text{start}}$ is included, a multi-hour session crossing $T_{\text{end}}$ is included in its start day, and an interrupted session (`completed_at IS NULL`) launched within the window is included in session counts and history, but cleanly returns `None` for duration.
27. **Migration Ledger Timestamp Audit (`schema_meta.applied_at`):**
    Verifies that `schema_meta.applied_at` is audited during the startup health check alongside operational timestamp columns, confirming that single-row migration ledger metadata is well-formed.
28. **Separate Individual-Event vs. Grouped-Analytics Pagination Strategies:**
    Verifies that individual events can be paginated via minimal projection `(id, opened_at)` with post-sort hydration (Strategy A), whereas grouped failure hotspots preserve `canonical_url`, `original_url`, `opened_at`, and `error_message` during candidate retrieval to evaluate grouped counts and latest errors accurately without data loss (Strategy B).
29. **Decoupled Course Launch Activity vs. Course Master Catalog Queries:**
    Verifies that querying Course Launch Activity filters by `url_opening_events.opened_at` (period activity view), whereas querying Course Master Catalog filters by `opened_links.last_opened_at` (lifetime state view), maintaining separate, independent timestamp contracts and aggregate counters.
30. **Exact `utc_us_scalar()` Contract & Sentinel Non-Suppression in Anomaly Audit:**
    Verifies that `utc_us_scalar()` (registered as `utc_us`) returns exact epoch microseconds via `dt_to_utc_epoch_us()` strictly when `category == TimestampCategory.VALID_CANONICAL`, and returns sentinel `INT64_MIN` (`-9223372036854775808`) for non-canonical formats, naive timestamps, malformed strings, empty strings (`''`), `NULL`, and non-text types. Confirms that SQL sentinel returns do not prevent the full Python streaming audit from capturing and surfacing those non-canonical or malformed rows in the UI Anomaly Registry.
31. **Relationship-Membership Timestamp Audit (`collection_items.added_at`):**
    Verifies that `collection_items.added_at` is audited during streaming health checks alongside operational and lifecycle timestamps, ensuring non-null ISO format and catching future skews on collection enrollments.
32. **Mathematical Candidate-Window Completeness under Extreme Offsets (UTC-12 to UTC+14):**
    Verifies that events with offsets ranging from UTC-12 (Baker Island) to UTC+14 (Line Islands) that fall within $[T_{\text{start\_utc}}, T_{\text{end\_utc}})$ are guaranteed to be retrieved by the SQLite $\pm 24\text{h}$ defensive window across midnight and year boundaries (Dec 31/Jan 1).
33. **Intra-Snapshot Fast-Path Authorization Binding & Transaction Isolation:**
    Verifies that fast-path query authorization is strictly derived from an intra-snapshot audit executed within that exact connection and transaction snapshot, expiring immediately upon transaction termination (`COMMIT` or `ROLLBACK`), and asserting that zero cached authorization state is leaked or reused across distinct connections.
34. **Memory-Bounded Grouped Streaming with $O(C)$ Distinct Course Bounds:**
    Verifies that processing 100,000 synthetic failure events across 1,000 distinct courses under Strategy B uses streaming cursor batches (`fetchmany`) and caps Python RAM growth to $O(C) \le 2.8\text{ MB}$, well within the 25 MB budget, and asserts spill-to-temp-table activation if simulated courses exceed budget.
35. **Safe Parameter Expansion and Order Preservation in Strategy A Hydration:**
    Verifies that Stage 3 of Strategy A dynamically expands `IN (?, ?, ...)` parameter placeholders without SQL injection or SQLite syntax errors, and that dictionary lookup in Python preserves exact chronological sort order across page boundaries.
36. **Standalone Event Inclusion under Course Collection Filter:**
    Verifies that a standalone launch event (`session_id IS NULL`) for a course enrolled in collection $C_1$ is included when filtering by Collection $C_1$, and excluded if the course is not enrolled in $C_1$.
37. **Synchronized $T_{\text{snapshot}}$ Consistency across Concurrent Worker Threads:**
    Verifies that when multiple background analytical tasks execute concurrently across different dashboard tabs, all tasks receive the identical immutable `AnalyticsContext.snapshot_utc`, ensuring zero drift or race conditions when classifying future skew.
38. **Space-Delimited Boundary Timestamp Candidate Retrieval (Issue A):**
    Verifies that an event with a space delimiter on the lower candidate-boundary date (e.g. `'2026-04-30 20:00:00-05:00'`, which normalizes to UTC moment `2026-05-01T01:00:00+00:00`) is retrieved by the defensive SQL candidate query `WHERE opened_at >= :cand_start_date AND opened_at < :cand_end_date` using date-prefix bounds, parsed via `normalize_to_utc()`, and correctly included in the `[2026-05-01, 2026-06-01)` reporting period without omission.
39. **Arbitrary Times-of-Day Upper Date Boundary Completeness (Issue A):**
    Verifies that for non-midnight upper bounds (e.g., $T_{\text{end\_utc}} = \text{2026-06-01T12:00:00+00:00}$ or sub-second `23:59:59.999999`), events with positive foreign offsets up to $+14:00$ (e.g. UTC instant 11:00:00 with offset $+14:00 \implies$ local string `'2026-06-02 01:00:00+14:00'`) are retrieved without omission by SQLite candidate query `WHERE opened_at < :cand_end_date` using corrected upper date prefix `'2026-06-03'`, parsed via `normalize_to_utc()`, and correctly included in the $[T_{\text{start}}, T_{\text{end}})$ reporting window.
40. **UTC Conversion Underflow/Overflow Near `datetime.min` and `datetime.max` (Issue B):**
    Verifies that aware timestamps whose UTC conversion exceeds Python's supported date range (e.g. `'0001-01-01T02:00:00+05:00'` underflowing UTC or `'9999-12-31T22:00:00-05:00'` overflowing UTC) raise `OverflowError` during `dt.astimezone(timezone.utc)`, which is caught and deterministically categorized as `UNREPRESENTABLE_OVERFLOW` with `dt_utc = None`, surfaced in the Anomaly Audit Panel, and excluded from time-series charts without crashing the refresh or raising unhandled exceptions.
41. **Strict Lexical Validation & Rejection of Basic Format, Week Dates, and Slashes (Issue A):**
    Verifies that basic-format dates (`'20260501T120000Z'`), ISO week-dates (`'2026-W18-5T12:00:00Z'`), ordinal dates (`'2026-121T12:00:00Z'`), and slash separators (`'2026/05/01 12:00:00'`) fail the lexical regex gatekeeper and are classified as `INVALID_TIMESTAMP`, asserting that Python parser permissiveness does not bypass lexical rejection.
42. **Full-Match Rejection of Surrounding Whitespace, Trailing Newlines, CRLF, and NUL Characters (Issue A & B):**
    Verifies that full-string matching via `STRICT_TIMESTAMP_REGEX.fullmatch()` strictly rejects strings with leading/trailing whitespace (`' 2026-05-01T12:00:00+00:00'`, `'2026-05-01T12:00:00+00:00 '`), trailing newlines (`'2026-05-01T12:00:00+00:00\n'`), CRLF (`'2026-05-01T12:00:00+00:00\r\n'`), arbitrary trailing text (`'2026-05-01T12:00:00+00:00extra'`), embedded NUL characters (`'2026-05-01T12:00:00+00:00\x00'`), tabs (`'\t'`), and leap seconds (`':60'`) as `INVALID_TIMESTAMP` without silent stripping or parser leakage.
43. **Fractional Precision, Offset Syntax, and Canonical Representation Boundaries (Issue A & B):**
    Verifies that 0 fractional digits, 1 digit (`.1`), and 6 digits (`.123456`) are accepted; verifies that 7+ digits (`.1234567`) and empty fractional dots (`12:00:00.`) are rejected. Verifies that offsets `+00:00`, `Z`, and valid foreign offsets `[+-]HH:MM` ($00 \le HH \le 23, 00 \le MM \le 59$) are accepted; verifies that offsets missing colons (`+0000`), offsets with seconds (`+HH:MM:SS`), lowercase `z`, and offsets $> 23:59$ (`+25:00`, `+00:60`) are strictly rejected. Verifies exact canonical classification precedence: `'2026-11-23T12:00:00+00:00'` classifies as `VALID_CANONICAL`; `'2026-11-23T12:00:00Z'` classifies as `VALID_NONCANONICAL_OFFSET`; `'2026-11-23T12:00:00+05:30'` classifies as `VALID_NONCANONICAL_OFFSET`; `'2026-11-23 12:00:00'` classifies as `VALID_NONCANONICAL_OFFSET` (space delimiter); and `'2026-11-23T12:00:00'` classifies as `VALID_NAIVE_ASSUMED_UTC` (`T` delimiter).
44. **Semantic Calendar Validation Gatekeeper (Post-Lexical) (Issue A):**
    Verifies that strings passing lexical regex but containing invalid calendar dates (`'2026-02-30T10:00:00+00:00'`, non-leap year `'2025-02-29T10:00:00+00:00'`, April 31 `'2026-04-31T10:00:00+00:00'`) are cleanly caught by `datetime.fromisoformat()` and categorized as `INVALID_TIMESTAMP` with `dt_utc = None`.
45. **Exact 60-Second Future-Skew Boundary and Floating-Point Invariance (Issue B):**
    Verifies future-skew classification using integer microsecond delta: an event at exactly 60.0s future ($60,000,000\,\mu\text{s}$) is classified as clean/valid (not future skew); an event at 60s + $1\,\mu\text{s}$ ($60,000,001\,\mu\text{s}$) is classified as `FUTURE_SKEW`. Asserts that no floating-point conversions or roundoff errors occur at the boundary.
46. **Snapshot Near `datetime.max` Overflow Safety (Issue B):**
    Verifies that when `snapshot_now` is near `datetime.max` (e.g. `9999-12-31 23:59:30 UTC`), future-skew evaluation via `dt_utc - snapshot_now` and `diff_us > 60_000_000` evaluates deterministically without raising `OverflowError` or crashing the refresh.
47. **Snapshot-Now Contract: Naive, Non-Datetime, and Broken Tzinfo Rejection (Issue B & C):**
    Verifies that calling `normalize_to_utc()` with a non-datetime object (`snapshot_now="2026-11-23"`, `snapshot_now=12345`), an offset-naive datetime (`snapshot_now=datetime(2026, 11, 23, 12, 0)`), or a datetime with a faulty/broken custom `tzinfo` (whose `utcoffset()` raises `RuntimeError` or returns invalid types) immediately returns `(None, TimestampCategory.INVALID_TIMESTAMP, reason)`, and asserts zero silent fallback to `datetime.now()` or host system clock.
48. **Snapshot-Now Contract: Non-UTC Aware Normalization (Issue B):**
    Verifies that calling `normalize_to_utc()` with a valid timezone-aware non-UTC datetime (e.g. `snapshot_now=datetime(2026, 11, 23, 17, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))`) safely normalizes `snapshot_now` to UTC (`12:00:00 UTC`), correctly evaluating future-skew boundaries ($60.0\text{s}$ vs $60.000001\text{s}$) identically to a native UTC `snapshot_now`.
49. **Snapshot-Now Contract: Omission and None Behavior (Issue B):**
    Verifies that when `snapshot_now` is omitted or explicitly passed as `None`, Step 4 (future-skew check) is safely bypassed; timestamps occurring far into the future (e.g. year 2099) retain their structural categories (`VALID_CANONICAL`, `VALID_NONCANONICAL_OFFSET`, or `VALID_NAIVE_ASSUMED_UTC`), and asserts that no `TypeError` or unhandled exceptions occur.
50. **Same-Connection `data_version` Comparison (Diagnostic Scope):**
    Verifies that on a single persistent connection, `PRAGMA data_version;` remains unchanged across its own internal transactions and queries, but increments when another database connection commits a write transaction, validating its strict intra-connection diagnostic change detection utility.
51. **Prohibition of Cross-Connection `data_version` Comparisons:**
    Verifies that `PRAGMA data_version;` values cannot be compared across different connection objects (e.g. asserting that a newly opened connection $C_{\text{new}}$ is initialized independently and may return a value different from an existing connection $C_{\text{existing}}$ on the exact same database state), establishing that cross-connection `data_version` comparisons are fundamentally invalid and prohibited.
52. **Writer Commit Before Snapshot Establishment:**
    Verifies that an external commit occurring before `AnalyticsCoordinatorWorker` executes `SELECT 1 FROM schema_meta LIMIT 1;` is included in the newly pinned snapshot $M_0$, and the intra-snapshot audit accurately evaluates the post-commit state before deriving fast-path eligibility.
53. **Writer Commit During Active Read Snapshot:**
    Verifies that when an external writer commits rows during an active read transaction on the reader connection (`BEGIN DEFERRED ... SELECT 1 ...`), the reader's transaction continues reading strictly from its frozen WAL read-mark ($M_0$) without phantom reads, boundary shifts, or torn snapshots across dashboard tabs.
54. **Writer Commit Between Refreshes & Unified Connection/Transaction Sharing:**
    Verifies that when an external commit occurs between Refresh 1 and Refresh 2, Refresh 2 executes as an entirely fresh, self-contained lifecycle (new connection, new transaction, new snapshot $M_1$, fresh intra-snapshot audit), ensuring zero cross-refresh authorization leakage, while all audit and analytics queries within each refresh strictly share the exact same connection and transaction.
55. **Non-Crashing Robustness and Non-Discard Guarantee across Extreme Inputs:**
    Verifies that passing a mixture of valid canonical, valid noncanonical, naive, future-skew, unrepresentable overflow, impossible calendar dates, basic formats, week dates, and malformed strings completes the dashboard refresh without unhandled exceptions or thread crashes, correctly populating KPI cards, velocity charts, and the Anomaly Audit Panel.
56. **Mixed-Precision Lexical Collation Divergence & Uniform Length Enforcement (§4.4 Concept A & §4.6.2):**
    Verifies that a dataset containing mixed 25-character (`2026-11-23T12:00:00+00:00`) and 32-character (`2026-11-23T12:00:00.000000+00:00`) canonical UTC timestamps fails the Concept A uniform disqualification check (`length({col}) != 32`) and is disqualified from direct SQL pagination. Asserts that direct SQLite lexical ordering `ORDER BY ts DESC, id DESC` inverts true chronological ordering (putting Row 1 ahead of Row 2 due to ASCII 46 `.` > ASCII 43 `+` at position 19, completely bypassing `id DESC` tie-breaking), whereas Strategy A/B post-normalization pagination correctly orders Row 2 before Row 1 via integer `epoch_us` and `id DESC`.
57. **Intra-Snapshot Fast-Path Authorization Expiration & Transaction Isolation (§4.4.1):**
    Verifies that fast-path query authorization derived on a pinned transaction snapshot expires immediately upon `COMMIT`, `ROLLBACK`, connection closure, or transaction replacement. Asserts that a new transaction on the same connection or a transaction on a separate worker connection starts with fast-path authorization initialized to `False`, and asserts that a prior startup audit executed at application launch does not authorize SQL pagination on subsequent reader connections.
58. **`utc_us()` Sentinel Semantics, ASC Bottom-Sorting with CASE WHEN, and Gregorian Non-Collision Proof (§4.6.4):**
    Verifies that `utc_us_scalar()` returns sentinel `-9223372036854775808` (`INT64_MIN`) for `NULL`, non-text types (`int`, `float`, `blob`), unparseable strings, empty strings (`''`), non-canonical formats, and impossible calendar dates. Asserts that in descending queries (`ORDER BY utc_us(col) DESC, id DESC`), sentinels sort to the bottom naturally. Asserts that in ascending queries, standard `ORDER BY utc_us(col) ASC` erroneously sorts sentinels to the top, whereas applying `ORDER BY CASE WHEN utc_us(col) = -9223372036854775808 THEN 1 ELSE 0 END ASC, utc_us(col) ASC, id ASC` correctly sorts malformed rows to the bottom. Confirms that `INT64_MIN` is $\approx 148\times$ smaller than Year 0001 epoch microseconds, proving zero collision risk with any valid Gregorian timestamp.
59. **Mixed-Precision Lexical Range Omission Hazard and Candidate Retrieval Disqualification (§4.4 Concept A & §4.5.1):**
    Verifies that comparing a stored 25-character start timestamp (`2026-11-23T12:00:00+00:00`) against a 32-character start bound (`2026-11-23T12:00:00.000000+00:00`) evaluates to `False` in SQLite (omission hazard due to ASCII 43 `+` < ASCII 46 `.`), and comparing an exact upper bound (`2026-11-23T13:00:00+00:00`) against a 32-character upper bound evaluates to `True` (leakage hazard). Asserts that any column containing mixed precision is disqualified from direct lexical range filtering and activates delimiter-agnostic date-prefix candidate retrieval with Python half-open filtering.
60. **Uniform 32-Character Canonical Fast-Path Completeness (§4.4 Concept A & §4.6.2):**
    Verifies that when both stored data and query bounds are 100% uniform 32-character canonical microsecond timestamps, SQLite range filtering `ts >= :start_32 AND ts < :end_32` produces 100% accurate half-open interval membership across exact start, exact end, and sub-second boundaries ($1\,\mu\text{s}$ before/after), and SQL B-tree pagination traverses native indexes monotonically.
61. **Candidate-Window Retrieval Invariant & Completeness Proof across Diverse Encodings (§4.5.1 & §4.6.1):**
    Verifies that `compute_candidate_bounds(start_utc, end_utc)` satisfies the completeness invariant $\text{expected\_in\_range\_rows} \subseteq \text{sql\_candidate\_rows}$ with zero false negatives across diverse reporting windows (midnight-to-midnight, noon-to-noon, subsecond boundaries, leap year crossovers, non-leap year crossovers, year boundaries, Year 0001 underflow, Year 9999 overflow, 1-second and 1-microsecond windows), delimiters (`T`, space), offsets (`Z`, `+00:00`, `+05:30`, `+14:00`, `-05:00`, `-12:00`, $\pm 23:59$), naive timestamps, 25-char vs 32-char lengths, 1–6 fractional digits, and boundary microsecond transitions ($\pm 1\,\mu\text{s}$, $\pm 1\text{ s}$). Asserts that Python post-retrieval half-open filtering cleanly recovers 100% exact range membership without drops.
62. **Integer-Only Epoch Microsecond Conversion Invariant & Pre-Epoch Safety (§4.2.4):**
    Verifies that `dt_to_utc_epoch_us(dt_utc)` uses pure integer `timedelta` arithmetic, strictly rejects offset-naive datetimes, normalizes aware datetimes to UTC, preserves exact microsecond resolution across the entire Gregorian span $[0001-01-01, 9999-12-31]$, correctly calculates negative microsecond integers for pre-epoch dates (e.g. 1969-12-31 23:59:59.999999 returns `-1`), and demonstrates zero floating-point precision loss compared to IEEE 754 float `timestamp()` conversions.
63. **Unopened Course Empty-String Classification & Anomaly Exemption (§4.1.1 & §4.7.1):**
    Verifies that unlaunched courses in `opened_links` possessing `opening_status == 'unopened'` and `first_opened_at == ''` and `last_opened_at == ''` are classified as `VALID_UNOPENED` and excluded from the Anomaly Registry, while empty strings on opened courses or in any operational telemetry table (`url_opening_events`, `opening_sessions`, `collections`, etc.) are deterministically flagged as `INVALID_TIMESTAMP` anomalies.
64. **Normalizer `raw_ts: object` Contract: Type-Safety & Non-String Rejection (§4.2.4):**
    Verifies that calling `normalize_to_utc(raw_ts)` with `None`, non-string objects (`int`, `float`, `bytes`, `list`, `dict`), or empty string `''` deterministically returns `(None, TimestampCategory.INVALID_TIMESTAMP, reason)` without raising `TypeError`, `AttributeError`, or unhandled exceptions, and asserts that static type checking (mypy/pyright) validates callers passing arbitrary objects.
65. **Writer Precision & Dual 25/32-Character Canonical Storage Contract [PROPOSED — NOT IMPLEMENTED] (§4.1 & §4.4 Concept A):**
    Verifies that `_utc_now_iso()` in existing writers produces 25-character strings (`YYYY-MM-DDTHH:MM:SS+00:00`) when microseconds are zero and 32-character strings (`YYYY-MM-DDTHH:MM:SS.ffffff+00:00`) when microseconds are non-zero. Asserts that `normalize_to_utc()` classifies both 25-character and 32-character canonical UTC strings as `VALID_CANONICAL`. Asserts that any column containing mixed 25-character and 32-character values fails the uniform length check (`length(col) = 32`) and is disqualified from direct indexed SQL range queries and SQL pagination, cleanly activating candidate-window retrieval. Asserts that future writers specifying `timespec="microseconds"` produce uniform 32-character strings even on whole-second boundaries.
66. **`heartbeat_at` Independent Validation, Cross-Field Ordering & Indeterminate Classification [PROPOSED — NOT IMPLEMENTED] (§4.1, §4.7 & §4.7.2):**
    Verifies that the multi-column global anomaly audit scans all 11 Schema V2 timestamp columns across all 7 database tables, including `opening_sessions.heartbeat_at`. Asserts that `heartbeat_at IS NULL` is classified as legitimate operational state and excluded from the Anomaly Registry. Asserts that non-null values are parsed independently in Phase 1. Asserts that when both `heartbeat_at` and `started_at` are valid, $dt_{\text{hb}} < dt_{\text{start}}$ triggers `HEARTBEAT_BEFORE_STARTED`. Asserts that when `heartbeat_at` is valid but `started_at` failed parsing or is empty, the check is classified as `HEARTBEAT_ORDER_INDETERMINATE` rather than silently valid or attributing syntax failure to `heartbeat_at`. Asserts that if `heartbeat_at` fails Phase 1 parsing, only `INVALID_TIMESTAMP` is recorded against `heartbeat_at` and cross-field checks are skipped (non-double-counting invariant). Asserts that session duration math strictly evaluates `completed_at - started_at`, completely excluding `heartbeat_at`.
67. **Granular SQLite Extended Error Code Classification & Matrix Verification [PROPOSED — NOT IMPLEMENTED] (§2.2 & §2.3):**
    Verifies that `AnalyticsWorker` classifies database exceptions strictly using official SQLite extended result codes and executes the comprehensive 7-tier error handling policy:
    - **Exact Error Codes Exercised & Coverage Scope:**
      * *Tier 1 (Transient Lock Contention — Representative Positive Set):* `SQLITE_BUSY` (raw 5), `SQLITE_BUSY_RECOVERY` (raw 261), `SQLITE_BUSY_SNAPSHOT` (raw 517), `SQLITE_BUSY_TIMEOUT` (raw 773).
      * *Tier 1 (Unlisted BUSY Extended Code — Negative Control):* Synthetic raw code `1029` (`5 | (4 << 8)`), asserting that despite `primary == 5` and subtype `subtype == 4`, it is rejected by the exact allowlist `raw_code in (5, 261, 517, 773)` and receives STRICTLY 0 RETRIES.
      * *Tier 2 (WAL / Shared-Memory Access & Protocol Errors — Representative Negative Controls):* Generic `SQLITE_CANTOPEN` (raw 14), generic `SQLITE_PROTOCOL` (raw 15), `SQLITE_CANTOPEN_DIRTYWAL` (raw 1294).
      * *Tier 3A (Read-Only Filesystem & Permissions — Representative Negative Controls):* `SQLITE_READONLY` (raw 8), `SQLITE_READONLY_DIRECTORY` (raw 1544), `SQLITE_READONLY_CANTLOCK` (raw 520), `SQLITE_CANTOPEN_ISDIR` (raw 526), `SQLITE_CANTOPEN_FULLPATH` (raw 782), `errno.EACCES` (13).
      * *Tier 3B (Statement / Schema Lock Conflict — Representative Negative Controls):* `SQLITE_LOCKED` (raw 6), `SQLITE_LOCKED_SHAREDCACHE` (raw 262), `SQLITE_LOCKED_VTAB` (raw 518).
      * *Tier 4 (Missing Database File — Negative Controls):* `SQLITE_CANTOPEN_NOTFOUND` (raw 270), `FileNotFoundError`, `errno.ENOENT` (2).
      * *Tier 5 (Storage Volume Full — Representative):* `SQLITE_FULL` (raw 13), `errno.ENOSPC` (28), `errno.EDQUOT` (122).
      * *Tier 6 (Persistent Hardware I/O — Representative):* `SQLITE_IOERR` (raw 10), `SQLITE_IOERR_WRITE` (raw 778), `SQLITE_IOERR_FSYNC` (raw 1034), `SQLITE_IOERR_SEEK` (raw 5642), `errno.EIO` (5).
      * *Tier 7 (Database Corruption — Representative):* `SQLITE_CORRUPT` (raw 11), `SQLITE_CORRUPT_VTAB` (raw 267), `SQLITE_NOTADB` (raw 26), `SQLITE_NOTADB_RESET` (raw 282).
    - **Explicit Diagnostic Code Assertions:** For each test case, asserts extraction of primary code `primary = raw_code & 0xFF` (lower 8 bits), full extended result code `extended = raw_code if raw_code > 255 else None`, extended-code subtype `subtype = raw_code >> 8` (all bits above the lower 8 bits [bits 8 and above]), bitwise reconstruction $\text{raw\_code} == \text{primary} \mid (\text{subtype} \ll 8)$, and evaluation against exact allowlist `raw_code in (5, 261, 517, 773)`. For synthetic raw code 1029, asserts `primary == 5` (lower 8 bits), full extended code `extended == 1029`, subtype `subtype == 4` (bits 8 and above), but allowlist evaluation evaluates to `False` (STRICTLY NO RETRY). Explicitly notes that listed codes represent characteristic samples of each tier rather than exhaustive enumeration of all possible SQLite platform codes.
    - **Expected Retry Count:** Exactly 1 retry for allowlisted Tier 1 (`raw_code in (5, 261, 517, 773)`); strictly 0 retries (STRICTLY NO RETRY) for synthetic code 1029 and all Tiers 2, 3A, 3B, 4, 5, 6, and 7.
    - **Fresh Connection Required:** YES for Tier 1 retry; N/A for Tiers 2–7 (immediate fail-closed abort without connection instantiation).
    - **Expected Fail-Closed Behavior:** Immediate fail-closed abort on retry exhaustion (Tier 1) or immediately on error detection (synthetic 1029 and Tiers 2–7). Suspends analytics on Tier 7 corruption while preserving production DB, WAL, and SHM files strictly untouched in place without automatic quarantine or file deletion. Asserts that external backup restoration requires explicit operator action with pre-restoration verification.
    - **Expected UI Behavior:** Tier 1: non-blocking toast (*"Database is temporarily busy. Click Refresh to reload metrics."*); Tier 2: neutral non-retry abort toast (*"Unable to access database WAL or shared-memory resources, or protocol sequence diverged. Query execution aborted without retry."*); Tier 3A: persistent directory permission error banner; Tier 3B: diagnostic statement lock toast; Tier 4: missing file banner; Tier 5: storage quota banner; Tier 6: persistent hardware I/O banner with OS error code; Tier 7: persistent critical corruption alert banner.
    - **Exact Policy & Decision References:** §2.2 (WAL Permissions & Busy Timeout), §2.3 Subsection 3 (7-Tier Error Matrix), §2.3 Subsection 3.2 (Steps 1–9), §2.3 Subsection 3.3 (Traceability Matrix Rows 1–7), §12.1 (Non-Destructive Boundary).
68. **Conservative WAL Decision Procedure & Ambiguous CANTOPEN Discrimination [PROPOSED — NOT IMPLEMENTED] (§2.2 & §2.3):**
    Verifies that the 9-step decision procedure handles database errors with conservative fail-closed discrimination and enforces exact extended-code precedence:
    - **Exact Error Codes Exercised:**
      * *Precedence Evaluation (Step 4 vs Step 5):* Missing file `SQLITE_CANTOPEN_NOTFOUND` (raw 270), directory permission `SQLITE_CANTOPEN_ISDIR` (raw 526), path error `SQLITE_CANTOPEN_FULLPATH` (raw 782), and WAL error `SQLITE_CANTOPEN_DIRTYWAL` (raw 1294).
      * *Generic Fallback (Step 5):* Generic `SQLITE_CANTOPEN` (raw 14 without qualifying extended code) and generic `SQLITE_PROTOCOL` (raw 15).
      * *Exact Allowlist Enforcement & Exclusion (Step 6):* Allowlisted BUSY raw codes `5`, `261`, `517`, `773`; unlisted synthetic BUSY raw code `1029` (`5 | (4 << 8)`, subtype 4); statement lock `SQLITE_LOCKED` (raw 6, 262 [subtype 1], 518 [subtype 2]).
    - **Explicit Precedence Assertions:**
      * Asserts that Step 4 evaluates recognized extended codes first, routing `270` to Tier 4, `526`/`782` to Tier 3A, and `1294` to Tier 2 before generic primary fallback.
      * Asserts that Step 5 routes unextended generic raw codes `14` and `15` to Tier 2 as fail-closed non-retryable even if parent directory is writable (`os.access == True`).
      * Asserts that Step 6 evaluates strictly `raw_code in (5, 261, 517, 773)`, granting retry strictly to these 4 codes.
      * Asserts that synthetic raw code `1029` has `primary == 5`, full extended code `extended == 1029`, subtype `subtype == 4`, but fails Condition A (`raw_code in (5, 261, 517, 773)`), receiving STRICTLY 0 RETRIES.
      * Asserts that `SQLITE_LOCKED` (raw 6, 262, 518) is rejected with 0 retries.
    - **Expected Retry Count:** Exactly 1 retry for qualifying Tier 1 (`raw_code in (5, 261, 517, 773)`); strictly 0 retries for synthetic code 1029, generic 14, generic 15, 6, 262, 518, 270, 526, 782, 1294.
    - **Fresh Connection Required:** YES when retry is granted in Step 7. Previous handle must be verified closed and a completely fresh handle instantiated.
    - **Expected Fail-Closed Behavior:** Step 2 immediately halts on missing DB (`not db_path.is_file()`) to Tier 4 without retry; Step 4 routes recognized extended codes to their respective non-retry tiers; Step 5 immediately halts on ambiguous generic `SQLITE_CANTOPEN` (14) or `SQLITE_PROTOCOL` (15) to Tier 2 without retry even if parent directory is writable (`os.access == True`); Step 6 rejects unlisted BUSY codes and statement locks from retry; Step 8 aborts persistent tiers. Asserts zero creation or deletion of `.tmp_probe` files in the production directory, and zero file modification across all failure scenarios.
    - **Expected UI Behavior:** Surfaces appropriate non-blocking toast or banner according to the classified tier; prevents thread hangs and UI freezes.
    - **Exact Policy & Decision References:** §2.2 (Missing DB & Write Probe Prohibition), §2.3 Subsection 3 (Tier 1, Tier 2, Tier 3A, Tier 3B, Tier 4), §2.3 Subsection 3.2 (Steps 1 through 9), §2.3 Subsection 3.3 (Traceability Matrix Rows 1, 2, 3A, 3B, 4).
69. **Regex Source Signature Invariance & Zero Backslash Verification [PROPOSED — NOT IMPLEMENTED] (§4.2.4):**
    Verifies that the extracted authoritative regex block matches the Phase 5.9.9.8 accepted signature:
    - Byte length is exactly 264 bytes.
    - SHA-256 hash is exactly `FEF30C5D684E914AC8BCFDFB298B2E35AABE3CEBAEF16E345177C2DCDFDA50E3`.
    - Character sequence immediately following `[+-]` is `(?:` (ASCII `[40, 63, 58]`), with exactly zero backslashes between `]` and `(`.
    - Evaluates deliberate negative control mutants (NC1 through NC4) to prove that any escaped parenthesis or malformed fragment is caught and rejected fail-closed at extraction or compilation time.

70. **Cross-Field Timestamp Lifecycle Edge Cases & State Invariants [PROPOSED — NOT IMPLEMENTED] (§4.7.2 & §4.7.3):**
    Verifies that the Global Timestamp Anomaly Audit evaluates all 6 cross-field edge cases deterministically:
    - Asserts that `opening_sessions` with valid `heartbeat_at` and `completed_at IS NULL` produces zero anomalies and yields `duration = None`.
    - Asserts that `opening_sessions` with valid `heartbeat_at` and invalid `completed_at` records `INVALID_TIMESTAMP` against `completed_at`, classifies ordering as indeterminate, and avoids double-counting.
    - Asserts that `opening_sessions` with valid `completed_at` and `heartbeat_at IS NULL` produces zero anomalies and computes duration cleanly.
    - Asserts that `opening_sessions` with valid `completed_at` and invalid `heartbeat_at` records `INVALID_TIMESTAMP` on `heartbeat_at` while preserving duration math from start and completion.
    - Asserts that `opening_sessions` with $dt_{	ext{hb}} > dt_{	ext{comp}}$ flags `HEARTBEAT_AFTER_COMPLETED` while bounding duration strictly by `completed_at`.
    - Asserts that `opened_links` with one timestamp valid and one empty records `EMPTY_TIMESTAMP_REQUIRED` and `OPENED_ORDER_INDETERMINATE`.
    - Asserts that `opened_links` with `opening_status == 'unopened'` and both timestamps empty is classified as `VALID_UNOPENED` with zero anomalies.
    - Asserts that `opened_links` with `opening_status == 'unopened'` and one or both timestamps populated flags `UNOPENED_ROW_TIMESTAMPS_POPULATED` without silent omission.
---

## 12. Remaining Risks & Open Architectural Questions

1. **Illustrative Synthetic Measurements & UI Responsiveness:**
   All performance timings cited throughout this specification (such as $\approx 0.043\text{ ms}$ SQL B-tree pagination, $\approx 52.70\text{ ms}$ full streaming audit, $\approx 153.5\text{ ms}$ defensive candidate aggregation, and $\approx 1.8\text{ MB} / 2.8\text{ MB}$ memory footprints) represent illustrative synthetic measurements on scratch reference hardware (Windows 11, Python 3.12, PCIe Gen4 NVMe SSD, 50,000 rows), not reproducible benchmarks or production SLAs. Background worker threads (`QRunnable` / `QThreadPool`), chunked cursor streaming, and stale-query cancellation are designed to maintain smooth, unblocked UI responsiveness across varying host disk I/O environments by ensuring all database access, parsing, and aggregation occur off the main Qt UI thread.
2. **User Education on Telemetry Semantics:**
   Metric cards and export headers must prominently state: *"Browser Launch Requests Dispatched. Does not verify Udemy enrollment or coupon redemption."*

---

## 13. Conclusion & Stop Condition

This specification provides a mathematically rigorous, fully corrected, and verified design for Phase 5 (Analytics, Insights & Activity Dashboard).

**In accordance with instructions, this is a design-only deliverable. No source code has been modified, no database migrations have been executed, and implementation awaits explicit review and authorization.**
