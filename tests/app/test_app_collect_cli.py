"""The command ``channels collect`` with a real Telethon client and a simulated server. All values are invented."""

import io
import sys
from functools import partial

import pytest

from test_app_telegram_cli import API_HASH, API_ID, CODE, NUMBERS, PHONE, app, names, signed_in, telegram  # noqa: F401
from network_guard import os_isolation
from udemy_app import cli
from udemy_app.cli import telegram as commands
from udemy_app.domain.status import SourceStatus
from udemy_app.domain.telegram import Channel, Finding
from udemy_app.errors import DatabaseError
from udemy_app.locking import only_one
from udemy_app.services import collector
from udemy_app.services.sources import DEFAULT_SOURCES, add_source, record_finding
from udemy_app.telegram.session_store import SavedSession

pytest.importorskip("telethon")
from telethon import errors  # noqa: E402
from telethon.tl import types  # noqa: E402

from fake_telethon import post  # noqa: E402

COLLECT = ("channels", "collect")
READING = {"GetChannels", "GetHistory", "GetMessages", "ResolveUsername"}
SUMMARY = "Complete: {} of {}. Not complete: {}. Unresolved messages: 0."


@pytest.fixture
def ready(signed_in, telegram, monkeypatch):  # noqa: F811
    """Signed in, and all six sources were checked. Each has three messages."""
    monkeypatch.setattr(
        commands, "collect_sources", partial(commands.collect_sources, sleep=lambda _seconds: None),
    )
    for name, number in NUMBERS.items():
        fill(telegram, name, 3)
    assert signed_in.run("channels", "check")[0] == 0
    telegram.requests.clear()
    signed_in.output = ""
    return signed_in


def fill(server, name, count):
    at = server.now.replace(microsecond=0)
    server.history[NUMBERS[name]].clear()
    for n in range(1, count + 1):
        text = f"private words https://coursefolder.net/{name[1:]}/{n}"
        server.post(Channel(NUMBERS[name]), post(n, text, at=at))


def fail(server, name, error, kind="GetHistoryRequest"):
    def before(request):
        number = getattr(getattr(request, "peer", None), "channel_id", 0)
        if type(request).__name__ == kind and number == int(str(NUMBERS[name])[4:]):
            raise error(request)

    server.before = before


def outcomes(output):
    """The first line of each source in the results."""
    lines = output[output.index("Results:"):].splitlines()[1:]
    return dict(line.split(": ", 1) for line in lines if not line.startswith((" ", "Complete")))


def rows(app, sql):  # noqa: F811
    with app.database() as database:
        return [tuple(row) for row in database.query(sql)]


def test_all_six_sources(ready, telegram):  # noqa: F811
    code, output, errors_ = ready.run(*COLLECT)
    assert (code, errors_) == (0, "")
    assert outcomes(output) == dict.fromkeys(DEFAULT_SOURCES, "completed")
    assert [line for line in output.splitlines() if line.startswith("Reading")] == [
        f"Reading {name} ..." for name in DEFAULT_SOURCES]
    assert output.count("    new messages: 3, new links: 3, known links: 0, other links: 0, updated messages: 0,") == 6
    assert output.count("\n    unresolved messages: 0\n") == 6
    assert output.count("read to the newest message: yes, saved position: set for the first time") == 6
    assert output.splitlines()[-1] == SUMMARY.format(6, 6, 0)
    assert rows(ready, "SELECT count(*) FROM links") == [(18,)] and rows(ready, "SELECT outcome FROM runs") == [
        ("completed",)]
    code, output, _ = ready.run(*COLLECT)
    assert code == 0 and outcomes(output) == dict.fromkeys(DEFAULT_SOURCES, "no new messages")
    assert output.count("repeated messages: 3") == output.count("saved position: unchanged") == 6
    assert rows(ready, "SELECT count(*) FROM links") == [(18,)]


def test_only_reading_requests_are_sent(ready, telegram):  # noqa: F811
    """Above all nothing that joins a channel, sends a message or reads the list of chats."""
    ready.run(*COLLECT)
    assert set(names(telegram)) <= READING and len(names(telegram)) < 30


def test_nothing_private_is_shown(ready, telegram):  # noqa: F811
    fail(telegram, "@Udemy4U", errors.ChannelPrivateError)
    ready.run(*COLLECT)
    ready.run(*COLLECT, "--source", "no such name")
    session = ready.store.load().session
    for secret in (PHONE, PHONE[1:], CODE, API_HASH, str(API_ID), session, "private words", "coursefolder.net", "http",
                   *(str(number) for number in NUMBERS.values()), *(str(n)[4:] for n in NUMBERS.values())):
        assert secret not in ready.output


@pytest.mark.parametrize(("arguments", "expected"), [
    (["--source", "@Udemy4"], ["@Udemy4"]), (["--source", "udemy4"], ["@Udemy4"]),
    (["--source", "udemyzap", "--source", "@coursefolder", "--source", "@udemyzap"], ["@coursefolder", "@udemyzap"]),
])
def test_chosen_sources(ready, telegram, arguments, expected):  # noqa: F811
    code, output, _ = ready.run(*COLLECT, *arguments)
    assert code == 0 and list(outcomes(output)) == expected
    asked = {request.peer.channel_id for request in telegram.asked("GetHistory")}
    assert asked == {int(str(NUMBERS[name])[4:]) for name in expected}


def test_unknown_source(ready, telegram):  # noqa: F811
    code, output, errors_ = ready.run(*COLLECT, "--source", "@Udemy4", "--source", "@unknown")
    assert (code, output) == (1, "") and "no source with one of these names" in errors_
    assert telegram.requests == []


@pytest.mark.parametrize("arguments", [
    ["--source"], ["--max-pages"], ["--max-pages", "0"], ["--max-pages", "-1"], ["--max-pages", "x"],
    ["--max-pages", "1.5"], ["--max-pages", "٣"], ["--max-pages", "9" * 5000], ["@Udemy4"], ["--join"],
])
def test_wrong_usage(ready, telegram, arguments):  # noqa: F811
    with pytest.raises(SystemExit) as caught:
        ready.run(*COLLECT, *arguments)
    assert caught.value.code == 2 and telegram.requests == []


def test_page_limit(ready, telegram):  # noqa: F811
    fill(telegram, "@Udemy4", 320)
    command = (*COLLECT, "--source", "@Udemy4", "--max-pages", "1")
    code, output, errors_ = ready.run(*command)
    assert code == 1 and "partially completed (the limit of --max-pages was reached" in output
    assert "new messages: 100" in output and "newest message: NO" in output and "NOT complete" in errors_
    assert ready.run(*command)[0] == 1
    code, output, _ = ready.run(*command)
    assert code == 0 and "new messages: 120" in output
    assert rows(ready, "SELECT count(*), count(DISTINCT telegram_message_id) FROM messages") == [(320, 320)]


def test_long_collection_shows_that_it_works(ready, telegram, monkeypatch):  # noqa: F811
    monkeypatch.setattr(collector, "PAGE_SIZE", 3)
    fill(telegram, "@Udemy4", 70)
    output = ready.run(*COLLECT, "--source", "@Udemy4")[1]
    assert [line for line in output.splitlines() if line.startswith("Reading")] == [
        "Reading @Udemy4 ...", "Reading @Udemy4 ... new messages so far: 30",
        "Reading @Udemy4 ... new messages so far: 60",
    ]


@pytest.mark.parametrize(("error", "text"), [
    (errors.ChannelPrivateError, "membership required (Telegram says that it is private"),
    (errors.ChannelBannedError, "inaccessible (Telegram says that you are banned"),
    (errors.ServerError, "failed (There is no connection to Telegram"),
])
def test_one_source_fails(ready, telegram, error, text):  # noqa: F811
    arguments = (None, "invented") if error is errors.ServerError else (None,)
    fail(telegram, "@Udemy4U", lambda _request: error(*arguments))
    code, output, errors_ = ready.run(*COLLECT)
    found = outcomes(output)
    assert code == 1 and found.pop("@Udemy4U").startswith(text)
    assert found == dict.fromkeys(found, "completed") and len(found) == 5
    assert SUMMARY.format(5, 6, 1) in output and errors_ == (
        "The collection is NOT complete. Everything that was counted above is saved.\n")
    assert rows(ready, "SELECT outcome FROM runs") == [("failed",)]


def test_sources_with_a_problem_are_not_asked(ready, telegram):  # noqa: F811
    with ready.database() as database:
        record_finding(database, "@coursefolder", Finding(SourceStatus.MEMBERSHIP_REQUIRED, "private"), None)
    code, output, _ = ready.run(*COLLECT)
    assert code == 1 and outcomes(output)["@coursefolder"].startswith("membership required (Telegram says")
    assert int(str(NUMBERS["@coursefolder"])[4:]) not in {r.peer.channel_id for r in telegram.asked("GetHistory")}


def test_before_the_first_check(signed_in, telegram):  # noqa: F811
    code, output, errors_ = signed_in.run(*COLLECT)
    assert code == 1 and output.count("not attempted (it was not checked since the sign-in. Run first:") == 6
    assert "NOT complete" in errors_ and telegram.requests == []


def test_rate_limit_is_respected_and_remembered(ready, telegram):  # noqa: F811
    fail(telegram, "@coursefolder", lambda request: errors.FloodWaitError(request, capture=600))
    code, output, errors_ = ready.run(*COLLECT)
    assert code == 1 and "asked to wait until" in errors_ and SUMMARY.format(1, 6, 5) in output
    assert output.count("not attempted (the run ended before)") == 4
    telegram.before = None
    telegram.requests.clear()
    code, output, errors_ = ready.run(*COLLECT)
    assert code == 1 and "asked to wait until" in errors_ and telegram.requests == []


def test_ended_session(ready, telegram):  # noqa: F811
    telegram.signed_in = False
    code, output, errors_ = ready.run(*COLLECT)
    assert code == 1 and "failed (Telegram does not accept this session any more" in output
    assert SUMMARY.format(0, 6, 6) in output and ready.store.exists()


def test_ctrl_c(ready, telegram):  # noqa: F811
    def stop(_request):
        raise KeyboardInterrupt

    fail(telegram, "@Udemy4U", stop)
    code, output, errors_ = ready.run(*COLLECT)
    assert code == 1 and "@Udemy4U: failed (the run was stopped)" in output and "Traceback" not in errors_
    telegram.before = None
    assert ready.run(*COLLECT)[0] == 0


def test_failing_database(ready, telegram, monkeypatch):  # noqa: F811
    def full(*_arguments, **_options):
        raise DatabaseError("full")

    monkeypatch.setattr(collector, "finish_run", full)
    code, output, errors_ = ready.run(*COLLECT)
    assert code == 1 and "Problem of the whole run: the database reported a problem: DatabaseError." in errors_


@pytest.mark.parametrize("state", ["signed out", "interrupted", "locked"])
def test_not_ready(ready, telegram, state):  # noqa: F811
    if state == "signed out":
        ready.store.delete()
        code, _, errors_ = ready.run(*COLLECT)
        assert "Run login first" in errors_
    elif state == "interrupted":
        ready.store.save_unfinished(ready.store.load().session)
        code, _, errors_ = ready.run(*COLLECT)
        assert "interrupted" in errors_
    else:
        with only_one(ready.paths.root / "collector.lock"):
            code, _, errors_ = ready.run(*COLLECT)
        assert "Another command" in errors_
    assert code == 1 and telegram.requests == []


def test_lock_is_held_during_the_collection(ready, telegram):  # noqa: F811
    """A session must not be used twice, and nobody may sign out while messages are read."""
    codes = []

    def before(_request):
        telegram.before = None
        for command in (COLLECT, ("channels", "check"), ("logout",)):
            codes.append(cli.main(["--data-dir", str(ready.paths.root), *command]))

    telegram.before = before
    assert ready.run(*COLLECT)[0] == 0 and codes == [1, 1, 1] and telegram.signed_in


def test_redirected_output_on_windows(ready, telegram, monkeypatch):  # noqa: F811
    """Names of sources can hold characters that cp1252 does not have, and control characters."""
    name = "कोर्स 📚"
    channel = Channel(-1001888888888, None, "Private title")
    telegram.add(channel, post(1, at=telegram.now))
    with ready.database() as database:
        add_source(database, name)
        record_finding(database, name, Finding(SourceStatus.ACCESSIBLE, "member", channel), lambda *_access: None)
    ready.store.save(SavedSession(ready.store.load().session, {**ready.store.load().access, channel.telegram_id: 77}))
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252", newline="\n"))
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    code = cli.main(["--data-dir", str(ready.paths.root), *COLLECT])
    sys.stdout.flush()
    output = raw.getvalue().decode("cp1252")
    assert code == 0 and "\\U0001f4da: completed" in output and SUMMARY.format(7, 7, 0) in output
    assert "Private title" not in output


def test_real_command_without_a_sign_in(run_python, tmp_path):
    data = ("-m", "udemy_app", "--data-dir", tmp_path / "data")
    code, output, errors_ = run_python(*data, *COLLECT, stdin=-3)
    assert (code, output) == (1, b"") and b"init" in errors_
    assert run_python(*data, "init")[0] == 0
    code, output, errors_ = run_python(*data, *COLLECT, stdin=-3)
    assert (code, output) == (1, b"") and b"Run login first" in errors_


def test_without_telethon(run_python, tmp_path):
    start = "import sys; sys.modules['telethon'] = None; from udemy_app.cli import main; sys.exit(main(sys.argv[1:]))"
    code, _, errors_ = run_python("-c", start, "--data-dir", tmp_path / "data", *COLLECT)
    assert code == 1 and b"Telethon is not installed" in errors_


def test_unresolved_message(ready, telegram):  # noqa: F811
    """It stays visible with the exit code 1 in every run until it is read."""
    unreadable = post(2, "", rich_message=types.RichMessage([], [], []), at=telegram.now)
    telegram.post(Channel(NUMBERS["@Udemy4"]), unreadable)
    command = (*COLLECT, "--source", "@Udemy4")
    for attempt in range(1, 8):
        code, output, errors_ = ready.run(*command)
        waiting, given_up = (1, 0) if attempt < 5 else (0, 1)
        assert code == 1 and "@Udemy4: completed with known gaps (some messages could not be read" in output
        assert (f"unresolved messages: 1 (will be tried again: {waiting}, given up after 5 attempts: {given_up}),"
                " their numbers: 2\n") in output
        assert output.endswith("Complete: 0 of 1. Not complete: 1. Unresolved messages: 1.\n")
        assert "read to the newest message: yes" in output and "NOT complete" in errors_
        with ready.database() as database, database.transaction() as connection:  # as if ten minutes passed
            connection.execute("UPDATE message_issues SET next_attempt_at = recorded_at"
                               " WHERE next_attempt_at IS NOT NULL")
    assert rows(ready, "SELECT failure_count, next_attempt_at FROM message_issues") == [(5, None)]
    enable = "UPDATE channels SET enabled = ? WHERE telegram_id = ?"
    with ready.database() as database, database.transaction() as connection:
        connection.execute(enable, (0, NUMBERS["@Udemy4"]))
    code, output, _ = ready.run(*command)  # not read now, but the gap is still there
    assert code == 1 and "@Udemy4: skipped" in output and output.endswith("Unresolved messages: 1.\n")
    with ready.database() as database, database.transaction() as connection:
        connection.execute(enable, (1, NUMBERS["@Udemy4"]))
    fill(telegram, "@Udemy4", 3)
    code, output, errors_ = ready.run(*command)
    assert (code, errors_) == (0, "") and "@Udemy4: completed\n" in output and "unresolved messages: 0" in output
    assert rows(ready, "SELECT telegram_message_id FROM messages ORDER BY 1") == [(1,), (2,), (3,)]


def test_unknown_number_of_gaps_is_not_shown_as_zero(ready, telegram, monkeypatch):  # noqa: F811
    def full(*_arguments):
        raise DatabaseError("invented")

    monkeypatch.setattr(collector, "find_gaps", full)
    code, output, _ = ready.run(*COLLECT, "--source", "@Udemy4")
    assert code == 1 and "@Udemy4: partially completed" in output and "unresolved messages: unknown" in output
    assert output.endswith("Complete: 0 of 1. Not complete: 1. Unresolved messages: at least 0.\n")


def test_telethon_is_stopped_when_it_connects(ready, telegram, monkeypatch, network_guard):  # noqa: F811
    """
    Without the simulated server the command tries to connect to Telegram. All layers of the guard stay on.

    It is not run unless the system keeps this process off the network, whatever happens in here.
    """
    if not os_isolation():
        pytest.skip("not run: the system does not keep this process off the network")
    from udemy_app.telegram.client import create_client

    monkeypatch.setattr(commands, "_connect", lambda: create_client)
    code, output, _ = ready.run(*COLLECT, "--source", "@Udemy4")
    assert code == 1 and "@Udemy4: failed" in output
    assert set(network_guard.blocked) == {"no_network"} and telegram.requests == []
    network_guard.blocked.clear()
