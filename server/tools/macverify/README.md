# Real OpenDive client against sd-server on one Mac

Runs the real macOS client and `sd_server` on the same Mac, with no ChatGPT account. Checked on an InstaBox `macos` machine (macOS 26.6.2, Apple M6 virtual, Command Line Tools only, SIP off, passwordless sudo, 1440x900 display, no microphone).

## Steps

```
cd server/tools/macverify    # a checkout of the macverify branch on the Mac
./setup-mac.sh        # brew: uv cliclick sox switchaudio-osx blackhole-2ch blackhole-16ch; server venv; skips onboarding and update checks; Silent speaking
./build-client.sh     # build-app.sh debug, ad-hoc signed
./run.sh              # grants TCC, starts serve.py on 127.0.0.1:8080 and the client with the development server variables
cliclick c:720,444    # Start (launcher centre on a 1440x900 screen)
```

The first session after a new signature shows macOS's "bypass the system private window picker" prompt; there is no video until it is allowed (`cliclick` on Allow works).

## Pieces

| File | What it does |
| --- | --- |
| `serve.py` | `sd_server` with an empty script and test routes on the newest session: `POST /macverify/commands` (body `{"updates": [...]}`), `POST /macverify/event`, `GET /macverify/audio?seconds=N&path=WAV`, `GET /macverify/frame?path=PNG`, `GET /macverify/log` (results, received event types, rejected events, media stats, offer and answer SDP lines) |
| `grant-tcc.sh APP` | writes Screen Recording, Accessibility, PostEvent and ListenEvent into the system TCC.db and Microphone into the user TCC.db, with the app's designated requirement; needs SIP off. Run after every rebuild: an ad-hoc signature changes with each build |
| `say-to-mic.sh "text"` | `say` to a 48 kHz WAV, played into BlackHole 2ch, which the client records as its microphone |
| `build-client.sh` | builds with the macOS 26.5 SDK when there is no Xcode (the 27.0 SDK's SwiftUI `@State` is a macro whose plugin ships only with Xcode) |
| `test-client.sh` | `swift test` with only the Command Line Tools: the native build system, the 26.5 SDK, and explicit paths to `Testing.framework` and the `TestingMacros` plugin, which the default build system does not load |

## Client switches

- `OPENDIVE_SIGNALING_URL` and `OPENDIVE_DEV_TOKEN` (both, passed with `open --env`): the session posts its offer there with that bearer token and skips the ChatGPT account check.
- Onboarding (it requires a ChatGPT sign-in): `defaults write ai.opendive.mac onboarding.completed -bool true`.
- Spoken replies and session transcripts use the ChatGPT account and stay off or fail: Speaking is set to Silent; transcripts are logged as failed.

## Audio

The client captures through Apple's voice processing (VPIO). On this virtual Mac, VPIO returns silence when the output device is the VM's "Apple Virtual Sound Device", whatever the input. With BlackHole 16ch as the output device and BlackHole 2ch as the input, the microphone signal passes. `setup-mac.sh` sets both.

## What the first run showed

On December 18, 2026, the real client connected to our server for the first time. All five checks passed. The raw records are kept outside the repository.

- The WebRTC handshake finished and the data channel opened.
- H.264 video at 1200×752 and about 15 frames per second, and 48 kHz Opus audio, reached the server.
- Clicks, streaming typing (including Chinese), Enter, keyboard shortcuts, scrolling and labels ran on the Mac and returned acknowledgments.
- After a takeover with `cliclick` or over VNC, commands returned `skipped/user_input` and the client sent a notification.
- Speech reached the server through BlackHole with a spectral correlation of 0.909 to the original utterance. We didn't check recognition.

The client sends no frames while the screen is still, so the server can't treat "no new frames" as a broken stream. In this version a command's screen timestamp could be 140 seconds old. The server now also uses the stream's sender reports to date a still screen (`still_since_capture` in [`media.py`](../../src/sd_server/media.py)).

## Against the public server

Before running `public.sh`, export `OPENDIVE_PROJECT`, `OPENDIVE_VM` and `OPENDIVE_ZONE` for the [deployed server](../deploy/README.md#usage), not the rented Mac. None of the values may be empty.

`public.sh` (run here, not on the Mac) does the same with the server on the cloud VM of `tools/deploy` instead of on the Mac: it rents a macOS machine, builds the client there, starts it against `https://<external IP>/realtime/sd` with the token from `~/.config/opendive-net/<vm>.token`, presses Start and Allow (`mac-public.sh`), and runs `remote.py check` from here: session and SDP, media, ping, basic commands, three tasks checked on the Mac (a Finder folder, TextEdit typing, Calculator 12*34 through the clipboard), the still-screen capture time, takeover, voice and a reconnect after a 40 s UDP block. The Mac is deleted when the script exits (`MACVERIFY_KEEP_ON_FAILURE=1` keeps it after a failure; it then deletes itself 6 h after creation). A macOS lease is billed for at least 24 hours.

`computer.text` with several characters reaches Calculator as its first character only; the check types there one key per command.
