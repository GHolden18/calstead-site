#!/bin/bash
# A demo portal's own drawing reader and planner on Gabe's Orgo computer, apart from Calstead's.
# Usage: bash orgo-demo.sh
# Asks for the two agent keys (admin view > the demo > AI employees > Make key). Safe to run again: it replaces the keys.
# It uses the code already in /root/reader and /root/planner, but its own folders, so it never shows Calstead's
# drawings, plans or chats. The Claude key and portal address come from /root/.sorter.env.
set -euo pipefail
umask 077
[ -f /root/reader/chat_server.py ] && [ -f /root/planner/chat_server.py ] || { echo "Install the reader and planner first."; exit 1; }

setup() {   # name, port, code file, agent name, brief
  local name=$1 port=$2 tools=$3 title=$4 brief=$5 key envf=/root/.demo-$1.env
  read -rp "Paste the key for the demo's $name (starts with cak_): " key
  key=$(printf %s "$key" | grep -oE 'cak_[0-9a-f]{48}' | head -1) || { echo "That isn't an agent key. Run this again."; exit 1; }
  cat > "$envf" <<ENV
export AGENT_NAME="$title"
export AGENT_BRIEF="$brief This is a demo: everything in it is made up."
export AGENT_DATA_DIR=/root/.demo-$name-chat
export AGENT_TOOLS=$tools
export AGENT_ACTIONS=
export CHAT_CONTEXT_FILE=
export READER_IMAP_HOST=
export CHAT_PORT=$port
export READER_MODEL=claude-sonnet-5-6
export READER_EFFORT=medium
export PORTAL_AGENT_KEY=$key
ENV
  cat > "/root/start_demo_$name.sh" <<SH
#!/bin/bash
# Keeps the demo's $name running (its own tunnel, port $port).
while true; do
  . /root/.sorter.env; . $envf
  python3 $(dirname "$tools")/chat_server.py --tunnel >> /root/demo-$name.log 2>&1
  sleep 20
done
SH
  chmod 700 "/root/start_demo_$name.sh"
  tmux kill-session -t "demo-$name" 2>/dev/null || true
  tmux new-session -d -s "demo-$name" "/root/start_demo_$name.sh"
  { crontab -l 2>/dev/null | grep -v "start_demo_$name" || true; echo "@reboot tmux new-session -d -s demo-$name /root/start_demo_$name.sh"; } | crontab -
}
setup reader 8794 /root/reader/drawing_reader.py "The drawing reader" "It reads customer drawings into quote sheets on the Read drawing page."
# Start from the same shop setup as Calstead's reader; changes after this stay apart.
if [ -f /root/.reader-chat/reader/shop.json ] && [ ! -f /root/.demo-reader-chat/reader/shop.json ]; then
  mkdir -p /root/.demo-reader-chat/reader && cp /root/.reader-chat/reader/shop.json /root/.demo-reader-chat/reader/
fi
setup planner 8795 /root/planner/planner.py "The production planner" "It shows which builds have all their parts, what is holding the rest, and what vendor emails change, on the planner page."
echo "Done. The portal connects by itself, usually within 20 minutes."
