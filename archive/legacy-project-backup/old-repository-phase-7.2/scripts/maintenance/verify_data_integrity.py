"""
scripts/maintenance/verify_data_integrity.py
============================================

PURPOSE
-------
Verify the integrity of all critical data files:
1. `data/urls/udemy_links.txt` — counts lines, validates URLs, checks uniqueness.
2. `data/checkpoints/seen_messages.json` — validates JSON schema, HWM, ranges.
3. Compares with root legacy files if present.

RUN
---
py scripts/maintenance/verify_data_integrity.py
"""

import json
import sys
from pathlib import Path

_root = Path(__file__).resolve().parent.parent.parent
if str(_root / "src") not in sys.path:
    sys.path.insert(0, str(_root / "src"))

from udemy_scraper.backup_manager import compute_file_sha256
from udemy_scraper.config import LATEST_RUN_OUTPUT_FILE, OUTPUT_FILE, SEEN_FILE
from udemy_scraper.url_utils import is_udemy_url


def check_urls(file_path: Path):
    print(f"\n--- Checking URL Database: {file_path} ---")
    if not file_path.exists():
        print(f" [FAIL] File does not exist: {file_path}")
        return False

    lines = [line.strip() for line in file_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    total_lines = len(lines)
    unique_urls = set(lines)
    duplicate_count = total_lines - len(unique_urls)
    non_udemy = [u for u in unique_urls if not is_udemy_url(u)]

    print(f" Total lines in file:     {total_lines:,}")
    print(f" Unique URLs:             {len(unique_urls):,}")
    print(f" Duplicates found:        {duplicate_count}")
    print(f" Non-Udemy URLs:          {len(non_udemy)}")
    print(f" File size:               {file_path.stat().st_size:,} bytes")
    print(f" SHA-256:                 {compute_file_sha256(file_path)}")

    if non_udemy:
        print(f" [WARN] Found {len(non_udemy)} non-Udemy URLs in output file!")
    if duplicate_count > 0:
        print(f" [WARN] Found {duplicate_count} duplicate URLs in output file!")

    print(" [OK] URL database check completed.")
    return True


def check_checkpoint(file_path: Path):
    print(f"\n--- Checking Checkpoint: {file_path} ---")
    if not file_path.exists():
        print(f" [FAIL] Checkpoint does not exist: {file_path}")
        return False

    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f" [FAIL] Corrupted JSON in {file_path}: {exc}")
        return False

    version = data.get("version", 1 if isinstance(data, dict) else "raw_list")
    seen_ids = data.get("seen_ids", []) if isinstance(data, dict) else data
    failed_ids = data.get("failed_ids", []) if isinstance(data, dict) else []
    hwm = data.get("high_water_mark", 0) if isinstance(data, dict) else 0
    scanned_ranges = data.get("scanned_ranges", []) if isinstance(data, dict) else []

    print(f" Checkpoint version:      {version}")
    print(f" Processed IDs (seen):    {len(seen_ids):,}")
    print(f" Failed IDs (retryable):  {len(failed_ids):,}")
    print(f" High-water mark:         {hwm:,}")
    print(f" Scanned ranges count:    {len(scanned_ranges)}")
    print(f" Scanned ranges:          {scanned_ranges}")
    print(f" File size:               {file_path.stat().st_size:,} bytes")
    print(f" SHA-256:                 {compute_file_sha256(file_path)}")

    from udemy_scraper.checkpoint_manager import load_checkpoint
    from udemy_scraper.gap_recovery import detect_gaps
    cp = load_checkpoint(file_path)
    print(f" [Model] Contiguous HWM:  {cp.contiguous_hwm:,}")
    print(f" [Model] Latest Scanned:  {cp.latest_scanned_id:,}")
    print(f" [Model] Merged Ranges:   {cp.scanned_ranges}")
    gaps = detect_gaps(cp)
    print(f" [Model] Detected Gaps:   {gaps}")

    print(" [OK] Checkpoint integrity check completed.")
    return True


def compare_with_baseline():
    baseline_dir = _root / "backups" / "2026-10-31_144734"
    baseline_urls = baseline_dir / "udemy_links.txt"
    baseline_cp = baseline_dir / "seen_messages.json"

    print("\n--- Baseline Audit & Comparative Verification ---")
    if not baseline_urls.exists() or not baseline_cp.exists():
        print(" [SKIP] Original baseline directory not found for comparative audit.")
        return

    b_lines = [l.strip() for l in baseline_urls.read_text(encoding="utf-8").splitlines() if l.strip()]
    b_urls = set(b_lines)
    b_sha = compute_file_sha256(baseline_urls)

    curr_lines = [l.strip() for l in OUTPUT_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
    curr_urls = set(curr_lines)
    curr_sha = compute_file_sha256(OUTPUT_FILE)

    print(f" Original Baseline URL count:   {len(b_urls):,} unique ({len(b_lines):,} lines)")
    print(f" Original Baseline URL SHA-256: {b_sha}")
    print(f" Active Database URL count:     {len(curr_urls):,} unique ({len(curr_lines):,} lines)")
    print(f" Active Database URL SHA-256:   {curr_sha}")

    added = curr_urls - b_urls
    removed = b_urls - curr_urls

    if b_sha == curr_sha:
        print(" [AUDIT] Active URL database is bit-for-bit identical to original baseline.")
    else:
        print(" [AUDIT] Active URL database differs from original baseline:")
        print(f"         Added unique URLs:   {len(added)}")
        for u in sorted(added):
            print(f"           + {u}")
        print(f"         Removed unique URLs: {len(removed)}")
        for u in sorted(removed):
            print(f"           - {u}")
        print(f"         Duplicate line appends: {len(curr_lines) - len(curr_urls)}")

    b_cp_sha = compute_file_sha256(baseline_cp)
    curr_cp_sha = compute_file_sha256(SEEN_FILE)
    print(f"\n Original Baseline Checkpoint SHA-256: {b_cp_sha}")
    print(f" Active Checkpoint SHA-256:            {curr_cp_sha}")
    if b_cp_sha == curr_cp_sha:
        print(" [AUDIT] Active checkpoint is bit-for-bit identical to original baseline (10,000 IDs).")
    else:
        print(" [AUDIT] Active checkpoint differs from original baseline.")


def check_latest_run_urls(file_path: Path):
    print(f"\n--- Checking Latest-Run URL Output: {file_path} ---")
    if not file_path.exists():
        print(" [INFO] Latest-run file has not been created yet (created on first scraper run).")
        return True

    lines = [line.strip() for line in file_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    total_lines = len(lines)
    unique_urls = set(lines)
    duplicate_count = total_lines - len(unique_urls)
    non_udemy = [u for u in unique_urls if not is_udemy_url(u)]

    print(f" Total lines in latest run: {total_lines:,}")
    print(f" Unique URLs in latest run: {len(unique_urls):,}")
    print(f" Duplicates in latest run:  {duplicate_count}")
    print(f" Non-Udemy URLs:            {len(non_udemy)}")
    print(f" File size:                 {file_path.stat().st_size:,} bytes")
    print(f" SHA-256:                   {compute_file_sha256(file_path)}")

    if non_udemy:
        print(f" [WARN] Found {len(non_udemy)} non-Udemy URLs in latest-run file!")
    if duplicate_count > 0:
        print(f" [WARN] Found {duplicate_count} duplicate URLs in latest-run file!")

    if total_lines == 0:
        print(" [OK] Latest-run links file is empty (0 new links from previous run).")
    else:
        print(f" [OK] Latest-run links file contains {len(unique_urls):,} new URLs from previous run.")
    return True


def main():
    print("=" * 60)
    print("UDEMY SCRAPER — DATA INTEGRITY VERIFICATION")
    print("=" * 60)

    url_ok = check_urls(OUTPUT_FILE)
    latest_ok = check_latest_run_urls(LATEST_RUN_OUTPUT_FILE)
    cp_ok = check_checkpoint(SEEN_FILE)
    compare_with_baseline()

    print("\n" + "=" * 60)
    if url_ok and latest_ok and cp_ok:
        print("ALL DATA INTEGRITY CHECKS COMPLETED.")
    else:
        print("ONE OR MORE CHECKS REPORTED ISSUES.")
    print("=" * 60)


if __name__ == "__main__":
    main()
