# Open Skydive

**An open-source alternative to [OpenAI Skydive](https://openai.com/index/meet-skydive/) for macOS.**

[opendive.ai](https://opendive.ai) · [Progress](docs/progress.md) · [Product specification](docs/product-spec.md) · [Architecture](docs/architecture.md) · [Research](#research) · [Run the website locally](#website) · [Share a use case](https://github.com/wenfengwang/openskydive/issues)

Open Skydive is an independent project building a local-first desktop agent. Our goal is to let you guide a task by voice or text, change direction as you watch, and take over at the keyboard.

**OpenDive for Mac is an early developer preview.** Write in a floating panel, switch between independent drafts and interrupt a response. Try local text tools immediately. On-device writing, dictation and a separately approved OpenAI gateway are optional. See the [preview guide](docs/preview.md) for setup, data boundaries and current limitations.

## Build the native app

Use macOS 26 or later with Swift 6.2 or newer and the macOS SDK. From the repository root, run these commands.

```sh
cd macos
swift test -c release
bash build-app.sh
open .build/Review/OpenDive.app
```

Choose **Packing list**, press Return and try **Bullets**. Press **⌘N** for another task or **⌘S** to save a copy. The [packaging instructions](docs/preview.md#build-a-local-preview) produce a local disk image. The preview uses an ad hoc signature and has no Apple notarization.

## Run the draft demo

From `macos/`, run `swift run OpenDiveDemo` for a separate offline exercise with scripted replies. It uses no model service or device permissions.

Start the sample introduction. While text appears, switch to a single sentence in Chinese. Try Pause and Resume, then take over the draft or press Stop. [The use cases](docs/use-cases/README.md) describe what should happen if a late reply arrives.

## Replay the model trial offline

From `macos/`, run `swift run OpenDiveTrial`. It replays two example responses through the streaming decoder and checks whether a Chinese sentence replaces an English draft. See the [trial guide](docs/tasks/P2-model.md) for the exact inputs, the optional hosted run and what the timings mean.

## What we want to build

Keep working in the foreground while you direct other tasks in English or Mandarin. For example, you could ask for two independent document checks, narrow one to the installation steps and come back to your unsent review comment without losing your place.

- The [product specification](docs/product-spec.md) starts with one offline writing task. Later stages cover browsing and cross-app work, on-screen annotations, parallel tasks, and sending or publishing under explicit authorization.
- The [proposed architecture](docs/architecture.md) separates the model from the software that listens, observes and acts. The command-line trial can use an explicitly approved OpenAI request with synthetic text. The [engineering roadmap](docs/roadmap.md) keeps the offline pilot separate.

## Proposed first pilot

Imagine asking for a two-paragraph introduction in Apple Notes. Halfway through the first line, you say, “Actually, make it one sentence in Chinese.” Could the agent drop the old instruction, revise the same draft and leave your own edits intact?

The offline pilot would use one unlocked Mac, one display and one new, local, unshared note per session. Speech, screen content and model processing would stay on the device.

- **Take over.** If you start typing, the agent should stop conflicting input immediately and release any keys it holds. Once the conflict clears, it could continue after checking the task, draft and ownership of the text. It should ask if there’s risk or ownership is unclear.
- **Pause.** The task should wait for you to choose Resume.
- **Stop.** The task should end permanently, leaving the draft in place.

We plan to try this on an M1 Pro Mac with 32 GB of memory. We haven’t tested local model quality, latency or safety on that hardware. Three questions will guide the first trials.

- **Timing.** How soon does the first useful edit appear, and how quickly does a spoken correction change what gets typed?
- **Accuracy.** If you switch notes or edit the draft yourself, can the agent discard pending changes based on the old screen?
- **Control.** If the model stalls, can you stop the task immediately and prevent all new task input while still releasing held keys and buttons?

## Research

These findings describe **OpenAI’s Skydive**. Open Skydive is independent of OpenAI and has no desktop benchmarks yet.

| Research note | Key finding |
| --- | --- |
| [How Skydive works](docs/research/skydive.md) | GPT-6.1 Terra receives screen updates while actions run and can act before the speaker finishes. The public Terra API doesn’t offer the same continuous audio and video inputs. |
| [Where the speedup comes from](docs/research/performance.md) | The 17× and 26× gains measure reactions to a visual target. On OSWorld 2.1, time per desktop task fell from about 11 minutes to 2. |
| [Safety, user control and privacy](docs/research/safety.md) | A safety check can block a proposed action. Moving the mouse can pause control temporarily. Stop ends the task without undoing earlier actions. |

## Website

The [Next.js site](websites/) runs the concept animation in your browser using sample data. It never requests microphone or screen access. The chart, design and calendar examples illustrate longer-term ideas beyond the proposed pilot.

To start the development server, run these commands from the repository root.

```sh
cd websites
pnpm install --frozen-lockfile
pnpm dev
```

For a production check, run `pnpm build` followed by `pnpm test` in `websites/`. The tests read the static export. The build fetches Geist through `next/font` and serves it locally.

To publish an update, upload the contents of `websites/out/` to the production deployment of the `opendive-ai` project on Cloudflare Pages. Keep `index.html` and `_headers` at the archive root. Pushing to GitHub does not trigger a deployment.

## License

The [MIT License](LICENSE) covers all original Open Skydive work, including code, tests, documentation, and research notes.

Third-party dependencies, the Geist font, the GitHub mark, and works quoted or linked in the research retain their own terms. The website export includes [license notices](websites/public/licenses.txt).

`websites/public/freefall.webp` is excluded from the MIT license. The repository does not document its source or reuse rights.
