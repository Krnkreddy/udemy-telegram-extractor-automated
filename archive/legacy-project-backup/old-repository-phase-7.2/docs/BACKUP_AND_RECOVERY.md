# Backup and Recovery

## Critical Files

| File | Location | Purpose | Can be regenerated? |
|------|----------|---------|---------------------|
| `udemy_links.txt` | `data/urls/` | All collected URLs | Only by re-scanning the channel |
| `seen_messages.json` | `data/checkpoints/` | Extraction state | Only by re-scanning the channel |
| `.session` files | `sessions/` | Telegram auth | By re-authenticating |

## Automatic Safety Backups

The application automatically creates and verifies a timestamped snapshot in `backups/<timestamp>_pre_run/` before every scan execution (`run_incremental`, `run_full_scan`, `run_fill_gaps`).

- **Pre-Run Snapshot**: Copies `seen_messages.json`, `seen_messages_backup.json`, and `udemy_links.txt` into `backups/`.
- **Integrity Verification**: Generates a `manifest.json` containing SHA-256 hashes and verifies every file immediately.
- **Fail-Safe Abort**: If backup creation or verification fails, the application aborts immediately before modifying any live state or checkpoints.
- **Companion Checkpoint Backup**: In addition, every checkpoint save maintains `data/checkpoints/seen_messages_backup.json` to survive power loss.

## Manual Backup

```powershell
# Run the automated backup maintenance utility
py -3.12 scripts/maintenance/create_backup.py --label manual_check
```

## Data Integrity Verification

```powershell
# Verify all checksums, URL validity, and checkpoint consistency
py -3.12 scripts/maintenance/verify_data_integrity.py
```

## Recovery from Checkpoint Corruption

If `seen_messages.json` is corrupted, the extractor automatically tries
the backup file `seen_messages_backup.json`. To manually recover:

```powershell
Copy-Item data/checkpoints/seen_messages_backup.json data/checkpoints/seen_messages.json
```

## Recovery from Interrupted Scan

If a scan is interrupted (Ctrl+C, crash, power failure):
- The checkpoint is saved periodically (every 50 messages).
- The high-water mark is NOT advanced on interrupted scans.
- The next run will re-process the interrupted range safely.
- Already-seen messages are skipped efficiently.
