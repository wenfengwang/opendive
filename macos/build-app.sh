#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"

# Optional defaults prefill the consent sheet. They never enable a provider.
endpoint="${OPENDIVE_ENDPOINT:-}"
model="${OPENDIVE_MODEL:-}"
endpointPattern='^https?://(127\.0\.0\.1|\[::1\]):([1-9][0-9]{0,4})/v1/responses$'
modelPattern='^([a-zA-Z0-9_-]{1,32}/)?gpt-6\.3-astra$'
if [[ -n "$endpoint" ]] && ! { [[ "$endpoint" =~ $endpointPattern ]] && (( BASH_REMATCH[2] <= 65535 )); }; then
    echo "Invalid loopback endpoint." >&2
    exit 1
fi
if [[ -n "$model" && ! "$model" =~ $modelPattern ]]; then
    echo "Invalid model name." >&2
    exit 1
fi

swift build -c release --product OpenDiveApp
bin="$(swift build -c release --show-bin-path)"
review="$PWD/.build/Review"
bundle="$review/OpenDive.app"
contents="$bundle/Contents"
icons="$review/OpenDive.iconset"
mkdir -p "$contents/MacOS" "$contents/Resources" "$icons"
swiftc -parse-as-library Sources/OpenDiveApp/Wing.swift App/Icon.swift -o "$review/render-icon"
"$review/render-icon" "$icons"
iconutil -c icns "$icons" -o "$contents/Resources/OpenDive.icns"
# Release builds still carry absolute build paths in their debug symbols.
# Keep SwiftPM's executable intact for local diagnostics.
strip -o "$contents/MacOS/OpenDiveApp" "$bin/OpenDiveApp"
plist="$contents/Info.plist"
cp App/Info.plist "$plist"
if [[ -n "$endpoint" ]]; then plutil -insert OpenDiveEndpoint -string "$endpoint" "$plist"; fi
if [[ -n "$model" ]]; then plutil -insert OpenDiveModel -string "$model" "$plist"; fi
plutil -lint "$plist"
codesign --force --sign - "$bundle"
codesign --verify --strict "$bundle"
echo "$bundle"
