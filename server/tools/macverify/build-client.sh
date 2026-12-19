#!/usr/bin/env bash
set -euo pipefail
macos="$(cd "$(dirname "$0")/../../../macos" && pwd)"
sdk=/Library/Developer/CommandLineTools/SDKs/MacOSX26.5.sdk
if [[ -z "${SDKROOT:-}" && ! -d /Applications/Xcode.app && -d "$sdk" ]]; then
    export SDKROOT="$sdk"
fi
cd "$macos"
time scripts/build-app.sh debug
swift build -c debug --product opendive-sessions
