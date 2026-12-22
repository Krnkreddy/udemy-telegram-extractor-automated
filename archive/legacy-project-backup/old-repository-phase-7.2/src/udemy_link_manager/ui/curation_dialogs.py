"""
udemy_link_manager/ui/curation_dialogs.py — Course Curation & Collection Dialogs
================================================================================

Provides UI dialogs for:
- Collection Manager (Create, Rename, Delete collections safely without losing courses)
- Add to Collection (Single & Bulk assignment)
- Smart Tag Editor (Single & Bulk tag addition/removal/replacement)
- Course Notes Editor
- Full Course Details & History Inspector
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Set

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.models import CourseCollection, LinkItem
from udemy_link_manager.services.tag_service import (
    format_tags,
    merge_tags,
    normalize_tag,
    parse_tags,
    remove_tags_from_string,
)


class CollectionManagerDialog(QDialog):
    """
    Dialog to manage user collections: create, rename, and delete collections.
    Guarantees that deleting a collection NEVER deletes courses from opened_links or events.
    """

    collections_changed = Signal()

    def __init__(self, db: TrackingDatabase, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Manage Course Collections")
        self.setMinimumSize(600, 420)
        self._init_ui()
        self._refresh_collections()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        header = QLabel("Course Collections")
        header.setStyleSheet("font-size: 16px; font-weight: 700; color: #f8fafc;")
        layout.addWidget(header)

        desc = QLabel(
            "Organize course links into custom collections. Deleting a collection only removes "
            "the collection folder and will NEVER delete your course history or tracking records."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #94a3b8; font-size: 12px;")
        layout.addWidget(desc)

        # Collections Table
        self.table = QTableWidget(self)
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(["ID", "Collection Name", "Courses", "Description"])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header_view = self.table.horizontalHeader()
        header_view.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header_view.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header_view.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header_view.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self.table, stretch=1)

        # Action Buttons
        btn_bar = QHBoxLayout()
        btn_bar.setSpacing(8)

        self.btn_create = QPushButton("+ New Collection")
        self.btn_create.setObjectName("primaryActionBtn")
        self.btn_create.clicked.connect(self._create_collection)
        btn_bar.addWidget(self.btn_create)

        self.btn_rename = QPushButton("Rename...")
        self.btn_rename.setEnabled(False)
        self.btn_rename.clicked.connect(self._rename_collection)
        btn_bar.addWidget(self.btn_rename)

        self.btn_delete = QPushButton("Delete Collection")
        self.btn_delete.setEnabled(False)
        self.btn_delete.setStyleSheet("color: #f87171;")
        self.btn_delete.clicked.connect(self._delete_collection)
        btn_bar.addWidget(self.btn_delete)

        btn_bar.addStretch()

        self.btn_close = QPushButton("Close")
        self.btn_close.clicked.connect(self.accept)
        btn_bar.addWidget(self.btn_close)

        layout.addLayout(btn_bar)

    def _refresh_collections(self) -> None:
        collections = self.db.get_collections()
        self.table.setRowCount(len(collections))
        for row, coll in enumerate(collections):
            id_item = QTableWidgetItem(str(coll.id))
            id_item.setTextAlignment(Qt.AlignCenter)
            id_item.setData(Qt.UserRole, coll)

            name_item = QTableWidgetItem(coll.name)
            count_item = QTableWidgetItem(f"{coll.item_count:,} courses")
            count_item.setTextAlignment(Qt.AlignCenter)

            desc_item = QTableWidgetItem(coll.description or "")

            self.table.setItem(row, 0, id_item)
            self.table.setItem(row, 1, name_item)
            self.table.setItem(row, 2, count_item)
            self.table.setItem(row, 3, desc_item)

        self._on_selection_changed()

    def _on_selection_changed(self) -> None:
        has_sel = len(self.table.selectedItems()) > 0
        self.btn_rename.setEnabled(has_sel)
        self.btn_delete.setEnabled(has_sel)

    def _get_selected_collection(self) -> Optional[CourseCollection]:
        selected_rows = self.table.selectionModel().selectedRows()
        if not selected_rows:
            return None
        row = selected_rows[0].row()
        item = self.table.item(row, 0)
        return item.data(Qt.UserRole) if item else None

    def _create_collection(self) -> None:
        dlg = CollectionNameDialog("Create Collection", parent=self)
        if dlg.exec() == QDialog.Accepted:
            name, desc = dlg.get_values()
            try:
                self.db.create_collection(name=name, description=desc)
                self._refresh_collections()
                self.collections_changed.emit()
            except Exception as exc:
                QMessageBox.warning(self, "Error", f"Failed to create collection:\n{exc}")

    def _rename_collection(self) -> None:
        coll = self._get_selected_collection()
        if not coll:
            return
        dlg = CollectionNameDialog("Rename Collection", initial_name=coll.name, initial_desc=coll.description or "", parent=self)
        if dlg.exec() == QDialog.Accepted:
            name, desc = dlg.get_values()
            try:
                self.db.rename_collection(coll.id, name, desc)
                self._refresh_collections()
                self.collections_changed.emit()
            except Exception as exc:
                QMessageBox.warning(self, "Error", f"Failed to rename collection:\n{exc}")

    def _delete_collection(self) -> None:
        coll = self._get_selected_collection()
        if not coll:
            return
        reply = QMessageBox.question(
            self,
            "Confirm Delete Collection",
            f"Are you sure you want to delete the collection '{coll.name}'?\n\n"
            f"This collection contains {coll.item_count} courses.\n\n"
            "NOTE: This will only remove the collection folder. All course links, "
            "tracking history, notes, and events will be 100% PRESERVED.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.db.delete_collection(coll.id)
            self._refresh_collections()
            self.collections_changed.emit()


class CollectionNameDialog(QDialog):
    """Simple modal to prompt for collection name and description."""

    def __init__(
        self,
        title: str,
        initial_name: str = "",
        initial_desc: str = "",
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        form = QFormLayout()
        self.edit_name = QLineEdit(initial_name)
        self.edit_name.setPlaceholderText("e.g. Python Mastercourses, Web Dev")
        form.addRow("Collection Name*:", self.edit_name)

        self.edit_desc = QLineEdit(initial_desc)
        self.edit_desc.setPlaceholderText("Optional description")
        form.addRow("Description:", self.edit_desc)
        layout.addLayout(form)

        btn_box = QHBoxLayout()
        btn_box.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Save")
        btn_save.setObjectName("primaryActionBtn")
        btn_save.clicked.connect(self._validate_and_accept)
        btn_box.addWidget(btn_cancel)
        btn_box.addWidget(btn_save)
        layout.addLayout(btn_box)

    def _validate_and_accept(self) -> None:
        if not self.edit_name.text().strip():
            QMessageBox.warning(self, "Validation Error", "Collection name cannot be empty.")
            return
        self.accept()

    def get_values(self) -> tuple[str, str]:
        return self.edit_name.text().strip(), self.edit_desc.text().strip()


class AddToCollectionDialog(QDialog):
    """Dialog to assign selected course(s) to a collection."""

    def __init__(
        self,
        db: TrackingDatabase,
        canonical_urls: List[str],
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.db = db
        self.canonical_urls = canonical_urls
        self.setWindowTitle("Add Courses to Collection")
        self.setMinimumWidth(420)
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(16, 16, 16, 16)

        count = len(self.canonical_urls)
        header = QLabel(f"Add {count:,} course{'s' if count != 1 else ''} to a Collection")
        header.setStyleSheet("font-size: 14px; font-weight: 700; color: #f8fafc;")
        layout.addWidget(header)

        form = QFormLayout()
        self.combo_collections = QComboBox()
        self._populate_collections()
        form.addRow("Select Collection:", self.combo_collections)
        layout.addLayout(form)

        btn_new_coll = QPushButton("+ Create New Collection...")
        btn_new_coll.clicked.connect(self._create_new_collection)
        layout.addWidget(btn_new_coll)

        btn_box = QHBoxLayout()
        btn_box.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        self.btn_apply = QPushButton(f"Add to Collection ({count:,})")
        self.btn_apply.setObjectName("primaryActionBtn")
        self.btn_apply.clicked.connect(self._apply)
        btn_box.addWidget(btn_cancel)
        btn_box.addWidget(self.btn_apply)
        layout.addLayout(btn_box)

    def _populate_collections(self) -> None:
        self.combo_collections.clear()
        collections = self.db.get_collections()
        for coll in collections:
            self.combo_collections.addItem(f"{coll.name} ({coll.item_count} items)", coll.id)
        if not collections:
            self.combo_collections.addItem("(No collections available)", None)
            if hasattr(self, "btn_apply"):
                self.btn_apply.setEnabled(False)
        else:
            if hasattr(self, "btn_apply"):
                self.btn_apply.setEnabled(True)

    def _create_new_collection(self) -> None:
        dlg = CollectionNameDialog("Create New Collection", parent=self)
        if dlg.exec() == QDialog.Accepted:
            name, desc = dlg.get_values()
            try:
                coll_id = self.db.create_collection(name=name, description=desc)
                self._populate_collections()
                # Select newly created collection
                idx = self.combo_collections.findData(coll_id)
                if idx >= 0:
                    self.combo_collections.setCurrentIndex(idx)
            except Exception as exc:
                QMessageBox.warning(self, "Error", f"Could not create collection:\n{exc}")

    def _apply(self) -> None:
        coll_id = self.combo_collections.currentData()
        if not coll_id:
            QMessageBox.warning(self, "Error", "Please select a valid collection.")
            return
        added = self.db.add_items_to_collection(coll_id, self.canonical_urls)
        QMessageBox.information(
            self,
            "Success",
            f"Successfully added {added:,} courses to the collection.",
        )
        self.accept()


class TagEditorDialog(QDialog):
    """
    Dialog to manage tags for single or multi-selected courses.
    Supports Append (merge without overwriting), Remove, and Set modes.
    """

    def __init__(
        self,
        db: TrackingDatabase,
        items: List[LinkItem],
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.db = db
        self.items = items
        self.is_bulk = len(items) > 1
        self.setWindowTitle(f"Edit Tags ({len(items)} course{'s' if len(items) > 1 else ''})")
        self.setMinimumWidth(460)
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        count = len(self.items)
        if not self.is_bulk:
            item = self.items[0]
            header = QLabel(f"Tags for: <b>{item.display_name}</b>")
            header.setWordWrap(True)
            layout.addWidget(header)
        else:
            header = QLabel(f"Bulk Tagging for <b>{count:,} courses</b>")
            layout.addWidget(header)

        # Mode selection for bulk operations
        if self.is_bulk:
            mode_group = QGroupBox("Tagging Action")
            mode_layout = QVBoxLayout(mode_group)
            self.rb_append = QRadioButton("Add / Append tags (preserves existing tags on courses)")
            self.rb_append.setChecked(True)
            self.rb_remove = QRadioButton("Remove specific tags from selected courses")
            self.rb_replace = QRadioButton("Replace all existing tags on selected courses")
            mode_layout.addWidget(self.rb_append)
            mode_layout.addWidget(self.rb_remove)
            mode_layout.addWidget(self.rb_replace)
            layout.addWidget(mode_group)

        # Tag input
        input_label = QLabel("Tags (comma-separated):")
        layout.addWidget(input_label)

        initial_tags = self.items[0].tags if not self.is_bulk else ""
        self.edit_tags = QLineEdit(initial_tags)
        self.edit_tags.setPlaceholderText("e.g. Python, Machine Learning, Web, Free")
        layout.addWidget(self.edit_tags)

        # Suggested tags chips/buttons
        distinct_tags = self.db.get_all_distinct_tags()
        if distinct_tags:
            sugg_label = QLabel("Existing tags (click to add):")
            sugg_label.setStyleSheet("color: #94a3b8; font-size: 11px;")
            layout.addWidget(sugg_label)

            sugg_layout = QHBoxLayout()
            sugg_layout.setSpacing(6)
            for tag, occurrences in distinct_tags[:8]:  # Show top 8
                btn_chip = QPushButton(f"#{tag} ({occurrences})")
                btn_chip.setStyleSheet(
                    "padding: 2px 8px; font-size: 11px; background-color: #1e222d; border-radius: 4px;"
                )
                btn_chip.clicked.connect(lambda _, t=tag: self._append_tag_to_input(t))
                sugg_layout.addWidget(btn_chip)
            sugg_layout.addStretch()
            layout.addLayout(sugg_layout)

        # Buttons
        btn_box = QHBoxLayout()
        btn_box.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_apply = QPushButton("Apply Tags")
        btn_apply.setObjectName("primaryActionBtn")
        btn_apply.clicked.connect(self._apply)
        btn_box.addWidget(btn_cancel)
        btn_box.addWidget(btn_apply)
        layout.addLayout(btn_box)

    def _append_tag_to_input(self, tag: str) -> None:
        curr = self.edit_tags.text()
        merged = merge_tags(curr, tag)
        self.edit_tags.setText(merged)

    def _apply(self) -> None:
        tag_str = self.edit_tags.text().strip()
        canonical_urls = [it.canonical_url for it in self.items]
        url_map = {it.canonical_url: it.original_url for it in self.items}

        if not self.is_bulk:
            # Single course: update exact tags
            self.db.update_tags(
                canonical_urls[0],
                tag_str,
                original_url=self.items[0].original_url,
                source_file=self.items[0].source,
            )
            self.items[0].tags = format_tags(parse_tags(tag_str))
        else:
            if self.rb_append.isChecked():
                self.db.add_tags_to_courses(canonical_urls, tag_str, url_map=url_map)
                for it in self.items:
                    it.tags = merge_tags(it.tags, tag_str)
            elif self.rb_remove.isChecked():
                self.db.remove_tags_from_courses(canonical_urls, tag_str)
                for it in self.items:
                    it.tags = remove_tags_from_string(it.tags, tag_str)
            elif self.rb_replace.isChecked():
                for it in self.items:
                    self.db.update_tags(
                        it.canonical_url,
                        tag_str,
                        original_url=it.original_url,
                        source_file=it.source,
                    )
                    it.tags = format_tags(parse_tags(tag_str))

        self.accept()


class CourseNotesDialog(QDialog):
    """Dialog to view and edit notes for a single course link."""

    def __init__(
        self,
        db: TrackingDatabase,
        item: LinkItem,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.db = db
        self.item = item
        self.setWindowTitle(f"Course Notes — {item.display_name}")
        self.setMinimumSize(500, 360)
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        title = QLabel(f"<b>{self.item.display_name}</b>")
        title.setStyleSheet("font-size: 14px; color: #f8fafc;")
        layout.addWidget(title)

        url_lbl = QLabel(self.item.original_url)
        url_lbl.setWordWrap(True)
        url_lbl.setStyleSheet("color: #64748b; font-size: 11px;")
        layout.addWidget(url_lbl)

        notes_lbl = QLabel("Personal Notes / Curriculum Highlights:")
        layout.addWidget(notes_lbl)

        self.edit_notes = QTextEdit()
        self.edit_notes.setPlainText(self.item.notes)
        self.edit_notes.setPlaceholderText("Enter notes, prerequisites, key chapters, or reminders...")
        layout.addWidget(self.edit_notes, stretch=1)

        btn_box = QHBoxLayout()
        btn_box.addStretch()
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_save = QPushButton("Save Notes")
        btn_save.setObjectName("primaryActionBtn")
        btn_save.clicked.connect(self._save)
        btn_box.addWidget(btn_cancel)
        btn_box.addWidget(btn_save)
        layout.addLayout(btn_box)

    def _save(self) -> None:
        new_notes = self.edit_notes.toPlainText().strip()
        self.db.update_notes(
            self.item.canonical_url,
            new_notes,
            original_url=self.item.original_url,
            source_file=self.item.source,
        )
        self.item.notes = new_notes
        self.accept()


class CourseDetailsDialog(QDialog):
    """
    Comprehensive Course Details & Inspector Dialog.
    Displays:
    - Course metadata (Title, Slug, Coupon, Original URL, Canonical URL)
    - Tracking history (Status, First Opened, Last Opened, Launch count, Errors)
    - Favorites toggle
    - Associated collections (with one-click add/remove)
    - Tags (editable)
    - Notes (editable)
    - Granular URL opening events timeline
    """

    data_updated = Signal()

    def __init__(
        self,
        db: TrackingDatabase,
        item: LinkItem,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.db = db
        self.item = item
        self.setWindowTitle(f"Course Details: {item.display_name}")
        self.setMinimumSize(680, 560)
        self._init_ui()
        self._load_curation_and_events()

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(18, 18, 18, 18)

        # Header with Favorite Star
        header_layout = QHBoxLayout()
        self.btn_fav_star = QPushButton("⭐ Starred" if self.item.is_favorite else "☆ Star Course")
        self.btn_fav_star.setStyleSheet(
            "font-weight: 700; color: #f59e0b;" if self.item.is_favorite else "color: #94a3b8;"
        )
        self.btn_fav_star.clicked.connect(self._toggle_favorite)

        title = QLabel(f"<b>{self.item.display_name}</b>")
        title.setStyleSheet("font-size: 16px; color: #f8fafc;")
        title.setWordWrap(True)

        header_layout.addWidget(title, stretch=1)
        header_layout.addWidget(self.btn_fav_star)
        layout.addLayout(header_layout)

        # Meta Form
        meta_form = QFormLayout()
        meta_form.addRow("Original URL:", QLabel(self.item.original_url))
        meta_form.addRow("Canonical URL:", QLabel(self.item.canonical_url))
        meta_form.addRow("Coupon Code:", QLabel(self.item.coupon_code or "(None)"))
        meta_form.addRow("Status:", QLabel(self.item.status.value.capitalize()))
        meta_form.addRow("Source File:", QLabel(self.item.source))
        meta_form.addRow("First Opened:", QLabel(self.item.first_opened_at or "Never"))
        meta_form.addRow("Last Opened:", QLabel(self.item.last_opened_at or "Never"))
        if self.item.error_message:
            err_lbl = QLabel(self.item.error_message)
            err_lbl.setStyleSheet("color: #f87171;")
            meta_form.addRow("Last Error:", err_lbl)
        layout.addLayout(meta_form)

        # Collections row
        coll_layout = QHBoxLayout()
        coll_layout.addWidget(QLabel("Collections:"))
        self.lbl_collections = QLabel("(None)")
        self.lbl_collections.setStyleSheet("color: #38bdf8;")
        coll_layout.addWidget(self.lbl_collections, stretch=1)
        self.btn_manage_coll = QPushButton("Add to Collection...")
        self.btn_manage_coll.clicked.connect(self._add_to_collection)
        coll_layout.addWidget(self.btn_manage_coll)
        layout.addLayout(coll_layout)

        # Tags Row
        tags_layout = QHBoxLayout()
        tags_layout.addWidget(QLabel("Tags:"))
        self.edit_tags = QLineEdit(self.item.tags)
        self.edit_tags.setPlaceholderText("Comma-separated tags")
        tags_layout.addWidget(self.edit_tags, stretch=1)
        self.btn_save_tags = QPushButton("Save Tags")
        self.btn_save_tags.clicked.connect(self._save_tags)
        tags_layout.addWidget(self.btn_save_tags)
        layout.addLayout(tags_layout)

        # Notes Row
        layout.addWidget(QLabel("Notes:"))
        self.edit_notes = QTextEdit()
        self.edit_notes.setPlainText(self.item.notes)
        self.edit_notes.setMaximumHeight(90)
        self.edit_notes.setPlaceholderText("Enter notes...")
        layout.addWidget(self.edit_notes)

        # Events Table
        layout.addWidget(QLabel("Granular Opening Events:"))
        self.events_table = QTableWidget(self)
        self.events_table.setColumnCount(4)
        self.events_table.setHorizontalHeaderLabels(["Timestamp (UTC)", "Event Type", "Status", "Error / Metadata"])
        self.events_table.setAlternatingRowColors(True)
        self.events_table.verticalHeader().setVisible(False)
        self.events_table.setMaximumHeight(120)
        h = self.events_table.horizontalHeader()
        h.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.Stretch)
        layout.addWidget(self.events_table)

        # Bottom Bar
        btn_bar = QHBoxLayout()
        btn_bar.addStretch()
        btn_save_all = QPushButton("Save All & Close")
        btn_save_all.setObjectName("primaryActionBtn")
        btn_save_all.clicked.connect(self._save_all_and_close)
        btn_bar.addWidget(btn_save_all)
        layout.addLayout(btn_bar)

    def _load_curation_and_events(self) -> None:
        curation = self.db.get_course_curation(self.item.canonical_url)
        if curation:
            colls = curation.get("collections", [])
            if colls:
                self.lbl_collections.setText(", ".join(c["name"] for c in colls))
            else:
                self.lbl_collections.setText("(None)")

        # Load granular events
        with self.db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT opened_at, event_type, status, error_message, metadata_json
                FROM url_opening_events
                WHERE canonical_url = ?
                ORDER BY opened_at DESC;
                """,
                (self.item.canonical_url,),
            ).fetchall()
            self.events_table.setRowCount(len(rows))
            for i, r in enumerate(rows):
                time_str = r["opened_at"].replace("T", " ")[:19]
                self.events_table.setItem(i, 0, QTableWidgetItem(time_str))
                self.events_table.setItem(i, 1, QTableWidgetItem(r["event_type"]))
                self.events_table.setItem(i, 2, QTableWidgetItem(r["status"]))
                extra = r["error_message"] or r["metadata_json"] or ""
                self.events_table.setItem(i, 3, QTableWidgetItem(extra))

    def _toggle_favorite(self) -> None:
        new_fav = not self.item.is_favorite
        self.db.set_favorite(
            self.item.canonical_url,
            new_fav,
            original_url=self.item.original_url,
            source_file=self.item.source,
        )
        self.item.is_favorite = new_fav
        self.btn_fav_star.setText("⭐ Starred" if new_fav else "☆ Star Course")
        self.btn_fav_star.setStyleSheet(
            "font-weight: 700; color: #f59e0b;" if new_fav else "color: #94a3b8;"
        )
        self.data_updated.emit()

    def _save_tags(self) -> None:
        tags_str = self.edit_tags.text().strip()
        self.db.update_tags(
            self.item.canonical_url,
            tags_str,
            original_url=self.item.original_url,
            source_file=self.item.source,
        )
        self.item.tags = format_tags(parse_tags(tags_str))
        self.edit_tags.setText(self.item.tags)
        self.data_updated.emit()

    def _add_to_collection(self) -> None:
        dlg = AddToCollectionDialog(self.db, [self.item.canonical_url], parent=self)
        if dlg.exec() == QDialog.Accepted:
            self._load_curation_and_events()
            self.data_updated.emit()

    def _save_all_and_close(self) -> None:
        self._save_tags()
        notes_str = self.edit_notes.toPlainText().strip()
        self.db.update_notes(
            self.item.canonical_url,
            notes_str,
            original_url=self.item.original_url,
            source_file=self.item.source,
        )
        self.item.notes = notes_str
        self.data_updated.emit()
        self.accept()
