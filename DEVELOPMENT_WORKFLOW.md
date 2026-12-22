# Development workflow

This repository is the primary source of truth for the project. Completed, authorized work is published here as it is finished. Set by the operator on 2026-12-22.

## Steps for each task

1. **Inspect first.** Check the branches, latest commits and open work on GitHub, and the branch, HEAD, index and changed files of the local project. Stop on anything unexpected.
2. **Read the context.** Start with [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) and the reports it links for the component.
3. **Work on one bounded component at a time.** Do only what the operator authorized.
4. **Preserve everything else.** Keep unrelated changes, and check the protected files listed in PROJECT_CONTEXT.md before and after.
5. **Update the documentation.** Write or update the implementation report and PROJECT_CONTEXT.md with each task.
6. **Test and scan.** Run the relevant tests and a secret scan over every file to be published. State the environment, and never present Linux results as Windows evidence.
7. **Review the exact file list.** Stage files by name and read the staged list before committing. Do not use `git add .` or `git add -A`.
8. **Commit and push.** Use a clear message and a dedicated branch started from `main`. Afterwards, compare the remote commit and the published file hashes with the local ones.
9. **Record the result.** Put the commit SHA, branch, test results and report links in the publication log in PROJECT_CONTEXT.md. A commit cannot contain its own SHA, so record it in a following commit or in the report.
10. **Stop for operator review** at each component acceptance boundary. Do not start the next component or call work accepted without the operator's decision.

## What automatic publication does and does not cover

Completed work is published without asking again only when all of these are true:

- The operator authorized the component.
- The files are within that scope.
- The secret scan and the file review passed.
- Protected data is unchanged.

It never covers unrelated work, merging into `main`, force pushes, rewriting history, replacing or deleting branches, or overwriting existing files without comparing them. If work is not authorized for publication, keep it local and explain why.

## Never publish

- `.env` files, API IDs and hashes, tokens, passwords, cookies, private keys
- `credentials.dpapi` or anything from the credential store
- `.session` and `.session-journal` files, session strings, authorization keys
- Telegram account data, phone numbers or user-specific data
- `data/`, `sessions/`, `backups/`, `logs/`, `dist/`, databases and checkpoints
- Virtual environments, caches, temporary files and machine-specific settings
- Files with known exposed credentials, even if Git tracked them before

Use placeholders in configuration examples. If a file has to be sanitized, say so in the report and record the original hash.

## If something goes wrong

- **Secret found before pushing:** remove the file from the commit and report it without repeating the value.
- **Secret found after pushing:** tell the operator at once. A new commit does not remove it from history, and only the operator decides on replacing credentials or cleaning history.
- **Protected file changed, unexpected history or conflicting content:** stop and report. Do not restore, reset or overwrite.

## Old repository

`Krnkreddy/Udemy-Coupon-Scraper-from-CourseFolder-Telegram` is a historical source. Do not push to it, change its settings or alter its history.
