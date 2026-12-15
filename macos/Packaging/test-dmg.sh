#!/bin/bash
# Exercise packaging with a tiny signed fixture, without starting or installing an app.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .build
scratch=$(mktemp -d "$PWD/.build/dmg-test.XXXXXXXX")
trap 'rm -rf "$scratch"' EXIT
app="$scratch/OpenDive.app"
out="$scratch/preview files"
plist="$app/Contents/Info.plist"
binary="$app/Contents/MacOS/OpenDiveApp"

mkdir -p "$app/Contents/MacOS" "$out"
printf 'int main(void) { return 0; }\n' | clang -x c -o "$binary" -
plutil -create xml1 "$plist"
plutil -insert CFBundleIdentifier -string org.opendive.OpenDive "$plist"
plutil -insert CFBundleExecutable -string OpenDiveApp "$plist"
plutil -insert CFBundleShortVersionString -string 0.1.0 "$plist"
plutil -insert CFBundleVersion -string 1 "$plist"
plutil -insert CFBundlePackageType -string APPL "$plist"

sign_fixture() {
    codesign --force --sign - --timestamp=none "$app"
}

expect_failure() {
    if bash package-dmg.sh "$app" "$out" >"$scratch/log" 2>&1; then
        echo "Unexpected packaging success for $1" >&2
        exit 1
    fi
    grep -Fq "$1" "$scratch/log" || { cat "$scratch/log" >&2; exit 1; }
}

for key in OpenDiveEndpoint OpenDiveModel; do
    plutil -insert "$key" -string fixture "$plist"
    sign_fixture
    expect_failure "gateway defaults"
    plutil -remove "$key" "$plist"
done

# Even a correctly signed executable can still contain private build paths.
printf 'char source[] = "/%s/fixture/build/main.swift"; int main(void) { return 0; }\n' Users |
    clang -x c -o "$binary" -
sign_fixture
expect_failure "build path"
printf 'int main(void) { return 0; }\n' | clang -x c -o "$binary" -

mkdir -p "$app/Contents/Resources"
touch "$app/Contents/Resources/leftover.txt"
sign_fixture
expect_failure "unexpected file"
mv "$app/Contents/Resources/leftover.txt" "$scratch/"

sign_fixture
plutil -replace CFBundleVersion -string 2 "$plist"
expect_failure "signature"
test -z "$(ls -A "$out")"

sign_fixture
bash package-dmg.sh "$app" "$out"
image="OpenDive-0.1.0-preview-$(lipo -archs "$binary").dmg"
test -s "$out/$image"
expect_failure "already exists"
(cd "$out" && shasum -a 256 -c "$image.sha256")
echo "Preview packaging tests passed."
