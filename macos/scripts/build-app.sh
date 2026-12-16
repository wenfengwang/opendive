#!/usr/bin/env bash
# Build OpenDive.app from the Swift package.
# Usage: scripts/build-app.sh [debug|release] [--version X.Y.Z] [--build N] [--output DIR] [--distribution]
# OPENDIVE_VERSION, OPENDIVE_BUILD and OPENDIVE_OUTPUT set the same values from the environment.
# --distribution requires a Developer ID Application identity and a real Sparkle public key, and
# requests a secure timestamp so the app can be notarized.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

config="release"
version="${OPENDIVE_VERSION:-0.1.1}"
build_number="${OPENDIVE_BUILD:-3}"
output="${OPENDIVE_OUTPUT:-build}"
distribution=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        debug|release) config="$1" ;;
        --version) version="$2"; shift ;;
        --build) build_number="$2"; shift ;;
        --output) output="$2"; shift ;;
        --distribution) distribution=1 ;;
        *) echo "Unknown argument: $1" >&2; exit 2 ;;
    esac
    shift
done
if [[ ! "$version" =~ ^[0-9]+\.[0-9]+(\.[0-9]+)?$ ]]; then
    echo "Invalid version: $version" >&2
    exit 2
fi
if [[ ! "$build_number" =~ ^[0-9]+$ ]]; then
    echo "Invalid build number: $build_number" >&2
    exit 2
fi

# A stable signing identity keeps macOS privacy grants (Screen Recording, Microphone,
# Accessibility) attached to this app across rebuilds. Without one, fall back to ad-hoc signing,
# whose code hash changes on every build and makes macOS ask for those grants again.
# Identities are picked by SHA-1 hash because the same certificate can be in the keychain twice.
identity_hash() {
    security find-identity -v -p codesigning 2>/dev/null |
        awk -v kind="\"$1" 'index($0, kind) && !found { print $2; found = 1 }'
}
identity="${CODE_SIGN_IDENTITY:-}"
if [[ -z "$identity" ]]; then
    identity="$(identity_hash "Developer ID Application")"
fi
if [[ -z "$identity" && "$distribution" == 0 ]]; then
    identity="$(identity_hash "Apple Development")"
fi
if [[ -z "$identity" ]]; then
    if [[ "$distribution" == 1 ]]; then
        echo "A distribution build needs a Developer ID Application identity." >&2
        exit 1
    fi
    identity="-"
    echo "No Developer ID or Apple Development identity found; signing ad-hoc." >&2
fi

icon="Resources/OpenDive.icns"
if [[ ! -s "$icon" ]]; then
    echo "Missing app icon at $root/$icon" >&2
    exit 1
fi

sparkle_key="$(tr -d '[:space:]' < Resources/SparklePublicKey.txt)"
if [[ "$sparkle_key" == "REPLACE_WITH_SPARKLE_PUBLIC_ED_KEY" ]]; then
    if [[ "$distribution" == 1 ]]; then
        echo "Put the Sparkle public key in $root/Resources/SparklePublicKey.txt before a distribution build." >&2
        exit 1
    fi
    sparkle_key=""
    echo "Resources/SparklePublicKey.txt still holds the placeholder; in-app updates are off." >&2
fi

swift build -c "$config" --product OpenDive
bin="$(swift build -c "$config" --show-bin-path)/OpenDive"

mkdir -p "$output"
app="$(cd "$output" && pwd)/OpenDive.app"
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
  <key>CFBundleShortVersionString</key><string>$version</string>
  <key>CFBundleVersion</key><string>$build_number</string>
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
      "$(plutil -extract CFBundleShortVersionString raw -o - "$plist")" != "$version" ||
      "$(plutil -extract CFBundleVersion raw -o - "$plist")" != "$build_number" ||
      ! -x "$app/Contents/MacOS/OpenDive" ]] ||
      ! cmp -s "$icon" "$app/Contents/Resources/OpenDive.icns"; then
    echo "Invalid OpenDive bundle at $app" >&2
    exit 1
fi

sign=(codesign --force --sign "$identity")
if [[ "$identity" != "-" ]]; then
    sign+=(--options runtime)
fi
if [[ "$distribution" == 1 ]]; then
    sign+=(--timestamp)
else
    sign+=(--timestamp=none)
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
    "${sign[@]}" --preserve-metadata=entitlements "$code"
done
"${sign[@]}" --entitlements Resources/OpenDive.entitlements "$app"
codesign --verify --strict "$app"
codesign --verify --strict "$app/Contents/Frameworks/WebRTC.framework"
codesign --verify --strict "$sparkle_app"
signer="$(codesign -dv --verbose=2 "$app" 2>&1 | awk -F= '/^Authority=/ && !found { print $2; found = 1 }')"
if [[ "$distribution" == 1 && "$signer" != "Developer ID Application:"* ]]; then
    echo "$app is not signed with a Developer ID Application identity." >&2
    exit 1
fi
echo "Built $app $version ($build_number), signed with: ${signer:-ad-hoc}"
