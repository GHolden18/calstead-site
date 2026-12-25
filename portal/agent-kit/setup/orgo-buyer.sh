#!/bin/bash
# One-time setup on Gabe's Orgo computer (quiet-atlas): the steel buyer, as its own chat helper.
# Usage: bash orgo-buyer.sh <commit>
# Its files live apart in /root/buyer so the other helpers are untouched.
# No keys here: Gabe adds the buyer's PORTAL_AGENT_KEY to /root/.buyer.env himself.
# The Claude key and portal address come from /root/.sorter.env.
set -euo pipefail
REV="${1:?commit}"
RAW="https://raw.githubusercontent.com/GHolden18/calstead-site/$REV/portal/agent-kit"
mkdir -p /root/buyer && chmod 700 /root/buyer
for f in chat_server.py chat_convos.py agent_store.py report_counts.py decks.py drawing_reader.py buyer.py steel_plan.py steel_watch.py planner.py planner_sample.json won_order.py crew_sample.json; do
  curl -fsSL -o "/tmp/$f" "$RAW/$f"; install -m 600 "/tmp/$f" "/root/buyer/$f"
done
command -v pdftotext >/dev/null || (apt-get update -qq && apt-get install -y -qq poppler-utils >/dev/null)
python3 -c 'import openpyxl' 2>/dev/null || pip3 install -q openpyxl 2>/dev/null || pip3 install -q --break-system-packages openpyxl
if [ ! -f /root/.buyer.env ]; then
  umask 077
  cat > /root/.buyer.env <<'ENV'
export AGENT_NAME="The steel buyer"
export AGENT_BRIEF="It compares steel prices, drafts orders for a person to approve, and counts parts shipped and received, on the steel buyer page."
export AGENT_DATA_DIR=/root/.buyer-chat
export AGENT_TOOLS=/root/buyer/buyer.py
export AGENT_ACTIONS=
export CHAT_CONTEXT_FILE=
export CHAT_PORT=8792
export READER_MODEL=claude-sonnet-5-6
ENV
fi
cat > /root/start_buyer_chat.sh <<'SH'
#!/bin/bash
# Keeps the steel buyer's helper running (its own tunnel, port 8792). Waits until its key is pasted.
while true; do
  . /root/.sorter.env; . /root/.buyer.env
  if grep -q '^export PORTAL_AGENT_KEY=' /root/.buyer.env; then python3 /root/buyer/chat_server.py --tunnel >> /root/buyer-chat.log 2>&1; fi
  sleep 20
done
SH
chmod 700 /root/start_buyer_chat.sh
tmux has-session -t buyer 2>/dev/null || tmux new-session -d -s buyer /root/start_buyer_chat.sh
# The daily price check, 14:00 UTC (8 AM Central in winter). The later runs do nothing unless a source failed.
cat > /root/buyer_watch.sh <<'SH'
#!/bin/bash
# .sorter.env holds the inbox sorter's own portal key. Drop it, so the buyer never reports as the sorter before its key is pasted.
. /root/.sorter.env; unset PORTAL_AGENT_KEY; . /root/.buyer.env
cd /root/buyer && python3 buyer.py --watch >> /root/buyer-watch.log 2>&1
SH
chmod 700 /root/buyer_watch.sh
( crontab -l 2>/dev/null | grep -v -e start_buyer_chat -e buyer_watch; echo '@reboot tmux new-session -d -s buyer /root/start_buyer_chat.sh'; echo '0 14,16,20 * * * /root/buyer_watch.sh' ) | crontab -
python3 -c 'import sys; sys.path.insert(0,"/root/buyer"); import buyer, chat_convos; print("buyer setup ok")'
