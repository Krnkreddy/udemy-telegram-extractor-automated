"""
scripts/maintenance/build_distributable_zip.py
==============================================
Creates a clean, distributable ZIP archive of the project.
Strictly excludes:
- Telegram session files (*.session, *.session-journal)
- Environment secret files (.env)
- Execution logs (*.log)
- Historical backups (backups/)
- Pytest and Python cache folders (__pycache__, .pytest_cache)
- Lock files and temporary files
- Live production data files (keeps clean directory structure via README files)
"""

from pathlib import Path
import os
import zipfile

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DIST_DIR = PROJECT_ROOT / "dist"
DIST_DIR.mkdir(exist_ok=True)
ZIP_PATH = DIST_DIR / "udemy_coupon_scraper_hardened.zip"

EXCLUDE_DIRS = {
    "__pycache__",
    ".pytest_cache",
    "backups",
    "dist",
    "venv",
    ".venv",
    ".git",
    ".idea",
    ".vscode",
}

EXCLUDE_FILE_NAMES = {
    ".env",
    ".extractor.lock",
    "opened_links.lock",
    "latest_run_links.txt",
    "opened_links.sqlite3",
    "opened_links.sqlite3-wal",
    "opened_links.sqlite3-shm",
    "seen_messages.json",
    "seen_messages_backup.json",
    "udemy_links.txt",
    "udemy_seen_ids.json",
}

EXCLUDE_SUFFIXES = {
    ".session",
    ".session-journal",
    ".log",
    ".tmp",
    ".pyc",
    ".pyo",
    ".orig",
    ".sqlite3",
    ".sqlite3-wal",
    ".sqlite3-shm",
    ".db",
    ".bak",
}


def build_zip() -> Path:
    included = []
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()

    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(PROJECT_ROOT):
            # Prune excluded directories in-place
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]

            for fname in files:
                fpath = Path(root) / fname
                rel = fpath.relative_to(PROJECT_ROOT)

                # Skip root-level legacy data copies
                if fname in EXCLUDE_FILE_NAMES:
                    continue
                if fpath.suffix.lower() in EXCLUDE_SUFFIXES:
                    continue
                if any(part in EXCLUDE_DIRS for part in rel.parts):
                    continue

                zf.write(fpath, arcname=str(rel))
                included.append(str(rel))

    print(f"Successfully created: {ZIP_PATH.name}")
    print(f"Total files included: {len(included)}")
    print(f"Archive size:         {ZIP_PATH.stat().st_size:,} bytes")
    return ZIP_PATH


if __name__ == "__main__":
    build_zip()
