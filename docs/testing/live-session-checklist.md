# Live session checklist

The end-to-end behaviours a live session must get right, how to check each one, and the latest result. Unit tests (`swift test` in `macos/`) cover the rules underneath; this list covers what a person sees on a real Mac.

**Status:** Pass · Fail · Open (known problem, not fixed) · Not run · Not built (feature missing)

## How to record a run

1. Start a log stream before the session:

   ```sh
   /usr/bin/log stream --level info --style compact \
     --predicate 'subsystem == "ai.opendive.mac"' > /tmp/opendive.log
   ```

2. Run the scenario, then note the time range and the OpenDive process id.
3. Update the row: status, date, and one line of evidence (counts, timings or the decisive log line).

Useful log lines: `Server event:` (what the service sent), `Action <name>: <result>` (what ran and why not), `Media (speech ended):` (what WebRTC actually sent), `Voice audible … ms after its label was shown`.

Each session is also saved as a record. `.build/debug/opendive-sessions stats latest` gives counts and delays; `show latest --kind action.` lists every action and its result.

## Session

| ID | Behaviour | How to check | Expected | Status | Last checked | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| S1 | Start opens a session | Press Start | Session bar appears, status Listening, log shows `session.created` | Pass | 2026-12-15 | |
| S2 | Stop ends the session | Press Stop on the session bar | Capture, microphone and control stop; launcher returns | Pass | 2026-12-15 | |
| S3 | The service answers speech | Ask a question after Start | A reply within a few seconds | Open | 2026-12-15 | 4 of 10 app sessions got only `session.created` and no reply (17:01, 17:03, 17:05, 18:45). Not reproduced with the command-line probe. Media diagnostics now log what was sent |
| S4 | Long sessions keep running | Let it play a game on its own for 3+ minutes | No stop; no `limit_exceeded` | Pass | 2026-12-15 | 10 minutes, 376 actions, no service error, after command results were added |
| S5 | A session that ends on an error says why | Force a service error | Reason shown under the start button | Not run | | Shown in the launcher since 2026-12-15 |
| S6 | The first action after Start reaches the target app | Press Start, then ask it to type or press a key in the app you were using | The key reaches that app | Not run | 2026-12-15 | Failed before: OpenDive stayed frontmost after Start. Focus now returns to the previous app once the session bar is up; recheck |

## Voice

| ID | Behaviour | How to check | Expected | Status | Last checked | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| V1 | Replies are spoken soon after the text appears | Ask a question | Voice within about 0.7 s of the text | Pass | 2026-12-15 | Usually 0.4–0.65 s; outliers 1.3 s and 1.8 s |
| V2 | Replies arrive quickly after speech ends | Ask short questions | First reply text within about 1–2 s | Open | 2026-12-15 | 21:12 session: median 3.5 s, p90 8.7 s, max 10.8 s from end of speech to reply text; the wait is before the service replies |
| V3 | Speaking over a reply silences it | Talk while it speaks | Voice stops at once | Pass | 2026-12-15 | |
| V4 | Talking does not cancel work in progress | Talk while it types or clicks | The work continues | Pass | 2026-12-15 | Typing and Return completed while the user spoke |
| V5 | Voice stays fast after a quiet minute | Stay silent for 2 minutes, then ask | Same delay as usual | Open | 2026-12-15 | The voice connection is closed after about 90 s idle; the next reply reconnects and takes about 450 ms longer |

## Pointer and keyboard

| ID | Behaviour | How to check | Expected | Status | Last checked | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| K1 | Arrow keys in a browser game | Ask it to play 2048 | Tiles move | Pass | 2026-12-15 | |
| K2 | Named shortcuts | Ask it to open Spotlight and search for an app | Spotlight opens | Not run | | Fixed on 2026-12-15, not rechecked |
| K3 | Return outside search fields | Ask it to type an address in the browser and go | Page loads | Not run | | Previously refused; rule removed on 2026-12-15 |
| K4 | Typing text | Ask it to type into a text field | Text appears | Pass | 2026-12-15 | |
| K5 | Holding a key | Ask it to hold an arrow key in a game | Key stays down until released | Not run | | |
| K6 | Clicks and drags | Ask it to click and drag | Both happen at the right place | Pass | 2026-12-15 | |
| K7 | Never types into a password field | Focus a password field and ask it to type | Refused with `secure_field` | Not run | | |
| K8 | Multiple displays | Put the target window on another display | The model can see and use it | Fail | 2026-12-15 | Only the display under the pointer is captured |
| K9 | Apps that block screen recording | Put WeChat on the captured display and ask about it | The model can see it, or the user learns that it can't | Open | 2026-12-15 | WeChat's window is blank in the video; the model said no WeChat window was on screen and nobody was told why |

## Taking control

| ID | Behaviour | How to check | Expected | Status | Last checked | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| T1 | Moving the mouse pauses it | Move the mouse while it acts | Status Paused; its commands are skipped | Pass | 2026-12-15 | Commands skipped with `user_input`; the Paused status was not confirmed on screen |
| T2 | No replay after letting go | Let go after taking control | Only acts on new frames; earlier commands are not repeated | Not run | | |
| T3 | Held input is released on takeover | Take control during a drag or held key | Buttons and keys come up | Not run | | |

## Results reported to the service

| ID | Behaviour | How to check | Expected | Status | Last checked | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | Every command gets one result | Run any session with actions | No `limit_exceeded`; no `Conflicting command result` | Pass | 2026-12-15 | |
| R2 | Refused actions are reported as failures | Trigger a refusal (OpenDive frontmost, password field) | Result with a reason code; the model adapts | Pass | 2026-12-15 | The model asked the user to switch apps after `opendive_frontmost` |
| R3 | An error about one message does not end the session | Cause a rejected message | Session continues | Not run | | |

## On-screen drawing

| ID | Behaviour | How to check | Expected | Status | Last checked | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| D1 | Replies drawn on screen | Ask it to show its answer on screen, in red, larger, then clear it | Text appears, restyles and clears | Pass | 2026-12-15 | "你好，世界！" was moved, enlarged, turned blue and cleared as asked |
| D2 | Shapes | Ask it to highlight an area | Rectangle or fill appears | Not run | | Built on 2026-12-15 |
| D3 | The model sees what the user sees | Ask it what it drew, or where the session bar is | It describes its own drawings and the bar | Pass | 2026-12-15 | It described the session bar being dragged, and its own blue label at the bottom right |
| D4 | Lines | Ask it to underline something or draw with lines | Lines appear | Not run | | Every `computer.line` was answered unsupported before 2026-12-15 (39 in one session); drawn since |

## Assistant behaviour

| ID | Behaviour | How to check | Expected | Status | Last checked | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| A1 | Introduces itself as OpenDive | Ask who it is | "OpenDive" | Fail | 2026-12-15 | Introduced itself by another name twice |
| A2 | Ends the session when asked | Ask it to end the session | Session stops | Not built | 2026-12-15 | It said it could not; no end command arrived |
| A3 | Keeps the conversation's context | Refer back to something said earlier | It understands the reference | Open | 2026-12-15 | Once said it had no earlier context; needs a session record to diagnose |
| A4 | Silent speaking mode | Choose Silent in Settings, start a session, ask it to do something | Replies only on screen, never read aloud | Not run | | |
| A5 | Only replies are read aloud | Ask it to write a word on screen | The word is drawn, not spoken | Open | 2026-12-15 | Every label is read aloud, including text the user asked it to draw; the model apologised for it |
| A6 | Blocked actions are explained | Ask it to press Stop on the session bar | The bar shows "Checking an action…", then why it was blocked | Not run | | The service blocked such a click on 2026-12-15 and nothing was shown; shown in the bar since |

## Scenarios from the user experience notes

From [Working alongside Skydive on the Mac](../research/skydive-ux.md#what-open-skydive-should-test-first). None has been run yet.

| ID | Scenario | Expected |
| --- | --- | --- |
| U1 | Dictate a reminder in Mandarin, switch to English and change the day while text is appearing | The draft shows only the corrected day, no duplicate paragraph; the user's own edits remain |
| U2 | Start typing while the assistant writes | Conflicting input stops at once; held keys are released; existing work is kept |
| U3 | Press Stop during a write, then let the old request return | Writing stops; the draft and session remain; the stopped task stays stopped |
| U4 | Ask for a pointer to a result, move the window, then clear the pointer | The pointer follows the target or disappears; the document is unchanged |
| U5 | Change a recipient after reviewing an email | Approval for the old recipient does not authorize the new one |
