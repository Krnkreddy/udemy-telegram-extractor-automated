"""
What the collector needs from Telegram, and how it can fail.

Nothing here depends on Telethon, so the collector can be tested with a simulated Telegram.
A gateway sends one request at a time, never waits by itself and never repeats a request:
the collector decides that.

Complete answers
----------------
The collector moves its reading position to the newest entry of a page and never looks back. It
cannot see that an entry is missing, because gaps between the numbers are normal. So a gateway
must follow these rules:

* Every entry of Telegram's answer appears in exactly one group of the ``Page``: a message that was
  read in ``messages`` (also without text), a deleted one in ``empty_ids``, and one that exists but
  is not accessible or could not be converted in ``unreadable_ids``.
* A number may be left out only if Telegram's own complete answer does not contain it.
* An answer that is cut off, cancelled, late or uncertain in any other way is never returned as a
  page, not even in part. The gateway raises ``IncompleteAnswer`` or ``ConnectionLost``.
* The start of the first collection decides which messages are never read. ``last_id_before`` follows
  the same rules: when in doubt it raises ``IncompleteAnswer``. The collector asks for the message
  itself and checks its time, but it has to believe that time.

The right time
--------------
The start of the first collection and the end of each wait come from the computer's clock. Only
Telegram's time can show that this clock is wrong. So a gateway compares them before each request
and again after its answer. If they differ, it raises ``WrongClock`` and returns nothing. Only a
``RateLimited`` is passed on in any case, because Telegram's wait must not get lost.

The clock can still change after that. So the collector has each time checked with ``check_time``
before it saves it.

The simulated Telegram of the tests cannot prove that the real one behaves like this. The real
gateway must therefore pass its own acceptance test with real Telethon objects before it is used:
several pages in a row, gaps in the numbers, deleted messages, pages of only deleted messages,
partial answers, the start of the first collection, and an interruption during each kind of request.
"""

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Protocol

from udemy_app.domain.telegram import Channel, Page
from udemy_app.errors import AppError


class Gateway(Protocol):
    def find_channel(self, channel: Channel) -> Channel:
        """What Telegram knows now about a saved channel."""

    def newest_page(self, channel: Channel, limit: int) -> Page:
        """
        The newest entries of the channel, without leaving one out in between.

        ``after`` is exactly the number before the oldest entry of the page. A channel without any
        entry gives an empty page with ``after`` = None.
        """

    def next_page(self, channel: Channel, after: int, limit: int) -> Page:
        """
        The oldest entries that follow ``after``, without leaving one out. ``Page.after`` is ``after``.

        Not the newest ones: if there are more than ``limit``, the page ends early and the next
        request continues there. An empty page means that nothing follows.
        """

    def last_id_before(self, channel: Channel, moment: datetime) -> int:
        """
        The number of the last message that was posted before a time, or 0 if there is none.

        Only a message that ``messages`` can return with its time counts. Deleted and unreadable ones
        are passed over: then the history starts a little earlier and nothing is lost.
        """

    def messages(self, channel: Channel, ids: Sequence[int]) -> Page:
        """Exactly these messages, each in one of the three groups, with ``after`` = None."""

    def check_time(self, moment: datetime) -> None:
        """
        Raise ``WrongClock`` if ``moment``, read from the computer's clock just now, is not Telegram's time.

        It sends no request. When in doubt, for example before the first answer, the time is wrong.
        """


class GatewayError(AppError):
    """Base of all errors of a gateway. ``reason`` is saved, so it never contains private data."""

    reason = "telegram_error"


class ConnectionLost(GatewayError):
    """No connection, or no answer in time. Trying again can help."""

    reason = "connection_lost"


class IncompleteAnswer(GatewayError):
    """Telegram answered, but it is not certain that nothing is missing. Trying again can help."""

    reason = "incomplete_answer"


class RateLimited(GatewayError):
    """Telegram asks the program to wait."""

    reason = "rate_limited"

    def __init__(self, seconds: int) -> None:
        super().__init__(f"Telegram asks to wait for {seconds} seconds.")
        self.seconds = seconds


class Cause(StrEnum):
    """What Telegram says about a channel that is not available."""

    PRIVATE = "private"  # not a member, or removed: Telegram does not tell the difference
    BANNED = "banned"
    FORBIDDEN = "forbidden"
    UNKNOWN_CHANNEL = "unknown_channel"  # above all an access value that is not valid for this sign-in
    UNUSED_NAME = "unused_name"
    INVALID_NAME = "invalid_name"
    NOT_FOUND = "not_found"  # no error from Telegram, but no usable channel either


class ChannelUnavailable(GatewayError):
    """The channel is private, was removed or changed its name. Other channels are not affected."""

    reason = "channel_unavailable"

    def __init__(self, cause: Cause = Cause.NOT_FOUND) -> None:
        super().__init__()
        self.cause = cause


class AccessDenied(GatewayError):
    """No request can succeed until the user does something."""


class NotSignedIn(AccessDenied):
    reason = "not_signed_in"


class AccountLimited(AccessDenied):
    reason = "account_limited"


class ApiIdRefused(AccessDenied):
    reason = "api_id_refused"


class WrongClock(AccessDenied):
    """The computer's clock differs from Telegram's time."""

    reason = "wrong_clock"


# For the user, by the reason of the error.
EXPLAINED = {
    "connection_lost": "There is no connection to Telegram, or it did not answer in time.",
    "incomplete_answer": "Telegram's answer was not complete.",
    "not_signed_in": "Telegram does not accept this session any more. Run logout, then login.",
    "account_limited": "Telegram has limited this account. Open the Telegram app for details.",
    "api_id_refused": "Telegram refuses the configured API ID or hash.",
    "wrong_clock": "The computer's clock differs from Telegram's time by more than a minute. Correct it first.",
}
