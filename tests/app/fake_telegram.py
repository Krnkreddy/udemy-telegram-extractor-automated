"""A simulated Telegram with invented messages. It has no connection to anything."""

from datetime import datetime, timedelta, timezone

from udemy_app.domain.telegram import Channel, Message, Page
from udemy_app.telegram.gateway import ChannelUnavailable

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
FOLDER = "https://coursefolder.net/"
DELETED, UNREADABLE = "deleted", "unreadable"


def message(number, text=None, *, days=1.0, **details):
    """By default a message of yesterday with one CourseFolder link."""
    return Message(
        number, f"{FOLDER}{number}" if text is None else text, posted_at=NOW - timedelta(days=days), **details
    )


class FakeTelegram:
    def __init__(self):
        self.channels = {}  # number: Channel
        self.history = {}  # number of the channel: {number of the message: Message, DELETED or UNREADABLE}
        self.requests = []
        self.before = None  # called before each answer; it can raise an error or change the history

    def add(self, channel, *messages, **others):
        """``others`` are entries such as ``n12=DELETED``."""
        self.channels[channel.telegram_id] = channel
        entries = {m.id: m for m in messages} | {int(name[1:]): entry for name, entry in others.items()}
        self.history[channel.telegram_id] = entries

    def names(self):
        return [name for name, *_ in self.requests]

    def _request(self, name, *details):
        self.requests.append((name, *details))
        if self.before:
            self.before(name, len(self.requests))

    def _page(self, channel, ids, after):
        entries = [(n, self.history[channel.telegram_id].get(n, DELETED)) for n in ids]
        return Page(
            tuple(e for _, e in reversed(entries) if isinstance(e, Message)),  # Telegram sends the newest first
            tuple(n for n, e in entries if e == DELETED),
            tuple(n for n, e in entries if e == UNREADABLE),
            after,
        )

    def find_channel(self, channel):
        self._request("find_channel", channel.telegram_id)
        if channel.telegram_id not in self.channels:
            raise ChannelUnavailable
        return self.channels[channel.telegram_id]

    def newest_page(self, channel, limit):
        self._request("newest_page", channel.telegram_id)
        ids = sorted(self.history[channel.telegram_id])[-limit:]
        return self._page(channel, ids, ids[0] - 1 if ids else None)

    def next_page(self, channel, after, limit):
        self._request("next_page", channel.telegram_id, after)
        return self._page(channel, sorted(n for n in self.history[channel.telegram_id] if n > after)[:limit], after)

    def last_id_before(self, channel, moment):
        self._request("last_id_before", channel.telegram_id, moment)
        entries = [e for e in self.history[channel.telegram_id].values() if isinstance(e, Message) and e.posted_at]
        return max((e.id for e in entries if e.posted_at < moment), default=0)

    def check_time(self, moment):
        """The simulated time is always right."""

    def messages(self, channel, ids):
        self._request("messages", channel.telegram_id, *ids)
        return self._page(channel, ids, None)


def example_telegram():
    """Two channels with old and new messages, a gap, a shared link and entries without a message."""
    telegram = FakeTelegram()
    telegram.add(
        Channel(-1, "one", "One"), message(3, days=8), *(message(n) for n in (5, 6, 7, 9, 10, 14, 15)),
        n8=DELETED, n11=UNREADABLE,
    )
    telegram.add(Channel(-2, "two", "Two"), message(1, f"{FOLDER}5"), message(2, "Hello https://example.com/x"))
    return telegram
