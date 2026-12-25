#!/bin/bash
# Brings the helpers on an Orgo computer from one commit to another, without touching anything changed by hand.
# Usage: bash orgo-update.sh <old commit> <new commit> [restart]
# A file is replaced only if it matches the old commit; the previous one is kept as <file>.bak-<date>. "restart" gives each
# updated helper a new tunnel address, which can take 20 minutes to work.
set -euo pipefail
RAW="https://raw.githubusercontent.com/GHolden18/calstead-site"; OLD="${1:?old commit}"; NEW="${2:?new commit}"
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
declare -A touched
while read -r p; do
  d=$(dirname "$p"); f=$(basename "$p")
  for v in OLD NEW; do [ -e "$tmp/$v-$f" ] || curl -fsS -o "$tmp/$v-$f" "$RAW/${!v}/portal/agent-kit/$f" || rm -f "$tmp/$v-$f"; done
  [ -e "$tmp/NEW-$f" ] || continue
  if cmp -s "$p" "$tmp/NEW-$f"; then continue; fi
  if cmp -s "$p" "$tmp/OLD-$f"; then echo "update $p"; cp -p "$p" "$p.bak-$(date +%Y%m%d)"; install -m 600 "$tmp/NEW-$f" "$p"; touched[$d]=1
  else echo "SKIPPED, not the version expected: $p"; fi
done < <(find /root -maxdepth 2 -name chat_server.py -printf '%h\n' | while read -r d; do find "$d" -maxdepth 1 -name '*.py'; done)
for d in "${!touched[@]}"; do python3 -m py_compile "$d"/*.py && echo "ok $d"; done
if [ "${3:-}" = restart ]; then pkill cloudflared && echo "tunnels restarting"; fi
