"""
Find the links in one Telegram message and decide which of them are saved.

The first matching rule applies:

1. A page on coursefolder.net or its subdomains is saved as ``coursefolder``.
2. A Udemy course page is saved as ``enroll_now``, because it already is the end of that path.
3. A button or a text with a hidden address is saved as ``enroll_now`` if it has a label:
   enroll, free, coupon, claim or get course.
4. The first address after the word "enroll" is saved as ``enroll_now`` if it is near.

All other links are only counted and never become jobs. Links to Telegram and other Udemy pages
are never saved, whatever their label says.
"""

import re
from bisect import bisect_left
from dataclasses import dataclass
from enum import StrEnum
from itertools import accumulate
from urllib.parse import urlsplit

from udemy_app.domain.telegram import Message
from udemy_app.domain.urls import normalize_url, parse_course_url
from udemy_app.errors import InvalidUrl
from udemy_app.services.discovery import FoundLink, Method, Source

NEAR = 250  # characters between the word "enroll" and the address

_TELEGRAM_HOSTS = ("t.me", "telegram.me", "telegram.dog", "telegram.org")
_SCHEME = re.compile(r"[a-z][a-z0-9+.-]*://|(?:mailto|tel|tg|ton):", re.IGNORECASE)
# Without a scheme, only the two known sites are certain enough to be an address.
_ADDRESS = re.compile(
    r"(?:https?://|(?<![\w.@/-])(?:[\w-]+\.)*(?:coursefolder\.net|udemy\.com)(?![\w-]|\.\w))"
    r"[^\s<>\"`\u200b-\u200f\u2060\ufeff]*",
    re.IGNORECASE,
)
_ENROLL = re.compile("enroll", re.IGNORECASE)
# "enroll" and "coupon" also count inside longer words (enrollment, couponcode). The others do not,
# because of words such as disclaimer, freedom and budget course.
_LABEL = re.compile(r"enroll|coupon|(?<![a-z])(?:free|claim(?:s|ed|ing)?|get courses?)(?![a-z])")
_BRACKETS = {")": "(", "]": "[", "}": "{"}


class IssueKind(StrEnum):
    REJECTED_ADDRESS = "rejected_address"
    BUTTON_WITHOUT_ADDRESS = "button_without_address"


@dataclass(frozen=True)
class Issue:
    """Something that needs attention. The reason never contains the address."""

    kind: IssueKind
    source: Source
    position: int
    reason: str


@dataclass(frozen=True)
class Extracted:
    links: tuple[FoundLink, ...]
    issues: tuple[Issue, ...]
    ignored: int  # links that no rule accepted


@dataclass(frozen=True)
class _Address:
    url: str
    source: Source
    position: int  # UTF-16 offset in the text, or the number of the button
    start: int = 0  # index in the Python string
    label: str = ""


def extract_links(message: Message) -> Extracted:
    in_text, near = _addresses_in_text(message)
    links, issues, ignored = [], [], 0
    for address in in_text + _addresses_of_buttons(message):
        labelled = address in near or _has_label(address.label)
        if not address.url:
            if labelled:
                issues.append(Issue(
                    IssueKind.BUTTON_WITHOUT_ADDRESS, address.source, address.position, "The button has no address."
                ))
            continue
        url = address.url if _SCHEME.match(address.url) else f"https://{address.url}"
        try:
            method = _method(url, labelled)
        except InvalidUrl as error:
            issues.append(Issue(IssueKind.REJECTED_ADDRESS, address.source, address.position, str(error)))
            continue
        if method is None:
            ignored += 1
        else:
            links.append(FoundLink(url, method, address.source, address.position))
    return Extracted(tuple(links), tuple(issues), ignored)


def _addresses_of_buttons(message: Message) -> list[_Address]:
    return [
        _Address((button.url or "").strip(), Source.BUTTON, number, label=button.text)
        for number, button in enumerate(message.buttons)
    ]


def _addresses_in_text(message: Message) -> tuple[list[_Address], set[_Address]]:
    """All addresses in the order of the text, and those that follow the word "enroll"."""
    text = message.text
    offsets = list(accumulate((2 if ord(c) > 0xFFFF else 1 for c in text), initial=0))
    found = []
    rest = list(text)  # the text without the addresses that were already found, same length
    for link in message.links:
        start, end = (bisect_left(offsets, n) for n in (link.offset, link.offset + link.length))
        marked = text[start:end]
        rest[start:end] = " " * len(marked)
        if link.url is not None:
            found.append(_Address(link.url.strip(), Source.HIDDEN_LINK, link.offset, start, marked))
        elif marked.strip():
            found.append(_Address(marked.strip(), Source.TEXT, link.offset, start))
    for match in _ADDRESS.finditer("".join(rest)):
        url = _without_punctuation(match[0])
        rest[match.start():match.end()] = " " * len(match[0])
        found.append(_Address(url, Source.TEXT, offsets[match.start()], match.start()))
    found.sort(key=lambda address: address.start)

    near = set()
    for word in _ENROLL.finditer("".join(rest)):
        following = next((a for a in found if a.start >= word.end()), None)
        if following and following.start - word.end() <= NEAR:
            near.add(following)
    return found, near


def _method(url: str, labelled: bool) -> Method | None:
    """The method for a link that is saved, None for any other link, or ``InvalidUrl``."""
    if not url.lower().startswith(("http://", "https://")):
        return None  # tg:, mailto: and similar never lead to a course page
    normalized = normalize_url(url)
    host = urlsplit(normalized).hostname or ""
    if _belongs_to(host, "coursefolder.net"):
        return Method.COURSEFOLDER
    if _belongs_to(host, "udemy.com"):
        return Method.ENROLL_NOW if _is_course(normalized) else None
    if any(_belongs_to(host, site) for site in _TELEGRAM_HOSTS):
        return None
    return Method.ENROLL_NOW if labelled else None


def _belongs_to(host: str, site: str) -> bool:
    return host == site or host.endswith(f".{site}")


def _is_course(url: str) -> bool:
    try:
        parse_course_url(re.sub("^http:", "https:", url))  # Udemy's old http links are still course links
    except InvalidUrl:
        return False
    return True


def _has_label(text: str) -> bool:
    """An address that is shown as the text is no label: its path can contain any word."""
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", _ADDRESS.sub(" ", text))  # ClaimNow is two words
    return _LABEL.search(" ".join(text.casefold().split())) is not None


def _without_punctuation(url: str) -> str:
    """Remove what belongs to the sentence: "(see https://example.com/a)." """
    while url:
        last = url[-1]
        opening = _BRACKETS.get(last)
        if last in ".,;:!?*'’”»…।" or (opening and url.count(last) > url.count(opening)):
            url = url[:-1]
        else:
            break
    return url
