"""
scripts/diagnostics/inspect_telegram_buttons.py
===============================================

PURPOSE
-------
Inspect Telegram messages from @udemyzap to inspect inline button structures,
reply markups, hidden text entities, and destination URLs.

WHY THIS SCRIPT EXISTS
----------------------
Telegram inline buttons can store their destination URL in:
    - `button.url`
    - `button.type.url`
    - or in callback data.
This diagnostic script prints the complete object representation of
recent channel messages without modifying any project data.

SAFETY
------
- Read-only: does NOT click buttons or join channels.
- Does NOT modify checkpoints or URL files.
- Prints a limited number of recent messages.

RUN
---
py scripts/diagnostics/inspect_telegram_buttons.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

# Add src to sys.path
_root = Path(__file__).resolve().parent.parent.parent
if str(_root / "src") not in sys.path:
    sys.path.insert(0, str(_root / "src"))

from telethon import TelegramClient
from telethon.tl.types import MessageEntityTextUrl, MessageEntityUrl

from udemy_scraper.config import API_HASH, API_ID, CHANNEL, SESSION_NAME


def safe_object_dump(obj):
    """Return an object's representation and serialized fields."""
    print("Python class:", type(obj).__name__)
    print("Representation:", repr(obj))

    if hasattr(obj, "to_dict"):
        try:
            data = obj.to_dict()
            print("Serialized object:", json.dumps(data, indent=2, default=str))
        except Exception as exc:
            print("to_dict() failed:", repr(exc))

    for field in ("url", "data", "text", "web_app", "query", "button", "peer"):
        try:
            value = getattr(obj, field, None)
            if value is not None:
                print(f"{field} =", repr(value))
        except Exception:
            pass


async def main():
    if not API_ID or not API_HASH:
        raise SystemExit(
            "Set TELEGRAM_API_ID and TELEGRAM_API_HASH in .env or environment variables."
        )

    # Use session path from config (sessions/udemy_session)
    session_path = SESSION_NAME
    # If not found in sessions/, check root
    if not Path(session_path).with_suffix(".session").exists():
        root_session = _root / "udemy_session"
        if root_session.with_suffix(".session").exists():
            session_path = str(root_session)

    async with TelegramClient(session_path, API_ID, API_HASH) as client:
        channel = await client.get_entity(CHANNEL)

        async for msg in client.iter_messages(channel, limit=10):
            print("\n" + "=" * 72)
            print("MESSAGE ID:", msg.id)
            print("MESSAGE TEXT:")
            print((msg.message or "")[:500])

            print("\nREPLY / MEDIA INFORMATION:")
            print("Reply to:", getattr(msg, "reply_to", None))
            print("Grouped ID:", getattr(msg, "grouped_id", None))
            print("Forward info:", getattr(msg, "fwd_from", None))
            print("Media type:", type(msg.media).__name__ if msg.media else None)

            print("\nTEXT ENTITIES:")
            for entity in msg.entities or []:
                if isinstance(entity, MessageEntityTextUrl):
                    print("Hidden URL:", entity.url)
                elif isinstance(entity, MessageEntityUrl):
                    text = msg.message or ""
                    print("Visible URL:", text[entity.offset : entity.offset + entity.length])

            print("\nBUTTON MARKUP:")
            markup = msg.reply_markup
            if not markup:
                print("No reply markup.")
                continue

            safe_object_dump(markup)

            rows = getattr(markup, "rows", None)
            if not rows:
                print("No rows attribute or no rows.")
                continue

            for row_number, row in enumerate(rows):
                for button_number, button in enumerate(row.buttons):
                    print(f"\nBUTTON row={row_number}, column={button_number}")
                    safe_object_dump(button)


if __name__ == "__main__":
    asyncio.run(main())
