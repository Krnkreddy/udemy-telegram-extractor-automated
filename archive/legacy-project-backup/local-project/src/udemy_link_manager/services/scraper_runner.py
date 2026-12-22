"""
udemy_link_manager/services/scraper_runner.py — Asynchronous desktop scraper runner
====================================================================================

Manages launching and monitoring the existing ``udemy_scraper`` CLI subprocess
from Link Manager using Qt's asynchronous ``QProcess`` API with secret redaction,
bounded log retention, single-instance protection, and safe exit handling.
"""

from __future__ import annotations

import codecs
import os
import re
import sys
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Deque, List, Optional, Sequence, Tuple

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

from udemy_common.entry_dispatch import RUN_SCRAPER_FLAG
from udemy_link_manager.config import APP_ROOT, PROJECT_ROOT, SCRAPER_LOCK_FILE


DEFAULT_SCRAPER_LOCK_FILE: Path = SCRAPER_LOCK_FILE
DEFAULT_SCRAPER_ENTRY_SCRIPT: Path = APP_ROOT / "main.py"
MAX_RUNNER_LOG_LINES: int = 2000

_SENSITIVE_ENV_KEYS: tuple[str, ...] = (
    "TELEGRAM_API_ID",
    "TELEGRAM_API_HASH",
    "TELEGRAM_BOT_TOKEN",
    "BOT_TOKEN",
    "TELETHON_SESSION",
    "SESSION_STRING",
    "TELEGRAM_PASSWORD",
)

_KV_SECRET_RE = re.compile(
    r"(?i)\b("
    r"telegram_api_id|telegram_api_hash|telegram_bot_token|telegram_password|"
    r"api_id|api_hash|bot_token|session_string|auth_key|secret|password|token"
    r")\b(\s*[=:]\s*)([^\s,;'\"]+)"
)
_BOT_TOKEN_RE = re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{25,}\b")


class ScraperState(str, Enum):
    """Execution states reported by ScraperRunner."""

    IDLE = "Idle"
    STARTING = "Starting"
    RUNNING = "Running"
    STOPPING = "Stopping"
    COMPLETED = "Completed"
    FAILED = "Failed"


@dataclass(frozen=True)
class ScraperRunResult:
    """Immutable completion summary for a finished or failed scraper run."""

    state: ScraperState
    exit_code: int
    crashed: bool
    started_at: Optional[datetime]
    finished_at: Optional[datetime]
    elapsed_seconds: float
    summary_message: str


def redact_secrets(text: str, extra_secrets: Sequence[str] = ()) -> str:
    """
    Redact Telegram credentials, tokens, passwords, and configured secret env values
    before displaying output lines in the UI or storing diagnostics.
    """
    if not text:
        return text

    redacted = _BOT_TOKEN_RE.sub("[REDACTED_TOKEN]", text)
    redacted = _KV_SECRET_RE.sub(r"\1\2[REDACTED]", redacted)

    candidate_values: List[str] = []
    for key in _SENSITIVE_ENV_KEYS:
        val = os.environ.get(key, "").strip()
        if len(val) >= 5:
            candidate_values.append(val)
    for extra in extra_secrets:
        val = (extra or "").strip()
        if len(val) >= 5:
            candidate_values.append(val)

    for secret in sorted(set(candidate_values), key=len, reverse=True):
        if secret in redacted:
            redacted = redacted.replace(secret, "[REDACTED]")

    return redacted


def check_external_scraper_lock(lock_file: Optional[Path] = None) -> bool:
    """
    Non-destructively probe whether another scraper process holds ``.extractor.lock``.

    Returns True only when the lock file exists and is actively locked by another
    process; never creates, truncates, or deletes the lock file.
    """
    path = lock_file or DEFAULT_SCRAPER_LOCK_FILE
    if not path.exists():
        return False

    try:
        handle = open(path, "r+b")
    except FileNotFoundError:
        return False
    except OSError:
        return True

    try:
        if sys.platform == "win32":
            import msvcrt

            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                return True
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            return False
        else:
            import fcntl

            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            return False
    finally:
        try:
            handle.close()
        except OSError:
            pass


def build_scraper_command(
    *,
    mode: str = "incremental",
    limit: Optional[int] = None,
    channel: Optional[str] = None,
    python_executable: Optional[str] = None,
    entry_script: Optional[Path] = None,
    frozen: Optional[bool] = None,
) -> Tuple[str, List[str]]:
    """
    Construct explicit executable and argument list for launching ``udemy_scraper``.

    In source mode (``frozen=False`` or explicit ``entry_script``), executes the target
    Python script via ``python_executable`` / ``sys.executable``. In frozen executable
    mode (``frozen=True`` without explicit ``entry_script``), uses early single-binary
    ``--run-scraper`` dispatch cleanly.

    Never uses shell interpolation or untrusted command strings.
    """
    executable = str(python_executable or sys.executable)
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen is None else bool(frozen)

    args: List[str]
    if is_frozen and entry_script is None:
        args = [RUN_SCRAPER_FLAG]
    else:
        script = str(entry_script or DEFAULT_SCRAPER_ENTRY_SCRIPT)
        args = [script]

    if mode == "full":
        args.append("--full")
    elif mode == "fill_gaps":
        args.append("--fill-gaps")
    elif mode != "incremental":
        raise ValueError(f"Unsupported scraper mode: {mode!r}")

    if limit is not None:
        limit_val = int(limit)
        if limit_val <= 0:
            raise ValueError("Limit must be a positive integer.")
        args.extend(["--limit", str(limit_val)])

    if channel:
        clean_channel = channel.strip()
        if not clean_channel or any(ch.isspace() for ch in clean_channel):
            raise ValueError("Channel name cannot contain whitespace.")
        args.extend(["--channel", clean_channel])

    return executable, args


class ScraperRunner(QObject):
    """
    Qt-native asynchronous child-process manager for invoking the existing scraper.

    Note on cancellation:
        On Windows, ``udemy_scraper/cli.py`` registers only ``SIGINT``/``SIGTERM``
        and runs as a console asyncio script without a GUI message pump. Neither
        ``QProcess.terminate()`` nor ``CTRL_BREAK_EVENT`` invokes the scraper's
        graceful shutdown handler safely without skipping checkpoint/lock cleanup.
        Therefore cooperative stop is unsupported from the Windows GUI without
        modifying scraper code, and ``supports_graceful_stop`` reports ``False``.
    """

    state_changed = Signal(str)
    output_lines_received = Signal(list)
    run_started = Signal(object)
    run_finished = Signal(object)
    error_message = Signal(str)

    supports_graceful_stop: bool = False

    def __init__(
        self,
        parent: Optional[QObject] = None,
        *,
        project_root: Path = PROJECT_ROOT,
        python_executable: Optional[str] = None,
        entry_script: Optional[Path] = None,
        lock_file: Optional[Path] = None,
        max_log_lines: int = MAX_RUNNER_LOG_LINES,
        frozen: Optional[bool] = None,
    ) -> None:
        super().__init__(parent)
        self._project_root = Path(project_root)
        self._python_executable = python_executable
        self._entry_script = entry_script
        self._frozen = frozen
        if lock_file is not None:
            self._lock_file = Path(lock_file)
        elif self._project_root == PROJECT_ROOT:
            self._lock_file = DEFAULT_SCRAPER_LOCK_FILE
        else:
            self._lock_file = self._project_root / ".extractor.lock"
        self._max_log_lines = max(50, int(max_log_lines))

        self._state: ScraperState = ScraperState.IDLE
        self._process: Optional[QProcess] = None
        self._started_at: Optional[datetime] = None
        self._finished_at: Optional[datetime] = None
        self._start_monotonic: Optional[float] = None
        self._last_result: Optional[ScraperRunResult] = None
        self._startup_error_handled: bool = False

        self._log_lines: Deque[str] = deque(maxlen=self._max_log_lines)
        self._total_lines_logged: int = 0

        self._stdout_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._stderr_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._stdout_partial: str = ""
        self._stderr_partial: str = ""
        self._pending_ui_lines: List[str] = []

        self._flush_timer = QTimer(self)
        self._flush_timer.setSingleShot(True)
        self._flush_timer.setInterval(16)
        self._flush_timer.timeout.connect(self._flush_output_batch)

    @property
    def state(self) -> ScraperState:
        return self._state

    @property
    def max_log_lines(self) -> int:
        return self._max_log_lines

    @property
    def started_at(self) -> Optional[datetime]:
        return self._started_at

    @property
    def last_result(self) -> Optional[ScraperRunResult]:
        return self._last_result

    def is_running(self) -> bool:
        if self._state in (ScraperState.STARTING, ScraperState.RUNNING, ScraperState.STOPPING):
            return True
        return self._process is not None and self._process.state() != QProcess.NotRunning

    def is_external_scraper_running(self) -> bool:
        """Probe whether an independent scraper holds the exclusive lock file."""
        return not self.is_running() and check_external_scraper_lock(self._lock_file)

    def elapsed_seconds(self) -> float:
        if self._start_monotonic is None:
            return 0.0
        if self._last_result is not None and not self.is_running():
            return self._last_result.elapsed_seconds
        return max(0.0, time.monotonic() - self._start_monotonic)

    def get_log_lines(self) -> List[str]:
        return list(self._log_lines)

    def clear_output(self) -> None:
        """Clear in-memory UI log buffer without modifying disk files or checkpoints."""
        self._pending_ui_lines.clear()
        self._log_lines.clear()

    def start(
        self,
        *,
        mode: str = "incremental",
        limit: Optional[int] = None,
        channel: Optional[str] = None,
    ) -> bool:
        """
        Validate lock/arguments and launch the scraper asynchronously via QProcess.

        Returns True if the launch was initiated, False if blocked by an active run,
        external lock, invalid invocation, or non-existent executable/script.
        """
        if self.is_running():
            self.error_message.emit("A scraper run is already active.")
            return False

        if check_external_scraper_lock(self._lock_file):
            msg = (
                f"Another scraper instance already holds '{self._lock_file.name}'. "
                "Wait for it to complete before starting another run."
            )
            self._append_and_queue_lines([f"[WARN] {msg}"], flush_immediately=True)
            self.error_message.emit(msg)
            return False

        try:
            executable, args = build_scraper_command(
                mode=mode,
                limit=limit,
                channel=channel,
                python_executable=self._python_executable,
                entry_script=self._entry_script,
                frozen=self._frozen,
            )
        except ValueError as exc:
            msg = str(exc)
            self._set_failed_startup(msg)
            return False

        is_subcommand_dispatch = bool(args) and args[0] == RUN_SCRAPER_FLAG
        if not is_subcommand_dispatch:
            script_path = Path(args[0])
            if not script_path.exists():
                self._set_failed_startup(f"Scraper entry script not found: {script_path}")
                return False
            launch_target_label = script_path.name
        else:
            launch_target_label = f"{Path(executable).name} {RUN_SCRAPER_FLAG}"

        if not self._project_root.exists():
            self._set_failed_startup(f"Scraper working directory not found: {self._project_root}")
            return False

        self._reset_stream_state()
        self._started_at = datetime.now()
        self._finished_at = None
        self._start_monotonic = time.monotonic()
        self._last_result = None
        self._startup_error_handled = False

        proc = QProcess(self)
        proc.setWorkingDirectory(str(self._project_root))
        proc_env = QProcessEnvironment.systemEnvironment()
        proc_env.insert("PYTHONUTF8", "1")
        proc_env.insert("PYTHONIOENCODING", "utf-8")
        proc.setProcessEnvironment(proc_env)
        proc.started.connect(self._on_process_started)
        proc.readyReadStandardOutput.connect(self._on_stdout_ready)
        proc.readyReadStandardError.connect(self._on_stderr_ready)
        proc.errorOccurred.connect(self._on_process_error)
        proc.finished.connect(self._on_process_finished)

        self._process = proc
        self._set_state(ScraperState.STARTING)
        self._append_and_queue_lines(
            [f"[INFO] Starting scraper ({mode} mode): {launch_target_label}"],
            flush_immediately=True,
        )

        proc.start(executable, args)
        return True

    # -------------------------------------------------------------------------
    # Internal QProcess slots & helpers
    # -------------------------------------------------------------------------

    def _set_state(self, new_state: ScraperState) -> None:
        if self._state != new_state:
            self._state = new_state
            self.state_changed.emit(new_state.value)

    def _reset_stream_state(self) -> None:
        self._flush_timer.stop()
        self._stdout_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._stderr_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._stdout_partial = ""
        self._stderr_partial = ""
        self._pending_ui_lines.clear()

    def _set_failed_startup(self, reason: str) -> None:
        now = datetime.now()
        result = ScraperRunResult(
            state=ScraperState.FAILED,
            exit_code=-1,
            crashed=False,
            started_at=now,
            finished_at=now,
            elapsed_seconds=0.0,
            summary_message=reason,
        )
        self._last_result = result
        self._set_state(ScraperState.FAILED)
        self._append_and_queue_lines([f"[ERROR] {redact_secrets(reason)}"], flush_immediately=True)
        self.error_message.emit(redact_secrets(reason))
        self.run_finished.emit(result)

    def _append_and_queue_lines(self, raw_lines: Sequence[str], *, flush_immediately: bool = False) -> None:
        cleaned = [redact_secrets(line) for line in raw_lines]
        if not cleaned:
            return
        self._log_lines.extend(cleaned)
        self._total_lines_logged += len(cleaned)
        self._pending_ui_lines.extend(cleaned)
        if flush_immediately:
            self._flush_output_batch()
        elif not self._flush_timer.isActive():
            self._flush_timer.start()

    def _flush_output_batch(self) -> None:
        self._flush_timer.stop()
        if not self._pending_ui_lines:
            return
        batch = list(self._pending_ui_lines)
        self._pending_ui_lines.clear()
        self.output_lines_received.emit(batch)

    def _consume_chunk(self, raw_bytes: bytes, *, is_stderr: bool, final: bool = False) -> None:
        decoder = self._stderr_decoder if is_stderr else self._stdout_decoder
        text = decoder.decode(raw_bytes, final=final)
        partial = self._stderr_partial if is_stderr else self._stdout_partial
        combined = partial + text.replace("\r\n", "\n").replace("\r", "\n")

        lines = combined.split("\n")
        if final:
            new_partial = ""
            completed = [ln for ln in lines if ln != ""]
        else:
            new_partial = lines.pop()
            completed = lines

        if is_stderr:
            self._stderr_partial = new_partial
            completed = [f"[stderr] {ln}" if ln else "" for ln in completed]
        else:
            self._stdout_partial = new_partial

        if completed:
            self._append_and_queue_lines(completed)

    def _on_process_started(self) -> None:
        if self._process is None:
            return
        # Close stdin cleanly so interactive prompts fail fast rather than hanging GUI runs.
        self._process.closeWriteChannel()
        self._started_at = datetime.now()
        self._start_monotonic = time.monotonic()
        self._set_state(ScraperState.RUNNING)
        self.run_started.emit(self._started_at)

    def _on_stdout_ready(self) -> None:
        if self._process is None:
            return
        data = bytes(self._process.readAllStandardOutput())
        if data:
            self._consume_chunk(data, is_stderr=False, final=False)

    def _on_stderr_ready(self) -> None:
        if self._process is None:
            return
        data = bytes(self._process.readAllStandardError())
        if data:
            self._consume_chunk(data, is_stderr=True, final=False)

    def _on_process_error(self, proc_error: QProcess.ProcessError) -> None:
        proc = self._process
        err_text = proc.errorString() if proc is not None else str(proc_error)
        safe_err = redact_secrets(err_text)

        if proc_error == QProcess.FailedToStart:
            self._startup_error_handled = True
            self._cleanup_process()
            self._finished_at = datetime.now()
            elapsed = max(0.0, time.monotonic() - self._start_monotonic) if self._start_monotonic else 0.0
            result = ScraperRunResult(
                state=ScraperState.FAILED,
                exit_code=-1,
                crashed=False,
                started_at=self._started_at,
                finished_at=self._finished_at,
                elapsed_seconds=elapsed,
                summary_message=f"Failed to start scraper: {safe_err}",
            )
            self._last_result = result
            self._set_state(ScraperState.FAILED)
            self._append_and_queue_lines([f"[ERROR] {result.summary_message}"], flush_immediately=True)
            self.error_message.emit(result.summary_message)
            self.run_finished.emit(result)
        elif proc_error == QProcess.Crashed:
            self._append_and_queue_lines(
                [f"[ERROR] Scraper process crashed or terminated unexpectedly: {safe_err}"],
                flush_immediately=True,
            )

    def _on_process_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        if self._startup_error_handled:
            return

        proc = self._process
        if proc is not None:
            out_tail = bytes(proc.readAllStandardOutput())
            err_tail = bytes(proc.readAllStandardError())
            self._consume_chunk(out_tail, is_stderr=False, final=True)
            self._consume_chunk(err_tail, is_stderr=True, final=True)
        else:
            self._consume_chunk(b"", is_stderr=False, final=True)
            self._consume_chunk(b"", is_stderr=True, final=True)

        self._flush_output_batch()
        self._cleanup_process()

        self._finished_at = datetime.now()
        elapsed = max(0.0, time.monotonic() - self._start_monotonic) if self._start_monotonic else 0.0
        crashed = exit_status != QProcess.NormalExit
        succeeded = (not crashed) and (exit_code == 0)
        final_state = ScraperState.COMPLETED if succeeded else ScraperState.FAILED

        if succeeded:
            summary = f"Scraper completed cleanly (exit code 0) in {elapsed:.1f}s."
        elif crashed:
            summary = f"Scraper terminated unexpectedly (crash exit, code {exit_code}) after {elapsed:.1f}s."
        else:
            summary = f"Scraper failed with exit code {exit_code} after {elapsed:.1f}s."

        result = ScraperRunResult(
            state=final_state,
            exit_code=exit_code,
            crashed=crashed,
            started_at=self._started_at,
            finished_at=self._finished_at,
            elapsed_seconds=elapsed,
            summary_message=summary,
        )
        self._last_result = result
        self._set_state(final_state)
        self._append_and_queue_lines([f"[INFO] {summary}" if succeeded else f"[ERROR] {summary}"], flush_immediately=True)
        self.run_finished.emit(result)

    def _cleanup_process(self) -> None:
        proc = self._process
        self._process = None
        if proc is None:
            return
        for sig, slot in (
            (proc.started, self._on_process_started),
            (proc.readyReadStandardOutput, self._on_stdout_ready),
            (proc.readyReadStandardError, self._on_stderr_ready),
            (proc.errorOccurred, self._on_process_error),
            (proc.finished, self._on_process_finished),
        ):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        proc.deleteLater()

    def cleanup(self) -> None:
        """Stop runner timers and detach any non-running process handles cleanly."""
        self._flush_timer.stop()
        if not self.is_running() and self._process is not None:
            self._cleanup_process()
