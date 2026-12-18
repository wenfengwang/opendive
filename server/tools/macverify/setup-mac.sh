#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
server="$(cd "$here/../.." && pwd)"
brew install uv cliclick sox switchaudio-osx
brew install --cask blackhole-2ch blackhole-16ch
sudo killall coreaudiod
sleep 3
SwitchAudioSource -t input -s "BlackHole 2ch"
SwitchAudioSource -t output -s "BlackHole 16ch"
SwitchAudioSource -t system -s "BlackHole 16ch"
cd "$server"
uv venv -q --allow-existing -p 3.12 .venv
uv pip install -q -p .venv/bin/python -e '.[dev]'
defaults write ai.opendive.mac onboarding.completed -bool true
defaults write ai.opendive.mac SUEnableAutomaticChecks -bool false
preferences="$HOME/Library/Application Support/OpenDive/live"
mkdir -p "$preferences"
echo '{"speakingMode":"silent","recordsSessions":true}' > "$preferences/preferences.json"
