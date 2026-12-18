#!/bin/bash
# One-time setup on Gabe's Orgo computer (quiet-atlas): the money tracker and the InternSignal support replies.
# Usage: bash orgo-money-and-support.sh <commit>
# Keys are NOT set here. Gabe pastes STRIPE_READ_KEY and the money tracker's PORTAL_AGENT_KEY himself.
set -euo pipefail
REV="${1:?commit}"
RAW="https://raw.githubusercontent.com/GHolden18/calstead-site/$REV/portal/agent-kit"
cd /root
for f in chat_server.py chat_convos.py; do cp -p "$f" "$f.bak-$(date +%m%d%H%M)"; done
for f in stripe_money.py chat_server.py chat_convos.py report_counts.py; do curl -fsSL -o "/tmp/$f" "$RAW/$f"; install -m 600 "/tmp/$f" "/root/$f"; done
curl -fsSL -o /root/internsignal-support.md "$RAW/setup/internsignal-support.md"; chmod 600 /root/internsignal-support.md

# Support replies: the sorter reads the InternSignal FAQ when it drafts a reply.
if ! grep -q SORTER_KNOWLEDGE /root/sorter.py; then
  cp -p /root/sorter.py /root/sorter.py.bak-$(date +%m%d%H%M)
  python3 - <<'PY'
p = '/root/sorter.py'; s = open(p).read()
a = '''{rules}" if rules else ""))'''
b = '''{rules}" if rules else "")
              + (f"\\nReference for replies (facts and wording to follow where the email fits it):\\n<reference>\\n{KNOWLEDGE}\\n</reference>" if KNOWLEDGE else ""))'''
assert s.count(a) == 1, "draft prompt not found"
s = s.replace(a, b)
a = 'MAX_BODY_CHARS = 3000'
b = '''# Optional facts for drafted replies, e.g. a product's support FAQ (SORTER_KNOWLEDGE=~/internsignal-support.md).
try:
    KNOWLEDGE = open(os.path.expanduser(os.environ["SORTER_KNOWLEDGE"])).read()[:12000] if os.environ.get("SORTER_KNOWLEDGE") else ""
except OSError:
    KNOWLEDGE = ""
MAX_BODY_CHARS = 3000'''
assert s.count(a) == 1
s = s.replace(a, b)
open(p, 'w').write(s)
PY
fi
grep -q SORTER_KNOWLEDGE /root/.sorter.env || echo "export SORTER_KNOWLEDGE=/root/internsignal-support.md" >> /root/.sorter.env

# Money tracker settings (no secrets). Gabe adds the two keys at the end of this file.
if [ -f /root/.money.env ]; then sed -i 's#^export AGENT_ACTIONS=$#export AGENT_ACTIONS=/root/stripe_money.py#' /root/.money.env; fi
if [ ! -f /root/.money.env ]; then
  umask 077
  cat > /root/.money.env <<'ENV'
export AGENT_NAME="The money tracker"
export AGENT_BRIEF="It watches the Calstead Studios Stripe account (InternSignal sales) and answers questions about money."
export AGENT_DATA_DIR=/root/.money-chat
export AGENT_TOOLS=/root/stripe_money.py
export AGENT_ACTIONS=/root/stripe_money.py
export CHAT_CONTEXT_FILE=/root/money.log
export CHAT_PORT=8788
export MONEY_TZ=America/Chicago
export MONEY_COSTS=/root/money-costs.json
ENV
fi
[ -f /root/money-costs.json ] || printf '%s\n' '{"Orgo computer": 29, "Buttondown Basic": 9, "Domain (about $25 a year)": 2, "Claude for the agents": 2}' > /root/money-costs.json

cat > /root/start_money_chat.sh <<'SH'
#!/bin/bash
# Keeps the money tracker's chat helper running (its own tunnel, port 8788).
while true; do
  . /root/.sorter.env; . /root/.money.env
  if [ -n "${STRIPE_KEY:-}${STRIPE_READ_KEY:-}" ]; then python3 /root/chat_server.py --tunnel >> /root/money-chat.log 2>&1; fi
  sleep 20
done
SH
chmod 700 /root/start_money_chat.sh
tmux has-session -t money 2>/dev/null || tmux new-session -d -s money /root/start_money_chat.sh
( crontab -l 2>/dev/null | grep -v stripe_money.py; echo '*/15 * * * * . /root/.sorter.env; . /root/.money.env; [ -n "$STRIPE_KEY$STRIPE_READ_KEY" ] && python3 /root/stripe_money.py --report >> /root/money.log 2>&1' ) | crontab -
python3 -c 'import sys; sys.path.insert(0,"/root"); import stripe_money, chat_convos; print("setup ok")'
