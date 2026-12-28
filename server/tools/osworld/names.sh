#!/bin/sh
# Does on a Mac what the program of this name does on Ubuntu. `mac.py` puts it there under each name in the list, for OSWorld's commands.
case "${0##*/}" in
code) exec /Applications/VSCodium.app/Contents/Resources/app/bin/codium "$@" ;;
gimp) exec /Applications/GIMP.app/Contents/MacOS/gimp "$@" ;;
gnome-terminal)
    for option; do case "$option" in --working-directory=*) exec open -a Terminal "${option#*=}" ;; esac; done
    exec open -a Terminal "$HOME"
    ;;
google-chrome) exec /Applications/Chromium.app/Contents/MacOS/Chromium --no-first-run --no-default-browser-check --test-type "$@" ;;
libreoffice | soffice) exec /Applications/LibreOffice.app/Contents/MacOS/soffice "$@" ;;
# A Mac shows with a sign behind the rights that the system has written something down about a file.
ls) /bin/ls "$@" | sed 's/^\([-d][-rwxsStT]\{9\}\)[@+]/\1/' ;;
nautilus | xdg-open) exec open "$@" ;;
pactl)
    case "$1 $2" in
    "list short") echo "0 mac" ;;
    "list sinks") echo "	Volume: front-left: 0 / $(osascript -e 'output volume of (get volume settings)')% / 0 dB" ;;
    "set-sink-mute "*) osascript -e "set volume output muted $([ "$3" = 0 ] && echo false || echo true)" ;;
    "set-sink-volume "*) osascript -e "set volume output volume ${3%\%}" ;;
    *) exit 1 ;;
    esac
    ;;
pulseaudio) ;;
python) exec python3 "$@" ;;
thunderbird)
    # A profile belongs to the folder that the program is in, by this number. The first is Ubuntu's.
    sed -i '' s/FDC34C9F024745EB/712DAF5A23ABECDC/ "$HOME/.thunderbird/profiles.ini" "$HOME/.thunderbird/installs.ini"
    exec /Applications/Thunderbird.app/Contents/MacOS/thunderbird "$@"
    ;;
*) echo "${0##*/}: not known here" >&2; exit 127 ;;
esac
