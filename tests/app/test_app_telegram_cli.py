"""The commands ``login``, ``logout`` and ``channels`` with a simulated Telegram. All values are invented."""

import asyncio
import getpass
import io
import sys
import warnings
from functools import partial

import pytest

from fake_protection import FakeProtection
from udemy_app import cli
from udemy_app.cli import telegram as commands
from udemy_app.clock import utc_now
from udemy_app.domain.status import SourceStatus as S
from udemy_app.domain.telegram import Channel
from udemy_app.errors import SessionFileError
from udemy_app.locking import only_one
from udemy_app.paths import AppPaths
from udemy_app.services.channels import add_channel
from udemy_app.services.sources import DEFAULT_SOURCES, find_source, list_sources
from udemy_app.storage.database import Database
from udemy_app.telegram.credentials import Credentials
from udemy_app.telegram.session_store import SavedSession, SessionStore

API_ID, API_HASH = 7654321, "0123456789abcdef" * 2
PHONE, CODE, PASSWORD = "+15550100123", "2468013579", "invented-Passw0rd"
NUMBERS = {name: -1001234567890 - n for n, name in enumerate(DEFAULT_SOURCES)}


class App:
    def __init__(self, folder, monkeypatch, capsys):
        self.paths = AppPaths(folder)
        self.store = SessionStore(self.paths.telegram_session, FakeProtection())
        self.monkeypatch = monkeypatch
        self.capsys = capsys
        self.server = None
        self.answers = []
        self.questions = []
        self.output = ""

    def run(self, *arguments, answers=()):
        """The exit code, what was printed and the errors."""
        self.answers[:] = answers
        code = cli.main(["--data-dir", str(self.paths.root), *arguments])
        captured = self.capsys.readouterr()
        self.output += captured.out + captured.err
        assert self.answers == [], "a question was not asked"
        return code, captured.out, captured.err

    def ask(self, question=""):
        self.questions.append(question)
        assert self.answers, f"unexpected question: {question}"
        answer = self.answers.pop(0)
        if isinstance(answer, type) and issubclass(answer, BaseException):
            raise answer
        return answer

    def database(self):
        return Database.open(self.paths.database)

    def statuses(self):
        with self.database() as database:
            return {source.name: str(source.status) for source in list_sources(database)}


@pytest.fixture
def app(tmp_path, monkeypatch, capsys):
    app = App(tmp_path / "data", monkeypatch, capsys)
    monkeypatch.setattr(commands, "_store", lambda _paths: app.store)
    monkeypatch.setattr(commands, "load_credentials", lambda: Credentials(API_ID, API_HASH))
    monkeypatch.setattr(commands.Terminal, "require", staticmethod(lambda: None))
    monkeypatch.setattr("builtins.input", app.ask)
    monkeypatch.setattr(getpass, "getpass", app.ask)
    monkeypatch.setattr(commands, "check_sources", partial(commands.check_sources, sleep=lambda _seconds: None))
    assert app.run("init")[0] == 0
    return app


@pytest.fixture
def telegram(app, monkeypatch):
    """A simulated account that is a member of the six channels."""
    pytest.importorskip("telethon")
    from telethon import TelegramClient

    from fake_telethon import FakeAccount, post

    sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda _seconds, *_result: sleep(0))
    monkeypatch.setattr(TelegramClient, "_config", None)
    server = app.server = FakeAccount(now=utc_now().replace(microsecond=0))
    for name, number in NUMBERS.items():
        channel = Channel(number, name[1:], f"Title of {name[1:]}")
        server.add(channel, post(1, "private words of a message"))
    monkeypatch.setattr(commands, "_connect", lambda: server.client)
    return server


@pytest.fixture
def signed_in(app, telegram):
    assert app.run("login", answers=[PHONE, CODE])[0] == 0
    telegram.requests.clear()
    return app


def names(server):
    return [name for name in server.names() if name != "GetConfig"]


# The whole way

def test_from_login_to_logout(app, telegram):
    telegram.password = PASSWORD
    code, output, errors = app.run("login", answers=[PHONE, CODE, PASSWORD])
    assert (code, errors) == (0, "") and "encrypted" in output and "unchecked" in output
    assert set(app.statuses().values()) == {"unchecked"}

    code, output, errors = app.run("channels", "check")
    assert (code, errors) == (0, "")
    lines = output.splitlines()
    assert [line.split(":")[0] for line in lines[:6]] == list(DEFAULT_SOURCES)
    assert all(": accessible (you are a member), channel: Title of " in line for line in lines[:6])
    assert lines[6] == "Accessible: 6 of 6. With a problem: 0. Not checked: 0. No messages were collected."
    assert app.store.load().access == dict.fromkeys(NUMBERS.values(), 77)
    assert output.count("accessible") == 6 and app.run("status")[1].count(": accessible") == 6

    code, output, errors = app.run("logout")
    assert (code, errors) == (0, "") and not app.store.exists() and not telegram.signed_in
    assert set(app.statuses().values()) == {"unchecked"}
    for command in (("channels", "check"), ("channels", "find")):
        code, _, errors = app.run(*command)
        assert code == 1 and "login" in errors
    with app.database() as database:
        for table in ("messages", "links", "discoveries", "runs"):
            assert database.query(f"SELECT count(*) FROM {table}")[0][0] == 0
        rows = str([tuple(row) for name in ("channels", "sources", "settings") for row in database.query(
            f"SELECT * FROM {name}")])
    for secret in (PHONE, PHONE[1:], CODE, PASSWORD, API_HASH, str(API_ID), "private words", "invented-code-hash"):
        assert secret not in app.output and secret not in rows


def test_new_sign_in_needs_a_new_check(signed_in, telegram):
    signed_in.run("channels", "check")
    signed_in.run("logout")
    for channel in telegram.channels.values():
        channel.access_hash = 88  # Telegram gives other values to another sign-in
    signed_in.run("login", answers=[PHONE, CODE])
    assert signed_in.store.load().access == {} and set(signed_in.statuses().values()) == {"unchecked"}
    telegram.requests.clear()
    assert signed_in.run("channels", "check")[0] == 0
    assert names(telegram) == ["ResolveUsername", "GetHistory"] * 6
    assert set(signed_in.store.load().access.values()) == {88}


# login

def test_login_without_a_terminal(app, telegram, monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(commands, "_store", lambda _paths: app.store)
    monkeypatch.setattr(sys, "stdin", io.StringIO(f"{PHONE}\n{CODE}\n"))
    for command in (["login"], ["channels", "find", "--source", "x"]):
        assert cli.main(["--data-dir", str(app.paths.root), *command]) == 1
        assert "terminal window" in app.capsys.readouterr().err
    assert telegram.requests == []


def test_password_is_hidden(app, telegram):
    telegram.password = PASSWORD
    app.run("login", answers=[PHONE, CODE, PASSWORD])
    assert app.questions[-1].startswith("Two-step password") and len(app.questions) == 3


def test_password_is_not_asked_for_if_it_would_be_visible(app, telegram, monkeypatch):
    def visible(_question):
        warnings.warn("Can not control echo on the terminal.", getpass.GetPassWarning, stacklevel=1)
        raise AssertionError("the password was read")

    monkeypatch.setattr(getpass, "getpass", visible)
    telegram.password = PASSWORD
    code, _, errors = app.run("login", answers=[PHONE, CODE])
    assert code == 1 and "cannot hide" in errors and not app.store.exists() and not telegram.signed_in


@pytest.mark.parametrize(("answers", "text"), [
    ([KeyboardInterrupt], "Stopped."), ([PHONE, KeyboardInterrupt], "Stopped."), ([PHONE, EOFError], "no answer"),
    (["12345"], "country code"), ([PHONE, "1", "2", "3"], "too often"),
])
def test_login_that_fails(app, telegram, answers, text):
    code, output, errors = app.run("login", answers=answers)
    assert code == 1 and text in errors and "Traceback" not in errors and "signed in." not in output
    assert not app.store.exists() and not telegram.signed_in and "12345" not in errors


def test_login_needs_a_database(app, tmp_path):
    pytest.importorskip("telethon")
    app.paths = AppPaths(tmp_path / "other")
    code, _, errors = app.run("login")
    assert code == 1 and "init" in errors and not app.paths.root.exists()


def test_login_twice(signed_in):
    code, _, errors = signed_in.run("login")
    assert code == 1 and "logout first" in errors


@pytest.mark.parametrize("command", [("login",), ("channels", "check"), ("channels", "find")])
def test_interrupted_sign_in_is_not_used(signed_in, telegram, command):
    signed_in.store.save_unfinished(signed_in.store.load().session)
    code, output, errors = signed_in.run(*command)
    assert code == 1 and "interrupted" in errors and "logout" in errors and output == ""
    assert telegram.requests == [] and telegram.signed_in and signed_in.store.load().unfinished
    assert signed_in.run("logout")[0] == 0 and not telegram.signed_in and not signed_in.store.exists()


# logout

def test_logout_without_a_sign_in(app, telegram):
    for arguments in (["logout"], ["logout", "--local-only"]):
        code, output, _ = app.run(*arguments)
        assert code == 0 and "no saved sign-in" in output
    assert telegram.requests == []


def test_logout_without_a_connection(signed_in, telegram):
    def before(_request):
        raise ConnectionError

    telegram.before = before
    code, output, errors = signed_in.run("logout")
    assert code == 1 and "was kept" in errors and "signed out" not in output and signed_in.store.exists()


@pytest.mark.parametrize("unfinished", [False, True])
def test_logout_that_asks_for_the_password_is_not_reported_as_done(signed_in, telegram, unfinished):
    from telethon.errors import SessionPasswordNeededError

    def before(request):
        raise SessionPasswordNeededError(request)

    if unfinished:
        signed_in.store.save_unfinished(signed_in.store.load().session)
    telegram.before = before
    code, output, errors = signed_in.run("logout")
    assert code == 1 and output == "" and "did not confirm" in errors and "may still be active" in errors
    assert "Settings > Devices" in errors and signed_in.store.exists() and telegram.signed_in
    telegram.before = None
    code, output, _ = signed_in.run("logout")
    assert code == 0 and "signed out" in output and not signed_in.store.exists() and not telegram.signed_in


@pytest.mark.parametrize("answer", ["", "delete", "yes", "DELETE it", EOFError, KeyboardInterrupt])
def test_local_logout_needs_the_exact_word(signed_in, telegram, answer):
    assert signed_in.run("logout", "--local-only", answers=[answer])[0] == 1
    assert signed_in.store.exists() and telegram.signed_in and telegram.requests == []


def test_local_logout(signed_in, telegram):
    signed_in.run("channels", "check")
    telegram.requests.clear()
    code, output, _ = signed_in.run("logout", "--local-only", answers=["DELETE"])
    assert code == 0 and "stays active at Telegram" in output and "Devices" in output
    assert not signed_in.store.exists() and telegram.signed_in and telegram.requests == []
    assert set(signed_in.statuses().values()) == {"unchecked"}


@pytest.mark.parametrize("damage", ["missing", "damaged"])
def test_local_logout_works_without_a_database(app, damage):
    app.store.save(SavedSession("1x"))
    app.store.path.write_bytes(b"damaged too")
    if damage == "missing":
        app.paths.database.unlink()
    else:
        app.paths.database.write_bytes(b"not a database" * 100)
    assert app.run("logout", "--local-only", answers=["DELETE"])[0] == 0
    assert not app.store.exists()


# channels check

def test_problems_are_shown_for_each_source(signed_in, telegram):
    from telethon import errors

    numbers = iter(NUMBERS.values())
    next(numbers)
    private, banned = next(numbers), next(numbers)
    telegram.channels[NUMBERS["@Udemy4"]].username = None  # nobody has the name any more
    telegram.channels[NUMBERS["@discudemy_com"]].title = "Evil\x1b[2J\u202etitle"

    def before(request):
        number = getattr(getattr(request, "peer", None), "channel_id", 0)
        for channel, name in ((private, "ChannelPrivateError"), (banned, "ChannelBannedError")):
            if type(request).__name__ == "GetHistoryRequest" and number == int(str(channel)[4:]):
                raise getattr(errors, name)(request)

    telegram.before = before
    code, output, _ = signed_in.run("channels", "check")
    lines = output.splitlines()
    assert code == 1 and "\x1b" not in output and "\u202e" not in output
    assert ": accessible (you are a member)" in lines[0]
    assert ": membership required (Telegram says that it is private" in lines[1]
    assert ": inaccessible (Telegram says that you are banned" in lines[2]
    assert ": resolution error (nobody uses this name" in lines[3]
    assert lines[6].startswith("Accessible: 3 of 6. With a problem: 3. Not checked: 0.")
    assert list(signed_in.statuses().values()) == [
        "accessible", "membership_required", "inaccessible", "resolution_error", "accessible", "accessible",
    ]


def test_check_that_ends_early(signed_in, telegram):
    from telethon import errors
    signed_in.run("channels", "check")
    telegram.requests.clear()

    def before(request):
        if names(telegram).count("GetChannels") == 3:
            raise errors.FloodWaitError(request, capture=600)

    telegram.before = before
    code, output, errors_ = signed_in.run("channels", "check")
    lines = output.splitlines()
    assert code == 1 and "ended early" in errors_ and "asked to wait until" in errors_
    assert [": NOT CHECKED in this run; last result: " in line for line in lines[:6]] == [False] * 2 + [True] * 4
    assert lines[6].startswith("Accessible: 2 of 6. With a problem: 0. Not checked: 4.")
    asked = len(telegram.requests)
    for command in (("check",), ("find",)):
        code, _, errors_ = signed_in.run("channels", *command)
        assert code == 1 and "asked to wait" in errors_
    assert len(telegram.requests) == asked


def test_ended_session(signed_in, telegram):
    telegram.signed_in = False
    code, output, errors = signed_in.run("channels", "check")
    assert code == 1 and "Run logout, then login" in errors and "Not checked: 6" in output
    assert signed_in.store.exists() and signed_in.run("logout")[0] == 0 and not signed_in.store.exists()


def test_channel_of_an_older_database_is_not_replaced_by_a_new_owner_of_its_name(signed_in, telegram):
    """The names of both are old knowledge: one changed hands, and one channel has another name now."""
    old = Channel(-1009999999999, "COURSEFOLDER", "Old channel")
    renamed = NUMBERS["@Udemy4U"]
    with signed_in.database() as database:
        add_channel(database, old)
        add_channel(database, Channel(renamed, "Udemy4U", "Old title"))
    telegram.channels[renamed].username = "another_name"
    telegram.join(telegram.channels[renamed])
    code, output, _ = signed_in.run("channels", "check")
    assert code == 1 and "@coursefolder: resolution error (this name belongs to another channel now)" in output
    assert "@Udemy4U: accessible" in output and "main name now: @another_name" in output
    assert "Accessible: 5 of 6" in output and NUMBERS["@coursefolder"] not in signed_in.store.load().access
    with signed_in.database() as database:
        assert find_source(database, "@coursefolder").channel is None
        assert find_source(database, "@Udemy4U").channel.telegram_id == renamed


def test_changed_name_is_shown(signed_in, telegram):
    signed_in.run("channels", "check")
    telegram.channels[NUMBERS["@udemyzap"]].username = "new_name"
    code, output, _ = signed_in.run("channels", "check")
    assert code == 0 and "main name now: @new_name" in output.splitlines()[5]


def test_access_values_that_cannot_be_saved(signed_in, monkeypatch):
    monkeypatch.setattr(signed_in.store, "save", lambda _saved: (_ for _ in ()).throw(SessionFileError("in use")))
    code, output, errors = signed_in.run("channels", "check")
    assert code == 1 and "in use" in errors and output == ""
    assert set(signed_in.statuses().values()) == {"unchecked"}


# channels find

@pytest.fixture
def private(signed_in, telegram):
    """A private group among chats that must never be saved."""
    from telethon.tl import types

    from fake_telethon import NOW, post

    group = Channel(-1001999999999, None, "Secret course group")
    telegram.add(group, post(1))
    photo = types.ChatPhotoEmpty()
    telegram.join(
        types.User(7, access_hash=7, first_name="A contact"), types.Chat(5, "Old family group", photo, 3, NOW, 1),
        types.Channel(6, "Another private channel", photo, NOW, access_hash=987654321012345),
        telegram.channels[group.telegram_id], telegram.channels[NUMBERS["@coursefolder"]],
    )
    return group


def saved_texts(app):
    with app.database() as database:
        rows = [tuple(r) for name in ("channels", "sources") for r in database.query(f"SELECT * FROM {name}")]
    return str(rows) + str(dict(app.store.load().access))


def test_find_only_shows_the_list(signed_in, private):
    before = saved_texts(signed_in)
    code, output, _ = signed_in.run("channels", "find")
    assert code == 0 and "Nothing was saved" in output and "A contact" not in output
    assert "   1. Old family group (basic group, not supported)" in output.splitlines()
    assert "   3. Secret course group (channel)" in output.splitlines()
    assert "Title of coursefolder (channel, @coursefolder)" in output
    assert saved_texts(signed_in) == before


def test_find_adds_a_private_group(signed_in, private, telegram):
    code, output, _ = signed_in.run("channels", "find", "--source", "My group", answers=["3", "ADD"])
    assert code == 0 and "My group: accessible (you are a member), channel: Secret course group" in output
    assert signed_in.store.load().access == {private.telegram_id: 77}
    saved = saved_texts(signed_in)
    assert "Secret course group" in saved
    assert not any(other in saved for other in ("family", "Another private", "987654321012345", "A contact"))
    telegram.requests.clear()
    assert signed_in.run("channels", "check")[0] == 0
    assert names(telegram)[-2:] == ["GetChannels", "GetHistory"] and "GetDialogs" not in names(telegram)


@pytest.mark.parametrize("answers", [["3", "no"], [""], ["0"], ["6"], ["x"], ["٣"], [KeyboardInterrupt]])
def test_find_can_be_cancelled(signed_in, private, answers):
    before = saved_texts(signed_in)
    assert signed_in.run("channels", "find", "--source", "My group", answers=answers)[0] == 1
    assert saved_texts(signed_in) == before


def test_find_replaces_a_channel_only_after_a_confirmation(signed_in, private):
    signed_in.run("channels", "check")
    command = ("channels", "find", "--source", "UDEMYZAP")
    assert signed_in.run(*command, answers=["3", "yes"])[0] == 1
    with signed_in.database() as database:
        assert find_source(database, "@udemyzap").channel.telegram_id == NUMBERS["@udemyzap"]
    assert signed_in.run(*command, answers=["3", "REPLACE"])[0] == 0
    with signed_in.database() as database:
        source = find_source(database, "@udemyzap")
        assert (source.channel.telegram_id, source.status) == (private.telegram_id, S.ACCESSIBLE)


def test_find_refuses_a_channel_of_another_source(signed_in, private):
    signed_in.run("channels", "check")
    before = saved_texts(signed_in)
    for name in ("New", "@udemyzap"):
        code, _, errors = signed_in.run("channels", "find", "--source", name, answers=["4"])
        assert code == 1 and "already the channel of @coursefolder" in errors
    assert saved_texts(signed_in) == before


def test_find_reports_a_basic_group_as_unsupported(signed_in, private):
    code, output, errors = signed_in.run("channels", "find", "--source", "@udemyzap", answers=["1"])
    assert code == 1 and "not supported" in errors and "inaccessible (an old basic group" in output
    assert signed_in.statuses()["@udemyzap"] == "inaccessible"
    code, _, errors = signed_in.run("channels", "find", "--source", "New", answers=["1"])
    assert code == 1 and "not supported" in errors and "New" not in signed_in.statuses()


def test_find_does_not_add_a_public_name(signed_in, private):
    code, _, errors = signed_in.run("channels", "find", "--source", "@unknown_name", answers=["3"])
    assert code == 1 and "cannot begin with @" in errors and "@unknown_name" not in signed_in.statuses()


def test_find_with_an_empty_list(signed_in):
    code, _, errors = signed_in.run("channels", "find", "--source", "New")
    assert code == 1 and "nothing to choose" in errors


def test_find_without_a_connection(signed_in, telegram):
    def before(_request):
        raise ConnectionError

    telegram.before = before
    code, _, errors = signed_in.run("channels", "find")
    assert code == 1 and "no connection" in errors


# All commands

@pytest.mark.parametrize("command", [
    ["login"], ["logout"], ["channels", "check"], ["channels", "find"], ["logout", "--local-only"],
])
def test_only_one_command_at_a_time(app, telegram, command):
    app.store.save(SavedSession("1x"))
    with only_one(app.paths.root / "collector.lock"):
        code, _, errors = app.run(*command, answers=["DELETE"] if "--local-only" in command else [])
    assert code == 1 and "Another command" in errors and telegram.requests == [] and app.store.exists()


def test_damaged_sign_in(app, telegram):
    app.store.save(SavedSession("1x"))
    app.store.path.write_bytes(b"private words")
    for command in (["logout"], ["channels", "check"], ["channels", "find"]):
        code, _, errors = app.run(*command)
        assert code == 1 and "--local-only" in errors and "private" not in errors
    assert telegram.requests == []


def test_unknown_problem_shows_only_its_type(app, telegram, monkeypatch):
    def fail():
        raise RuntimeError(f"{PHONE} {API_HASH}")

    monkeypatch.setattr(commands, "load_credentials", fail)
    assert app.run("login")[2] == "Unexpected error: RuntimeError\n"


@pytest.mark.parametrize("arguments", [
    ["channels"], ["channels", "join"], ["login", PHONE], ["login", "--password", "x"], ["logout", "--force"],
    ["channels", "find", "--source"], ["collect"],
])
def test_wrong_usage(app, arguments):
    with pytest.raises(SystemExit) as caught:
        app.run(*arguments)
    assert caught.value.code == 2


def test_without_telethon(run_python, tmp_path):
    """The other commands work, and the new ones say what is missing."""
    code, _, errors = run_python("-m", "udemy_app", "--data-dir", tmp_path / "data", "init")
    assert code == 0, errors
    start = "import sys; sys.modules['telethon'] = None; from udemy_app.cli import main; sys.exit(main(sys.argv[1:]))"
    for command in (["status"], ["logout", "--local-only"]):
        assert run_python("-c", start, "--data-dir", tmp_path / "data", *command)[0] == 0
    for command in (["login"], ["logout"], ["channels", "check"], ["channels", "find"]):
        code, _, errors = run_python("-c", start, "--data-dir", tmp_path / "data", *command)
        assert code == 1 and b"Telethon is not installed" in errors


def test_real_commands_in_a_separate_process(run_python, tmp_path):
    """Without a terminal nobody can sign in, and without a sign-in nothing is sent."""
    pytest.importorskip("telethon")
    data = ("-m", "udemy_app", "--data-dir", tmp_path / "data")
    assert run_python(*data, "init")[0] == 0
    code, output, errors = run_python(*data, "login", stdin=-3)
    assert (code, output) == (1, b"")
    assert (b"terminal window" if sys.platform == "win32" else b"never saved without encryption") in errors
    for command in ("check", "find"):
        code, output, errors = run_python(*data, "channels", command, stdin=-3)
        assert (code, output) == (1, b"") and b"Run login first" in errors
    assert not list((tmp_path / "data").rglob("*.dpapi"))
