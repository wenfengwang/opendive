#!/usr/bin/env bash
# Build OpenDive.app from the Swift package. Usage: scripts/build-app.sh [debug|release]
set -euo pipefail

config="${1:-release}"
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

swift build -c "$config" --product OpenDive
bin="$(swift build -c "$config" --show-bin-path)/OpenDive"

app="build/OpenDive.app"
rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp "$bin" "$app/Contents/MacOS/OpenDive"

cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>OpenDive</string>
  <key>CFBundleDisplayName</key><string>OpenDive</string>
  <key>CFBundleIdentifier</key><string>ai.opendive.mac</string>
  <key>CFBundleExecutable</key><string>OpenDive</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>14.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSPrincipalClass</key><string>NSApplication</string>
</dict>
</plist>
PLIST

codesign --force --sign - "$app" >/dev/null
echo "Built $root/$app"
