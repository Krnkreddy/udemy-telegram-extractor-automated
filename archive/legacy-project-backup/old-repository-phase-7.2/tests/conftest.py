"""
tests/conftest.py — Pytest configuration and shared test fixtures
================================================================

Configures sys.path so that tests can import directly from `src/`
and provides mock factory fixtures for Telegram messages and buttons.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

import pytest

# Ensure src/ and project root are at the top of sys.path
_project_root = Path(__file__).resolve().parent.parent
_src_dir = _project_root / "src"

for p in (str(_src_dir), str(_project_root)):
    if p in sys.path:
        sys.path.remove(p)
    sys.path.insert(0, p)


@pytest.fixture(autouse=True)
def isolate_production_data(tmp_path, monkeypatch):
    """Ensure no test ever writes to production data, logs, locks, sessions, or backups."""
    isolated_urls = tmp_path / "isolated_udemy_links.txt"
    isolated_latest = tmp_path / "isolated_latest_run_links.txt"
    isolated_seen = tmp_path / "isolated_seen_messages.json"
    isolated_log = tmp_path / "isolated_logs" / "extractor.log"
    isolated_lm_log = tmp_path / "isolated_logs" / "link_manager.log"
    isolated_lock = tmp_path / "isolated.extractor.lock"
    isolated_session = str(tmp_path / "isolated_sessions" / "udemy_session")
    isolated_scraper_backups = tmp_path / "isolated_scraper_backups"
    isolated_db_backups = tmp_path / "isolated_db_backups"

    monkeypatch.setattr("udemy_scraper.storage.OUTPUT_FILE", isolated_urls)
    monkeypatch.setattr("udemy_scraper.storage.LATEST_RUN_OUTPUT_FILE", isolated_latest)
    monkeypatch.setattr("udemy_scraper.checkpoint_manager.SEEN_FILE", isolated_seen)
    monkeypatch.setattr("udemy_scraper.backup_manager.OUTPUT_FILE", isolated_urls)
    monkeypatch.setattr("udemy_scraper.backup_manager.SEEN_FILE", isolated_seen)
    monkeypatch.setattr("udemy_scraper.backup_manager.SCRAPER_BACKUPS_DIR", isolated_scraper_backups)
    monkeypatch.setattr("udemy_scraper.file_lock.LOCK_FILE", isolated_lock)
    monkeypatch.setattr("udemy_scraper.logger.LOG_FILE", isolated_log)
    monkeypatch.setattr("udemy_scraper.config.OUTPUT_FILE", isolated_urls)
    monkeypatch.setattr("udemy_scraper.config.LATEST_RUN_OUTPUT_FILE", isolated_latest)
    monkeypatch.setattr("udemy_scraper.config.SEEN_FILE", isolated_seen)
    monkeypatch.setattr("udemy_scraper.config.LOG_FILE", isolated_log)
    monkeypatch.setattr("udemy_scraper.config.LOCK_FILE", isolated_lock)
    monkeypatch.setattr("udemy_scraper.config.SCRAPER_BACKUPS_DIR", isolated_scraper_backups)
    monkeypatch.setattr("udemy_scraper.config.SESSION_NAME", isolated_session)

    monkeypatch.setattr("udemy_link_manager.config.BACKUPS_DIR", isolated_db_backups)
    monkeypatch.setattr("udemy_link_manager.config.SCRAPER_BACKUPS_DIR", isolated_scraper_backups)
    monkeypatch.setattr("udemy_link_manager.config.LINK_MANAGER_LOG_FILE", isolated_lm_log)
    monkeypatch.setattr("udemy_link_manager.database.tracking_db.BACKUPS_DIR", isolated_db_backups)

    try:
        yield
    finally:
        try:
            from udemy_scraper.logger import reset_logging

            reset_logging()
        except Exception:
            pass
        try:
            from udemy_common.logging_utils import reset_managed_logger

            reset_managed_logger("udemy_link_manager")
        except Exception:
            pass


@pytest.fixture
def make_msg():
    """Factory fixture to create mock Telegram messages."""
    def _factory(
        msg_id: int = 1,
        text: str = "",
        buttons: list | None = None,
        entities: list | None = None,
    ):
        markup = None
        if buttons:
            markup = SimpleNamespace(rows=[SimpleNamespace(buttons=buttons)])
        return SimpleNamespace(
            id=msg_id,
            reply_markup=markup,
            message=text,
            entities=entities or [],
        )
    return _factory


@pytest.fixture
def make_button():
    """Factory fixture to create mock inline buttons."""
    def _factory(text: str, url: str | None = None, *, use_type: bool = True):
        if use_type:
            btn_type = SimpleNamespace(url=url) if url else None
            return SimpleNamespace(text=text, type=btn_type)
        else:
            return SimpleNamespace(text=text, url=url, type=None)
    return _factory


@pytest.fixture(scope="session")
def verified_historical_data() -> dict:
    """Provides the exact verified baseline legacy checkpoint dictionary (test-only fixture)."""
    import json
    fixture_file = Path(__file__).parent / "fixtures" / "verified_historical_ids.json"
    return json.loads(fixture_file.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def verified_historical_ids(verified_historical_data) -> set[int]:
    """Provides the exact verified set of 10,000 baseline historical message IDs."""
    return {int(x) for x in verified_historical_data["seen_ids"]}
