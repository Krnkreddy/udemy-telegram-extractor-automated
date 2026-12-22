
"""
udemy_extractor.py
==================

PURPOSE
-------
Extract direct Udemy course URLs from Telegram messages in @udemyzap.

FEATURES
--------
1. Scans up to 5,000 messages.
2. Checks enrollment button URLs first.
3. Checks hidden text links and ordinary message URLs.
4. Ignores Telegram invite links and unrelated domains.
5. Deduplicates URLs in udemy_links.txt.
6. Saves progress in seen_messages.json.
7. Does NOT mark unresolved enrollment-button messages as seen.
8. Logs unresolved buttons for later investigation.
9. Includes offline tests: python udemy_extractor.py --test

IMPORTANT LIMITATION
--------------------
A button with no accessible URL or callback data cannot be
resolved by URL extraction alone. Use the diagnostic script to
identify what Telegram actually provides.

This version does not automatically click buttons or follow
intermediate websites.
"""

import asyncio
import json
import logging
import os
import re
import sys

from pathlib import Path
from urllib.parse import urlsplit

from telethon import TelegramClient
from telethon.errors import FloodWaitError, RPCError
from telethon.tl.types import MessageEntityTextUrl, MessageEntityUrl


# =========================================================
# CONFIGURATION
# =========================================================

API_ID = int(os.getenv("TELEGRAM_API_ID", "0"))
API_HASH = os.getenv("TELEGRAM_API_HASH", "").strip()

CHANNEL = "udemyzap"
MAX_MESSAGES = 5000

SEEN_FILE = Path("seen_messages.json")
OUTPUT_FILE = Path("udemy_links.txt")
LOG_FILE = Path("extractor.log")
SESSION_NAME = "udemy_session"


# =========================================================
# LOGGING
# =========================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
    ],
)

log = logging.getLogger("udemy-extractor")


# =========================================================
# URL VALIDATION
# =========================================================

def clean_url(url):
    """
    Remove common punctuation accidentally captured after a URL.

    Coupon parameters are retained.
    """
    return url.strip().rstrip(".,;!)]}>'\"")


def is_udemy_url(url):
    """
    Accept Udemy domains only.

    Examples accepted:
        https://www.udemy.com/course/example/
        https://udemy.com/course/example/?couponCode=ABC

    Examples rejected:
        https://t.me/udemyzap
        https://example.com/?next=udemy.com
        https://fakeudemy.com/course/example
    """
    try:
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").lower()

        return (
            parsed.scheme in ("http", "https")
            and (
                hostname == "udemy.com"
                or hostname.endswith(".udemy.com")
            )
        )
    except (ValueError, TypeError):
        return False


# =========================================================
# TELEGRAM BUTTON EXTRACTION
# =========================================================


def extract_button_url(message):
    """
    Extract the direct Udemy URL from a Telegram inline button.

    IMPORTANT:
    In your Telegram messages, Telethon returns:
        button.type.url

    It does NOT return:
        button.url

    This function supports both representations for compatibility.
    """

    markup = getattr(message, "reply_markup", None)

    if not markup:
        return None

    candidates = []

    for row in getattr(markup, "rows", []) or []:
        for button in getattr(row, "buttons", []):

            # Read the button label, e.g. "🚀 Enroll Free".
            label = (
                getattr(button, "text", "") or ""
            ).lower()

            # Older or alternative button representations.
            url = getattr(button, "url", None)

            # YOUR CASE: the actual URL is stored in button.type.url.
            button_type = getattr(button, "type", None)

            if not url and button_type is not None:
                url = getattr(button_type, "url", None)

            # Also support Web App buttons.
            if not url and button_type is not None:
                web_app = getattr(button_type, "url", None)
                if web_app:
                    url = web_app

            # Ignore buttons without an accessible destination.
            if not url:
                continue

            url = clean_url(url)

            # Never save Telegram invites or unrelated websites.
            if not is_udemy_url(url):
                continue

            # Prefer the enrollment button when multiple buttons exist.
            priority = 0 if (
                "enroll" in label or "free" in label
            ) else 1

            candidates.append((priority, url))

    if not candidates:
        return None

    candidates.sort(key=lambda item: item[0])

    # Return the URL, including its couponCode query parameter.
    return candidates[0][1]


# =========================================================
# MESSAGE TEXT / ENTITY EXTRACTION
# =========================================================

def extract_text_urls(message):
    """
    Collect URLs from visible text, hidden text links, and URL entities.

    Telegram's formatted text can contain a clickable link whose
    displayed label differs from its actual URL.
    """
    results = []
    text = message.message or ""

    # Hidden links: e.g. [Enroll here](https://www.udemy.com/...)
    for entity in message.entities or []:
        if isinstance(entity, MessageEntityTextUrl):
            results.append(entity.url)

        elif isinstance(entity, MessageEntityUrl):
            results.append(
                text[
                    entity.offset:
                    entity.offset + entity.length
                ]
            )

    # Also search plain text for ordinary URLs.
    results.extend(
        re.findall(r"https?://[^\s<>\"']+", text)
    )

    for raw_url in results:
        url = clean_url(raw_url)

        if is_udemy_url(url):
            yield url


def extract_udemy_url(message):
    """
    Complete extraction priority:

    1. Direct Udemy URL on an inline button.
    2. Direct Udemy URL attached to message text.
    3. No result.

    Intermediate redirect websites are intentionally not followed
    by this version.
    """
    url = extract_button_url(message)

    if url:
        return url

    for url in extract_text_urls(message):
        return url

    return None


def has_enroll_button(message):
    """
    Detect an enrollment-labelled button, even if its URL is missing.

    This lets the main loop distinguish an unresolved enrollment
    message from an ordinary message that contains no course link.
    """
    markup = getattr(message, "reply_markup", None)

    for row in getattr(markup, "rows", []) or []:
        for button in getattr(row, "buttons", []):
            label = (
                getattr(button, "text", "") or ""
            ).lower()

            if "enroll" in label:
                return True

    return False


# =========================================================
# PERSISTENT STATE
# =========================================================

def load_seen():
    """
    Load previously processed message IDs.

    Supports both:
        [123, 124, 125]
    and:
        {"seen_ids": ["123", "124"]}
    """
    if not SEEN_FILE.exists():
        return set()

    try:
        data = json.loads(SEEN_FILE.read_text(encoding="utf-8"))

        if isinstance(data, list):
            return {str(item) for item in data}

        if isinstance(data, dict):
            return {str(item) for item in data.get("seen_ids", [])}

    except (OSError, json.JSONDecodeError) as exc:
        log.error("Unable to load seen IDs: %s", exc)

    return set()


def save_seen(seen):
    """Write progress atomically to reduce the chance of file corruption."""
    temp = SEEN_FILE.with_suffix(".tmp")

    temp.write_text(
        json.dumps({"seen_ids": sorted(seen)}, indent=2),
        encoding="utf-8",
    )

    temp.replace(SEEN_FILE)


def load_existing_urls():
    """Read URLs already saved in the output file."""
    if not OUTPUT_FILE.exists():
        return set()

    return {
        line.strip()
        for line in OUTPUT_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


def save_url(url, existing):
    """
    Append only a new URL.

    Returns True when written and False when it was already present.
    """
    if url in existing:
        log.info("Duplicate URL skipped: %s", url)
        return False

    with OUTPUT_FILE.open("a", encoding="utf-8") as file:
        file.write(url + "\n")
        file.flush()
        os.fsync(file.fileno())

    existing.add(url)
    log.info("SAVED: %s", url)
    return True


# =========================================================
# MESSAGE PROCESSING
# =========================================================

async def main():
    if not API_ID or not API_HASH:
        raise SystemExit(
            "Set TELEGRAM_API_ID and TELEGRAM_API_HASH first."
        )

    seen = load_seen()
    existing = load_existing_urls()

    stats = {
        "visited": 0,
        "saved": 0,
        "duplicates": 0,
        "no_link": 0,
        "unresolved": 0,
        "errors": 0,
    }

    log.info("Starting extractor for @%s", CHANNEL)
    log.info("Scan limit: %s", MAX_MESSAGES)
    log.info("Previously seen: %s", len(seen))
    log.info("Existing URLs: %s", len(existing))

    async with TelegramClient(
        SESSION_NAME, API_ID, API_HASH
    ) as client:

        entity = await client.get_entity(CHANNEL)

        async for message in client.iter_messages(
            entity,
            limit=MAX_MESSAGES,
            reverse=True,
        ):
            if not message or not message.id:
                continue

            stats["visited"] += 1
            message_id = str(message.id)

            if message_id in seen:
                continue

            try:
                url = extract_udemy_url(message)

                if url:
                    if save_url(url, existing):
                        stats["saved"] += 1
                    else:
                        stats["duplicates"] += 1

                    # Save successful messages so they won't be repeated.
                    seen.add(message_id)
                    save_seen(seen)

                elif has_enroll_button(message):
                    # CRITICAL:
                    # Do not mark this message as seen.
                    # The button exists, but its destination is unknown.
                    # This allows another run to retry it after the
                    # extraction logic is improved.
                    stats["unresolved"] += 1

                    log.warning(
                        "Unresolved Enroll button: message %s; "
                        "inspect it with inspect_telegram_buttons.py",
                        message.id,
                    )

                else:
                    # This message has no recognizable enrollment
                    # button and no direct Udemy URL. Mark it seen
                    # to avoid scanning irrelevant messages forever.
                    stats["no_link"] += 1
                    seen.add(message_id)
                    save_seen(seen)

            except FloodWaitError as exc:
                log.warning(
                    "Telegram requested a wait of %s seconds.",
                    exc.seconds,
                )
                await asyncio.sleep(exc.seconds + 1)

            except RPCError:
                stats["errors"] += 1
                log.exception(
                    "Telegram API error for message %s",
                    message.id,
                )

            except Exception:
                stats["errors"] += 1
                log.exception(
                    "Unexpected error for message %s",
                    message.id,
                )

            if stats["visited"] % 100 == 0:
                log.info(
                    "Progress: %s/%s",
                    stats["visited"],
                    MAX_MESSAGES,
                )

    log.info("=" * 55)
    log.info("FINAL SUMMARY")
    for name, value in stats.items():
        log.info("%s: %s", name, value)

    log.info("Total unique output URLs: %s", len(existing))
    log.info("Output: %s", OUTPUT_FILE.resolve())
    log.info("Seen IDs: %s", SEEN_FILE.resolve())
    log.info("=" * 55)


# =========================================================
# OFFLINE UNIT TESTS
# =========================================================


def run_tests():
    """
    Offline tests. No Telegram login is required.

    Run:
        py .\Resourses\udemy_extractor.py --test
    """

    from types import SimpleNamespace

    def make_message(button):
        return SimpleNamespace(
            reply_markup=SimpleNamespace(
                rows=[
                    SimpleNamespace(buttons=[button])
                ]
            ),
            message="",
            entities=[],
        )

    # Test 1: Accept a valid Udemy course URL.
    assert is_udemy_url(
        "https://www.udemy.com/course/python/"
        "?couponCode=TEST123"
    )

    # Test 2: Reject Telegram invite links.
    assert not is_udemy_url("https://t.me/udemyzap")

    # Test 3: Reject lookalike domains.
    assert not is_udemy_url(
        "https://fakeudemy.com/course/python/"
    )

    # Test 4: YOUR ACTUAL CASE — URL stored in button.type.url.
    expected_url = (
        "https://www.udemy.com/course/python/"
        "?couponCode=TEST123"
    )

    button = SimpleNamespace(
        text="🚀 Enroll Free",
        type=SimpleNamespace(url=expected_url),
    )

    assert extract_udemy_url(make_message(button)) == expected_url

    # Test 5: Support the older button.url representation.
    old_button = SimpleNamespace(
        text="Enroll Free",
        url=expected_url,
        type=None,
    )

    assert extract_udemy_url(make_message(old_button)) == expected_url

    # Test 6: Do not extract an unrelated Telegram button.
    invite_button = SimpleNamespace(
        text="Join channel",
        type=SimpleNamespace(url="https://t.me/udemyzap"),
    )

    assert extract_udemy_url(make_message(invite_button)) is None

    # Test 7: An enrollment button with no URL is unresolved.
    unknown_button = SimpleNamespace(
        text="🚀 Enroll Free",
        type=None,
    )

    unknown_message = make_message(unknown_button)

    assert extract_udemy_url(unknown_message) is None
    assert has_enroll_button(unknown_message)

    print("All 7 offline tests passed.")


if __name__ == "__main__":
    if "--test" in sys.argv:
        run_tests()
    else:
        asyncio.run(main())