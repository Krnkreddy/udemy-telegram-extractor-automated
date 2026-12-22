"""
udemy_link_manager/ui/dashboard_widget.py — Main Dashboard & Metrics Cards
==========================================================================

Displays top-level aggregate statistics cards and a prominent progress bar
reflecting real-time changes in link states.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from udemy_link_manager.models import DashboardStats


class MetricCard(QFrame):
    """A card widget displaying a metric title and large value."""

    def __init__(
        self,
        title: str,
        initial_value: str = "0",
        value_color: str = "#f8fafc",
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("metricCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("metricTitle")

        self.value_label = QLabel(initial_value)
        self.value_label.setObjectName("metricValue")
        self.value_label.setStyleSheet(f"color: {value_color}; font-size: 22px; font-weight: 700;")

        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)

    def set_value(self, value: int | str) -> None:
        if isinstance(value, int):
            self.value_label.setText(f"{value:,}")
        else:
            self.value_label.setText(str(value))


class DashboardWidget(QWidget):
    """Aggregate dashboard displaying top statistics and progress bar."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 8)
        main_layout.setSpacing(10)

        # Cards horizontal row
        cards_layout = QHBoxLayout()
        cards_layout.setSpacing(10)

        self.card_total = MetricCard("Total Links", "0", value_color="#38bdf8")
        self.card_opened = MetricCard("Opened", "0", value_color="#10b981")
        self.card_remaining = MetricCard("Remaining", "0", value_color="#818cf8")
        self.card_favorites = MetricCard("Favorites", "0", value_color="#fbbf24")
        self.card_skipped = MetricCard("Skipped", "0", value_color="#f59e0b")
        self.card_failed = MetricCard("Failed", "0", value_color="#f87171")
        self.card_invalid = MetricCard("Invalid / Dups", "0", value_color="#94a3b8")

        cards_layout.addWidget(self.card_total)
        cards_layout.addWidget(self.card_opened)
        cards_layout.addWidget(self.card_remaining)
        cards_layout.addWidget(self.card_favorites)
        cards_layout.addWidget(self.card_skipped)
        cards_layout.addWidget(self.card_failed)
        cards_layout.addWidget(self.card_invalid)

        main_layout.addLayout(cards_layout)

        # Progress bar section
        progress_layout = QVBoxLayout()
        progress_layout.setSpacing(4)

        self.progress_label = QLabel("Progress: 0.0% (0 / 0 Opened)")
        self.progress_label.setStyleSheet("color: #94a3b8; font-size: 12px; font-weight: 500;")

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%p%")

        progress_layout.addWidget(self.progress_label)
        progress_layout.addWidget(self.progress_bar)

        main_layout.addLayout(progress_layout)

    def update_stats(self, stats: DashboardStats) -> None:
        """Refresh all card values and the progress bar immediately."""
        self.card_total.set_value(stats.total_valid)
        self.card_opened.set_value(stats.opened)
        self.card_remaining.set_value(stats.remaining)
        self.card_favorites.set_value(getattr(stats, "favorites", 0))
        self.card_skipped.set_value(stats.skipped)
        self.card_failed.set_value(stats.failed)
        self.card_invalid.set_value(stats.invalid + stats.duplicates)

        pct = stats.progress_percentage
        self.progress_bar.setValue(int(pct))

        total_trackable = stats.opened + stats.remaining + stats.skipped + stats.failed
        self.progress_label.setText(
            f"Progress: {pct:.1f}% ({stats.opened:,} / {total_trackable:,} Opened)"
        )
