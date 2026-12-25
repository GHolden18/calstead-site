#!/bin/bash
# One-time setup on Gabe's Orgo computer (quiet-atlas): the steel bid reader, as its own chat helper.
# Usage: bash orgo-steel.sh <commit>
# Its files live apart in /root/steel so the other helpers are untouched.
# No keys here: Gabe adds the steel reader's PORTAL_AGENT_KEY to /root/.steel.env himself.
# The Claude key and portal address come from /root/.sorter.env.
set -euo pipefail
REV="${1:?commit}"
RAW="https://raw.githubusercontent.com/GHolden18/calstead-site/$REV/portal/agent-kit"
mkdir -p /root/steel && chmod 700 /root/steel
for f in chat_server.py chat_convos.py agent_store.py report_counts.py decks.py drawing_reader.py bid_reader.py; do
  curl -fsSL -o "/tmp/$f" "$RAW/$f"; install -m 600 "/tmp/$f" "/root/steel/$f"
done
command -v pdftoppm >/dev/null || (apt-get update -qq && apt-get install -y -qq poppler-utils >/dev/null)
python3 -c 'import openpyxl, PIL' 2>/dev/null || pip3 install -q openpyxl pillow 2>/dev/null || pip3 install -q --break-system-packages openpyxl pillow
if [ ! -f /root/.steel.env ]; then
  umask 077
  cat > /root/.steel.env <<'ENV'
export AGENT_NAME="The steel bid reader"
export AGENT_BRIEF="It reads bid packages into a steel takeoff and a draft scope letter on the Read a bid page."
export AGENT_DATA_DIR=/root/.steel-chat
export AGENT_TOOLS=/root/steel/bid_reader.py
export AGENT_ACTIONS=
export CHAT_CONTEXT_FILE=
export CHAT_PORT=8790
export READER_MODEL=claude-sonnet-5-6
export READER_EFFORT=medium
ENV
fi
cat > /root/start_steel_chat.sh <<'SH'
#!/bin/bash
# Keeps the steel bid reader's helper running (its own tunnel, port 8790). Waits until its key is pasted.
while true; do
  . /root/.sorter.env; . /root/.steel.env
  if grep -q '^export PORTAL_AGENT_KEY=' /root/.steel.env; then python3 /root/steel/chat_server.py --tunnel >> /root/steel-chat.log 2>&1; fi
  sleep 20
done
SH
chmod 700 /root/start_steel_chat.sh
tmux has-session -t steel 2>/dev/null || tmux new-session -d -s steel /root/start_steel_chat.sh
( crontab -l 2>/dev/null | grep -v start_steel_chat; echo '@reboot tmux new-session -d -s steel /root/start_steel_chat.sh' ) | crontab -
python3 -c 'import sys; sys.path.insert(0,"/root/steel"); import bid_reader, chat_convos; print("steel setup ok")'
pdftoppm -v 2>&1 | head -1
