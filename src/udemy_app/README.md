# Udemy and Telegram application: core and database

Phase 1 and parts of Phase 2 of the daily-use application. It stores Telegram messages, their links, a
processing queue and verified Udemy links in one local SQLite database.

It does **not** open a browser, show a window or run on a schedule. Those are later phases. You can sign in
to Telegram, check your channels and collect the links of their new messages.
**None of this has been tested with the real Telegram. All tests use a simulated one.**
The existing scripts (`main.py`, `enroll_now_extractor.py`) do not use the application.

It needs Python 3.11 or newer. The commands for the database need no other packages. `login`, `logout` and
`channels` need the packages in `requirements-app.txt`, in exactly these versions: other versions of Telethon
keep the addresses of buttons elsewhere.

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
| `login` | Signs in to Telegram and saves the sign-in encrypted. Only on Windows |
| `logout` | Ends the session at Telegram, then deletes the saved sign-in |
| `logout --local-only` | Deletes only the saved sign-in, after you type `DELETE`. Does not contact Telegram |
| `channels check` | Checks at Telegram if each source can be read |
| `channels find` | Shows the channels and groups that you have joined. Saves nothing |
| `channels find --source NAME` | The same, and then you choose the channel of one source |
| `channels collect` | Reads the new messages of all sources and saves their links |
| `channels collect --source NAME` | The same for one source. Can be repeated |
| `channels collect --max-pages N` | Stops each source after N pages. The next run continues there |

The exit code is 0 for success, 1 for an error and 2 for wrong usage. `channels check` gives 0 only if **every**
source was checked and is accessible. `channels collect` gives 0 only if **every** chosen source was read
completely. Only `init` creates a database.

## Sign in to Telegram

Only `login`, `logout` and `channels` contact Telegram. Run them yourself in a terminal window: they ask
questions there. Never give your code or password to anybody, also not in a chat.

```powershell
py -3.12 -m pip install -r requirements-app.txt
$env:PYTHONPATH = "src"
py -3.12 -m udemy_app init
py -3.12 -m udemy_app login
py -3.12 -m udemy_app channels check
```

1. **API ID and hash.** They are read from the environment (`TG_API_ID` and `TG_API_HASH`) or from the file
   `.env` in the root of the repository, like in the existing scripts. They are never stored or shown.
2. **Questions.** `login` asks for the phone number with country code, for the code from Telegram, and for the
   two-step password if the account has one. The password stays invisible. There is no sign-in by QR code.
3. **Result.** In Telegram under *Settings > Devices* the session is called `UdemyTelegram`.

**What is saved:** one file, `telegram\session.dpapi` in the data folder. It holds the session and the access
values of your sources. Windows encrypts it for your Windows user (DPAPI). There is no other copy: not in the
database, not in backups, not in logs. Phone number, code and password are not saved.

**What this does not protect from:** programs that run as the same Windows user can decrypt the file, as you can.
Whoever has the session can use your Telegram account.

- Without DPAPI, for example on Linux, `login` refuses before it asks anything. Nothing is saved unencrypted.
- If the sign-in cannot be saved, or an answer of Telegram gets lost, the program asks Telegram to end the new
  session again. If Telegram does not confirm that, the message tells you to end it under *Settings > Devices*.
- Just before Telegram is asked to sign you in, the session is saved in the same encrypted file, marked as
  unfinished. If the program is killed in that moment, or its window is closed, the next command tells you to run
  `logout`. It ends that session. An unfinished sign-in is never used for anything else.
- `logout` deletes the file only if Telegram confirms the end, or says that the session does not exist any more.
  In all other cases the file stays, so that you can try again.
- `logout --local-only` is for a file that cannot be used any more. The session itself stays active until you end
  it under *Settings > Devices*.
- If Telegram asks the program to wait, the time is saved, and nothing is sent before it is over.
- A code that Telegram sends by email or as a missed call is not supported.

## Sources

`init` configures these six sources: `@Free_open_source_knowledge_group`, `@coursefolder`, `@Udemy4U`, `@Udemy4`,
`@discudemy_com` and `@udemyzap`. A source can be a public channel, or a private channel or group that you have
already joined. The program **never** joins one, asks for a membership or uses an invitation.

`channels check` looks for each source in this order:

1. by the number of the channel and the saved access value. This works after a change of the name
2. by its exact public name. If the number is already known, the channel must have this number
3. in your own list of chats, by number or exact public name. Other chats are neither shown nor saved

Names can change hands. If the database already knows a channel by the name of a source, for example from an older
version, only that channel is accepted. If it knows several, you choose one with `channels find --source NAME`.

A title is never enough. To see if a channel can be read, the program asks for its newest message and throws the
answer away.

| Status | Meaning |
| --- | --- |
| `unchecked` | Not checked since the last sign-in or sign-out |
| `accessible` | Messages could be read. It also says if you are not a member |
| `membership required` | The channel is private. Telegram answers the same if you were removed from it |
| `inaccessible` | You are banned, the access is refused, or it is an old basic group |
| `resolution error` | Not found, the name belongs to another channel, a duplicate, or no clear answer |

`status` shows the last results with their times, without contacting Telegram. If a check ends early, for example
because Telegram asks to wait, the other sources are shown as `NOT CHECKED in this run`.

After a new sign-in every source is `unchecked`, because Telegram gives other access values to it. The numbers of
the channels stay valid.

`channels find --source NAME` is for a private channel without a public name, or for a source whose name does not
lead to its channel any more. You choose the channel by its place in the list. A name that does not exist yet adds
a source after you type `ADD`. It is only a label and must not begin with `@`. Names are the same in upper and
lower case. In PowerShell, write names with `@` in quotes: `"@coursefolder"`.

Old basic groups are not supported. In Telegram, such a group can be changed into a supergroup by its owner.

## Collect messages

```powershell
py -3.12 -m udemy_app channels collect
py -3.12 -m udemy_app channels collect --source coursefolder --source udemyzap
py -3.12 -m udemy_app channels collect --max-pages 5
```

The command reads the sources one after the other, and for each one only what is new since the last run. The first
run goes back exactly seven days. It saves CourseFolder links, direct Udemy course links and links with a label such
as "Enroll now" as jobs. It opens and redeems none of them. Other links are only counted.

**Which sources.** All configured sources, or those that `--source` names. Only sources that the last
`channels check` could read are asked for messages. So after a sign-in run `channels check` first. The command
never searches for a lost channel, joins one or asks for a membership.

**Result of each source**

| Result | Meaning |
| --- | --- |
| `completed` | Everything up to the newest message was read and saved |
| `no new messages` | The same, but there was nothing new |
| `completed with known gaps` | Read up to the newest message, but single messages could not be read, now or earlier |
| `partially completed` | A part is saved. The next run continues there |
| `failed` | No message was saved in this run |
| `membership required`, `inaccessible`, `resolution error` | The source cannot be read, as of the last check or as Telegram says now |
| `skipped` | The channel is disabled in the database |
| `not attempted` | The source was not checked yet, or the run ended before it |

Only the first two count as success. If one chosen source has any other result, the command ends with the exit
code 1, says `NOT complete`, and the run is saved as `failed`, or as `stopped` after Ctrl+C or a wait that Telegram
asks for. The other sources are still read, unless the problem concerns all of them: the account, the
database, the clock or a long wait.

**Numbers.** `new messages` were read for the first time. `known links` were found before in another message or
place. `repeated messages` are earlier ones that were looked at again and had not changed. `updated messages` were
edited since, or could not be read before.

**Unresolved messages.** A message that cannot be read does not stop the others, and everything else is saved. The
message itself stays an open gap. The program asks for it up to 5 times, with at least 10 minutes in between, and
then gives up. The gap stays in the database and in the result of every later run with its number, and the exit
code stays 1, because links can be missing. There is no command that hides it.

A gap is closed only if the message is read after all, or if Telegram says that it was deleted. After the 5 attempts
that can only happen while the message is among the newest 100, because every run reads these again. An older one
stays open.

**Reading position.** For each channel the database keeps the number up to which everything is saved. A page of up to
100 messages and the new position are saved in one transaction. So after a crash, Ctrl+C, a lost connection or a
database error the next run continues after the last saved page. Nothing is left out, and nothing is saved twice:
a message is identified by its channel and its number, a link by its kind and its normalized address.

- An edited message is read again if it is among the newest 100 messages. Its new links are added, and links that the
  edit removed stay. Messages that Telegram deleted later stay too.
- The end of a run is fixed when it reads the newest messages of a source. Messages that arrive later belong to the
  next run. Each answer must move the position forward, otherwise the source ends with an error. So no run is endless.
- A lost connection or an incomplete answer is repeated up to 4 times with pauses of 2 to 16 seconds. There is
  a pause of one second between two pages. Waits that Telegram asks for are respected: up to 60 seconds within the
  run, longer ones end it, and no request is sent before they are over.

**What it does not show.** The output holds names of sources, counts, reasons and the numbers of unresolved
messages. It never holds texts of messages, addresses, titles or numbers of channels, or anything of the sign-in.

**Limits.** It was never tested with the real Telegram: the real limits for requests, the real behaviour with
deleted messages and the time for a large channel are unknown. Nothing starts it automatically.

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
it), `backups`, `logs` and `exports`. The last two are still empty in this phase. `telegram` exists only after a
sign-in. The empty file `collector.lock` makes sure that only one command uses Telegram at a time.

## Structure

| Folder | Content |
| --- | --- |
| `domain` | Rules without a database: statuses and addresses |
| `storage` | Connection, transactions, schema, migrations, backup |
| `services` | Discovery, queue and results, runs, settings, sources, channels, collection. `source_collection.py` leads from the sources to `collector.py`, which reads the channels and saves each page with `collection.py` |
| `telegram` | `gateway.py`: what the collector needs from Telegram. `client.py`: the same with Telethon. `credentials.py`, `session_store.py`, `sign_in.py`, `channel_finder.py`: see the sections above |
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

A migration cannot be undone in place. Before an update `init` makes a backup, and the earlier version of the
application can still use that one.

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
Telegram also need the packages in `requirements-app.txt` and are skipped without them. All their phone numbers,
codes, passwords and sessions are invented, and none of them uses the network: a guard in `conftest.py` stops every
connection to another computer and lets the test fail. Those of the real encryption run only on Windows.
