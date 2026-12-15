# Engineering roadmap

[Progress](progress.md) · [Product specification](product-spec.md) · [Use cases](use-cases/README.md)

The engineering sequence below describes what to build and test. The product stages A–D define what people can rely on. A passing simulation alone cannot qualify a release.

| Order | Engineering work | Prerequisite | Decision before proceeding |
| --- | --- | --- | --- |
| [P1](tasks/P1-harness.md) | Real-time harness with a scripted model and in-memory draft | None | Can a user correct, pause, take over and stop even when a response is late? |
| [P2](tasks/P2-model.md) | Model quality and latency, starting with OpenAI | P1 control tests | Does the strongest selected model improve the final draft and visual decisions on synthetic cases? Record time to first useful output, delays after correction, failures and cost. |
| [P3](tasks/P3-native.md) | Concurrent observation, speech and inference | P2 interface and cancellation tests | Can a new instruction or a changed window invalidate an action before it is applied? |
| P4 | Incremental edits and physical takeover | P3 observation checks | With explicit permission, can the agent stay in the selected draft and yield immediately to the user? |
| P5 | Multiple independent tasks | P4 control checks | Can a correction reach the intended task while another finishes without taking focus? |
| P6 | Permission and privacy release review | P1–P5 checks | Can users inspect, restrict and revoke access? Does denial prevent further effects, including retries? |

## Two different trials

**Hosted prototype.** First establish a quality baseline with an OpenAI model. Start with typed instructions and synthetic drafts. Add a synthetic image only as a separate, approved case. A local gateway can forward data off the machine. The design calls for explicit approval of provider, payload and potential charges before any live trial.

**Offline Notes pilot.** Preserve the restricted Stage A trial as a separate product goal. Local model evaluation follows the hosted baseline. Run the offline trial with networking disabled. A successful hosted run cannot satisfy its requirements.

## Rules from the first change

Tests come before behavior changes. Each implementation branch has its own worktree and review. Keep test data synthetic. Model output cannot grant permissions. Cancellation, a safe default on failure and protection of user edits apply at every step. Later phases expand the checks without weakening earlier restrictions.
