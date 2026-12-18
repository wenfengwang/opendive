#!/usr/bin/env bash
set -euo pipefail
text="${1:?usage: say-to-mic.sh \"sentence\" [out.wav]}"
wav="${2:-/tmp/macverify-utterance.wav}"
say -o "$wav" --data-format=LEI16@48000 "$text"
sox -q "$wav" -t coreaudio "BlackHole 2ch"
