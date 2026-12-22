"""
udemy_link_manager/ui/scraper_dialog.py — Non-modal Desktop Scraper Runner UI
=============================================================================

Displays asynchronous execution status, elapsed runtime, redacted live output,
external-instance lock awareness, and Start/Clear controls backed by ScraperRunner.
"""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from udemy_link_manager.services.scraper_runner import (
    MAX_RUNNER_LOG_LINES,
    ScraperRunResult,
    ScraperRunner,
    ScraperState,
)


def _format_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    if hours > 0:
        return f"{hours:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


class ScraperRunnerDialog(QDialog):
    """Non-modal window to launch and monitor the existing udemy_scraper CLI."""

    def __init__(self, runner: ScraperRunner, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.runner = runner
        self.setWindowTitle("Desktop Scraper Runner — Udemy Link Manager")
        self.setModal(False)
        self.setMinimumSize(760, 500)
        self.resize(840, 560)

        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(500)
        self._elapsed_timer.timeout.connect(self._update_elapsed_label)

        self._init_ui()
        self._connect_runner()
        self.refresh_from_runner()

    def _init_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header & Controls
        ctrl_frame = QFrame(self)
        ctrl_frame.setStyleSheet(
            "background-color: #1a1c23; border: 1px solid #2d3139; border-radius: 8px; padding: 6px;"
        )
        ctrl_layout = QHBoxLayout(ctrl_frame)
        ctrl_layout.setContentsMargins(10, 8, 10, 8)
        ctrl_layout.setSpacing(10)

        lbl_mode = QLabel("Scan Mode:")
        lbl_mode.setStyleSheet("font-weight: 600; color: #94a3b8;")

        self.combo_mode = QComboBox(self)
        self.combo_mode.addItem("Incremental (default)", "incremental")
        self.combo_mode.addItem("Fill Historical Gaps (--fill-gaps)", "fill_gaps")
        self.combo_mode.addItem("Full Scan (--full)", "full")

        self.btn_start = QPushButton("Start Scraper")
        self.btn_start.setObjectName("primaryActionBtn")
        self.btn_start.clicked.connect(self._on_start_clicked)

        self.btn_clear_output = QPushButton("Clear Output")
        self.btn_clear_output.setToolTip(
            "Clear displayed output only (never deletes disk logs, URL files, or checkpoints)"
        )
        self.btn_clear_output.clicked.connect(self._on_clear_clicked)

        self.btn_close = QPushButton("Hide Window")
        self.btn_close.clicked.connect(self.close)

        ctrl_layout.addWidget(lbl_mode)
        ctrl_layout.addWidget(self.combo_mode)
        ctrl_layout.addStretch(1)
        ctrl_layout.addWidget(self.btn_start)
        ctrl_layout.addWidget(self.btn_clear_output)
        ctrl_layout.addWidget(self.btn_close)
        root.addWidget(ctrl_frame)

        # Status Metadata Strip
        status_frame = QFrame(self)
        status_frame.setStyleSheet(
            "background-color: #1a1c23; border: 1px solid #2d3139; border-radius: 8px; padding: 6px;"
        )
        grid = QGridLayout(status_frame)
        grid.setContentsMargins(12, 8, 12, 8)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(4)

        self.lbl_state = QLabel("Idle")
        self.lbl_state.setStyleSheet("font-weight: 700;")
        self.lbl_started_at = QLabel("—")
        self.lbl_elapsed = QLabel("00:00")
        self.lbl_exit_status = QLabel("—")

        grid.addWidget(QLabel("<b>State:</b>"), 0, 0)
        grid.addWidget(self.lbl_state, 0, 1)
        grid.addWidget(QLabel("<b>Started:</b>"), 0, 2)
        grid.addWidget(self.lbl_started_at, 0, 3)
        grid.addWidget(QLabel("<b>Elapsed:</b>"), 0, 4)
        grid.addWidget(self.lbl_elapsed, 0, 5)
        grid.addWidget(QLabel("<b>Exit Status:</b>"), 0, 6)
        grid.addWidget(self.lbl_exit_status, 0, 7)
        grid.setColumnStretch(7, 1)
        root.addWidget(status_frame)

        # Running / Safety Notice Strip
        self.lbl_running_notice = QLabel("")
        self.lbl_running_notice.setWordWrap(True)
        self.lbl_running_notice.setStyleSheet(
            "color: #fbbf24; font-size: 12px; padding: 2px 4px;"
        )
        root.addWidget(self.lbl_running_notice)

        # Live Redacted Output Panel
        self.output_log = QPlainTextEdit(self)
        self.output_log.setReadOnly(True)
        self.output_log.document().setMaximumBlockCount(self.runner.max_log_lines)
        mono = QFont("Consolas", 10)
        mono.setStyleHint(QFont.Monospace)
        self.output_log.setFont(mono)
        self.output_log.setPlaceholderText("Live scraper output will appear here...")
        root.addWidget(self.output_log, stretch=1)

        # Bottom Safety Note (documents lack of safe cooperative Stop on Windows CLI)
        self.lbl_safety_note = QLabel(
            "Note: Reads .env/session configuration automatically; secrets are redacted from view. "
            "Cooperative Stop is omitted because the Windows scraper CLI must exit naturally to save checkpoints and release locks cleanly."
        )
        self.lbl_safety_note.setWordWrap(True)
        self.lbl_safety_note.setStyleSheet("color: #94a3b8; font-size: 11px;")
        root.addWidget(self.lbl_safety_note)

    def _connect_runner(self) -> None:
        self.runner.state_changed.connect(self._on_state_changed)
        self.runner.output_lines_received.connect(self._on_output_lines)
        self.runner.run_started.connect(self._on_run_started)
        self.runner.run_finished.connect(self._on_run_finished)
        self.runner.error_message.connect(self._on_error_message)

    def _disconnect_runner(self) -> None:
        for sig, slot in (
            (self.runner.state_changed, self._on_state_changed),
            (self.runner.output_lines_received, self._on_output_lines),
            (self.runner.run_started, self._on_run_started),
            (self.runner.run_finished, self._on_run_finished),
            (self.runner.error_message, self._on_error_message),
        ):
            try:
                sig.disconnect(slot)
            except (RuntimeError, TypeError):
                pass

    def refresh_from_runner(self) -> None:
        """Synchronize all controls, status fields, and existing output with runner state."""
        existing = self.runner.get_log_lines()
        self.output_log.setPlainText("\n".join(existing))
        self._move_cursor_end()
        self._apply_state_ui(self.runner.state)
        self._update_started_and_exit_labels()
        self._update_elapsed_label()

    def _on_start_clicked(self) -> None:
        mode = self.combo_mode.currentData() or "incremental"
        self.runner.start(mode=mode)

    def _on_clear_clicked(self) -> None:
        self.runner.clear_output()
        self.output_log.clear()

    def _on_state_changed(self, state_str: str) -> None:
        try:
            state = ScraperState(state_str)
        except ValueError:
            state = self.runner.state
        self._apply_state_ui(state)

    def _apply_state_ui(self, state: ScraperState) -> None:
        self.lbl_state.setText(state.value)
        is_active = self.runner.is_running()
        external_active = self.runner.is_external_scraper_running()

        self.btn_start.setEnabled((not is_active) and (not external_active))
        self.combo_mode.setEnabled(not is_active)

        if state == ScraperState.RUNNING:
            self.lbl_state.setStyleSheet("font-weight: 700; color: #38bdf8;")
            self.lbl_running_notice.setText(
                "Scraper is actively running (file watcher reload notifications are deferred until completion)."
            )
            self.lbl_running_notice.setVisible(True)
            if not self._elapsed_timer.isActive():
                self._elapsed_timer.start()
        elif state == ScraperState.STARTING:
            self.lbl_state.setStyleSheet("font-weight: 700; color: #fbbf24;")
            self.lbl_running_notice.setText("Starting scraper process...")
            self.lbl_running_notice.setVisible(True)
        elif state == ScraperState.COMPLETED:
            self._elapsed_timer.stop()
            self.lbl_state.setStyleSheet("font-weight: 700; color: #34d399;")
            self.lbl_running_notice.setText("Scraper run completed successfully.")
            self.lbl_running_notice.setVisible(True)
        elif state == ScraperState.FAILED:
            self._elapsed_timer.stop()
            self.lbl_state.setStyleSheet("font-weight: 700; color: #f87171;")
            self.lbl_running_notice.setText(
                self.runner.last_result.summary_message
                if self.runner.last_result
                else "Scraper run failed."
            )
            self.lbl_running_notice.setVisible(True)
        else:
            self._elapsed_timer.stop()
            self.lbl_state.setStyleSheet("font-weight: 700; color: #cbd5e1;")
            if external_active:
                self.lbl_running_notice.setText(
                    "External scraper run detected (.extractor.lock held). Start is disabled until it exits."
                )
                self.lbl_running_notice.setVisible(True)
            else:
                self.lbl_running_notice.setText("")
                self.lbl_running_notice.setVisible(False)

    def _on_run_started(self, _started_at) -> None:
        self._update_started_and_exit_labels()
        self._update_elapsed_label()

    def _on_run_finished(self, result: ScraperRunResult) -> None:
        self._elapsed_timer.stop()
        self._apply_state_ui(result.state)
        self._update_started_and_exit_labels()
        self._update_elapsed_label()

    def _on_error_message(self, message: str) -> None:
        self.lbl_running_notice.setText(message)
        self.lbl_running_notice.setVisible(True)

    def _on_output_lines(self, lines: List[str]) -> None:
        if not lines:
            return
        self.output_log.appendPlainText("\n".join(lines))
        self._move_cursor_end()

    def _move_cursor_end(self) -> None:
        cursor = self.output_log.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.output_log.setTextCursor(cursor)

    def _update_started_and_exit_labels(self) -> None:
        started = self.runner.started_at
        self.lbl_started_at.setText(started.strftime("%H:%M:%S") if started else "—")
        res = self.runner.last_result
        if res is None:
            self.lbl_exit_status.setText("Running..." if self.runner.is_running() else "—")
        elif res.state == ScraperState.COMPLETED:
            self.lbl_exit_status.setText(f"Exit code {res.exit_code} (Success)")
        elif res.crashed:
            self.lbl_exit_status.setText(f"Crashed / Terminated (code {res.exit_code})")
        else:
            self.lbl_exit_status.setText(f"Failed (exit code {res.exit_code})")

    def _update_elapsed_label(self) -> None:
        self.lbl_elapsed.setText(_format_elapsed(self.runner.elapsed_seconds()))

    def closeEvent(self, event) -> None:
        self._elapsed_timer.stop()
        self._disconnect_runner()
        super().closeEvent(event)
