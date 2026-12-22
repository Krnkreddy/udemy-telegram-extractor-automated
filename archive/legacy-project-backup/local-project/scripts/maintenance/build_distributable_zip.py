"""
scripts/maintenance/build_distributable_zip.py
==============================================
Creates a clean, distributable ZIP archive of the project.
Strictly excludes:
- Protected DPAPI stores and lock/temp sidecars (credentials.dpapi, *.dpapi, *.dpapi.*, .credentials.dpapi.lock, .credentials.lock)
- Telegram session files and SQLite sidecars (*.session, *.session-journal, *.session-wal, *.session-shm)
- Environment secret files (.env)
- Execution logs (*.log)
- Historical backups (backups/)
- Pytest and Python cache folders (__pycache__, .pytest_cache)
- Lock files and temporary files
- Live production data files (keeps clean directory structure via README files)
"""

from pathlib import Path
import os
from typing import Optional
import zipfile

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DIST_DIR = PROJECT_ROOT / "dist"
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
    ".credentials.dpapi.lock",
    ".credentials.lock",
    "credentials.dpapi",
    "latest_run_links.txt",
    "opened_links.sqlite3",
    "opened_links.sqlite3-wal",
    "opened_links.sqlite3-shm",
    "seen_messages.json",
    "seen_messages_backup.json",
    "udemy_links.txt",
    "udemy_seen_ids.json",
}

_EXCLUDE_FILE_NAMES_LOWER = {name.lower() for name in EXCLUDE_FILE_NAMES}

EXCLUDE_SUFFIXES = {
    ".dpapi",
    ".session",
    ".session-journal",
    ".session-wal",
    ".session-shm",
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
    ".lock",
}


def is_excluded_archive_path(rel_path: Path) -> bool:
    """
    Return True if ``rel_path`` must be excluded from distributable ZIP archives.

    Inspects exact filenames, trailing suffixes, and multi-suffix protected
    patterns (such as ``*.dpapi.*`` and session/SQLite sidecar variants) rather
    than relying on ``Path.suffix`` alone.
    """
    if any(part in EXCLUDE_DIRS or part.startswith(".") for part in rel_path.parts[:-1]):
        return True

    name_lower = rel_path.name.lower()
    if rel_path.name in EXCLUDE_FILE_NAMES or name_lower in _EXCLUDE_FILE_NAMES_LOWER:
        return True

    if rel_path.suffix.lower() in EXCLUDE_SUFFIXES:
        return True

    suffixes_lower = {s.lower() for s in rel_path.suffixes}
    if (
        name_lower.endswith(".dpapi")
        or ".dpapi." in name_lower
        or ".dpapi" in suffixes_lower
        or name_lower.endswith((".session", ".session-journal", ".session-wal", ".session-shm"))
        or any(s.startswith((".session", ".dpapi")) for s in suffixes_lower)
    ):
        return True

    return False


def build_zip(
    source_root: Optional[Path] = None,
    output_zip: Optional[Path] = None,
) -> Path:
    root_dir = Path(source_root).resolve() if source_root is not None else PROJECT_ROOT
    target_zip = Path(output_zip).resolve() if output_zip is not None else ZIP_PATH
    target_zip.parent.mkdir(parents=True, exist_ok=True)

    included = []
    if target_zip.exists():
        target_zip.unlink()

    with zipfile.ZipFile(target_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, dirs, files in os.walk(root_dir):
            # Prune excluded directories in-place
            dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]

            for fname in files:
                fpath = Path(root) / fname
                rel = fpath.relative_to(root_dir)

                if is_excluded_archive_path(rel):
                    continue

                zf.write(fpath, arcname=str(rel))
                included.append(str(rel))

    print(f"Successfully created: {target_zip.name}")
    print(f"Total files included: {len(included)}")
    print(f"Archive size:         {target_zip.stat().st_size:,} bytes")
    return target_zip


if __name__ == "__main__":
    build_zip()
