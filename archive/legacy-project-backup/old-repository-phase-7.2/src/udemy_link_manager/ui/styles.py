"""
udemy_link_manager/ui/styles.py — Modern UI styling and theme stylesheets
=========================================================================

Provides modern, polished dark and light themes with rounded controls,
consistent spacing, and crisp readability.
"""

from __future__ import annotations

DARK_THEME_QSS = """
/* Modern Dark Theme for Udemy Link Manager */
QMainWindow, QDialog, QWidget {
    background-color: #121316;
    color: #e2e8f0;
    font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
    font-size: 13px;
}

/* Toolbars & Bars */
QToolBar {
    background-color: #1a1c23;
    border-bottom: 1px solid #2d3139;
    spacing: 8px;
    padding: 6px;
}

QStatusBar {
    background-color: #1a1c23;
    border-top: 1px solid #2d3139;
    color: #94a3b8;
    font-size: 12px;
}

/* Metric / Stat Cards */
QFrame#metricCard {
    background-color: #1a1c23;
    border: 1px solid #2d3139;
    border-radius: 8px;
    padding: 10px;
}

QLabel#metricTitle {
    color: #94a3b8;
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.5px;
}

QLabel#metricValue {
    font-size: 22px;
    font-weight: 700;
}

/* Buttons */
QPushButton {
    background-color: #262933;
    color: #f1f5f9;
    border: 1px solid #3b4252;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 500;
    min-height: 20px;
}

QPushButton:hover {
    background-color: #323744;
    border-color: #4c566a;
}

QPushButton:pressed {
    background-color: #22252e;
}

QPushButton:disabled {
    background-color: #18191f;
    color: #475569;
    border-color: #242730;
}

/* Primary Action Button */
QPushButton#primaryActionBtn {
    background-color: #4f46e5;
    color: #ffffff;
    border: 1px solid #6366f1;
    font-weight: 600;
    padding: 7px 18px;
}

QPushButton#primaryActionBtn:hover {
    background-color: #4338ca;
    border-color: #818cf8;
}

QPushButton#primaryActionBtn:pressed {
    background-color: #3730a3;
}

QPushButton#stopBtn {
    background-color: #991b1b;
    color: #ffffff;
    border: 1px solid #dc2626;
}

QPushButton#stopBtn:hover {
    background-color: #b91c1c;
}

QPushButton#pauseBtn {
    background-color: #854d0e;
    color: #ffffff;
    border: 1px solid #d97706;
}

QPushButton#pauseBtn:hover {
    background-color: #a16207;
}

/* Input Fields & ComboBoxes */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #1a1c23;
    border: 1px solid #3b4252;
    border-radius: 6px;
    color: #f8fafc;
    padding: 5px 10px;
    min-height: 20px;
}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #6366f1;
}

QComboBox::drop-down {
    border: none;
    width: 20px;
}

QComboBox QAbstractItemView {
    background-color: #1a1c23;
    color: #f8fafc;
    border: 1px solid #3b4252;
    selection-background-color: #4f46e5;
    selection-color: #ffffff;
    padding: 4px;
}

/* Table View */
QTableView {
    background-color: #14161b;
    alternate-background-color: #181a20;
    gridline-color: #242731;
    border: 1px solid #2d3139;
    border-radius: 6px;
    selection-background-color: #312e81;
    selection-color: #ffffff;
    color: #cbd5e1;
}

QTableView::item {
    padding: 6px 8px;
}

QTableView::item:selected {
    background-color: #3730a3;
    color: #ffffff;
}

QHeaderView::section {
    background-color: #1a1c23;
    color: #94a3b8;
    border: none;
    border-right: 1px solid #2d3139;
    border-bottom: 2px solid #334155;
    padding: 7px 10px;
    font-weight: 600;
    font-size: 12px;
}

QHeaderView::section:hover {
    background-color: #22252e;
    color: #f1f5f9;
}

/* Progress Bars */
QProgressBar {
    background-color: #1a1c23;
    border: 1px solid #2d3139;
    border-radius: 6px;
    text-align: center;
    color: #f1f5f9;
    font-weight: 600;
    font-size: 11px;
    height: 16px;
}

QProgressBar::chunk {
    background-color: #10b981;
    border-radius: 5px;
}

QProgressBar#batchProgress::chunk {
    background-color: #6366f1;
}

/* Scrollbars */
QScrollBar:vertical {
    background: #121316;
    width: 10px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #334155;
    min-height: 20px;
    border-radius: 5px;
}

QScrollBar::handle:vertical:hover {
    background: #475569;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QScrollBar:horizontal {
    background: #121316;
    height: 10px;
    margin: 0px;
}

QScrollBar::handle:horizontal {
    background: #334155;
    min-width: 20px;
    border-radius: 5px;
}

/* Tab & Filter Buttons */
QTabBar::tab {
    background-color: #1a1c23;
    border: 1px solid #2d3139;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 8px 16px;
    color: #94a3b8;
    font-weight: 500;
}

QTabBar::tab:selected {
    background-color: #242731;
    color: #f8fafc;
    border-top: 2px solid #6366f1;
}

/* Context Menu */
QMenu {
    background-color: #1a1c23;
    border: 1px solid #3b4252;
    border-radius: 6px;
    padding: 4px;
}

QMenu::item {
    padding: 6px 20px;
    border-radius: 4px;
    color: #e2e8f0;
}

QMenu::item:selected {
    background-color: #4f46e5;
    color: #ffffff;
}

QMenu::separator {
    height: 1px;
    background-color: #2d3139;
    margin: 4px 6px;
}

/* External File Change Banner */
QFrame#reloadBanner {
    background-color: #1e293b;
    border: 1px solid #38bdf8;
    border-radius: 8px;
    padding: 4px 8px;
}

QFrame#reloadBanner[errorState="true"] {
    background-color: #2a181c;
    border: 1px solid #ef4444;
}

QPushButton#bannerReloadBtn {
    background-color: #0284c7;
    color: #ffffff;
    border: 1px solid #38bdf8;
    font-weight: 600;
}

QPushButton#bannerReloadBtn:hover {
    background-color: #0369a1;
}
"""

LIGHT_THEME_QSS = """
/* Clean Light Theme for Udemy Link Manager */
QMainWindow, QDialog, QWidget {
    background-color: #f8fafc;
    color: #0f172a;
    font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, sans-serif;
    font-size: 13px;
}

QToolBar {
    background-color: #ffffff;
    border-bottom: 1px solid #e2e8f0;
    spacing: 8px;
    padding: 6px;
}

QStatusBar {
    background-color: #ffffff;
    border-top: 1px solid #e2e8f0;
    color: #64748b;
    font-size: 12px;
}

QFrame#metricCard {
    background-color: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 10px;
}

QLabel#metricTitle {
    color: #64748b;
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
}

QLabel#metricValue {
    font-size: 22px;
    font-weight: 700;
}

QPushButton {
    background-color: #f1f5f9;
    color: #1e293b;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    padding: 6px 14px;
    font-weight: 500;
    min-height: 20px;
}

QPushButton:hover {
    background-color: #e2e8f0;
}

QPushButton#primaryActionBtn {
    background-color: #4f46e5;
    color: #ffffff;
    border: 1px solid #4338ca;
    font-weight: 600;
    padding: 7px 18px;
}

QPushButton#primaryActionBtn:hover {
    background-color: #4338ca;
}

QPushButton#stopBtn {
    background-color: #dc2626;
    color: #ffffff;
    border: 1px solid #b91c1c;
}

QPushButton#pauseBtn {
    background-color: #d97706;
    color: #ffffff;
    border: 1px solid #b45309;
}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    color: #0f172a;
    padding: 5px 10px;
    min-height: 20px;
}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #4f46e5;
}

QTableView {
    background-color: #ffffff;
    alternate-background-color: #f8fafc;
    gridline-color: #e2e8f0;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    selection-background-color: #e0e7ff;
    selection-color: #1e1b4b;
    color: #1e293b;
}

QHeaderView::section {
    background-color: #f1f5f9;
    color: #475569;
    border: none;
    border-right: 1px solid #e2e8f0;
    border-bottom: 2px solid #cbd5e1;
    padding: 7px 10px;
    font-weight: 600;
    font-size: 12px;
}

QProgressBar {
    background-color: #e2e8f0;
    border: 1px solid #cbd5e1;
    border-radius: 6px;
    text-align: center;
    color: #1e293b;
    font-weight: 600;
    font-size: 11px;
    height: 16px;
}

QProgressBar::chunk {
    background-color: #10b981;
    border-radius: 5px;
}

/* External File Change Banner */
QFrame#reloadBanner {
    background-color: #eff6ff;
    border: 1px solid #3b82f6;
    border-radius: 8px;
    padding: 4px 8px;
}

QFrame#reloadBanner[errorState="true"] {
    background-color: #fef2f2;
    border: 1px solid #ef4444;
}

QPushButton#bannerReloadBtn {
    background-color: #2563eb;
    color: #ffffff;
    border: 1px solid #1d4ed8;
    font-weight: 600;
}

QPushButton#bannerReloadBtn:hover {
    background-color: #1d4ed8;
}
"""
