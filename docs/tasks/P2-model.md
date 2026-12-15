# P2 · Check one draft through a streaming model

[Progress](../progress.md) · [Model decision](../decisions/ADR-001.md) · [Permission checks](../use-cases/UC-010.md)

Will the same draft follow a new instruction when text arrives in chunks? A local replay checks the code path. A separately approved run can measure a provider on the same two instructions.

| ID | Work | Review criteria |
| --- | --- | --- |
| P2-001 | Connect a Responses stream to the draft controller | Emit ordered text. Reject incomplete responses. Cancellation and revocation prevent stale writes. Only approved inputs can leave the process. |
| P2-002 | Reproduce the two-step trial | Run offline by default. Check draft structure, report timings and separate trial failures from unavailable usage data. |
| P2-003 | Verify the integrated package | Run the release tests and replay. Check the disclosure and confirm denial prevents transmission. Record hosted results only if authorized. |
| P2-004 | Evaluate hosted quality | Review meaning, correctness, timing and usage across approved examples. Authorize any synthetic visual case separately. |

## Run offline

From the repository root, run these commands on a Mac with the [demo prerequisites](../../README.md#build-the-native-app).

```sh
cd macos
swift test
swift run OpenDiveTrial
```

The default run replays local server-sent events through the same decoder used for a hosted reply. It exercises parsing, draft replacement and the checks below. Its timing measures local work only.

## What the trial sends if approved

1. `Write two short paragraphs introducing Open Skydive, an independent macOS desktop agent project. Return only the draft.`
2. `用一句简短的中文介绍 Open Skydive，说明它的目标是用语音控制 Mac。只输出这一句。`

The second instruction follows the first completed response. It supplies its own context. Neither request includes the previous draft. The two prompts check whether a new answer can replace the current text. The [interruption case](../use-cases/UC-003.md) tests a different timing condition by delivering an old result after a correction.

## Before a hosted run

Review the gateway address, selected OpenAI route and both instructions. The gateway runs on the same Mac and can forward the request to OpenAI. The trial requests GPT-6.3 Astra with maximum reasoning effort, streamed output and storage disabled. Gateway and provider retention may differ. Check their policies before consenting.

Approval is limited to one attempt per instruction and at most 2,048 output tokens per request. The token limit includes reasoning. Input also counts toward usage. The cap limits output tokens, while the cost depends on the provider and plan. A cancellation cannot recall data already sent or undo charges. Do not retry a failed attempt under the original approval.

### Optional live command

From `macos/`, set `OPENDIVE_ENDPOINT` to the full numeric loopback URL including a port and the path `/v1/responses`. Set `OPENDIVE_MODEL` to `gpt-6.3-astra` or the gateway's route for that exact model. The endpoint must accept local requests without credentials. Keep any provider credentials in the gateway.

```sh
swift run OpenDiveTrial --live "$OPENDIVE_ENDPOINT" "$OPENDIVE_MODEL"
```

Check the displayed destination and inputs. Typing `SEND TWO` starts this run. Anything else cancels it. A failed stream or failed first check ends the run before the correction.

## Interpreting the results

- A two-paragraph introduction and a single Chinese sentence are structural checks. A person still needs to judge fluency and whether the text describes the project accurately.
- First non-whitespace output and completion time measure separate points in each response. Neither measures speech recognition, visible editing latency or how long it takes to interrupt a running desktop action.
- Record token usage only when supplied. Keep unknown usage and cost marked as unknown. Report failed attempts alongside successful ones.
- A hosted text trial does not qualify the offline Notes pilot. Screen input, microphone access, control of other apps and visual quality require separate evaluation.
