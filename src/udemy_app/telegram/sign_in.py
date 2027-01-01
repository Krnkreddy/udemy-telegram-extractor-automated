"""
Sign in to Telegram and out again.

Telethon's own ``sign_in`` also fetches private updates, so the requests are sent one by one here. Nothing is
repeated except the request for the code, once, after Telegram named the data center of the account.

There are only two ends: either the sign-in is saved completely and encrypted, or the program asks Telegram to
end it again. If Telegram does not confirm that, the user is told where to end it.

Phone number, code and password are passed on to Telegram and kept nowhere.
"""

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import timedelta
from typing import Protocol

from telethon import TelegramClient, errors, password as telethon_password
from telethon.sessions import StringSession
from telethon.tl import functions, types

from udemy_app.clock import Clock, utc_now
from udemy_app.errors import AppError, InvalidValue, SessionUnreadable
from udemy_app.services.collection import Request, save_wait, waiting_until
from udemy_app.services.sources import forget_checks
from udemy_app.storage.database import Database
from udemy_app.telegram.client import DEVICE, Connection, create_client
from udemy_app.telegram.credentials import Credentials
from udemy_app.telegram.gateway import (
    EXPLAINED, AccessDenied, ConnectionLost, GatewayError, NotSignedIn, RateLimited, WrongClock,
)
from udemy_app.telegram.session_store import INTERRUPTED, SavedSession, SessionStore

CODE_TRIES = 3
PASSWORD_TRIES = 3
SIGN_OUT_TRIES = 2  # after a sign-in that cannot be saved
MANUALLY = f'In Telegram, open Settings > Devices and end the session "{DEVICE}" there.'

_DELIVERED = {
    types.auth.SentCodeTypeApp: "in your Telegram app",
    types.auth.SentCodeTypeSms: "by SMS",
    types.auth.SentCodeTypeCall: "by a phone call",
    types.auth.SentCodeTypeFragmentSms: "on fragment.com",
}
# Telegram says clearly that the session does not exist any more. Other problems can have other causes.
_ENDED = (
    errors.AuthKeyInvalidError, errors.AuthKeyUnregisteredError, errors.SessionExpiredError, errors.SessionRevokedError,
)
_REFUSALS = (
    (errors.PhoneNumberInvalidError, "Telegram does not know this phone number. Enter it with its country code."),
    (errors.PhoneNumberUnoccupiedError, "There is no Telegram account with this phone number."),
    (errors.PhoneNumberBannedError, "Telegram has blocked this phone number."),
    ((errors.PhoneNumberFloodError, errors.PhonePasswordFloodError),
     "Telegram refuses more attempts for now, and does not say for how long. Try again tomorrow."),
    (errors.PhoneCodeExpiredError, "The code has expired. Run login again to get a new one."),
)


class SignInRefused(GatewayError):
    """Telegram clearly refused: nobody is signed in because of this request."""

    reason = "sign_in_refused"


class WrongCode(SignInRefused):
    pass


class WrongPassword(SignInRefused):
    pass


class PasswordNeeded(SignInRefused):
    """Not an error: the code was right, and the account also has a password."""


class PasswordChanged(SignInRefused):
    """The values for the check of the password are out of date."""


class WrongDataCenter(SignInRefused):
    """Telethon has already changed to the right one."""


class SessionEnded(NotSignedIn):
    """Telegram does not know this session any more."""


class NotFinished(AppError):
    """A sign-in could not be completed and saved."""


class StillSignedIn(AppError):
    """Telegram did not confirm the sign-out, so the saved sign-in was kept."""


class Terminal(Protocol):
    """Where the user answers. Nothing that is entered may be shown again or logged."""

    def tell(self, text: str) -> None: ...

    def phone(self) -> str: ...

    def code(self) -> str: ...

    def password(self) -> str: ...


class SignIn(Connection):
    """The few requests of a sign-in and a sign-out. Each method sends one of them, or two for the password."""

    _allowed = (
        functions.account.GetPasswordRequest, functions.auth.CheckPasswordRequest, functions.auth.LogOutRequest,
        functions.auth.SendCodeRequest, functions.auth.SignInRequest,
    )

    def __init__(
        self, client: TelegramClient, *, save_unfinished: Callable[[], None] = lambda: None, **options: object,
    ) -> None:
        """``save_unfinished`` is called before each request that can sign the user in."""
        super().__init__(client, **options)
        self._save_unfinished = save_unfinished
        # True from the moment in which Telegram can have signed the user in, until it clearly says no.
        self.perhaps_signed_in = False

    def request_code(self, phone: str, credentials: Credentials) -> types.auth.SentCode | None:
        """None if Telegram signs the user in without a code."""
        self._client._authorized = False  # otherwise Telethon asks for the state of the account first
        request = functions.auth.SendCodeRequest(
            phone, credentials.api_id, credentials.api_hash, types.CodeSettings(),
        )
        try:
            answer = self._send(request)
        except WrongDataCenter:
            answer = self._send(request)
        if isinstance(answer, types.auth.SentCodeSuccess):
            self.perhaps_signed_in = True
            with self._signing_in():
                self._signed_in(answer.authorization)
            return None
        if not isinstance(answer, types.auth.SentCode) or type(answer.type) not in _DELIVERED:
            raise SignInRefused("Telegram wants to send the code in a way that this application does not support.")
        return answer

    def enter_code(self, phone: str, sent: types.auth.SentCode, code: str) -> None:
        with self._signing_in():
            self._signed_in(self._send(functions.auth.SignInRequest(phone, sent.phone_code_hash, code)))

    def enter_password(self, password: str) -> None:
        details = self._send(functions.account.GetPasswordRequest())
        try:
            check = telethon_password.compute_check(details, password)
        except ValueError:
            raise SignInRefused("Telegram uses a method for the password that Telethon does not know.") from None
        with self._signing_in():
            self._signed_in(self._send(functions.auth.CheckPasswordRequest(check)))

    def sign_out(self) -> None:
        """Returns if Telegram confirmed it. ``SessionEnded`` means that there was nothing left to end."""
        answer = self._send(functions.auth.LogOutRequest(), timed=False)
        if not isinstance(answer, types.auth.LoggedOut):
            raise GatewayError
        self.perhaps_signed_in = False

    def undo(self) -> bool:
        """End a sign-in that is not saved. Returns whether Telegram confirmed that nobody is signed in."""
        for _ in range(SIGN_OUT_TRIES):
            try:
                self.sign_out()
                return True
            except SessionEnded:
                return True
            except ConnectionLost:
                continue
            except (Exception, KeyboardInterrupt):
                break
        return False

    @contextmanager
    def _signing_in(self) -> Iterator[None]:
        self._save_unfinished()  # if this fails, Telegram is not asked
        self.perhaps_signed_in = True
        try:
            yield
        except WrongClock:
            raise
        except (SignInRefused, RateLimited, AccessDenied):
            self.perhaps_signed_in = False
            raise

    def _signed_in(self, answer: object) -> None:
        if isinstance(answer, types.auth.AuthorizationSignUpRequired):
            raise SignInRefused("There is no Telegram account with this phone number.")
        if not isinstance(answer, types.auth.Authorization):
            raise GatewayError

    @staticmethod
    def _translate(error: Exception) -> Exception:
        for known, translation in (
            (errors.SessionPasswordNeededError, PasswordNeeded),
            (errors.PasswordHashInvalidError, WrongPassword),
            ((errors.SrpIdInvalidError, errors.SrpPasswordChangedError), PasswordChanged),
            ((errors.PhoneCodeInvalidError, errors.PhoneCodeEmptyError), WrongCode),
            (errors.InvalidDCError, WrongDataCenter),
            (_ENDED, SessionEnded),
        ):
            if isinstance(error, known):
                return translation()
        for known, text in _REFUSALS:
            if isinstance(error, known):
                return SignInRefused(text)
        translated = Connection._translate(error)
        if type(translated) is GatewayError:  # Telegram answered with an error that is not known here
            return SignInRefused(f"Telegram refused the request ({type(error).__name__}).")
        return translated


Connect = Callable[[StringSession, int, str], TelegramClient]


def login(
    database: Database, store: SessionStore, load: Callable[[], Credentials], terminal: Terminal, *,
    connect: Connect = create_client, clock: Clock = utc_now, **options: object,
) -> None:
    """
    Sign in and save it encrypted, or raise an error. The caller holds the lock of the application.

    Nobody is asked for a code before it is certain that the sign-in could be saved.
    """
    store.check()
    _refuse_if_saved(store)
    _refuse_while_waiting(database, clock)
    credentials = load()
    phone = _phone(terminal.phone())
    # Access values belong to one sign-in. So what an earlier one could reach says nothing about the new one.
    forget_checks(database, "new_sign_in", clock=clock)

    session = StringSession()
    client = connect(session, credentials.api_id, credentials.api_hash)
    with SignIn(
        client, save_unfinished=lambda: store.save_unfinished(_text(session)), clock=clock, **options,
    ) as telegram:
        try:
            _answer_questions(telegram, phone, credentials, terminal)
            store.save(SavedSession(_text(session)))
        except BaseException as error:
            if isinstance(error, RateLimited):
                _remember_wait(database, error, clock)
            if not telegram.perhaps_signed_in:
                with suppress(AppError):  # if the unfinished one stays, the next login says what to do
                    store.delete()
                raise _explained(error) from None
            cause = str(_explained(error)) if isinstance(error, AppError) else type(error).__name__
            if telegram.undo():
                end = "Telegram ended the new session again."
            else:
                end = f"Telegram did not confirm that the new session has ended. {MANUALLY}"
            with suppress(AppError):  # the file can exist already if the user stopped at the very last moment
                store.delete()
            raise NotFinished(f"The sign-in was not completed. {end} Cause: {cause}") from None


def logout(
    database: Database, store: SessionStore, load: Callable[[], Credentials], *,
    connect: Connect = create_client, clock: Clock = utc_now, **options: object,
) -> bool:
    """
    End the session at Telegram, then delete the saved sign-in. Returns False if there was none.

    The file is deleted only if Telegram confirms the end or says that the session does not exist any more.
    """
    saved = store.load()
    if saved is None:
        return False
    _refuse_while_waiting(database, clock)
    credentials = load()
    client = connect(open_session(saved), credentials.api_id, credentials.api_hash)
    with SignIn(client, clock=clock, **options) as telegram:
        try:
            telegram.sign_out()
        except SessionEnded:
            pass
        except (Exception, KeyboardInterrupt) as error:
            if isinstance(error, RateLimited):
                _remember_wait(database, error, clock)
            cause = str(_explained(error)) if isinstance(error, AppError) else type(error).__name__
            if isinstance(error, PasswordNeeded):  # it says nothing about the end of the session
                cause = "Telegram asked for the two-step password, so the session may still be active."
            raise StillSignedIn(
                f"Telegram did not confirm the sign-out, so the saved sign-in was kept. Cause: {cause}"
                " Try again later. If that never works, end the session in Telegram under Settings > Devices and"
                " run: logout --local-only"
            ) from None
    store.delete()
    with suppress(AppError):  # the next login does this again, and there it must work
        forget_checks(database, "signed_out", clock=clock)
    return True


def open_session(saved: SavedSession) -> StringSession:
    try:
        return StringSession(saved.session)
    except Exception:  # the original error could contain a part of the session
        raise SessionUnreadable("The saved sign-in is not valid. To remove it, run: logout --local-only") from None


def _answer_questions(telegram: SignIn, phone: str, credentials: Credentials, terminal: Terminal) -> None:
    sent = telegram.request_code(phone, credentials)
    if sent is None:
        return
    terminal.tell(f"Telegram sent a code {_DELIVERED[type(sent.type)]}.")
    for left in reversed(range(CODE_TRIES)):
        telegram.rest()
        code = re.sub(r"[\s-]", "", terminal.code())
        try:
            telegram.enter_code(phone, sent, code)
            return
        except PasswordNeeded:
            break
        except WrongCode:
            if not left:
                raise SignInRefused("The code was wrong too often. Run login again to get a new one.") from None
            terminal.tell(f"The code is wrong. Attempts left: {left}")
    terminal.tell("This account has a two-step password.")
    for left in reversed(range(PASSWORD_TRIES)):
        telegram.rest()
        password = terminal.password()
        try:
            try:
                telegram.enter_password(password)
            except PasswordChanged:
                telegram.enter_password(password)  # once more with new values from Telegram
            return
        except WrongPassword:
            if not left:
                raise SignInRefused("The password was wrong too often. Nobody was signed in.") from None
            terminal.tell(f"The password is wrong. Attempts left: {left}")


def _text(session: StringSession) -> str:
    text = session.save()
    if not text:
        raise NotFinished("Telethon has no session to save.")
    return text


def _refuse_if_saved(store: SessionStore) -> None:
    if not store.exists():
        return
    with suppress(SessionUnreadable):
        if store.load().unfinished:
            raise NotFinished(INTERRUPTED)
    raise NotFinished("There is already a saved sign-in. Run logout first if you want to sign in again.")


def _phone(text: str) -> str:
    number = re.sub(r"[\s().-]", "", text)
    if not re.fullmatch(r"\+[0-9]{7,15}", number):
        raise InvalidValue("The phone number must begin with + and the country code, and contain only digits.")
    return number


def _refuse_while_waiting(database: Database, clock: Clock) -> None:
    until = waiting_until(database, Request.SIGN_IN, clock=clock)
    if until:
        raise NotFinished(
            f"Telegram asked to wait. Try again after {until.astimezone():%Y-%m-%d %H:%M %z}."
            " Telegram was not contacted."
        )


def _remember_wait(database: Database, error: RateLimited, clock: Clock) -> None:
    now = clock()
    save_wait(database, Request.SIGN_IN, now + timedelta(seconds=error.seconds), clock=lambda: now)


def _explained(error: BaseException) -> BaseException:
    """Errors of the gateway usually have only a code."""
    if isinstance(error, GatewayError) and not str(error):
        return NotFinished(EXPLAINED.get(error.reason, f"Telegram reported a problem ({error.reason})."))
    return error
