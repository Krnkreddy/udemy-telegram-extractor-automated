"""
The complete ``main.py``, run the way ``python main.py`` runs it.

Telethon, Playwright and Requests are replaced, and all values are dummies: no
login, no network and no session file.
"""

import ast
import asyncio
import importlib
import json
import os
import runpy
import shutil
import subprocess
import sys
import traceback
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import telegram_credentials  # noqa: E402

DUMMY_ID = "12345678"
DUMMY_HASH = "0123456789abcdef" * 2
DUMMY_SESSION = "dummy-session"
DUMMY_TOKEN = "dummy-bot-token"
VARIABLES = (
    "TG_API_ID", "TG_API_HASH", "TELEGRAM_API_ID", "TELEGRAM_API_HASH",
    "TELETHON_STRING_SESSION", "GROUP_USERNAME", "TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID",
)
COURSE = "https://coursefolder.net/"
UDEMY = "https://www.udemy.com/course/"


class _EntityUrl:
    def __init__(self, offset, length):
        self.offset, self.length = offset, length


class _StringSession:
    def __init__(self, value):
        self.value = value


def _message(number, text, entities=None):
    return types.SimpleNamespace(id=number, message=text, raw_text=text, entities=entities)


class _World:
    """What the replaced services return, and a record of how they were used."""

    def __init__(self):
        self.messages = []
        self.pages = {}  # address -> Udemy links, or an exception
        self.post_error = None
        self.events, self.clients, self.requested, self.posts = [], [], [], []

    def modules(self):
        world = self

        class Client:
            def __init__(self, *arguments):
                world.clients.append(arguments)

            async def start(self):
                world.events.append("start")

            async def disconnect(self):
                world.events.append("disconnect")

            async def iter_messages(self, group, limit):
                world.requested.append((group, limit))
                for message in world.messages:
                    yield message

        class Anchor:
            def __init__(self, href):
                self.href = href

            async def get_attribute(self, name):
                return self.href if name == "href" else None

        class Page:
            async def goto(self, address, timeout):
                self.found = world.pages[address]
                if isinstance(self.found, Exception):
                    raise self.found

            async def query_selector_all(self, _selector):
                return [Anchor(href) for href in self.found]

        class Browser:
            async def new_page(self):
                return Page()

            async def close(self):
                world.events.append("browser closed")

        class Playwright:
            async def __aenter__(self):
                return types.SimpleNamespace(chromium=self)

            async def __aexit__(self, *_error):
                return False

            async def launch(self, headless):
                assert headless is True
                return Browser()

        def post(address, json, timeout):
            world.posts.append((address, json))
            if world.post_error:
                raise world.post_error

        def module(name, **members):
            result = types.ModuleType(name)
            result.__dict__.update(members)
            return result

        return {
            "telethon": module("telethon", TelegramClient=Client),
            "telethon.sessions": module("telethon.sessions", StringSession=_StringSession),
            "telethon.tl": module("telethon.tl"),
            "telethon.tl.types": module("telethon.tl.types", MessageEntityUrl=_EntityUrl),
            "playwright": module("playwright"),
            "playwright.async_api": module(
                "playwright.async_api", async_playwright=Playwright, TimeoutError=TimeoutError
            ),
            "requests": module("requests", post=post),
        }


@pytest.fixture
def world(monkeypatch, tmp_path):
    """A temporary working folder, dummy configuration and replaced services."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(telegram_credentials, "ENV_FILE", tmp_path / ".env")
    for name in VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TG_API_ID", DUMMY_ID)
    monkeypatch.setenv("TG_API_HASH", DUMMY_HASH)
    monkeypatch.setenv("TELETHON_STRING_SESSION", DUMMY_SESSION)
    monkeypatch.setenv("TELEGRAM_TOKEN", DUMMY_TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    result = _World()
    for name, module in result.modules().items():
        monkeypatch.setitem(sys.modules, name, module)
    return result


def _run():
    return runpy.run_path(str(ROOT / "main.py"), run_name="__main__")


def _sent(world):
    return [body["text"] for _address, body in world.posts]


# ── structure ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", ["main.py", "enroll_now_extractor.py", "telegram_credentials.py"])
def test_the_complete_file_compiles(name):
    compile((ROOT / name).read_text(encoding="utf-8"), name, "exec")


def test_coursefolder_is_the_only_program_in_main():
    tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
    functions = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    assert functions == [
        "load_seen_ids", "save_seen_ids", "get_coursefolder_links_from_telegram",
        "extract_udemy_links", "send_bot_message", "main",
    ]
    assert sum(isinstance(n, ast.If) for n in tree.body) == 1  # one start block
    imported = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert "enroll_now_extractor" not in imported


def test_loading_main_does_not_start_it(world):
    runpy.run_path(str(ROOT / "main.py"), run_name="main")
    assert not world.clients and not world.posts


# ── the CourseFolder workflow ─────────────────────────────────────────────


def test_the_complete_workflow(world, capsys, tmp_path):
    Path("udemy_seen_ids.json").write_text("[1]", encoding="utf-8")
    linked = f"See {COURSE}b"
    world.messages = [
        _message(1, f"{COURSE}already-seen"),
        _message(2, f"New: ({COURSE}a)."),
        _message(3, linked, [_EntityUrl(4, len(COURSE) + 1)]),
        _message(4, "Enroll Now: https://example.invalid/x"),
        _message(5, None),
    ]
    world.pages = {f"{COURSE}a": [f"{UDEMY}one", f"{UDEMY}two"], f"{COURSE}b": [f"{UDEMY}one"]}
    _run()

    (session, api_id, api_hash), = world.clients
    assert isinstance(session, _StringSession) and session.value == DUMMY_SESSION
    assert (api_id, api_hash) == (int(DUMMY_ID), DUMMY_HASH)
    assert world.requested == [("@getstudyfevers", 300)]
    assert world.events == ["start", "disconnect", "browser closed"]
    assert json.loads(Path("udemy_seen_ids.json").read_text()) == [1, 2, 3, 4, 5]

    links = Path("udemy_links.txt").read_text(encoding="utf-8").split("\n")
    assert sorted(links) == [f"{UDEMY}one", f"{UDEMY}two"]
    (address, body), = world.posts
    assert address == f"https://api.telegram.org/bot{DUMMY_TOKEN}/sendMessage"
    assert body["chat_id"] == "42" and body["text"].endswith("\n".join(links))

    output = "".join(capsys.readouterr())
    assert "Task completed successfully" in output
    assert not any(value in output for value in (DUMMY_ID, DUMMY_HASH, DUMMY_SESSION, DUMMY_TOKEN))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["udemy_links.txt", "udemy_seen_ids.json"]


def test_a_named_session_is_used_without_a_session_string(world, monkeypatch):
    monkeypatch.delenv("TELETHON_STRING_SESSION")
    _run()
    assert world.clients == [("session", int(DUMMY_ID), DUMMY_HASH)]


def test_the_group_can_be_configured(world, monkeypatch):
    monkeypatch.setenv("GROUP_USERNAME", "@dummy_group")
    _run()
    assert world.requested == [("@dummy_group", 300)]


def test_no_new_links_are_reported(world):
    _run()
    assert _sent(world) == ["🚫 No new CourseFolder links found."]
    assert world.events == ["start", "disconnect"]
    assert not Path("udemy_links.txt").exists()


def test_pages_without_udemy_links_are_reported(world):
    world.messages = [_message(2, f"{COURSE}a")]
    world.pages = {f"{COURSE}a": []}
    _run()
    assert _sent(world) == ["⚠️ No Udemy links found."]
    assert not Path("udemy_links.txt").exists()


def test_one_failing_page_does_not_stop_the_others(world):
    world.messages = [_message(2, f"{COURSE}a {COURSE}b")]
    world.pages = {f"{COURSE}a": TimeoutError("synthetic"), f"{COURSE}b": [f"{UDEMY}one"]}
    _run()
    assert Path("udemy_links.txt").read_text(encoding="utf-8") == f"{UDEMY}one"
    assert world.events[-1] == "browser closed"


def test_a_damaged_seen_file_is_replaced(world):
    Path("udemy_seen_ids.json").write_text("{damaged", encoding="utf-8")
    world.messages = [_message(7, "text")]
    _run()
    assert json.loads(Path("udemy_seen_ids.json").read_text()) == [7]


@pytest.mark.parametrize("name", ["TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID"])
def test_the_bot_is_skipped_without_its_settings(world, monkeypatch, capsys, name):
    monkeypatch.delenv(name)
    _run()
    assert not world.posts
    assert "Missing bot credentials" in capsys.readouterr().out


def test_a_failing_bot_does_not_stop_the_program(world, capsys):
    world.messages = [_message(2, f"{COURSE}a")]
    world.pages = {f"{COURSE}a": [f"{UDEMY}one"]}
    world.post_error = OSError("synthetic")
    _run()
    output = capsys.readouterr().out
    assert "Bot send failed: OSError\n" in output and "Task completed successfully" in output


# ── the bot token stays out of all output ─────────────────────────────────


class _RequestError(Exception):
    """Like an error from Requests: its text has the address, and it may carry a response."""

    def __init__(self, status=None):
        super().__init__(f"Max retries exceeded with url: /bot{DUMMY_TOKEN}/sendMessage")
        self.request = types.SimpleNamespace(url=f"https://api.telegram.org/bot{DUMMY_TOKEN}/sendMessage")
        self.response = None if status is None else types.SimpleNamespace(status_code=status)


def _assert_no_token(capfd, caplog):
    """Check everything written to stdout, stderr and the log, and return stdout."""
    output, errors = capfd.readouterr()
    logged = caplog.text + "".join(repr(record.args) for record in caplog.records)
    for text in (output, errors, logged):
        leaked = DUMMY_TOKEN in text  # a boolean, so that a failure does not print the text
        assert not leaked
    return output


@pytest.mark.parametrize(
    ("status", "expected"),
    [(None, "_RequestError"), (401, "_RequestError (HTTP 401)"), (502, "_RequestError (HTTP 502)")],
)
def test_a_failed_bot_request_does_not_show_the_token(world, capfd, caplog, status, expected):
    world.post_error = _RequestError(status)
    world.post_error.__cause__ = _RequestError()
    _run()
    assert len(world.posts) == 1
    assert f"Bot send failed: {expected}\n" in _assert_no_token(capfd, caplog)


def test_a_successful_bot_request_does_not_show_the_token(world, capfd, caplog):
    _run()
    assert len(world.posts) == 1
    assert "Bot send failed" not in _assert_no_token(capfd, caplog)


def test_an_interrupted_bot_request_does_not_put_the_token_in_the_traceback(world, capfd, caplog):
    """Ctrl+C is not handled by the program, so Python prints a traceback for it."""
    world.post_error = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt) as caught:
        _run()
    leaked = DUMMY_TOKEN in "".join(traceback.format_exception(caught.value))
    assert not leaked
    _assert_no_token(capfd, caplog)


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (OSError("synthetic"), "ConnectionError"),
        (TimeoutError("synthetic"), "ConnectTimeout"),
    ],
    ids=["refused", "timed out"],
)
def test_an_error_from_the_real_requests_package_does_not_show_the_token(
    world, monkeypatch, capfd, caplog, failure, expected
):
    """Requests builds its own error here. Only opening the connection is replaced."""
    monkeypatch.delitem(sys.modules, "requests")
    requests = pytest.importorskip("requests")
    for name in list(os.environ):
        if name.lower().endswith("_proxy"):
            monkeypatch.delenv(name)
    attempts = []

    def no_connection(*_arguments, **_options):
        attempts.append(1)
        raise failure

    monkeypatch.setattr("urllib3.util.connection.create_connection", no_connection)
    with pytest.raises(requests.RequestException) as caught:
        requests.post(f"https://api.telegram.org/bot{DUMMY_TOKEN}/sendMessage", timeout=1)
    assert DUMMY_TOKEN in str(caught.value)  # this is why the text must not be printed

    _run()
    assert len(attempts) == 2
    assert f"Bot send failed: {expected}\n" in _assert_no_token(capfd, caplog)


# ── credentials ───────────────────────────────────────────────────────────


def test_the_env_file_is_used(world, monkeypatch, tmp_path):
    monkeypatch.delenv("TG_API_ID")
    monkeypatch.delenv("TG_API_HASH")
    (tmp_path / ".env").write_text(f"TG_API_ID={DUMMY_ID}\nTG_API_HASH={DUMMY_HASH}\n", encoding="utf-8")
    _run()
    assert world.clients[0][1:] == (int(DUMMY_ID), DUMMY_HASH)


@pytest.mark.parametrize(
    ("api_hash", "expected"),
    [("", "TG_API_HASH not configured"), ("wrong-dummy", "TG_API_HASH is invalid")],
    ids=["missing", "invalid"],
)
def test_starting_without_valid_credentials_stops_with_a_clear_error(tmp_path, api_hash, expected):
    """A real ``python main.py`` on a copy, so that no local .env can be read."""
    for name in ("main.py", "telegram_credentials.py"):
        shutil.copy(ROOT / name, tmp_path)
    for name in ("telethon", "telethon/sessions", "telethon/tl", "telethon/tl/types", "playwright",
                 "playwright/async_api", "requests"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "__init__.py").write_text("def __getattr__(name): return None\n")
    env = {k: v for k, v in os.environ.items() if k not in VARIABLES}
    env.update(TG_API_ID=DUMMY_ID, TG_API_HASH=api_hash, PYTHONUTF8="1")
    result = subprocess.run(
        [sys.executable, "main.py"], cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", timeout=60
    )
    assert result.returncode == 1 and not result.stdout
    assert result.stderr.startswith(f"❌ {expected}") and "Traceback" not in result.stderr
    assert DUMMY_ID not in result.stderr and "wrong-dummy" not in result.stderr


# ── the separate Enroll Now program ───────────────────────────────────────


@pytest.fixture
def enroll_now(world, monkeypatch):
    monkeypatch.delitem(sys.modules, "enroll_now_extractor", raising=False)
    yield importlib.import_module("enroll_now_extractor")
    sys.modules.pop("enroll_now_extractor", None)


def test_the_enroll_now_program_still_works_on_its_own(world, enroll_now):
    assert not world.clients  # importing it starts nothing
    asyncio.run(enroll_now.main())
    assert world.clients == [("session_name", int(DUMMY_ID), DUMMY_HASH)]
    assert world.requested == [("@getstudyfevers", 800)]


def test_the_enroll_now_program_stops_without_credentials(world, enroll_now, monkeypatch):
    monkeypatch.delenv("TG_API_ID")
    monkeypatch.delenv("TG_API_HASH")
    with pytest.raises(SystemExit, match="TG_API_ID and TG_API_HASH not configured"):
        asyncio.run(enroll_now.main())
    assert not world.clients
