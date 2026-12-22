# Configuration Guide

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `TELEGRAM_API_ID` | Yes | Your Telegram API ID (integer) |
| `TELEGRAM_API_HASH` | Yes | Your Telegram API hash (hex string) |
| `TELEGRAM_CHANNEL` | No | Target channel (default: `udemyzap`) |

## Setting Credentials

### Option 1: `.env` file (recommended)

```powershell
copy .env.example .env
# Edit .env with your credentials
```

### Option 2: PowerShell environment variables

```powershell
$env:TELEGRAM_API_ID = "12345678"
$env:TELEGRAM_API_HASH = "your_telegram_api_hash_here"
```

### Option 3: System environment variables

Set them at the system level (required for Task Scheduler):
1. Press Win+R → `sysdm.cpl` → Advanced → Environment Variables
2. Add `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` as system variables.

## Internal Configuration

All tuneable parameters are in `src/udemy_scraper/config.py`:

| Setting | Default | Description |
|---------|---------|-------------|
| `SAVE_INTERVAL` | 50 | Checkpoint frequency (messages between saves) |
| `MAX_SAVE_RETRIES` | 5 | Retry attempts for atomic file replacement |
| `CONNECT_RETRIES` | 5 | Telegram connection retry attempts |
| `CLUSTER_GAP_THRESHOLD` | 500 | Gap detection clustering threshold |
| `NAV_TIMEOUT_MS` | 20000 | Playwright page navigation timeout |
