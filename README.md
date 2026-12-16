# OpenDive

**An open-source voice and screen agent for macOS, in the spirit of [OpenAI Skydive](https://openai.com/index/meet-skydive/).** Talk to it about what is on your screen. It answers aloud, clicks, types, scrolls, presses shortcuts and draws on the screen to show you things.

[opendive.ai](https://opendive.ai) · [Download](https://github.com/wenfengwang/opendive/releases/latest) · [Share a use case](https://github.com/wenfengwang/opendive/issues)

> **Experimental.** OpenDive takes real actions on your Mac. Try it with sample data, close sensitive documents and stay present.

## Install

Download **OpenDive.dmg** from the [latest release](https://github.com/wenfengwang/opendive/releases/latest/download/OpenDive.dmg) and drag OpenDive to Applications. It needs macOS 14 or later and a ChatGPT account. Releases are signed with a Developer ID and notarized by Apple, and OpenDive updates itself: it checks in the background and asks before installing (**Check for Updates…** in the menu bar item).

The first launch walks you through it:

1. Sign in with ChatGPT. The connection is stored only on this Mac ([details](docs/research/chatgpt-sign-in.md)).
2. Allow Screen Recording, Accessibility (Device Control and Data Access on newer macOS) and the Microphone. macOS asks you to reopen OpenDive after Screen Recording; the guide picks up where you left off.
3. Start a session and ask "What do you see on my screen?". Press **Stop** on the session bar, or ask it to end the session.

## What it does

<img src="docs/assets/live-panel.png" alt="The OpenDive session bar with its live view open. The assistant answers: Yes, I can see your screen. The OpenDive GitHub repository is open in Chrome." width="560">

- **Sees your screen.** The display under the pointer is the large view; other displays appear as thumbnails it can switch to.
- **Uses the mouse and keyboard.** Its own teal pointer glides to each target and ripples on every click, so you can follow what it does.
- **Draws to show you things.** Labels, lines, shapes and highlights appear on screen until it clears them.
- **Stays out of your way.** Move the mouse or type and it stops acting at once; it picks up from a fresh look at the screen after 1.5 seconds without input.
- **Shows its work.** The chevron on the session bar opens a live view of what was said and done. **Session History** keeps each session's conversation, recordings, transcripts and screen pictures, with a developer view of every event.
- **Recovers.** If the connection drops or video stops reaching the service, it reconnects on its own.
- **Proactive or silent.** It can read replies aloud and narrate tasks, or work quietly with replies on screen only.

## Build from source

You need macOS 14 or later and Swift 6. Quit any running OpenDive before rebuilding.

```sh
cd macos &&
  swift test &&
  scripts/build-app.sh release &&
  open "$PWD/build/OpenDive.app"
```

[Releasing](docs/releasing.md) describes how tagged versions are built, signed and published.

## How it works

```text
microphone + screen video (all displays) ──WebRTC──▶ OpenAI Realtime (your ChatGPT account)
                                                          │
                     spoken replies ◀─────────────────────┤
                                                          ▼
your Mac ◀── input executor ◀── action gate ◀── computer.* commands
     └────── on-screen drawings ◀───────────────── (label, line, shape)
```

The model streams `computer.*` commands on a data channel while you talk. Each one passes a local action gate before it is posted as mouse or keyboard input, and every command gets a result back so the model knows what ran, what was skipped and why. Commands decided on an outdated picture (before you took over, before the drawings changed, or before the large view switched displays) are skipped rather than replayed.

## Privacy and control

- While a session runs, microphone audio and video of your displays stream to OpenAI. That can include background voices and anything visible on screen.
- Session records stay on this Mac for 7 days, up to 2 GB. They include your voice, its transcript (made with OpenAI's transcription model) and screen pictures. Turn off **Save session records** in Settings to keep only timings and states.
- Confirmation requests from the model are currently approved automatically. There is no prompt before a sensitive action.
- Stop ends capture and control at once, but it cannot undo completed actions or retract data already sent.
- ChatGPT tokens stay on this Mac and are never written to logs.

## Research

- **OpenDive** · [Spoken pointing](docs/research/spoken-pointing.md) · [Realtime timing](docs/research/realtime-experiments.md) · [Ordered screenshots](docs/research/astra-multiframe.md) · [Direct API tests](docs/research/openai-direct-api.md) · [Self-hosted models](docs/research/self-hosted-omni-models.md)
- **OpenAI Skydive** · [How it works](docs/research/skydive.md) · [Media path](docs/research/skydive-media-path.md) · [WebRTC signaling](docs/research/how-realtime-sd-works.md) · [Performance](docs/research/performance.md) · [Safety](docs/research/safety.md) · [UX](docs/research/skydive-ux.md)

## License

MIT
