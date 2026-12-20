#!/usr/bin/env bash
set -euo pipefail
app="${1:?usage: grant-tcc.sh /path/to/OpenDive.app}"
bundle="$(plutil -extract CFBundleIdentifier raw -o - "$app/Contents/Info.plist")"
requirement="$(codesign -d -r- "$app" 2>&1 | sed -n 's/^\(# \)\{0,1\}designated => //p')"
csreq="$(echo "$requirement" | csreq -r- -b /dev/stdout | xxd -p | tr -d '\n')"
now="$(date +%s)"
grant() {
    sudo sqlite3 "$1" "INSERT OR REPLACE INTO access (service, client, client_type, auth_value, auth_reason, auth_version, csreq, flags, last_modified) VALUES ('$2', '$bundle', 0, 2, 3, 1, X'$csreq', 0, $now);"
}
system="/Library/Application Support/com.apple.TCC/TCC.db"
user="$HOME/Library/Application Support/com.apple.TCC/TCC.db"
for service in kTCCServiceScreenCapture kTCCServiceAccessibility kTCCServicePostEvent kTCCServiceListenEvent; do
    grant "$system" "$service"
done
grant "$user" kTCCServiceMicrophone
sudo killall tccd 2>/dev/null || true
sudo sqlite3 "$system" "SELECT service, client, auth_value FROM access WHERE client = '$bundle'"
sqlite3 "$user" "SELECT service, client, auth_value FROM access WHERE client = '$bundle'"
