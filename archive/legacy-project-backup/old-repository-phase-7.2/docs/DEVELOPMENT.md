# Development Guide

## Running the Automated Tests

The test suite contains **105 offline tests** organized into 9 test modules:

```powershell
# Run the complete test suite
py -3.12 -m pytest tests/ -v

# Run specific test modules
py -3.12 -m pytest tests/test_url_extraction.py -v
py -3.12 -m pytest tests/test_checkpoint.py -v
py -3.12 -m pytest tests/test_storage.py -v
py -3.12 -m pytest tests/test_gap_recovery.py -v
py -3.12 -m pytest tests/test_incremental.py -v
py -3.12 -m pytest tests/test_backup.py -v
py -3.12 -m pytest tests/test_error_handling.py -v
py -3.12 -m pytest tests/test_security.py -v
py -3.12 -m pytest tests/test_message_processor.py -v

# Run built-in smoke tests
py -3.12 main.py --test
```

## Architecture & Data Flow

```text
main.py                     Primary entry point
  └── cli.py                CLI argument parser & command orchestrator
       ├── scanner.py       Core scan loop + 3 scan modes
       │    ├── telegram_client.py    Telethon connection with retries
       │    ├── message_processor.py  Per-message processing & dispatch
       │    │    ├── url_extractor.py     Button/text/entity extraction
       │    │    ├── url_utils.py         URL validation & domain checks
       │    │    └── storage.py          Append-only URL persistence
       │    ├── url_resolver.py       Playwright indirect redirect resolution
       │    └── checkpoint_manager.py Checkpoint state load/save
       ├── gap_recovery.py  Detect unscanned historical ID ranges
       ├── backup_manager.py Checkpoint & URL automated backups
       └── file_lock.py     Prevent concurrent process execution
```

## Adding New Features

1. **Identify Module Responsibility**: Place new functionality in the module that owns that domain (e.g., URL extraction in `url_extractor.py`, backup logic in `backup_manager.py`).
2. **Add Comprehensive Docstrings & Comments**: Ensure all public functions have descriptive docstrings explaining parameters, returns, and rationale.
3. **Write Targeted Unit Tests**: Add corresponding offline tests in `tests/test_<feature>.py`.
4. **Verify Offline Test Suite**: Run `py -3.12 -m pytest tests/ -v` to ensure all 105 tests pass without regressions.
5. **Verify Data Protection**: Never write directly to production `data/` files during automated tests.
