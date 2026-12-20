# OpenDive

**Compute Sponsor** · Thanks to [<img src="docs/assets/instabox.svg" width="20" height="20" align="middle" alt=""> InstaBox](https://instabox.sh) for sponsoring OpenDive with GPU and CPU resources.

OpenDive combines data collection, training, real-time inference and end-to-end evaluation in one open-source framework for native full-duplex models that listen to you, watch your screen and operate your computer at the same time. Our goal is an entirely open-source system that completes real tasks as reliably as [OpenAI SkyDive](https://openai.com/index/meet-skydive/), reacts as quickly and feels as natural to work with.

**We will also open-source the datasets and training recipes we develop for OpenDive.**

You shouldn't have to plan the whole task before you start talking. Here's how it should feel:

> “Open Settings and turn on…” — Settings opens while you're still talking.
>
> “Bluetooth… actually, Wi-Fi.” — The model goes to Wi-Fi instead.
>
> “Wait, don't.” — It stops before touching the switch.

That's what we mean by **native full duplex**. One model should keep listening and watching the screen while it thinks, acts or speaks. That same model decides when to wait, where to click and when to ask. No separate speech recognizer waits for you to finish and hands a transcript to another model.

**[Principles](docs/plan/PRINCIPLES.md) · [Methodology](docs/plan/METHODOLOGY.md)**

## What's here today

**The open model isn't ready for everyday use.** We haven't shown that it matches SkyDive. Natural spoken replies and stopping reliably when you say “stop” remain research goals. Our earlier [cascade experiments](server/tools/cascade/README.md) are historical baselines, not our current design or final results.

- [Evaluation](docs/plan/native-eval.md) runs spoken tasks on a virtual desktop and checks the application's state to see whether the task succeeded.
- [Data collection](docs/plan/native-data.md) and [training](server/tools/native_train/README.md) use recordings of speech, screen changes, actions and their results.
- The [inference server](server/README.md) receives live audio, screen video and action results over WebRTC. It returns commands and text, not speech. Native inference requires CUDA, local weights and a matching training export.
- The [Mac download](#macos-client) uses OpenAI by default. It doesn't include a trained OpenDive model.

### Run the protocol tests

From the repository root, with Python 3.11 or later:

```sh
cd server
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/python -m pytest -q tests/test_session_flow.py::test_scripted_sequence tests/test_golden.py
```

These tests use a simulated client and check the message format against the Mac client's test fixtures. No model, GPU or desktop is needed.

**Does the model still move a file after “Actually, leave that one”?** Share a reproducible case in words: the starting screen, the timing of the correction, what happened and what you expected. Use fictional examples, not recordings, screenshots or personal data.

## macOS client

With OpenAI's hosted service, you can ask the [Mac app](macos/) about what's on screen. It can read replies aloud, click, type, scroll and draw on the screen to show you things.

<img src="docs/assets/live-panel.png" alt="The OpenDive session bar with its live view open. The assistant answers: Yes, I can see your screen. The OpenDive GitHub repository is open in Chrome." width="560">

### Download

Download [OpenDive.dmg](https://github.com/wenfengwang/opendive/releases/latest/download/OpenDive.dmg) and drag OpenDive to Applications. You need a Mac running macOS 14 or later, a microphone and, for the default service, a ChatGPT subscription. Releases are notarized and update automatically.

Sign in with ChatGPT and allow Microphone, Screen Recording and Accessibility.

### Before you start a session

**The app automatically approves confirmation requests.** Sensitive actions can run without a prompt. It skips stale commands and pauses when you take over. Use the **Stop** button to end control, not a voice command. Stop can't undo actions that already ran.

By default, the app connects through `chatgpt.com/realtime/sd`. It continuously streams microphone audio and video of **all displays** to OpenAI over WebRTC during a session. Commands come back over a data channel.

The app saves voice recordings, transcripts from OpenAI and screen images on your Mac by default. Turn off **Save session records** before starting a session to keep only timings and states.

### Build from source

With Swift 6, from the repository root:

```sh
cd macos &&
  swift test &&
  scripts/build-app.sh release &&
  open "$PWD/build/OpenDive.app"
```

See [Releasing](docs/releasing.md) for signed builds.

When running a build from source, set both `OPENDIVE_SIGNALING_URL` and `OPENDIVE_DEV_TOKEN` to use a trusted [development server](server/README.md) for the live session instead of ChatGPT. That server receives your audio and video and can control your Mac. Spoken replies and transcription can still use OpenAI.

<details>
<summary>Mac app comparison: SkyDive and OpenDive with OpenAI's hosted service</summary>

| Feature | OpenAI SkyDive | OpenDive client + hosted service |
| --- | :---: | :---: |
| Live WebRTC audio and video, voice input, multiple displays | Yes | Yes |
| Mouse and keyboard control, on-screen labels and shapes | Yes | Yes |
| Pause on takeover, Stop button, automatic reconnect | Yes | Yes |
| Typed requests, freehand ink and canvas windows | Yes | No |
| Double Esc to stop, global shortcut, custom instructions, speed controls | Yes | No |
| Safety review and click confirmation | Yes | Partial; confirmations auto-approved |
| Spoken replies, session history and recordings | No | Yes |
| macOS 14 to 25 | No | Yes |
| Open-source client | No | Yes |

SkyDive's column comes from OpenAI's [Mac guide](https://help.openai.com/en/articles/20001745-using-skydive-on-your-mac) and our [research notes](docs/research/skydive.md).

</details>

## License

OpenDive's code is licensed under the [MIT License](LICENSE). Third-party code, model weights, datasets and other assets retain their own licenses.
