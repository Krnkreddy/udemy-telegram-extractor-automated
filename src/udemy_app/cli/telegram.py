"""
The commands that talk to Telegram: ``login``, ``logout``, ``channels check``, ``channels find`` and
``channels collect``.

Only the last one reads and saves messages, and none of them shows one. Telethon is loaded only when it is needed.
"""

import argparse
import getpass
import sys
import warnings
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import datetime
from typing import TYPE_CHECKING, Any

from udemy_app.domain.status import SourceStatus
from udemy_app.domain.telegram import Channel, Finding, JoinedChat
from udemy_app.errors import AppError, InvalidValue
from udemy_app.locking import only_one
from udemy_app.paths import AppPaths, create_folder
from udemy_app.services.collection import MAX_FAILURES, ChannelOutcome
from udemy_app.services.collector import ChannelReport
from udemy_app.services.source_collection import (
    SUCCESSFUL, SourceResult, SourcesReport, choose_sources, collect_sources,
)
from udemy_app.services.sources import (
    CheckReport, SaveAccess, Source, add_source, check_sources, find_source, forget_checks, list_sources,
    record_finding, remember_wait, telegram_wait,
)
from udemy_app.storage.database import Database
from udemy_app.telegram.credentials import load_credentials
from udemy_app.telegram.gateway import EXPLAINED, GatewayError, RateLimited
from udemy_app.telegram.session_store import INTERRUPTED, SavedSession, SessionStore

if TYPE_CHECKING:
    from udemy_app.telegram.channel_finder import ChannelFinder

BUSY = "Another command is using Telegram right now. Wait until it is finished."
REASONS = {
    "member": "you are a member",
    "not_a_member": "readable, but you are not a member",
    "private": "Telegram says that it is private: you are not a member, or you were removed",
    "banned": "Telegram says that you are banned, or the channel is",
    "forbidden": "Telegram refuses the access",
    "basic_group": "an old basic group; this application does not support them",
    "unknown_channel": "Telegram does not know this channel for your account",
    "unused_name": "nobody uses this name any more, and it is not in your list of chats",
    "invalid_name": "this is not a valid Telegram name",
    "not_found": "it was not found",
    "not_a_channel": "this name belongs to a person or a bot",
    "other_channel": "this name belongs to another channel now",
    "other_name": "Telegram answered with a channel that does not have this name",
    "duplicate": "it is the same channel as another source",
    "not_linked": "choose its channel with: channels find --source NAME",
    "chat_list_incomplete": "it was not found, but your list of chats is too long to read completely",
    "incomplete_answer": "Telegram's answer was not complete",
    "telegram_error": "Telegram answered with an unknown error",
    "new_sign_in": "after the new sign-in it must be checked again",
    "signed_out": "it was not checked since the sign-out",
}
CHECK = "For details run: channels check"
NOT_COLLECTED = {
    "unchecked": "it was never checked. Run first: channels check",
    "new_sign_in": "it was not checked since the sign-in. Run first: channels check",
    "signed_out": "it was not checked since the sign-out. Run first: channels check",
    "disabled": "it is disabled",
    "run_ended": "the run ended before",
    "stopped": "the run was stopped",
    "limit_reached": "the limit of --max-pages was reached. Run the command again to continue",
    "messages_waiting": "some messages could not be read yet. A run after 10 minutes tries them again",
    "messages_given_up": f"some messages could not be read in {MAX_FAILURES} attempts, so links can be missing",
    "gaps_unknown": "it is not known if messages could not be read",
    "rate_limited": "Telegram asked to wait",
    "different_channel": f"Telegram answered with another channel. {CHECK}",
    "not_found": f"Telegram does not find this channel any more. {CHECK}",
    "wrong_page": "Telegram's answer did not fit the question, so it was not saved",
    "no_progress": "Telegram's answer was empty, although there are newer messages",
    "wrong_start": "Telegram's answers about the first seven days contradict each other",
    "unverified_start": "the message before the first seven days could not be confirmed",
    "result_not_saved": "the database could not save the result",
    "DatabaseBusy": "another program uses the database. Run the command again",
}
PAGES_BETWEEN_LINES = 10  # how often a long collection shows that it is still working


def add_telegram_commands(commands: Any) -> None:
    text = "sign in to Telegram with phone number, code and password"
    commands.add_parser("login", help=text, description=text).set_defaults(command=_login)
    text = "sign out of Telegram and delete the saved sign-in"
    sub = commands.add_parser("logout", help=text, description=text)
    sub.add_argument(
        "--local-only", action="store_true", help="only delete the file here; the session stays active at Telegram",
    )
    sub.set_defaults(command=_logout)
    text = "check the configured channels, or find one in your own list"
    channels = commands.add_parser("channels", help=text, description=text)
    actions = channels.add_subparsers(required=True, metavar="ACTION")
    text = "check at Telegram if each configured source can be read; no message is collected"
    actions.add_parser("check", help=text, description=text).set_defaults(command=_check)
    text = "show the channels and groups that you have joined; nothing of the list is saved"
    sub = actions.add_parser("find", help=text, description=text)
    sub.add_argument("--source", metavar="NAME", help="choose the channel of this source; a new name adds a source")
    sub.set_defaults(command=_find)
    text = "read the new messages of the configured sources and save their links"
    sub = actions.add_parser("collect", help=text, description=text)
    sub.add_argument(
        "--source", metavar="NAME", action="append", default=[],
        help="read only this source; can be repeated. Without it all sources are read",
    )
    sub.add_argument(
        "--max-pages", metavar="N", type=_positive,
        help="stop each source after N pages of up to 100 messages; the next run continues there",
    )
    sub.set_defaults(command=_collect)


def _positive(text: str) -> int:
    if not (text.isascii() and text.isdigit() and 0 < int(text) <= 1_000_000):
        raise argparse.ArgumentTypeError("it must be a whole number from 1 to 1000000")
    return int(text)


def describe(source: Source) -> str:
    """One line for a source and its last result."""
    status = source.status.replace("_", " ")
    reason = f" ({REASONS.get(source.reason, source.reason)})" if source.reason else ""
    line = f"{shown(source.name)}: {status}{reason}"
    if source.channel:
        now_named = f"@{source.channel.username}" if source.channel.username else None
        line += f", channel: {shown(source.channel.title or 'without a title')}"
        if source.username and (now_named or "").lower() != source.name.lower():
            line += f", main name now: {shown(now_named or 'none')}"
    if source.checked_at:
        line += f", checked {datetime.fromisoformat(source.checked_at).astimezone():%Y-%m-%d %H:%M %z}"
    return line


def shown(text: str) -> str:
    """Names come from other people: without control characters they cannot change the terminal."""
    clean = "".join(character if character.isprintable() else "?" for character in text)
    return clean if len(clean) <= 80 else f"{clean[:79]}…"


class Terminal:
    """Questions to the user. The password is never visible, and nothing is read from a file or a pipe."""

    @staticmethod
    def require() -> None:
        if not (sys.stdin and sys.stdin.isatty() and sys.stdout.isatty()):
            raise InvalidValue("This command asks questions. Run it yourself in a terminal window.")

    def tell(self, text: str) -> None:
        print(text)

    def phone(self) -> str:
        return self.ask("Phone number with country code, such as +91...: ")

    def code(self) -> str:
        return self.ask("Code: ")

    def password(self) -> str:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)  # it would mean that the password is visible
            try:
                return getpass.getpass("Two-step password (it stays invisible): ")
            except getpass.GetPassWarning:
                raise InvalidValue("This terminal cannot hide the password, so it was not asked for.") from None
            except EOFError:
                raise InvalidValue("There was no answer.") from None

    def ask(self, question: str) -> str:
        try:
            return input(question).strip()
        except EOFError:
            raise InvalidValue("There was no answer.") from None


def _login(paths: AppPaths, _options: argparse.Namespace) -> int:
    sign_in = _telethon_module("sign_in")
    store = _store(paths)
    with Database.open(paths.database) as database, _only_one(paths):
        store.check()  # the clearest reason first: on a system without DPAPI nothing else matters
        Terminal.require()
        sign_in.login(database, store, load_credentials, Terminal(), connect=_connect())
    print("You are signed in. The sign-in is saved on this computer, encrypted for your Windows user.")
    print("The sources are unchecked now. Next: channels check")
    return 0


def _logout(paths: AppPaths, options: argparse.Namespace) -> int:
    if options.local_only:
        return _forget(paths)
    sign_in = _telethon_module("sign_in")
    with Database.open(paths.database) as database, _only_one(paths):
        if not sign_in.logout(database, _store(paths), load_credentials, connect=_connect()):
            print("There is no saved sign-in on this computer.")
            return 0
    print("You are signed out of Telegram, and the saved sign-in is deleted.")
    return 0


def _forget(paths: AppPaths) -> int:
    """Works without Telegram, without Telethon and without a usable database."""
    store = _store(paths)
    if not store.exists():
        print("There is no saved sign-in on this computer.")
        return 0
    Terminal.require()
    print("This deletes only the file on this computer. The session stays active at Telegram until you end it")
    print("in Telegram under Settings > Devices.")
    if Terminal().ask("Type DELETE to continue: ") != "DELETE":
        print("Nothing was deleted.")
        return 1
    with _only_one(paths):
        store.delete()
        with suppress(AppError), Database.open(paths.database) as database:  # the next login does this again
            forget_checks(database, "signed_out")
    print('The file is deleted. Now end the session "UdemyTelegram" in Telegram under Settings > Devices.')
    return 0


def _check(paths: AppPaths, _options: argparse.Namespace) -> int:
    with _signed_in(paths) as (database, finder, save_access):
        report = check_sources(database, finder, save_access)
    _print_report(report)
    return 0 if report.complete else 1


def _find(paths: AppPaths, options: argparse.Namespace) -> int:
    if options.source is not None:
        Terminal.require()
    with _signed_in(paths) as (database, finder, save_access):
        wait = telegram_wait(database)
        if wait:
            raise InvalidValue(_ended("rate_limited", wait))
        chats, complete = _asked(database, finder.joined)
        for number, chat in enumerate(chats, 1):
            name = f", @{chat.username}" if chat.username else ""
            support = "" if chat.entity else ", not supported"
            print(f"{number:>4}. {shown(chat.title)} ({chat.kind}{name}{support})")
        if not complete:
            print("Your list of chats is too long. Only the first part of it was read.")
        if options.source is None:
            print("Nothing was saved. To use one of them: channels find --source NAME")
            return 0
        if not chats:
            raise InvalidValue("There is nothing to choose from.")
        finder.rest()
        return _link(database, finder, save_access, options.source, _chosen(chats))


def _collect(paths: AppPaths, options: argparse.Namespace) -> int:
    telethon_client = _telethon_module("client")
    with _session(paths) as (database, _store_, saved, client):
        sources = choose_sources(database, options.source)
        with telethon_client.TelethonGateway(client, access=saved.access) as gateway:
            report = collect_sources(
                database, gateway, sources, page_limit=options.max_pages, progress=_progress(sources),
            )
    _print_collected(report)
    return 0 if report.successful else 1


def _progress(sources: list[Source]) -> Callable[[Channel, int], None]:
    names = {source.channel.telegram_id: shown(source.name) for source in sources if source.channel}
    calls: dict[int, int] = {}

    def tell(channel: Channel, messages: int) -> None:
        number = channel.telegram_id
        calls[number] = calls.get(number, -1) + 1
        if calls[number] == 0:
            print(f"Reading {names[number]} ...", flush=True)
        elif calls[number] % PAGES_BETWEEN_LINES == 0:
            print(f"Reading {names[number]} ... new messages so far: {messages}", flush=True)

    return tell


def _print_collected(report: SourcesReport) -> None:
    print("Results:")
    for result in report.results:
        print(_collected(result))
    good = sum(result.outcome in SUCCESSFUL for result in report.results)
    total = len(report.results)
    known = [result.gaps.total for result in report.results if result.gaps]
    gaps = f"{'' if len(known) == total else 'at least '}{sum(known)}"
    print(f"Complete: {good} of {total}. Not complete: {total - good}. Unresolved messages: {gaps}.")
    if report.successful:
        return
    print("The collection is NOT complete. Everything that was counted above is saved.", file=sys.stderr)
    if report.wait_until:
        print(_ended(report.reason, report.wait_until), file=sys.stderr)
    elif report.reason not in {None, "incomplete", "all_channels_failed", *(r.reason for r in report.results)}:
        print(f"Problem of the whole run: {_why(report.reason)}.", file=sys.stderr)


def _why(reason: str) -> str:
    text = NOT_COLLECTED.get(reason) or EXPLAINED.get(reason) or REASONS.get(reason)
    if text is None:
        text = f"{'the database reported a problem' if reason.startswith('Database') else 'unexpected error'}: {reason}"
    return text.rstrip(".")


def _collected(result: SourceResult) -> str:
    """The outcome of one source, its progress if Telegram was asked, and its messages that could not be read."""
    line = f"{shown(result.source.name)}: {result.outcome.replace('_', ' ')}"
    if result.reason:
        line += f" ({_why(result.reason)})"
    if result.report:
        line += _numbers(result.report)
    gaps = result.gaps
    if gaps is None:
        return f"{line}\n    unresolved messages: unknown"
    if result.report or gaps.total:
        line += f"\n    unresolved messages: {gaps.total}"
    if gaps.total:
        more = ", ..." if gaps.total > len(gaps.numbers) else ""
        line += (
            f" (will be tried again: {gaps.waiting}, given up after {MAX_FAILURES} attempts: {gaps.given_up}),"
            f" their numbers: {', '.join(map(str, gaps.numbers))}{more}"
        )
    return line


def _numbers(report: ChannelReport) -> str:
    counts = report.counts
    to_the_end = report.outcome is ChannelOutcome.CAUGHT_UP
    position = "unchanged" if report.after == report.before else "moved"
    if report.before is None and report.after is not None:
        position = "set for the first time"
    return (
        f"\n    new messages: {counts.read}, new links: {counts.new_links},"
        f" known links: {counts.new_discoveries - counts.new_links}, other links: {counts.ignored},"
        f" updated messages: {counts.updated}, repeated messages: {counts.repeated}"
        f"\n    read to the newest message:"
        f" {'yes' if to_the_end else 'NO'}, saved position: {position}"
    )


def _link(
    database: Database, finder: "ChannelFinder", save_access: SaveAccess, name: str, chat: JoinedChat
) -> int:
    source = find_source(database, name)
    terminal = Terminal()
    if source is None and not chat.entity:
        raise InvalidValue("Old basic groups are not supported. Nothing was saved.")
    if source is None and name.strip().startswith("@"):
        raise InvalidValue("There is no source with this name. A name for a new source cannot begin with @.")
    if not chat.entity:
        if source.channel is None:
            finding = Finding(SourceStatus.INACCESSIBLE, "basic_group")
            print(describe(record_finding(database, source.name, finding, save_access)))
        raise InvalidValue("Old basic groups are not supported. The source has no new channel.")
    finding = _asked(database, lambda: finder.probe(chat.entity))
    number = finding.channel.telegram_id
    for other in list_sources(database):
        if other.channel and other.channel.telegram_id == number and (source is None or other.name != source.name):
            raise InvalidValue(f"This is already the channel of {shown(other.name)}. Nothing was saved.")
    replace = bool(source and source.channel and source.channel.telegram_id != number)
    if replace:
        print(f"{shown(source.name)} already has the channel {shown(source.channel.title or 'without a title')}.")
        if terminal.ask("Type REPLACE to use the new one instead: ") != "REPLACE":
            print("Nothing was saved.")
            return 1
    if source is None:
        if terminal.ask(f"This adds the new source {shown(name)}. Type ADD to continue: ") != "ADD":
            print("Nothing was saved.")
            return 1
        source = add_source(database, name)
    source = record_finding(database, source.name, finding, save_access, replace=replace)
    print(describe(source))
    return 0 if source.status is SourceStatus.ACCESSIBLE else 1


def _chosen(chats: list[JoinedChat]) -> JoinedChat:
    answer = Terminal().ask("Number of the channel (empty to cancel): ")
    if not (answer.isascii() and answer.isdigit() and 1 <= int(answer) <= len(chats)):
        raise InvalidValue("No channel was chosen. Nothing was saved.")
    return chats[int(answer) - 1]


def _print_report(report: CheckReport) -> None:
    for source in report.checked:
        print(describe(source))
    for source in report.not_checked:
        last = f"; last result: {describe(source)}" if source.status is not SourceStatus.UNCHECKED else ""
        print(f"{shown(source.name)}: NOT CHECKED in this run{last}")
    good = sum(source.status is SourceStatus.ACCESSIBLE for source in report.checked)
    total = len(report.checked) + len(report.not_checked)
    print(f"Accessible: {good} of {total}. With a problem: {len(report.checked) - good}."
          f" Not checked: {len(report.not_checked)}. No messages were collected.")
    if report.reason:
        print(f"The check ended early. {_ended(report.reason, report.wait_until)}", file=sys.stderr)


def _ended(reason: str, wait_until: datetime | None) -> str:
    if wait_until:
        return f"Telegram asked to wait until {wait_until.astimezone():%Y-%m-%d %H:%M %z}. Run the command again then."
    return EXPLAINED.get(reason, f"Reason: {reason}")


@contextmanager
def _session(paths: AppPaths) -> Iterator[tuple[Database, SessionStore, SavedSession, Any]]:
    """The database, the saved sign-in and a client for it, while this process holds the lock."""
    sign_in = _telethon_module("sign_in")
    store = _store(paths)
    with Database.open(paths.database) as database, _only_one(paths):
        saved = store.load()
        if saved is None:
            raise InvalidValue("You are not signed in. Run login first.")
        if saved.unfinished:
            raise InvalidValue(INTERRUPTED)
        credentials = load_credentials()
        yield database, store, saved, _connect()(
            sign_in.open_session(saved), credentials.api_id, credentials.api_hash
        )


@contextmanager
def _signed_in(paths: AppPaths) -> Iterator[tuple[Database, "ChannelFinder", SaveAccess]]:
    """The database, Telegram and a function that saves an access value, while this process holds the lock."""
    channel_finder = _telethon_module("channel_finder")
    with _session(paths) as (database, store, saved, client):
        access = dict(saved.access)

        def save_access(number: int, value: int) -> None:
            if access.get(number) != value:
                # Only channels of a source, so a replaced one disappears with the next change.
                keep = {s.channel.telegram_id for s in list_sources(database) if s.channel}
                changed = {n: v for n, v in access.items() if n in keep} | {number: value}
                store.save(SavedSession(saved.session, changed))
                access.clear()
                access.update(changed)

        with channel_finder.ChannelFinder(client, access=access) as finder:
            yield database, finder, save_access


def _asked(database: Database, ask: Callable[[], Any]) -> Any:
    """The answer of a single request, or an error with a text for the user. A wait is remembered."""
    try:
        return ask()
    except RateLimited as error:
        raise InvalidValue(_ended(error.reason, remember_wait(database, error.seconds))) from None
    except GatewayError as error:
        raise InvalidValue(_ended(error.reason, None)) from None


def _only_one(paths: AppPaths) -> Any:
    """The same lock as the collection of links: a session must not be used twice at the same time."""
    create_folder(paths.root)
    return only_one(paths.database.with_name("collector.lock"), BUSY)


def _store(paths: AppPaths) -> SessionStore:
    return SessionStore(paths.telegram_session)


def _connect() -> Callable[..., Any]:
    return _telethon_module("client").create_client


def _telethon_module(name: str) -> Any:
    from importlib import import_module

    try:
        return import_module(f"udemy_app.telegram.{name}")
    except ModuleNotFoundError as error:
        if error.name != "telethon":
            raise
        raise AppError("Telethon is not installed. Run: pip install -r requirements-app.txt") from None
