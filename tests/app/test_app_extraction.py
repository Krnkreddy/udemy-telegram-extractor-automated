"""Links in Telegram messages. All messages are invented; no database and no Telethon is used."""

import pytest

from udemy_app.domain.extraction import NEAR, extract_links
from udemy_app.domain.telegram import Button, Message, TextLink
from udemy_app.domain.urls import normalize_url

FOLDER = "https://coursefolder.net/python-basics"
COURSE = "https://www.udemy.com/course/python-basics/?couponCode=ABC"
OTHER = "https://blog.example.com/python"


def units(text):
    return len(text.encode("utf-16-le")) // 2


def mark(text, part, url=None):
    """What Telegram sends for a marked part of the text."""
    return TextLink(units(text[:text.index(part)]), units(part), url)


def saved(message):
    return [(link.url, str(link.method), str(link.source), link.position) for link in extract_links(message).links]


def methods(message):
    return [str(link.method) for link in extract_links(message).links]


def issues(message):
    return [(str(i.kind), str(i.source), i.position) for i in extract_links(message).issues]


# Where links are found

@pytest.mark.parametrize("before", ["", "New: ", "🎉🎉 ", "👨‍👩‍👧 𝗡𝗲𝘄 ", "नया कोर्स: "])
@pytest.mark.parametrize("marked", [True, False])
def test_visible_address_after_any_text(before, marked):
    text = f"{before}{FOLDER} 🎉 end"
    message = Message(1, text, (mark(text, FOLDER),) if marked else ())
    assert saved(message) == [(FOLDER, "coursefolder", "text", units(before))]


def test_all_links_of_a_message_are_kept_in_order():
    text = f"🎉 {FOLDER}\nनया here\n{COURSE}\n{FOLDER}2"
    message = Message(
        1, text, (mark(text, COURSE), mark(text, "here", f"{FOLDER}3")), (Button("Open", f"{FOLDER}4"),)
    )
    assert saved(message) == [
        (FOLDER, "coursefolder", "text", 3),
        (f"{FOLDER}3", "coursefolder", "hidden_link", units(text[:text.index("here")])),
        (COURSE, "enroll_now", "text", units(text[:text.index(COURSE)])),
        (f"{FOLDER}2", "coursefolder", "text", units(text[:text.rindex(FOLDER)])),
        (f"{FOLDER}4", "coursefolder", "button", 0),
    ]


def test_hidden_address_wins_over_the_address_that_is_shown():
    message = Message(1, FOLDER, (TextLink(0, units(FOLDER), COURSE),))
    assert saved(message) == [(COURSE, "enroll_now", "hidden_link", 0)]


def test_button_position_is_its_number():
    message = Message(1, buttons=(Button("Share"), Button("Channel", "https://t.me/x"), Button("Go", FOLDER)))
    assert saved(message) == [(FOLDER, "coursefolder", "button", 2)]


@pytest.mark.parametrize(("text", "url"), [
    (f"({FOLDER})", FOLDER),
    (f"see {FOLDER}.", FOLDER),
    (f"[{FOLDER}], and more", FOLDER),
    (f"**{FOLDER}**", FOLDER),
    (f"यहाँ {FOLDER}।", FOLDER),
    (f"<{FOLDER}>", FOLDER),
    (f"{FOLDER}_(2026)", f"{FOLDER}_(2026)"),
    (f"({FOLDER}_(2026)).", f"{FOLDER}_(2026)"),
    (f"{FOLDER}\u200b", FOLDER),
])
def test_signs_around_an_unmarked_address(text, url):
    assert [link[0] for link in saved(Message(1, text))] == [url]


def test_empty_message():
    result = extract_links(Message(1))
    assert (result.links, result.issues, result.ignored) == ((), (), 0)


def test_mark_outside_the_text_does_not_lose_the_address():
    assert methods(Message(1, FOLDER, (TextLink(9000, 5),))) == ["coursefolder"]
    assert methods(Message(1, "x", (TextLink(9000, 5, FOLDER),))) == ["coursefolder"]


def test_very_long_text():
    text = "🎉" * 2000 + f" {FOLDER} " + "a." * 20000 + f" {COURSE}"
    assert [link[0] for link in saved(Message(1, text))] == [FOLDER, COURSE]


# Rules 1 and 2: known sites

@pytest.mark.parametrize("marked", [True, False])
@pytest.mark.parametrize(("address", "method"), [
    ("coursefolder.net/abc", "coursefolder"),
    ("www.CourseFolder.net/abc", "coursefolder"),
    ("udemy.com/course/abc/", "enroll_now"),
])
def test_missing_scheme(address, method, marked):
    message = Message(1, address, (TextLink(0, len(address)),) if marked else ())
    assert saved(message) == [(f"https://{address}", method, "text", 0)]


@pytest.mark.parametrize("url", [
    "https://udemy.com/course/abc", COURSE, "http://www.udemy.com/course/abc/", "HTTPS://WWW.UDEMY.COM/course/abc/",
])
def test_course_pages_need_no_label(url):
    assert saved(Message(1, url)) == [(url, "enroll_now", "text", 0)]


@pytest.mark.parametrize("url", [
    "https://fakeudemy.com/course/abc/",
    "https://udemy.com.example.com/course/abc/",
    "https://fakecoursefolder.net/abc",
    "https://coursefolder.net.example.com/abc",
    "https://example.com/coursefolder.net/abc",
    "https://example.com/?to=https://coursefolder.net/abc",
    OTHER,
])
def test_other_sites_are_only_counted(url):
    result = extract_links(Message(1, url, buttons=(Button("Open", url),)))
    assert (result.links, result.issues, result.ignored) == ((), (), 2)


@pytest.mark.parametrize("text", [
    "fakeudemy.com/course/abc", "my-udemy.com/course/abc", "udemy.com.example/course/abc", "me@udemy.com",
    "example.com/udemy.com/course/abc",
])
def test_no_address_is_invented_from_lookalikes_without_scheme(text):
    result = extract_links(Message(1, text))
    assert (result.links, result.issues, result.ignored) == ((), (), 0)


@pytest.mark.parametrize("url", [
    "https://t.me/channel", "https://telegram.me/channel", "https://name.t.me/", "tg://resolve?domain=channel",
    "https://www.udemy.com/", "https://www.udemy.com/courses/free/", "https://www.udemy.com/user/someone/",
    "https://business.udemy.com/course/abc/", "mailto:someone@example.com",
])
def test_telegram_and_other_udemy_pages_never_count_even_with_a_label(url):
    text = f"Enroll now: {url}"
    result = extract_links(Message(1, text, (mark(text, url),), (Button("Enroll Now", url),)))
    assert (result.links, result.issues, result.ignored) == ((), (), 2)


# Rule 3: labels

@pytest.mark.parametrize("label", [
    "enroll", "free", "coupon", "claim", "get course",
    "🎓 ENROLL NOW 🎓", "Get\n Course", "Get Courses", "100% Free", "FREE!", "#free_course", "Claimed", "Claim: 3 left",
    "Enrollment", "Enrolled", "Coupons", "COUPONCODE", "ClaimNow", "#FreeCourse", "EnrollNow", "Freeकोर्स",
])
def test_labels_of_buttons_and_hidden_links(label):
    text = f"🎉 {label}"
    message = Message(1, text, (mark(text, label, OTHER),), (Button(label, OTHER),))
    assert saved(message) == [(OTHER, "enroll_now", "hidden_link", 3), (OTHER, "enroll_now", "button", 0)]


@pytest.mark.parametrize("label", [
    "Disclaimer", "DISCLAIMER", "Proclaim", "Reclaimed", "Freedom", "FREEDOM", "Carefree", "Freelancer",
    "Budget Course", "Get coursework", "Get the course",
])
def test_labels_inside_other_words_do_not_count(label):
    text = f"🎉 {label}"
    message = Message(1, text, (mark(text, label, OTHER),), (Button(label, OTHER), Button(label)))
    result = extract_links(message)
    assert (result.links, result.issues, result.ignored) == ((), (), 2)


@pytest.mark.parametrize("label", ["Disclaimer", "Free"])
def test_known_sites_do_not_depend_on_the_label(label):
    message = Message(1, buttons=(Button(label, FOLDER), Button(label, COURSE), Button(label, "https://t.me/x")))
    assert methods(message) == ["coursefolder", "enroll_now"]


def test_coursefolder_wins_over_a_label():
    assert methods(Message(1, buttons=(Button("Enroll Now", FOLDER),))) == ["coursefolder"]


def test_a_word_inside_an_address_is_no_label():
    url = "https://example.com/free-coupon-enroll"
    text = f"{url} {OTHER}"
    result = extract_links(Message(1, text, (TextLink(0, units(url), url),), (Button(url, url),)))
    assert (result.links, result.ignored) == ((), 3)


# Rule 4: the word "enroll" before an address

@pytest.mark.parametrize("marked", [True, False])
def test_only_the_first_address_after_enroll(marked):
    text = f"Blog https://example.com/1 🎉 Enroll Now 👇\nhttps://example.com/2 https://example.com/3"
    links = tuple(mark(text, f"https://example.com/{n}") for n in (1, 2, 3)) if marked else ()
    result = extract_links(Message(1, text, links))
    assert [link.url for link in result.links] == ["https://example.com/2"]
    assert result.ignored == 2


def test_hidden_address_after_enroll():
    text = "To enroll click here"
    assert methods(Message(1, text, (mark(text, "here", OTHER),))) == ["enroll_now"]


@pytest.mark.parametrize(("distance", "count"), [(NEAR, 1), (NEAR + 1, 0)])
def test_distance_after_enroll(distance, count):
    assert len(saved(Message(1, "enroll" + "🎉" * (distance - 1) + " " + OTHER))) == count


def test_enroll_as_the_text_of_one_link_does_not_select_the_next_link():
    text = f"Enroll {OTHER}"
    result = extract_links(Message(1, text, (mark(text, "Enroll", FOLDER),)))
    assert [str(link.method) for link in result.links] == ["coursefolder"]
    assert result.ignored == 1


# Problems

@pytest.mark.parametrize("url", [
    "https://name:secret@coursefolder.net/abc", "https://127.0.0.1/abc", "https://[coursefolder.net/abc",
    "https://coursefolder.net/" + "a" * 5000,
])
def test_refused_address_is_reported_without_the_address(url):
    text = f"🎉 {url} {FOLDER}"
    result = extract_links(Message(1, text, (mark(text, url),), (Button("x", url),)))
    assert [link.url for link in result.links] == [FOLDER]
    assert [(i.kind, i.source, i.position) for i in result.issues] == [
        ("rejected_address", "text", 3), ("rejected_address", "button", 0),
    ]
    assert not any(word in issue.reason for issue in result.issues for word in ("secret", "coursefolder", "127"))


def test_only_a_labelled_button_without_address_is_reported():
    message = Message(1, buttons=(Button("👍 12"), Button("Enroll Now"), Button("Get coupon", " ")))
    assert issues(message) == [("button_without_address", "button", 1), ("button_without_address", "button", 2)]
    assert extract_links(message).ignored == 0


def test_every_saved_link_is_accepted_by_the_database_rules():
    text = f"Enroll http://Example.com:80/हि?q=é, coursefolder.net/a {COURSE}"
    links = extract_links(Message(1, text)).links
    assert len(links) == 3
    assert all(normalize_url(link.url) for link in links)
