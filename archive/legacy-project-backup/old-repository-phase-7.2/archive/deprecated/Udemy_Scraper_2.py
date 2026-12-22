import json
import os
from telethon import TelegramClient
from telethon.tl.types import Message

# ============ CONFIG ============
# DEPRECATED: Use udemy_extractor.py instead. Credentials removed for security.
api_id = int(os.getenv("TELEGRAM_API_ID", "0"))
api_hash = os.getenv("TELEGRAM_API_HASH", "")
CHANNEL_USERNAME = "udemyzap"  # without @
MAX_MESSAGES = 5000

SEEN_FILE = "seen_messages.json"
OUTPUT_FILE = "udemy_links.txt"
# =================================


def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r") as f:
            return set(json.load(f))
    return set()


def save_seen(seen):
    with open(SEEN_FILE, "w") as f:
        json.dump(list(seen), f)


def save_udemy_link(url):
    if not os.path.exists(OUTPUT_FILE):
        open(OUTPUT_FILE, "w").close()

    with open(OUTPUT_FILE, "r") as f:
        if url in f.read():
            return

    with open(OUTPUT_FILE, "a") as f:
        f.write(url + "\n")

    print(f"✅ Saved: {url}")


def extract_udemy_from_button(msg):
    """
    Extracts Udemy link from Telegram inline buttons
    (Enroll Free button)
    """
    if not msg.reply_markup:
        return None

    for row in msg.reply_markup.rows:
        for button in row.buttons:
            if button.url and "udemy.com" in button.url:
                return button.url

    return None


async def main():
    seen = load_seen()

    async with TelegramClient("udemy_session", api_id, api_hash) as client:
        messages = await client.get_messages(
            CHANNEL_USERNAME,
            limit=MAX_MESSAGES
        )

        for msg in messages:
            if not isinstance(msg, Message):
                continue

            if msg.id in seen:
                continue

            seen.add(msg.id)

            udemy_link = extract_udemy_from_button(msg)
            if udemy_link:
                save_udemy_link(udemy_link)

    save_seen(seen)
    print("\n🎉 Done. All Udemy links extracted.")


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())