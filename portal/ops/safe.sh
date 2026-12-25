#!/usr/bin/env bash
# Nightly locked copies of everything Calstead holds for clients, and the test that proves they open.
#   safe.sh db                      copy the portal database
#   safe.sh files <name> <dir>...   copy folders (an AI employee's computer); run as the user that owns them
#   safe.sh check <name>...         fail if any of these has no copy from the last 26 hours
#   safe.sh test                    open the newest database copy in an empty database ($TEST_DB) and compare every table's row count
#   safe.sh get <name> <file>       download and unlock the newest copy (needs AGE_KEY)
# Copies are locked with `age` before they leave the machine, so the storage company can't read them.
# Settings: BACKUP_LOCK (age1... public key), S3_URL (https://<account>.r2.cloudflarestorage.com/<bucket>), S3_KEY_ID, S3_SECRET
#           db: DB_URL (session pooler, port 5432)   test, get: AGE_KEY (the private key), TEST_DB
set -euo pipefail
umask 077
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
s3() { curl -fsS --retry 4 --aws-sigv4 "aws:amz:auto:s3" -K <(printf 'user = "%s:%s"\n' "$S3_KEY_ID" "$S3_SECRET") "$@"; }

put() { # name file
  local at="$1/$(date -u +%Y-%m-%dT%H%M%SZ).age"
  age -r "$BACKUP_LOCK" -o "$work/locked" "$2"
  s3 -T "$work/locked" -H "x-amz-content-sha256: $(sha256sum "$work/locked" | cut -d' ' -f1)" "$S3_URL/$at" >/dev/null
  echo "saved $at ($(du -h "$work/locked" | cut -f1))"
}
newest() { # names hold the date, so the last one in order is the newest. start-after skips old ones (a list stops at 1,000).
  s3 "$S3_URL?list-type=2&prefix=$1%2F&start-after=$1%2F$(date -u -d '40 days ago' +%Y-%m-%d)" | { grep -o "<Key>[^<]*</Key>" || true; } | sed 's/<[^>]*>//g' | sort | tail -1
}
get() {
  local k; k=$(newest "$1"); [ -n "$k" ] || { echo "No copy of $1 from the last 40 days." >&2; exit 1; }
  s3 -o "$work/got" "$S3_URL/$k"; age -d -i <(printf '%s\n' "$AGE_KEY") -o "$2" "$work/got"; echo "$k"
}
counts="select n.nspname || '.' || c.relname || ' ' || (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', n.nspname, c.relname), false, true, '')))[1]
  from pg_class c join pg_namespace n on n.oid = c.relnamespace
  where c.relkind = 'r' and (n.nspname in ('public','private') or (n.nspname = 'auth' and c.relname in ('users','identities'))) order by 1"

case "${1:-}" in
db)
  mkdir "$work/db"; export work DB_URL
  # The counts and the copy come from the same instant, so a busy table can't make a good copy look wrong.
  psql "$DB_URL" -XqAt -v ON_ERROR_STOP=1 -v "counts=$counts" >/dev/null <<'SQL'
begin isolation level repeatable read;
select pg_export_snapshot() as snap \gset
\setenv SNAP :snap
\o | cat > "$work/db/counts.txt"
:counts ;
\o
\! pg_dump "$DB_URL" -Fc --snapshot="$SNAP" -n public -n private -n auth --no-owner --exclude-table-data='auth.sessions' --exclude-table-data='auth.refresh_tokens' --exclude-table-data='auth.one_time_tokens' --exclude-table-data='auth.flow_state' --exclude-table-data='auth.audit_log_entries' -f "$work/db/portal.dump" && touch "$work/db/ok"
commit;
SQL
  [ -e "$work/db/ok" ] && [ -s "$work/db/counts.txt" ] || { echo "The database copy failed." >&2; exit 1; }
  rm "$work/db/ok"; tar -C "$work/db" -cf "$work/db.tar" .; put portal-db "$work/db.tar" ;;
files)
  name=$2; shift 2
  # A drawing is copied only after its read is done: until then it may not have passed the export-control check.
  find "$@" -path '*/reads/*/read.json' | while read -r r; do grep -q '"status": *"done"' "$r" || dirname "$r"; done > "$work/skip"
  tar --exclude-from="$work/skip" --exclude='*/reads/*/in' --exclude='*.tmp' --exclude='*/tmp' --warning=no-file-changed -czf "$work/files.tgz" "$@" || [ $? -eq 1 ]   # 1: a file changed while being read
  put "$name" "$work/files.tgz" ;;
check)
  shift; bad=0
  for n in "$@"; do
    k=$(newest "$n"); t=${k#*/}; t=${t%.age}
    if [ -n "$k" ] && [ "$(date -u -d "${t:0:13}:${t:13:2}:${t:15:2}Z" +%s)" -gt "$(date -u -d '26 hours ago' +%s)" ]; then echo "ok $k"
    else echo "NO RECENT COPY: $n (newest: ${k:-none})"; bad=1; fi
  done; exit $bad ;;
get) get "$2" "$3" ;;
test)
  get portal-db "$work/db.tar"; tar -C "$work" -xf "$work/db.tar"
  psql "$TEST_DB" -Xq -v ON_ERROR_STOP=1 <<'SQL'
create schema extensions; create extension pgcrypto schema extensions; create extension "uuid-ossp" schema extensions; drop schema public;
do $$ declare r text; begin foreach r in array array['anon','authenticated','service_role','supabase_auth_admin','supabase_admin','dashboard_user','authenticator','supabase_storage_admin','postgres'] loop
  if not exists (select from pg_roles where rolname = r) then execute format('create role %I', r); end if; end loop; end $$;
SQL
  pg_restore -d "$TEST_DB" --no-owner --exit-on-error "$work/portal.dump"
  psql "$TEST_DB" -XqAt -c "$counts" > "$work/restored.txt"
  if diff "$work/counts.txt" "$work/restored.txt"; then echo "PASS: $(wc -l < "$work/restored.txt") tables, $(awk '{n+=$2} END {print n}' "$work/restored.txt") rows, all match."
  else echo "FAIL: the copy does not match."; exit 1; fi ;;
*) sed -n '2,11p' "$0"; exit 2 ;;
esac
