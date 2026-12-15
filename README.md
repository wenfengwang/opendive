# Open Skydive

**An open-source alternative to [OpenAI Skydive](https://openai.com/index/meet-skydive/) for macOS.**

[opendive.ai](https://opendive.ai) · [Research](#research) · [Run the website locally](#website) · [Share a use case](https://github.com/wenfengwang/openskydive/issues)

Open Skydive is an independent project. The desktop app is being rebuilt from scratch.

## Research

These findings describe **OpenAI’s Skydive**, plus our own real-time experiments. Open Skydive is independent of OpenAI and has no desktop benchmarks yet.

| Research note | Key finding |
| --- | --- |
| [How Skydive works](docs/research/skydive.md) | GPT-6.1 Terra receives screen updates while actions run and can act before the speaker finishes. The public Terra API doesn’t offer the same continuous audio and video inputs. |
| [How audio and video reach the model](docs/research/skydive-media-path.md) | Speech enters the model as native audio tokens. The Mac app streams H.264 desktop video and Opus audio over WebRTC, the engine consumes one timestamped picture at a time, and actions come back as server-parsed command updates in picture coordinates. No public API offers this path. |
| [Where the speedup comes from](docs/research/performance.md) | The 17× and 26× gains measure reactions to a visual target. On OSWorld 2.1, time per desktop task fell from about 11 minutes to 2. |
| [Safety, user control and privacy](docs/research/safety.md) | A safety check can block a proposed action. Moving the mouse can pause control temporarily. Stop ends the task without undoing earlier actions. |
| [Working alongside Skydive](docs/research/skydive-ux.md) | Short instructions like “make it bigger” work because the user and the agent see the same screen. The user watches the result and steps in when something looks off. |
| [Real-time experiments](docs/research/realtime-experiments.md) | A client can keep listening and watching while a model request is pending and discard obsolete answers. The tested gateway rejected every attempt to steer an active response. |

## Website

The [Next.js site](websites/) runs the concept animation in your browser using sample data. It never requests microphone or screen access. The chart, design and calendar examples illustrate longer-term ideas.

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
