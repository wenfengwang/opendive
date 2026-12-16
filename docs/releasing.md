# Releasing OpenDive

Releases are built by GitHub Actions (`.github/workflows/release.yml`) when a `v*` tag is pushed. The workflow tests the package, builds a Developer ID signed app with the hardened runtime, notarizes and staples it, and publishes a GitHub Release with:

- `OpenDive.dmg`: the download. The website links to `releases/latest/download/OpenDive.dmg`.
- `OpenDive-<version>.zip`: the Sparkle update archive, signed with the Sparkle EdDSA key.
- `appcast.xml`: the Sparkle feed. The app reads `releases/latest/download/appcast.xml`, so the newest release is always the feed.

## Cut a release

1. Make sure `main` has everything and that `swift test` passes in `macos/`.
2. Tag the commit on `main` and push the tag:

   ```sh
   git tag v0.2.0
   git push origin v0.2.0
   ```

3. Watch the **Release** workflow. When it finishes, the release is live and installed copies are offered the update on their next background check.

The version comes from the tag (`v0.2.0` → `CFBundleShortVersionString` `0.2.0`). The build number (`CFBundleVersion`, which Sparkle compares) is the commit count of the tagged commit, `git rev-list --count HEAD`. It only grows while releases are tagged on `main` and its history is never rewritten.

Release notes come from Conventional Commit subjects since the previous `v*` tag (`macos/scripts/release-notes.sh`), grouped into features, fixes and other changes.

## Repository secrets

| Secret | Contents |
| --- | --- |
| `MACOS_CERTIFICATE_P12` | Base64 of the Developer ID Application certificate and private key (.p12) |
| `MACOS_CERTIFICATE_PASSWORD` | Password of that .p12 |
| `APPLE_TEAM_ID` | Apple team ID; the workflow checks the imported identity belongs to it |
| `NOTARY_KEY_P8` | Base64 of the App Store Connect API key (.p8) used by `notarytool` |
| `NOTARY_KEY_ID` | Key ID of that API key |
| `NOTARY_ISSUER_ID` | Issuer ID of that API key |
| `SPARKLE_PRIVATE_KEY` | Sparkle EdDSA private key, as exported by `generate_keys -x` |

## Sparkle keys

Sparkle's tools come with the Swift package. After `swift package resolve` in `macos/` they are in `macos/.build/artifacts/sparkle/Sparkle/bin/`.

```sh
cd macos
.build/artifacts/sparkle/Sparkle/bin/generate_keys --account opendive          # creates the key in the login keychain and prints the public key
.build/artifacts/sparkle/Sparkle/bin/generate_keys --account opendive -x key.txt   # exports the private key
```

- Put the printed public key in `macos/Resources/SparklePublicKey.txt`. `build-app.sh` writes it to `SUPublicEDKey` in Info.plist. A distribution build fails while the file still holds the placeholder.
- Store the contents of `key.txt` in the `SPARKLE_PRIVATE_KEY` secret, keep a backup in a password manager, then delete `key.txt`.
- Never replace the key pair once a release has shipped: installed copies only accept updates signed by the key they were built with.

## Build a release locally

`macos/scripts/release.sh` is what CI runs, and it works on a Mac with the Developer ID identity in the keychain:

```sh
cd macos
NOTARY_KEY_PATH=~/keys/AuthKey.p8 NOTARY_KEY_ID=... NOTARY_ISSUER_ID=... \
    scripts/release.sh 0.2.0
```

The output goes to `macos/build/release/`. Without `SPARKLE_PRIVATE_KEY_PATH` the Sparkle key is read from the login keychain (`opendive` account). `SKIP_NOTARIZE=1` skips notarization and stapling for a dry run.

For everyday builds, `scripts/build-app.sh` still works without arguments. It signs with a Developer ID identity when one is present, then Apple Development, then ad hoc. `--version`, `--build`, `--output` and `--distribution` select the release settings.

## Verify a release

Download `OpenDive.dmg` from the release, open it, and check the app:

```sh
spctl -a -vv -t open --context context:primary-signature OpenDive.dmg
xcrun stapler validate OpenDive.dmg
spctl -a -vv /Volumes/OpenDive/OpenDive.app      # expect: accepted, source=Notarized Developer ID
xcrun stapler validate /Volumes/OpenDive/OpenDive.app
codesign -dv --verbose=4 /Volumes/OpenDive/OpenDive.app   # Developer ID Application, runtime flag, timestamp
codesign --verify --deep --strict /Volumes/OpenDive/OpenDive.app
```

To check updates end to end, install the previous release, choose **Check for Updates…** from the OpenDive menu or the menu bar item, and confirm Sparkle offers and installs the new version.
