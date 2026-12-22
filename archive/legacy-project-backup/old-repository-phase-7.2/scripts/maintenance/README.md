# scripts/maintenance/ — Maintenance Utilities

This directory contains standalone scripts for maintaining project data, creating manual backups, and verifying file integrity.

## Available Scripts

| Script | Purpose | When to Use |
|--------|---------|-------------|
| `create_backup.py` | Create a timestamped backup of checkpoints and URLs | Before running manual tests or full channel rescans |
| `verify_data_integrity.py` | Check hashes, line counts, JSON validity, and duplicates | Periodically or after manual edits to verify state |

## Running

```powershell
# Create an immediate timestamped backup
py -3.12 scripts/maintenance/create_backup.py --label my_tag

# Verify data file integrity
py -3.12 scripts/maintenance/verify_data_integrity.py
```
