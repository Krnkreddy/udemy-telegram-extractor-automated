"""The command line in separate processes with redirected output, as on Windows."""

import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from udemy_app import cli
from udemy_app.services.discovery import FoundLink, Method, Source, SourceMessage, record_message
from udemy_app.storage.database import Database

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def run(tmp_path, run_python):
    def run(*arguments, folder=tmp_path / "data", **options):
        env = {"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0", **options.pop("env", {})}
        code, output, errors = run_python("-m", "udemy_app", "--data-dir", folder, *arguments, env=env, **options)
        assert b"Traceback" not in errors
        return code, output.decode("cp1252"), errors.decode("cp1252")

    return run


def test_all_commands(run, tmp_path):
    code, output, _ = run("init")
    assert code == 0 and "Schema version: 3" in output
    assert {p.name for p in (tmp_path / "data").iterdir()} >= {"udemy_telegram.sqlite3", "backups", "logs", "exports"}
    code, output, _ = run("status")
    assert code == 0 and "Schema version: 3" in output and "links: 0" in output
    code, output, _ = run("queue")
    assert code == 0 and [line.split(":")[0] for line in output.splitlines()] == [
        "discovered", "queued", "processing", "opened", "completed", "failed", "retry_pending", "skipped",
    ]
    code, output, _ = run("check")
    assert code == 0 and output.strip() == "The database is sound."
    assert run("backup")[0] == 0
    (saved,) = (tmp_path / "data" / "backups").iterdir()
    code, output, _ = run("verify-backup", saved)
    assert code == 0 and "rehearsed" in output


def test_documented_restore(run, tmp_path):
    """The steps of the README: verify, move all database files away, copy, init, check, status."""
    data, old = tmp_path / "data", tmp_path / "data" / "before-restore"
    live = data / "udemy_telegram.sqlite3"
    run("init")
    message = SourceMessage(-1, 1)
    links = [FoundLink(f"https://example.com/{n}", Method.ENROLL_NOW, Source.TEXT, n) for n in range(3)]
    with Database.open(live) as database:
        record_message(database, message, links[:2])
    run("backup")
    (saved,) = (data / "backups").iterdir()
    with Database.open(live) as database:
        record_message(database, message, links)
    # Companion files as after a crash. They must not stay beside the restored database.
    for suffix in ("-wal", "-shm", "-journal"):
        live.with_name(live.name + suffix).write_bytes(b"left over")

    assert run("verify-backup", saved)[0] == 0
    old.mkdir()
    for suffix in ("", "-wal", "-shm", "-journal"):
        live.with_name(live.name + suffix).rename(old / (live.name + suffix))
    assert len(list(old.iterdir())) == 4
    shutil.copyfile(saved, live)
    with Database.open(live) as database:
        assert database.query("PRAGMA journal_mode")[0][0] == "delete"  # why init is required
    assert run("init")[0] == run("check")[0] == 0
    code, output, _ = run("status")
    assert code == 0 and "links: 2" in output

    with Database.open(live) as database:
        assert database.query("PRAGMA journal_mode")[0][0] == "wal"
        assert [row[0] for row in database.query("SELECT original_url FROM discoveries ORDER BY id")] == [
            "https://example.com/0", "https://example.com/1",
        ]
        assert record_message(database, message, links).new_links == 1
        assert database.problems() == []


DATABASE = "udemy_telegram.sqlite3"
LINKS = [FoundLink(f"https://example.com/{n}", Method.ENROLL_NOW, Source.TEXT, n) for n in range(3)]
on_windows = pytest.mark.skipif(sys.platform != "win32", reason="runs the PowerShell commands of the README")


def readme_commands():
    readme = (ROOT / "src" / "udemy_app" / "README.md").read_text(encoding="utf-8")
    return readme.split("## Restore a backup")[1].split("```powershell\n")[1].split("```")[0]


@pytest.fixture
def restore(run, tmp_path):
    """
    A database with three links and a backup with two. Returns the folder and a function that restores.

    The function runs the commands of the README exactly as written, in one script. Only the data
    folder, the name of the backup and the Python program are replaced.
    """
    data = tmp_path / "data [1]"  # brackets are wildcards in PowerShell
    run("init", folder=data)
    with Database.open(data / DATABASE) as database:
        record_message(database, SourceMessage(-1, 1), LINKS[:2])
    run("backup", folder=data)
    (saved,) = (data / "backups").iterdir()
    with Database.open(data / DATABASE) as database:
        record_message(database, SourceMessage(-1, 1), LINKS)

    def execute():
        commands = readme_commands()
        for written, replacement in (
            ('"$env:LOCALAPPDATA\\UdemyTelegram"', f"'{data}'"),
            ("NAME-OF-THE-BACKUP.sqlite3", saved.name),
            ("py -3.12 ", f"& '{sys.executable}' "),
        ):
            assert written in commands
            commands = commands.replace(written, replacement)
        script = tmp_path / "restore.ps1"
        script.write_text(commands, encoding="utf-8-sig")
        # Without a cache path, PowerShell can write its cache into the current folder: the repository.
        environment = {"PYTHONDONTWRITEBYTECODE": "1", "PSModuleAnalysisCachePath": str(tmp_path / "powershell-cache")}
        return subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            cwd=ROOT, env={**os.environ, **environment}, capture_output=True, timeout=120,
        )

    return data, execute


@on_windows
@pytest.mark.parametrize("companions", [(), ("-wal",), ("-wal", "-shm", "-journal")])
def test_restore_commands_of_the_readme(restore, companions):
    data, execute = restore
    moved = {DATABASE: (data / DATABASE).read_bytes()}
    for suffix in companions:
        moved[DATABASE + suffix] = b"left over " + suffix.encode()
        (data / (DATABASE + suffix)).write_bytes(moved[DATABASE + suffix])
    (data / f"{DATABASE}.notes.txt").write_text("not a database file")

    result = execute()
    assert (result.returncode, result.stderr) == (0, b"")
    lines = [line.strip() for line in result.stdout.splitlines()]
    assert b"0" in lines and b"The database is sound." in lines and b"links: 2" in lines

    (old,) = data.glob("before-restore-*")
    assert {file.name: file.read_bytes() for file in old.iterdir()} == moved
    assert (data / f"{DATABASE}.notes.txt").exists()
    with Database.open(data / DATABASE) as database:
        assert database.query("PRAGMA journal_mode")[0][0] == "wal"
        assert database.problems() == []
        assert record_message(database, SourceMessage(-1, 1), LINKS).new_links == 1


@on_windows
def test_restore_commands_stop_while_the_database_is_in_use(restore):
    data, execute = restore
    with Database.open(data / DATABASE) as database:
        result = execute()
        assert result.returncode != 0 and result.stderr
        assert b"The database is ready" not in result.stdout  # it never came to the init command
        assert database.query("SELECT count(*) FROM links")[0][0] == 3
    (old,) = data.glob("before-restore-*")
    assert list(old.iterdir()) == []


def test_restore_commands_name_every_database_file():
    commands = readme_commands()
    assert commands.startswith("$ErrorActionPreference = 'Stop'\n")
    assert '"", "-wal", "-shm", "-journal" | ForEach-Object { "$data\\udemy_telegram.sqlite3$_" }' in commands
    assert "*" not in commands  # no wildcard, so no other file can match
    assert commands.count("$files | Where-Object { Test-Path -LiteralPath $_ }") == 2  # the move and the check


def test_missing_database_is_not_created(run, tmp_path):
    for command in ("status", "queue", "check", "backup"):
        code, output, errors = run(command)
        assert (code, output) == (1, "") and "init" in errors
    assert not (tmp_path / "data").exists()


def test_damaged_and_newer_databases(run, tmp_path):
    run("init")
    path = tmp_path / "data" / "udemy_telegram.sqlite3"
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA user_version = 99")
    for command in ("init", "status"):
        code, _, errors = run(command)
        assert code == 1 and "99" in errors
    path.write_bytes(b"private words " * 500)
    code, _, errors = run("check")
    assert code == 1 and "damaged" in errors and "private" not in errors


def test_folder_name_outside_the_windows_code_page(run, tmp_path):
    folder = tmp_path / "डेटा 📚"
    assert run("init", folder=folder)[0] == 0
    code, output, _ = run("status", folder=folder)
    assert code == 0 and "\\u0921" in output


def test_environment_variable_and_refusals(run_python, tmp_path):
    code, _, errors = run_python("-m", "udemy_app", "init", env={"UDEMY_TELEGRAM_DATA_DIR": str(tmp_path / "v")})
    assert code == 0, errors
    assert (tmp_path / "v" / "udemy_telegram.sqlite3").is_file()
    code, _, errors = run_python("-m", "udemy_app", "--data-dir", "relative", "init", cwd=tmp_path)
    assert code == 1 and b"full path" in errors
    assert not (tmp_path / "relative").exists()
    assert run_python("-m", "udemy_app")[0] == 2


def test_home_folder_is_not_shown(run_python, tmp_path):
    folder = tmp_path / "home" / "app"
    code, output, _ = run_python("-m", "udemy_app", "--data-dir", folder, "init")
    assert code == 0 and b"~" in output and str(tmp_path).encode() not in output


def test_unexpected_error_shows_only_its_type(monkeypatch, capsys, tmp_path):
    def fail(*_arguments):
        raise RuntimeError("token=secret")

    monkeypatch.setattr(cli, "resolve_paths", fail)
    assert cli.main(["--data-dir", str(tmp_path), "status"]) == 1
    captured = capsys.readouterr()
    assert captured.err == "Unexpected error: RuntimeError\n" and captured.out == ""
