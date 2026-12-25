# F-12: Temporary marker compatibility

## Design clarification for the F-12 correction brief

| Item | Value |
|---|---|
| Component | Phase 7.3, C2.2.3-B, Telegram authentication service |
| Date | 23 December 2026 |
| Clarifies | `PHASE7_3_C2_2_3_B_F12_RATE_LIMIT_RACE_CORRECTION_DESIGN_AND_AUTHORIZATION_BRIEF.md`, SHA-256 `97996C974FAC939FEAF426DFAF753892DE6B5D833A62A1A25F7DC980AFB0B586` ("the brief") |
| Status | Design only. **Implementation is NOT authorized.** F-12 remains open |
| Decision | **Acceptable only with an explicit documented limitation** (section 6) |
| Recommendation | Keep the marker design, with the amendments in section 8 |

## 1. Scope and authority boundary

The brief proposes a marker that equals 0 but counts as true. This document examines whether that difference can cause harm, whether another design is better and how to test the marker against Telethon's real setter.

Only reading and this one new file were allowed. No source, test, existing report or `PROJECT_CONTEXT.md` was changed, and the brief was not edited. Nothing was implemented, prototyped or tested. No credentials, `.env`, DPAPI data or session files were opened, and no Telegram or network connection was made.

### How statements are labeled

| Label | Meaning |
|---|---|
| **Source** | Read directly in the listed file and line |
| **Python** | A rule of the Python language, not run for this task |
| **Checked earlier** | Run once with plain Python 3.12.3 on Linux while the brief was written, without project code or Telethon |
| **Assumption** | Not proven |

## 2. Evidence and inspected locations

| File | SHA-256 | Lines |
|---|---|---|
| `src/udemy_common/telegram_auth_service.py` ("service") | `122849638F38FA578AC07BA86BCF1CC22D8003AF7EEABD02A62702666723A6B9` | 647-752, 958-1119 |
| `tests/test_phase7_3_component2_2_3_b_auth_service.py` ("test file") | `A219973500D64AF0471D1C9847F70D3C31400CDBDC4462015D36B5C0D3E50139` | 62-87, 155-217, 778, 1812-1891 |
| `PHASE7_3_C2_2_3_B_CORRECTION_IMPLEMENTATION_REPORT.md` | `7A984A969102DCA6860FA5C6CA929A61B24B7FDEDAF9375816991F4DD716C937` | 71-73, 301-339 |
| `PHASE7_3_C2_2_3_B_PRIORITY_DEFECT_CORRECTION_DESIGN_REPORT.md` | `A90F7D61CA7EA52F7ADB0CC6FEC8AAFEF8C02A445ABD77DD7C56170260DEAD02` | 65, 83, 112-116 |
| Telethon 1.45.0 `client/telegrambaseclient.py` | `A25DE6B17FACBDF6888F4C12AAE8D0D9A5AAAA45D7219EBF7399F4523FB9814E` | 167-173, 314, 487-494, 946-969 |
| Telethon 1.45.0 `client/users.py` | `4182BD73D1A919F1F90F72C20C5931EAB29372560467AA9D7B4DC84FD7CC8BA7` | 18-57, 105-125 |
| Telethon 1.45.0 `client/account.py` | `6BD65964CD49C7436F90EDBC792BC70B9883B1E3FD2D03D70B6E23AA9DAD54CC` | 15-107 |

The two design reports were read in saved copies. The Telethon files come from an existing Linux copy. Their hashes match the file list inside that Telethon 1.45.0 package. The files installed on Windows were not opened.

**Project search.** All folders except `.git` were searched for `flood_sleep` in files whose names contain `.py`, `.md`, `.toml`, `.ps1`, `.bat`, `.cfg` or `.ini`. The filter kept `.env` and session files out of the search. 527 text files were read. 208 files were skipped because they are not text; this includes compiled Python files.

## 3. Truthiness compatibility

### 3.1 Every project reference

| Location | Use | Tests truthiness? |
|---|---|---|
| Service 702, 714, 717, 719, 726, 727 | The code that F-12 corrects: existence check, read, write and comparison with `== 0` | No |
| Service 710, 740 | Descriptions | No |
| Service 1070 | `logout()` writes 0 on its private client | No |
| Test file 79, 87 | Checks that the registry is empty. This tests the registry, not the setting | No |
| Test file 170, 203, 1856, 1872, 1885 | Fake client: writes and records | No |
| Test file 778, 1837, 1842, 1865, 1880, 1891 | Compared with `==` | No |
| Test file 1847, 1915 | The per-request argument, not the property | No |
| Correction report, design report and the brief | Text and code excerpts | No |

**Source: no project code tests the truthiness of the setting.** No other file in the search mentions it, including the scraper and the Link Manager. The service has no application callers yet.

**Assumption:** no code builds the property name at run time. A text search cannot rule that out completely.

### 3.2 Documented contract

| Text | What it says |
|---|---|
| Service 739-741 | The setting "is 0 during the probe", and the client should not run other requests at the same time |
| Service 706-713 | The setting is changed and put back |
| Correction report 71 | The setting is lowered to 0 and restored |
| Design report 112-116 | It is set to 0 for the request. The client should be idle |

No text promises that the value behaves like an ordinary integer 0, and none mentions truthiness. However, a reader may reasonably take "is 0" to mean exactly that. **The current description would be incomplete for the marker and has to be amended.**

### 3.3 Telethon 1.45.0

| Location | Use | Effect of the marker |
|---|---|---|
| `telegrambaseclient.py` 494 | `min(value or 0, 24 * 60 * 60)` in the setter | **The only truthiness test of the value.** The marker needs to count as true here |
| `telegrambaseclient.py` 489 | The getter returns the stored object unchanged | None |
| `telegrambaseclient.py` 314 | The constructor uses the setter | None. The marker is not used at construction |
| `users.py` 37-38 | `is None` applies to the per-request argument. The property is then read | None |
| `users.py` 52 | `diff <= flood_sleep_threshold`, reached only for more than 3 seconds | Same as 0: raised |
| `users.py` 121 | `e.seconds <= self.flood_sleep_threshold`, after 0 seconds was raised to 1 | Same as 0: raised |
| `users.py` 53, 122 | Log messages contain the waiting time, not the setting | None |
| `account.py` 93-107 | The takeout wrapper passes reads and writes on to the real client | See section 3.6 |

**Source: Telethon does not test the property's truthiness anywhere else.**

### 3.4 Does the marker stay the same object?

Yes, under the exact 1.45.0 source:

1. `value or 0` returns `value` itself if it counts as true. *(Python)*
2. `min(marker, 86400)` returns the marker object itself, because it is smaller. *(Python, checked earlier)*
3. The setter stores that object and the getter returns it. *(Source)*

The marker remains a subclass of `int`. Every value that counts as **false** is replaced by the plain `0` written in the setter. This is central to the comparison in section 4.

### 3.5 Other kinds of use

| Use during a check | Marker compared with a plain 0 | Basis |
|---|---|---|
| `== 0`, `<`, `<=`, sorting, hash | Same | Python. `==` and `<=` checked earlier |
| `if setting:`, `not setting`, `bool(setting)`, `any()` | **Different: counts as true** | Python |
| `setting or default` | **Different: returns the marker, not the default** | Python |
| `setting is None` | Same | Python |
| `setting is 0` | Different, but already invalid style for numbers | Python |
| Arithmetic, `int(setting)` | Same. The result is an ordinary number | Python |
| `isinstance(setting, int)` | Same | Python |
| `type(setting) is int` | **Different: false** | Python |
| `str`, `repr`, log formatting, JSON | Same: `0` | Python. `repr` and JSON checked earlier |
| `pickle`, `copy` | Creates another object of the private class. A copy is not recognized as the marker | Python |

No project or Telethon code was found that depends on any of the different rows.

**What could go wrong for a future caller:** code such as `if client.flood_sleep_threshold:` during a check would conclude that Telethon may wait, although it will not. The request itself still behaves correctly.

**How long it lasts:** normally until the last check ends. If a caller reads the marker during a check and writes it back **after** the check, it stays until the next change. It then still works as 0 but counts as true.

### 3.6 Additional finding: takeout wrapper

Telethon's `client.takeout()` returns a wrapper around the same client (`account.py` 15-107). The wrapper has its own `id()`, but both share one setting. Neither the current code nor the brief's registry recognizes them as the same client.

If one check runs through the wrapper, a second overlapping check runs through the client and the first ends first:

| Design | Setting afterwards |
|---|---|
| Current code | 60 restored, although it is restored before the second check has ended |
| Brief's design | The second check restores the first check's marker. **60 is lost and the setting stays at 0** |

So for this one case the brief's design would be worse than today. **No project Python file uses takeout**, so this is not supported usage now. It should be documented (section 8). Supporting it would need a small extension: a new check that finds another active marker joins that group instead of starting its own.

## 4. Alternatives

A design must pass two traces, each starting at 60:

- **A:** check 1 starts, the caller sets 7, check 2 starts, both end. Expected: 7.
- **B:** a check starts, the caller sets 0, the check ends. Expected: 0.

### 4.1 Comparison

| # | Design | Trace A | Trace B | Main cost |
|---|---|---|---|---|
| 1 | **Truthy zero marker** (the brief) | **Pass.** Check 2 finds 7, which is not the marker, and saves it. At the end the marker is present, so 7 is restored | **Pass.** The caller's 0 is not the marker, so it stays | Counts as true during a check |
| 2 | Marker that always counts as false | **Fail** | **Fail** | Telethon replaces it with a plain 0. Not possible through the setter |
| 3 | Marker that counts as true only while it is written, then as false | **Pass**, as 1 | **Pass**, as 1 | Its truth value changes over time, and writing back a value read during a check breaks (4.2) |
| 4 | Private number other than 0, such as -1 or 0.5 | **Pass**, as 1, if recognized by identity | **Pass**, as 1 | No longer equal to 0. Breaks the documented "is 0" and three existing assertions (778, 1865, 1880) |
| 5 | Save again on entry, plain 0 | Pass for 7, fail for 0 | **Fail.** Both zeros are the same | Incomplete |
| 6 | Lock around each check, plain 0 | Pass: check 2 starts after check 1 ended and kept 7 | **Fail.** The lock does not reveal who wrote 0 | Incomplete, adds waiting |
| 7 | Callers must use a service method to change the setting | Pass only if everyone uses it | Pass only if everyone uses it | A direct write to the property still fails as today. New public interface |
| 8 | Do not change the property at all | Pass | Pass | Not possible without private Telethon code (4.3) |

### 4.2 Designs that keep ordinary zero truthiness

**Design 2 cannot work.** The setter returns the same plain 0 for every value that counts as false. After that, nothing distinguishes the service's 0 from the caller's.

**Design 3 is possible and is the strongest alternative.** The marker counts as true only during the assignment and is then switched to false. It solves both conditions and looks like an ordinary 0 in an `if`. But it has a cost when a caller saves the setting and restores it later while the same check is still running:

| Step | Design 1 | Design 3 |
|---|---|---|
| Check starts with 60 saved | Marker | Marker |
| Caller reads the setting to keep it, then sets 5 | Holds the marker | Holds the marker |
| Caller writes the kept value back | Marker is stored, meaning "unchanged" | Telethon stores a plain 0, meaning "the caller wants 0" |
| Check ends | **60 restored** | **0 remains, 60 is lost** |

The current code restores 60 here. Design 3 would therefore introduce a new way to lose the caller's setting, which is exactly what F-12 is about. In return it avoids a difference that no known code notices. An object whose truth value changes over time is also harder to understand and test.

**Design 4** has consistent truthiness for its own value, but the caller sees a number other than 0. That is a larger visible change than design 1.

### 4.3 Leaving the public property alone

| Way | Why it is not suitable |
|---|---|
| Per-request `flood_sleep_threshold` | Accepted but ignored (`users.py` 29-30). Even the internal function reads the property again (line 121) |
| Stand-in object passed to Telethon's `_call()` | Private method with a replaced `self` |
| Writing `_flood_sleep_threshold` directly | Private attribute. It would still need a marker |
| Changing the client's class at run time | Changes an object the service does not own, and depends on how Telethon builds the class |
| Separate client for the check | Would need its own access to the same session, which breaks the rule of one client per session |
| Let Telethon wait and rely on the time limit | Rate limits would again be reported as `timeout` or as a delayed success. That is defect F-3, already corrected |

**No way was found that avoids the property and uses only Telethon's public interface.**

### 4.4 Result

Designs 1, 3 and 4 handle both conditions without private Telethon code. Design 1 keeps the value equal to 0, handles a caller's save and restore during a check, and needs the least new behavior. **It remains the best option.**

## 5. Setter regression test specification

Not implemented and not run. Names are proposals.

### 5.1 Setup

- Location: class `TestRateLimitsOfACallerClient`, using the existing `telethon_client` fixture (test file line 1818).
- The fixture builds a real `TelegramClient` with a synthetic session in a temporary folder and synthetic credentials. `connect()` is never called. The existing automatic fixture also makes any connection attempt fail (lines 62-69).
- No fake client and no replaced property: the values go through Telethon's own setter and getter.
- The test sends no request and starts no health check. It tests the setter only.

### 5.2 S1: `test_telethons_setter_keeps_the_marker` (1 case)

| Step | Action | Expected |
|---|---|---|
| 1 | Create the marker and assign it to `client.flood_sleep_threshold` | No error |
| 2 | Read the property | `is marker`: the same object |
| 3 | Compare the value read with 0 | `== 0` is true |
| 4 | Check its type | `isinstance(value, int)` is true |
| 5 | Check its truthiness | `bool(value) is True`, as intended |
| 6 | Read the property again | Still `is marker`: the getter does not create new objects |
| 7 | Assign 45 and read it | 45: the marker does not block later writes |

### 5.3 S2: `test_a_callers_zero_is_not_the_marker` (2 cases: `0` and `None`)

| Step | Action | Expected |
|---|---|---|
| 1 | Assign the marker | The property `is marker` |
| 2 | Assign the caller's value, `0` or `None` | No error |
| 3 | Read the property | `is not marker` |
| 4 | Compare with 0 | `== 0` is true: equal in value, different in identity |
| 5 | Check its truthiness | `bool(value) is False` |

Together, S1 and S2 show that value comparison cannot tell the two zeros apart and identity can.

### 5.4 Which Telethon changes would be detected

| Possible future change | Failing step |
|---|---|
| Setter uses `int(value or 0)` or `float(value or 0)` | S1 step 2: a new object is stored |
| Setter uses `max(0, value or 0)` | S1 step 2: `max` returns the first of two equal values, the plain 0 |
| Setter copies the value or allows only exact `int` | S1 step 1 or 2 |
| Getter converts the value | S1 step 2 or 6 |
| Property removed and values rejected | S1 step 1 |
| Setter uses `0 if value is None else value` | **None, and correctly so.** The marker still works. Only its truthiness would no longer be needed |

**Proof that the test can fail.** In the temporary workspace copy only, replace the property with versions using `int(value or 0)`, `max(0, value or 0)` and a converting getter. Each must make S1 fail. This is an addition to section 7.8 of the brief.

The test should not require version 1.45.0, because it is meant to run after updates. The Telethon version is recorded with every verification run.

S1 and S2 test the setter alone. R1 in the brief still tests the marker during a real health check. Both are needed.

## 6. Compatibility decision

> **Acceptable only with an explicit documented limitation.**

**Why it is acceptable**

- No project code tests the setting's truthiness. *(Source)*
- Telethon tests it in one place, where the marker is meant to count as true. *(Source)*
- All of Telethon's rate-limit decisions use `<=`, where the marker acts exactly like 0. *(Source)*
- The difference is normally limited to the time of a check, when the client should be idle anyway. *(Source: service 739-741)*

**Why it needs a documented limitation**

- The current description says "is 0", and future integration code could reasonably write `if client.flood_sleep_threshold:`.
- Such a mistake would be silent, and no existing test would show it.

**Why it is not unacceptable:** no supported use was found that breaks, and each alternative has a larger cost or does not correct F-12.

### Remaining uncertainty

1. Future application code does not exist yet and could not be checked. The integration design must follow the documented rule.
2. Access to the property through a name built at run time cannot be excluded by a text search.
3. The Telethon files installed on Windows were not compared. The recorded Windows run used version 1.45.0. S1, S2 and R1 will test the installed version when they run there.
4. `requirements.txt` does not fix the Telethon version. S1 is designed to catch a relevant change, but only when the tests are run.
5. No statement here about test results has been confirmed by a run.

## 7. Final recommendation

1. Keep the truthy zero marker, recognized by identity.
2. Document the limitation in the function description, using the wording in section 8.
3. Add tests S1 and S2.
4. Document that checks through a takeout wrapper are not supported.
5. Do not add a lock, a new public method or private Telethon access.

## 8. Amendments required to the brief

The brief was not edited. If the operator accepts this clarification, these points take precedence over it:

| # | Section of the brief | Amendment |
|---|---|---|
| 1 | 5, approaches | Add design 3 from this document, considered and not chosen |
| 2 | 6.4, Telethon behavior | Add: Telethon tests the value's truthiness only in its setter |
| 3 | 6.6, limits | Add: during a check the setting equals 0 but counts as true. Compare it with a number and do not test its truth |
| 4 | 6.6, limits | Add: overlapping checks through both a client and its takeout wrapper are not supported (section 3.6) |
| 5 | 6.6 item 3 | Add: a marker written back after a check works as 0 but still counts as true until the next change |
| 6 | 7.5 and 7.7 | Add S1 (1 case) and S2 (2 cases). New cases: 26 instead of 23. Planned totals: 220 focused and 1092 in the full suite |
| 7 | 7.8 | Add the three changed properties from section 5.4 |
| 8 | 8, criterion 1 | S1 and S2 also fail on the unchanged service, but only because the marker does not exist there. The changed properties are the real proof |
| 9 | 8 | Add a criterion: the function description contains the limitation |
| 10 | 11 | The approval must name both documents |

**Proposed wording for the description of `probe_client_health()`**, for approval and not yet applied:

> During the probe, the client's `flood_sleep_threshold` equals 0. It is a private marker that counts as true, so compare it with a number and do not test its truth. A value set by the caller meanwhile is kept, including 0, if it is set on the client's own event loop. Overlapping probes through both a client and its takeout wrapper are not supported.

The code sketch in section 6.3 of the brief does not change.

## 9. Authorization statement

**Implementation remains NOT authorized.** Neither this document nor the brief allows changes to source or tests, test runs, a Windows run, publication, application integration, C2.2.3-C, Telegram access, access to credentials or session files, or fixes for F-4, F-5, F-6 or the `_UNCLOSED` observation.

F-12 remains open. Work may start only after explicit written approval from the operator that names the accepted design, including the amendments in section 8.
