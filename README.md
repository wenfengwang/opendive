# Open Skydive

[opendive.ai](https://opendive.ai) · [Research](#research) · [Run the website locally](#website) · [Share a use case](https://github.com/wenfengwang/openskydive/issues)

Open Skydive is an independent project to build an **open-source, local-first desktop agent for macOS**. The goal is to let you guide a task by voice or text in real time, change direction as you watch, and take over at the keyboard.

**Open Skydive is in the research and design phase.** You can watch the simulated concept and read three research notes. There’s no desktop app to install yet.

## Proposed first pilot

Imagine asking for a two-paragraph introduction in Apple Notes. Halfway through the first line, you say, “Actually, make it one sentence in Chinese.” Could the agent drop the old instruction, revise the same draft and leave your own edits intact?

We want to start with one new, unshared note on one Mac. The pilot would keep speech, screen content and model processing on the device. Taking over the keyboard would pause the agent until you explicitly resume. Stop would end the task and leave the draft in place.

We plan to try this on an M1 Pro Mac with 32 GB of memory. We haven’t tested local model quality, latency or safety on that hardware. Three questions will guide the first trials.

- **Timing.** How soon does the first useful edit appear, and how quickly does a spoken correction change what gets typed?
- **Accuracy.** If you switch notes or edit the draft yourself, can the agent discard pending changes based on the old screen?
- **Control.** Can you stop the task even when the model is slow to respond, with no further keystrokes from the agent?

## Research

These findings describe **OpenAI’s Skydive**. Open Skydive is independent of OpenAI and has no desktop benchmarks yet.

| Research note | Key finding |
| --- | --- |
| [How Skydive works](docs/research/skydive.md) | GPT-6.1 Terra receives screen updates while actions run and can act before the speaker finishes. The public Terra API doesn’t offer the same continuous audio and video inputs. |
| [Where the speedup comes from](docs/research/performance.md) | The 17× and 26× gains measure reactions to a visual target. On OSWorld 2.1, time per desktop task fell from about 11 minutes to 2. |
| [Safety, user control and privacy](docs/research/safety.md) | A safety check can block a proposed action. Moving the mouse can pause control temporarily. Stop ends the task without undoing earlier actions. |

## Website

The Next.js site runs the concept animation in your browser using sample data. It never requests microphone or screen access. The chart, design and calendar examples illustrate longer-term ideas beyond the proposed pilot.

Run `pnpm install --frozen-lockfile` and `pnpm dev` for local development. Run `pnpm build` before `pnpm test` because the tests check the production export in `out/`. The build fetches Geist through `next/font` and serves it locally.

To publish an update, upload the contents of `out/` to the production deployment of the `opendive-ai` project on Cloudflare Pages. Keep `index.html` and `_headers` at the archive root. Pushing to GitHub does not trigger a deployment.

## License

The [MIT License](LICENSE) covers all original Open Skydive work, including code, tests, documentation, and research notes.

Third-party dependencies, the Geist font, the GitHub mark, and works quoted or linked in the research retain their own terms. The website export includes [license notices](public/licenses.txt).

`public/freefall.webp` is excluded from the MIT license. The repository does not document its source or reuse rights.
