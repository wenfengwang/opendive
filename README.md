# OpenDive

An open-source voice and screen agent for macOS, in the spirit of [OpenAI Skydive](https://openai.com/index/meet-skydive/). Talk to it about what is on your screen. It answers aloud, clicks, types, scrolls and draws on the screen to show you things.

OpenDive streams real-time audio and video over WebRTC. It is not a screenshot agent: the model sees and hears continuously, including while it acts.

That channel is only open to ChatGPT accounts, so for now OpenDive supports ChatGPT subscription login only.

## Installation

### Download

Get **OpenDive.dmg** from the [latest release](https://github.com/wenfengwang/opendive/releases/latest/download/OpenDive.dmg) and drag it to Applications. It needs macOS 14 or later and a ChatGPT account. Releases are notarized and update themselves.

On first launch, sign in with ChatGPT, then allow Screen Recording, Accessibility and the Microphone. Start a session and ask "What do you see on my screen?".

### Source

You need macOS 14 or later and Swift 6.

```sh
cd macos &&
  swift test &&
  scripts/build-app.sh release &&
  open "$PWD/build/OpenDive.app"
```

See [Releasing](docs/releasing.md) for signed builds.

## Features

<img src="docs/assets/live-panel.png" alt="The OpenDive session bar with its live view open. The assistant answers: Yes, I can see your screen. The OpenDive GitHub repository is open in Chrome." width="560">

| Feature | OpenAI Skydive | OpenDive |
| --- | :---: | :---: |
| Live WebRTC audio and video | ✅ | ✅ |
| Voice input | ✅ | ✅ |
| Typing input | ✅ | ❌ |
| Spoken replies | ❌ | ✅ |
| Multiple displays | ✅ | ✅ |
| Mouse and keyboard control | ✅ | ✅ |
| Labels and shapes on screen | ✅ | ✅ |
| Freehand ink and canvas windows | ✅ | ❌ |
| Pauses when you take over | ✅ | ✅ |
| Stop button | ✅ | ✅ |
| Esc twice to stop | ✅ | ❌ |
| Global shortcut | ✅ | ❌ |
| Custom instructions | ✅ | ❌ |
| Action and model speed | ✅ | ❌ |
| Safety review and click confirmation | ✅ | 🚧 |
| Session history and recordings | ❌ | ✅ |
| Automatic reconnect | ✅ | ✅ |
| macOS 14 to 25 | ❌ | ✅ |
| Open source | ❌ | ✅ |

Skydive's column comes from OpenAI's [Mac guide](https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac) and our [research notes](docs/research/skydive.md).

## How it works

```text
microphone + screen video (all displays) ──WebRTC──▶ chatgpt.com/realtime/sd
                                                          │
                     spoken replies ◀─────────────────────┤
                                                          ▼
your Mac ◀── input executor ◀── action gate ◀── computer.* commands
     └────── on-screen drawings ◀───────────────── (label, line, shape)
```

Audio (Opus) and screen video (H.264) are two continuous WebRTC tracks. The model streams `computer.*` commands back on a data channel.

Each command passes a local action gate before it becomes mouse or keyboard input, and gets a result back. Commands based on an outdated picture are skipped, not replayed.

Microphone audio and screen video go to OpenAI while a session runs, including anything visible on screen. Model confirmation requests are currently approved automatically, so there is no prompt before sensitive actions. Stop ends control at once but cannot undo what already ran.

## License

MIT
