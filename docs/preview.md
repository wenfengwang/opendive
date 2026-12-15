# OpenDive for Mac · Developer preview

[Project](../README.md) · [Progress](progress.md) · [Native acceptance cases](tasks/P3-native.md)

OpenDive is the Mac app in the Open Skydive project. This preview keeps independent drafts in one floating panel. It starts in **Offline tools** with no microphone, window capture or model request. It cannot operate arbitrary apps or automate Apple Notes.

## Try a task

1. Select **Packing list** and press Return. The sample text appears in a new draft.
2. Choose **Bullets**. Use **Take over** to edit the list yourself. **Finish edit** protects your changes from automatic writing.
3. Press **⌘N** to start another task. Choose **旅行计划**, press Return, then choose **Shorten**. Return to the list using the task menu. Each entry keeps its task number and initial title across edits.
4. Use **⌘S** to save a plain-text copy of a stable draft before you end the session. Choose **End session** in the session menu to clear the drafts and disconnect.

**Pause** holds draft updates. **Resume** continues the same task. While paused, a new instruction waits for Resume. **⌘.** stops the selected running task and keeps the text already shown. A stopped task stays stopped. A hosted provider may keep generating during Pause. Stop cannot undo a request already sent.

Save any work you want to keep. Drafts live in memory. OpenDive clears its session when the Mac locks or goes to sleep.

## Choose a writing mode

| Mode | How it works |
| --- | --- |
| Offline tools | Type text directly or use `Write:` followed by text. Apply `Bullets`, `Sort`, `Deduplicate` or `Shorten`. The corresponding Chinese commands are `列表`, `排序`, `去重` and `缩短`. These operations use fixed rules. |
| Apple on-device | When available, the system language model uses the current draft and instruction. If unavailable, choose a different writing mode yourself. |
| OpenAI · Astra | Choose **Connect OpenAI** and enter a numeric loopback URL with an explicit port and the path `/v1/responses`. Use `gpt-6.3-astra` or a route prefix followed by `/gpt-6.3-astra`. The gateway must accept local requests without a client credential. |

OpenAI mode requires a session opt-in. The gateway can forward what you submit, including reviewed dictation and the previous hosted instruction for that task. The app excludes unsent text, draft contents, window images and microphone audio. The request asks for maximum reasoning effort and limits output to 2,048 tokens. Retention may vary and charges may apply. **Disconnect OpenAI** stops pending hosted work and prevents further requests under that approval.

## Optional macOS features

- **Dictate.** Choose English or Mandarin and click the microphone. On-device recognition requires local language support and macOS permission. **Done** finishes the utterance. **Mute** discards an unfinished utterance. Review text before submitting. A final standalone Stop or Pause controls the current task locally.
- **Read a window.** Open the session menu and choose a single window in the system picker. Search the recognized lines locally. Recognition can start slowly, lag behind changes or misread text. Close the preview to discard it. Recognized text never becomes an instruction automatically.
- **Open in TextEdit.** Review the exact text and confirm once to request a new document. This may prompt for Automation permission. Check the document in TextEdit yourself. An unverified result can still mean a document opened. Avoid submitting a duplicate.

## Open a local disk image

The tested build targets Apple silicon and macOS 26 or later. Keep the image and its matching checksum in the same folder. In that folder, run the following command.

```sh
shasum -a 256 -c OpenDive-0.1.0-preview-arm64.dmg.sha256
```

If the result is `OK`, open the image and drag **OpenDive** to **Applications**. Eject the image and open the app from Applications. If macOS blocks the app, keep system protections enabled. Developers can build from source using the steps below.

## Build a local preview

A developer needs macOS 26 or later and a Swift 6.2 or newer toolchain with the macOS SDK. From the repository root, run the following commands with any gateway defaults unset.

```sh
cd macos
swift test -c release
bash build-app.sh
bash package-dmg.sh
```

The app is at `.build/Review/OpenDive.app`. The disk image and SHA-256 checksum are in `.build/Distribution/`. The packager checks the signature and mounts the image read-only to verify the app, Applications shortcut and license. It refuses to replace an existing output. Use a fresh output directory for another build.

The preview uses a local ad hoc signature. It has no Developer ID signature and is not notarized. [macOS may block a downloaded copy](https://support.apple.com/en-us/102445). Other platforms remain untested.
