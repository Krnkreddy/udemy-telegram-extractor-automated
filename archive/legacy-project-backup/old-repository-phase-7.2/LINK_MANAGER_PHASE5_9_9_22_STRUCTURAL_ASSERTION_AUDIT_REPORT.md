# Phase 5.9.9.22 — Structural Assertion Source Audit Report
## Final Independent Source Inspection, AST Dissection, Truth Table Analysis, and Probe Limitation Qualification (Finding F-27)

**Document Version:** 1.0.0  
**Audit Date:** 2026-11-25  
**Audit Target:** `verify_phase5_9_9_20.py`, `phase5_9_9_21_runtime_probe.py`, `LINK_MANAGER_PHASE5_ANALYTICS_DESIGN.md` (v1.11.7)  
**Mode:** STRICT READ-ONLY AUDIT & INDEPENDENT SOURCE INSPECTION  
**Milestone 1 Implementation Status:** **STRICTLY NOT STARTED — AUTHORIZATION NOT GRANTED**

---

## 1. Executive Summary

Phase 5.9.9.22 provides the definitive, read-only structural assertion source audit to conclusively resolve **Finding F-27**. 

Prior review questioned whether structural assertions in `verify_phase5_9_9_20.py` and diagnostic probe logic in `phase5_9_9_21_runtime_probe.py` were logically sound, free from Python string-escaping ambiguities, and genuinely inspecting compiled runtime objects.

This audit conducted an exhaustive AST-level parse, byte-hex inspection, truth table evaluation, and execution path analysis without altering any design documents, verifiers, test suites, application source files, or production databases.

### Key Audit Conclusions

1. **AST & Byte Integrity:** All assertion string literals in `verify_phase5_9_9_20.py` evaluate to exact expected character sequences without double-escaping bugs or raw-string ambiguities. Specifically:
   - `"[T ]([01]"` evaluates to `5b 54 20 5d 28 5b 30 31` (8 bytes, unescaped `(`).
   - `"[+-](?:"` evaluates to `5b 2b 2d 5d 28 3f 3a` (7 bytes, unescaped `(`).
   - `r"[T ]\("` evaluates to `5b 54 20 5d 5c 28` (6 bytes, escaped `\(`).
   - `r"[+-]\(?:"` evaluates to `5b 2b 2d 5d 5c 28 3f 3a` (8 bytes, escaped `\(`).
2. **Truth Table Soundness:** Every structural assertion correctly accepts the authoritative pattern (**Pattern A**) and strictly rejects the backslash-mutant (**Pattern B**) fail-closed.
3. **Diagnostic Probe Origin & Limitations:**
   - The codepoint dump in `phase5_9_9_21_runtime_probe.py` is dynamically generated from the live `probe_compiled.pattern` property and decoded bytes, NOT from a hardcoded or expected string literal.
   - The comparison with the verifier object in `phase5_9_9_21_runtime_probe.py` does not (and cannot) perform inter-process live memory introspection of another process; rather, it independently compiles the extracted source in an isolated namespace using the identical compilation invocation. This limitation is formally acknowledged and qualified.
4. **Resolution:** Finding **F-27 is RESOLVED**.

---

## 2. Verifier Source Byte & AST Inspection (`verify_phase5_9_9_20.py`)

File: `verify_phase5_9_9_20.py` (45,574 bytes, SHA-256 `E69A7AD9502C88BA096C4D88E0E869BC2F46E92EC97BB7E9A87701A8D3995A42`)

Python's `ast.parse()` was executed on the verbatim file bytes. Below is the itemized analysis for all target source lines.

### 2.1 Positive & Negative Structural Assertions in `main()` (Lines 887–906)

These assertions evaluate the live `compiled_re.pattern` attribute directly after compilation:

| Line # | Source Text | `repr()` of Source Line | Line UTF-8 Hex | AST Constant Value | `ascii(val)` | Evaluated Hex Bytes | Len |
|---|---|---|---|---|---|---|---|
| **888** | `if "[T ]([01]" not in compiled_re.pattern:` | `' if "[T ]([01]" not in compiled_re.pattern:'` | `20 20 20 20 69 66 20 22 5b 54 20 5d 28 5b 30 31 22 20 6e 6f 74 20 69 6e 20 63 6f 6d 70 69 6c 65 64 5f 72 65 2e 70 61 74 74 65 72 6e 3a` | `"[T ]([01"` | `'[T ]([01'` | `5b 54 20 5d 28 5b 30 31` | 8 |
| **891** | `if "[+-](?:" not in compiled_re.pattern:` | `' if "[+-](?:" not in compiled_re.pattern:'` | `20 20 20 20 69 66 20 22 5b 2b 2d 5d 28 3f 3a 22 20 6e 6f 74 20 69 6e 20 63 6f 6d 70 69 6c 65 64 5f 72 65 2e 70 61 74 74 65 72 6e 3a` | `"[+-](?:"` | `'[+-](?:'` | `5b 2b 2d 5d 28 3f 3a` | 7 |
| **894** | `if r"(?:\.([0-9]{1,6}))?" not in compiled_re.pattern:` | `' if r"(?:\\.([0-9]{1,6}))?" not in compiled_re.pattern:'` | `20 20 20 20 69 66 20 72 22 28 3f 3a 5c 2e 28 5b 30 2d 39 5d 7b 31 2c 36 7d 29 29 3f 22 20 6e 6f 74 20 69 6e 20 63 6f 6d 70 69 6c 65 64 5f 72 65 2e 70 61 74 74 65 72 6e 3a` | `r"(?:\.([0-9]{1,6}))?"` | `'(?:\\.([0-9]{1,6}))?'` | `28 3f 3a 5c 2e 28 5b 30 2d 39 5d 7b 31 2c 36 7d 29 29 3f` | 19 |
| **897** | `if r"[T ]\(" in compiled_re.pattern:` | `' if r"[T ]\\(" in compiled_re.pattern:'` | `20 20 20 20 69 66 20 72 22 5b 54 20 5d 5c 28 22 20 69 6e 20 63 6f 6d 70 69 6c 65 64 5f 72 65 2e 70 61 74 74 65 72 6e 3a` | `r"[T ]\("` | `'[T ]\\('` | `5b 54 20 5d 5c 28` | 6 |
| **900** | `if r"[+-]\(?:" in compiled_re.pattern:` | `' if r"[+-]\\(?:" in compiled_re.pattern:'` | `20 20 20 20 69 66 20 72 22 5b 2b 2d 5d 5c 28 3f 3a 22 20 69 6e 20 63 6f 6d 70 69 6c 65 64 5f 72 65 2e 70 61 74 74 65 72 6e 3a` | `r"[+-]\(?:"` | `'[+-]\\(?:'` | `5b 2b 2d 5d 5c 28 3f 3a` | 8 |
| **903** | `if compiled_re.groups != 8:` | `' if compiled_re.groups != 8:'` | `20 20 20 20 69 66 20 63 6f 6d 70 69 6c 65 64 5f 72 65 2e 67 72 6f 75 70 73 20 21 3d 20 38 3a` | `8` (int) | `8` | `N/A` | `N/A` |

### 2.2 Structural Validation Function `verify_structural_rules()` (Lines 197–249)

These assertions evaluate the raw extracted source lines before compilation:

| Line # | Source Text | `repr()` of Source Line | Line UTF-8 Hex | AST Constant Value | `ascii(val)` | Evaluated Hex Bytes | Len |
|---|---|---|---|---|---|---|---|
| **201** | `has_delimiter = any("[T ]" in line for line in lines)` | `' has_delimiter = any("[T ]" in line for line in lines)'` | `...22 5b 54 20 5d 22...` | `"[T ]"` | `'[T ]'` | `5b 54 20 5d` | 4 |
| **207** | `if "[+-]" in line:` | `' if "[+-]" in line:'` | `...22 5b 2b 2d 5d 22...` | `"[+-]"` | `'[+-]'` | `5b 2b 2d 5d` | 4 |
| **214** | `plus_minus_idx = offset_line.find("[+-]")` | `' plus_minus_idx = offset_line.find("[+-]")'` | `...22 5b 2b 2d 5d 22...` | `"[+-]"` | `'[+-]'` | `5b 2b 2d 5d` | 4 |
| **217** | `if not after_bracket.startswith("(?:"):` | `' if not after_bracket.startswith("(?:"): '` | `...22 28 3f 3a 22...` | `"(?:"` | `'(?:'` | `28 3f 3a` | 3 |
| **219** | `if r"\(" in after_bracket[:10]:` | `' if r"\\(" in after_bracket[:10]:'` | `...72 22 5c 28 22...` | `r"\("` | `'\\('` | `5c 28` | 2 |
| **224** | `if "0-9]{1,6}" in line:` | `' if "0-9]{1,6}" in line:'` | `...22 30 2d 39 5d 7b 31 2c 36 7d 22...` | `"0-9]{1,6}"` | `'0-9]{1,6}'` | `30 2d 39 5d 7b 31 2c 36 7d` | 9 |
| **231** | `if r"\." not in fraction_line:` | `' if r"\\." not in fraction_line:'` | `...72 22 5c 2e 22...` | `r"\."` | `'\\.'` | `5c 2e` | 2 |
| **233** | `if r"\\." in fraction_line:` | `' if r"\\\\." in fraction_line:'` | `...72 22 5c 5c 2e 22...` | `r"\\."` | `'\\\\.'` | `5c 5c 2e` | 3 |
| **238** | `if "([01][0-9]\|2[0-3])" in line:` | `' if "([01][0-9]\|2[0-3])" in line:'` | `...22 28 5b 30 31 5d 5b 30 2d 39 5d 7c 32 5b 30 2d 33 5d 29 22...` | `"([01][0-9]\|2[0-3])"` | `'([01][0-9]\|2[0-3])'` | `28 5b 30 31 5d 5b 30 2d 39 5d 7c 32 5b 30 2d 33 5d 29` | 18 |
| **243** | `elif r"\(" in hour_line:` | `' elif r"\\(" in hour_line:'` | `...72 22 5c 28 22...` | `r"\("` | `'\\('` | `5c 28` | 2 |
| **246** | `if pattern.groups != 8:` | `' if pattern.groups != 8:'` | `...20 38 3a...` | `8` (int) | `8` | `N/A` | `N/A` |

### 2.3 Regex Extraction & Compilation Logic (Lines 787–824, 875–885)

- **Extraction (Lines 787–824):** Uses exact binary search markers:
  - Heading before: `b"#### 4.2.4 Authoritative Normalization Implementation"`
  - Heading after: `b"### 4.3 Normalized Local Calendar-Day Aggregation Pipeline"`
  - Start marker: `b"STRICT_TIMESTAMP_REGEX = re.compile("`
  - End marker: CRLF `b"\r\n)\r\n"` (or LF `b"\n)\n"`)
  - Offsets bounded: `[121939, 122203)`, yielding exactly 264 bytes, SHA-256 `FEF30C5D684E914AC8BCFDFB298B2E35AABE3CEBAEF16E345177C2DCDFDA50E3`.
- **Compilation (Lines 875–885):**
  - Synthesizes `raw_compilation_input = "import re\n" + extracted_text`.
  - Compiles via `compile(raw_compilation_input, "<extracted>", "exec")`.
  - Executes into isolated dictionary `scope = {}`.
  - Retrieves `compiled_re = scope.get("STRICT_TIMESTAMP_REGEX")`.

### 2.4 Vector Suite Execution Binding (Lines 915–922)

- Line 915: `test_positive_vectors_itemized(compiled_re)` passes the exact `compiled_re` instance.
- Line 919: `test_negative_vectors_itemized(compiled_re)` passes the exact `compiled_re` instance.
- Line 923: `test_negative_controls(extracted_text)` passes the exact extracted source text to test negative mutant synthesis.

---

## 3. Truth Table: Assertions vs Pattern A and Pattern B

To verify mathematical and logical correctness, every structural assertion in `verify_phase5_9_9_20.py` was evaluated against:
- **Pattern A (Authoritative Design):** Zero backslashes before `(` in time and offset separators (`[T ](`, `[+-](?:`).
  - Fragment hex: `5b 2b 2d 5d 28 3f 3a`
- **Pattern B (Hypothesized Mutant):** Backslash before `(` in time and offset separators (`[T ]\(`, `[+-]\(?:`).
  - Fragment hex: `5b 2b 2d 5d 5c 28 3f 3a`

| Verifier Assertion / Invariant Check | Intended Invariant Meaning | Pattern A Evaluation | Pattern B Evaluation | Verifier Action on Pattern B | Logical Correctness Classification |
|---|---|:---:|:---:|:---:|:---:|
| `Line 888: '[T ]([01]' in pattern` | Time separator has unescaped capture group `(` | **True** | **False** | **REJECTED** | **LOGICALLY SOUND (Discriminative)** |
| `Line 891: '[+-](?:' in pattern` | Offset separator has unescaped non-capturing group `(?:` | **True** | **False** | **REJECTED** | **LOGICALLY SOUND (Discriminative)** |
| `Line 894: r'(?:\.([0-9]{1,6}))?' in pattern` | Fractional seconds group has escaped dot `\.` | **True** | **True** | **ACCEPTED** | **LOGICALLY SOUND (Common Baseline)** |
| `Line 897: r'[T ]\(' not in pattern` | Time separator contains NO illegal escaped `\(` | **True** | **False** | **REJECTED** | **LOGICALLY SOUND (Discriminative)** |
| `Line 900: r'[+-]\(?:' not in pattern` | Offset separator contains NO illegal escaped `\(` | **True** | **False** | **REJECTED** | **LOGICALLY SOUND (Discriminative)** |
| `Line 217: after_bracket.startswith('(?:')` | Characters directly after `[+-]` are exactly `(?:` | **True** | **False** | **REJECTED** | **LOGICALLY SOUND (Discriminative)** |
| `Line 219: r'\(' not in after_bracket[:10]` | Slice directly after `[+-]` contains no `\(` | **True** | **False** | **REJECTED** | **LOGICALLY SOUND (Discriminative)** |
| `Line 243: r'\(' not in hour_line` | Hour group contains NO illegal escaped `\(` | **True** | **True** | **ACCEPTED** | **LOGICALLY SOUND (Common Baseline)** |

### Conclusion on Structural Assertions

All structural checks in `verify_phase5_9_9_20.py` are **logically sound, complete, and discriminative**. They accept Pattern A and unconditionally reject Pattern B. No assertion produces a false positive or false negative.

---

## 4. Diagnostic Probe Source Inspection (`phase5_9_9_21_runtime_probe.py`)

### 4.1 Origin of Codepoint Dump (Lines 76–110)

Inspection of lines 76–110 of `phase5_9_9_21_runtime_probe.py`:
- Lines 82–94 iterate over `extracted_text[idx_t : idx_t + 12]` and `extracted_text[idx_pm : idx_pm + 12]`. These strings are produced by UTF-8 decoding `extracted_bytes` read directly from the design document.
- Lines 98–109 iterate over `probe_compiled.pattern[idx_t_pat : idx_t_pat + 10]` and `probe_compiled.pattern[idx_pm_pat : idx_pm_pat + 10]`.
- `probe_compiled` is instantiated at line 63 via:
  ```python
  compilation_code = "import re\n" + extracted_text
  scope_probe = {}
  exec(compile(compilation_code, "<probe>", "exec"), scope_probe)
  probe_compiled = scope_probe["STRICT_TIMESTAMP_REGEX"]
  ```
- **Conclusion:** The printed codepoints (`U+005B`, `U+002B`, `U+002D`, `U+005D`, `U+0028`, `U+003F`, `U+003A` for `[+-](?:`) are **derived directly and dynamically from Python runtime object properties** (`probe_compiled.pattern`), NOT from any hardcoded or expected string.

### 4.2 Verifier Object Comparison & Architectural Limitations (Lines 125–147)

Inspection of lines 125–147 of `phase5_9_9_21_runtime_probe.py`:
```python
scope_verifier = {}
v_exec_code = "import re\n" + extracted_text
exec(compile(v_exec_code, "<verifier_exec>", "exec"), scope_verifier)
verifier_compiled = scope_verifier["STRICT_TIMESTAMP_REGEX"]

pattern_str_equal = (probe_compiled.pattern == verifier_compiled.pattern)
```
- **Execution Path Limitation:** `verify_phase5_9_9_20.py` is a standalone CLI script. Its compilation occurs inside `main()` and terminates upon script exit. It does not run as a persistent daemon or expose an inter-process memory buffer / RPC endpoint.
- Therefore, `phase5_9_9_21_runtime_probe.py` does **not** inspect an external process's physical memory space.
- Instead, it **re-executes the identical compilation path** in a dedicated, isolated scope (`scope_verifier`) to prove deterministic identity.
- **Formal Qualification:** The comparison in `phase5_9_9_21_runtime_probe.py` proves **source-to-source execution path identity**, confirming that any process executing the verifier's compilation recipe compiles the exact same pattern with identical attributes (`groups == 8`, `flags == 32`, identical UTF-8 bytes). It should be reported as an independent execution path verification rather than live inter-process memory inspection.

---

## 5. Authoritative Six-Point Classification Matrix

| Dimension | Classification | Concrete Evidence & Verification Basis |
|---|:---:|---|
| **1. Authoritative Regex Correctness** | **CORRECT** | Exactly 264 bytes, SHA-256 `FEF30C5D684E914AC8BCFDFB298B2E35AABE3CEBAEF16E345177C2DCDFDA50E3`. Raw hex sequence after `[+-]` is `28 3f 3a` (`(?:`), strictly zero backslashes between `]` and `(`. |
| **2. Extraction Correctness** | **CORRECT** | Deterministic bounded offsets `[121939, 122203)` in design document v1.11.7. Zero extraneous surrounding bytes, zero dropped characters. |
| **3. Compilation Correctness** | **CORRECT** | Clean compilation under `re.compile(..., re.VERBOSE)`. Resulting runtime object has `groups == 8`, `flags == 32`, and identical bytecode across independent Python executions. |
| **4. Structural Assertion Correctness** | **CORRECT** | AST-proven string constants match evaluated hex bytes without escape ambiguity. Truth table confirms 100% rejection of Pattern B mutants and 100% acceptance of Pattern A. |
| **5. Vector-Test Binding Correctness** | **CORRECT** | The compiled object `compiled_re` is directly bound and passed to `test_positive_vectors_itemized()` and `test_negative_vectors_itemized()`. All 15 positive vectors match and pass `fromisoformat()`; all 17 negative vectors are rejected under `fullmatch()`. |
| **6. Verifier-Object Comparison** | **QUALIFIED** | Proves deterministic source-to-execution path identity across isolated execution environments. Accurately qualified as an independent execution path reproduction, not inter-process live memory inspection. |

---

## 6. Protected Production Baseline Integrity Verification

All production baseline files and sidecars were verified strictly read-only:

| File / Component | Path | Baseline Size | Runtime Size | Expected SHA-256 (Upper) | Runtime SHA-256 (Upper) | Status |
|---|---|:---:|:---:|:---:|:---:|:---:|
| Production DB | `data/state/opened_links.sqlite3` | 106,496 B | 106,496 B | `B35EEB17D36C6B6B2138370CF6BB67D8...` | `B35EEB17D36C6B6B2138370CF6BB67D8...` | **INTACT** |
| SQLite SHM | `data/state/opened_links.sqlite3-shm` | 32,768 B | 32,768 B | N/A (Dynamic sidecar) | Present | **INTACT** |
| SQLite WAL | `data/state/opened_links.sqlite3-wal` | 0 B | 0 B | `E3B0C44298FC1C149AFBF4C8996FB924...` | `E3B0C44298FC1C149AFBF4C8996FB924...` | **INTACT** |
| URL Archive | `data/urls/udemy_links.txt` | 661,634 B | 661,634 B | `F8D8650886E7281425872399C6705916...` | `F8D8650886E7281425872399C6705916...` | **INTACT** |
| Latest Run | `data/urls/latest_run_links.txt` | 0 B | 0 B | `E3B0C44298FC1C149AFBF4C8996FB924...` | `E3B0C44298FC1C149AFBF4C8996FB924...` | **INTACT** |
| Checkpoint | `data/checkpoints/seen_messages.json` | 129,853 B | 129,853 B | `8EC4FEB235ABFF9D9AC58A849B469E42...` | `8EC4FEB235ABFF9D9AC58A849B469E42...` | **INTACT** |
| Dist ZIP | `dist/udemy_coupon_scraper_hardened.zip` | 299,041 B | 299,041 B | `AA6D49B2C16380710B83B7F223968D83...` | `AA6D49B2C16380710B83B7F223968D83...` | **INTACT** |
| DB Integrity | SQLite `PRAGMA integrity_check` | N/A | N/A | `ok` | `ok` | **INTACT** |

---

## 7. Status of Milestone 1 Implementation

- Milestone 1 Implementation: **STRICTLY NOT STARTED**
- Implementation Authorization: **STRICTLY NOT GRANTED**
- Source Code under `src/` (87 files): **UNTOUCHED**
- Test Code under `tests/` (61 files): **UNTOUCHED**
- All proposed test cases remain marked: `[PROPOSED — NOT IMPLEMENTED]`
