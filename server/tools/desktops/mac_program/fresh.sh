#!/bin/sh
# fresh.sh keep: keeps the files and the settings of the user as they are now.
# fresh.sh put:  ends all programs without saving, and puts everything back as it was then. What has come into the home folder since is deleted, so this is only for a Mac that nobody needs for anything else.
#
# MacDesktop runs it, because the system opens the folders of a user only to programs that the user has allowed to see them.
set -eu
ours="$HOME/Library/MacDesktop"
kept="$ours/kept"

# The trash is closed to all programs, and .ssh is how others get in.
names() {
    find "$1" -mindepth 1 -maxdepth 1 ! -name Library ! -name .Trash ! -name .ssh | sed 's|.*/||'
}

# Where the programs of the tasks have their settings.
places() {
    cat <<END
Saved Application State
Application Support/Chromium
Application Support/GIMP
Application Support/LibreOffice
Application Support/VSCodium
Thunderbird
END
}

# Puts one thing where another is or was. Of a folder it changes what is inside and not the folder itself, because the system doesn't let go of those of the user. Copies take no room on the disk until they change (APFS).
put() {
    if [ -d "$1" ] && [ ! -L "$1" ]; then
        [ ! -L "$2" ] || rm "$2"
        mkdir -p "$2"
        find "$2" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
        cp -cRPp "$1/." "$2"
    else
        rm -rf "${2:?}"
        [ ! -e "$1" ] && [ ! -L "$1" ] || cp -cPp "$1" "$2"
    fi
}

all() {
    mkdir -p "$2/Library/Application Support" "$2/Library/Preferences"
    { names "$1"; names "$2"; } | sort -u | while IFS= read -r name; do put "$1/$name" "$2/$name"; done
    places | while IFS= read -r place; do put "$1/Library/$place" "$2/Library/$place"; done
    # Some settings are closed to all programs. No program can have changed them either.
    (cd "$2/Library/Preferences" && find . -name '*.plist') | while IFS= read -r plist; do
        [ -e "$1/Library/Preferences/$plist" ] || rm -f "$2/Library/Preferences/$plist" 2>/dev/null || true
    done
    (cd "$1/Library/Preferences" && find . -name '*.plist') | while IFS= read -r plist; do
        cmp -s "$1/Library/Preferences/$plist" "$2/Library/Preferences/$plist" && continue
        mkdir -p "$(dirname "$2/Library/Preferences/$plist")"
        cp -cp "$1/Library/Preferences/$plist" "$2/Library/Preferences/$plist" 2>/dev/null || true
    done
}

check() {
    names "$kept" | while IFS= read -r name; do diff -r -x .DS_Store "$kept/$name" "$HOME/$name"; done
    places | while IFS= read -r place; do [ ! -d "$kept/Library/$place" ] || diff -r "$kept/Library/$place" "$HOME/Library/$place"; done
}

case "$1" in
keep)
    rm -rf "$kept"
    all "$HOME" "$kept"
    ;;
put)
    [ -d "$kept" ] || { echo "nothing has been kept" >&2; exit 1; }
    "$MAC_DESKTOP" quit
    pkill -KILL -f '[L]ibreOfficePython' || true
    # cfprefsd has the settings in its memory and writes them down later.
    killall -KILL cfprefsd || true
    all "$kept" "$HOME"
    killall -KILL cfprefsd Finder Dock || true
    pbcopy </dev/null
    until pgrep -x Finder && pgrep -x Dock; do sleep 0.1; done >/dev/null
    check >&2
    ;;
*)
    echo "fresh.sh keep|put" >&2
    exit 1
    ;;
esac
