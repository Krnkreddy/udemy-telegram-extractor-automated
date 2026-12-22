# Phase 7.3 C2.2.3-A.2: DPAPI and Test Environment Isolation

Implementation report, 22 December 2026. Branch `phase-7.2`, HEAD `8c278b448f30fcbc38b5c78bc6ebd1ff3003acdb`.

## 1. Executive summary

F-1, F-2 and F-3 are fixed in test code only. No production file was changed.

| Finding | Before | Now |
|---|---|---|
| F-1 DPAPI store | Collection opened a `credentials.dpapi` in the project root if one existed, and used it if valid | The test process never looks there, and any attempt to open it is blocked |
| F-2 child processes | The check passed if the source text merely mentioned `os.environ` | The environment really handed to every `subprocess` child is checked before the child starts |
| F-3 cleanup | A value written directly in a test could reappear in the next test | Isolated values are re-established after all fixture teardown |

**Windows evidence is still outstanding.** All test results below come from a Linux copy of the project. The tests have not yet been run on the Windows machine. A verification runner is ready (section 8.4).

## 2. Scope and authorization

Changed: `tests/conftest.py`, the existing A.1 test file, and one new A.2 test file, all inside the authorized scope. This report was also added to the project root.

Not done: production, packaging or release changes; any Git command on the project; commit, push or publication; Telegram access or authentication; C2.2.3-B.

## 3. Preflight and baseline verification

Everything matched before the first edit, so work proceeded.

- Project root as given. `.git/HEAD` points to `phase-7.2`, which is at the expected HEAD.
- `.git/index` SHA-256 `2EDC9AFF2F0A64ED951F4E3855181A0BDC315B77D159A3E6AEDEE5945561955E`, equal to the value recorded in the earlier Windows run.
- A file-name search of the project found no `credentials.dpapi`.

All five baselines had identical size and SHA-256 before the edits and after the files were written:

| File | Bytes | SHA-256 (before = after = expected) |
|---|---|---|
| `data/urls/udemy_links.txt` | 661634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` |
| `data/urls/latest_run_links.txt` | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` |
| `data/checkpoints/seen_messages.json` | 129853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` |
| `data/state/opened_links.sqlite3` | 106496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` |
| `dist/udemy_coupon_scraper_hardened.zip` | 299041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` |

The PC was reached through folder access, which reads and writes files but cannot run Git. `git status` was therefore not run (section 8.3).

## 4. Exact files changed

| File | | Bytes | SHA-256 |
|---|---|---|---|
| `tests/conftest.py` | before | 14157 | `D2DF663BCEA54D506A75EC69DC25283F18781815A5DAAA3B8C3A99825EFF7926` |
| | after | 23737 | `D4380DFCFC43D335C9A8B867A4C6838FE7BB36B2DA29C39CA2630AC87F99A1C7` |
| `tests/test_phase7_3_component2_2_3_a1_credential_isolation.py` | before | 15951 | `D909F3656F10B82D4EED99A5A8A3FA71B508B0FD1F0400C16F80CC860FF3F707` |
| | after | 19785 | `9500D513529B6249ECA277AD16A8D015B4F5BC63193012FE32CC60D29A65163A` |
| `tests/test_phase7_3_component2_2_3_a2_credential_store_isolation.py` | new | 25727 | `D43FE318B1A7FF5F842995B96D35FAB56E10A2EA4F2775FE90E0D26A30171589` |

The "after" hashes were taken from files read back from the PC. The write would have been refused if either existing file had changed since preflight.

Four production files that decide credentials were read back afterwards and are unchanged:

| File | SHA-256 |
|---|---|
| `config/settings.py` | `57C40C221CC439702229260C4D164160AFB24FF3F0D963E448C6349DE4BFB308` |
| `src/udemy_common/env_config.py` | `63291CF1B45E90EC7D92CF6A2FC34193B2334D2FA3869AE43F590BC5BCF1E105` |
| `src/udemy_common/paths.py` | `69A07519D3433463E2238C51C097CD7C7FB6718CD63FC061917D86895B960D4B` |
| `src/udemy_common/credential_store.py` | `6D30696A7C76261E600D8262ABE5855DF043BA09552A9F02B914866F07208AAD` |

## 5. F-1: implementation and tests

**Cause.** `credentials.dpapi` is looked up in the data root, and `UDEMY_DATA_DIR` is the production setting that selects that root. A.1 isolated the `.env` path but left the data root pointing at the project.

**Fix.**

- When pytest loads `tests/conftest.py`, before any configuration import, `UDEMY_DATA_DIR` is pointed at a unique temporary path that is never created. Child processes inherit it.
- A guard uses Python's audit events to block opening, copying, renaming or deleting a real `credentials.dpapi`, its lock file or `.env`. It covers the project root, the per-user data folder and any data folder you had configured yourself.
- The guard also records each attempt. A test that hides the error still fails, and an attempt during collection stops the run.
- Your original environment values are put back at the end of the session, including after a test failure or a collection error.

**One deliberate exception.** Existing baseline tests hash your real link files and tracking database through three Link Manager path constants. Those constants keep their real values so that this coverage is not lost. They hold no credentials.

| Required test | Covered by |
|---|---|
| 1. Valid store is never the source | Throwaway project copy with a synthetic valid store. A control import does select it; pytest reports `none` with 0 opens |
| 2. Corrupt store causes no access | Same, with a corrupt file: control `dpapi_error`, pytest 0 opens |
| 3. Data directory isolated before configuration import | Values captured during collection |
| 4. No credential source at collection | Source must be exactly `none`; the A.1 test now requires this too |
| 5. Child receives the isolated directory | A real child reports what it received |
| 6. Actual store never read or written | Live guard, plus the whole-suite count in section 8.2 |

None of these depends on the real store being absent.

## 6. F-2: implementation and tests

**Run-time check.** Before any child starts, the guard examines the exact environment being passed, or the inherited one. The child is refused if:

- `UDEMY_DATA_DIR` is missing, blank, relative or a real data root;
- `UDEMY_ENV_FILE` selects a real `.env`; or
- a Telegram variable holds anything except five listed synthetic values that the tests use on purpose.

Messages name the variable and never show its value.

**Static check.** The A.1 source check now needs a full copy of `os.environ` or an explicit `UDEMY_DATA_DIR`, and notices if it is later removed. Fourteen new cases cover it, including both patterns that fooled the old version.

**Tests.** Real children are started with inherited, copied, merged and from-scratch environments. Sixteen good and bad environments are checked directly. An end-to-end test proves that a refused child never runs.

One exemption exists: `/sbin/ldconfig`, a Linux system tool that Python itself calls while Telethon is imported. It cannot run the application and is not used on Windows.

## 7. F-3: implementation and tests

**Cause.** The A.1 cleanup fixture ran before `monkeypatch` was undone. The undo then put back a value the test had written directly.

**Fix.** That fixture is replaced by a pytest hook wrapped around each whole test, including setup and teardown. It clears both Telegram variables and resets both path settings before and after every test. Real credentials are not restored during the session, only at its end.

**Tests.** A ten-step sequence covers direct writes, writes before and after `monkeypatch`, `delenv`, a failing test, errors in setup and teardown, writes during teardown, and removal of the path settings. Every step checks that nothing leaked in. The original A.1 restoration tests are kept.

## 8. Regression results

### 8.1 Workspace results (Linux copy, Python 3.12.3, pytest 9.2.0; not Windows evidence)

Base command: `python -m pytest -q -p no:cacheprovider --basetemp=<new folder> <tests>`

| Run | Exit code | Result |
|---|---|---|
| New A.2 tests against the **old** `conftest.py` | 1 | 12 failed, 12 passed, 17 errors (expected: they detect the defects) |
| A.1, A.2 and C2.2.3-A tests, `tests/test_phase7_3_component2_2_3_a*.py` | 0 | 74 passed: 28 + 41 + 5 |
| Full suite **before** the change | 1 | 814 passed, 3 failed, 0 skipped (817) |
| Full suite **after** the change, run in four parallel parts | 1, 0, 0, 0 | 869 passed, 3 failed, 0 skipped (872) |

The 55 additional tests are 41 in the A.2 file and 14 for the static check.

The same three tests fail before and after, because they need Windows. Two start a Windows `.cmd` file and one calls a Windows-only `ctypes` function:

- `test_frozen_scraper_runner_executes_without_main_py_on_disk`
- `test_runtime_env_and_data_dir_inheritance_from_unrelated_cwd`
- `test_windows_backend_frees_memory_on_exception_and_handles_failures`

The full suite includes the Component 1, Component 2.1, C2.2.1, C2.2.2, authentication and session tests.

**Each fix is needed.** Removing one part at a time made the A.1 and A.2 tests fail: data-directory isolation 5 failures, per-test cleanup 8, child check 15, file guard 3.

### 8.2 Credential files present in the project root

The full suite was repeated on a copy holding a synthetic `.env`, `credentials.dpapi` and session file, with an independent counter. **Opens of all three: 0.** The same counter did register `.env` and `credentials.dpapi` when the application was imported normally.

In that run, three more tests in `tests/test_security.py` failed, because the scanner reports credential files that Git does not ignore and the copy had no Git repository. With one added, all 18 tests in that file passed.

### 8.3 Git state

`HEAD`, the branch reference and `.git/index` were identical before and after the edits, so nothing was staged or committed. The last recorded working tree was 17 modified and 26 untracked files. The expected state now is 17 modified and 28 untracked: the A.2 test and this report are new. **That count is an expectation, not a measurement.** The runner records the real status.

### 8.4 Windows verification (pending)

`C2_2_3_A2_WINDOWS_VERIFICATION_SAFE_RUNNER.ps1`, SHA-256 `70A2C3B2D237E0DEACED4DA4F8B45A2F7914BE4A097ECD0A93ECB369325D70B0`.

It checks Git state, file hashes and baselines before and after, runs the focused groups and the full suite (872 expected), and counts opens of the real `.env`, `credentials.dpapi` and session files (0 expected). Unlike the A.1 runner, it has no step in which the application reads the real `.env`. It has been simulated on Linux only (success, failing group, detected opens, baseline mismatch) and has not been run in Windows PowerShell 5.1.

## 9. Security and privacy assessment

- No `.env`, DPAPI store or session file in the project was opened, copied or changed during this work.
- Only synthetic values were used. No real credential value appears in the code, output or this report.
- Production precedence is unchanged: original OS environment, then DPAPI store, then explicit `.env`.
- No Telegram command was run. The tests use stubs and offline modes, but the network was not blocked or monitored, so this is not proof of network isolation.

## 10. Remaining limitations

1. **Windows results are pending.** Acceptance should wait for them.
2. The file guard sees access made through Python. Native code that opens a file directly would not be seen. The isolated data directory still applies there.
3. Children started through Qt's `QProcess` are not checked one by one. They inherit the isolated process environment, which a test verifies.
4. The guard watches the pytest process. A child is protected by the environment it receives, not by its own guard, so a test script that deliberately changed its own environment could undo that.
5. A child may use only the five listed synthetic credentials. A future test needing another value must add it in `tests/conftest.py`.
6. Isolation applies when tests under `tests/` are run with pytest. Running the application normally still uses real credentials, as intended.
7. SEC-1 (credential replacement) remains with the operator.

## 11. Final acceptance recommendation

F-1, F-2 and F-3 are resolved in the workspace evidence, with no known open defect. **Recommendation: accept C2.2.3-A.2 once the Windows run passes all checks.** If any check fails, send the log and do not accept yet.

C2.2.3-B has not been started and needs separate authorization.
