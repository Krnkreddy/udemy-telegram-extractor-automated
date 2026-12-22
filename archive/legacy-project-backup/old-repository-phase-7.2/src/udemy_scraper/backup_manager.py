"""
backup_manager.py — Backup creation, restoration, and integrity management
==========================================================================

**What this module does:**
    Manages automated and manual backups of critical project data:
    - Checkpoint data (`seen_messages.json` and `seen_messages_backup.json`)
    - Collected URLs (`udemy_links.txt`)

    Provides functions to:
    1. Create timestamped backups in `backups/<timestamp>_<label>/`.
    2. Maintain the quick fallback backup `seen_messages_backup.json`.
    3. Verify data integrity of existing files and backups.
    4. Restore data from a previous backup.
    5. List existing backups and their contents.

**Why it exists:**
    Scraped URLs and processed message IDs represent hours of extraction work.
    Corrupting or losing these files would require re-scanning thousands of
    Telegram messages. Creating backups before significant operations guarantees
    that data can always be recovered.

**Who uses it:**
    - Called automatically before major migrations or deep scans.
    - Used by maintenance scripts in `scripts/maintenance/`.
    - Tested in `tests/test_backup.py`.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from udemy_scraper.config import OUTPUT_FILE, SCRAPER_BACKUPS_DIR, SEEN_FILE
from udemy_scraper.logger import log


def compute_file_sha256(filepath: Path) -> Optional[str]:
    """
    Compute the SHA256 checksum of a file.

    Args:
        filepath: Path to the target file.

    Returns:
        Hex-encoded SHA256 string, or None if the file does not exist.
    """
    if not filepath.exists() or not filepath.is_file():
        return None
    hasher = hashlib.sha256()
    with filepath.open("rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def create_checkpoint_backup(checkpoint_path: Optional[Path] = None) -> Optional[Path]:
    """
    Create a companion backup copy of the checkpoint file.

    This copies `seen_messages.json` to `seen_messages_backup.json` in the
    same directory, ensuring a quick fallback if the primary checkpoint
    is interrupted or corrupted.

    Args:
        checkpoint_path: Path to the checkpoint file (defaults to config.SEEN_FILE).

    Returns:
        Path to the created backup file, or None if the source does not exist.
    """
    source = checkpoint_path or SEEN_FILE
    if not source.exists():
        log.debug("Checkpoint source %s does not exist; skipping companion backup.", source)
        return None

    backup_path = source.with_name("seen_messages_backup.json")
    try:
        shutil.copy2(source, backup_path)
        log.debug("Updated companion checkpoint backup: %s", backup_path.name)
        return backup_path
    except OSError as exc:
        log.warning("Failed to create checkpoint companion backup: %s", exc)
        return None


def create_timestamped_backup(
    label: str = "manual",
    backups_dir: Optional[Path] = None,
) -> Path:
    """
    Create a complete timestamped backup of the current checkpoint and URL database.

    The backup directory is named `backups/YYYY-MM-DD_HHMMSS_<label>/` and contains:
    - `seen_messages.json`
    - `seen_messages_backup.json` (if present)
    - `udemy_links.txt`
    - `manifest.json` with file counts, timestamps, and SHA-256 hashes.

    Args:
        label: Descriptive tag for the backup (e.g. 'pre_migration', 'daily', 'manual').
        backups_dir: Root backups directory (defaults to SCRAPER_BACKUPS_DIR).

    Returns:
        Path to the created timestamped backup directory.
    """
    root_backups = backups_dir or SCRAPER_BACKUPS_DIR
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    folder_name = f"{timestamp}_{label}" if label else timestamp
    target_dir = root_backups / folder_name
    target_dir.mkdir(parents=True, exist_ok=True)

    manifest: Dict[str, Any] = {
        "timestamp": timestamp,
        "label": label,
        "created_at": datetime.datetime.now().isoformat(),
        "files": {},
    }

    files_to_backup = [
        SEEN_FILE,
        SEEN_FILE.with_name("seen_messages_backup.json"),
        OUTPUT_FILE,
    ]

    for source_file in files_to_backup:
        if source_file.exists():
            dest_file = target_dir / source_file.name
            shutil.copy2(source_file, dest_file)
            sha = compute_file_sha256(dest_file)
            size = dest_file.stat().st_size
            manifest["files"][source_file.name] = {
                "size_bytes": size,
                "sha256": sha,
            }
            log.info("Backed up %s (%d bytes) to %s", source_file.name, size, folder_name)

    # Save manifest.json inside the backup directory
    manifest_path = target_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    log.info("Completed timestamped backup at %s", target_dir)
    return target_dir


def verify_backup_integrity(backup_dir: Path) -> bool:
    """
    Verify the integrity of a backup folder using its manifest (or checking file sizes).

    Args:
        backup_dir: Path to the timestamped backup folder.

    Returns:
        True if all backed-up files exist and match their manifest checksums, False otherwise.
    """
    if not backup_dir.exists() or not backup_dir.is_dir():
        log.error("Backup directory %s does not exist", backup_dir)
        return False

    manifest_path = backup_dir / "manifest.json"
    if not manifest_path.exists():
        # Fallback: check if at least one critical data file exists and is non-empty
        cp = backup_dir / "seen_messages.json"
        urls = backup_dir / "udemy_links.txt"
        valid = (cp.exists() and cp.stat().st_size > 0) or (urls.exists() and urls.stat().st_size > 0)
        return valid

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for filename, info in manifest.get("files", {}).items():
            fpath = backup_dir / filename
            if not fpath.exists():
                log.error("Missing file in backup: %s", fpath)
                return False
            expected_sha = info.get("sha256")
            if expected_sha and compute_file_sha256(fpath) != expected_sha:
                log.error("Checksum mismatch for %s in backup %s", filename, backup_dir.name)
                return False
        return True
    except (OSError, json.JSONDecodeError) as exc:
        log.error("Failed to parse manifest in %s: %s", backup_dir, exc)
        return False


def restore_backup(
    backup_dir: Path,
    dest_seen_file: Optional[Path] = None,
    dest_output_file: Optional[Path] = None,
) -> bool:
    """
    Restore data files from a backup directory.

    Args:
        backup_dir: The backup directory to restore from.
        dest_seen_file: Destination path for seen_messages.json (defaults to SEEN_FILE).
        dest_output_file: Destination path for udemy_links.txt (defaults to OUTPUT_FILE).

    Returns:
        True if restoration succeeded, False otherwise.
    """
    if not verify_backup_integrity(backup_dir):
        log.error("Cannot restore from corrupted or incomplete backup: %s", backup_dir)
        return False

    seen_dest = dest_seen_file or SEEN_FILE
    output_dest = dest_output_file or OUTPUT_FILE

    seen_src = backup_dir / "seen_messages.json"
    backup_seen_src = backup_dir / "seen_messages_backup.json"
    output_src = backup_dir / "udemy_links.txt"

    try:
        if seen_src.exists():
            seen_dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(seen_src, seen_dest)
            log.info("Restored %s -> %s", seen_src, seen_dest)

        if backup_seen_src.exists():
            shutil.copy2(backup_seen_src, seen_dest.with_name("seen_messages_backup.json"))

        if output_src.exists():
            output_dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(output_src, output_dest)
            log.info("Restored %s -> %s", output_src, output_dest)

        return True
    except OSError as exc:
        log.error("Restoration failed: %s", exc)
        return False


def list_backups(backups_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """
    List all available backups in the backups directory.

    Returns:
        List of dictionaries with folder name, path, creation time, and file count.
    """
    root_backups = backups_dir or SCRAPER_BACKUPS_DIR
    if not root_backups.exists():
        return []

    results: List[Dict[str, Any]] = []
    for entry in sorted(root_backups.iterdir(), reverse=True):
        if entry.is_dir():
            manifest_file = entry / "manifest.json"
            label = "unknown"
            if manifest_file.exists():
                try:
                    data = json.loads(manifest_file.read_text(encoding="utf-8"))
                    label = data.get("label", "manifest")
                except Exception:
                    pass

            file_count = len(list(entry.glob("*.*")))
            results.append({
                "name": entry.name,
                "path": str(entry.resolve()),
                "label": label,
                "file_count": file_count,
            })
    return results
