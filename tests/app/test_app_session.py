"""The API ID and hash, and the encrypted file of the sign-in. All values are invented."""

import logging
import os
import subprocess
import sys

import pytest

from fake_protection import FakeProtection
from udemy_app.errors import CredentialsError, ProtectionUnavailable, SessionFileError, SessionUnreadable
from udemy_app.paths import AppPaths
from udemy_app.telegram import credentials as credentials_module, session_store
from udemy_app.telegram.credentials import Credentials, load_credentials
from udemy_app.telegram.session_store import HEADER, LARGEST_FILE, Dpapi, SavedSession, SessionStore

API_ID, API_HASH = "12345678", "0123456789abcdef" * 2
OTHER_ID, OTHER_HASH = "87654321", "fedcba9876543210" * 2
NAMES = ("TG_API_ID", "TG_API_HASH", "TELEGRAM_API_ID", "TELEGRAM_API_HASH")
SAVED = SavedSession("1invented-session-text", {-1001234567890: 987654321987654321, -1001234567891: -5})
SECRETS = ("invented-session-text", "987654321987654321", "1234567890")
on_windows = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI exists only on Windows")
elsewhere = pytest.mark.skipif(sys.platform == "win32", reason="this system has DPAPI")


# Credentials

@pytest.fixture
def env_file(tmp_path, monkeypatch):
    """Never the developer's own environment or .env file."""
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    file = tmp_path / ".env"
    monkeypatch.setattr(credentials_module, "ENV_FILE", file)
    return file


def test_credentials_come_from_the_environment_first(env_file, monkeypatch):
    env_file.write_text(f"TG_API_ID={OTHER_ID}\nTG_API_HASH={OTHER_HASH}\n")
    monkeypatch.setenv("TELEGRAM_API_ID", API_ID)
    monkeypatch.setenv("TELEGRAM_API_HASH", API_HASH)
    assert load_credentials() == Credentials(int(API_ID), API_HASH)
    monkeypatch.setenv("TG_API_ID", f" {OTHER_ID} ")
    assert load_credentials().api_id == int(OTHER_ID)


def test_sources_are_never_mixed(env_file, monkeypatch):
    env_file.write_text(f"TG_API_ID={OTHER_ID}\nTG_API_HASH={OTHER_HASH}\n")
    monkeypatch.setenv("TG_API_ID", API_ID)
    with pytest.raises(CredentialsError, match="TG_API_HASH"):
        load_credentials()


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
@pytest.mark.parametrize("prefix", ["TG", "TELEGRAM"])
def test_env_file(env_file, encoding, prefix):
    pytest.importorskip("dotenv")
    before = dict(os.environ)
    text = f'# a comment\n{prefix}_API_ID={API_ID}\nexport {prefix}_API_HASH="{API_HASH}"  # another\nOTHER=${{HOME}}\n'
    env_file.write_text(text, encoding=encoding)
    assert load_credentials() == Credentials(int(API_ID), API_HASH)
    assert dict(os.environ) == before


def test_env_file_is_expected_in_the_root_of_the_repository():
    from conftest import ROOT
    assert credentials_module.ENV_FILE == ROOT / ".env"


@pytest.mark.parametrize(("values", "named"), [
    ({}, ("TG_API_ID", "TG_API_HASH")), ({"TG_API_ID": API_ID}, ("TG_API_HASH",)),
    ({"TG_API_HASH": API_HASH}, ("TG_API_ID",)), ({"TG_API_ID": "  ", "TG_API_HASH": ""}, ("TG_API_ID",)),
    ({"TG_API_ID": "0", "TG_API_HASH": API_HASH}, ("TG_API_ID",)),
    ({"TG_API_ID": "-77777", "TG_API_HASH": API_HASH}, ("TG_API_ID",)),
    ({"TG_API_ID": "77777secret", "TG_API_HASH": API_HASH}, ("TG_API_ID",)),
    ({"TG_API_ID": "٧٧٧٧٧", "TG_API_HASH": API_HASH}, ("TG_API_ID",)),
    ({"TG_API_ID": "7" * 11, "TG_API_HASH": API_HASH}, ("TG_API_ID",)),
    ({"TG_API_ID": API_ID, "TG_API_HASH": API_HASH[:-1]}, ("TG_API_HASH",)),
    ({"TG_API_ID": API_ID, "TG_API_HASH": "secret" + API_HASH[6:]}, ("TG_API_HASH",)),
])
def test_missing_and_malformed_credentials(env_file, values, named):
    with pytest.raises(CredentialsError) as caught:
        load_credentials(values)
    text = str(caught.value)
    assert all(name in text for name in named)
    assert not any(value.strip() and value.strip() in text for value in values.values() if value != "0")
    assert caught.value.__context__ is None


def test_problems_of_the_env_file_do_not_show_its_content(env_file, caplog, capsys):
    pytest.importorskip("dotenv")
    env_file.write_bytes(b"TG_API_HASH=secret\xff\xfe\n")
    with pytest.raises(CredentialsError) as caught:
        load_credentials()
    assert "secret" not in str(caught.value) and caught.value.__suppress_context__
    with caplog.at_level(logging.DEBUG):
        env_file.write_text("this is = a secret line\nTG_API_ID\n'secret\n")
        with pytest.raises(CredentialsError):
            load_credentials()
    assert "secret" not in caplog.text and capsys.readouterr() == ("", "")


def test_env_file_without_the_library(env_file, monkeypatch):
    env_file.write_text(f"TG_API_ID={API_ID}\nTG_API_HASH={API_HASH}\n")
    monkeypatch.setitem(sys.modules, "dotenv", None)
    with pytest.raises(CredentialsError, match="requirements-app.txt"):
        load_credentials()


def test_secrets_are_not_part_of_any_representation():
    for text in (repr(Credentials(int(API_ID), API_HASH)), repr(SAVED), str(SAVED)):
        assert not any(secret in text for secret in (*SECRETS, API_ID, API_HASH))


# The encrypted file

@pytest.fixture(params=["simulated", pytest.param("dpapi", marks=on_windows)])
def protection(request):
    return FakeProtection() if request.param == "simulated" else Dpapi()


@pytest.fixture
def paths(tmp_path):
    return AppPaths(tmp_path / "data")


@pytest.fixture
def store(paths, protection):
    return SessionStore(paths.telegram_session, protection)


def files(store):
    return sorted(file.name for file in store.path.parent.iterdir())


def test_path_of_the_file(tmp_path):
    assert AppPaths(tmp_path).telegram_session == tmp_path / "telegram" / "session.dpapi"


def test_saved_and_loaded(store):
    assert store.load() is None and not store.exists()
    store.check()
    assert files(store) == []
    store.save(SAVED)
    assert store.exists() and store.load() == SAVED and files(store) == ["session.dpapi"]
    data = store.path.read_bytes()
    assert data.startswith(HEADER) and not any(secret.encode() in data for secret in SECRETS)
    store.save(SavedSession("2another"))
    assert store.load() == SavedSession("2another", {})
    assert store.delete() and not store.exists() and not store.delete()


def test_unfinished_sign_in(store):
    store.save_unfinished(SAVED.session)
    assert store.load() == SavedSession(SAVED.session, unfinished=True)
    assert not any(secret.encode() in store.path.read_bytes() for secret in SECRETS)
    store.save(SAVED)
    assert store.load() == SAVED and not SAVED.unfinished and files(store) == ["session.dpapi"]


def test_another_user_cannot_read_it(store, paths):
    """Simulated on every system. That Windows itself refuses another user needs a second account."""
    other = SessionStore(paths.telegram_session, FakeProtection("second user"))
    store._protection = FakeProtection()
    store.save(SAVED)
    before = store.path.read_bytes()
    with pytest.raises(SessionUnreadable, match="another user"):
        other.load()
    assert store.path.read_bytes() == before and store.load() == SAVED


@pytest.mark.parametrize("damage", [
    lambda data: b"", lambda data: data[:10], lambda data: data[:len(HEADER)], lambda data: data[:-1],
    lambda data: data[:-40], lambda data: data[:80] + bytes([data[80] ^ 1]) + data[81:], lambda data: data[1:],
    lambda data: b"private words " * 50, lambda data: data + b"x" * LARGEST_FILE,
])
def test_damaged_file(store, damage):
    store.save(SAVED)
    damaged = damage(store.path.read_bytes())
    store.path.write_bytes(damaged)
    with pytest.raises(SessionUnreadable) as caught:
        store.load()
    assert "private" not in str(caught.value) and caught.value.__cause__ is None
    assert store.path.read_bytes() == damaged  # never repaired or deleted by itself
    assert store.delete()


@pytest.mark.parametrize("content", [
    b"", b"[]", b"{}", b'{"session": "secret"}', b'{"session": "", "access": {}}', b'{"session": 5, "access": {}}',
    b'{"session": "secret", "access": {"x": 1}}', b'{"session": "secret", "access": {"1": "2"}}',
    b'{"session": "secret", "access": []}', b"\xff", b'{"session": "secret", "access": {}, "unfinished": 1}',
])
def test_right_encryption_with_wrong_content(store, content):
    store.save(SAVED)
    store.path.write_bytes(HEADER + store._protection.encrypt(content))
    with pytest.raises(SessionUnreadable) as caught:
        store.load()
    assert "secret" not in str(caught.value)
    assert caught.value.__context__ is None or caught.value.__suppress_context__


@pytest.mark.parametrize("function", ["fsync", "replace", "fdopen"])
@pytest.mark.parametrize("error", [PermissionError, OSError, KeyboardInterrupt])
def test_interrupted_write_keeps_the_old_file(store, monkeypatch, function, error):
    monkeypatch.setattr(session_store, "PAUSE", 0)
    store.save(SAVED)
    real = getattr(os, function)

    def fail(*arguments, **_options):
        if function == "fdopen":
            os.close(arguments[0])
        raise error("private text")

    monkeypatch.setattr(os, function, fail)
    with pytest.raises(KeyboardInterrupt if error is KeyboardInterrupt else SessionFileError) as caught:
        store.save(SavedSession("2another"))
    assert error is KeyboardInterrupt or "private" not in str(caught.value)
    monkeypatch.setattr(os, function, real)
    assert store.load() == SAVED and files(store) == ["session.dpapi"]


def test_write_that_is_wrong_on_the_disk_is_not_used(store, monkeypatch):
    store.save(SAVED)
    write = store._write

    def damaged(data):
        file = write(data)
        file.write_bytes(data[:-3])
        return file

    monkeypatch.setattr(store, "_write", damaged)
    with pytest.raises(SessionUnreadable):
        store.save(SavedSession("2another"))
    assert store.load() == SAVED and files(store) == ["session.dpapi"]


def test_rests_of_a_crash_are_removed(store):
    store.save(SAVED)
    rest = store.path.with_name("unfinished-abc")
    for action in (lambda: store.save(SAVED), store.delete, store.check):
        rest.write_bytes(b"rest")
        action()
        assert not rest.exists()


def test_crash_during_a_write(paths, run_python, tmp_path):
    """The process dies just before the new file gets its name."""
    store = SessionStore(paths.telegram_session, FakeProtection())
    store.save(SAVED)
    script = tmp_path / "crash.py"
    script.write_text(
        "import os, sys\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[2])\n"
        "from fake_protection import FakeProtection\n"
        "from udemy_app.telegram.session_store import SavedSession, SessionStore\n"
        "os.replace = lambda *_: os._exit(9)\n"
        "SessionStore(Path(sys.argv[1]), FakeProtection()).save(SavedSession('2another'))\n"
    )
    code, _, errors = run_python(script, store.path, os.path.dirname(__file__))
    assert code == 9, errors
    assert len(files(store)) == 2 and store.load() == SAVED
    store.check()
    assert files(store) == ["session.dpapi"] and store.load() == SAVED


def test_short_lock_of_the_file_is_waited_for_on_windows(store, monkeypatch):
    monkeypatch.setattr(session_store, "PAUSE", 0)
    replace, calls = os.replace, []

    def busy(*arguments):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError
        replace(*arguments)

    monkeypatch.setattr(os, "replace", busy)
    if os.name == "nt":
        store.save(SAVED)
        assert store.load() == SAVED and len(calls) == 3
    else:
        with pytest.raises(SessionFileError):
            store.save(SAVED)
        assert len(calls) == 1 and files(store) == []


def test_file_that_cannot_be_deleted(store, monkeypatch):
    from pathlib import Path
    monkeypatch.setattr(session_store, "PAUSE", 0)
    store.save(SAVED)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", lambda *_arguments, **_options: (_ for _ in ()).throw(PermissionError("private")))
        with pytest.raises(SessionFileError) as caught:
            store.delete()
    assert "private" not in str(caught.value) and store.load() == SAVED


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs a system and a user with such permissions")
def test_folder_without_permission(store):
    store.path.parent.parent.mkdir()
    store.path.parent.parent.chmod(0o500)
    with pytest.raises(SessionFileError):
        store.check()


def test_folder_that_cannot_be_created(store):
    store.path.parent.parent.write_text("a file, not a folder")
    with pytest.raises(SessionFileError):
        store.check()


@elsewhere
def test_only_this_user_can_read_the_file(store):
    store.path.parent.mkdir(parents=True, mode=0o755)
    store.save(SAVED)
    assert store.path.stat().st_mode & 0o777 == 0o600 and store.path.parent.stat().st_mode & 0o777 == 0o700


@on_windows
def test_new_folder_is_only_for_this_user(store):
    """Python restricts new folders from 3.12.4 on. Before that, the protection comes from the user's own folder."""
    store.save(SAVED)
    for path in (store.path.parent, store.path):
        listed = subprocess.run(["icacls", str(path)], capture_output=True, text=True, timeout=30).stdout
        assert listed
        if sys.version_info >= (3, 12, 4):
            assert not any(group in listed for group in ("Everyone", "BUILTIN\\Users", "Authenticated Users"))


@pytest.mark.parametrize("kind", ["file", "folder"])
def test_links_are_refused(store, tmp_path, kind):
    store.save(SAVED)
    place = tmp_path / "synchronized"
    link = store.path if kind == "file" else store.path.parent
    link.rename(place)
    try:
        link.symlink_to(place, target_is_directory=kind == "folder")
    except OSError:
        pytest.skip("this user cannot create links")
    for action in (store.load, store.exists, store.delete, store.check, lambda: store.save(SAVED)):
        with pytest.raises(SessionFileError, match="link"):
            action()
    assert place.exists()


@on_windows
def test_junction_is_refused(store, tmp_path):
    """Any user can create one."""
    place = tmp_path / "synchronized"
    place.mkdir()
    store.path.parent.parent.mkdir()
    subprocess.run(["cmd", "/c", "mklink", "/J", str(store.path.parent), str(place)], check=True, capture_output=True)
    with pytest.raises(SessionFileError, match="link"):
        store.save(SAVED)
    assert list(place.iterdir()) == []


# Without DPAPI nothing is saved

@elsewhere
def test_system_without_dpapi_saves_nothing(paths):
    store = SessionStore(paths.telegram_session)
    for action in (store.check, lambda: store.save(SAVED)):
        with pytest.raises(ProtectionUnavailable, match="never saved without encryption"):
            action()
    assert not any(file.is_file() for file in paths.root.rglob("*"))


def test_encryption_that_fails_saves_nothing(paths, monkeypatch):
    store = SessionStore(paths.telegram_session)
    monkeypatch.setattr(Dpapi, "_call", lambda *_arguments: None)
    for action in (store.check, lambda: store.save(SAVED)):
        with pytest.raises(ProtectionUnavailable):
            action()
    assert not any(file.is_file() for file in paths.root.rglob("*"))


def test_encryption_that_does_nothing_right_is_noticed(paths):
    class Broken(FakeProtection):
        def decrypt(self, _data):
            return b"something else"

    with pytest.raises(ProtectionUnavailable):
        SessionStore(paths.telegram_session, Broken()).check()


# The real encryption of Windows, with invented data

@on_windows
def test_dpapi():
    dpapi = Dpapi()
    for data in (b"", b"x", b"invented secret" * 1000):
        encrypted = dpapi.encrypt(data)
        assert dpapi.decrypt(encrypted) == data
        assert b"invented secret" not in encrypted
    assert dpapi.encrypt(b"same") != dpapi.encrypt(b"same")
    for wrong in (b"", b"no encrypted data", encrypted[:-1], encrypted[:100], bytes(len(encrypted))):
        with pytest.raises(SessionUnreadable):
            dpapi.decrypt(wrong)


@on_windows
def test_dpapi_data_of_another_purpose_is_refused(monkeypatch):
    encrypted = Dpapi().encrypt(b"invented")
    monkeypatch.setattr(session_store, "HEADER", b"another purpose")
    with pytest.raises(SessionUnreadable):
        Dpapi().decrypt(encrypted)


@on_windows
def test_dpapi_in_another_process(paths, run_python):
    SessionStore(paths.telegram_session).save(SAVED)
    code, output, errors = run_python(
        "-c", "import sys; from pathlib import Path; from udemy_app.telegram.session_store import SessionStore;"
        "print(len(SessionStore(Path(sys.argv[1])).load().session))", paths.telegram_session,
    )
    assert (code, output.strip()) == (0, str(len(SAVED.session)).encode()), errors
