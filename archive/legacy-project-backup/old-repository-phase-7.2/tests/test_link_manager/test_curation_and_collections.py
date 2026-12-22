"""
tests/test_link_manager/test_curation_and_collections.py
=========================================================

Comprehensive unit and integration test suite for Phase 4:
- Favorites management and persistence
- Collections CRUD and item assignment
- Collection deletion safety (never deletes courses or events)
- Smart tagging normalization, merging, and search
- Course notes persistence and retrieval
- Qt Table Model curation columns and Proxy filtering
- Curation UI dialogs and MainWindow curation integration
- Strict database isolation using temporary test databases
"""

from __future__ import annotations

from pathlib import Path
from typing import List

import pytest
from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtWidgets import QApplication

from udemy_link_manager.database.tracking_db import TrackingDatabase
from udemy_link_manager.models import (
    CourseCollection,
    DashboardStats,
    EventType,
    LinkItem,
    LinkStatus,
)
from udemy_link_manager.services.batch_manager import BatchManager
from udemy_link_manager.services.browser_service import MockBrowserLauncher
from udemy_link_manager.services.link_loader import LinkLoader
from udemy_link_manager.services.tag_service import (
    format_tags,
    merge_tags,
    normalize_tag,
    parse_tags,
    remove_tags_from_string,
)
from udemy_link_manager.ui.curation_dialogs import (
    AddToCollectionDialog,
    CollectionManagerDialog,
    CollectionNameDialog,
    CourseDetailsDialog,
    CourseNotesDialog,
    TagEditorDialog,
)
from udemy_link_manager.ui.filter_proxy_model import LinkFilterProxyModel
from udemy_link_manager.ui.link_table_model import COLUMNS, LinkTableModel
from udemy_link_manager.ui.main_window import MainWindow


# Note: 'qapp' fixture is centralized in tests/test_link_manager/conftest.py


@pytest.fixture
def test_db(tmp_path: Path) -> TrackingDatabase:
    """Isolated SQLite database for every test."""
    db_path = tmp_path / "test_curation.sqlite3"
    return TrackingDatabase(db_path=db_path)


# -----------------------------------------------------------------------------
# 1. Favorites Management Tests
# -----------------------------------------------------------------------------


class TestFavoritesManagement:
    """Tests for starring, unstarring, persistence, and counts."""

    def test_favorite_single_course_persists_across_connections(self, tmp_path: Path):
        db_path = tmp_path / "fav_persist.sqlite3"
        db1 = TrackingDatabase(db_path=db_path)

        url = "https://www.udemy.com/course/python-mastery/"
        orig = "https://www.udemy.com/course/python-mastery/?couponCode=FREE100"

        # Initially 0 favorites
        assert db1.get_favorites_count() == 0

        # Star the course (unopened link upsert)
        db1.set_favorite(url, True, original_url=orig, source_file="archive.txt")
        assert db1.get_favorites_count() == 1

        curation = db1.get_course_curation(url)
        assert curation is not None
        assert curation["is_favorite"] is True

        # Reopen database with fresh connection
        db2 = TrackingDatabase(db_path=db_path)
        assert db2.get_favorites_count() == 1
        curation2 = db2.get_course_curation(url)
        assert curation2["is_favorite"] is True

        # Unstar course
        db2.set_favorite(url, False)
        assert db2.get_favorites_count() == 0
        assert db2.get_course_curation(url)["is_favorite"] is False

    def test_bulk_favorite_and_unfavorite(self, test_db: TrackingDatabase):
        urls = [f"https://www.udemy.com/course/course-{i}/" for i in range(1, 6)]
        url_map = {u: f"{u}?coupon=TEST" for u in urls}

        # Bulk star 5 courses
        count = test_db.bulk_set_favorites(urls, True, url_map=url_map)
        assert count == 5
        assert test_db.get_favorites_count() == 5

        # Bulk unstar 3 courses
        unfav_urls = urls[:3]
        count2 = test_db.bulk_set_favorites(unfav_urls, False)
        assert count2 == 3
        assert test_db.get_favorites_count() == 2

        # Verify exact remaining favorites
        assert test_db.get_course_curation(urls[0])["is_favorite"] is False
        assert test_db.get_course_curation(urls[1])["is_favorite"] is False
        assert test_db.get_course_curation(urls[2])["is_favorite"] is False
        assert test_db.get_course_curation(urls[3])["is_favorite"] is True
        assert test_db.get_course_curation(urls[4])["is_favorite"] is True

    def test_launching_favorited_course_preserves_favorite_flag(self, test_db: TrackingDatabase):
        url = "https://www.udemy.com/course/data-science/"
        test_db.set_favorite(url, True)

        # Launch the course
        test_db.record_launch_success(url, url, "test_source")

        # Must still be favorite, with open_count 1 and status launch_requested
        status = test_db.get_opened_status(url)
        assert status is not None
        assert status["is_favorite"] == 1
        assert status["open_count"] == 1
        assert status["opening_status"] == "launch_requested"
        assert status["first_opened_at"] != ""


# -----------------------------------------------------------------------------
# 2. Collections CRUD & Safety Tests
# -----------------------------------------------------------------------------


class TestCollectionsManagement:
    """Tests for creating, renaming, deleting, and populating course collections."""

    def test_collection_create_rename_and_duplicate_prevention(self, test_db: TrackingDatabase):
        # Create collection
        coll_id = test_db.create_collection("Machine Learning", "ML & AI Courses")
        assert coll_id > 0

        coll = test_db.get_collection_by_id(coll_id)
        assert coll is not None
        assert coll.name == "Machine Learning"
        assert coll.description == "ML & AI Courses"
        assert coll.item_count == 0

        # Duplicate name should raise ValueError or sqlite3.IntegrityError
        with pytest.raises(Exception):
            test_db.create_collection("Machine Learning")

        # Rename collection
        renamed = test_db.rename_collection(coll_id, "Advanced ML & AI", "Updated Desc")
        assert renamed is True

        coll_updated = test_db.get_collection_by_id(coll_id)
        assert coll_updated.name == "Advanced ML & AI"
        assert coll_updated.description == "Updated Desc"

    def test_collection_items_add_remove_and_membership(self, test_db: TrackingDatabase):
        c1 = test_db.create_collection("Frontend")
        c2 = test_db.create_collection("Backend")

        url1 = "https://www.udemy.com/course/react-complete/"
        url2 = "https://www.udemy.com/course/fastapi-modern/"
        url3 = "https://www.udemy.com/course/fullstack-guide/"

        # Add to c1
        test_db.add_items_to_collection(c1, [url1, url3])
        # Add to c2
        test_db.add_items_to_collection(c2, [url2, url3])

        items_c1 = test_db.get_collection_items(c1)
        items_c2 = test_db.get_collection_items(c2)

        assert len(items_c1) == 2
        assert url1 in items_c1 and url3 in items_c1
        assert len(items_c2) == 2
        assert url2 in items_c2 and url3 in items_c2

        # url3 belongs to both collections
        curation = test_db.get_course_curation(url3)
        coll_names = [c["name"] for c in curation["collections"]]
        assert "Frontend" in coll_names and "Backend" in coll_names

        # Duplicate add should be safely ignored
        test_db.add_to_collection(c1, url1)
        assert len(test_db.get_collection_items(c1)) == 2

        # Remove url1 from c1
        test_db.remove_from_collection(c1, url1)
        assert url1 not in test_db.get_collection_items(c1)
        assert len(test_db.get_collection_items(c1)) == 1

        # Check collection memberships map
        memberships = test_db.get_all_collection_memberships()
        assert c2 in memberships[url3]
        assert c1 in memberships[url3]

    def test_collection_deletion_never_deletes_courses_or_events(self, test_db: TrackingDatabase):
        """CRITICAL SAFETY TEST: Deleting a collection must NEVER delete course history."""
        coll_id = test_db.create_collection("Temporary Collection")
        url = "https://www.udemy.com/course/critical-course/"

        # Launch course to generate history record and event
        test_db.record_launch_success(url, url, "archive.txt")
        test_db.add_to_collection(coll_id, url)

        # Verify course exists in collection, opened_links, and url_opening_events
        assert len(test_db.get_collection_items(coll_id)) == 1
        assert test_db.get_opened_status(url) is not None
        assert len(test_db.get_opening_events(canonical_url=url)) == 1

        # Delete the collection
        deleted = test_db.delete_collection(coll_id)
        assert deleted is True

        # Collection and collection_items are gone
        assert test_db.get_collection_by_id(coll_id) is None
        assert len(test_db.get_collection_items(coll_id)) == 0

        # CRITICAL VERIFICATION: opened_links and url_opening_events are 100% INTACT
        opened_rec = test_db.get_opened_status(url)
        assert opened_rec is not None
        assert opened_rec["canonical_url"] == url
        events = test_db.get_opening_events(canonical_url=url)
        assert len(events) == 1
        assert events[0].canonical_url == url


# -----------------------------------------------------------------------------
# 3. Smart Tagging Tests
# -----------------------------------------------------------------------------


class TestSmartTagging:
    """Tests for tag normalization, parsing, merging, and database operations."""

    def test_tag_normalization_and_parsing(self):
        # Leading '#' and whitespace
        assert normalize_tag("  #python   ") == "python"
        assert normalize_tag("data   science ") == "data science"
        assert normalize_tag("") == ""

        # Comma and whitespace splitting
        tags = parse_tags("python, #web dev, python,  MACHINE LEARNING , react ")
        assert tags == ["python", "web dev", "MACHINE LEARNING", "react"]

        # Merge tags without duplicates
        merged = merge_tags("python, web dev", "#Python, Docker, KUBERNETES")
        assert merged == "python, web dev, Docker, KUBERNETES"

        # Remove tags
        removed = remove_tags_from_string("python, web dev, Docker", ["web dev", "DOCKER"])
        assert removed == "python"

    def test_f4_01_all_required_tag_examples(self):
        """Verifies all 8 required tag parsing examples from Phase 4.1 specification."""
        assert parse_tags("Python") == ["Python"]
        assert parse_tags("#Python") == ["Python"]
        assert parse_tags("Python, Docker") == ["Python", "Docker"]
        assert parse_tags("Web Dev") == ["Web Dev"]
        assert parse_tags("Machine Learning") == ["Machine Learning"]
        assert parse_tags("Machine Learning, AI") == ["Machine Learning", "AI"]
        assert parse_tags("python, PYTHON, Python") == ["python"]
        assert parse_tags("") == []
        assert parse_tags("   ") == []

    def test_f4_01_multi_word_tag_removal_and_merge(self):
        """Verifies multi-word tag removal and non-destructive merging."""
        # 1. Removal of multi-word tag
        original = "python, web dev, machine learning"
        res = remove_tags_from_string(original, ["web dev"])
        assert res == "python, machine learning"

        # Also support passing a single string tag to remove_tags_from_string
        res_str = remove_tags_from_string(original, "web dev")
        assert res_str == "python, machine learning"

        # 2. Merging new multi-word tag preserves existing tags
        merged = merge_tags("python, machine learning", "Deep Learning")
        assert merged == "python, machine learning, Deep Learning"

        # 3. Merging duplicate tag (case-insensitive) does not create duplicates
        merged_dup = merge_tags("python, machine learning", "Machine Learning")
        assert merged_dup == "python, machine learning"

    def test_f4_01_database_multi_word_tagging(self, test_db: TrackingDatabase):
        """Verifies multi-word tag persistence and bulk operations in TrackingDatabase."""
        url1 = "https://www.udemy.com/course/ml-intro/"
        url2 = "https://www.udemy.com/course/web-basics/"

        # Set multi-word tags on course 1
        test_db.update_tags(url1, "Python, Machine Learning, Web Dev")
        assert test_db.get_course_curation(url1)["tags"] == "Python, Machine Learning, Web Dev"

        # Set tags on course 2
        test_db.update_tags(url2, "HTML, CSS, Web Dev")

        # Bulk remove "Web Dev"
        test_db.remove_tags_from_courses([url1, url2], ["Web Dev"])
        assert test_db.get_course_curation(url1)["tags"] == "Python, Machine Learning"
        assert test_db.get_course_curation(url2)["tags"] == "HTML, CSS"

        # Bulk add "Deep Learning"
        test_db.add_tags_to_courses([url1, url2], "Deep Learning")
        assert test_db.get_course_curation(url1)["tags"] == "Python, Machine Learning, Deep Learning"
        assert test_db.get_course_curation(url2)["tags"] == "HTML, CSS, Deep Learning"

    def test_database_tagging_operations(self, test_db: TrackingDatabase):
        url1 = "https://www.udemy.com/course/python-course/"
        url2 = "https://www.udemy.com/course/django-course/"

        # Single course tagging with normalization
        test_db.update_tags(url1, "  #python,  backend  ")
        curation1 = test_db.get_course_curation(url1)
        assert curation1["tags"] == "python, backend"

        # Bulk add tags (merge without overwriting)
        test_db.add_tags_to_courses([url1, url2], "web, python")

        assert test_db.get_course_curation(url1)["tags"] == "python, backend, web"
        assert test_db.get_course_curation(url2)["tags"] == "web, python"

        # Distinct tags aggregate
        distinct = test_db.get_all_distinct_tags()
        tag_dict = dict(distinct)
        assert tag_dict["python"] == 2
        assert tag_dict["web"] == 2
        assert tag_dict["backend"] == 1

        # Bulk remove tags
        test_db.remove_tags_from_courses([url1, url2], ["web"])
        assert "web" not in test_db.get_course_curation(url1)["tags"]
        assert "web" not in test_db.get_course_curation(url2)["tags"]


# -----------------------------------------------------------------------------
# 4. Course Notes Tests
# -----------------------------------------------------------------------------


class TestCourseNotes:
    """Tests for notes updating, persistence, and safe handling of empty notes."""

    def test_notes_persistence_and_clearing(self, test_db: TrackingDatabase):
        url = "https://www.udemy.com/course/algorithms-mastery/"

        # Update notes on unopened link
        test_db.update_notes(url, "Crucial chapters: Graph Algorithms, Dynamic Programming.")
        curation = test_db.get_course_curation(url)
        assert curation["notes"] == "Crucial chapters: Graph Algorithms, Dynamic Programming."

        # Clear notes
        test_db.update_notes(url, "")
        curation_cleared = test_db.get_course_curation(url)
        assert curation_cleared["notes"] == ""


# -----------------------------------------------------------------------------
# 5. Link Loader & Models Integration
# -----------------------------------------------------------------------------


class TestLoaderAndModelsCuration:
    """Tests for LinkLoader loading curation flags and Qt Models display/filtering."""

    def test_link_loader_loads_favorites_tags_notes(self, tmp_path: Path):
        db_path = tmp_path / "loader_test.sqlite3"
        db = TrackingDatabase(db_path=db_path)

        url1 = "https://www.udemy.com/course/course-1/"
        url2 = "https://www.udemy.com/course/course-2/"

        # Pre-seed curation data
        db.set_favorite(url1, True)
        db.update_tags(url1, "Python, Master")
        db.update_notes(url1, "Recommended by colleague")

        # Create dummy archive file
        archive_file = tmp_path / "test_archive.txt"
        archive_file.write_text(f"{url1}\n{url2}\n", encoding="utf-8")

        loader = LinkLoader(db)
        items, stats = loader.load_from_path(archive_file)

        assert len(items) == 2
        assert stats.favorites == 1

        it1 = items[0]
        assert it1.canonical_url == url1
        assert it1.is_favorite is True
        assert it1.tags == "Python, Master"
        assert it1.notes == "Recommended by colleague"

        it2 = items[1]
        assert it2.canonical_url == url2
        assert it2.is_favorite is False
        assert it2.tags == ""
        assert it2.notes == ""

    def test_table_model_curation_columns(self, qapp):
        items = [
            LinkItem(
                index=1,
                original_url="https://www.udemy.com/course/c1/?coupon=C1",
                canonical_url="https://www.udemy.com/course/c1/",
                course_slug="c1",
                coupon_code="C1",
                status=LinkStatus.REMAINING,
                source="archive",
                is_favorite=True,
                tags="Dev, Web",
                notes="Chapter 1 done",
            ),
            LinkItem(
                index=2,
                original_url="https://www.udemy.com/course/c2/",
                canonical_url="https://www.udemy.com/course/c2/",
                course_slug="c2",
                coupon_code=None,
                status=LinkStatus.OPENED,
                source="archive",
                is_favorite=False,
                tags="",
                notes="",
            ),
        ]

        model = LinkTableModel()
        model.set_items(items)

        # Col 6: Notes
        assert model.data(model.index(0, 6), Qt.DisplayRole) == "Chapter 1 done"
        assert model.data(model.index(1, 6), Qt.DisplayRole) == ""

        # Col 7: Favorite Star
        assert model.data(model.index(0, 7), Qt.DisplayRole) == "⭐"
        assert model.data(model.index(1, 7), Qt.DisplayRole) == ""

        # Col 8: Tags
        assert model.data(model.index(0, 8), Qt.DisplayRole) == "Dev, Web"
        assert model.data(model.index(1, 8), Qt.DisplayRole) == ""

    def test_filter_proxy_curation_and_search(self, qapp):
        items = [
            LinkItem(
                index=1,
                original_url="https://www.udemy.com/course/python-zero-to-hero/",
                canonical_url="https://www.udemy.com/course/python-zero-to-hero/",
                course_slug="python-zero-to-hero",
                coupon_code="FREE1",
                status=LinkStatus.REMAINING,
                source="archive",
                is_favorite=True,
                tags="Python, Beginner",
                notes="Highly rated",
            ),
            LinkItem(
                index=2,
                original_url="https://www.udemy.com/course/rust-systems/",
                canonical_url="https://www.udemy.com/course/rust-systems/",
                course_slug="rust-systems",
                coupon_code="FREE2",
                status=LinkStatus.OPENED,
                source="archive",
                is_favorite=False,
                tags="Rust, Systems",
                notes="Memory safety",
            ),
        ]

        model = LinkTableModel()
        model.set_items(items)

        proxy = LinkFilterProxyModel()
        proxy.setSourceModel(model)

        assert proxy.rowCount() == 2

        # 1. Favorite filter
        proxy.set_favorite_filter(True)
        assert proxy.rowCount() == 1
        assert proxy.data(proxy.index(0, 1), Qt.DisplayRole) == "Python Zero To Hero"

        proxy.set_favorite_filter(False)
        assert proxy.rowCount() == 2

        # 2. Collection filter
        proxy.set_collection_filter({"https://www.udemy.com/course/rust-systems/"})
        assert proxy.rowCount() == 1
        assert proxy.data(proxy.index(0, 1), Qt.DisplayRole) == "Rust Systems"

        proxy.set_collection_filter(None)
        assert proxy.rowCount() == 2

        # 3. Tag filter
        proxy.set_tag_filter("beginner")
        assert proxy.rowCount() == 1
        proxy.set_tag_filter(None)
        assert proxy.rowCount() == 2

        # 4. Search query by tags
        proxy.set_search_text("systems")
        assert proxy.rowCount() == 1
        assert proxy.data(proxy.index(0, 1), Qt.DisplayRole) == "Rust Systems"

        # 5. Search query by notes
        proxy.set_search_text("highly rated")
        assert proxy.rowCount() == 1
        assert proxy.data(proxy.index(0, 1), Qt.DisplayRole) == "Python Zero To Hero"

        # Clear filters
        proxy.clear_all_filters()
        assert proxy.rowCount() == 2


# -----------------------------------------------------------------------------
# 6. UI Dialogs & MainWindow Integration Tests
# -----------------------------------------------------------------------------


class TestCurationUIDialogsAndMainWindow:
    """Headless tests for curation dialogs and MainWindow curation actions."""

    def test_collection_manager_dialog_headless(self, qapp, test_db: TrackingDatabase, monkeypatch):
        test_db.create_collection("Design Patterns", "Software Architecture")

        dlg = CollectionManagerDialog(test_db)
        assert dlg.table.rowCount() == 1
        assert dlg.table.item(0, 1).text() == "Design Patterns"

        # Test safe delete via mock question
        from PySide6.QtWidgets import QMessageBox
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)

        dlg.table.selectRow(0)
        dlg._delete_collection()

        assert dlg.table.rowCount() == 0
        assert len(test_db.get_collections()) == 0
        dlg.close()

    def test_tag_editor_dialog_single_and_bulk(self, qapp, test_db: TrackingDatabase):
        item1 = LinkItem(
            index=1,
            original_url="https://www.udemy.com/course/c1/",
            canonical_url="https://www.udemy.com/course/c1/",
            course_slug="c1",
            coupon_code=None,
            status=LinkStatus.REMAINING,
            source="test",
            tags="initial",
        )
        item2 = LinkItem(
            index=2,
            original_url="https://www.udemy.com/course/c2/",
            canonical_url="https://www.udemy.com/course/c2/",
            course_slug="c2",
            coupon_code=None,
            status=LinkStatus.REMAINING,
            source="test",
            tags="",
        )

        # Bulk tag append
        dlg = TagEditorDialog(test_db, [item1, item2])
        dlg.edit_tags.setText("NewTag")
        dlg.rb_append.setChecked(True)
        dlg._apply()

        assert "newtag" in item1.tags.lower() and "initial" in item1.tags.lower()
        assert "newtag" in item2.tags.lower()
        dlg.close()

    def test_main_window_curation_integration(self, qapp, tmp_path: Path):
        """Test curation actions and controls on MainWindow with temporary database."""
        db_path = tmp_path / "mw_curation.sqlite3"
        db = TrackingDatabase(db_path=db_path)
        launcher = MockBrowserLauncher()

        win = MainWindow(db=db, launcher=launcher)
        win.show()
        qapp.processEvents()

        # Seed items into table
        items = [
            LinkItem(
                index=1,
                original_url="https://www.udemy.com/course/vue-guide/",
                canonical_url="https://www.udemy.com/course/vue-guide/",
                course_slug="vue-guide",
                coupon_code="FREE",
                status=LinkStatus.REMAINING,
                source="test",
            ),
            LinkItem(
                index=2,
                original_url="https://www.udemy.com/course/angular-deep-dive/",
                canonical_url="https://www.udemy.com/course/angular-deep-dive/",
                course_slug="angular-deep-dive",
                coupon_code=None,
                status=LinkStatus.REMAINING,
                source="test",
            ),
        ]
        stats = DashboardStats(total_valid=2, remaining=2)
        win.table_model.set_items(items)
        win.batch_manager.set_items(items, stats)
        win.dashboard.update_stats(stats)
        win._populate_filter_dropdowns()

        assert win.combo_filter_collection is not None
        assert win.combo_filter_tag is not None
        assert win.btn_filter_favorites is not None

        # Test toggle favorite on item 0
        win._toggle_favorite_for_item(items[0], 0)
        assert items[0].is_favorite is True
        assert win.batch_manager.stats.favorites == 1

        # Test Favorite Filter button
        win.btn_filter_favorites.setChecked(True)
        win._on_favorite_filter_clicked()
        assert win.proxy_model.rowCount() == 1
        assert win.proxy_model.data(win.proxy_model.index(0, 1), Qt.DisplayRole) == "Vue Guide"

        win.btn_filter_favorites.setChecked(False)
        win._on_favorite_filter_clicked()
        assert win.proxy_model.rowCount() == 2

        win.close()
