# LINK MANAGER — PHASE 6.2: NUMERIC SORTING & BULK UNSKIP REPORT

**Project:** Udemy & Telegram — Link Manager (`<REPO_ROOT>`)  
**Milestone:** Phase 6.2 (CAND-03 + CAND-04)  
**Predecessor:** Phase 6.1.4 — PASS  
**Environment:** Windows / Python 3.12.10 / PySide6 / pytest 9.2.0  
**Repository VCS Status:** Not a Git repository (`Has .git: False`)  
**Verdict:** **PASS** — Both Phase 6.2 deliverables implemented, deterministically verified, full repository suite passed (`660 passed`), and all five protected production baselines preserved byte-for-byte.

---

## 1. Executive Summary

Phase 6.2 delivered the two authorized backlog candidates without altering unrelated UI components, `udemy_scraper` behavior, or Phase 6.1.4 runtime/shutdown/lock protections:

1. **CAND-03 — Numeric & Chronological Table Sorting**
   - Exposed raw sort keys on `Qt.UserRole` in [link_table_model.py](src/udemy_link_manager/ui/link_table_model.py#L58-L145) for Column 0 (`#`, `item.index`) and Column 5 (`Opened At`, `item.last_opened_at`) while preserving exact `Qt.DisplayRole` formatting.
   - Implemented type-aware comparison in [filter_proxy_model.py](src/udemy_link_manager/ui/filter_proxy_model.py#L23-L107) (`LinkFilterProxyModel.lessThan`) with deterministic missing/invalid bottom placement in both ascending and descending sort directions, UTC-normalized ISO timestamp ordering, equal-key source stability, and `super().lessThan()` delegation for all remaining columns.

2. **CAND-04 — Bulk Unskip Functionality**
   - Extracted shared SQLite helper `_unskip_url_in_conn()` and added atomic `record_bulk_unskipped()` in [tracking_db.py](src/udemy_link_manager/database/tracking_db.py#L1155-L1190), operating strictly on `opening_status = 'skipped'` rows inside a single `with self.transaction() as conn:` block (reverting curated rows with favorites/tags/notes to `'unopened'` and deleting plain skipped rows while leaving `'launch_requested'`, `'launch_failed'`, and unrecorded rows untouched).
   - Wired UI entry points in [main_window.py](src/udemy_link_manager/ui/main_window.py): toolbar button `btn_unskip_selected` (`"Unskip Selected"`), multi-select context-menu item `"Remove Skipped Status ({skipped_count})"` when skipped rows are selected, and [`_unskip_selected_links()`](src/udemy_link_manager/ui/main_window.py#L959-L1016) with upfront `mapToSource` resolution (safe under active sorting/filtering), DB-failure rollback handling (`QMessageBox.warning` with unchanged UI/stats), and status/dashboard/button refresh. Existing `_skip_selected_links()` semantics were preserved unchanged.

---

## 2. Protected Production Baseline Verification (Opening & Closing)

Both the opening checkpoint (`2026-12-02T10:36:59+05:30`) and post-verification closing checkpoint confirmed exact byte-for-byte preservation of all five protected files using read-only Python SHA-256 verification:

| Protected File | Exists | Expected Size (B) | Actual Size (B) | Opening SHA-256 | Closing SHA-256 | Status |
|---|---:|---:|---:|---|---|---|
| `data/urls/udemy_links.txt` | Yes | 661,634 | 661,634 | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` | **MATCH** |
| `data/urls/latest_run_links.txt` | Yes | 0 | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | **MATCH** |
| `data/checkpoints/seen_messages.json` | Yes | 129,853 | 129,853 | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` | **MATCH** |
| `data/state/opened_links.sqlite3` | Yes | 106,496 | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | **MATCH** |
| `dist/udemy_coupon_scraper_hardened.zip` | Yes | 299,041 | 299,041 | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` | **MATCH** |

All Phase 6.2 tests executed exclusively against isolated `tmp_path` SQLite databases, temporary custom URL files, and `MockBrowserLauncher`.

---

## 3. Technical Design & Changes

### 3.1 CAND-03 — Numeric & Chronological Table Sorting

- **Root Cause:** Previously, `LinkTableModel.data()` returned formatted strings (`str(item.index)` for column 0 and `last_opened_at.replace("T", " ")[:19]` / `"-"` for column 5) on `Qt.DisplayRole` without exposing raw keys, and `LinkFilterProxyModel` inherited Qt's default string `lessThan()`, producing lexicographic order (`"1" < "10" < "100" < "2"`) and un-normalized timestamp text comparisons.
- **Model Raw Sort Roles ([link_table_model.py](src/udemy_link_manager/ui/link_table_model.py#L58-L145)):**
  - Kept `Qt.DisplayRole` output untouched for all columns (`col 0..8`).
  - Added `Qt.UserRole` handling inside `LinkTableModel.data()` returning raw `item.index` (col 0) and raw `item.last_opened_at` (col 5).
- **Proxy Comparator ([filter_proxy_model.py](src/udemy_link_manager/ui/filter_proxy_model.py#L23-L107)):**
  - `_extract_sort_value(index)`: reads `Qt.UserRole` first and falls back cleanly to `Qt.DisplayRole` when `None`, supporting both `LinkTableModel` and generic display-only table models.
  - `_parse_numeric_sort_key(value)`: parses `int` (excluding `bool`), finite `float`, and whitespace-trimmed numeric strings without `_`; returns `None` for missing (`None`, `""`, `"-"`) or invalid/non-finite (`"N/A"`, `bool`, `NaN`, `inf`) inputs.
  - `_parse_timestamp_sort_key(value)`: parses `datetime` and ISO strings (normalizing naive datetimes and `Z`/`z` or explicit UTC offsets such as `+02:00` to `timezone.utc` without invoking `.timestamp()`, avoiding Windows pre-1970 `OSError`) and returns `None` for missing (`None`, `""`, `"-"`, `"N/A"`, `"null"`, `"None"`) or unparseable strings.
  - `_compare_optional_keys(left_key, right_key)`: places `None` (missing/invalid) values after all valid values in both `Qt.AscendingOrder` and `Qt.DescendingOrder`, and returns `False` for equal or both-missing keys so Qt's stable sort preserves source row order in both directions.
  - `LinkFilterProxyModel.lessThan(source_left, source_right)`: handles logical column `0` (`#`) numerically and logical column `5` (`Opened At`) chronologically, and delegates all other logical columns directly to `super().lessThan(source_left, source_right)`.

### 3.2 CAND-04 — Atomic Bulk Unskip Workflow

- **Database Layer ([tracking_db.py](src/udemy_link_manager/database/tracking_db.py#L1155-L1190)):**
  - Extracted `@staticmethod _unskip_url_in_conn(conn, canonical_url) -> bool`, preserving single-row curation safety (`UPDATE opened_links SET opening_status = 'unopened'` when `is_favorite = 1` or non-empty `tags`/`notes`, otherwise `DELETE FROM opened_links WHERE canonical_url = ? AND opening_status = 'skipped'`), modifying strictly rows with `opening_status = 'skipped'`.
  - Refactored `record_unskipped(canonical_url)` to delegate to `_unskip_url_in_conn()` within `with self.transaction() as conn:`.
  - Added `record_bulk_unskipped(canonical_urls: Iterable[str]) -> int` deduplicating non-empty canonical URLs and executing all unskips inside one atomic `with self.transaction() as conn:` block; any SQLite failure rolls back the entire batch and raises cleanly with zero partial commits.
- **UI Layer ([main_window.py](src/udemy_link_manager/ui/main_window.py)):**
  - [`_create_filter_bar`](src/udemy_link_manager/ui/main_window.py#L338-L436): added `self.btn_unskip_selected = QPushButton("Unskip Selected")` right beside `self.btn_skip_selected` with tooltip `"Remove skipped status from selected skipped links"`, connected to `self._unskip_selected_links`.
  - [`_on_table_context_menu`](src/udemy_link_manager/ui/main_window.py#L1037-L1129): in the multi-selection branch alongside `"Mark {len(items)} Links as Skipped"`, added `"Remove Skipped Status ({skipped_count})"` whenever at least one selected row has `LinkStatus.SKIPPED`.
  - [`_unskip_selected_links`](src/udemy_link_manager/ui/main_window.py#L959-L1016):
    1. Handles empty selection (`"No links selected to unskip."`) with no DB call.
    2. Maps all selected proxy rows to unique source rows via `self.proxy_model.mapToSource()` **before** mutating the model so active sorting or status filters (e.g., `Skipped` view) never shift indices mid-iteration.
    3. Filters strictly to `LinkStatus.SKIPPED` rows (returns early with `"No skipped links in selection to unskip."` when none exist in selection).
    4. Invokes `self.db.record_bulk_unskipped(...)`; on exception, logs the error, shows `QMessageBox.warning`, and exits cleanly with in-memory `LinkItem` statuses and `DashboardStats` untouched.
    5. On DB commit, calls `self.batch_manager.update_item_status(item, LinkStatus.REMAINING)` and `self.table_model.notify_row_changed(src_row)`, refreshes `self.dashboard.update_stats()` and `_update_primary_btn_text()`, leaves unfiltered row selection intact, and displays clear status-bar feedback (including unchanged non-skipped count on mixed selections).

---

## 4. Modified & Added Files Inventory

| File | Role | Lines | Size (B) | SHA-256 |
|---|---|---:|---:|---|
| [link_table_model.py](src/udemy_link_manager/ui/link_table_model.py) | `Qt.UserRole` raw sort keys for cols 0 & 5 | 186 | 6,435 | `0CB1C4C1C7A485C2555871F0AE1845BC4E8C28775AF8F748D26163E3CD7F6E37` |
| [filter_proxy_model.py](src/udemy_link_manager/ui/filter_proxy_model.py) | Numeric/chronological `lessThan` & key parsers | 211 | 7,939 | `49C494B3A11324258B6BE0370DC61E58EF2D1B1D1DA62FF36266863AD390597D` |
| [tracking_db.py](src/udemy_link_manager/database/tracking_db.py) | `_unskip_url_in_conn` & `record_bulk_unskipped` | 2,175 | 90,223 | `90D67B63CB6C6819ACEFC886A40A42C0AA1874F8F6604EE73E96AD420AF86598` |
| [main_window.py](src/udemy_link_manager/ui/main_window.py) | Toolbar button, context menu, `_unskip_selected_links` | 1,337 | 56,205 | `97285C958CA78477165AF5B216491F6476BA8E7D185791538E79B19307BBFE8B` |
| [test_ui_models.py](tests/test_link_manager/test_ui_models.py) | Added 6 CAND-03 sorting + UI tests | 484 | 17,571 | `F30EF734DE9F6067A7A559D7F6CC694245E1E542755AC902E676C910E983EFAC` |
| [test_tracking_db.py](tests/test_link_manager/test_tracking_db.py) | Added 4 `TestBulkUnskipDatabase` tests | 234 | 9,683 | `0441CF26A7D31F3D50A703A3DA5DDA2321B0F51224BB650598673ACD2B06BC37` |
| [test_phase6_2_bulk_unskip_ui.py](tests/test_link_manager/test_phase6_2_bulk_unskip_ui.py) | New file: 7 MainWindow bulk-unskip/sort UI tests | 317 | 14,186 | `BF5360D1487D71E6B8DC8D5BAB8182E264B2E31ACFCD603D3F6217535EFF8E9E` |

*(No edits were made to `udemy_scraper/`, `tests/test_link_manager/conftest.py`, or any Phase 6.1.4 worker/reaper/shutdown/lock lifecycle code.)*

---

## 5. Verification Matrix (Post-Final-Edit Runs)

All seven required verification commands executed sequentially after the final source and test edits, with zero failures and zero skipped tests:

| Step | Scope | Exact Command | Executed / Total | Passed | Failed / Skipped | Duration | Exit Code |
|---:|---|---|---:|---:|---:|---:|---:|
| 1 | Focused numeric & chronological sorting tests | `py -3.12 -m pytest tests/test_link_manager/test_ui_models.py -k "TestPhase62NumericAndChronologicalSorting" -v` | 6 / 12 (6 deselected) | 6 | 0 / 0 | 1.14s | 0 |
| 2 | Full `test_ui_models.py` | `py -3.12 -m pytest tests/test_link_manager/test_ui_models.py -v` | 12 / 12 | 12 | 0 / 0 | 6.59s | 0 |
| 3 | Focused bulk-unskip tests (DB + UI) | `py -3.12 -m pytest tests/test_link_manager/test_tracking_db.py tests/test_link_manager/test_phase6_2_bulk_unskip_ui.py -k "unskip" -v` | 12 / 20 (8 deselected) | 12 | 0 / 0 | 3.22s | 0 |
| 4 | DB, curation & collections, bulk-skip/unskip UI | `py -3.12 -m pytest tests/test_link_manager/test_tracking_db.py tests/test_link_manager/test_curation_and_collections.py tests/test_link_manager/test_phase6_2_bulk_unskip_ui.py -v` | 38 / 38 | 38 | 0 / 0 | 12.23s | 0 |
| 5 | UI integration suites (`analytics`, `reopening`, `session_history`) | `py -3.12 -m pytest tests/test_link_manager/test_analytics_main_window_integration.py tests/test_link_manager/test_reopening_engine.py tests/test_link_manager/test_session_history_ui.py -v` | 47 / 47 | 47 | 0 / 0 | 69.91s | 0 |
| 6 | Full Link Manager suite | `py -3.12 -m pytest tests/test_link_manager/ -q` | 494 / 494 | 494 | 0 / 0 | 276.12s | 0 |
| 7 | Full single-process repository regression suite | `py -3.12 -m pytest -q` | 660 / 660 (across 36 `test_*.py` files) | 660 | 0 / 0 | 288.95s | 0 |

**Baseline Growth Reconciliation:** Phase 6.1.4 closed at `643 passed` across `35` test files. Phase 6.2 added `17` tests (`+6` in `test_ui_models.py`, `+4` in `test_tracking_db.py`, `+7` in new `test_phase6_2_bulk_unskip_ui.py`) for an exact total of `660 passed` across `36` test files (`643 + 17 = 660`).

---

## 6. Acceptance Criteria & Milestone Verdict

| Requirement | Evidence | Status |
|---|---|---|
| `#` sorts numerically (`1, 2, 9, 10, 11, 20, 100`) Asc & Desc | `TestPhase62NumericAndChronologicalSorting` | **PASS** |
| `Opened At` sorts chronologically across offsets & precision | `test_opened_at_column_sorts_chronologically_and_preserves_display_format` | **PASS** |
| Missing/invalid values handled deterministically without exceptions | `test_index_column_handles_negative_zero_string_missing_and_invalid_deterministically`, `test_opened_at_column_sorts_chronologically_and_preserves_display_format` | **PASS** |
| Equal-key source stability & `Qt.DisplayRole` preservation | `test_index_column_equal_keys_preserve_source_order`, `test_index_column_sorts_numerically_across_digit_boundaries` | **PASS** |
| Selection & row action targeting accurate after sort/filter | `test_main_window_sorting_preserves_row_selection_and_action_targeting`, `test_bulk_unskip_on_sorted_and_filtered_table_updates_exact_rows` | **PASS** |
| Bulk unskip toolbar button & context menu action | `TestPhase62BulkUnskipUI` (`test_toolbar_button_unskips_single_and_multiple_skipped_links`, `test_context_menu_offers_bulk_unskip_when_skipped_present`) | **PASS** |
| Transaction-atomic DB unskip only on `SKIPPED` links | `TestBulkUnskipDatabase` (`test_bulk_unskip_leaves_non_skipped_statuses_untouched`, `test_bulk_unskip_rolls_back_atomically_on_db_error`) | **PASS** |
| Empty, non-skipped, mixed selections & DB error consistency | `test_mixed_selection_unskips_only_skipped_rows_and_preserves_selection`, `test_empty_and_non_skipped_selections_do_not_call_db`, `test_bulk_unskip_db_failure_keeps_model_and_stats_consistent` | **PASS** |
| Existing bulk-skip semantics, Phase 6.1.4 safety & protected files intact | `test_existing_bulk_skip_semantics_preserved`, full `660 passed`, 5/5 baseline `MATCH` | **PASS** |

**Final Milestone Verdict:** **PASS — Phase 6.2 complete; ready for Phase 6.3 authorization (not started).**
