#!/bin/sh
# install.sh PORT: builds MacDesktop, starts it now and whenever this user logs in, and asks for what the user has to allow in the system settings: to record the screen, and to control the computer.
#
# The system ties this to one build, so allow it again after the next one. The program listens only to this computer.
set -eu
port="$1"
cd "$(dirname "$0")"
name=dev.opendive.mac-desktop
app="$HOME/Library/MacDesktop/MacDesktop.app"
agent="$HOME/Library/LaunchAgents/$name.plist"

swift build -c release
rm -rf "$app"
mkdir -p "$app/Contents/MacOS" "$HOME/Library/LaunchAgents"
cp "$(swift build -c release --show-bin-path)/MacDesktop" "$app/Contents/MacOS/"
cat >"$app/Contents/Info.plist" <<END
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleExecutable</key><string>MacDesktop</string>
    <key>CFBundleIdentifier</key><string>$name</string>
    <key>CFBundleName</key><string>MacDesktop</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleShortVersionString</key><string>1</string>
    <key>LSMinimumSystemVersion</key><string>14.0</string>
    <key>LSUIElement</key><true/>
</dict>
</plist>
END
codesign --force --sign - --identifier "$name" "$app"

cat >"$agent" <<END
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>$name</string>
    <key>ProgramArguments</key><array><string>$app/Contents/MacOS/MacDesktop</string><string>$port</string></array>
    <key>AssociatedBundleIdentifiers</key><string>$name</string>
    <key>KeepAlive</key><true/>
    <key>ProcessType</key><string>Interactive</string>
    <key>StandardErrorPath</key><string>$HOME/Library/Logs/MacDesktop.log</string>
</dict>
</plist>
END
launchctl bootout "gui/$(id -u)/$name" 2>/dev/null || true
open -n "$app" --args ask
launchctl bootstrap "gui/$(id -u)" "$agent"
