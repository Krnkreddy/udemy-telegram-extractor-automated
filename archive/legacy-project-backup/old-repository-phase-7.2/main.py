#!/usr/bin/env python3
"""
main.py — Single application entry point
=========================================

The primary entry point for the Udemy Coupon Scraper.

Usage
-----
    py -3.12 main.py                  Incremental scan (daily use)
    py -3.12 main.py --full           Full historical scan
    py -3.12 main.py --fill-gaps      Recover unscanned historical ranges
    py -3.12 main.py --test           Run offline self-tests
    py -3.12 main.py --limit 100      Limit messages processed
    py -3.12 main.py --channel NAME   Override target channel

For testing:
    py -3.12 -m pytest tests/ -v

For documentation:
    docs/PROJECT_STRUCTURE.md
    docs/HOW_IT_WORKS.md
    docs/INSTALLATION.md
    docs/CONFIGURATION.md
    docs/TROUBLESHOOTING.md
    docs/BACKUP_AND_RECOVERY.md
    docs/DEVELOPMENT.md
    README.md
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# Add src/ to sys.path so that 'import udemy_scraper' works seamlessly
# regardless of whether the package is installed in editable mode or not.
_root = Path(__file__).resolve().parent
_src_dir = _root / "src"

for p in (str(_src_dir), str(_root)):
    if p not in sys.path:
        sys.path.insert(0, p)

from udemy_scraper.cli import main


if __name__ == "__main__":
    asyncio.run(main())
