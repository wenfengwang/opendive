#!/usr/bin/env bash
set -euo pipefail
macos="$(cd "$(dirname "$0")/../../../macos" && pwd)"
tools=/Library/Developer/CommandLineTools
frameworks="$tools/Library/Developer/Frameworks"
cd "$macos"
SDKROOT="$tools/SDKs/MacOSX26.5.sdk" swift test --build-system native \
    -Xswiftc -F -Xswiftc "$frameworks" -Xlinker -F -Xlinker "$frameworks" -Xlinker -rpath -Xlinker "$frameworks" \
    -Xswiftc -plugin-path -Xswiftc "$tools/usr/lib/swift/host/plugins/testing"
