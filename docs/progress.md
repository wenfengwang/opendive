# Project progress

[Roadmap](roadmap.md) · [P1 tasks](tasks/P1-harness.md) · [P2 tasks](tasks/P2-model.md) · [P3 tasks](tasks/P3-native.md) · [Use cases](use-cases/README.md) · [Technical decisions](decisions/ADR-001.md)

## Current milestone

**OpenDive for Mac · Developer preview.** See the [preview guide](preview.md) for the build, first task and limitations. A new panel brings typed instructions, on-device dictation and separate drafts into one window. The [native checks](tasks/P3-native.md) describe how to exercise the controls.

**P2 · Offline checks passed. Hosted quality remains open.** The first two cases are a short introduction and a change to one sentence in Chinese. The [trial guide](tasks/P2-model.md) lists the exact prompts.

**P1 complete · Scripted macOS demo.** You can redirect a draft while it is being written, pause and resume, take over or stop. The draft lives in memory. [Run the demo](../README.md#run-the-draft-demo) from the Swift package.

| Work | Status | Result |
| --- | --- | --- |
| [P1-001 and P1-002](tasks/P1-harness.md) · Session and model interface | [Merged in #2](https://github.com/wenfengwang/openskydive/pull/2) | The controller rejects late replies after a correction, takeover, stop or session end. |
| [P1-003](tasks/P1-harness.md) · Native demo | [Merged in #3](https://github.com/wenfengwang/openskydive/pull/3) | The SwiftUI demo uses a scripted writer. A manual edit blocks automatic writing for the entire draft. |
| P1-004 · Integration | Passed | The [integrated package](https://github.com/wenfengwang/openskydive/tree/d0a7e5a5407988630fbdddc27bf476a2256c6611/macos) built in release mode. All 9 core tests and 6 demo tests passed. |
| P2-001 · Responses adapter | [Merged in #5](https://github.com/wenfengwang/openskydive/pull/5) | Tests cover cancellation during a stalled response, single-use approval, malformed events and incomplete streams. |
| P2-002 · Trial runner | [Merged in #6](https://github.com/wenfengwang/openskydive/pull/6) | Both the two-paragraph draft and one-sentence correction passed on local sample data. |
| P2-003 · Integration | Passed offline | All 34 release tests passed at [6bedb67](https://github.com/wenfengwang/openskydive/commit/6bedb6717234f5c2c0a3a0f2e60930d31f2e3e05). See the local transport checks below. |
| P2-004 · Hosted model quality | Open | Assess meaning, timing and cost separately from the offline checks. |
| P3-001 · Speech | [Merged in #7](https://github.com/wenfengwang/openskydive/pull/7) | Eight tests with simulated recognition covered permission failures, interruption and late callbacks. |
| P3-002 · Task controller | [Merged in #8](https://github.com/wenfengwang/openskydive/pull/8) | Eleven tests covered independent drafts, manual edits, context, input limits and cancellation. |
| P3-003 · Native panel | [Merged in #9](https://github.com/wenfengwang/openskydive/pull/9) | Checked both sample drafts, formatting, manual takeover, keyboard stop, compact view and session reset in the app. |
| P3-004 · Window observation | [Merged in #10](https://github.com/wenfengwang/openskydive/pull/10) | Synthetic tests covered one-window scope, bounded frames and release. Recognition on a generated image was slow on first use and misread an English letter. |
| P4-001 · Reviewed TextEdit handoff | [Merged in #12](https://github.com/wenfengwang/openskydive/pull/12) | A local review binds the proposed text to one draft. Six tests checked the handoff with a simulated destination. |
| P4-002 · Window and delivery controls | [Merged in #13](https://github.com/wenfengwang/openskydive/pull/13) | Nine tests with simulated services checked local search, approval of the exact draft and cancellation on a task change. |
| P5-001 · Draft identity | [Merged in #15](https://github.com/wenfengwang/openskydive/pull/15) | Two regressions now pass. The first accepted instruction names the task. A number distinguishes duplicate titles and the title survives corrections. |
| P6-001 · Preview packaging | [Merged in #11](https://github.com/wenfengwang/openskydive/pull/11) | Checked the locally signed bundle, read-only disk image, license and checksum. Public signing and notarization remain open. |
| P6-002 · Package contents | [Merged in #14](https://github.com/wenfengwang/openskydive/pull/14) | The packager rejects unexpected app files, local gateway defaults and local build paths. |

## Verified local build

The Apple silicon build of **OpenDive 0.1.0** at [63c674f](https://github.com/wenfengwang/openskydive/commit/63c674fa094a5efe7ad6df40def46cb519951ed1) passed all 83 release tests, the offline introduction and correction trial, and the packaging checks. The read-only disk image contained the same app as the build, an Applications shortcut and the license. The ad hoc signature and SHA-256 checksum verified. This was a local build. Installation on a second Mac and public distribution are still open.

## What the checks covered

- **In the native app.** The English packing list converted to bullets. After manual takeover, Finish edit and ⌘. preserved the edited text. A second Mandarin task shortened to the first line. Compact view showed the result and ending the session returned to an empty offline draft.
- **In the scripted demo.** Changing the request mid-sentence produced one Chinese sentence. A correction made while paused waited for Resume. Handing back an unchanged draft resumed writing. Taking over, typing and pressing Stop kept the manual edit. Reset required confirmation and cleared the draft.
- **In automated tests.** A controlled model delivered obsolete replies after a new request or cancellation. Tests also exercised a stalled writer, a change of target, Stop before the editor appeared and Reset with work pending. See [the correction case](use-cases/UC-003.md).
- **Against a local test server.** Declining the live preview produced zero requests. Two successful responses required exactly two requests. A redirect and a truncated stream each stopped after one request. The server checked both request bodies for unexpected fields and prior draft text. No provider received the data.
- **Still untested.** Hosted and local model quality, real response times, live dictation, actual window selection, physical takeover, live TextEdit delivery and editing in Apple Notes. The [offline Stage A trial](product-spec.md) remains open.

Update this page after each reviewed change lands. Link the PR and record which cases passed, which failed and which still need a live trial.
