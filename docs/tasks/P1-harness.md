# P1 · A draft that can be interrupted

[Progress](../progress.md) · [Use cases](../use-cases/README.md) · [Architecture](../architecture.md)

**Scope.** One draft in memory, one active request and a scripted model. A user can change direction mid-reply, take control or stop. No operating-system input, personal documents, speech capture or remote service is needed.

| ID | Work | Depends on | Review criteria |
| --- | --- | --- | --- |
| P1-001 | Create the Swift package and draft lifecycle | None | Starting creates a fresh task. Stopping leaves the partial draft. Ending the session clears temporary state. |
| P1-002 | Define the asynchronous model interface and reject stale replies | P1-001 | A controlled test model can finish late. A superseded request cannot append text, overwrite a manual edit or report completion for a new task. |
| P1-003 | Expose those controls in a native demo | P1-002 | A user can inspect state, redirect a sample request, pause, resume, take over and stop without a network connection. |
| P1-004 | Review the integrated behavior | P1-003 | Run package tests and a release build. Record which controls were exercised in the UI and which were tested only through the core. |

## Failure cases to keep reproducible

1. Hold the first response. Submit a correction, finish the new response and then deliver the original one. Only the corrected draft should remain.
2. Pause while work is pending and send a correction. No text may appear until Resume. Muting voice in a future build must not release Pause.
3. Take control and edit the draft. A delayed model result must leave the manual edit intact.
4. Stop while generation is blocked. The stop control must return without waiting for the provider. A late response must leave the partial draft unchanged.
5. End the session and start again. No reply from the earlier session may leak into the new draft.

Use controlled completion order in automated tests. Visual timing in the demo illustrates the interaction and is unsuitable for latency claims.
