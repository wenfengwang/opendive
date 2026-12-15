# Project progress

[Roadmap](roadmap.md) · [P1 tasks](tasks/P1-harness.md) · [Use cases](use-cases/README.md) · [Technical decisions](decisions/ADR-001.md)

## Current milestone

**P1 complete · Scripted macOS demo.** You can redirect a draft while it is being written, pause and resume, take over or stop. The draft lives in memory. [Run the demo](../README.md#run-the-draft-demo) from the Swift package.

| Work | Status | Result |
| --- | --- | --- |
| [P1-001 and P1-002](tasks/P1-harness.md) · Session and model interface | [Merged in #2](https://github.com/wenfengwang/openskydive/pull/2) | The controller rejects late replies after a correction, takeover, stop or session end. |
| [P1-003](tasks/P1-harness.md) · Native demo | [Merged in #3](https://github.com/wenfengwang/openskydive/pull/3) | The SwiftUI demo uses a scripted writer. A manual edit blocks automatic writing for the entire draft. |
| P1-004 · Integration | Passed | The [integrated package](https://github.com/wenfengwang/openskydive/tree/d0a7e5a5407988630fbdddc27bf476a2256c6611/macos) built in release mode. All 9 core tests and 6 demo tests passed. |
| P2 · Hosted model experiment | Planned | Evaluate OpenAI on synthetic inputs after approval. Measure quality, time to first useful output, behavior after cancellation and cost. |

## What the checks covered

- **In the window.** Changing the request mid-sentence produced one Chinese sentence. A correction made while paused waited for Resume. Handing back an unchanged draft resumed writing. Taking over, typing and pressing Stop kept the manual edit. Reset required confirmation and cleared the draft.
- **In automated tests.** A controlled model delivered obsolete replies after a new request or cancellation. Tests also exercised a stalled writer, a change of target, Stop before the editor appeared and Reset with work pending. See [the correction case](use-cases/UC-003.md).
- **Still untested.** Hosted and local model quality, real response times, microphone input, physical takeover and editing in Apple Notes. The [offline Stage A trial](product-spec.md) remains open.

Update this page after each reviewed change lands. Link the PR and record which cases passed, which failed and which still need a live trial.
