"""
Conservative rules for addresses.

``normalize_url`` only joins addresses that certainly mean the same. When in doubt,
two addresses stay different: opening a page twice is better than losing a link.
"""

import re
from dataclasses import dataclass
from urllib.parse import quote, unquote, unquote_plus, urlsplit

from udemy_app.errors import InvalidUrl

MAX_LENGTH = 4096  # the longest Telegram message
TRACKING = frozenset({
    "fbclid", "gclid", "gclsrc", "dclid", "msclkid", "yclid", "igshid", "mc_cid", "mc_eid", "_ga", "_gl",
})
UDEMY_HOSTS = frozenset({"udemy.com", "www.udemy.com"})
_LOCAL_SUFFIXES = ("localhost", "local", "internal", "intranet", "lan", "home.arpa")
_LABEL = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?")
_PRINTABLE_ASCII = "".join(map(chr, range(0x21, 0x7F)))


@dataclass(frozen=True)
class CourseUrl:
    url: str
    slug: str
    coupon: str | None


def normalize_url(raw: str) -> str:
    """Return the normalized address, or raise ``InvalidUrl``."""
    text = raw.strip()
    if not text or len(text) > MAX_LENGTH:
        raise InvalidUrl("The address is empty or too long.")
    if any(c.isspace() or not c.isprintable() for c in text) or "\\" in text:
        raise InvalidUrl("The address contains a space, a control character or a backslash.")
    try:
        parts = urlsplit(text)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise InvalidUrl("The address is malformed.") from None
    if parts.scheme not in ("http", "https"):  # urlsplit returns it in lower case
        raise InvalidUrl("Only http and https addresses are accepted.")
    if "@" in parts.netloc:
        raise InvalidUrl("Addresses with a user name or password are not accepted.")
    host = _public_host(host)
    if port is not None and port != {"http": 80, "https": 443}[parts.scheme]:
        host = f"{host}:{port}"
    kept = [item for item in parts.query.split("&") if not _is_tracking(item)]
    query = _encode("&".join(kept))
    return f"{parts.scheme}://{host}{_encode(parts.path) or '/'}" + (f"?{query}" if query else "")


def parse_course_url(raw: str) -> CourseUrl:
    """Return the parts of an exact Udemy course address, or raise ``InvalidUrl``."""
    url = normalize_url(raw)
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in UDEMY_HOSTS:
        raise InvalidUrl("This is not a secure udemy.com address.")
    match = re.fullmatch(r"/course/([^/]+)/?", parts.path)
    slug = unquote(match[1]) if match else ""
    if not slug or not slug.isprintable() or any(c in " ./\\?#%" for c in slug):
        raise InvalidUrl("This udemy.com address is not a course page.")
    coupon = None
    for item in parts.query.split("&"):
        name, _, value = item.partition("=")
        if unquote_plus(name).lower() == "couponcode" and value:
            coupon = unquote_plus(value)
            break
    return CourseUrl(url, slug, coupon)


def _public_host(host: str | None) -> str:
    """The host in lower case. Local names and numeric addresses are never course sites."""
    try:
        host = (host or "").removesuffix(".").encode("idna").decode("ascii").lower()
    except UnicodeError:
        raise InvalidUrl("The host name is malformed.") from None
    labels = host.split(".")
    if len(host) > 253 or not all(_LABEL.fullmatch(label) for label in labels):
        raise InvalidUrl("The host name is malformed, missing or a numeric address.")
    # Browsers read 127.1, 2130706433 and 0x7f.1 as numeric addresses: their last part is a number.
    if re.fullmatch(r"[0-9]+|0x[0-9a-f]*", labels[-1]):
        raise InvalidUrl("Numeric addresses are not accepted.")
    if len(labels) < 2 or any(host == s or host.endswith(f".{s}") for s in _LOCAL_SUFFIXES):
        raise InvalidUrl("Local network addresses are not accepted.")
    return host


def _is_tracking(item: str) -> bool:
    name = unquote_plus(item.partition("=")[0]).lower()
    return name in TRACKING or name.startswith("utm_")


def _encode(text: str) -> str:
    """Encode other scripts the way browsers do. Everything already in ASCII stays as it is."""
    return quote(text, safe=_PRINTABLE_ASCII)
