#!/usr/bin/env bash
# Build, sign, notarize and package an OpenDive release into build/release/.
# Usage: scripts/release.sh <version> [build-number]
# The build number defaults to the commit count of HEAD, which only grows along main.
# Notarization needs NOTARY_KEY_PATH (.p8 file), NOTARY_KEY_ID and NOTARY_ISSUER_ID;
# SKIP_NOTARIZE=1 skips it for a local dry run.
# Sparkle signing reads the EdDSA private key from SPARKLE_PRIVATE_KEY_PATH (a file exported with
# generate_keys --account opendive -x), or from the login keychain's "opendive" account when unset.
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
    echo "Usage: scripts/release.sh <version> [build-number]" >&2
    exit 2
fi

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

version="$1"
build_number="${2:-$(git rev-list --count HEAD)}"
repo="https://github.com/wenfengwang/opendive"
tag="v$version"
out="$root/build/release"
app="$out/OpenDive.app"
dmg="$out/OpenDive.dmg"
archive="$out/OpenDive-$version.zip"
appcast="$out/appcast.xml"
sign_update="$root/.build/artifacts/sparkle/Sparkle/bin/sign_update"

if [[ "${SKIP_NOTARIZE:-0}" != 1 ]]; then
    for name in NOTARY_KEY_PATH NOTARY_KEY_ID NOTARY_ISSUER_ID; do
        if [[ -z "${!name:-}" ]]; then
            echo "$name is not set." >&2
            exit 1
        fi
    done
fi

rm -rf "$out"
mkdir -p "$out"
scripts/build-app.sh release --version "$version" --build "$build_number" --output "$out" --distribution

if [[ ! -x "$sign_update" ]]; then
    echo "Missing Sparkle's sign_update at $sign_update" >&2
    exit 1
fi

# Sign the DMG with the exact certificate that signed the app, by SHA-1, so a duplicate keychain
# entry for the same name cannot make codesign ambiguous.
certs="$(mktemp -d)"
trap 'rm -rf "$certs"' EXIT
(cd "$certs" && codesign -d --extract-certificates "$app" 2>/dev/null)
identity="$(openssl x509 -inform DER -in "$certs/codesign0" -noout -fingerprint -sha1 |
    sed 's/.*=//; s/://g')"

notarize() {
    if [[ "${SKIP_NOTARIZE:-0}" == 1 ]]; then
        echo "Skipping notarization of $1" >&2
        return
    fi
    xcrun notarytool submit "$1" \
        --key "$NOTARY_KEY_PATH" --key-id "$NOTARY_KEY_ID" --issuer "$NOTARY_ISSUER_ID" \
        --wait
}

staple() {
    if [[ "${SKIP_NOTARIZE:-0}" == 1 ]]; then
        return
    fi
    xcrun stapler staple "$1"
    xcrun stapler validate "$1"
}

# Notarize the app on its own first so the copy inside the DMG and the update archive both carry
# a stapled ticket and open offline.
ditto -c -k --keepParent "$app" "$out/notarize.zip"
notarize "$out/notarize.zip"
rm "$out/notarize.zip"
staple "$app"

staging="$out/dmg"
mkdir -p "$staging"
ditto "$app" "$staging/OpenDive.app"
ln -s /Applications "$staging/Applications"
hdiutil create -volname OpenDive -srcfolder "$staging" -fs HFS+ -format UDZO -ov "$dmg"
rm -rf "$staging"
codesign --force --sign "$identity" --timestamp "$dmg"
notarize "$dmg"
staple "$dmg"

ditto -c -k --sequesterRsrc --keepParent "$app" "$archive"
if [[ -n "${SPARKLE_PRIVATE_KEY_PATH:-}" ]]; then
    signature="$("$sign_update" --ed-key-file "$SPARKLE_PRIVATE_KEY_PATH" "$archive")"
else
    signature="$("$sign_update" --account opendive "$archive")"
fi
if [[ "$signature" != sparkle:edSignature=* ]]; then
    echo "sign_update did not return an EdDSA signature." >&2
    exit 1
fi

cat > "$appcast" <<XML
<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:sparkle="http://www.andymatuschak.org/xml-namespaces/sparkle">
  <channel>
    <title>OpenDive</title>
    <link>$repo</link>
    <item>
      <title>OpenDive $version</title>
      <pubDate>$(LC_ALL=C date -u "+%a, %d %b %Y %H:%M:%S +0000")</pubDate>
      <sparkle:version>$build_number</sparkle:version>
      <sparkle:shortVersionString>$version</sparkle:shortVersionString>
      <sparkle:minimumSystemVersion>14.0</sparkle:minimumSystemVersion>
      <sparkle:fullReleaseNotesLink>$repo/releases/tag/$tag</sparkle:fullReleaseNotesLink>
      <enclosure url="$repo/releases/download/$tag/OpenDive-$version.zip" type="application/octet-stream" $signature/>
    </item>
  </channel>
</rss>
XML
xmllint --noout "$appcast"

echo "Release $version ($build_number) is in $out:"
ls -1 "$out"
