#!/bin/bash
# One-time setup on Gabe's Orgo computer (quiet-atlas): the production planner, as its own chat helper.
# Usage: bash orgo-planner.sh <commit>
# Its files live apart in /root/planner so the other helpers are untouched.
# No keys here: Gabe adds the planner's PORTAL_AGENT_KEY to /root/.planner.env himself.
# The Claude key and portal address come from /root/.sorter.env.
set -euo pipefail
REV="${1:?commit}"
RAW="https://raw.githubusercontent.com/GHolden18/calstead-site/$REV/portal/agent-kit"
mkdir -p /root/planner && chmod 700 /root/planner
for f in chat_server.py chat_convos.py agent_store.py report_counts.py decks.py drawing_reader.py planner.py planner_sample.json won_order.py crew_sample.json; do
  curl -fsSL -o "/tmp/$f" "$RAW/$f"; install -m 600 "/tmp/$f" "/root/planner/$f"
done
command -v pdftotext >/dev/null || (apt-get update -qq && apt-get install -y -qq poppler-utils >/dev/null)
python3 -c 'import openpyxl' 2>/dev/null || pip3 install -q openpyxl 2>/dev/null || pip3 install -q --break-system-packages openpyxl
if [ ! -f /root/.planner.env ]; then
  umask 077
  cat > /root/.planner.env <<'ENV'
export AGENT_NAME="The production planner"
export AGENT_BRIEF="It shows which builds have all their parts, what is holding the rest, and what vendor emails change, on the planner page."
export AGENT_DATA_DIR=/root/.planner-chat
export AGENT_TOOLS=/root/planner/planner.py
export AGENT_ACTIONS=
export CHAT_CONTEXT_FILE=
export CHAT_PORT=8791
export READER_MODEL=claude-sonnet-5-6
ENV
fi
cat > /root/start_planner_chat.sh <<'SH'
#!/bin/bash
# Keeps the production planner's helper running (its own tunnel, port 8791). Waits until its key is pasted.
while true; do
  . /root/.sorter.env; . /root/.planner.env
  if grep -q '^export PORTAL_AGENT_KEY=' /root/.planner.env; then python3 /root/planner/chat_server.py --tunnel >> /root/planner-chat.log 2>&1; fi
  sleep 20
done
SH
chmod 700 /root/start_planner_chat.sh
tmux has-session -t planner 2>/dev/null || tmux new-session -d -s planner /root/start_planner_chat.sh
( crontab -l 2>/dev/null | grep -v start_planner_chat; echo '@reboot tmux new-session -d -s planner /root/start_planner_chat.sh' ) | crontab -
python3 -c 'import sys; sys.path.insert(0,"/root/planner"); import planner, chat_convos; print("planner setup ok")'
