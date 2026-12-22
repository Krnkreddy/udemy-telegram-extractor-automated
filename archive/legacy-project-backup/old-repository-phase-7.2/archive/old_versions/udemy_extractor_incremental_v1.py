"""
udemy_extractor.py
==================

Extract direct Udemy URLs from @udemyzap and optionally resolve
indirect "Enroll Free" links through Playwright.

Run:
    py ./Resourses/udemy_extractor.py --test
    py ./Resourses/udemy_extractor.py

Credentials are read from TELEGRAM_API_ID and TELEGRAM_API_HASH.
Existing udemy_links.txt is appended to, never overwritten.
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

# ---------------------------- Configuration ----------------------------

API_ID = int(os.getenv("TELEGRAM_API_ID", "0"))
API_HASH = os.getenv("TELEGRAM_API_HASH", "").strip()

CHANNEL = "udemyzap"
MAX_MESSAGES = 5000
SEEN_FILE = Path("seen_messages.json")
OUTPUT_FILE = Path("udemy_links.txt")
LOG_FILE = Path("extractor.log")
SESSION_NAME = "udemy_session"

ENROLL_LABELS = ("enroll", "free", "coupon", "claim", "get course")
MAX_RESOLVE_RETRIES = 3
NAV_TIMEOUT_MS = 20000

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
    ],
)
log = logging.getLogger("udemy-extractor")


# ------------------------------- URL helpers -------------------------------

def clean_url(url):
    """Remove trailing punctuation without removing coupon query parameters."""
    return (url or "").strip().rstrip(".,;!)]}>'\"")


def is_http_url(url):
    try:
        parsed = urlsplit(url)
        return parsed.scheme in ("http", "https") and bool(parsed.hostname)
    except (ValueError, TypeError):
        return False


def is_udemy_url(url):
    """Accept Udemy itself and its subdomains, but reject lookalike domains."""
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        return (
            parsed.scheme in ("http", "https")
            and (host == "udemy.com" or host.endswith(".udemy.com"))
        )
    except (ValueError, TypeError):
        return False


def label_is_enroll(label):
    label = (label or "").lower()
    return any(word in label for word in ENROLL_LABELS)


# -------------------------- Telegram URL extraction --------------------------

def button_url(button):
    """Telethon's URL button commonly stores its destination in button.type.url."""
    url = getattr(button, "url", None)
    button_type = getattr(button, "type", None)
    if not url and button_type is not None:
        url = getattr(button_type, "url", None)
    return clean_url(url) if url else None


def extract_button_udemy_url(message):
    """Prefer a direct Udemy URL on an inline button."""
    markup = getattr(message, "reply_markup", None)
    candidates = []

    for row in getattr(markup, "rows", []) or []:
        for button in getattr(row, "buttons", []) or []:
            url = button_url(button)
            if url and is_udemy_url(url):
                priority = 0 if label_is_enroll(getattr(button, "text", "")) else 1
                candidates.append((priority, url))

    candidates.sort(key=lambda item: item[0])
    return candidates[0][1] if candidates else None


def extract_text_urls(message):
    """Yield direct Udemy URLs in visible text, hidden links, and URL entities."""
    text = getattr(message, "message", "") or ""
    results = []

    for entity in getattr(message, "entities", []) or []:
        if isinstance(entity, MessageEntityTextUrl):
            results.append(entity.url)
        elif isinstance(entity, MessageEntityUrl):
            results.append(text[entity.offset:entity.offset + entity.length])

    results.extend(re.findall(r"https?://[^\s<>\"']+", text, flags=re.I))

    for raw in results:
        url = clean_url(raw)
        if is_udemy_url(url):
            yield url


def extract_direct_udemy_url(message):
    """Return a direct course URL, if the message already exposes one."""
    url = extract_button_udemy_url(message)
    if url:
        return url
    return next(extract_text_urls(message), None)


def extract_indirect_enroll_url(message):
    """
    Return an external URL only when it is attached to an enrollment/coupon
    button or explicitly shown after an enrollment-related word.
    It will be resolved only if Playwright is installed.
    """
    markup = getattr(message, "reply_markup", None)
    for row in getattr(markup, "rows", []) or []:
        for button in getattr(row, "buttons", []) or []:
            label = getattr(button, "text", "") or ""
            url = button_url(button)
            if label_is_enroll(label) and url and is_http_url(url) and not is_udemy_url(url):
                return url

    text = getattr(message, "message", "") or ""
    match = re.search(
        r"(?:enroll|enroll now|enroll free|get free coupon|claim coupon)"
        r"[\s\S]{0,250}?(https?://[^\s<>\"']+)",
        text,
        flags=re.I,
    )
    if match:
        url = clean_url(match.group(1))
        if is_http_url(url) and not is_udemy_url(url):
            return url
    return None


def has_enroll_button(message):
    markup = getattr(message, "reply_markup", None)
    for row in getattr(markup, "rows", []) or []:
        for button in getattr(row, "buttons", []) or []:
            if "enroll" in (getattr(button, "text", "") or "").lower():
                return True
    return False


# ------------------------------- Saved state -------------------------------

def load_seen():
    """Read prior IDs; supports the list format from older script versions."""
    if not SEEN_FILE.exists():
        return set()
    try:
        data = json.loads(SEEN_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return {str(item) for item in data}
        if isinstance(data, dict):
            return {str(item) for item in data.get("seen_ids", [])}
    except (OSError, json.JSONDecodeError) as exc:
        log.error("Could not read %s: %s", SEEN_FILE, exc)
    return set()


def save_seen(seen):
    """Atomically write progress so a partial write is less likely to corrupt state."""
    temp = SEEN_FILE.with_suffix(".tmp")
    temp.write_text(json.dumps({"seen_ids": sorted(seen)}, indent=2), encoding="utf-8")
    temp.replace(SEEN_FILE)


def load_existing_urls():
    if not OUTPUT_FILE.exists():
        return set()
    return {
        line.strip()
        for line in OUTPUT_FILE.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


def save_url(url, existing):
    """Append a URL only if it is not already present."""
    url = clean_url(url)
    if not is_udemy_url(url):
        return False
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


# -------------------------- Optional Playwright resolver --------------------------

async def resolve_indirect_url(browser, source_url):
    """
    Resolve an enrollment/coupon URL to a Udemy URL with retries.
    A shared browser is reused for efficiency; each URL gets its own page.
    The resolver follows normal redirects and scans page links, but does not
    click arbitrary page controls.
    """
    page = await browser.new_page()
    try:
        for attempt in range(1, MAX_RESOLVE_RETRIES + 1):
            try:
                await page.goto(
                    source_url,
                    timeout=NAV_TIMEOUT_MS,
                    wait_until="domcontentloaded",
                )
                await page.wait_for_timeout(500)

                if is_udemy_url(page.url):
                    return clean_url(page.url)

                for anchor in await page.query_selector_all("a[href]"):
                    try:
                        href = clean_url(await anchor.get_attribute("href"))
                        if href and is_udemy_url(href):
                            return href
                    except Exception:
                        continue

            except Exception as exc:
                log.warning(
                    "Resolve attempt %s/%s failed for %s: %s",
                    attempt, MAX_RESOLVE_RETRIES, source_url, exc,
                )
                await asyncio.sleep(0.5 * attempt)

        log.warning("Could not resolve indirect link: %s", source_url)
        return None
    finally:
        try:
            await page.close()
        except Exception:
            pass


# -------------------------------- Main workflow --------------------------------

async def main():
    if not API_ID or not API_HASH:
        raise SystemExit("Set TELEGRAM_API_ID and TELEGRAM_API_HASH first.")

    seen = load_seen()
    existing = load_existing_urls()
    stats = {
        "visited": 0,
        "saved": 0,
        "duplicates": 0,
        "no_link": 0,
        "queued_for_resolution": 0,
        "unresolved": 0,
        "errors": 0,
    }
    pending = []  # (message_id, indirect_url); mark seen only after resolution succeeds.

    log.info("Starting incremental extractor for @%s", CHANNEL)
    log.info("Checking up to %s newest messages", MAX_MESSAGES)
    log.info("Previously seen IDs: %s", len(seen))
    log.info("Existing output URLs: %s", len(existing))

    async with TelegramClient(SESSION_NAME, API_ID, API_HASH) as client:
        entity = await client.get_entity(CHANNEL)

        # Newest first. Stop at the first previously processed message.
        # This makes ordinary daily runs incremental rather than rescanning history.
        async for message in client.iter_messages(entity, limit=MAX_MESSAGES):
            if not message or not message.id:
                continue

            message_id = str(message.id)
            if message_id in seen:
                break

            stats["visited"] += 1
            try:
                url = extract_direct_udemy_url(message)
                if url:
                    if save_url(url, existing):
                        stats["saved"] += 1
                    else:
                        stats["duplicates"] += 1
                    seen.add(message_id)
                    save_seen(seen)
                    continue

                indirect = extract_indirect_enroll_url(message)
                if indirect:
                    pending.append((message_id, indirect))
                    stats["queued_for_resolution"] += 1
                    log.info("Queued indirect enrollment link from message %s: %s",
                             message.id, indirect)
                    continue

                if has_enroll_button(message):
                    # Keep unresolved enroll-button messages eligible for a future retry.
                    stats["unresolved"] += 1
                    log.warning("Enroll button has no usable URL (message %s)", message.id)
                else:
                    stats["no_link"] += 1
                    seen.add(message_id)
                    save_seen(seen)

            except FloodWaitError as exc:
                log.warning("Telegram requested a wait of %s seconds", exc.seconds)
                await asyncio.sleep(exc.seconds + 1)
            except RPCError:
                stats["errors"] += 1
                log.exception("Telegram API error for message %s", message.id)
            except Exception:
                stats["errors"] += 1
                log.exception("Unexpected error for message %s", message.id)

    # Only start Playwright if indirect links were actually found.
    if pending:
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            log.error(
                "Found %s indirect links, but Playwright is not installed. "
                "Install with: py -m pip install playwright; then: py -m playwright install chromium",
                len(pending),
            )
            stats["unresolved"] += len(pending)
        else:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(
                    headless=True, args=["--no-sandbox"]
                )
                try:
                    for message_id, source_url in pending:
                        resolved = await resolve_indirect_url(browser, source_url)
                        if resolved:
                            if save_url(resolved, existing):
                                stats["saved"] += 1
                            else:
                                stats["duplicates"] += 1
                            seen.add(message_id)
                            save_seen(seen)
                        else:
                            # Do not mark it seen; a later run can retry.
                            stats["unresolved"] += 1
                finally:
                    await browser.close()

    log.info("=" * 55)
    log.info("FINAL SUMMARY")
    for name, value in stats.items():
        log.info("%s: %s", name, value)
    log.info("Total unique output URLs: %s", len(existing))
    log.info("Output: %s", OUTPUT_FILE.resolve())
    log.info("Seen IDs: %s", SEEN_FILE.resolve())
    log.info("=" * 55)


# -------------------------------- Offline tests --------------------------------

def run_tests():
    from types import SimpleNamespace

    def make_message(button=None, text="", entities=None):
        markup = None
        if button is not None:
            markup = SimpleNamespace(rows=[SimpleNamespace(buttons=[button])])
        return SimpleNamespace(
            reply_markup=markup,
            message=text,
            entities=entities or [],
        )

    expected = "https://www.udemy.com/course/python/?couponCode=TEST123"
    assert is_udemy_url(expected)
    assert not is_udemy_url("https://t.me/udemyzap")
    assert not is_udemy_url("https://fakeudemy.com/course/python/")
    assert not is_udemy_url("https://example.com/?next=udemy.com")

    # Current Telethon representation: button.type.url.
    button = SimpleNamespace(
        text="🚀 Enroll Free",
        type=SimpleNamespace(url=expected),
    )
    assert extract_direct_udemy_url(make_message(button)) == expected

    # Compatibility with older representations: button.url.
    old_button = SimpleNamespace(text="Enroll Free", url=expected, type=None)
    assert extract_direct_udemy_url(make_message(old_button)) == expected

    # Ignore non-Udemy buttons.
    invite = SimpleNamespace(
        text="Join channel",
        type=SimpleNamespace(url="https://t.me/udemyzap"),
    )
    assert extract_direct_udemy_url(make_message(invite)) is None

    # An indirect URL is queued only for an enrollment-labelled button.
    indirect = SimpleNamespace(
        text="🚀 Enroll Free",
        type=SimpleNamespace(url="https://example.org/course/123"),
    )
    assert extract_indirect_enroll_url(make_message(indirect)) == "https://example.org/course/123"

    unknown = SimpleNamespace(text="🚀 Enroll Free", type=None)
    unknown_message = make_message(unknown)
    assert extract_direct_udemy_url(unknown_message) is None
    assert has_enroll_button(unknown_message)

    print("All 8 offline tests passed.")


if __name__ == "__main__":
    if "--test" in sys.argv:
        run_tests()
    else:
        asyncio.run(main())
