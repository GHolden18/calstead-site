# Backups and recovery

Two layers. Undo is for mistakes, and lives with the data. Backups are for losing the whole thing, and live somewhere else.

| What | Undo | Backup |
| --- | --- | --- |
| Portal database (`0010_undo.sql`) | 90 days of old values, `private.undo(tx)` | `safe.sh db`, nightly |
| AI employees' own files on their computers | `trash/` in the data folder, 30 days | `safe.sh files`, nightly |
| Code | git history | GitHub, plus every clone |

Not copied, on purpose: keys and passwords (make new ones), sign-in sessions, scheduled database jobs (in the migrations),
drawings whose read hasn't finished (they may not have passed the export-control check), and stored files in Supabase
Storage (add them here before the first real upload). The reader deletes the customer's original file after reading it,
so only the page pictures and the quote sheet are kept.

## Set up

1. `age-keygen`: the public half is `BACKUP_LOCK`. The private half is `AGE_KEY`; keep a copy in a password manager.
   **Without it no backup can be opened.**
2. A storage bucket outside Supabase and Orgo (Cloudflare R2), with a bucket lock of 35 days, so nothing can delete or
   overwrite a copy, and a rule that deletes copies after 40 days. Two keys: one that can write, for the computers and
   the nightly job, and an account key that stays with Gabe.
3. A private repository with `safe.sh` and `.github/workflows/backups.yml` (from `backups.yml` here). Secrets: `S3_URL`,
   `S3_KEY_ID`, `S3_SECRET`, `DB_URL` (session pooler, port 5432), `AGE_KEY`. Variables: `BACKUP_LOCK`, `COMPUTERS`.
4. On each AI employee computer, `age` and `safe.sh` in `/root`, the settings in `/root/.backup.env` (mode 600), and in cron:
   `23 6 * * * . /root/.backup.env; /root/safe.sh files <name> <data folders> >> /root/backup.log 2>&1`
   A computer gets the public half of the key only, so a stolen computer can't open old copies.

## Tests

`python3 portal/agent-kit/test_trash.py`. For the migration and `safe.sh`: load every migration into an empty Postgres,
delete a client, `undo`, and compare; then `safe.sh db` and `safe.sh test`.
