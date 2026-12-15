#!/bin/bash
# Usage: bash macos/package-dmg.sh [path/to/OpenDive.app [output-directory]]
# Local development preview only. This does not sign or notarize a release.
set -euo pipefail

fail() {
    echo "OpenDive packaging failed: $*" >&2
    exit 1
}

[[ $# -le 2 ]] || fail "expected [OpenDive.app [output-directory]]"
root=$(cd "$(dirname "$0")" && pwd)
app=${1:-"$root/.build/Review/OpenDive.app"}
out=${2:-"$root/.build/Distribution"}
plist="$app/Contents/Info.plist"
binary="$app/Contents/MacOS/OpenDiveApp"

[[ -f "$plist" && -x "$binary" ]] || fail "build OpenDive.app first"
[[ -z "$(find "$app" -type l -print -quit)" ]] || fail "unexpected link inside app"
unexpected=$(cd "$app" && find . ! -type d \
    ! -path ./Contents/Info.plist \
    ! -path ./Contents/MacOS/OpenDiveApp \
    ! -path ./Contents/Resources/OpenDive.icns \
    ! -path ./Contents/_CodeSignature/CodeResources -print -quit)
[[ -z "$unexpected" ]] || fail "unexpected file inside preview app"
# Scan the binary without printing any matched paths. A read error must fail closed.
if LC_ALL=C grep -aEq '/(Users|home|private/var/folders|worktrees)/' "$binary"; then
    fail "local build path in executable"
elif [[ $? != 1 ]]; then
    fail "could not inspect executable"
fi
[[ "$(plutil -extract CFBundleIdentifier raw "$plist")" = org.opendive.OpenDive &&
   "$(plutil -extract CFBundleExecutable raw "$plist")" = OpenDiveApp ]] || fail "unexpected app"
for key in OpenDiveEndpoint OpenDiveModel; do
    if plutil -extract "$key" xml1 -o - "$plist" >/dev/null 2>&1; then
        fail "rebuild without local gateway defaults"
    fi
done
codesign --verify --deep --strict "$app" || fail "invalid signature"
codesign --display --verbose "$app" 2>&1 | grep '^Signature=adhoc$' >/dev/null ||
    fail "expected a local ad hoc signature for this preview"

version=$(plutil -extract CFBundleShortVersionString raw "$plist")
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "invalid preview version"
arch=$(lipo -archs "$binary")
case "$arch" in
    arm64|x86_64) ;;
    'x86_64 arm64'|'arm64 x86_64') arch=universal ;;
    *) fail "unexpected architecture" ;;
esac
image="OpenDive-$version-preview-$arch.dmg"
mkdir -p "$out"
for file in "$out/$image" "$out/$image.sha256"; do
    [[ ! -e "$file" && ! -L "$file" ]] || fail "$file already exists"
done

work=$(mktemp -d "$out/.opendive-dmg.XXXXXXXX")
stage="$work/payload"
volume="$work/volume"
mounted=false
cleanup() {
    if $mounted; then
        hdiutil detach -quiet "$volume" || { echo "Could not detach $volume" >&2; return 1; }
    fi
    rm -rf "$work"
}
trap cleanup EXIT
mkdir "$stage" "$volume"
ditto "$app" "$stage/OpenDive.app"
ln -s /Applications "$stage/Applications"
cp "$root/../LICENSE" "$stage/LICENSE"

hdiutil create -quiet -volname "OpenDive Preview" -format UDZO -fs HFS+ \
    -srcfolder "$stage" "$work/$image"
hdiutil verify -quiet "$work/$image"
hdiutil attach -quiet -readonly -nobrowse -noautoopen -mountpoint "$volume" "$work/$image"
mounted=true
[[ "$(readlink "$volume/Applications")" = /Applications ]] || fail "wrong Applications link"
cmp "$root/../LICENSE" "$volume/LICENSE"
codesign --verify --deep --strict "$volume/OpenDive.app"
diff -qr "$app" "$volume/OpenDive.app" || fail "disk image changed the app"
hdiutil detach -quiet "$volume"
mounted=false

(cd "$work" && shasum -a 256 "$image" > "$image.sha256")
ln "$work/$image" "$out/$image"
ln "$work/$image.sha256" "$out/$image.sha256"
echo "Verified local ad hoc preview. No Developer ID signing or Apple notarization."
echo "$out/$image"
echo "$out/$image.sha256"
