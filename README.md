# Open Skydive

**OpenDive is an independent, open-source alternative to [OpenAI Skydive](https://openai.com/index/meet-skydive/) for macOS.** Talk to it about the screen under your pointer. It can answer aloud, point things out, click and type.

[opendive.ai](https://opendive.ai) · [Mac quickstart](#mac-quickstart) · [Research](#research) · [Run the website locally](#website) · [Share a use case](https://github.com/wenfengwang/openskydive/issues)

## Mac quickstart

**Experimental.** OpenDive can take real actions on your Mac. Try it with sample data, close sensitive documents and stay present. Desktop safety and responsiveness still need real-world testing.

You need macOS 14 or later and Swift 6. If OpenDive is running, choose **Quit OpenDive** before rebuilding. Closing the window leaves it running in the menu bar.

Run these commands from the repository root. They run the offline tests and launch the exact bundle just built. Opening by name can select another copy.

```sh
cd macos &&
  swift test &&
  scripts/build-app.sh release &&
  open "$PWD/build/OpenDive.app"
```

This local build uses ad hoc signing. Its bundle ID is `ai.opendive.mac` and its version is 0.1.1 (3). The frosted launcher has a white play button with a teal triangle, a pin and a gear. Try the [offline preview](docs/design/prototype.html) in a browser or see the [control details](docs/design/assets/control-detail.png).

1. Open **OpenDive → Settings** and choose **Continue with ChatGPT** in the ChatGPT account section. OpenDive stores the connection privately on this Mac.
2. Review **Permissions** in Settings. Microphone, Screen Recording and Accessibility are required for sessions; Speech Recognition is optional and enables local captions and spoken confirmation checks.
3. Press **Start**. OpenDive opens a live session with your ChatGPT account. Try “What’s on my screen?” Click **Stop** on the session bar to end capture and control.

## ChatGPT account

Settings also offers **ChatGPT account → Continue with ChatGPT**. OpenDive signs in through the Codex-style ChatGPT OAuth client using a local callback at `http://127.0.0.1:1455/auth/callback` (falling back to `1457`), then stores the connection privately under `~/Library/Application Support/OpenDive/chatgpt/` with owner-only permissions.

Sign-in saves the connection, and sessions use it. See [ChatGPT account sign-in through a local callback](docs/research/chatgpt-sign-in.md) for the flow, storage format, security notes and current limits.

## Privacy and control

During a session, OpenDive streams microphone audio and video of the display under the pointer to the model over WebRTC for as long as the session runs. This can include background voices and anything visible on that display. Spoken replies are synthesized with OpenAI Realtime voice, which receives the reply text. Local logs record event times, event types and action types.

Move the mouse to interrupt an action. **Tab can approve a pending click.** Some countdowns can also click automatically after spoken approval. Checks can miss a sensitive action or mishear consent. Stop cannot undo completed actions or retract data already sent.

The [local timing report](docs/design/session-engine.md#measurement) breaks down delays from speech detection to action dispatch. See the [session engine](docs/design/session-engine.md) and [open questions](docs/design/open-questions.md) for implementation details and testing limits.

If you sign in with ChatGPT, OpenDive keeps the resulting connection on this Mac and sends only OAuth protocol requests to `auth.openai.com`. The tokens are not included in timing logs or session recordings.

## Research

- **OpenDive experiments** · [Spoken pointing and response times](docs/research/spoken-pointing.md) · [Realtime timing and corrections](docs/research/realtime-experiments.md) · [Astra and ordered screenshots](docs/research/astra-multiframe.md) · [Direct OpenAI API tests](docs/research/openai-direct-api.md)
- **ChatGPT account** · [ChatGPT account sign-in through a local callback](docs/research/chatgpt-sign-in.md)
- **OpenAI Skydive** · [How it works](docs/research/skydive.md) · [Media path](docs/research/skydive-media-path.md) · [WebRTC signaling](docs/research/how-realtime-sd-works.md) · [Performance](docs/research/performance.md) · [Safety](docs/research/safety.md) · [User experience](docs/research/skydive-ux.md)
- **Alternatives** · [Self-hosted models](docs/research/self-hosted-omni-models.md)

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
