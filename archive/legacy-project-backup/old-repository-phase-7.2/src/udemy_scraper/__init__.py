"""
udemy_scraper — Udemy Coupon Link Extractor from Telegram
=========================================================

This package extracts Udemy course coupon URLs from the @udemyzap
Telegram channel.  It supports incremental scanning (daily use),
full historical scans, and historical gap recovery.

Package layout
--------------
    config          Application-wide constants, file paths, and settings.
    logger          Logging configuration (console + file).
    url_utils       URL cleaning, validation, and classification helpers.
    url_extractor   Extract URLs from Telegram messages (buttons, entities, text).
    url_resolver    Playwright-based resolution of indirect enrollment links.
    checkpoint_manager  Checkpoint dataclass, load/save, range utilities.
    gap_recovery    Detect unscanned historical ID ranges.
    storage         URL file persistence (append-only output).
    file_lock       Cross-platform exclusive file locking.
    telegram_client Telegram connection with retry logic.
    message_processor   Per-message processing orchestration.
    scanner         Core scan loop and scan modes (incremental, full, gap-fill).
    cli             Command-line interface and entry-point logic.
"""

__version__ = "2.0.0"
