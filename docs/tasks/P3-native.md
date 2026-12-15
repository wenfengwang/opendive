# P3 · Guide a draft in the native app

[Progress](../progress.md) · [Use cases](../use-cases/README.md) · [Product goals](../product-spec.md)

## Work and acceptance

| Work | User-visible result | How to check |
| --- | --- | --- |
| P3-001 · On-device speech | Dictate in English or Mandarin after opting in. Text goes to the composer. Standalone Pause and Stop control the current task. | Test denial, interruption, late partials and a change of task during dictation. Check real recognition separately with permission. |
| P3-002 · Independent drafts | Switch between drafts without redirecting a pending result. Stop leaves the current text in place. | Finish two responses in reverse order, pause during a correction and deliver another chunk after Stop. |
| P3-003 · Native panel | Type or dictate, change an instruction, take over and end a session without losing control of other drafts. | Try the path below in the built app. Verify that switching modes does not submit a prompt and ending clears the session. |
| P3-004 · Selected window | The user can explicitly choose and release a window. | Check changes of scope, closed windows and obsolete observations separately. Never infer screen access from microphone permission. |

## Try it without a provider

1. Start with local text tools. Enter the three lines below as one request.

   ```text
   Write: Pear
   Apple
   Pear
   ```

2. Submit `Deduplicate`, then `Sort`. The result should contain Apple followed by Pear, once each.
3. Start another task and submit `写：先写第一句。再写第二句。` followed by `改成一句`. Check for `先写第一句。` and verify that the first draft still contains the two fruit names. The title of each task should remain unchanged after the follow-up instructions.
4. During a longer response, pause, change the request and resume. Take over, edit the result and stop. The edit should survive any delayed response.
5. End the session. Verify an empty draft, no listening and no hosted connection.

## Review before sending to TextEdit

Use a completed synthetic draft. Open **Open in TextEdit** and check the full proposed text. Cancel the review and verify that no document was requested. Test any task or content change with a simulated destination. It must invalidate the previous review. When testing with permission, confirm once, then verify the new document in TextEdit before considering another attempt.

## What requires a separate check

A local text transformation exercises the controls. It cannot establish language model quality. Dictation depends on local language support and authorization. The hosted route needs an explicitly configured gateway. The [streaming trial](P2-model.md) uses fixed test inputs and has its own consent scope. Real desktop input, an approved Notes destination and physical takeover remain subject to the [pilot criteria](../product-spec.md).
