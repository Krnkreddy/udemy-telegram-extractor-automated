# F-12: Rate-limit setting lost during a health check

## Correction design and implementation authorization brief

| Item | Value |
|---|---|
| Component | Phase 7.3, C2.2.3-B, Telegram authentication service |
| Date | 23 December 2026 |
| Document status | Design only. **Implementation is NOT authorized by this document** |
| Finding status | F-12 is **OPEN**. Nothing has been fixed, tested or verified for it |
| Recommended design | Mark the service's own temporary 0 so that it can be told apart from any value the caller sets, and save the caller's value again whenever another check starts (section 6) |

## 1. Purpose and authority boundary

This document explains why F-12 happens, recommends one correction, specifies the regression tests and lists what must be approved before any work starts.

The task allowed reading the source and tests and creating this one file. It did not allow changes to source, tests, fixtures, existing reports or `PROJECT_CONTEXT.md`, running tests, prototyping in the project, any Git write, any Telegram or network connection, or any access to `.env`, credentials, DPAPI data or session files.

Not covered: F-4, F-5, F-6, the separate `_UNCLOSED` thread observation, application integration and C2.2.3-C.

### What was inspected

| File | SHA-256 |
|---|---|
| `src/udemy_common/telegram_auth_service.py` | `122849638F38FA578AC07BA86BCF1CC22D8003AF7EEABD02A62702666723A6B9` |
| `tests/test_phase7_3_component2_2_3_b_auth_service.py` | `A219973500D64AF0471D1C9847F70D3C31400CDBDC4462015D36B5C0D3E50139` |

Both are the versions accepted on 22 December 2026. "Service" and "test file" below mean these two files. `src/udemy_scraper/scanner.py` and `src/udemy_scraper/telegram_client.py` were searched for rate-limit handling and concurrency.

Telethon's behavior was read from an existing copy of the Telethon 1.45.0 package in the Linux workspace, not from the Windows installation. The recorded Windows run used the same version number:

| Telethon 1.45.0 file | SHA-256 |
|---|---|
| `client/users.py` | `4182BD73D1A919F1F90F72C20C5931EAB29372560467AA9D7B4DC84FD7CC8BA7` |
| `client/telegrambaseclient.py` | `A25DE6B17FACBDF6888F4C12AAE8D0D9A5AAAA45D7219EBF7399F4523FB9814E` |

## 2. Defect summary

`flood_sleep_threshold` tells Telethon how many seconds it may silently wait when Telegram limits requests. A health check sets it to 0 so that rate limits are reported at once, and restores it afterwards. If the caller changes the setting during a check, that change can be lost in two conditions.

| Condition | What happens | Overlap needed? |
|---|---|---|
| A | The caller changes the setting while one check runs. A second check of the same client then starts before the first ends. The caller's value is overwritten without being saved | Yes |
| B | The caller sets exactly 0 while a check runs. The service takes it for its own 0 and restores the old value | No |

**Location, reconfirmed:** `_flood_waits_raised()` is at service lines 705-727. Its registry `_FLOOD_SLEEP_SUSPENDED` is at line 702. The earlier reference to lines 717-727 is still correct for the part that contains the defect.

**Severity:** P2, as rated by Codex for the original finding (Condition A). Condition B was subsequently confirmed as a related manifestation of the same defect; it was not separately rated by Codex.

**Effect:** the client silently continues with an earlier setting. There is no recorded effect on sessions, sign-in or files. No application code uses the service yet.

## 3. Current implementation trace

### 3.1 Every use of the setting in the service

| Line | Action |
|---|---|
| 714-716 | If the client has no such setting, nothing is changed |
| 717 | The first check reads and saves the value. `setdefault` returns the existing entry for later checks, so their reading is discarded |
| 718 | The number of running checks goes up by one |
| 719 | The setting becomes 0 |
| 721 | The request runs |
| 723-725 | The number goes down. The last check removes the entry |
| 726-727 | If the setting equals 0, the saved value is restored. Otherwise the current value is kept |
| 748-749 | The only place that uses `_flood_waits_raised()`: `probe_client_health()`, around one request with a time limit |
| 1070 | `logout()` sets 0 on its own private client and never restores it. That client is disconnected afterwards and never handed out, so F-12 does not apply |

### 3.2 Assumptions in the restoration logic

1. The value saved by the first check stays the caller's value until the last check ends. Condition A breaks this.
2. A value of 0 at the end was written by the service. Condition B breaks this.

The code does not distinguish "unchanged" from "the caller set 0". Line 726 compares values only.

### 3.3 How checks can overlap

`probe_client_health()` waits at line 749. During that wait the event loop can run other tasks, including a second `check_health(client=...)` on the same client. Three existing facts show that this is intended to work:

- The function's own description covers overlapping checks (lines 711-712).
- `check_health(client=...)` leaves locking to the caller and takes no lock (lines 1026-1030).
- An existing test runs three checks at once (test file line 1867).

The client from `authenticated_client()` can also be checked this way inside its block, because `lease.client` is handed to the caller. The client opened by `check_health()` without an argument is private, so callers cannot reach it.

### 3.4 Tasks and threads

**Tasks on one event loop: supported.** Entering (lines 714-719) and leaving (723-727) contain no `await`. No other task can run in the middle of either step.

**One client used from several event loops: not possible in Telethon after connecting.** Telethon raises `RuntimeError` when a request comes from a different loop (`users.py` lines 33-34). The service changes the setting before Telethon makes that check, but restores it when the error arrives.

**Writing the setting from another thread: possible, but unprotected.** The setting is an ordinary property (`telegrambaseclient.py` lines 487-494). Neither Telethon nor the service protects it.

**Existing ownership or locks:** the search found no use of `threading` in Telethon. Its `_borrow_sender_lock` (line 385) is an `asyncio.Lock` created for borrowed connections and has nothing to do with this setting. `SessionOperationLock` in the service protects the session file and is not used for a caller's client. Nothing existing can be reused here.

### 3.5 How Telethon uses the value

| Telethon location | Behavior |
|---|---|
| `users.py` 29-30 | `client(request, flood_sleep_threshold=...)` accepts the argument but does not pass it on |
| `users.py` 37-38 | The client's setting is read when the request starts |
| `users.py` 47-57 | A remembered rate limit is waited out if it is within that value, otherwise raised |
| `users.py` 121 | After a new rate limit, the client's **current** setting is read again |
| `telegrambaseclient.py` 494 | The setter stores `min(value or 0, 86400)`. `None` becomes 0, and a value that Python treats as false is replaced by a plain 0 |

Telethon only reads the setting in these places. No Telethon code was found that changes it after construction.

### 3.6 Errors, cancellation and early returns

| Case | Current behavior |
|---|---|
| Client not connected | Returns at line 746 before the setting is touched |
| Error or rate limit | The `finally` block runs, then the error becomes a report (lines 750-751) |
| Time limit | `asyncio.wait_for` cancels the request, waits for it to stop and then raises. The `finally` block runs |
| Cancellation | The `finally` block runs and the cancellation continues to the caller |

Restoration runs in every case. The fault is in **what** is restored, not in **whether** it is restored. Both conditions therefore also apply after errors and cancellation.

One minor weakness: lines 717-719 run before the `try`. If writing the setting ever failed, the entry would stay in the registry. Telethon's setter does not fail for these values, so this is theoretical.

## 4. Root cause

**The service overwrites the caller's setting and keeps no record of who wrote the current value.** It guesses from the number alone.

**Condition A**

| Step | Setting | Saved |
|---|---|---|
| Check 1 starts | 60 becomes 0 | 60 |
| Caller sets 7 | 7 | 60 |
| Check 2 starts | 7 becomes 0 | 60, because `setdefault` ignores the 7 |
| Both end | 0, so 60 is restored | **7 is lost** |

**Condition B**

| Step | Setting | Saved |
|---|---|---|
| Check starts | 60 becomes 0 | 60 |
| Caller sets 0 | 0 | 60 |
| Check ends | 0, so 60 is restored | **The caller's 0 is lost** |

**Timing matters for testing.** If the caller sets 7 after *both* checks have started, the current code keeps it. A test that changes the setting only at that moment passes on the defective code. For Condition A, the change must come *between* the two starts.

**Why the existing tests pass**

| Test | Line | Why it misses F-12 |
|---|---|---|
| `test_the_callers_setting_is_restored` | 1854 | The caller changes nothing during the check |
| `test_overlapping_checks_restore_the_setting_once` | 1867 | Checks overlap, but the caller changes nothing |
| `test_a_setting_changed_by_the_caller_meanwhile_is_kept` | 1882 | Changes the setting to 7, not 0, in a single check |

## 5. Approaches considered

| # | Approach | A | B | Assessment |
|---|---|---|---|---|
| 1 | Save again on entry if the current value is not 0 | Only for values other than 0 | No | Smallest change, but incomplete. This was the first idea recorded for F-12 |
| 2 | One `asyncio.Lock` per client, so checks run one after another | Yes | **No** | A lock orders the checks, but the caller writes the setting without taking it. It also adds waiting, lock ownership per event loop and new cancellation cases |
| 3 | One lock for all clients | Yes | **No** | As 2, and one slow client blocks all others |
| 4 | Use a negative number as the temporary value | With re-saving | Yes, unless the caller uses the same number | Telethon accepts it. But callers would see a negative number, and three existing assertions that expect 0 (lines 778, 1865, 1880) would need to change |
| 5 | **Use a marked 0 and save again on entry** | **Yes** | **Yes** | **Recommended.** Still equal to 0, no waiting, no locks, one function changed |
| 6 | Pass 0 for the single request | n/a | n/a | Does not work in 1.45.0. Even the internal `_call()` reads the client's setting again at `users.py` line 121 |
| 7 | Send the request through a stand-in object with its own setting | Yes | Yes | The only approach that never touches the caller's setting. It needs Telethon's private methods with a replaced `self`, which could break with any update |
| 8 | Only document that callers must not change the setting | No | No | Does not correct the defect |

A lock is not the right tool. The problem is not two checks running at once. It is that the service cannot recognize its own value.

## 6. Recommended design

### 6.1 Principle

> At any moment, the caller's setting is the client's current value, unless that value is the service's own marker. Then it is the saved value.

Every step keeps this rule true:

| Event | Action |
|---|---|
| First check starts | Save the current value, write the marker |
| Another check starts | If the current value is not the marker, the caller changed it: save it. Write the marker |
| Caller writes any value | The marker is gone, so the value is recognized as the caller's |
| A check ends while others run | Only the count changes |
| Last check ends | If the marker is still there, restore the saved value. Otherwise leave the setting alone |

**The caller's last write always wins**, whatever the value and whichever check ends first.

### 6.2 The marker

The marker is a number object equal to 0, recognized by identity (`is`) and not by value. It must also count as true. Otherwise Telethon's `value or 0` would replace it with a plain 0.

Every group of overlapping checks gets its own marker object.

### 6.3 Illustrative sketch

For review only. This code is not in the project and has not been run or tested.

```python
class _SuspendedFloodSleep(int):
    """
    A 0 that can be told apart from a 0 set by the caller.

    It counts as true because Telethon's setter stores ``value or 0``.
    """

    def __bool__(self) -> bool:
        return True


@dataclass
class _FloodSleepSuspension:
    caller_value: Any
    marker: Any = field(default_factory=_SuspendedFloodSleep)
    probes: int = 0


# Clients being probed, by id. The running probes keep the client alive.
_FLOOD_SLEEP_SUSPENDED: Dict[int, _FloodSleepSuspension] = {}


@contextmanager
def _flood_waits_raised(client: Any) -> Iterator[None]:
    if not hasattr(client, "flood_sleep_threshold"):
        yield
        return
    current = client.flood_sleep_threshold
    entry = _FLOOD_SLEEP_SUSPENDED.get(id(client))
    if entry is None:
        entry = _FLOOD_SLEEP_SUSPENDED[id(client)] = _FloodSleepSuspension(current)
    elif current is not entry.marker:  # the caller changed it since
        entry.caller_value = current
    entry.probes += 1
    try:
        client.flood_sleep_threshold = entry.marker
        yield
    finally:
        entry.probes -= 1
        if entry.probes == 0:
            del _FLOOD_SLEEP_SUSPENDED[id(client)]
            if client.flood_sleep_threshold is entry.marker:
                client.flood_sleep_threshold = entry.caller_value
```

The needed language behavior was checked with plain Python 3.12.3 on Linux, without project code or Telethon: such an object equals 0, passes unchanged through `min(value or 0, 86400)`, stays distinct from a plain 0 and prints as `0`. This is not test or Windows evidence.

### 6.4 Design requirements

| Requirement | Answer |
|---|---|
| Caller changes during a check | Kept, for every value |
| Explicit 0 | An ordinary caller value. A caller's `None` is stored by Telethon as a plain 0 and is kept the same way |
| Overlapping checks | Each new check saves a caller change before overwriting it |
| Normal end, errors, time limit, cancellation | One `finally` block for all of them. Writing the marker moves inside the `try`, which also removes the weakness in section 3.6 |
| Synchronization | None added. State is kept per client. Entering and leaving contain no `await`, so tasks on one loop cannot interrupt them. This must be kept in any later edit |
| Deadlocks | Not possible from this change, because there is no lock and no waiting |
| Public interfaces | Unchanged: no new parameters, statuses or report fields |
| Internal state | The registry keeps its name. Its entries become a small class with the marker |
| Telethon behavior | The marker compares like 0, so rate limits are raised as today |
| Existing tests | By reading, none should need changes. The registry name is kept because lines 79 and 87 use it, and assertions that expect 0 still hold. This must be confirmed by running them |

### 6.5 What stays the same on purpose

- **A caller change takes effect at once.** If the caller sets 7 during a check, a rate limit of up to 7 seconds may be waited out in that check instead of reported. The check's time limit still applies.
- **Other requests on the same client** also see 0 during a check and may receive a rate-limit error. The current description already warns about this (lines 739-741).

### 6.6 What cannot be guaranteed

1. **Writes from other threads.** Another thread could change the setting between the final comparison and the restoration. A lock in the service would not help, because the caller's write does not use it. Callers should change the setting on the client's own event loop, for example with `loop.call_soon_threadsafe()`. **This design claims safety for tasks on one event loop only, not for threads.**
2. **Calculations based on the temporary value.** `client.flood_sleep_threshold += 5` during a check reads 0 and stores 5. The service cannot know the intended result.
3. **Reading the value during a check and writing it back.** During the same check this counts as "no change", and the original value is restored. After the check, the setting behaves as 0, as it does today.
4. **Future Telethon versions.** `requirements.txt` does not fix the Telethon version. If a later setter converted the value, for example with `int()`, Condition B would return. If a later getter returned a new object each time, the setting could stay at 0 after a check. Test R1 is there to catch both.

## 7. Regression-test specification

Nothing here has been written or run. The tests belong in the existing class `TestRateLimitsOfACallerClient` in the test file.

### 7.1 Common setup

- A controlled fake client based on `_FakeClient`. Each request records the setting and then waits for its own `asyncio.Event`, so the test decides which check finishes first. No timing by `sleep`.
- The starting value is 60, unless stated otherwise.
- Every test also checks that the registry is empty at the end. The existing automatic fixture (lines 72-87) already does this.
- "Fails today" is a prediction from reading the code. It must be confirmed in the workspace by running the new tests against the unchanged service first.

### 7.2 Condition A and overlap

| Test | Setup and action | Expected | Detects | Fails today | Cases |
|---|---|---|---|---|---|
| **A1** change between the starts | Start check 1 and wait for its request. Set the value. Start check 2 and wait for its request. Finish them in either order | The caller's value remains. Both requests saw 0 | Condition A | **Yes, all 4** | Values 7 and 0, two finishing orders: 4 |
| **A2** change after both starts | Start both checks. Set the value. Finish in either order | The caller's value remains | Condition B under overlap (0). Loss of behavior that works today (7) | Value 0 only | Values 7 and 0, two orders: 4 |
| **A3** the last write wins | Start check 1, set 7, start check 2, set 0, start check 3, finish all | 0 remains | Saving only the first or an outdated change | **Yes** | 1 |
| **A4** one overlapping check is cancelled | Start check 1, set 7, start check 2. Cancel one, then finish the other | While the other runs, the setting equals 0. Then 7 remains | Condition A with cancellation, and restoring too early | **Yes** | Cancel first or second: 2 |

### 7.3 Condition B

| Test | Setup and action | Expected | Detects | Fails today | Cases |
|---|---|---|---|---|---|
| **B1** explicit zero | Start one check, set exactly 0, finish it | 0 remains | Condition B | **Yes** | 1 |
| **B2** explicit zero with every other ending | As B1, but the request ends with an error, a rate limit, the time limit or a cancellation | 0 remains. The report or cancellation is the same as today | Condition B on error paths | **Yes, all 4** | 4 |

### 7.4 Unchanged behavior

| Test | Setup and action | Expected | Detects | Fails today | Cases |
|---|---|---|---|---|---|
| **C1** no caller change, overlapping | Start two checks, finish in either order | Both saw 0. After the first ends the setting is still 0. After the last it is 60 | Restoring too early or not at all | No | Two orders: 2 |
| **C2** sequential checks | Check. Set 0, check. Set 45, check | 60, then 0, then 45 | Values left over from an earlier check | No | 1 |
| **C3** independent clients | Client 1 starts with 60, client 2 with 45. Check client 1 and keep it waiting. Check client 2 and finish it, all within a short limit | Client 2 finishes and has 45 again while client 1 still waits. Client 1 ends with 60 | A lock or state shared between clients | No | 1 |

Existing tests already cover no caller change with success, error, rate limit, time limit and cancellation (line 1849), three overlapping checks (line 1867) and a change to 7 (line 1882). They stay unchanged.

### 7.5 Real Telethon client

These use the existing synthetic `telethon_client` approach (line 1818): Telethon's real client and request code, a replaced transport and a synthetic session in a temporary folder. No connection is made.

| Test | Setup and action | Expected | Detects | Fails today | Cases |
|---|---|---|---|---|---|
| **R1** the marker survives Telethon | Hold the request open. The client's setting must be the service's marker, equal to 0. In one case the caller sets 0 | Without a change 60 is restored. With the change 0 remains | A Telethon update that converts the value, and Condition B with the real setter | **Yes, both** (no marker exists today) | 2 |
| **R2** a remembered rate limit | The transport answers with a 20-second limit. Check twice in a row | Both report the rate limit at once. 60 is restored | The marker being treated as a permission to wait (`users.py` 47-57) | No | 1 |

### 7.6 Threads

The design claims no thread safety, so no thread test is proposed. A passing one could suggest a promise that does not exist.

### 7.7 Planned totals

| Group | New cases |
|---|---|
| Overlap (A1-A4) | 11 |
| Explicit zero (B1-B2) | 5 |
| Unchanged behavior (C1-C3) | 4 |
| Real Telethon client (R1-R2) | 3 |
| **Total** | **23** |

The focused file would grow from 194 to 217 tests and the full suite from 1066 to 1089. These are planned numbers. The implementation report must state the real ones and explain any difference.

### 7.8 Checking the tests themselves

In a temporary workspace copy, each deliberate fault must make at least one test fail:

1. Compare with `== 0` instead of the marker when leaving.
2. Do not save the caller's value when another check starts.
3. Save only values other than 0.
4. Remove the marker's "counts as true" behavior.
5. Restore when the first check ends instead of the last.
6. Always restore the saved value.
7. Use one shared entry for all clients.

## 8. Acceptance criteria

F-12 can be proposed for closure only when all of these are met:

1. A1, A3, A4, B1, B2, R1 and the zero cases of A2 fail on the unchanged service and pass on the corrected one.
2. All other new tests pass on both.
3. All 194 existing focused tests pass without changes to them.
4. The full suite passes on Windows with no unexplained failures or skipped tests.
5. All seven deliberate faults in section 7.8 are detected.
6. Only the service and the test file change. In the service, only the rate-limit block (lines 701-727 today) changes.
7. No public interface, status or report field changes.
8. A new Windows run passes on the exact final file hashes.
9. The operator accepts the result.

Until then F-12 stays open and the service is not ready for integration.

## 9. Windows verification plan

The run of 22 December 2026 (`24bee34099df`) does not cover a corrected service, because the file hashes will change.

| Item | Plan |
|---|---|
| Runner | A new revision of the REV5 runner. REV5 checks for the current hashes and for 194 and 1066 tests, so it would stop on the changed files |
| Runner changes | Only the two hashes, the expected counts and the file name. All safety checks stay |
| Safety | No `.env`, credentials, DPAPI data or real session files are opened, and Telegram is not contacted. The existing safeguards for this stay in place |
| Order | Preflight and hashes, focused tests, full suite, final comparison of protected files and Git state |
| If something differs | Stop and report. No automatic restoration |
| Approval | The runner revision and its single run each need the operator's approval |

**To record:** source, test and runner hashes before and after; collected, passed, failed and skipped tests; reasons for skipped tests; Windows, PowerShell, Python, pytest and Telethon versions; run ID, time and exit codes; protected-file and Git comparisons; and limitations, including that live Telegram was not tested.

Linux workspace results must be reported separately and never as Windows evidence.

## 10. Risks, limitations and open questions

| Risk | Assessment |
|---|---|
| The marker is unusual: it equals 0 but counts as true | Kept private and explained in a comment. Code that tests the setting for truth during a check would see a different result than today |
| A Telethon update changes the property | Test R1 is designed to catch it |
| The accepted file hashes change | Expected. It needs new workspace and Windows evidence |
| Both files are untracked in the local Git | Git cannot undo the change. Verified backups outside the repository are needed first |

**Limitations of this document**

- No test was run. All statements about test results are predictions.
- Telethon was read from a Linux copy of version 1.45.0. The installed Windows files were not opened.
- Git state was read from `.git/HEAD`, the branch file and the index. `git status` could not be run on the PC, so this document does not claim a clean working tree.

**Questions for the operator**

1. Is safety for tasks on one event loop enough, with thread rules left for the integration design? *Recommended: yes.*
2. Should the implementation also update the function's description and comment to state the new rule? *Recommended: yes, within the same block.*
3. Should the Telethon version be fixed in `requirements.txt`? *This is outside F-12 and would need its own decision.*

## 11. Implementation authorization checklist

All boxes are empty on purpose. Only the operator can approve them, in writing.

- [ ] The marker design in section 6 is accepted.
- [ ] The limits in section 6.6 are accepted, including no promise of thread safety.
- [ ] `src/udemy_common/telegram_auth_service.py` may be changed, only in the rate-limit block.
- [ ] `tests/test_phase7_3_component2_2_3_b_auth_service.py` may be extended with the tests in section 7. Existing tests stay unchanged.
- [ ] Verified backups of both files are made outside the repository first.
- [ ] Tests and the deliberate-fault check may run in a separate Linux workspace.
- [ ] The two verified files may be written to the local project after a hash check.
- [ ] A new implementation report may be created.
- [ ] *Separate approval:* a new Windows runner revision.
- [ ] *Separate approval:* one Windows run of that runner.
- [ ] *Separate approval:* updates to existing reports and `PROJECT_CONTEXT.md`.
- [ ] *Separate approval:* publication to GitHub (branch, commit, push, pull request).

**Scope of a future approval.** It would apply only to the specific F-12 design accepted by the operator. If the design has to change during the work, the work stops and the change is reported first.

It would **not** authorize:

- application integration or C2.2.3-C
- any Telegram connection, sign-in or live check
- access to credentials, `.env`, DPAPI data or session files
- fixes for F-4, F-5 or F-6
- work on the `_UNCLOSED` thread observation
- merging to `main`

## 12. Statement

**Implementation is NOT authorized by this document.** It is a proposal. F-12 remains open, and no source or test file has been changed for it. Work may start only after explicit written approval from the operator.
