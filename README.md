# OpenDive

**An open-source voice and screen agent for macOS, in the spirit of [OpenAI Skydive](https://openai.com/index/meet-skydive/).** Talk to it about the display under your pointer. It answers aloud, clicks, types, scrolls and presses shortcuts.

[opendive.ai](https://opendive.ai) · [Share a use case](https://github.com/wenfengwang/opendive/issues)

> **Experimental.** OpenDive takes real actions on your Mac. Try it with sample data, close sensitive documents and stay present.

## Quickstart

You need macOS 14 or later and Swift 6. Quit any running OpenDive before rebuilding.

```sh
cd macos &&
  swift test &&
  scripts/build-app.sh release &&
  open "$PWD/build/OpenDive.app"
```

1. Open **Settings** and choose **Continue with ChatGPT**. The connection is stored only on this Mac ([details](docs/research/chatgpt-sign-in.md)).
2. Grant Microphone, Screen Recording and Accessibility.
3. Press **Start** and try "What's on my screen?". Press **Stop** on the session bar to end it.

## How it works

```text
microphone + display under the pointer ──WebRTC──▶ OpenAI Realtime (your ChatGPT account)
                                                          │
                     spoken replies ◀─────────────────────┤
                                                          ▼
your Mac ◀── input executor ◀── action gate ◀── computer.* commands
```

The model streams `computer.*` commands (click, drag, scroll, type, press, hotkey) on a data channel while you talk. Each one passes a local action gate before it is posted as mouse or keyboard input. Touch the mouse or keyboard and OpenDive stops acting; it resumes after 1.5 seconds without input.

## Privacy and control

- While a session runs, microphone audio and video of the display under the pointer stream to OpenAI. That can include background voices and anything visible on that display.
- Confirmation requests from the model are currently approved automatically. There is no prompt before a sensitive action.
- Stop ends capture and control at once, but it cannot undo completed actions or retract data already sent.
- ChatGPT tokens stay on this Mac and are never written to logs.

## Research

- **OpenDive** · [Spoken pointing](docs/research/spoken-pointing.md) · [Realtime timing](docs/research/realtime-experiments.md) · [Ordered screenshots](docs/research/astra-multiframe.md) · [Direct API tests](docs/research/openai-direct-api.md) · [Self-hosted models](docs/research/self-hosted-omni-models.md)
- **OpenAI Skydive** · [How it works](docs/research/skydive.md) · [Media path](docs/research/skydive-media-path.md) · [WebRTC signaling](docs/research/how-realtime-sd-works.md) · [Performance](docs/research/performance.md) · [Safety](docs/research/safety.md) · [UX](docs/research/skydive-ux.md)

## License

MIT
