"""
cli.py — Command-line interface and application entry point
=============================================================

**What this module does:**
    Provides the ``main()`` function that orchestrates the entire
    application lifecycle:
    1. Parse command-line arguments.
    2. Set up signal handling for graceful Ctrl+C.
    3. Validate credentials.
    4. Acquire the exclusive lock.
    5. Load the checkpoint and existing URLs.
    6. Dispatch to the appropriate scan mode.
    7. Release the lock.

    Also contains the ``--test`` self-test suite for quick offline
    validation without a Telegram connection.

**Why it exists:**
    Separating CLI concerns from business logic keeps the scan
    modes testable and reusable.

**Who uses it:**
    ``main.py`` (the top-level entry point) simply calls this module's
    ``main()`` function.
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import signal
import sys
from typing import List, Optional

from udemy_common.logging_utils import redact_sensitive_text
from udemy_scraper.config import (
    API_HASH,
    API_HASH_ERROR,
    API_ID,
    API_ID_ERROR,
    CHANNEL,
    ENV_FILE,
    LOCK_FILE,
    SESSION_NAME,
    TelegramConfigurationError,
    validate_telegram_credentials,
)
from udemy_scraper.checkpoint_manager import (
    Checkpoint,
    _cluster_ids_to_ranges,
    _merge_ranges,
    compute_contiguous_hwm,
    load_checkpoint,
)
from udemy_scraper.file_lock import acquire_lock, release_lock
from udemy_scraper.gap_recovery import detect_gaps
from udemy_scraper.logger import log, setup_logging
from udemy_scraper.scanner import request_shutdown, is_shutdown_requested
from udemy_scraper.storage import clear_latest_run_urls, load_existing_urls
from udemy_scraper.telegram_client import TelegramAuthenticationRequiredError, connect
from udemy_scraper.url_extractor import (
    extract_direct_udemy_url,
    extract_indirect_enroll_url,
    has_enroll_button,
)
from udemy_scraper.url_utils import is_udemy_url


EXIT_SUCCESS: int = 0
EXIT_GENERAL_ERROR: int = 1
EXIT_INVALID_CREDENTIALS: int = 10
EXIT_AUTH_REQUIRED: int = 11


# ═══════════════════════════════════════════════════════════════════════════
# SIGNAL HANDLER — Graceful Ctrl+C
# ═══════════════════════════════════════════════════════════════════════════

def _signal_handler(signum, frame):
    """
    Handle Ctrl+C — request a clean shutdown with progress save.

    On the first Ctrl+C, the scan loop is asked to stop gracefully
    and save all progress before exiting.

    On the second Ctrl+C, the application exits immediately (for
    situations where the graceful shutdown is stuck).
    """
    if is_shutdown_requested():
        log.warning("Forced exit (second Ctrl+C)")
        sys.exit(1)
    request_shutdown()
    log.info("Shutdown requested — saving progress before exit …")


def _install_signal_handlers():
    """Register signal handlers for graceful shutdown."""
    signal.signal(signal.SIGINT, _signal_handler)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _signal_handler)


# ═══════════════════════════════════════════════════════════════════════════
# ARGUMENT PARSING
# ═══════════════════════════════════════════════════════════════════════════

def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """
    Parse command-line arguments.

    Args:
        argv: Optional argument list (defaults to sys.argv[1:]).

    Returns:
        An argparse.Namespace with the parsed options.
    """
    parser = argparse.ArgumentParser(
        prog="udemy_scraper",
        description="Udemy Coupon Link Extractor from Telegram (@udemyzap)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
modes:
  (default)     Incremental — process only messages newer than the checkpoint.
  --full        Full historical — scan the entire channel from oldest to newest.
  --fill-gaps   Gap recovery — scan unprocessed ranges between scanned blocks.
  --test        Run offline self-tests (no Telegram connection needed).

examples:
  py main.py
  py main.py --full --limit 10000
  py main.py --fill-gaps
  py main.py --test
""",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--full", action="store_true", help="Full historical scan"
    )
    group.add_argument(
        "--fill-gaps", action="store_true", help="Scan historical gaps"
    )
    group.add_argument(
        "--test", action="store_true", help="Run offline self-tests"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Cap the number of messages to scan",
    )
    parser.add_argument(
        "--channel",
        type=str,
        default=None,
        help="Override the target Telegram channel",
    )
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        default=False,
        help=(
            "Fail immediately (exit 11) if Telegram session is missing or unauthorized "
            "instead of prompting interactively on stdin"
        ),
    )
    return parser.parse_args(argv)


# ═══════════════════════════════════════════════════════════════════════════
# MAIN ENTRY POINT
# ═══════════════════════════════════════════════════════════════════════════

async def main(argv: Optional[List[str]] = None) -> None:
    """
    Application entry point.

    **Execution flow:**
    1. Parse CLI arguments.
    2. If ``--test``: run self-tests and exit.
    3. Validate Telegram API credentials (exit 10 on missing/invalid config).
    4. Acquire exclusive lock (exit 1 if held).
    5. Connect & verify Telegram session authentication BEFORE destructive preparation
       (exit 10 on rejected credentials, exit 11 on non-interactive auth failure,
       exit 1 on network/connection failure).
    6. Clear latest-run output file & create verified ``pre_run`` safety backup.
    7. Load checkpoint/existing URLs and hand the authenticated client to scanner.
    8. Disconnect the CLI-owned client once and release the lock.
    """
    # Install signal handlers for graceful Ctrl+C.
    _install_signal_handlers()

    args = parse_args(argv)

    # --test mode: run offline self-tests and exit immediately.
    if args.test:
        _run_self_tests()
        return

    # Validate that Telegram credentials are configured at point of use.
    try:
        valid_api_id, valid_api_hash = validate_telegram_credentials(
            API_ID,
            API_HASH,
            api_id_error=API_ID_ERROR,
            api_hash_error=API_HASH_ERROR,
            env_file=ENV_FILE,
        )
    except TelegramConfigurationError as exc:
        safe_msg = redact_sensitive_text(str(exc))
        print(safe_msg, file=sys.stderr)
        raise SystemExit(EXIT_INVALID_CREDENTIALS) from exc

    # Lazily initialize file/console logging now that credentials passed static validation.
    setup_logging()

    # Determine the target channel.
    channel = args.channel or CHANNEL

    # Acquire exclusive lock to prevent concurrent instances.
    if not acquire_lock():
        print(
            "Another extractor instance is already running.\n"
            "If this is incorrect, delete " + str(LOCK_FILE),
            file=sys.stderr,
        )
        raise SystemExit(EXIT_GENERAL_ERROR)

    client = None
    try:
        # Authenticate ONCE before any destructive preparation (URL clear or backup).
        try:
            client = await connect(
                SESSION_NAME,
                valid_api_id,
                valid_api_hash,
                non_interactive=args.non_interactive,
            )
        except TelegramConfigurationError as exc:
            safe_msg = redact_sensitive_text(str(exc))
            log.error("Telegram credential error: %s", safe_msg)
            print(safe_msg, file=sys.stderr)
            raise SystemExit(EXIT_INVALID_CREDENTIALS) from exc
        except TelegramAuthenticationRequiredError as exc:
            safe_msg = redact_sensitive_text(str(exc))
            log.error("Telegram authentication required: %s", safe_msg)
            print(safe_msg, file=sys.stderr)
            raise SystemExit(EXIT_AUTH_REQUIRED) from exc
        except (ConnectionError, OSError, asyncio.TimeoutError) as exc:
            safe_msg = redact_sensitive_text(str(exc))
            log.error("Telegram connection failed: %s", safe_msg)
            print(f"Telegram connection failed: {safe_msg}", file=sys.stderr)
            raise SystemExit(EXIT_GENERAL_ERROR) from exc

        # Clear previous latest-run file ONLY after authentication succeeds.
        clear_latest_run_urls()

        # Pre-scan safety backup: snapshot existing state before any modifications.
        from udemy_scraper.backup_manager import (
            create_timestamped_backup,
            verify_backup_integrity,
        )
        try:
            backup_folder = create_timestamped_backup(label="pre_run")
            if not verify_backup_integrity(backup_folder):
                raise RuntimeError(f"Backup verification failed for {backup_folder}")
        except Exception as exc:
            safe_msg = redact_sensitive_text(str(exc))
            log.error("Safety backup failed: %s — aborting scan to protect data", safe_msg)
            print(
                f"Safety backup failed: {safe_msg}\n"
                "Scan aborted before state modification to protect existing URLs and checkpoints.",
                file=sys.stderr,
            )
            raise SystemExit(EXIT_GENERAL_ERROR) from exc

        # Load the checkpoint (extraction state) and existing URLs.
        cp = load_checkpoint()
        existing_urls = load_existing_urls()

        # Import scan functions here to avoid circular imports at
        # module level (scanner imports from config, config is used here).
        from udemy_scraper.scanner import (
            run_full_scan,
            run_fill_gaps,
            run_incremental,
        )

        # Dispatch to the appropriate scan mode, handing in our single authenticated client.
        if args.full:
            await run_full_scan(
                cp, existing_urls, limit=args.limit, channel=channel, client=client
            )
        elif args.fill_gaps:
            await run_fill_gaps(cp, existing_urls, channel=channel, client=client)
        else:
            await run_incremental(
                cp, existing_urls, limit=args.limit, channel=channel, client=client
            )

    finally:
        # Disconnect CLI-owned client exactly once, then always release the lock.
        if client is not None:
            try:
                disc = client.disconnect()
                if inspect.isawaitable(disc):
                    await disc
            except Exception as exc:
                log.warning(
                    "Error closing Telegram client connection: %s",
                    redact_sensitive_text(str(exc)),
                )
            finally:
                client = None
        release_lock()


# ═══════════════════════════════════════════════════════════════════════════
# QUICK SELF-TESTS
# ═══════════════════════════════════════════════════════════════════════════
# For the full test suite, run:  py -m pytest tests/ -v

def _run_self_tests() -> None:
    """
    Basic offline validation — no Telegram connection required.

    Tests URL extraction, checkpoint management, and gap detection
    using mock message objects.  Useful as a quick smoke test to
    verify the installation is working.
    """
    from types import SimpleNamespace

    passed = 0

    def _assert(cond, label):
        nonlocal passed
        assert cond, f"FAIL: {label}"
        passed += 1

    def make_msg(button=None, text="", entities=None):
        markup = None
        if button is not None:
            markup = SimpleNamespace(rows=[SimpleNamespace(buttons=[button])])
        return SimpleNamespace(
            reply_markup=markup, message=text, entities=entities or [], id=1
        )

    url = "https://www.udemy.com/course/python/?couponCode=TEST123"

    # URL validation
    _assert(is_udemy_url(url), "accept valid Udemy URL")
    _assert(not is_udemy_url("https://t.me/udemyzap"), "reject Telegram")
    _assert(not is_udemy_url("https://fakeudemy.com/c/"), "reject lookalike")
    _assert(
        not is_udemy_url("https://x.com/?next=udemy.com"), "reject redirect"
    )

    # button.type.url extraction
    b1 = SimpleNamespace(text="\U0001f680 Enroll Free", type=SimpleNamespace(url=url))
    _assert(extract_direct_udemy_url(make_msg(b1)) == url, "button.type.url")

    # button.url extraction (older format)
    b2 = SimpleNamespace(text="Enroll Free", url=url, type=None)
    _assert(extract_direct_udemy_url(make_msg(b2)) == url, "button.url")

    # Non-Udemy button rejection
    b3 = SimpleNamespace(
        text="Join channel", type=SimpleNamespace(url="https://t.me/udemyzap")
    )
    _assert(
        extract_direct_udemy_url(make_msg(b3)) is None, "reject non-Udemy btn"
    )

    # Indirect URL detection
    b4 = SimpleNamespace(
        text="\U0001f680 Enroll Free",
        type=SimpleNamespace(url="https://example.org/course/123"),
    )
    _assert(
        extract_indirect_enroll_url(make_msg(b4))
        == "https://example.org/course/123",
        "indirect URL",
    )

    # Unresolved enroll button
    b5 = SimpleNamespace(text="\U0001f680 Enroll Free", type=None)
    m5 = make_msg(b5)
    _assert(extract_direct_udemy_url(m5) is None, "unresolved -> no URL")
    _assert(has_enroll_button(m5), "unresolved -> has button")

    # Text URL extraction
    m6 = make_msg(text=f"Course:\n{url}\nGreat!")
    _assert(extract_direct_udemy_url(m6) == url, "text URL")

    # Checkpoint migration (v1 -> v2)
    block_a = set(range(1, 201)) - {2, 15, 48}
    block_b = set(range(32811, 33011))
    old_ids = block_a | block_b
    ranges = _cluster_ids_to_ranges(old_ids)
    _assert(len(ranges) == 2, f"expected 2 clusters, got {len(ranges)}")
    _assert(ranges[0][0] == 1 and ranges[0][1] == 200, "cluster A: 1-200")
    _assert(ranges[1][0] == 32811 and ranges[1][1] == 33010, "cluster B: 32811-33010")

    # Gap detection
    cp = Checkpoint(
        seen_ids=block_a | block_b,
        high_water_mark=33010,
        scanned_ranges=[[1, 200], [32811, 33010]],
    )
    gaps = detect_gaps(cp)
    _assert(len(gaps) == 1, f"expected 1 gap, got {len(gaps)}")
    _assert(gaps[0] == (201, 32810), f"gap == (201, 32810), got {gaps[0]}")

    # Range merging
    _assert(
        _merge_ranges([[1, 5], [3, 8], [10, 15]]) == [[1, 8], [10, 15]],
        "merge overlapping",
    )
    _assert(
        _merge_ranges([[1, 5], [6, 10]]) == [[1, 10]], "merge adjacent"
    )

    # Checkpoint round-trip
    cp2 = Checkpoint(
        seen_ids={1, 2, 3},
        failed_ids={99},
        high_water_mark=100,
        scanned_ranges=[[1, 100]],
    )
    d = cp2.to_dict()
    cp3 = Checkpoint.from_dict(d)
    _assert(cp3.seen_ids == {1, 2, 3}, "round-trip seen_ids")
    _assert(cp3.failed_ids == {99}, "round-trip failed_ids")
    _assert(cp3.high_water_mark == 100, "round-trip HWM")

    # Contiguous HWM vs Latest Scanned ID
    _assert(
        compute_contiguous_hwm([[1, 5114], [32811, 37810]]) == 5114,
        "contiguous HWM stops at gap",
    )
    _assert(
        compute_contiguous_hwm([[1, 100], [101, 200]]) == 200,
        "contiguous HWM merges contiguous ranges",
    )
    _assert(
        cp.high_water_mark == 200,
        "cp high_water_mark set to contiguous HWM",
    )
    _assert(
        cp.latest_scanned_id == 33010,
        "cp latest_scanned_id tracks highest scanned ID",
    )

    print(f"\nAll {passed} self-tests passed.")
