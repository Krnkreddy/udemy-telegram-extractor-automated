# Project Structure

Complete folder-by-folder and file-by-file explanation of the project.

## Directory Overview

| Folder | Purpose | Important? | Backup Required? | In Git? |
|--------|---------|-----------|------------------|---------|
| `src/udemy_scraper/` | Main application source code | Yes | Yes | Yes |
| `config/` | Application configuration & environment settings | Yes | Yes | Yes |
| `data/urls/` | Stored extracted Udemy URLs (`udemy_links.txt`) | **Critical** | **Yes** | No |
| `data/checkpoints/` | Processed message tracking state (`seen_messages.json`) | **Critical** | **Yes** | No |
| `sessions/` | Telegram authentication sessions | **Sensitive** | Secure local only | No |
| `backups/` | Timestamped recovery copies | Useful | Yes | No |
| `logs/` | Application execution logs (`extractor.log`) | Useful | Optional | No |
| `tests/` | Automated offline test suite (105 tests) | Yes | Yes | Yes |
| `scripts/` | Diagnostic, maintenance, and utility scripts | Useful | Yes | Yes |
| `archive/` | Historical/deprecated versions of scripts | Historical | Optional | Optional |
| `docs/` | Project technical documentation | Yes | Yes | Yes |
| `Resourses/` | Legacy folder (backward-compatible entry point shim) | Compatibility | Optional | Yes |

## Source Code Modules (`src/udemy_scraper/`)

| Module | Responsibility |
|--------|---------------|
| `__init__.py` | Package definition and version (`2.0.0`) |
| `config.py` | Re-exports all settings from `config.settings` for internal use |
| `logger.py` | Logging configuration (dual console and file logger) |
| `url_utils.py` | URL cleaning, validation, and domain classification |
| `url_extractor.py` | Extract URLs from Telegram buttons, entities, and message text |
| `url_resolver.py` | Playwright headless browser for indirect redirect URLs |
| `checkpoint_manager.py` | Checkpoint dataclass, atomic save, Windows retries, migration |
| `gap_recovery.py` | Detect unscanned historical ID ranges between scanned blocks |
| `storage.py` | Append-only URL file persistence and duplicate prevention |
| `backup_manager.py` | Automated backup creation, integrity check, and restoration |
| `file_lock.py` | Cross-platform exclusive process file locking (`.extractor.lock`) |
| `telegram_client.py` | Telegram connection management with exponential backoff retries |
| `message_processor.py` | Per-message processing workflow and status classification |
| `scanner.py` | Core scan loop and execution modes (incremental, full, gap-fill) |
| `cli.py` | CLI argument parsing, signal handling, and self-tests |
| `utils.py` | Common string, formatting, and file utility helpers |

## Top-Level Files

| File | Purpose |
|------|---------|
| `main.py` | Primary single application entry point |
| `conftest.py` | Root pytest path configuration |
| `requirements.txt` | Python package dependencies (`telethon`, `playwright`, etc.) |
| `pyproject.toml` | Project metadata, build configuration, and pytest settings |
| `.env.example` | Template for Telegram API credentials configuration |
| `.gitignore` | Files excluded from version control (sessions, secrets, data) |
| `LICENSE` | MIT License |
| `README.md` | Comprehensive project overview and quick-start guide |
