"""
scripts/maintenance/create_backup.py
====================================

PURPOSE
-------
Create an immediate timestamped backup of the current checkpoint files
and URL database into the `backups/` directory.

RUN
---
py scripts/maintenance/create_backup.py
py scripts/maintenance/create_backup.py --label my_backup_tag
"""

import argparse
import sys
from pathlib import Path

# Add src to sys.path so we can import udemy_scraper
_root = Path(__file__).resolve().parent.parent.parent
if str(_root / "src") not in sys.path:
    sys.path.insert(0, str(_root / "src"))

from udemy_scraper.backup_manager import create_timestamped_backup


def main():
    parser = argparse.ArgumentParser(description="Create a timestamped backup of scraper data")
    parser.add_argument("--label", default="manual", help="Label tag for backup folder")
    args = parser.parse_args()

    print(f"Creating backup with label '{args.label}'...")
    backup_path = create_timestamped_backup(label=args.label)
    print(f"[OK] Backup created successfully at:\n  {backup_path}")


if __name__ == "__main__":
    main()
