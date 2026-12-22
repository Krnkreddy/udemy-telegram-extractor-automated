"""
scripts/utilities/open_links.py — Open collected Udemy URLs in default browser
=============================================================================

PURPOSE
-------
Reads collected Udemy coupon links from `data/urls/udemy_links.txt`
and opens them in your default web browser (with a configurable delay).

RUN
---
py scripts/utilities/open_links.py
py scripts/utilities/open_links.py --limit 10
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import webbrowser
from pathlib import Path

# Add src to sys.path
_root = Path(__file__).resolve().parent.parent.parent
if str(_root / "src") not in sys.path:
    sys.path.insert(0, str(_root / "src"))

from udemy_scraper.config import OUTPUT_FILE, PROJECT_ROOT


def open_udemy_links(limit: int | None = None, delay: float = 1.0):
    # Search for udemy_links.txt in data/urls/ first, then fallback to project root
    candidate_paths = [
        OUTPUT_FILE,
        PROJECT_ROOT / "udemy_links.txt",
        Path("udemy_links.txt"),
    ]

    file_path = None
    for cp in candidate_paths:
        if cp.exists() and cp.stat().st_size > 0:
            file_path = cp
            break

    if not file_path:
        print("[-] File 'udemy_links.txt' not found in data/urls/ or project root.")
        return

    # Read links
    with file_path.open("r", encoding="utf-8") as f:
        links = [line.strip() for line in f if line.strip()]

    if not links:
        print("[!] No links found in 'udemy_links.txt'.")
        return

    to_open = links[:limit] if limit else links
    print(f"[OK] Found {len(links):,} total links in {file_path.name}.")
    print(f"[+] Opening {len(to_open)} link(s) in browser (delay: {delay}s)...")

    for i, link in enumerate(to_open, 1):
        print(f"[{i}/{len(to_open)}] Opening: {link}")
        webbrowser.open_new_tab(link)
        time.sleep(delay)

    print("[DONE] Finished opening links.")


def main():
    parser = argparse.ArgumentParser(description="Open collected Udemy coupon URLs in default browser")
    parser.add_argument("--limit", type=int, default=None, help="Maximum number of links to open")
    parser.add_argument("--delay", type=float, default=1.0, help="Delay in seconds between opening tabs (default: 1.0)")
    args = parser.parse_args()

    open_udemy_links(limit=args.limit, delay=args.delay)


if __name__ == "__main__":
    main()
