# tests/ — Automated Offline Test Suite

This folder contains the complete automated offline test suite.

## Running the Tests

```powershell
# Run all tests
py -3.12 -m pytest tests/ -v

# Run a specific test module
py -3.12 -m pytest tests/test_url_extraction.py -v
py -3.12 -m pytest tests/test_incremental.py -v
py -3.12 -m pytest tests/test_gap_recovery.py -v
py -3.12 -m pytest tests/test_backup.py -v
py -3.12 -m pytest tests/test_security.py -v

# Run self-tests via main.py
py -3.12 main.py --test
```

## Test Modules & Coverage (118 Tests Total)

| Module | Tests | Responsibility Covered |
|--------|-------|------------------------|
| `test_url_extraction.py` | 42 | URL cleaning, validation, buttons (`button.type.url`), entities, indirect URLs |
| `test_checkpoint.py` | 12 | Dataclass model, v1->v2 migration, contiguous HWM=5114, atomic saves, Windows retries |
| `test_storage.py` | 8 | URL loading, append-only file persistence, coupon deduplication, write failure propagation |
| `test_gap_recovery.py` | 19 | Gap detection, range merging, ID clustering, deleted message handling, interrupted recovery |
| `test_incremental.py` | 7 | Incremental logic, polling lower bound, HWM vs gap, limited scan safety, save abort |
| `test_backup.py` | 8 | Timestamped backups, pre-run snapshot, verification, restoration, failure safety |
| `test_error_handling.py` | 9 | Failed message tracking, retry recovery, unresolved button tracking, Ctrl+C recovery |
| `test_security.py` | 5 | Credential sanitisation in src/scripts, exclusive process locking, concurrency rejection |
| `test_message_processor.py` | 8 | Message processing orchestration, status classification, persistence error handling |

## Key Properties

- **100% Offline**: All tests use mock Telegram messages and temporary files. No live Telegram connection or credentials required.
- **Data Protection**: Tests write to pytest temporary directories (`tmp_path`) and never touch production data.
- **Windows Reliability**: Explicit tests for Windows `PermissionError` retries and file locking.
