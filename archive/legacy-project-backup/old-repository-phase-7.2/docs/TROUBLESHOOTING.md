# Troubleshooting

## Common Issues

### `PermissionError: [WinError 5]` during checkpoint save

**Cause:** Transient Windows file lock (e.g., Windows Search Indexer or active antivirus scan inspecting recently written files).

**Solution:** The application implements automated retry logic with exponential backoff (up to 5 attempts) and atomic temporary file replacement (`.tmp` write, flush, `os.fsync`, followed by `os.replace`). If atomic rename encounters a persistent lock, a direct flush-and-sync fallback ensures progress is preserved. No manual system configuration or antivirus exclusion changes are required.

### `Another extractor instance is already running`

**Cause:** A previous run crashed without releasing the lock.

**Solution:**
```powershell
Remove-Item .\.extractor.lock
```

### `ConnectionAbortedError` / `TimeoutError`

**Cause:** Network issue or Telegram server problem.

**Solution:** The extractor retries connections up to 5 times. Check your
network connection and try again.

### `FloodWaitError`

**Cause:** Telegram rate-limits API calls.

**Solution:** The extractor automatically waits the required duration.
Avoid running multiple scans in rapid succession.

### Zero messages visited on incremental run

**Solution:** This was a bug in the legacy script. The current version
uses `min_id=high_water_mark` which works correctly.

### `ModuleNotFoundError: No module named 'telethon'`

**Cause:** Telethon not installed on the correct Python version.

**Solution:**
```powershell
py -3.12 -m pip install telethon
```

### Tests fail with import errors

**Cause:** The `src/` directory is not on the Python path.

**Solution:** Run tests from the project root:
```powershell
py -3.12 -m pytest tests/ -v
```
