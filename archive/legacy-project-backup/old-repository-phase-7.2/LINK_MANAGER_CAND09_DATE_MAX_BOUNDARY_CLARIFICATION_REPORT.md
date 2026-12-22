# LINK MANAGER — CAND-09: `date.max` BOUNDARY SEMANTICS CLARIFICATION REPORT

**Project:** Udemy & Telegram — Link Manager  
**Repository:** `<REPO_ROOT>`  
**Audit Mode:** STRICT READ-ONLY VERIFICATION — Zero source, test, config, database, or protected baseline modifications

---

## 1. Executive Classification

**Classification:** **An unavoidable representational limitation that is explicitly handled** (not full-day inclusion on `9999-12-31`, and not a defect affecting interactive UI operation).

- Under `AnalyticsService`'s half-open UTC interval contract (`start_utc <= dt_utc < end_utc`) and Python's finite calendar limit (`datetime.MAXYEAR == 9999`, `datetime.max = 9999-12-31 23:59:59.999999`), the half-open next-day exclusive bound `10000-01-01 00:00:00` cannot be represented as a Python `datetime`.
- When called directly with `end_date = date(9999, 12, 31)`, `custom_calendar_range_to_utc()` explicitly saturates `end_utc` to `datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)` instead of raising `OverflowError`. Under strict `< end_utc`, the single final representable 1-microsecond instant (`9999-12-31T23:59:59.999999+00:00`) is **excluded**.
- Meanwhile, `AnalyticsDashboardDialog` intentionally sets its `QDateEdit` ceiling to `QDate(9999, 12, 30)`, ensuring that **100% of selectable UI dates** (even across negative UTC offsets down to `-12:00`) admit an exact, un-saturated `end_date + 1 day` (`<= 9999-12-31`) boundary with zero microsecond loss.

---

## 2. Exact Inspected Source & Test Lines

### 2.1 `custom_calendar_range_to_utc()` (`src/udemy_link_manager/services/analytics_service.py`, lines 692–740)

```python
692: def custom_calendar_range_to_utc(
693:     start_date: date,
694:     end_date: date,
695:     reporting_tz: Any = timezone.utc,
696: ) -> Tuple[datetime, datetime]:
...
722:     try:
723:         start_local = datetime(start_date.year, start_date.month, start_date.day, 0, 0, 0, tzinfo=tz)
724:         start_utc = start_local.astimezone(timezone.utc)
725:     except (OverflowError, OSError, ValueError) as exc:
726:         raise ValueError(f"Invalid custom start date ({start_date.isoformat()}): {exc}") from exc
727: 
728:     if end_date < date.max:
729:         next_day = end_date + timedelta(days=1)
730:         try:
731:             end_local = datetime(next_day.year, next_day.month, next_day.day, 0, 0, 0, tzinfo=tz)
732:             end_utc = end_local.astimezone(timezone.utc)
733:         except OverflowError:
734:             end_utc = datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)
735:         except (OSError, ValueError) as exc:
736:             raise ValueError(f"Invalid custom end date ({end_date.isoformat()}): {exc}") from exc
737:     else:
738:         end_utc = datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)
739: 
740:     return start_utc, end_utc
```

### 2.2 `date.max` Focused Test (`tests/test_link_manager/test_cand09_custom_date_range.py`, lines 136–139)

```python
136:     # Extreme date.max handled safely without unhandled OverflowError
137:     xs, xe = custom_calendar_range_to_utc(date(9999, 12, 30), date(9999, 12, 31), timezone.utc)
138:     assert xs == datetime(9999, 12, 30, 0, 0, 0, tzinfo=timezone.utc)
139:     assert xe == datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)
```

### 2.3 UI Date Picker Maximum & Clamping (`src/udemy_link_manager/ui/analytics_dialog.py`, lines 799–815 & 876–879)

```python
799:         min_qdate = QDate(1970, 1, 1)
800:         max_qdate = QDate(9999, 12, 30)
...
806:         self.date_start_edit.setDateRange(min_qdate, max_qdate)
...
815:         self.date_end_edit.setDateRange(min_qdate, max_qdate)
...
876:     @staticmethod
877:     def _date_to_qdate(d: date) -> QDate:
878:         clamped = min(max(d, date(1970, 1, 1)), date(9999, 12, 30))
879:         return QDate(clamped.year, clamped.month, clamped.day)
```

---

## 3. Read-Only Diagnostic & Unmodified Focused Test Output

### 3.1 Diagnostic Output (`custom_calendar_range_to_utc(date(9999, 12, 31), date(9999, 12, 31), timezone.utc)` + Timezone Comparisons)

```text
DATE_MAX: datetime.date(9999, 12, 31)
UTC_SAME_DAY_START: datetime.datetime(9999, 12, 31, 0, 0, tzinfo=datetime.timezone.utc) | iso: 9999-12-31T00:00:00+00:00 | tz: datetime.timezone.utc | us: 0
UTC_SAME_DAY_END  : datetime.datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=datetime.timezone.utc) | iso: 9999-12-31T23:59:59.999999+00:00 | tz: datetime.timezone.utc | us: 999999
IN_RANGE_999998_US: True (9999-12-31T23:59:59.999998+00:00)
IN_RANGE_999999_US: False (9999-12-31T23:59:59.999999+00:00 == datetime.max)
TEST_137_START: datetime.datetime(9999, 12, 30, 0, 0, tzinfo=datetime.timezone.utc) | iso: 9999-12-30T00:00:00+00:00
TEST_137_END  : datetime.datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=datetime.timezone.utc) | iso: 9999-12-31T23:59:59.999999+00:00
UI_MAX_9999_12_30_UTC: datetime.datetime(9999, 12, 30, 0, 0, tzinfo=datetime.timezone.utc) datetime.datetime(9999, 12, 31, 0, 0, tzinfo=datetime.timezone.utc) | 9999-12-30T23:59:59.999999 in [s,e): True
IST_DEC31_RESULT: datetime.datetime(9999, 12, 30, 18, 30, tzinfo=datetime.timezone.utc) datetime.datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=datetime.timezone.utc)
IST_DEC30_RESULT: datetime.datetime(9999, 12, 29, 18, 30, tzinfo=datetime.timezone.utc) datetime.datetime(9999, 12, 30, 18, 30, tzinfo=datetime.timezone.utc)
America/New_York_DEC31: datetime.datetime(9999, 12, 31, 5, 0, tzinfo=datetime.timezone.utc) datetime.datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=datetime.timezone.utc)
America/New_York_DEC30_UI_MAX: datetime.datetime(9999, 12, 30, 5, 0, tzinfo=datetime.timezone.utc) datetime.datetime(9999, 12, 31, 5, 0, tzinfo=datetime.timezone.utc)
Etc/GMT+12_DEC31: datetime.datetime(9999, 12, 31, 12, 0, tzinfo=datetime.timezone.utc) datetime.datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=datetime.timezone.utc)
Etc/GMT+12_DEC30_UI_MAX: datetime.datetime(9999, 12, 30, 12, 0, tzinfo=datetime.timezone.utc) datetime.datetime(9999, 12, 31, 12, 0, tzinfo=datetime.timezone.utc)
```

### 3.2 Unmodified Focused Pytest Suite & Security Regression Runs
- **Focused CAND-09 Suite:** `$env:QT_QPA_PLATFORM='offscreen'; py -3.12 -m pytest tests/test_link_manager/test_cand09_custom_date_range.py -v` -> **`8 passed in 2.05s`**, **exit code `0`**.
- **Security Suite:** `py -3.12 -m pytest tests/test_security.py -q` -> **`14 passed in 8.19s`**, **exit code `0`**.

---

## 4. Mathematical Explanation of Half-Open Behavior at `date.max`

1. **Exact Query Contract:** All range-filtered methods in `AnalyticsService` (`get_kpi_summary` L896, `get_daily_velocity` L1053, `get_day_of_week_distribution` L1124, `get_session_metrics` L1204, `get_failure_hotspots` L1351, `get_session_details` L1861, `get_course_activity` L1977) evaluate the half-open UTC interval:
   $$[t_{\text{start}},\, t_{\text{end}}) = \{\, t \in \text{UTC} \mid t_{\text{start}} \le t < t_{\text{end}} \,\}$$
2. **Representational Ceiling:** Python's `datetime.datetime` is bounded by `datetime.MAXYEAR == 9999`, so the largest representable UTC instant is `datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)`. The ideal exclusive boundary for `end_date = 9999-12-31` in UTC would be `10000-01-01 00:00:00+00:00`, which does not exist in `datetime`.
3. **Behavior Under Saturation:** Setting `end_utc = datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)` includes `9999-12-31T00:00:00.000000+00:00` through `9999-12-31T23:59:59.999998+00:00` (`86,399,999,999` microseconds), while the single terminal microsecond `9999-12-31T23:59:59.999999+00:00` evaluates `dt < end_utc` as **`False`** and is excluded.
4. **Why `end_utc` Cannot Simply Be Replaced by `None` Silently:** Inside `AnalyticsService.get_kpi_summary()` (L868), `if start_utc is not None and end_utc is not None:` switches to `else: Lifetime telemetry` whenever `end_utc is None`. Returning a concrete finite `end_utc` therefore keeps KPI filtering restricted to `start_utc .. datetime.max` cleanly rather than accidentally expanding `9999-12-31 ..` or `(start, None)` to all lifetime events. (Also note: when `reporting_tz` is negative such as `America/New_York` `-05:00` or `Etc/GMT+12` `-12:00`, `9999-12-31 19:00..23:59` local corresponds to UTC year `10000`, which likewise cannot exist in Python `datetime`.)

---

## 5. Intentionality & Safety of UI `max_qdate = QDate(9999, 12, 30)`

The UI picker ceiling `QDate(9999, 12, 30)` (`analytics_dialog.py` L800, L806, L815, L878) is **intentional and strictly protective**:
1. For any UI-selectable `end_date <= 9999-12-30`, `next_day = end_date + timedelta(days=1)` is at most `9999-12-31`. Even in the most negative valid Earth timezone offset (`-12:00`, e.g., `Etc/GMT+12`), `9999-12-31 00:00:00-12:00` maps to `9999-12-31 12:00:00+00:00` — safely `< datetime.max` and cleanly representable in Python `datetime` with **zero saturation** and **zero microseconds (`.000000`)**.
2. Consequently, every UI-selectable calendar date `1970-01-01` .. `9999-12-30` achieves **true 100% 24-hour full-day inclusion** (including `.999999`) AND clean whole-second serialization across CSV, JSON (`%Y-%m-%dT%H:%M:%SZ`), and PDF (`%Y-%m-%d %H:%M:%S UTC`).
3. Interactive users cannot select year `10000`, and restricting `QDateEdit` cleanly to `9999-12-30` avoids the final-day saturation edge case in normal application usage while preserving overflow safety in `custom_calendar_range_to_utc()` for direct callers passing `date.max`.

---

## 6. Conclusion, Known Limitations & Integrity Verification

- **Conclusion:** Explicit `datetime(9999, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)` saturation at `date.max` paired with `QDate(9999, 12, 30)` in the UI is an **unavoidable Python `datetime` representational limitation that is explicitly and safely handled**. No correctness defect exists in the UI or within `1970-01-01 .. 9999-12-30`; only direct API callers passing `end_date = date(9999, 12, 31)` experience exclusion of `9999-12-31T23:59:59.999999Z` (plus any year-10000 UTC spillover in negative offsets) and `.999999` truncation in JSON/PDF `%H:%M:%S` formatting.
- **Unmodified Source & Protected Baselines Verification:** All 5 protected baselines matched identically before and after the diagnostic:
  - `data/urls/udemy_links.txt`: `661,634` B | `F8D8650886E7281425872399C670591668A67D4739D6EA5BE345B1276A8FFF9B` (`MATCH=True`)
  - `data/urls/latest_run_links.txt`: `0` B | `E3B0C44298FC1C149AFBF4C8996FB92427AE41E4649B934CA495991B7852B855` (`MATCH=True`)
  - `data/checkpoints/seen_messages.json`: `129,853` B | `8EC4FEB235ABFF9D9AC58A849B469E4237FC065447DAD7E02301BFC4A2736ADE` (`MATCH=True`)
  - `data/state/opened_links.sqlite3`: `106,496` B | `24B028ED67AF72D8A3D8DE4E0E7EE2CDEF57CEB8D788799ECC5F73339EA5B30C` (`MATCH=True`)
  - `dist/udemy_coupon_scraper_hardened.zip`: `299,041` B | `AA6D49B2C16380710B83B7F223968D831294929B3C78F8C85B1E1C40C91818D4` (`MATCH=True`)
- **Non-Acceptance & Scope Stop:** CAND-09 was not declared accepted, zero source/test/config/DB files were modified, no scraper/Telegram/browser ran, and no subsequent milestone was started.
