# Phase 5 — Milestone 1.1: Finding F-29 Forensic Investigation Report
## Production Database Hash Anomaly & Integrity Audit

**Document Version:** 1.0.0  
**Audit Date:** 2026-11-25  
**Investigation Mode:** STRICT READ-ONLY FORENSIC AUDIT  
**Application / Implementation Changes:** STRICTLY PROHIBITED — NONE PERFORMED  
**Database Modifications / Restoration:** STRICTLY PROHIBITED — NONE PERFORMED  
**Milestone 2 Authorization Status:** STRICTLY NOT STARTED — NOT AUTHORIZED  
**Final Verdict:** **F-29 explained; recovery requires user decision.**

---

## 1. Executive Summary

During Phase 5 — Milestone 1 post-implementation verification, the SHA-256 hash of the production tracking database (`data/state/opened_links.sqlite3`) changed from its pre-Milestone 1 baseline:

- **Pre-Milestone 1 SHA-256:** `B35EEB17D36C6B6B2138370CF6BB67D877EC1D1F38A78EAD4F0DD1388408A94B` (106,496 bytes)
- **Current Production SHA-256:** `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` (106,496 bytes)

The Milestone 1 implementation report initially attributed this change to the launcher smoke test executing `PRAGMA journal_mode=WAL;` through a read-write connection.

This read-only forensic investigation established the full chain of events:
1. **Zero Active Locks:** The Windows Restart Manager (`rstrtmgr.dll`) and OS process queries confirmed that zero processes currently hold open handles on the database, WAL, or SHM files.
2. **Exact Mechanism of Modification:** Executing `py -3.12 open_link_manager.py --test` instantiated `MainWindow()`, which by default initializes `TrackingDatabase()` with no custom path, opening `data/state/opened_links.sqlite3` in standard read-write mode (`mode=rwc`).
3. **Write Scope Beyond WAL Pragma:** Upon `win.close()`, Qt dispatched `MainWindow.closeEvent()`, which invoked `self._save_current_state()`. This method executed three `UPDATE` transactions on the `app_settings` table (`last_source_type`, `last_batch_size`, `last_delay_seconds`), recording the current UTC timestamp (`2026-11-25T13:12:00+00:00`) in `updated_at`.
4. **Data Invariance Verified:**
   - Every single course record in `opened_links` (10 rows) is **100% identical and untouched**.
   - Every single event record in `url_opening_events` (10 rows) is **100% identical and untouched**.
   - The session history in `opening_sessions` (1 row) is **100% identical and untouched**.
   - Schema metadata in `schema_meta` (1 row) is **100% identical and untouched**.
   - Tables `collections` (0 rows) and `collection_items` (0 rows) are **100% identical and untouched**.
   - `PRAGMA integrity_check` evaluated on the file returns `[('ok',)]`.
   - Zero course, session, or event data was lost, corrupted, or fabricated.
5. **Backup Analysis & Recovery Caveat:** The pre-Milestone 1 backups in `data/state/backups/` (including `opened_links_backup_20261123_054032_750911.sqlite3`) are **Schema V1** snapshots (36,864 bytes). No pre-Milestone 1 backup exists for Schema V2. Overwriting the current database with that backup would destroy Schema V2 tables (`url_opening_events`, `schema_meta`, `collections`, `collection_items`) and revert historical granular events.

---

## 2. Process & File Handle Inspection

A forensic handle scan was executed using the Windows Restart Manager API (`rstrtmgr.dll`) and process enumeration to identify any active processes holding open handles on the production database and its sidecars.

| Target File | Filesystem Path | Active Locks Detected | Owning PIDs / Applications | Status |
|---|---|:---:|:---:|:---:|
| **Main Database** | `data/state/opened_links.sqlite3` | **0** | None | Free / Unlocked |
| **Write-Ahead Log** | `data/state/opened_links.sqlite3-wal` | **0** | None | Free / Unlocked |
| **Shared Memory Index** | `data/state/opened_links.sqlite3-shm` | **0** | None | Free / Unlocked |

Shared read access (`open(..., 'rb')`) succeeds immediately without lock contention.

---

## 3. Production Database, WAL, and SHM Metadata

All files were examined directly on disk in read-only binary mode.

| Component | Absolute Path | Size (Bytes) | SHA-256 Checksum | Modification Time (UTC) |
|---|---|:---:|---|:---:|
| **Main DB** | `data/state/opened_links.sqlite3` | 106,496 | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` | 2026-11-25 13:12:00.908 |
| **WAL File** | `data/state/opened_links.sqlite3-wal` | 0 | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` | 2026-11-25 13:12:32.457 |
| **SHM File** | `data/state/opened_links.sqlite3-shm` | 32,768 | `FD4C9FDA9CD3F9AE7C962B0DDF37232294D55580E1AA165AA06129B8549389EB` | 2026-11-25 13:15:07.036 |

> [!NOTE]
> The WAL file is 0 bytes because SQLite checkpointed and cleanly truncated the WAL file when all read-write connections closed after the launcher test.

---

## 4. SQLite Header Forensics (Page 1, Offsets 0..99)

### 4.1 100-Byte Header Hex Dump
```
Offset  00 01 02 03 04 05 06 07 08 09 0A 0B 0C 0D 0E 0F  ASCII
0x0000  53 51 4C 69 74 65 20 66 6F 72 6D 61 74 20 33 00  SQLite format 3.
0x0010  10 00 02 02 00 40 20 20 00 00 00 05 00 00 00 1A  .....@  ........
0x0020  00 00 00 00 00 00 00 00 00 00 00 19 00 00 00 04  ................
0x0030  00 00 00 00 00 00 00 00 00 00 00 01 00 00 00 00  ................
0x0040  00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00  ................
0x0050  00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 05  ................
0x0060  00 2E 86 29                                      ...)
```

### 4.2 Decoded Header Fields Specification

| Byte Range | Field Description | Binary Value | Decoded Value | Significance |
|:---:|---|:---:|:---:|---|
| `0..15` | Magic Header String | `53 51 4C ... 00` | `"SQLite format 3\0"` | Valid SQLite 3 database |
| `16..17` | Page Size in Bytes | `10 00` | **4,096 bytes** | Standard page size |
| `18` | File Format Write Version | `02` | **2 (WAL)** | WAL mode active |
| `19` | File Format Read Version | `02` | **2 (WAL)** | WAL mode active |
| `20` | Reserved Bytes per Page | `00` | 0 bytes | Normal page layout |
| `21..23` | Payload Fractions | `40 20 20` | 64 / 32 / 32 | Default B-Tree fractions |
| `24..27` | **File Change Counter** | `00 00 00 05` | **5** | **Incremented from 4 to 5** |
| `28..31` | In-Header DB Size (Pages) | `00 00 00 1A` | **26 pages** | $26 \times 4096 = 106,496\text{ B}$ |
| `32..35` | First Freelist Trunk Page | `00 00 00 00` | 0 | No freelist trunk |
| `36..39` | Total Freelist Pages | `00 00 00 00` | 0 | Zero unallocated pages |
| `40..43` | Schema Cookie | `00 00 00 19` | **25** | Incremented by DDL/schema ops |
| `44..47` | Schema Format Number | `00 00 00 04` | 4 | SQLite 3.0.0+ format |
| `48..51` | Default Page Cache Size | `00 00 00 00` | 0 | Default SQLite cache |
| `56..59` | Text Encoding | `00 00 00 01` | **1 (UTF-8)** | Standard UTF-8 encoding |
| `60..63` | User Version | `00 00 00 00` | **0** | Unaltered user version |
| `92..95` | **Version-Valid-For** | `00 00 00 05` | **5** | Matches change counter (5) |
| `96..99` | SQLite Version Number | `00 2E 86 29` | **3049001** | SQLite version 3.49.1 |

---

## 5. Read-Only Schema, Integrity, and Table Row Audit

Evaluated strictly via read-only URI: `file:data/state/opened_links.sqlite3?mode=ro`.

- **`PRAGMA integrity_check`:** `[('ok',)]`
- **`PRAGMA user_version`:** `0`
- **`PRAGMA schema_version`:** `25`
- **`PRAGMA journal_mode`:** `wal`

### 5.1 Table Inventory and Row Counts

| Table Name | Schema Type | Root Page | Row Count | Status |
|---|:---:|:---:|:---:|:---:|
| `schema_meta` | Table | Page 8 | **1** | Intact |
| `opened_links` | Table | Page 2 | **10** | Intact |
| `url_opening_events` | Table | Page 9 | **10** | Intact |
| `opening_sessions` | Table | Page 5 | **1** | Intact |
| `collections` | Table | Page 10 | **0** | Intact |
| `collection_items` | Table | Page 12 | **0** | Intact |
| `app_settings` | Table | Page 6 | **3** | Updated (Timestamps) |
| `sqlite_sequence` | System Table | Page 4 | **3** | Intact |

### 5.2 Full Row Content Inventory

#### 1. Table `schema_meta` (1 Row)
```
(2, '2026-11-23T05:40:32.782113+00:00', 'Schema v2: Granular events, collections, favorites/tags, and crash recovery', 'D:\\Udemy-Coupon-Scraper-from-CourseFolder-Telegram\\data\\state\\backups\\opened_links_backup_20261123_054032_750911.sqlite3', '3910322efef1fb827182c994645b620b850aebbc382cfe0fd559463654221f4b')
```

#### 2. Table `opened_links` (10 Rows)
All 10 rows match the pre-Milestone 1 baseline with 100% precision:
1. `complete-prompt-engineering-practical-course-cpepc` (`OCT_FESTIVAL`), `2026-11-23T05:18:31.147810+00:00`, `launch_requested`
2. `php-oop-with-mysql-2023-build-restaurant-management-system` (`PHPRESTAURANT54`), `2026-11-23T05:18:32.448807+00:00`, `launch_requested`
3. `professional-diploma-in-administration-management` (`D19E5F83E3ED5BC82440`), `2026-11-23T05:18:33.737803+00:00`, `launch_requested`
4. `chatbot-development` (`92284A549596561EDDE5`), `2026-11-23T05:18:35.052499+00:00`, `launch_requested`
5. `cost-accounting-from-fundamentals-to-advanced-analysis` (`B87FB3244E2A32E6B4C8`), `2026-11-23T05:18:37.167627+00:00`, `launch_requested`
6. `internal-auditing-principles-practices-and-applications` (`AE963186F4DEA0AC9845`), `2026-11-23T05:18:38.453011+00:00`, `launch_requested`
7. `bank-reconciliation-from-fundamentals-to-advanced-technique` (`F3AA99E754B8DA2613D7`), `2026-11-23T05:18:39.746358+00:00`, `launch_requested`
8. `dcf-valuation-complete-course` (`A577AA4A2D0AB74202E7`), `2026-11-23T05:18:41.045429+00:00`, `launch_requested`
9. `revenue-recognition-under-ifrs-15-asc-606` (`E177A466DEAB3EFF8325`), `2026-11-23T05:18:42.394989+00:00`, `launch_requested`
10. `financial-services-understanding-interest-rates` (`20TH-OCT`), `2026-11-23T05:18:43.666832+00:00`, `launch_requested`

#### 3. Table `url_opening_events` (10 Rows)
All 10 rows match the pre-Milestone 1 baseline with 100% precision:
- 10 `legacy_summary` events with timestamps matching `opened_links.first_opened_at` exactly, metadata JSON tracking `single_recorded_open`.

#### 4. Table `opening_sessions` (1 Row)
```
(1, '2026-11-23T05:18:31.135245+00:00', '2026-11-23T05:18:43.704612+00:00', 10, 10, 0, 0, 10, 1.0, 'completed', 14756, '<HOSTNAME>', '2026-11-23T05:18:43.704612+00:00', None, 'initial_batch')
```

#### 5. Table `app_settings` (3 Rows)
```
('last_source_type', 'permanent', '2026-11-25T13:12:00.880143+00:00')
('last_batch_size', '10', '2026-11-25T13:12:00.891035+00:00')
('last_delay_seconds', '1.0', '2026-11-25T13:12:00.901078+00:00')
```

---

## 6. Backup Analysis & Comparison

All 61 SQLite backups in `data/state/backups/` were analyzed:

1. **Target Backup Identified by User:**
   - Path: `data/state/backups/opened_links_backup_20261123_054032_750911.sqlite3`
   - File Size: **36,864 bytes**
   - SHA-256: `3910322EFEF1FB827182C994645B620B850AEBBC382CFE0FD559463654221F4B`
   - Schema Version: **1** (Legacy Schema V1)
   - Tables Present: `['opened_links', 'sqlite_sequence', 'opening_sessions', 'app_settings']` (4 tables only).
   - Missing Tables: `schema_meta`, `url_opening_events`, `collections`, `collection_items` do **not** exist in this backup.
2. **Origin of Target Backup:**
   This file is the snapshot captured by `TrackingDatabase.migrate_to_v2()` on 2026-11-23 at 05:40:32 UTC immediately before migrating `opened_links.sqlite3` to Schema V2. It is referenced in the current database's `schema_meta` table.
3. **Other Backups in `data/state/backups/`:**
   - 60 other backups exist (56 from 2026-11-23, 4 from 2026-11-25 generated by test suites).
   - **All 60 backups have size 36,864 bytes and SHA-256 `ED1B6D9B132F786FFFECA0F86AA2D7D36975D03635374E56ED6298F5C138355C`.**
   - All 60 backups are Schema V1 databases.
   - **Zero Schema V2 (106,496 byte) backups exist on disk.**

---

## 7. Deep Root Cause Analysis

### 7.1 How the Launcher Smoke Test Opened the Production Database
In `open_link_manager.py`:
```python
def main():
    if "--test" in sys.argv:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtWidgets import QApplication
        from udemy_link_manager.ui.main_window import MainWindow

        app = QApplication.instance() or QApplication([])
        win = MainWindow()             # <--- Call Site 1
        win.show()
        app.processEvents()
        title = win.windowTitle()
        win.close()                    # <--- Call Site 2
        print(f"[OK] {title} initialized successfully in offline test mode.")
        sys.exit(0)
```

1. **Call Site 1 (`win = MainWindow()`):**
   - `MainWindow.__init__` in `src/udemy_link_manager/ui/main_window.py:94` calls:
     ```python
     self.db = db or TrackingDatabase()
     ```
   - Because `db` is `None`, `TrackingDatabase()` instantiates with `self.db_path = TRACKING_DB_FILE` (`data/state/opened_links.sqlite3`).
   - `_get_connection()` calls:
     ```python
     conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
     conn.execute("PRAGMA journal_mode=WAL;")
     ```
   - This opens the production database in read-write mode.

2. **Call Site 2 (`win.close()`):**
   - In Qt, calling `win.close()` triggers `MainWindow.closeEvent(event)`:
     ```python
     def closeEvent(self, event) -> None:
         self._save_current_state()
         ...
     ```
   - `_save_current_state()` invokes:
     ```python
     self.db.set_setting("last_source_type", self.current_source_type)
     self.db.set_setting("last_batch_size", str(self._get_effective_batch_size()))
     self.db.set_setting("last_delay_seconds", str(self._get_effective_delay()))
     ```
   - Each `set_setting()` calls:
     ```python
     now = _utc_now_iso()
     with self.transaction() as conn:
         conn.execute(
             """
             INSERT INTO app_settings (key, value, updated_at)
             VALUES (?, ?, ?)
             ON CONFLICT(key) DO UPDATE SET
                 value = excluded.value,
                 updated_at = excluded.updated_at;
             """,
             (key, str(value), now),
         )
     ```
   - This committed write transactions updating the `updated_at` column of the 3 settings rows on Page 6, incremented SQLite's change counter (offsets 24..27) and version-valid-for (offsets 92..95) from 4 to 5, and checkpointed the WAL on clean exit.

### 7.2 Verification of Other Test Commands
A comprehensive audit of all other commands run in Milestone 1 confirmed:
- `py -3.12 -m pytest tests/test_link_manager/test_analytics.py`: Strictly isolated via `tmp_path`. Never opened production database.
- `py -3.12 -m pytest tests/`: All 24 test suites use `tmp_path` fixtures for database operations. None opened `data/state/opened_links.sqlite3`.
- `py -3.12 main.py --test`: Runs `udemy_scraper` self-tests (URL normalization, config parsing, channel regex). Scraper subsystem does not use or connect to SQLite.

---

## 8. Restoration Feasibility & Risk Assessment

| Restoration Strategy | Feasibility | Risk / Impact | Safety Assessment |
|---|:---:|---|:---:|
| **Restore from `opened_links_backup_20261123_054032_750911.sqlite3`** | Possible | **HIGH SEVERITY DATA LOSS**: Destroys Schema V2 tables (`url_opening_events`, `schema_meta`, `collections`, `collection_items`). Reverts DB to Schema V1. | **DANGEROUS — DO NOT RESTORE** |
| **Restore from other backups in `data/state/backups/`** | Possible | **HIGH SEVERITY DATA LOSS**: Identical to above (all 61 backups are Schema V1). | **DANGEROUS — DO NOT RESTORE** |
| **Accept Current Production Database (`24B028ED...`)** | Immediate | **ZERO DATA LOSS**: Database is completely healthy, 100% valid Schema V2, all 10 courses and 10 events intact, zero corruption, `PRAGMA integrity_check = ok`. | **RECOMMENDED & SAFE** |

---

## 9. Recovery Recommendation & Action Plan

1. **Do NOT restore any file from `data/state/backups/`:** Restoring the Schema V1 backup would destroy the Schema V2 migration and all granular opening events.
2. **Accept the Current Database State:**
   - Database Path: `data/state/opened_links.sqlite3`
   - Size: `106,496 bytes`
   - Accepted Production SHA-256: `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C`
   - Rationale: The database is in full structural and relational health. No course data or historical event records were altered.
3. **Preventive Remediation for Future Milestones:**
   - When implementation resumes (Milestone 2+), update `open_link_manager.py:38` so that `--test` passes an isolated in-memory or `tmp_path` database (`TrackingDatabase(db_path=...)`) to `MainWindow`, preventing offline test runs from touching `data/state/opened_links.sqlite3`.
4. **Update Baseline Manifests:** Record `24B028ED...` as the updated authoritative production database SHA-256 in future milestone integrity manifests.

---

## 10. Final Verdict & Stop Condition

### Final Verdict:
# **F-29 EXPLAINED; RECOVERY REQUIRES USER DECISION**

*(Basis: The hash change is fully explained down to the exact code paths, byte offsets, and row timestamps. Zero course, event, session, or collection data was modified. Restoring from existing pre-Milestone 1 backups would cause severe schema regression and event data loss because all available backups are Schema V1. The user must formally approve accepting `24B028ED...` as the updated baseline or specify an alternate recovery procedure).*

### Stop Condition:
# **FORENSIC AUDIT COMPLETE — EXECUTION HALTED**
# **NO FILES RESTORED — NO CODE MODIFIED — MILESTONE 2 NOT STARTED**
