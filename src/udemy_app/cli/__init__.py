"""
The command line. Only ``login``, ``logout`` and ``channels`` use the network; see ``telegram.py``.

No command collects messages yet.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from udemy_app.cli.telegram import add_telegram_commands, describe
from udemy_app.errors import AppError
from udemy_app.paths import AppPaths, create_folder, resolve_paths
from udemy_app.services.queue import JobQueue
from udemy_app.services.sources import configure_sources, list_sources
from udemy_app.storage.backup import BackupReport, create_backup, initialize_safely, rehearse_restore
from udemy_app.storage.database import Database


def main(arguments: Sequence[str] | None = None) -> int:
    """Returns 0 for success and 1 for an error. Wrong usage ends with 2."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # redirected output on Windows cannot encode every character
            stream.reconfigure(errors="backslashreplace")
    options = _parser().parse_args(arguments)
    try:
        return options.command(resolve_paths(options.data_dir), options)
    except AppError as error:
        print(f"Error: {error}", file=sys.stderr)
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
    except Exception as error:  # the text could contain private data, so only the type is shown
        print(f"Unexpected error: {type(error).__name__}", file=sys.stderr)
    return 1


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="udemy_app", description="Udemy and Telegram application")
    parser.add_argument("--data-dir", help="full path of the data folder, instead of the default")
    commands = parser.add_subparsers(required=True, metavar="COMMAND")
    for name, command, text in (
        ("init", _init, "create the database, or back it up and update it"),
        ("status", _status, "show the data folder, the schema version and the number of records"),
        ("queue", _queue, "show the number of jobs in each status"),
        ("check", _check, "check the integrity of the database"),
        ("backup", _backup, "create a backup and check it"),
        ("verify-backup", _verify_backup, "check a backup and rehearse a restore, without touching the database"),
    ):
        sub = commands.add_parser(name, help=text, description=text)
        sub.set_defaults(command=command)
        if command is _verify_backup:
            sub.add_argument("file", type=Path, help="the backup file")
    add_telegram_commands(commands)
    return parser


def _init(paths: AppPaths, _options: argparse.Namespace) -> int:
    for folder in (paths.root, paths.backups, paths.logs, paths.exports):
        create_folder(folder)
    database, saved = initialize_safely(paths.database, paths.backups)
    with database:
        if saved:
            print(f"Backup before the update: {_shown(saved.path)}")
        configure_sources(database)
        print(f"The database is ready. Schema version: {database.schema_version()}")
        print(f"Data folder: {_shown(paths.root)}")
    return 0


def _status(paths: AppPaths, _options: argparse.Namespace) -> int:
    with Database.open(paths.database) as database:
        print(f"Data folder: {_shown(paths.root)}")
        print(f"Schema version: {database.schema_version()}")
        for table in ("channels", "messages", "links", "discoveries", "course_links"):
            print(f"{table}: {database.query(f'SELECT count(*) FROM {table}')[0][0]}")
        print("Sources, as of the last check:")
        for source in list_sources(database):
            print(f"  {describe(source)}")
    return 0


def _queue(paths: AppPaths, _options: argparse.Namespace) -> int:
    with Database.open(paths.database) as database:
        for status, count in JobQueue(database).counts().items():
            print(f"{status}: {count}")
    return 0


def _check(paths: AppPaths, _options: argparse.Namespace) -> int:
    with Database.open(paths.database) as database:
        problems = database.problems()
    if problems:
        print(f"Error: the database is damaged. Problems found: {len(problems)}", file=sys.stderr)
        return 1
    print("The database is sound.")
    return 0


def _backup(paths: AppPaths, _options: argparse.Namespace) -> int:
    with Database.open(paths.database) as database:
        _print_backup("The backup is complete and was checked.", create_backup(database, paths.backups))
    return 0


def _verify_backup(_paths: AppPaths, options: argparse.Namespace) -> int:
    _print_backup("The backup is valid and a restore was rehearsed.", rehearse_restore(options.file))
    return 0


def _print_backup(text: str, report: BackupReport) -> None:
    print(text)
    print(f"File: {_shown(report.path)}")
    print(f"Schema version: {report.schema_version}")
    print(f"Links: {report.counts['links']}, jobs: {report.counts['jobs']}, results: {report.counts['job_results']}")


def _shown(path: Path) -> str:
    """Show the home folder as ~, so that saved output does not contain the user's name."""
    try:
        return str("~" / path.resolve().relative_to(Path.home().resolve()))
    except ValueError:
        return str(path)
