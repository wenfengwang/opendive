#!/usr/bin/env bash
# Build OpenDive.app from the Swift package. Usage: scripts/build-app.sh [debug|release]
set -euo pipefail

config="${1:-release}"
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

icon="Resources/OpenDive.icns"
if [[ ! -s "$icon" ]]; then
    echo "Missing app icon at $root/$icon" >&2
    exit 1
fi

swift build -c "$config" --product OpenDive
bin="$(swift build -c "$config" --show-bin-path)/OpenDive"

app="build/OpenDive.app"
plist="$app/Contents/Info.plist"
rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp "$bin" "$app/Contents/MacOS/OpenDive"
cp "$icon" "$app/Contents/Resources/OpenDive.icns"

cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>OpenDive</string>
  <key>CFBundleDisplayName</key><string>OpenDive</string>
  <key>CFBundleIdentifier</key><string>ai.opendive.mac</string>
  <key>CFBundleExecutable</key><string>OpenDive</string>
  <key>CFBundleIconFile</key><string>OpenDive.icns</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1.1</string>
  <key>CFBundleVersion</key><string>3</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSMicrophoneUsageDescription</key><string>During a session OpenDive sends speech, a live transcript and screenshots to the model through your gateway. The service stores responses for conversation context.</string>
  <key>NSSpeechRecognitionUsageDescription</key><string>OpenDive transcribes your speech on this Mac to show live captions.</string>
  <key>NSScreenCaptureUsageDescription</key><string>OpenDive sends screenshots through your gateway to the model when you speak and after actions.</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSPrincipalClass</key><string>NSApplication</string>
</dict>
</plist>
PLIST

plutil -lint "$plist"
if [[ "$(plutil -extract CFBundleIdentifier raw -o - "$plist")" != "ai.opendive.mac" ||
      "$(plutil -extract CFBundleExecutable raw -o - "$plist")" != "OpenDive" ||
      "$(plutil -extract CFBundleIconFile raw -o - "$plist")" != "OpenDive.icns" ||
      "$(plutil -extract CFBundleShortVersionString raw -o - "$plist")" != "0.1.1" ||
      "$(plutil -extract CFBundleVersion raw -o - "$plist")" != "3" ||
      ! -x "$app/Contents/MacOS/OpenDive" ]] ||
      ! cmp -s "$icon" "$app/Contents/Resources/OpenDive.icns"; then
    echo "Invalid OpenDive bundle at $root/$app" >&2
    exit 1
fi

codesign --force --sign - "$app" >/dev/null
codesign --verify --strict "$app"
echo "Built $root/$app"
