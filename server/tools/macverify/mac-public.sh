#!/usr/bin/env bash
# On the Mac, for the client against a remote server (remote.sh drives it):
#   mac-public.sh setup               brew tools, virtual audio devices, client preferences (no server venv)
#   mac-public.sh start URL TOKEN_FILE  grants TCC, starts the client with the development server variables, presses Start,
#                                       then Allow on the first-session "bypass the system private window picker" prompt
#   mac-public.sh stop
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
app="$(cd "$here/../../../macos/build" 2>/dev/null && pwd)/OpenDive.app"
logs="${MACVERIFY_LOGS:-$HOME/macverify-logs}"
case "${1:-}" in
  setup)
    brew install cliclick sox switchaudio-osx
    brew install --cask blackhole-2ch blackhole-16ch
    sudo killall coreaudiod
    sleep 3
    SwitchAudioSource -t input -s "BlackHole 2ch"
    SwitchAudioSource -t output -s "BlackHole 16ch"
    SwitchAudioSource -t system -s "BlackHole 16ch"
    defaults write ai.opendive.mac onboarding.completed -bool true
    defaults write ai.opendive.mac SUEnableAutomaticChecks -bool false
    preferences="$HOME/Library/Application Support/OpenDive/live"
    mkdir -p "$preferences"
    echo '{"speakingMode":"silent","recordsSessions":true}' > "$preferences/preferences.json"
    ;;
  start)
    url="$2" token_file="$3"
    mkdir -p "$logs"
    "$here/grant-tcc.sh" "$app" >/dev/null
    pkill -x OpenDive || true
    pkill -f "log stream" || true
    nohup /usr/bin/log stream --level info --style compact --predicate 'subsystem == "ai.opendive.mac"' > "$logs/client.log" 2>&1 &
    open --env OPENDIVE_SIGNALING_URL="$url" --env OPENDIVE_DEV_TOKEN="$(cat "$token_file")" "$app"
    sleep 6
    read -r width height < <(osascript -e 'tell application "Finder" to get bounds of window of desktop' | awk -F', ' '{print $3, $4}')
    cliclick "c:$((width / 2)),$((height * 444 / 900))"
    sleep 5
    cliclick "c:$((width / 2)),$((height * 431 / 900))"
    sleep 3
    screencapture -x "$logs/after-start.png"
    echo "screen ${width}x${height}; client log in $logs/client.log"
    ;;
  stop) pkill -x OpenDive || true ;;
  *) sed -n '2,6p' "$0" >&2; exit 2 ;;
esac
