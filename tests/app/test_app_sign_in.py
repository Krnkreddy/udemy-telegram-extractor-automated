"""
Sign-in and sign-out, with the real Telethon in front of a simulated server.

The phone number, code, password, API ID and hash are invented. Nothing uses the network.
"""

import asyncio
import logging
import os

import pytest

pytest.importorskip("telethon")

from telethon import TelegramClient, errors  # noqa: E402
from telethon.sessions import StringSession  # noqa: E402
from telethon.tl import functions, types  # noqa: E402

from fake_protection import FakeProtection  # noqa: E402
from fake_telethon import CODE, CODE_HASH, NOW, PASSWORD, PHONE, SECRET_HASH, FakeAccount  # noqa: E402
from udemy_app.errors import (  # noqa: E402
    AppError, DatabaseBusy, InvalidValue, ProtectionUnavailable, SessionFileError, SessionUnreadable,
)
from udemy_app.services.collection import Request, waiting_until  # noqa: E402
from udemy_app.services.sources import configure_sources, list_sources  # noqa: E402
from udemy_app.telegram import sign_in  # noqa: E402
from udemy_app.telegram.credentials import Credentials  # noqa: E402
from udemy_app.telegram.session_store import INTERRUPTED, SavedSession, SessionStore  # noqa: E402
from udemy_app.telegram.sign_in import MANUALLY, NotFinished, SignInRefused, StillSignedIn, login, logout  # noqa: E402

API_ID = 7654321
ENTER = ["SendCode", "SignIn"]
WRONG_CODE, WRONG_PASSWORD = "99999", "not-the-password"


@pytest.fixture(autouse=True)
def clean_telethon(monkeypatch):
    """Telethon pauses after some errors, and keeps the list of data centers for the whole process."""
    sleep = asyncio.sleep
    monkeypatch.setattr(asyncio, "sleep", lambda _seconds, *_result: sleep(0))
    monkeypatch.setattr(TelegramClient, "_config", None)


class Answers:
    """The user at the terminal. An answer that is an exception is raised."""

    def __init__(self, world, *answers):
        self.world = world
        self.answers = list(answers)
        self.asked = []
        self.told = []

    def _next(self, kind):
        self.asked.append(kind)
        assert not any(client.is_connected() for client in self.world.clients)  # this can take the user minutes
        answer = self.answers.pop(0)
        if isinstance(answer, type) and issubclass(answer, BaseException):
            raise answer
        return answer

    def tell(self, text):
        self.told.append(text)

    def phone(self):
        return self._next("phone")

    def code(self):
        return self._next("code")

    def password(self):
        return self._next("password")


class World:
    def __init__(self, database, clock, folder):
        self.server = FakeAccount()
        self.database = database
        self.clock = clock
        self.store = SessionStore(folder / "telegram" / "session.dpapi", FakeProtection())
        self.clients = []
        self.load = lambda: Credentials(API_ID, SECRET_HASH)
        self.terminal = None

    def connect(self, session, api_id, api_hash):
        self.clients.append(self.server.client(session, api_id, api_hash))
        return self.clients[-1]

    def login(self, *answers):
        self.terminal = Answers(self, *(answers or (PHONE, CODE)))
        login(self.database, self.store, self.load, self.terminal, connect=self.connect, clock=self.clock,
              monotonic=lambda: 0.0, timeout=1.0)

    def logout(self):
        return logout(self.database, self.store, self.load, connect=self.connect, clock=self.clock,
                      monotonic=lambda: 0.0, timeout=1.0)

    def names(self):
        return [name for name in self.server.names() if name != "GetConfig"]

    def statuses(self):
        return {(str(source.status), source.reason) for source in list_sources(self.database)}

    def nothing_is_saved(self):
        folder = self.store.path.parent
        return not folder.exists() or not list(folder.iterdir())


@pytest.fixture
def world(database, clock, tmp_path):
    assert clock.now == NOW
    configure_sources(database, clock=clock)
    world = World(database, clock, tmp_path)
    yield world
    assert world.server.connections == world.server.disconnections
    for secret in (PHONE, PHONE[1:], CODE_HASH, PASSWORD, SECRET_HASH, str(API_ID)):
        assert secret.encode() not in database.path.read_bytes()


@pytest.fixture
def server(world):
    return world.server


def rpc(name, **values):
    return lambda: getattr(errors, name)(None, **values)


def failing(error, *names, times=1, after=False):
    """Instead of an answer there is an error. With ``after`` the server did what was asked before that."""
    left = [times]

    def fail(request, _answer=None):
        if left[0] and type(request).__name__.removesuffix("Request") in names:
            left[0] -= 1
            raise error() if callable(error) else error
        return _answer

    return {"change" if after else "before": fail}


def break_server(server, *arguments, **options):
    for name, function in failing(*arguments, **options).items():
        setattr(server, name, function)


def test_login(world, server):
    world.login()
    assert world.names() == ENTER and world.terminal.asked == ["phone", "code"]
    assert world.terminal.told == ["Telegram sent a code in your Telegram app."]
    saved = world.store.load()
    assert saved.session == world.clients[0].session.save() and saved.session and saved.access == {}
    assert server.signed_in and world.statuses() == {("unchecked", "new_sign_in")}


def test_what_telegram_learns_about_this_device(world, server):
    world.login()
    assert server.introductions
    for hello in server.introductions:
        assert (hello.device_model, hello.system_version, hello.app_version) == ("UdemyTelegram", "1.0", "1.46.0")
        assert (hello.api_id, hello.lang_code, hello.system_lang_code) == (API_ID, "en", "en")
    (request,) = server.asked("SendCode")
    assert (request.phone_number, request.api_id, request.api_hash) == (PHONE, API_ID, SECRET_HASH)
    assert not any(vars(request.settings).values())


def test_no_private_data_is_fetched(world, server):
    """Telethon's own connect and sign-in ask for the user, the state and the missed messages."""
    server.password = PASSWORD
    server.home = 4
    world.login(PHONE, CODE, PASSWORD)
    world.logout()
    assert set(server.names()) == {"GetConfig", "SendCode", "SignIn", "GetPassword", "CheckPassword", "LogOut"}


@pytest.mark.parametrize("phone", ["+1 555 010-0123", "+1 (555) 010.0123", f"  {PHONE} "])
def test_ways_to_write_the_phone_number_and_the_code(world, phone):
    world.login(phone, "24-680 13579")
    assert world.store.exists()


@pytest.mark.parametrize("phone", [
    "", "15550100123", "+1555", "+1555010012345678", "+1555x100123", "+٧٧٧٧٧٧٧٧",
])
def test_phone_number_that_cannot_be_right(world, server, phone):
    with pytest.raises(InvalidValue) as caught:
        world.login(phone)
    assert server.requests == [] and (not phone or phone not in str(caught.value))


def test_wrong_code_can_be_corrected(world):
    world.login(PHONE, WRONG_CODE, WRONG_CODE, CODE)
    assert world.names() == ["SendCode", *["SignIn"] * 3] and world.store.exists()
    assert world.terminal.told[1:] == ["The code is wrong. Attempts left: 2", "The code is wrong. Attempts left: 1"]


def test_code_that_is_wrong_too_often(world, server):
    with pytest.raises(SignInRefused, match="too often"):
        world.login(PHONE, *[WRONG_CODE] * 3, CODE)
    assert world.names() == ["SendCode", *["SignIn"] * 3]  # Telegram clearly said no, so there is nothing to end
    assert world.nothing_is_saved() and not server.signed_in


def test_two_step_password(world, server):
    server.password = PASSWORD
    world.login(PHONE, CODE, WRONG_PASSWORD, PASSWORD)
    assert world.names() == [*ENTER, *["GetPassword", "CheckPassword"] * 2] and world.store.exists()
    assert world.terminal.asked == ["phone", "code", "password", "password"]
    assert not any(secret in str(vars(r)) for r in server.requests for secret in (PASSWORD, WRONG_PASSWORD))


def test_password_that_is_wrong_too_often(world, server):
    server.password = PASSWORD
    with pytest.raises(SignInRefused, match="too often"):
        world.login(PHONE, CODE, *[WRONG_PASSWORD] * 3, PASSWORD)
    assert world.nothing_is_saved() and not server.signed_in and "LogOut" not in world.names()


@pytest.mark.parametrize("name", ["SrpIdInvalidError", "SrpPasswordChangedError"])
def test_outdated_password_values_are_renewed_once(world, server, name):
    server.password = PASSWORD
    break_server(server, rpc(name), "CheckPassword")
    world.login(PHONE, CODE, PASSWORD)
    assert world.names()[2:] == ["GetPassword", "CheckPassword"] * 2 and world.terminal.asked.count("password") == 1


def test_unknown_password_method(world, server):
    server.password = PASSWORD

    def change(request, answer):
        if isinstance(request, functions.account.GetPasswordRequest):
            answer.current_algo = types.PasswordKdfAlgoUnknown()
        return answer

    server.change = change
    with pytest.raises(SignInRefused, match="does not know"):
        world.login(PHONE, CODE, PASSWORD)
    assert world.nothing_is_saved()


# The data center

def test_account_in_another_data_center(world, server):
    server.home = 4
    world.login()
    assert world.names() == ["SendCode", "SendCode", "SignIn"]
    session = StringSession(world.store.load().session)
    assert (session.dc_id, session.server_address) == (4, "192.0.2.4")
    assert server.connections == 3  # the second data center, and again after the question


def test_second_move_to_another_data_center_is_not_followed(world, server):
    break_server(server, rpc("PhoneMigrateError", capture=3), "SendCode", times=9)
    with pytest.raises(AppError):
        world.login()
    assert world.names() == ["SendCode", "SendCode"] and world.nothing_is_saved()


# What Telegram can refuse

@pytest.mark.parametrize(("name", "text"), [
    ("PhoneNumberInvalidError", "country code"), ("PhoneNumberBannedError", "blocked"),
    ("PhoneNumberFloodError", "tomorrow"), ("PhonePasswordFloodError", "tomorrow"),
    ("ApiIdInvalidError", "API ID"), ("ApiIdPublishedFloodError", "API ID"),
    ("UpdateAppToLoginError", "UpdateAppToLoginError"), ("UserDeactivatedError", "limited"),
])
def test_refusal_of_the_phone_number(world, server, name, text):
    break_server(server, rpc(name), "SendCode")
    with pytest.raises(AppError, match=text) as caught:
        world.login()
    assert world.names() == ["SendCode"] and world.nothing_is_saved() and PHONE[1:] not in str(caught.value)


@pytest.mark.parametrize(("name", "text"), [
    ("PhoneCodeExpiredError", "expired"), ("PhoneNumberUnoccupiedError", "no Telegram account"),
])
def test_refusal_of_the_code(world, server, name, text):
    break_server(server, rpc(name), "SignIn")
    with pytest.raises(SignInRefused, match=text):
        world.login()
    assert world.names() == ENTER and world.nothing_is_saved()


def test_private_text_of_an_unknown_error_is_not_shown(world, server):
    break_server(server, rpc("BadRequestError", message="private text"), "SignIn")
    with pytest.raises(SignInRefused) as caught:
        world.login()
    assert "private" not in str(caught.value) and "BadRequestError" in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_phone_number_without_an_account(world, server):
    server.change = lambda request, answer: (
        types.auth.AuthorizationSignUpRequired() if isinstance(request, functions.auth.SignInRequest) else answer
    )
    with pytest.raises(SignInRefused, match="no Telegram account"):
        world.login()
    assert world.nothing_is_saved()


@pytest.mark.parametrize("kind", [
    types.auth.SentCodeTypeEmailCode("x***@example.com", 6), types.auth.SentCodeTypeSetUpEmailRequired(),
    types.auth.SentCodeTypeFlashCall("*"), types.auth.SentCodeTypeMissedCall("1", 4),
])
def test_unsupported_ways_to_send_the_code(world, server, kind):
    server.code_type = kind
    with pytest.raises(SignInRefused, match="does not support"):
        world.login()
    assert world.names() == ["SendCode"] and world.terminal.asked == ["phone"]


@pytest.mark.parametrize("kind", [types.auth.SentCodeTypeSms(5), types.auth.SentCodeTypeCall(5)])
def test_other_ways_to_send_the_code(world, server, kind):
    server.code_type = kind
    world.login()
    assert world.store.exists()


def test_sign_in_without_a_code(world, server):
    def change(request, answer):
        return types.auth.SentCodeSuccess(server._welcome()) if type(request).__name__ == "SendCodeRequest" else answer

    server.change = change
    world.login(PHONE)
    assert world.names() == ["SendCode"] and world.store.exists()


# Waits

@pytest.mark.parametrize("name", ["SendCode", "SignIn", "CheckPassword"])
def test_wait_is_saved_and_respected(world, server, clock, database, name):
    server.password = PASSWORD
    break_server(server, rpc("FloodWaitError", capture=3600), name)
    with pytest.raises(AppError, match="3600 seconds"):
        world.login(PHONE, CODE, PASSWORD)
    assert world.names()[-1] == name and world.nothing_is_saved()  # nothing was repeated or ended
    assert (waiting_until(database, Request.SIGN_IN, clock=clock) - clock.now).total_seconds() == 3600
    asked = len(server.requests)
    with pytest.raises(NotFinished, match="asked to wait"):
        world.login()
    assert len(server.requests) == asked and world.terminal.asked == []
    clock.advance(3601)
    server.now = clock.now
    world.login(PHONE, CODE, PASSWORD)
    assert world.store.exists()


# Lost connections, interruptions and failures to save: no sign-in is left behind

@pytest.mark.parametrize("error", [ConnectionError, TimeoutError, rpc("AuthRestartError")])
def test_no_connection_while_the_code_is_requested(world, server, error):
    break_server(server, error, "SendCode")
    with pytest.raises(NotFinished, match="no connection"):
        world.login()
    assert world.names() == ["SendCode"] and world.nothing_is_saved()


@pytest.mark.parametrize("name", ["SignIn", "CheckPassword"])
@pytest.mark.parametrize("error", [ConnectionError, KeyboardInterrupt, lambda: errors.TypeNotFoundError(1, b"private")])
@pytest.mark.parametrize("after", [True, False])
def test_lost_answer_is_cleaned_up(world, server, name, error, after):
    """It is unknown if Telegram signed the user in. Both are possible here, and both end the same way."""
    server.password = PASSWORD if name == "CheckPassword" else None
    break_server(server, error, name, after=after)
    with pytest.raises(NotFinished, match="Telegram ended the new session again") as caught:
        world.login(PHONE, CODE, PASSWORD)
    assert world.names()[-1] == "LogOut" and not server.signed_in and world.nothing_is_saved()
    assert "private" not in str(caught.value) and MANUALLY not in str(caught.value)


@pytest.mark.parametrize(("error", "tries"), [
    (ConnectionError, 2), (rpc("FloodWaitError", capture=9), 1), (KeyboardInterrupt, 1),
    (rpc("AuthKeyDuplicatedError"), 1),
])
def test_cleanup_that_telegram_does_not_confirm(world, server, error, tries):
    break_server(server, error, "LogOut", times=9)
    world.store.save = lambda _saved: (_ for _ in ()).throw(SessionFileError("The disk is full."))
    with pytest.raises(NotFinished) as caught:
        world.login()
    assert MANUALLY in str(caught.value) and "The disk is full." in str(caught.value)
    assert world.names().count("LogOut") == tries and world.nothing_is_saved()


@pytest.mark.parametrize("error", [SessionFileError, ProtectionUnavailable, KeyboardInterrupt, RuntimeError])
def test_sign_in_that_cannot_be_saved_is_ended(world, server, error):
    def fail(_saved):
        raise error("private text" if error is RuntimeError else "the cause")

    world.store.save = fail
    with pytest.raises(NotFinished, match="Telegram ended the new session again") as caught:
        world.login()
    assert not server.signed_in and world.names() == [*ENTER, "LogOut"] and "private" not in str(caught.value)


def test_user_stops_just_after_the_file_was_written(world, server):
    save = world.store.save

    def save_and_stop(saved):
        save(saved)
        raise KeyboardInterrupt

    world.store.save = save_and_stop
    with pytest.raises(NotFinished, match="ended the new session again"):
        world.login()
    assert not server.signed_in and world.nothing_is_saved()


def test_second_attempt_to_clean_up_succeeds(world, server):
    world.store.save = lambda _saved: (_ for _ in ()).throw(SessionFileError("x"))
    break_server(server, ConnectionError, "LogOut")
    with pytest.raises(NotFinished, match="ended the new session again"):
        world.login()
    assert not server.signed_in


@pytest.mark.parametrize("answers", [
    (KeyboardInterrupt,), (PHONE, KeyboardInterrupt), (PHONE, CODE, KeyboardInterrupt),
])
def test_user_stops_at_a_question(world, server, answers):
    server.password = PASSWORD
    with pytest.raises(KeyboardInterrupt):
        world.login(*answers)
    assert world.nothing_is_saved() and not server.signed_in and "LogOut" not in world.names()


def test_wrong_clock(world, server, clock):
    clock.advance(3600)
    with pytest.raises(NotFinished, match="clock"):
        world.login()
    assert world.names() == [] and world.nothing_is_saved()


def test_clock_that_changes_during_the_sign_in(world, server, clock):
    """The sign-out must work although the clock is wrong."""
    def change(request, answer):
        if type(request).__name__ == "SignInRequest":
            clock.advance(3600)
        return answer

    server.change = change
    with pytest.raises(NotFinished, match="ended the new session again.*clock"):
        world.login()
    assert not server.signed_in


# A program that is killed cannot clean up

KILLED = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[2])
import test_app_sign_in as tests
from udemy_app.storage.database import Database
from udemy_app.telegram.session_store import SessionStore

folder, _, moment, password = sys.argv[1:]
with Database.open(Path(folder, "app.sqlite3")) as database:
    world = tests.World(database, lambda: tests.NOW, Path(folder))
    world.server.password = password or None

    def die(request, answer):
        if type(request).__name__ == f"{moment}Request":
            os._exit(9 if world.server.signed_in else 8)
        return answer

    world.server.change = die
    if moment == "save":
        world.store.save = lambda _saved: os._exit(9 if world.server.signed_in else 8)
    world.login(tests.PHONE, tests.CODE, tests.PASSWORD)
"""


@pytest.mark.parametrize(("moment", "password", "code"), [
    ("SignIn", "", 9), ("CheckPassword", PASSWORD, 9), ("save", "", 9), ("save", PASSWORD, 9),
    ("GetPassword", PASSWORD, 8),  # the code was right, but without the password nobody is signed in
])
def test_killed_program_leaves_a_session_that_can_be_ended(
    database, clock, tmp_path, run_python, moment, password, code,
):
    database.connection.execute("VACUUM INTO ?", (str(tmp_path / "app.sqlite3"),))
    script = tmp_path / "killed.py"
    script.write_text(KILLED)
    result, _, problem = run_python(script, tmp_path, os.path.dirname(__file__), moment, password)
    assert result == code, problem

    world = World(database, clock, tmp_path)
    world.server.signed_in = code == 9
    saved = world.store.load()
    assert saved.unfinished and StringSession(saved.session).auth_key
    with pytest.raises(NotFinished) as caught:
        world.login()
    assert str(caught.value) == INTERRUPTED and world.terminal.asked == [] and world.server.connections == 0
    assert world.store.load() == saved
    assert world.logout() and world.names() == ["LogOut"]
    assert not world.server.signed_in and world.nothing_is_saved()
    world.login()
    assert not world.store.load().unfinished


def test_same_session_is_saved_before_and_after_telegram_says_yes(world, server):
    server.password, server.home = PASSWORD, 4
    saved = {}
    server.before = lambda request: saved.update({type(request).__name__: world.store.load()})
    world.login(PHONE, CODE, PASSWORD)
    before = saved["SignInRequest"]
    assert saved["SendCodeRequest"] is None and before.unfinished and saved["CheckPasswordRequest"] == before
    assert world.store.load() == SavedSession(before.session)


@pytest.mark.parametrize("error", [SessionFileError, ProtectionUnavailable, KeyboardInterrupt])
def test_telegram_is_not_asked_if_the_session_cannot_be_saved_before(world, server, error):
    def fail(_session):
        raise error("the cause")

    world.store.save_unfinished = fail
    with pytest.raises(error, match="the cause"):
        world.login()
    assert world.names() == ["SendCode"] and not server.signed_in and world.nothing_is_saved()


def test_sign_in_without_a_code_that_cannot_be_saved_is_ended(world, server):
    """Here Telegram has signed the user in before the program could save anything."""
    def change(request, answer):
        if type(request).__name__ == "SendCodeRequest":
            return types.auth.SentCodeSuccess(server._welcome())
        return answer

    server.change = change
    world.store.save_unfinished = lambda _session: (_ for _ in ()).throw(SessionFileError("The disk is full."))
    with pytest.raises(NotFinished, match="ended the new session again.*The disk is full"):
        world.login(PHONE)
    assert world.names() == ["SendCode", "LogOut"] and not server.signed_in and world.nothing_is_saved()


def test_unfinished_file_that_cannot_be_deleted_is_explained_later(world, server):
    delete, world.store.delete = world.store.delete, lambda: (_ for _ in ()).throw(SessionFileError("in use"))
    with pytest.raises(SignInRefused, match="too often"):
        world.login(PHONE, *[WRONG_CODE] * 3)
    world.store.delete = delete
    with pytest.raises(NotFinished, match="interrupted"):
        world.login()
    assert world.logout() and world.nothing_is_saved()


@pytest.mark.parametrize("unfinished", [False, True])
def test_question_for_the_password_does_not_confirm_a_sign_out(world, server, unfinished):
    world.login()
    if unfinished:
        world.store.save_unfinished(world.store.load().session)
    before, saved = world.store.path.read_bytes(), world.store.load()
    break_server(server, rpc("SessionPasswordNeededError"), "LogOut")
    with pytest.raises(StillSignedIn, match="did not confirm the sign-out.*was kept.*may still be active") as caught:
        world.logout()
    assert "Settings > Devices" in str(caught.value) and saved.session not in str(caught.value)
    assert server.signed_in and world.store.path.read_bytes() == before
    assert saved.unfinished == unfinished and world.statuses() == {("unchecked", "new_sign_in")}
    assert world.logout() and not server.signed_in and world.nothing_is_saved()  # only now it is confirmed


def test_unfinished_session_is_kept_without_a_confirmation(world, server):
    world.login()
    world.store.save_unfinished(world.store.load().session)
    break_server(server, ConnectionError, "LogOut")
    with pytest.raises(StillSignedIn, match="was kept"):
        world.logout()
    assert server.signed_in and world.store.load().unfinished
    assert world.logout() and not server.signed_in and world.nothing_is_saved()


# Before the first question

def test_nobody_is_asked_if_the_sign_in_could_not_be_saved(world, server):
    world.store.check = lambda: (_ for _ in ()).throw(ProtectionUnavailable("no DPAPI"))
    with pytest.raises(ProtectionUnavailable):
        world.login()
    assert world.terminal.asked == [] and server.connections == 0


def test_second_login_is_refused(world, server):
    world.login()
    before = world.store.path.read_bytes()
    with pytest.raises(NotFinished, match="logout first"):
        world.login()
    assert world.terminal.asked == [] and world.store.path.read_bytes() == before and world.names() == ENTER


def test_damaged_file_is_not_replaced(world, server):
    world.store.path.parent.mkdir()
    world.store.path.write_bytes(b"damaged")
    with pytest.raises(NotFinished):
        world.login()
    assert world.store.path.read_bytes() == b"damaged" and server.connections == 0


def test_checks_of_an_earlier_sign_in_do_not_count(world, database):
    with database.transaction() as connection:
        connection.execute("INSERT INTO channels VALUES (1, -1005, 'coursefolder', 'C', 1, 'n', 'n')")
        connection.execute(
            "UPDATE sources SET status = 'accessible', channel_id = 1, checked_at = 'n' WHERE name = '@coursefolder'"
        )
    world.login()
    assert world.statuses() == {("unchecked", "new_sign_in")}
    source = next(s for s in list_sources(database) if s.name == "@coursefolder")
    assert source.channel.telegram_id == -1005 and source.checked_at is None  # the number stays valid


def test_busy_database_stops_before_telegram_is_asked(world, server, monkeypatch):
    def busy(*_arguments, **_options):
        raise DatabaseBusy("busy")

    monkeypatch.setattr(sign_in, "forget_checks", busy)
    with pytest.raises(DatabaseBusy):
        world.login()
    assert server.connections == 0


# Sign-out

@pytest.fixture
def signed_in(world):
    world.login()
    world.server.requests.clear()
    return world


def test_logout(signed_in, server):
    assert signed_in.logout()
    assert signed_in.names() == ["LogOut"] and not server.signed_in and signed_in.nothing_is_saved()
    assert signed_in.statuses() == {("unchecked", "signed_out")}
    assert not signed_in.logout()
    signed_in.login()
    assert signed_in.store.exists()


@pytest.mark.parametrize("name", [
    "AuthKeyUnregisteredError", "AuthKeyInvalidError", "SessionRevokedError", "SessionExpiredError",
])
def test_session_that_ended_earlier(signed_in, server, name):
    break_server(server, rpc(name), "LogOut")
    assert signed_in.logout() and signed_in.nothing_is_saved()


@pytest.mark.parametrize("error", [
    ConnectionError, TimeoutError, KeyboardInterrupt, rpc("ServerError", message="private"), errors.AuthKeyNotFound,
    rpc("AuthKeyDuplicatedError"), rpc("AuthKeyPermEmptyError"), rpc("UserDeactivatedError"),
    rpc("RPCError", message="private"),
    rpc("FloodWaitError", capture=100), lambda: errors.TypeNotFoundError(1, b"private"), ZeroDivisionError,
])
def test_unclear_sign_out_keeps_the_file(signed_in, server, error):
    before = signed_in.store.load()
    break_server(server, error, "LogOut")
    with pytest.raises(StillSignedIn, match="was kept") as caught:
        signed_in.logout()
    assert "private" not in str(caught.value) and "--local-only" in str(caught.value)
    assert signed_in.store.load() == before and signed_in.names() == ["LogOut"]
    assert signed_in.statuses() == {("unchecked", "new_sign_in")}


def test_lost_confirmation_is_found_out_by_the_next_logout(signed_in, server):
    break_server(server, ConnectionError, "LogOut", after=True)
    with pytest.raises(StillSignedIn):
        signed_in.logout()
    assert not server.signed_in and signed_in.store.exists()
    assert signed_in.logout() and signed_in.nothing_is_saved()


def test_answer_that_is_no_confirmation(signed_in, server):
    server.change = lambda request, answer: (
        types.help.NoAppUpdate() if type(request).__name__ == "LogOutRequest" else answer
    )
    with pytest.raises(StillSignedIn):
        signed_in.logout()
    assert signed_in.store.exists()


def test_wait_before_a_sign_out(signed_in, server, clock):
    break_server(server, rpc("FloodWaitError", capture=100), "LogOut")
    with pytest.raises(StillSignedIn):
        signed_in.logout()
    with pytest.raises(NotFinished, match="asked to wait"):
        signed_in.logout()
    assert signed_in.names() == ["LogOut"]
    clock.advance(101)
    assert signed_in.logout()


def test_sign_out_with_a_wrong_clock(signed_in, clock):
    clock.advance(86400)
    assert signed_in.logout() and signed_in.nothing_is_saved()


def test_confirmed_sign_out_although_the_file_stays(signed_in, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(signed_in.store, "delete", lambda: (_ for _ in ()).throw(SessionFileError("in use")))
        with pytest.raises(SessionFileError):
            signed_in.logout()
    assert signed_in.logout() and signed_in.nothing_is_saved()  # Telegram says that the session has ended


def test_sign_out_does_not_need_the_statuses(signed_in, monkeypatch):
    monkeypatch.setattr(sign_in, "forget_checks", lambda *_a, **_o: (_ for _ in ()).throw(DatabaseBusy("busy")))
    assert signed_in.logout() and signed_in.nothing_is_saved()


def test_unreadable_files_are_kept(world, server):
    world.store.save(SavedSession("1private session"))
    with pytest.raises(SessionUnreadable) as caught:
        world.logout()
    assert "private" not in str(caught.value) and caught.value.__suppress_context__
    world.store.path.write_bytes(b"damaged")
    with pytest.raises(SessionUnreadable):
        world.logout()
    assert world.store.exists() and server.connections == 0


# Nothing else

def test_only_these_requests_are_possible(world, server):
    with sign_in.SignIn(server.client(), clock=world.clock) as telegram:
        for request in (
            functions.channels.JoinChannelRequest(types.InputChannel(1, 1)), functions.updates.GetStateRequest(),
            functions.auth.ExportLoginTokenRequest(1, "x", []), functions.messages.GetDialogsRequest(None, 0, None, 1, 0),
        ):
            with pytest.raises(ValueError, match="not allowed"):
                telegram._send(request)
    assert server.requests == []


def test_nothing_is_logged_or_printed(world, server, caplog, capsys):
    server.password = PASSWORD
    with caplog.at_level(logging.DEBUG):
        world.login(PHONE, WRONG_CODE, CODE, WRONG_PASSWORD, PASSWORD)
        world.logout()
    assert not [record for record in caplog.records if record.name != "asyncio"] and capsys.readouterr() == ("", "")
    assert not any(secret in caplog.text for secret in (PHONE, CODE, PASSWORD, SECRET_HASH))
    told = " ".join(world.terminal.told)
    assert not any(secret in told for secret in (PHONE, CODE, WRONG_CODE, PASSWORD, WRONG_PASSWORD))
