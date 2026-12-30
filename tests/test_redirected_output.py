"""
``main.py`` with its output redirected, for example ``python main.py > log.txt``.

On Windows, Python before 3.15 usually writes redirected output as cp1252, which
has no emoji. Each redirected run is a separate Python process whose output goes
to a file. Telethon, Playwright and Requests are replaced and all values are dummies.
"""

import json
import os
import runpy
import subprocess
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_main_entry_point import (  # noqa: E402, F401
    COURSE, DUMMY_HASH, DUMMY_ID, DUMMY_SESSION, DUMMY_TOKEN, ROOT, UDEMY, VARIABLES,
    _message, _run, _sent, _World, world,
)

HINDI = "हिन्दी"
BOX = "╔═╗"
FIX = 'sys.stdout.reconfigure(errors="backslashreplace")'


def _escaped(text):
    return text.encode("cp1252", "backslashreplace")


def _fill(world, scenario):
    if scenario == "no new links":
        return
    world.messages = [_message(2, f"{COURSE}{HINDI} {COURSE}é {COURSE}broken")]
    world.pages = {
        f"{COURSE}{HINDI}": [] if scenario == "no Udemy links" else [f"{UDEMY}{HINDI}-{BOX}"],
        f"{COURSE}é": [],
        f"{COURSE}broken": RuntimeError(f"{BOX} {HINDI} → failed"),
    }


def _child(program, scenario):
    """Runs in the separate process: the program with replaced services."""
    world = _World()
    _fill(world, scenario)
    sys.modules.update(world.modules())
    try:
        runpy.run_path(program, run_name="__main__")
    finally:
        Path("sent.json").write_text(json.dumps(_sent(world)), encoding="utf-8")


def _redirected(folder, scenario="links", encoding="cp1252", program=ROOT / "main.py", **changes):
    """Exit code, output, error output (both as bytes) and bot messages of one redirected run."""
    folder.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k not in (*VARIABLES, "PYTHONUTF8", "PYTHONIOENCODING")}
    env.update(
        TG_API_ID=DUMMY_ID, TG_API_HASH=DUMMY_HASH, TELETHON_STRING_SESSION=DUMMY_SESSION,
        TELEGRAM_TOKEN=DUMMY_TOKEN, TELEGRAM_CHAT_ID="42", PYTHONHASHSEED="0", PYTHONDONTWRITEBYTECODE="1",
    )
    env.update(changes)
    if encoding:
        env["PYTHONIOENCODING"] = encoding
    with (folder / "out").open("wb") as out, (folder / "err").open("wb") as err:
        code = subprocess.run(
            [sys.executable, __file__, str(program), scenario], cwd=folder, env=env, stdout=out, stderr=err, timeout=60
        ).returncode
    lines = [(folder / name).read_bytes().replace(b"\r\n", b"\n") for name in ("out", "err")]
    sent = folder / "sent.json"
    return code, *lines, json.loads(sent.read_text(encoding="utf-8")) if sent.exists() else None


@pytest.fixture
def unfixed(tmp_path):
    """A copy of the program without the correction."""
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    assert source.count(FIX) == 1
    folder = tmp_path / "unfixed"
    folder.mkdir()
    (folder / "main.py").write_text(source.replace(FIX, "pass"), encoding="utf-8")
    return folder / "main.py"


# ── output that cannot store every character ──────────────────────────────


def test_the_failure_exists_without_the_correction_only(tmp_path, unfixed):
    code, output, errors, sent = _redirected(tmp_path / "before", program=unfixed)
    assert code == 1 and b"UnicodeEncodeError" in errors
    assert output == b"" and sent == []  # it stops at the first message

    code, output, errors, sent = _redirected(tmp_path / "after")
    assert (code, errors) == (0, b"")
    assert output.endswith(b"Task completed successfully!\n") and len(sent) == 1


def test_emoji_are_escaped(tmp_path):
    code, output, errors, _sent_texts = _redirected(tmp_path)
    assert (code, errors) == (0, b"")
    assert output.startswith(rb"\U0001f4e9 Fetching messages from Telegram...")
    for line in ("✅ Found 3 new CourseFolder links.\n", "✅ Task completed successfully!\n"):
        assert _escaped(line) in output


def test_other_scripts_in_links_and_errors_are_escaped(tmp_path):
    code, output, _errors, _sent_texts = _redirected(tmp_path)
    assert code == 0
    for line in (
        f"🌐 Visiting: {COURSE}{HINDI}\n",
        f"🎓 Found: {UDEMY}{HINDI}-{BOX}\n",
        f"⚠️ Error: {BOX} {HINDI} → failed\n",
    ):
        assert _escaped(line) in output
    assert f"Visiting: {COURSE}é\n".encode("cp1252") in output  # cp1252 has this letter: unchanged


@pytest.mark.parametrize(
    ("scenario", "changes", "line"),
    [
        ("no new links", {}, "🚫 No new CourseFolder links found.\n"),
        ("no Udemy links", {}, "⚠️ No Udemy links found.\n"),
        ("links", {"TELEGRAM_TOKEN": ""}, "⚠️ Missing bot credentials, skipping notification.\n"),
    ],
    ids=["no new links", "no Udemy links", "no bot"],
)
def test_the_other_messages_are_escaped(tmp_path, scenario, changes, line):
    code, output, errors, _sent_texts = _redirected(tmp_path, scenario, **changes)
    assert (code, errors) == (0, b"")
    assert _escaped(line) in output


def test_the_default_encoding_of_this_computer_works(tmp_path):
    """No encoding is forced here. On Windows, Python before 3.15 usually picks cp1252."""
    code, output, errors, _sent_texts = _redirected(tmp_path, encoding=None)
    assert (code, errors) == (0, b"")
    assert output.endswith(b"Task completed successfully!\n")


# ── what must not change ──────────────────────────────────────────────────


def test_utf8_output_is_the_same_as_before(tmp_path, unfixed):
    before = _redirected(tmp_path / "before", encoding="utf-8", program=unfixed)
    after = _redirected(tmp_path / "after", encoding="utf-8")
    assert after == before and after[0] == 0
    text = after[1].decode("utf-8")
    assert "📩 Fetching" in text and f"🎓 Found: {UDEMY}{HINDI}-{BOX}\n" in text and "\\" not in text


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("links", f"🎯 Udemy Courses Found:\n\n{UDEMY}{HINDI}-{BOX}"),
        ("no new links", "🚫 No new CourseFolder links found."),
        ("no Udemy links", "⚠️ No Udemy links found."),
    ],
)
def test_bot_messages_and_files_keep_the_original_characters(tmp_path, scenario, expected):
    code, _output, _errors, sent = _redirected(tmp_path, scenario)
    assert code == 0 and sent == [expected]
    if scenario == "links":
        assert (tmp_path / "udemy_links.txt").read_text(encoding="utf-8") == f"{UDEMY}{HINDI}-{BOX}"


def test_loading_main_does_not_change_the_output_stream(world, monkeypatch):
    changes = []
    stream = types.SimpleNamespace(write=len, flush=int, reconfigure=lambda **options: changes.append(options))
    monkeypatch.setattr(sys, "stdout", stream)
    runpy.run_path(str(ROOT / "main.py"), run_name="main")
    assert not changes
    _run()
    assert changes == [{"errors": "backslashreplace"}]


# ── unusual output streams ────────────────────────────────────────────────


def test_a_stream_without_reconfigure_still_works(world, monkeypatch):
    written = []
    monkeypatch.setattr(sys, "stdout", types.SimpleNamespace(write=written.append, flush=lambda: None))
    _run()
    assert "🚫 No new CourseFolder links found." in written and len(world.posts) == 1


def test_no_output_stream_still_works(world, monkeypatch):
    """For example ``pythonw``, where ``sys.stdout`` is None."""
    monkeypatch.setattr(sys, "stdout", None)
    _run()
    assert len(world.posts) == 1


def test_an_unusable_stream_is_reported_before_any_work_starts(world, monkeypatch, tmp_path):
    """The error is not hidden: Python raises it for a closed stream, where printing fails too."""
    with (tmp_path / "closed").open("w", encoding="cp1252") as stream:
        pass
    monkeypatch.setattr(sys, "stdout", stream)
    with pytest.raises(ValueError):
        print("sample")
    with pytest.raises(ValueError):
        _run()
    assert not world.clients and not world.posts


# ── error output (not changed by the correction) ──────────────────────────


def test_error_output_escapes_by_itself(tmp_path, unfixed):
    for number, program in enumerate((ROOT / "main.py", unfixed)):
        code, output, errors, _sent_texts = _redirected(tmp_path / str(number), program=program, TG_API_HASH="")
        assert code == 1 and output == b""
        assert errors.startswith(rb"\u274c TG_API_HASH not configured") and b"UnicodeEncodeError" not in errors


if __name__ == "__main__":
    _child(*sys.argv[1:])
