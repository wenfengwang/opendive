#!/usr/bin/env bash
# Build OpenDive.app from the Swift package. Usage: scripts/build-app.sh [debug|release]
set -euo pipefail

config="${1:-release}"
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

# A stable signing identity keeps macOS privacy grants (Screen Recording, Microphone,
# Accessibility) attached to this app across rebuilds. Without one, fall back to ad-hoc signing,
# whose code hash changes on every build and makes macOS ask for those grants again.
identity="${CODE_SIGN_IDENTITY:-}"
if [[ -z "$identity" ]]; then
    identity="$(security find-identity -v -p codesigning 2>/dev/null |
        awk -F'"' '/Apple Development/ { print $2; exit }')"
fi
if [[ -z "$identity" ]]; then
    identity="-"
    echo "No Apple Development identity found; signing ad-hoc." >&2
fi

icon="Resources/OpenDive.icns"
if [[ ! -s "$icon" ]]; then
    echo "Missing app icon at $root/$icon" >&2
    exit 1
fi

sparkle_key="$(tr -d '[:space:]' < Resources/SparklePublicKey.txt)"
if [[ "$sparkle_key" == "REPLACE_WITH_SPARKLE_PUBLIC_ED_KEY" ]]; then
    sparkle_key=""
    echo "Resources/SparklePublicKey.txt still holds the placeholder; in-app updates are off." >&2
fi

swift build -c "$config" --product OpenDive
bin="$(swift build -c "$config" --show-bin-path)/OpenDive"

app="build/OpenDive.app"
plist="$app/Contents/Info.plist"
rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp "$bin" "$app/Contents/MacOS/OpenDive"
cp "$icon" "$app/Contents/Resources/OpenDive.icns"
framework="$(dirname "$bin")/WebRTC.framework"
if [[ ! -d "$framework" ]]; then
    echo "Missing WebRTC.framework at $framework" >&2
    exit 1
fi
sparkle="$(dirname "$bin")/Sparkle.framework"
if [[ ! -d "$sparkle" ]]; then
    echo "Missing Sparkle.framework at $sparkle" >&2
    exit 1
fi
mkdir -p "$app/Contents/Frameworks"
ditto "$framework" "$app/Contents/Frameworks/WebRTC.framework"
ditto "$sparkle" "$app/Contents/Frameworks/Sparkle.framework"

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
  <key>NSMicrophoneUsageDescription</key><string>During a live session OpenDive streams microphone audio to your ChatGPT account for real-time voice conversation.</string>
  <key>NSScreenCaptureUsageDescription</key><string>During a live session OpenDive streams the display under the pointer to your ChatGPT account so the assistant can see your screen.</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSPrincipalClass</key><string>NSApplication</string>
  <key>SUFeedURL</key><string>https://github.com/wenfengwang/opendive/releases/latest/download/appcast.xml</string>
  <key>SUEnableAutomaticChecks</key><true/>
</dict>
</plist>
PLIST

if [[ -n "$sparkle_key" ]]; then
    plutil -insert SUPublicEDKey -string "$sparkle_key" "$plist"
fi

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

# Sign inside-out: Sparkle's helpers first, then the frameworks, then the app. --deep would sign
# nested code with the wrong options.
sparkle_app="$app/Contents/Frameworks/Sparkle.framework"
for code in \
    "$sparkle_app/Versions/B/XPCServices/Installer.xpc" \
    "$sparkle_app/Versions/B/XPCServices/Downloader.xpc" \
    "$sparkle_app/Versions/B/Autoupdate" \
    "$sparkle_app/Versions/B/Updater.app" \
    "$sparkle_app" \
    "$app/Contents/Frameworks/WebRTC.framework"; do
    codesign --force --sign "$identity" --preserve-metadata=entitlements "$code" >/dev/null
done
codesign --force --sign "$identity" "$app" >/dev/null
codesign --verify --strict "$app"
codesign --verify --strict "$app/Contents/Frameworks/WebRTC.framework"
codesign --verify --strict "$sparkle_app"
echo "Built $root/$app (signed with: $identity)"
