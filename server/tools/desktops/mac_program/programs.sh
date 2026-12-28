#!/bin/sh
# programs.sh: gives a new Mac the programs that the Ubuntu desktop for testing has, with the same settings. Run it once, after install.sh.
#
# They have the same versions, but GIMP 2.10.30 doesn't exist for this processor, and Chromium is the last build before version 156 went its own way.
# Their settings are where they are on Ubuntu, because OSWorld's tasks look for them there. A Mac finds them through links.
set -eu
cd "$(dirname "$0")/../images/ubuntu"
desktop="$HOME/Library/MacDesktop/MacDesktop.app/Contents/MacOS/MacDesktop"
new="$(mktemp -d)"
trap 'hdiutil detach -quiet "$new/disk" 2>/dev/null || true; rm -rf "$new"' EXIT

get() {
    curl -fsSL --retry 5 -o "$new/file" "$2"
    echo "$1  $new/file" | shasum -a 256 -c -
    case "$2" in
    *.dmg) hdiutil attach -quiet -readonly -nobrowse -mountpoint "$new/disk" "$new/file" ;;
    *) ditto -x -k "$new/file" "$new/disk" ;;
    esac
    find "$new/disk" -maxdepth 2 -name '*.app' | while IFS= read -r program; do ditto "$program" "/Applications/${program##*/}"; done
    case "$2" in
    *.dmg) hdiutil detach -quiet "$new/disk" ;;
    *) rm -rf "$new/disk" ;;
    esac
}

get fe0101a4f55acda4d9097f8d1c9d1a89dc569e92d641bff9819aea5ec8cf54cf https://downloadarchive.documentfoundation.org/libreoffice/old/7.3.7.2/mac/aarch64/LibreOffice_7.3.7.2_MacOS_aarch64.dmg
get f28e77cb66c9d75453bbb777c2aca97a6ef5c5afeb849c56bb32cb25f9c4872f 'https://www.googleapis.com/download/storage/v1/b/chromium-browser-snapshots/o/Mac_Arm%2F1706535%2Fchrome-mac.zip?alt=media'
get e01fe842446b552a8ac63e5e4eb796b15053a1cbdc58284f75a4f2c533a867df https://ftp.mozilla.org/pub/thunderbird/releases/140.7.1esr/mac/en-US/Thunderbird%20140.7.1esr.dmg
get 88de2db0075eb79941e624bed8512aa3224b6902bd05134d75e1e23ad754600d https://github.com/VSCodium/vscodium/releases/download/1.91.1.24193/VSCodium-darwin-arm64-1.91.1.24193.zip
get 4c3ae0ce49920fa3a8dd247888cd90fba8fd4a216f8759e8daa14754d25a5ed7 https://download.gimp.org/gimp/v2.10/macos/gimp-2.10.32-1-arm64.dmg

# Ubuntu's Python has these as well.
python3 -m pip install --quiet --user --no-deps --require-hashes -r /dev/stdin <<END
numpy==1.21.5 --hash=sha256:69a5a8d71c308d7ef33ef72371c2388a90e3495dbb7993430e674006f94797d5
Pillow==9.0.1 --hash=sha256:b9618823bd237c0d2575283f2939655f54d51b4527ec3972907a927acbcc5bfc
END

mkdir -p "$HOME/Library/Application Support" "$HOME/.config/GIMP" "$HOME/.thunderbird"
for place in home/.config/google-chrome home/.config/libreoffice home-testing/.config/Code home-testing/.vscode; do ditto "$place" "$HOME/${place#*/}"; done
touch "$HOME/.config/google-chrome/First Run"
ln -s .vscode "$HOME/.vscode-oss"
ln -s ../.thunderbird "$HOME/Library/Thunderbird"
while read -r theirs ours; do ln -s "../../.config/$theirs" "$HOME/Library/Application Support/$ours"; done <<END
google-chrome Chromium
libreoffice LibreOffice
Code VSCodium
GIMP GIMP
END

# On Ubuntu nothing can look for a new version. Here it would come in the middle of the exam.
sed -i '' "s|</oor:items>|<item oor:path=\"/org.openoffice.Office.Jobs/Jobs/org.openoffice.Office.Jobs:Job['UpdateCheck']/Arguments\"><prop oor:name=\"AutoCheckEnabled\" oor:op=\"fuse\" oor:type=\"xs:boolean\"><value>false</value></prop></item>&|" "$HOME/.config/libreoffice/4/user/registrymodifications.xcu"
sed -i '' 's|"updateUrl": "[^"]*"|"updateUrl": ""|' /Applications/VSCodium.app/Contents/Resources/app/product.json
echo '(check-updates no)' >>/Applications/GIMP.app/Contents/Resources/etc/gimp/2.0/gimprc
defaults write org.mozilla.thunderbird EnterprisePoliciesEnabled -bool true
defaults write org.mozilla.thunderbird DisableAppUpdate -bool true

"$desktop" opens /Applications/LibreOffice.app docx xlsx pptx odt ods odp

# The programs at the side of the screen, in the order from Ubuntu.
defaults write com.apple.dock show-recents -bool false
defaults write com.apple.dock persistent-apps -array
for program in Applications/Chromium Applications/Thunderbird Applications/VSCodium Applications/GIMP Applications/LibreOffice 'System/Applications/System Settings' System/Applications/Utilities/Terminal; do
    defaults write com.apple.dock persistent-apps -array-add "<dict><key>tile-data</key><dict><key>file-data</key><dict><key>_CFURLString</key><string>/$program.app</string><key>_CFURLStringType</key><integer>0</integer></dict></dict></dict>"
done
killall Dock
