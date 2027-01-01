# Udemy and Telegram application: core and database

Phase 1 and parts of Phase 2 of the daily-use application. It stores Telegram messages, their links, a
processing queue and verified Udemy links in one local SQLite database.

It does **not** open a browser, show a window or run on a schedule. Those are later phases. The code that
reads Telegram channels exists, but no command uses it yet, and there is no sign-in.
The existing scripts (`main.py`, `enroll_now_extractor.py`) do not use the application.

It needs Python 3.11 or newer. The commands need no other packages. Only `telegram/client.py` needs
Telethon, in exactly the version in `requirements-app.txt`: other versions keep the addresses of buttons
elsewhere.

## Commands

From the root of the repository, in PowerShell:

```powershell
$env:PYTHONPATH = "src"
py -3.12 -m udemy_app init
py -3.12 -m udemy_app status
py -3.12 -m udemy_app queue
py -3.12 -m udemy_app check
py -3.12 -m udemy_app backup
py -3.12 -m udemy_app verify-backup "C:\full\path\to\backup.sqlite3"
```

| Command | What it does |
| --- | --- |
| `init` | Creates the database. Backs up and then updates an older one. Safe to repeat. |
| `status` | Shows the data folder, the schema version and the number of records |
| `queue` | Shows the number of jobs in each status |
| `check` | Runs SQLite's integrity check, the reference check and the result check |
| `backup` | Creates a new, checked backup |
| `verify-backup` | Checks a backup and rehearses a restore in a temporary copy |

The exit code is 0 for success, 1 for an error and 2 for wrong usage. Only `init` creates a database.

## Data folder

The first of these that is set is used:

1. `--data-dir` before the command
2. the environment variable `UDEMY_TELEGRAM_DATA_DIR`
3. on Windows `%LOCALAPPDATA%\UdemyTelegram`; for development, `~/.local/share/UdemyTelegram` on Linux
   and `~/Library/Application Support/UdemyTelegram` on macOS

Relative paths and folders inside a Git repository are refused. There is no fallback to the current
folder. On Windows, network paths (`\\server\...`, also with mixed slashes), links that lead to one and
drives that Windows reports as network drives are refused, because SQLite's write mode needs a local disk.

The folder holds `udemy_telegram.sqlite3` (while in use also `-wal` and `-shm` files, which belong to
it), `backups`, `logs` and `exports`. The last two are still empty in this phase.

## Structure

| Folder | Content |
| --- | --- |
| `domain` | Rules without a database: statuses and addresses |
| `storage` | Connection, transactions, schema, migrations, backup |
| `services` | Discovery, queue and results, runs, settings, channels, collection |
| `telegram` | `gateway.py`: what the collector needs from Telegram. `client.py`: the same with Telethon |
| `cli` | The commands |

## Statuses

| From | To |
| --- | --- |
| `discovered` | `queued`, `skipped` |
| `queued` | `processing`, `skipped` |
| `processing` | `opened`, `retry_pending`, `failed` |
| `opened` | `completed`, `retry_pending`, `failed` |
| `retry_pending` | `processing` when due, `queued` by the user, `skipped` |
| `failed`, `skipped` | `queued` by the user |
| `completed` | nothing |

- A worker owns a claimed job for 5 minutes and can extend that. After a crash the claim expires, and
  the next `claim_next` takes the job back. This counts as a failure.
- After a failure a job waits 1 minute, then 10 minutes. The third failure makes it `failed`.
- `completed` needs a saved result. The database itself refuses it otherwise.
- A job can only be completed after its page was opened. Each result must be an exact Udemy course
  address, and a redirect must have ended at the saved final address. Observing the page correctly is the
  task of the later browser phase.

## Addresses

The original address is always kept. A second, normalized form finds repeated links:

- Changed: scheme and host in lower case, default port and `#fragment` removed, other scripts encoded.
- Removed: only `utm_*`, `fbclid`, `gclid`, `gclsrc`, `dclid`, `msclkid`, `yclid`, `igshid`, `mc_cid`,
  `mc_eid`, `_ga` and `_gl`.
- Kept exactly: path, upper and lower case, order and all other parameters, including coupons.
- Refused: anything but `http` and `https`, user names or passwords, numeric and local hosts, spaces,
  control characters, backslashes, more than 4096 characters.

Addresses are stored as they were posted, including their parameters. Treat the database and its backups
as private files.

## Reading Telegram

- Telegram's list of messages cannot show that one is missing. So `telegram/client.py` asks for every number
  that the list leaves out before the reading position moves. A number without an answer is never skipped.
- These extra requests are needed only where messages were deleted. If a number never gets an answer, its
  channel stays at this place. Other channels continue.
- Every run reads the newest 100 messages of a channel again, to find links that were added by an edit. If more
  than 99 numbers are missing between them, it reads only the messages after the 100th missing number, counted
  back from the newest message. Later runs do not make up for that. New messages are always collected.
- It is **not** tested with the real Telegram yet. Telegram itself could call an existing message deleted.
- The computer's clock may differ from Telegram's time by at most 60 seconds. This is checked before each request,
  after its answer, and again for the time that is saved with the messages. Otherwise the run ends and this answer
  is not saved (`wrong_clock`), because the first seven days and all saved times depend on the clock.
- If Telegram asks the program to wait, the end of the wait is saved with the computer's clock. Setting the clock
  back can make the wait longer than Telegram asked for: the program cannot know how much of it is over, so the
  whole wait can begin again. Setting the clock forward can end it early. Telegram can then ask for a new wait.
- A message whose content exists only in Telegram's new rich form is recorded as unreadable.

## Migrations and backups

Each migration runs in one transaction. A published migration must never change: add a new one to
`storage/migrations.py`. A database from a newer version, from another program or with a different
migration history is refused without a change.

Backups are never deleted automatically.

## Restore a backup

There is no restore command yet. Close the application and all its commands first. Then run these steps
one by one in PowerShell, from the root of the repository, and stop if one reports an error:

```powershell
$ErrorActionPreference = 'Stop'
$env:PYTHONPATH = "src"
$data = "$env:LOCALAPPDATA\UdemyTelegram"
$backup = "$data\backups\NAME-OF-THE-BACKUP.sqlite3"
$old = "$data\before-restore-$(Get-Date -Format yyyyMMdd-HHmmss)"
$files = "", "-wal", "-shm", "-journal" | ForEach-Object { "$data\udemy_telegram.sqlite3$_" }

# 1. Check the backup
py -3.12 -m udemy_app --data-dir $data verify-backup $backup

# 2. Move the current database away, together with the companion files that exist
New-Item -ItemType Directory $old
$files | Where-Object { Test-Path -LiteralPath $_ } | ForEach-Object { Move-Item -LiteralPath $_ $old }

# 3. This must show 0. If not, stop: a program still uses the database
@($files | Where-Object { Test-Path -LiteralPath $_ }).Count

# 4. Put the backup in place
Copy-Item -LiteralPath $backup "$data\udemy_telegram.sqlite3"

# 5. Prepare the restored database, check it and look at the numbers
py -3.12 -m udemy_app --data-dir $data init
py -3.12 -m udemy_app --data-dir $data check
py -3.12 -m udemy_app --data-dir $data status
```

- `$ErrorActionPreference = 'Stop'` turns errors of PowerShell's own commands, such as a file that cannot be
  moved, into full stops. It does not cover the `py` commands: after each of them `$LASTEXITCODE` must be 0.
  If you paste all lines at once, PowerShell may continue after an error, so run them one by one.
- `init` is required. A backup is a single file without SQLite's write-ahead mode (WAL), and `init` turns
  that mode on again. Without it, a reading program can block a writing one.
- `udemy_telegram.sqlite3-wal`, `-shm` and `-journal` may exist after a crash. They belong to the database
  next to them and can hold its newest data. Move them together with it, and never delete them or leave
  them beside the restored file: SQLite could apply them to the wrong database and damage it.
- Keep the `before-restore-...` folder until you are sure that the restored data is right.

## Tests

```powershell
py -3.12 -m pytest tests/app
```

Run this from the root of the repository. The tests use only temporary folders and need `pytest`. The tests of
`telegram/client.py` also need Telethon and are skipped without it. None of them uses the network.
