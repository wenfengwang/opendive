#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
server="$(cd "$here/../.." && pwd)"
app="$(cd "$server/../macos/build" && pwd)/OpenDive.app"
logs="${MACVERIFY_LOGS:-$HOME/macverify-logs}"
mkdir -p "$logs"
"$here/grant-tcc.sh" "$app"
pkill -x OpenDive || true
pkill -f macverify.serve || true
cd "$server"
PYTHONPATH=src:tools nohup .venv/bin/python -m macverify.serve --port 8080 --token local --record "$logs/events.jsonl" > "$logs/server.log" 2>&1 &
nohup /usr/bin/log stream --level info --style compact --predicate 'subsystem == "ai.opendive.mac"' > "$logs/client.log" 2>&1 &
sleep 2
open --env OPENDIVE_SIGNALING_URL=http://127.0.0.1:8080/realtime/sd --env OPENDIVE_DEV_TOKEN=local "$app"
echo "Press Start in the OpenDive window (cliclick c:720,444 on a 1440x900 screen); logs in $logs"
