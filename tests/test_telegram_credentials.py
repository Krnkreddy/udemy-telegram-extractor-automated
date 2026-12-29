"""Credential loading of the root programs. Dummy values only, no network, no session."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import telegram_credentials  # noqa: E402
from telegram_credentials import TelegramConfigurationError, load_telegram_credentials  # noqa: E402

DUMMY_ID = "12345678"
DUMMY_HASH = "0123456789abcdef" * 2
OTHER_ID = "87654321"
OTHER_HASH = "fedcba9876543210" * 2
NAMES = ("TG_API_ID", "TG_API_HASH", "TELEGRAM_API_ID", "TELEGRAM_API_HASH")


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    """Never read the developer's own environment or .env file."""
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    env_file = tmp_path / ".env"
    monkeypatch.setattr(telegram_credentials, "ENV_FILE", env_file)
    return env_file


def _pair(api_id=DUMMY_ID, api_hash=DUMMY_HASH, prefix="TG"):
    return {f"{prefix}_API_ID": api_id, f"{prefix}_API_HASH": api_hash}


def _write(path, values, **options):
    path.write_text("".join(f"{name}={value}\n" for name, value in values.items()), **options)


# ── sources ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("prefix", ["TG", "TELEGRAM"])
def test_environment_variables_are_used(monkeypatch, prefix):
    for name, value in _pair(prefix=prefix).items():
        monkeypatch.setenv(name, value)
    assert load_telegram_credentials() == (int(DUMMY_ID), DUMMY_HASH)


@pytest.mark.parametrize("prefix", ["TG", "TELEGRAM"])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_the_env_file_is_used(isolated, prefix, encoding):
    _write(isolated, _pair(prefix=prefix), encoding=encoding)
    assert load_telegram_credentials() == (int(DUMMY_ID), DUMMY_HASH)


def test_the_env_file_does_not_change_the_environment(isolated):
    import os

    _write(isolated, _pair())
    load_telegram_credentials()
    assert not any(name in os.environ for name in NAMES)


def test_tg_names_come_before_telegram_names():
    values = {**_pair(), **_pair(OTHER_ID, OTHER_HASH, "TELEGRAM")}
    assert load_telegram_credentials(values) == (int(DUMMY_ID), DUMMY_HASH)


def test_the_environment_comes_before_the_env_file(isolated):
    _write(isolated, _pair(OTHER_ID, OTHER_HASH))
    assert load_telegram_credentials(_pair()) == (int(DUMMY_ID), DUMMY_HASH)


def test_sources_are_not_mixed(isolated):
    _write(isolated, _pair())
    with pytest.raises(TelegramConfigurationError, match="^TG_API_HASH not configured"):
        load_telegram_credentials({"TG_API_ID": OTHER_ID})


def test_empty_variables_count_as_unset(isolated):
    """GitHub Actions passes a secret that is not set as an empty text."""
    _write(isolated, _pair())
    assert load_telegram_credentials(_pair("", " ")) == (int(DUMMY_ID), DUMMY_HASH)


def test_the_default_env_file_is_next_to_the_application():
    code = "import telegram_credentials as t; print(t.ENV_FILE)"
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    assert Path(result.stdout.strip()) == ROOT / ".env"


# ── errors ────────────────────────────────────────────────────────────────


def test_missing_configuration_names_both_variables():
    with pytest.raises(TelegramConfigurationError, match="TG_API_ID and TG_API_HASH not configured"):
        load_telegram_credentials({})


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (_pair(api_id="my-secret-id"), "TG_API_ID is invalid"),
        (_pair(api_id="0"), "TG_API_ID is invalid"),
        (_pair(api_id="-" + DUMMY_ID), "TG_API_ID is invalid"),
        (_pair(api_id="١٢٣٤٥"), "TG_API_ID is invalid"),
        (_pair(api_hash=DUMMY_HASH[:-1]), "TG_API_HASH is invalid"),
        (_pair(api_hash=DUMMY_HASH + "0"), "TG_API_HASH is invalid"),
        (_pair(api_hash="z" * 32), "TG_API_HASH is invalid"),
    ],
    ids=["text", "zero", "negative", "other digits", "short", "long", "not hexadecimal"],
)
def test_invalid_values_are_reported_without_the_value(values, expected):
    with pytest.raises(TelegramConfigurationError) as caught:
        load_telegram_credentials(values)
    message = str(caught.value)
    assert message.startswith(expected)
    assert values["TG_API_HASH"] not in message
    assert values["TG_API_ID"] == "0" or values["TG_API_ID"] not in message
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def test_an_unreadable_env_file_is_reported_without_its_content(isolated):
    isolated.write_bytes(b"TG_API_HASH=" + DUMMY_HASH.encode() + b"\xff\xfe")
    with pytest.raises(TelegramConfigurationError) as caught:
        load_telegram_credentials()
    assert DUMMY_HASH not in str(caught.value)
    assert caught.value.__suppress_context__


def test_a_missing_dotenv_package_is_reported(isolated, monkeypatch):
    _write(isolated, _pair())
    monkeypatch.setitem(sys.modules, "dotenv", None)
    with pytest.raises(TelegramConfigurationError, match="python-dotenv is not installed") as caught:
        load_telegram_credentials()
    assert DUMMY_HASH not in str(caught.value)


# ── repository files ──────────────────────────────────────────────────────


def test_the_example_file_has_only_placeholders():
    with pytest.raises(TelegramConfigurationError, match="TG_API_ID is invalid"):
        load_telegram_credentials({}, ROOT / ".env.example")


@pytest.mark.parametrize("name", ["main.py", "enroll_now_extractor.py", "telegram_credentials.py", ".env.example"])
def test_no_credential_is_written_in_the_file(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    # Booleans, so that a failing test does not print the file.
    has_hash = re.search(r"(?<![0-9a-fA-F])[0-9a-fA-F]{32}(?![0-9a-fA-F])", text) is not None
    has_id = re.search(r"(?i)api_?id\b[^\n]*?\d{5,}", text) is not None
    assert not has_hash
    assert not has_id


def test_git_ignores_the_env_file_but_not_the_example():
    def ignored(name):
        return subprocess.run(["git", "check-ignore", "-q", "--no-index", name], cwd=ROOT).returncode == 0

    if not (ROOT / ".git").exists():
        pytest.skip("not a Git working tree")
    assert ignored(".env")
    assert not ignored(".env.example")
