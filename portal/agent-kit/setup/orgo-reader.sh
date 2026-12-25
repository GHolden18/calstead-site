#!/bin/bash
# One-time setup on Gabe's Orgo computer (quiet-atlas): the drawing reader, as its own chat helper.
# Usage: bash orgo-reader.sh <commit>
# Its files live apart in /root/reader so the sorter's and money tracker's helpers are untouched.
# No keys here: Gabe adds the reader's PORTAL_AGENT_KEY to /root/.reader.env himself.
# The Claude key and portal address come from /root/.sorter.env.
set -euo pipefail
REV="${1:?commit}"
RAW="https://raw.githubusercontent.com/GHolden18/calstead-site/$REV/portal/agent-kit"
mkdir -p /root/reader && chmod 700 /root/reader
for f in chat_server.py chat_convos.py agent_store.py report_counts.py decks.py drawing_reader.py; do
  curl -fsSL -o "/tmp/$f" "$RAW/$f"; install -m 600 "/tmp/$f" "/root/reader/$f"
done
command -v pdftoppm >/dev/null || (apt-get update -qq && apt-get install -y -qq poppler-utils >/dev/null)
python3 -c 'import openpyxl, PIL' 2>/dev/null || pip3 install -q openpyxl pillow 2>/dev/null || pip3 install -q --break-system-packages openpyxl pillow
if [ ! -f /root/.reader.env ]; then
  umask 077
  cat > /root/.reader.env <<'ENV'
export AGENT_NAME="The drawing reader"
export AGENT_BRIEF="It reads customer drawings into quote sheets on the Read drawing page."
export AGENT_DATA_DIR=/root/.reader-chat
export AGENT_TOOLS=/root/reader/drawing_reader.py
export AGENT_ACTIONS=
export CHAT_CONTEXT_FILE=
export CHAT_PORT=8789
export READER_MODEL=claude-sonnet-5-6
export READER_EFFORT=medium
ENV
fi
cat > /root/start_reader_chat.sh <<'SH'
#!/bin/bash
# Keeps the drawing reader's helper running (its own tunnel, port 8789). Waits until its key is pasted.
while true; do
  . /root/.sorter.env; . /root/.reader.env
  if grep -q '^export PORTAL_AGENT_KEY=' /root/.reader.env; then python3 /root/reader/chat_server.py --tunnel >> /root/reader-chat.log 2>&1; fi
  sleep 20
done
SH
chmod 700 /root/start_reader_chat.sh
tmux has-session -t reader 2>/dev/null || tmux new-session -d -s reader /root/start_reader_chat.sh
( crontab -l 2>/dev/null | grep -v start_reader_chat; echo '@reboot tmux new-session -d -s reader /root/start_reader_chat.sh' ) | crontab -
python3 -c 'import sys; sys.path.insert(0,"/root/reader"); import drawing_reader, chat_convos; print("reader setup ok")'
pdftoppm -v 2>&1 | head -1
