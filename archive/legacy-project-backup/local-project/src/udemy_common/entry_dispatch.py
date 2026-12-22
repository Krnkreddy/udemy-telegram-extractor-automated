"""
udemy_common/entry_dispatch.py — Pre-GUI stdlib entry dispatcher for frozen & source runs
==========================================================================================

Inspects CLI arguments before any PySide6, QApplication, or InstanceLock imports occur,
configures safe UTF-8 / non-None standard output streams on Windows, and dispatches
``--run-scraper`` invocations directly to ``udemy_scraper.cli.main``.

This module intentionally uses Python standard library modules only (no PySide6,
no Telethon, no GUI widgets).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable, List, Optional, Sequence, TextIO


RUN_SCRAPER_FLAG: str = "--run-scraper"

# Retained devnull file handles so GC never closes rebound stdout/stderr streams
# while a windowed (console=False) Windows subprocess executes.
_RETAINED_DEVNULL_STREAMS: List[TextIO] = []


def should_dispatch_scraper(argv: Optional[Sequence[str]] = None) -> bool:
    """
    Return True when CLI invocation explicitly requests early scraper dispatch.

    Requires ``argv[1] == "--run-scraper"`` (exact first subcommand position) so
    unrelated GUI flags or downstream arguments cannot accidentally trigger CLI mode.
    """
    args = sys.argv if argv is None else argv
    return len(args) >= 2 and args[1] == RUN_SCRAPER_FLAG


def extract_scraper_cli_args(argv: Optional[Sequence[str]] = None) -> List[str]:
    """Return forwarded scraper CLI arguments after stripping ``--run-scraper``."""
    args = sys.argv if argv is None else argv
    if not should_dispatch_scraper(args):
        raise ValueError(
            f"Expected '{RUN_SCRAPER_FLAG}' at argv[1], got {list(args)!r}."
        )
    return list(args[2:])


def ensure_source_import_paths(
    app_root: Optional[Path] = None,
    *,
    frozen: Optional[bool] = None,
) -> None:
    """
    Ensure ``src/`` and repo root are importable when executing from a source checkout.

    In frozen builds (``sys.frozen == True``), bundled modules are already resolved via
    the frozen importer and ``sys.path`` is left untouched.
    """
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)
    if is_frozen:
        return

    root = (
        Path(app_root).resolve()
        if app_root is not None
        else Path(__file__).resolve().parent.parent.parent
    )
    src_dir = root / "src"
    for candidate in (src_dir, root):
        if candidate.is_dir():
            s_path = str(candidate)
            if s_path not in sys.path:
                sys.path.insert(0, s_path)


def configure_standard_streams() -> None:
    """
    Configure ``sys.stdout`` and ``sys.stderr`` for UTF-8 and handle ``None`` streams safely.

    - In Windows GUI-subsystem (``console=False``) executables launched without attached
      stdout/stderr handles, Python initializes ``sys.stdout`` / ``sys.stderr`` as ``None``.
      Bind retained ``os.devnull`` UTF-8 writers so ``print()``, ``argparse``, and logging
      never fail with ``AttributeError``.
    - On attached pipe handles (e.g. ``QProcess`` on Western ``cp1252`` locales), enforce
      UTF-8 encoding with ``errors="replace"`` to prevent ``UnicodeEncodeError`` crashes
      and mojibake.
    - Leaves ``sys.stdin`` strictly untouched.
    """
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None:
            devnull_handle = open(
                os.devnull,
                "w",
                encoding="utf-8",
                errors="replace",
            )
            _RETAINED_DEVNULL_STREAMS.append(devnull_handle)
            setattr(sys, stream_name, devnull_handle)
        elif hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError, OSError):
                pass


def dispatch_scraper_cli(
    argv: Optional[Sequence[str]] = None,
    *,
    app_root: Optional[Path] = None,
    frozen: Optional[bool] = None,
    cli_runner: Optional[Callable[[Sequence[str]], Optional[int]]] = None,
) -> int:
    """
    Execute scraper CLI entrypoint before any Qt / GUI / InstanceLock setup occurs.

    Preserves ``cli.main()`` exit codes and lets explicit ``SystemExit`` exceptions
    propagate naturally to the caller.
    """
    cli_args = extract_scraper_cli_args(argv)
    ensure_source_import_paths(app_root=app_root, frozen=frozen)
    configure_standard_streams()

    if cli_runner is not None:
        result = cli_runner(cli_args)
        return int(result) if isinstance(result, int) and not isinstance(result, bool) else 0

    import asyncio
    from udemy_scraper.cli import main as scraper_main

    result = asyncio.run(scraper_main(cli_args))
    if isinstance(result, int) and not isinstance(result, bool):
        return result
    return 0
