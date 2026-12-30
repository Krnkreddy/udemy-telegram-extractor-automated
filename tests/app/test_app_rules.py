"""Statuses, addresses, times and the data folder."""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from udemy_app import paths as paths_module
from udemy_app.clock import to_text
from udemy_app.domain.status import TRANSITIONS, JobStatus, check_transition
from udemy_app.domain.urls import normalize_url, parse_course_url
from udemy_app.errors import DataDirectoryError, InvalidTransition, InvalidUrl
from udemy_app.paths import resolve_paths

ALLOWED = {
    ("discovered", "queued"), ("discovered", "skipped"),
    ("queued", "processing"), ("queued", "skipped"),
    ("processing", "opened"), ("processing", "retry_pending"), ("processing", "failed"),
    ("opened", "completed"), ("opened", "retry_pending"), ("opened", "failed"),
    ("retry_pending", "processing"), ("retry_pending", "queued"), ("retry_pending", "skipped"),
    ("failed", "queued"), ("skipped", "queued"),
}


@pytest.mark.parametrize("current", JobStatus)
@pytest.mark.parametrize("new", JobStatus)
def test_every_status_change_is_allowed_or_rejected(current, new):
    if (current, new) in ALLOWED:
        check_transition(current, new)
    else:
        with pytest.raises(InvalidTransition):
            check_transition(current, new)


def test_every_status_has_a_rule():
    assert set(TRANSITIONS) == set(JobStatus)


@pytest.mark.parametrize(("raw", "expected"), [
    ("HTTPS://Example.COM/Path/File", "https://example.com/Path/File"),
    ("  https://example.com  ", "https://example.com/"),
    ("https://example.com:443/a", "https://example.com/a"),
    ("http://example.com:80/a", "http://example.com/a"),
    ("https://example.com:8443/a", "https://example.com:8443/a"),
    ("https://example.com./a", "https://example.com/a"),
    ("https://example.com/a#part", "https://example.com/a"),
    ("https://example.com/a?utm_source=x&id=7&UTM_Medium=y&fbclid=z", "https://example.com/a?id=7"),
    ("https://example.com/a?utm_source=x", "https://example.com/a"),
    ("https://example.com/a?b=2&a=1&b=2&empty=&flag", "https://example.com/a?b=2&a=1&b=2&empty=&flag"),
    ("https://example.com/a?url=x&user=1&source=utm_x&gclid2=3", "https://example.com/a?url=x&user=1&source=utm_x&gclid2=3"),
    ("https://example.com/a%2Fb%20c?q=%7Ex+y", "https://example.com/a%2Fb%20c?q=%7Ex+y"),
    ("https://example.com/हि?q=é", "https://example.com/%E0%A4%B9%E0%A4%BF?q=%C3%A9"),
    ("https://bücher.example/a", "https://xn--bcher-kva.example/a"),
    ("https://www.udemy.com/course/x/?couponCode=AbC&referralCode=Q&ref=1",
     "https://www.udemy.com/course/x/?couponCode=AbC&referralCode=Q&ref=1"),
])
def test_normalized_addresses(raw, expected):
    assert normalize_url(raw) == expected
    assert normalize_url(expected) == expected


@pytest.mark.parametrize(("one", "other"), [
    ("https://example.com/a", "http://example.com/a"),
    ("https://example.com/a", "https://example.com/a/"),
    ("https://example.com/a", "https://example.com/A"),
    ("https://example.com/a", "https://www.example.com/a"),
    ("https://example.com/a?x=1&y=2", "https://example.com/a?y=2&x=1"),
    ("https://example.com/a?couponCode=ONE", "https://example.com/a?couponCode=TWO"),
    ("https://example.com/a?couponCode=ONE", "https://example.com/a?couponCode=one"),
])
def test_similar_addresses_stay_different(one, other):
    assert normalize_url(one) != normalize_url(other)


UNSAFE = [
    "", "example.com/a", "//example.com/a", "https://", "https:///a", "javascript:alert(1)", "data:text/html,x",
    "file:///C:/secret", "ftp://example.com/a", "tg://resolve?domain=x", "https://user:secretpw@example.com/",
    "https://secretpw@example.com/", "https://udemy.com@evil.example/", "https://example.com\\@evil.example/",
    "https://exa mple.com/", "https://example.com/a b", "https://example.com/a\nb", "https://example.com/\x00",
    "https://example.com/\u202egnp", "https://example.com:99999/", "https://example.com:x/", "https://[::1]/",
    "https://[::1", "https://127.0.0.1/", "https://127.1/", "https://2130706433/", "https://0x7f.0.0.1/",
    "https://127.0.0.0x1/", "https://192.168.1.1/", "https://8.8.8.8/", "https://localhost/", "https://a.localhost/",
    "https://router/", "https://nas.local/", "https://x.internal/", "https://router.lan/", "https://x.home.arpa/",
    "https://a..b.com/", "https://-a.com/", "https://a%2eb.com/", "https://" + "a" * 64 + ".com/",
    "https://example.com/" + "a" * 5000, "https://１２７.0.0.1/",
]


@pytest.mark.parametrize("raw", UNSAFE)
def test_unsafe_addresses_are_rejected_without_repeating_them(raw):
    with pytest.raises(InvalidUrl) as caught:
        normalize_url(raw)
    assert "secret" not in str(caught.value)
    assert not raw or raw not in str(caught.value)


@pytest.mark.parametrize(("raw", "slug", "coupon"), [
    ("https://www.udemy.com/course/learn-python/?couponCode=ABC", "learn-python", "ABC"),
    ("https://udemy.com/course/x?a=1&COUPONCODE=a%2Bb", "x", "a+b"),
    ("https://www.udemy.com/course/x/", "x", None),
    ("https://www.udemy.com/course/x/?couponCode=", "x", None),
    ("https://www.udemy.com/course/हिंदी/", "हिंदी", None),
])
def test_course_addresses(raw, slug, coupon):
    course = parse_course_url(raw)
    assert (course.slug, course.coupon) == (slug, coupon)


@pytest.mark.parametrize("raw", [
    "http://www.udemy.com/course/x/", "https://udemy.com.evil.example/course/x/", "https://notudemy.com/course/x/",
    "https://evil.udemy.com/course/x/", "https://www.udemy.com:8443/course/x/", "https://www.udemy.com/",
    "https://www.udemy.com/course/", "https://www.udemy.com/course/x/learn/", "https://www.udemy.com/courses/x/",
    "https://www.udemy.com/course/../x/", "https://www.udemy.com/course/a%2Fb/",
    "https://evil.example/?u=https://www.udemy.com/course/x/",
])
def test_other_addresses_are_not_courses(raw):
    with pytest.raises(InvalidUrl):
        parse_course_url(raw)


def test_times_are_utc_and_sort_as_text():
    moment = datetime(2026, 1, 1, 5, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    assert to_text(moment) == "2026-01-01T00:00:00.000000Z"
    assert to_text(moment) < to_text(moment + timedelta(microseconds=1))
    with pytest.raises(ValueError):
        to_text(datetime(2026, 1, 1))


def test_windows_default_folder(tmp_path):
    paths = resolve_paths(environ={"LOCALAPPDATA": str(tmp_path)}, platform="win32")
    assert paths.root == tmp_path.resolve() / "UdemyTelegram"
    for item in (paths.database, paths.backups, paths.logs, paths.exports):
        assert item.parent == paths.root
    assert not paths.root.exists()


def test_windows_without_localappdata_fails():
    with pytest.raises(DataDirectoryError):
        resolve_paths(environ={}, platform="win32")


def test_other_systems_have_a_folder_for_development(tmp_path):
    assert resolve_paths(environ={"XDG_DATA_HOME": str(tmp_path)}, platform="linux").root.parent == tmp_path.resolve()
    for platform in ("linux", "darwin"):
        assert Path.home().resolve() in resolve_paths(environ={}, platform=platform).root.parents


def test_order_of_overrides(tmp_path):
    environ = {"UDEMY_TELEGRAM_DATA_DIR": str(tmp_path / "variable"), "LOCALAPPDATA": str(tmp_path / "default")}
    assert resolve_paths(tmp_path / "argument", environ, "win32").root.name == "argument"
    assert resolve_paths(None, environ, "win32").root.name == "variable"


@pytest.mark.parametrize("relative", ["data", ".", "../data"])
def test_relative_folders_are_refused(relative):
    with pytest.raises(DataDirectoryError):
        resolve_paths(relative)
    with pytest.raises(DataDirectoryError):
        resolve_paths(environ={"UDEMY_TELEGRAM_DATA_DIR": relative, "LOCALAPPDATA": "ignored"}, platform="win32")


def test_folders_in_a_git_repository_are_refused(tmp_path):
    (tmp_path / "project" / ".git").mkdir(parents=True)
    with pytest.raises(DataDirectoryError):
        resolve_paths(tmp_path / "project" / "deep" / "data")
    (tmp_path / "worktree").mkdir()
    (tmp_path / "worktree" / ".git").write_text("gitdir: elsewhere")
    with pytest.raises(DataDirectoryError):
        resolve_paths(tmp_path / "worktree")


@pytest.mark.parametrize("network", [
    r"\\server\share\data", "//server/share/data", r"\/server/share/data", r"/\server\share\data",
    r"\\server/share\data", r"\\?\UNC\server\share\data", r"//?/UNC/server/share/data", r"\\?\C:\data", r"\\.\C:\data",
])
def test_network_and_device_folders_are_refused_on_windows(network):
    for override, environ in (
        (network, {}),
        (None, {"UDEMY_TELEGRAM_DATA_DIR": network}),
        (None, {"LOCALAPPDATA": network}),
    ):
        with pytest.raises(DataDirectoryError, match="network"):
            resolve_paths(override, environ, "win32")


def test_folder_that_leads_to_a_network_is_refused(tmp_path, monkeypatch):
    """The first check sees a local path. Only resolving it shows the server."""
    monkeypatch.setattr(Path, "resolve", lambda _self: Path(r"\\server\share\data"))
    with pytest.raises(DataDirectoryError, match="network"):
        resolve_paths(tmp_path, {}, "win32")


def test_drive_that_windows_reports_as_network_is_refused(tmp_path, monkeypatch):
    """The answer of Windows is simulated: no drive is mapped for this test."""
    monkeypatch.setattr(paths_module, "_drive_type", lambda _root: 3)  # a local disk
    assert resolve_paths(tmp_path / "data", {}, "win32").root == tmp_path.resolve() / "data"
    monkeypatch.setattr(paths_module, "_drive_type", lambda _root: 4)  # a network drive
    with pytest.raises(DataDirectoryError, match="network"):
        resolve_paths(tmp_path / "data", {}, "win32")


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows itself")
def test_windows_reports_the_type_of_a_real_drive(tmp_path):
    assert paths_module._drive_type(tmp_path.anchor) in (2, 3, 6)  # removable, fixed or RAM disk
    assert resolve_paths(tmp_path / "data").root == tmp_path.resolve() / "data"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows path rules")
@pytest.mark.parametrize("relative", ["C:data", r"\data", "/data"])
def test_windows_paths_without_a_full_drive_are_refused(relative):
    with pytest.raises(DataDirectoryError, match="full path"):
        resolve_paths(relative)
