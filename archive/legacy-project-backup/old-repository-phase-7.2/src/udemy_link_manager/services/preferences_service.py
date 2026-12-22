"""
udemy_link_manager/services/preferences_service.py — Persistent browser preferences
===================================================================================

Manages persistent user preferences (currently browser selection) on top of
TrackingDatabase's existing `app_settings` table. Recovers cleanly from missing,
malformed, truncated, or inaccessible settings while preserving unrelated app
settings and never storing browser profiles, cookies, credentials, or history.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from typing import Any, Optional, Tuple

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.services.browser_service import (
    BrowserDiscoveryService,
    BrowserInfo,
    SUPPORTED_BROWSER_IDS,
    SYSTEM_DEFAULT_BROWSER_ID,
    SYSTEM_DEFAULT_DISPLAY_NAME,
    get_browser_display_name,
)

BROWSER_PREFERENCES_KEY = "browser_preferences"
PREFERENCES_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class BrowserPreference:
    """Validated user browser preference."""

    browser_id: str = SYSTEM_DEFAULT_BROWSER_ID
    display_name: str = SYSTEM_DEFAULT_DISPLAY_NAME


class BrowserPreferenceManager:
    """
    Thread-safe preference manager backed by TrackingDatabase app_settings.

    Design guarantees:
    - First launch (missing key) defaults cleanly to System Default Browser.
    - Corrupt/malformed/truncated payloads recover safely to System Default Browser.
    - Inaccessible DB reads/writes fail safely without unhandled exceptions or loss
      of unrelated settings.
    - Explicit valid browser selections (e.g. 'chrome', 'firefox', 'edge', 'brave')
      are preserved even if that browser is temporarily unavailable on disk.
    """

    def __init__(
        self,
        db: Optional[TrackingDatabase] = None,
        discovery_service: Optional[BrowserDiscoveryService] = None,
    ):
        self.db = db
        self.discovery_service = discovery_service or BrowserDiscoveryService()
        self._lock = threading.RLock()
        self._last_load_warning: Optional[str] = None
        self._current = BrowserPreference()
        self.load()

    @property
    def last_load_warning(self) -> Optional[str]:
        with self._lock:
            return self._last_load_warning

    def get_current_preference(self) -> BrowserPreference:
        """Return the cached current preference safely from any thread."""
        with self._lock:
            return self._current

    def reload(self) -> BrowserPreference:
        """Reload persisted browser preference from the underlying settings store."""
        return self.load()

    def load(self) -> BrowserPreference:
        """
        Load and validate persisted browser preference.

        Never raises on corrupt payloads or inaccessible storage; falls back
        safely to System Default Browser.
        """
        default_pref = BrowserPreference()
        with self._lock:
            self._last_load_warning = None
            if self.db is None:
                self._current = default_pref
                return self._current

            try:
                raw = self.db.get_setting(BROWSER_PREFERENCES_KEY, None)
            except Exception as err:
                self._last_load_warning = f"Could not read saved browser preferences ({err}); using System Default Browser."
                self._current = default_pref
                return self._current

            if raw is None or not str(raw).strip():
                self._current = default_pref
                return self._current

            parsed, warning = _parse_preference_payload(str(raw))
            self._last_load_warning = warning
            self._current = parsed
            return self._current

    def save_preference(
        self,
        browser_id: str,
        display_name: Optional[str] = None,
    ) -> Tuple[bool, str]:
        """
        Validate and persist the selected browser preference atomically.

        Preserves all unrelated settings keys in `app_settings`.
        """
        normalized_id = str(browser_id).strip().lower() if isinstance(browser_id, str) else ""
        if normalized_id not in SUPPORTED_BROWSER_IDS:
            return False, f"Unsupported browser identifier: {browser_id!r}"

        canonical_name = get_browser_display_name(normalized_id)
        new_pref = BrowserPreference(browser_id=normalized_id, display_name=canonical_name)

        payload = json.dumps(
            {
                "version": PREFERENCES_SCHEMA_VERSION,
                "browser_id": new_pref.browser_id,
                "display_name": new_pref.display_name,
            },
            separators=(",", ":"),
        )

        with self._lock:
            if self.db is not None:
                try:
                    self.db.set_setting(BROWSER_PREFERENCES_KEY, payload)
                except Exception as err:
                    return False, f"Failed to persist browser preference: {err}"

            self._current = new_pref
            self._last_load_warning = None

        return True, f"Saved browser preference: {new_pref.display_name}"

    def reset_to_default(self) -> Tuple[bool, str]:
        """Explicitly switch preference back to System Default Browser."""
        return self.save_preference(SYSTEM_DEFAULT_BROWSER_ID, SYSTEM_DEFAULT_DISPLAY_NAME)

    def get_current_status(self) -> Tuple[BrowserPreference, BrowserInfo]:
        """Return both the saved preference and live executable availability."""
        pref = self.get_current_preference()
        info = self.discovery_service.resolve_browser(pref.browser_id)
        return pref, info


def _parse_preference_payload(raw_text: str) -> Tuple[BrowserPreference, Optional[str]]:
    """Parse JSON preference string cleanly, rejecting malformed or unknown entries."""
    default_pref = BrowserPreference()
    try:
        data: Any = json.loads(raw_text)
    except (ValueError, TypeError):
        return (
            default_pref,
            "Saved browser preference was malformed; defaulted safely to System Default Browser.",
        )

    if not isinstance(data, dict):
        return (
            default_pref,
            "Saved browser preference had unexpected format; defaulted safely to System Default Browser.",
        )

    browser_id = data.get("browser_id")
    if not isinstance(browser_id, str) or not browser_id.strip():
        return (
            default_pref,
            "Saved browser preference missed a valid browser ID; defaulted safely to System Default Browser.",
        )

    normalized_id = browser_id.strip().lower()
    if normalized_id not in SUPPORTED_BROWSER_IDS:
        return (
            default_pref,
            f"Saved browser preference '{browser_id}' is unsupported; defaulted safely to System Default Browser.",
        )

    return BrowserPreference(
        browser_id=normalized_id,
        display_name=get_browser_display_name(normalized_id),
    ), None
