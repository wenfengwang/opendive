# Session engine

**Status:** implementation spec, December 2026. Read [User journey](user-journey.md) and [North star](north-star.md) first. Evidence for the contract: [Skydive's media path](../research/skydive-media-path.md) and [teardown](../research/skydive-teardown.md).

When the user presses Start session, OpenDive behaves like a person sitting next to them: it keeps listening and watching, answers out loud, and acts on the Mac. The user can talk over it, take the mouse, or change their mind at any moment.

## Model access

OpenDive talks to models only through the local **Magpie gateway** and uses only **OpenAI models**.

| Setting | Default |
| --- | --- |
| Gateway | `http://127.0.0.1:3425/v1` |
| Endpoint | `/v1/responses` (HTTP streaming, or the Responses WebSocket at the same path) |
| Model | `codex/gpt-6.3-astra`, the only OpenAI model on the gateway that accepts **audio input** as well as images, tools and streaming |
| Gateway key | Optional. If the gateway asks for one, the user enters it in Settings; it is stored in the login Keychain and never written to disk or logs. |

What the gateway does **not** offer for OpenAI models, as checked on December 15, 2026 and in the [real-time experiments](../research/realtime-experiments.md): no Realtime API, no server-side voice activity detection, no audio output, and no way to steer a response that is already generating (`response.steer` is rejected). Each of these is handled on the Mac instead.

## The conversation loop

```
mic ─► local VAD + on-device speech recognition ─► (speech start)  ─► barge-in: silence voice, cancel reply
  │                                              └► (speech end)   ─► send turn
  └──────── audio of the utterance (PCM → WAV) ──────────────────────────┐
screen ─► changed frames ─────────────────────────────────────────────────┤
                                                                         ▼
                                     Responses API, codex/gpt-6.3-astra, previous_response_id chain
                                                                         │ streamed lines
                         ┌──────────── speech lines ────────────────────┤
                         ▼                                              └─ command lines ─► hands / marks
           sentence-by-sentence speech on the Mac                                      │
                                                                         results + fresh frame ─► next request
```

1. **Listening.** The microphone runs with voice processing (echo cancellation) on, so OpenDive never hears its own voice. A local voice activity detector and Apple's on-device speech recognizer run continuously. They decide when the user starts speaking and when an utterance has ended (about 500 ms of silence).
2. **Staging while the user speaks.** As soon as speech starts, OpenDive begins uploading: audio fragments and the newest screen frame are added to the conversation without asking for a reply (`generate: false`, chained with `previous_response_id`). When the utterance ends, only a small final request is needed, which shortens the time to the first word.
3. **The turn.** The final request carries the last audio fragment and a fresh frame and asks for a reply, with reasoning effort low and the priority service tier. The model hears the user's own voice (native audio input), not a transcript. The local transcript is kept only for logging and for deciding whether speech was addressed to OpenDive.
4. **Speaking back.** The reply streams as text. Each complete sentence is spoken immediately by the Mac's on-device speech synthesizer, so OpenDive starts talking before the whole reply has arrived.
5. **Acting.** Command lines in the reply run on the Mac (mouse, keyboard, apps, URLs, marks) as soon as each line is complete. Their results, plus a fresh frame, go into the next step so the model sees what happened and continues.
6. **Barge-in.** When the user starts speaking while OpenDive is talking or acting, speech stops at once, the in-flight request is cancelled and its late output is discarded. The new utterance becomes the next turn.
7. **Seeing between turns.** While idle, a changed frame is staged at most once a second so the model always has a recent picture of the screen when the user speaks.

## Step protocol (Skydive's contract)

OpenDive copies the input/output contract that [Skydive uses](../research/skydive-media-path.md), adapted to a request-per-step model.

**Each step's input** is one request in the `previous_response_id` chain containing:

- The newest screen frame (JPEG), preceded by a short text header:
  `Time`, `Monotonic time` and `Frame time` (seconds since session start, on the client's monotonic clock), `Round-trip` (last measured), `Held modifiers`, `Confirmed commands` (the commands from the previous step that ran, with their results), `Interrupted` (present when the user took over or spoke during the previous step), and `User` (local transcript of what was said, for context only).
- The user's audio for the utterance that ended this step, as native audio input, when there is one.

Inputs that arrive while a step is generating (new speech, takeover, command results) are queued and go into the next step with the next frame, never sent on their own.

**Each step's output** is streamed text, one item per line:

- A **command line** starts with a command verb followed by its arguments. Coordinates are on a 0–1000 grid over that step's frame:
  `click X Y` · `double X Y` · `right X Y` · `move X Y` · `drag X1 Y1 X2 Y2` · `scroll X Y DX DY` · `type "text"` · `press cmd+l` · `open "App name"` · `url "https://…"` · `point X Y "label"` · `circle X Y W H "label"` · `clear` · `confirm MS X Y` · `confirm cancel` · `wait MS` · `wait until T` (an absolute monotonic time from the header; time already spent on the round trip is deducted)
- **Any other line is speech** and is spoken as soon as the line (or sentence) is complete.

The client parses the stream as tokens arrive. As soon as a pointer command's coordinates are readable, OpenDive's pointer starts moving toward the target; the click or key press itself waits until the line is complete. Typed text is entered as it streams. So OpenDive starts talking and acting before the reply has finished. A line that looks like a command but has invalid arguments is treated as speech only if it reads as a sentence; otherwise it is dropped and reported back as a failed command.

**When steps happen:** when the user finishes an utterance; after a step's commands have run (so the model sees the result and continues), until a step produces no commands; never while idle. Frames staged while idle keep the model's picture of the screen recent.

**Confirming outward clicks (Skydive's countdown):** `confirm MS X Y` shows the pending click at its target: a marker on the spot plus a small pill with a countdown, in the app's visual language. When the countdown ends, the click happens. Tab clicks now. Esc, touching the mouse or keyboard, or the model's `confirm cancel` cancels it. The outcome (clicked, clicked early, cancelled by the user, cancelled by OpenDive) is reported in the next step's `Confirmed commands`. A plain `click` whose target is a send, delete, buy or post control is a protocol violation the persona must avoid.

**Freshness:** every step has a frame ID and capture time, and every command inherits them. Before a command runs, the client checks it is still valid: no display change, no user input and no large change at the target since that frame was captured. Otherwise the command is skipped and reported as stale in the next step.

**Warm-up:** when the main window appears, OpenDive opens the gateway connection, starts screen capture and stages one frame, so pressing the play button does not wait for any of it.

## Outputs

- **Voice.** On-device speech synthesis, streamed sentence by sentence and cut instantly on barge-in. The gateway has no OpenAI voice model, so this is the only option today; the model never knows or cares how its words are voiced.
- **Hands.** Tools for the mouse and keyboard, opening apps and URLs, and waiting. Coordinates are on a 0–1000 grid over the latest frame and are mapped to screen points by the client.
- **Marks.** Tools to point at or circle something on screen with a short label, drawn in a click-through overlay that fades on its own. Marks never change the user's documents.

## Being a person, not a tool

The model's instructions describe a person sitting next to the user:

- Speaks briefly and naturally, in the user's language. Never reads out coordinates or describes its tool calls. Replies are written to be spoken.
- Acts as soon as a request is clear. Talks while doing things when that helps.
- Clicks that send, delete, buy or post are never plain clicks: they always go through `confirm`, so the user sees the pending click and can stop it.
- When the user takes the mouse or keyboard, stops acting and waits. Picks up when asked.
- Happy to chat about anything, not only computer tasks.

## User control

- **Takeover is a boundary.** A global monitor watches physical mouse and keyboard input; OpenDive's own synthetic events are tagged and ignored. On physical input OpenDive at once stops the action in progress, releases every key and mouse button it holds, skips the rest of the current reply and marks the next header `Interrupted`. It may act again only after a fresh frame captured after the user's input, and only once the user has been quiet for a moment (separate quiet periods for pointer, keyboard and clicks). Pressing Esc twice also stops the current reply.
- **Stop.** Ends the session: cancels requests, stops capture, clears marks and speech.

## Measurement

The engine records timing events (speech start and end, request sent, first text, first spoken word, first action, barge-in, takeover, actions) to `~/Library/Application Support/OpenDive/sessions/<session>.jsonl`, so the [north star guardrails](north-star.md#guardrails) can be computed from real sessions. The reply-onset guardrail (≤ 1 s) is the one most at risk with a request/response model; staging during speech and speaking the first sentence early exist to protect it.

## Code layout

- `OpenDiveCore` (Foundation only, unit tested): gateway client and Responses protocol, step protocol (frame header, streaming command parser), turn and staging logic, voice activity detection, grid ↔ screen mapping, frame change gate, sentence splitter for speech, the engine behind protocols, timing log.
- `OpenDive` (AppKit, SwiftUI, AVFoundation, Speech, ScreenCaptureKit, CoreGraphics): microphone, speech recognizer, speech synthesizer, screen capture, mouse and keyboard, takeover monitor, mark overlay, permissions, Settings, wiring to the panel.
