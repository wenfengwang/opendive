# openskydive

Open Skydive is under development.

## Website

[opendive.ai](https://opendive.ai) is a Next.js App Router site. Its concept player uses simulated examples and never requests access to the microphone or screen.

Run `pnpm install --frozen-lockfile` and `pnpm dev` for local development. Run `pnpm build` before `pnpm test` because the tests check the production export in `out/`. The build fetches Geist through `next/font` and serves it locally.

To publish an update, upload the contents of `out/` to the production deployment of the `opendive-ai` project on Cloudflare Pages. Keep `index.html` and `_headers` at the archive root. Pushing to GitHub does not trigger a deployment.

## Research

This independent study examines the public evidence behind OpenAI's Skydive launch on December 14, 2026. The project is in the research phase.

| Research note | Key finding |
| --- | --- |
| [How Skydive works](docs/research/skydive.md) | GPT-6.1 Terra receives desktop updates during actions and can act while the user is speaking. The public Terra API exposes a different set of inputs. |
| [Where the speedup comes from](docs/research/performance.md) | OpenAI's 17× and 26× figures measure reaction to a visual target. Its desktop workflows took about 2 minutes each, down from 11. |
| [Safety, user control and privacy](docs/research/safety.md) | Fast probes escalate flagged actions to a second reasoning system. Taking over the pointer, stopping a task and closing the app have different effects. |

The notes distinguish published results, attributed reports, technical inferences and open questions. Start with [OpenAI's announcement](https://openai.com/index/meet-skydive/) and the [Skydive system card appendix](https://deploymentsafety.openai.com/gpt-6-1-terra/gpt-6-1-terra.pdf#page=39).
