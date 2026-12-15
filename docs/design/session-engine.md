# Session engine

**Implementation as of December 15, 2026.** Press Start to talk to OpenDive while it sees the display under the pointer. It can answer out loud, point things out and use the Mac. The [user journey](user-journey.md) describes the intended experience. The [north star](north-star.md) defines the outcomes we still need to measure.

## Starting and stopping

Opening the main window starts no microphone or screen capture. **Start** checks the gateway and the selected model first. The app requires Microphone, Screen Recording and Accessibility access. Settings shows permission status and links to System Settings. Speech Recognition is optional. Without an available on-device recognizer the model still gets audio, but the app cannot verify a spoken confirmation.

Once those checks pass, the session bar appears and the app starts input monitoring, screen sampling and voice I/O. **Stop** cancels the turn, silences speech, removes marks and any countdown, stops monitoring and capture, closes the gateway session and finishes audio teardown. A new session waits for the previous one to shut down.

## Model access

| Setting | Current behavior |
| --- | --- |
| Gateway | Settings accepts HTTP or HTTPS on a loopback address. The default is Magpie at `http://127.0.0.1:3425/v1`. |
| Model | The default is `codex/gpt-6.3-astra`. The picker filters `GET /v1/models` to `codex/` models offering text, image and audio input. |
| Key | Optional. The app keeps the key in Keychain under the gateway address. User defaults hold the address and model. |
| Transport | `POST /v1/responses` with streamed HTTP server-sent events, low reasoning effort and a requested priority tier. A request for priority does not guarantee that tier. |

The gateway can forward audio, images and text to a hosted model. Requests include `store: true` and use `previous_response_id` to connect completed steps. The app repeats its [instructions](../../macos/Sources/OpenDiveCore/Session/Persona.swift) on each request. If the gateway has forgotten an ID, the client retries that step once on a fresh chain. The [direct Realtime experiments](../research/openai-direct-api.md) are a separate research path.

## The conversation loop

```text
Microphone → local speech detection → speech starts → interrupt speech and action
                       │
                utterance ends
                       ↓
       WAV + transcript when available       fresh screen capture
                       └─────────────┬───────────────┘
                                     ↓
                      one Responses request per step ←─────┐
                                     ↓                     │
                              streamed text                │
                         ┌───────────┴───────────┐         │
                     sentences             command lines   │
                         ↓                       ↓         │
                local speech + captions     local checks   │
                                                 ↓         │
                                          actions or marks │
                                                 ↓         │
                                      results + fresh frame┘
```

1. **Listen locally.** The detector processes 20 ms frames. It needs about 120 ms of voice to start and 500 ms of silence to finish. The recorder retains 300 ms of lead-in and about 150 ms of trailing audio, with a 120-second recording limit. Voice processing and a playback reference reduce echo. A device interruption discards the unfinished utterance.
2. **Submit the turn.** After speech ends the app captures a new JPEG and sends the full utterance as 16 kHz mono PCM16 in a WAV file. The latest local transcript, possibly partial, goes in the text header. The listener can produce audio fragments, but this loop sends none ahead of the turn.
3. **Speak and act.** The Mac synthesizes complete sentences as they arrive. The parser dispatches ordinary commands in order once their lines are complete and the local checks pass. The model can answer conversationally without issuing commands.
4. **Observe the result.** After commands, the engine sends their outcomes and a fresh frame. Follow-up steps omit the prior utterance and transcript. A reply with no commands ends the turn. The engine allows up to **12 steps per turn** and **8 commands per step**.
5. **Wait for speech.** During a session, ScreenCaptureKit samples the display under the pointer about twice a second, excluding OpenDive’s windows. These local samples help cancel a pending click if its target changes. There are **no idle uploads**, pre-Start frames or speculative audio requests. The [gateway measurements](../../macos/Sources/OpenDiveCore/Gateway/GatewayClient.swift) found that staging over HTTP incurred a full upstream request.

## Step protocol

The step format draws on the [Skydive media research](../research/skydive-media-path.md) and [Mac app teardown](../research/skydive-teardown.md). OpenDive implements it with a text stream over HTTP.

Each request begins with the local date and time, elapsed session time, capture time relative to session start, and `Round-trip` (the preceding request’s time to first text). `Held modifiers`, `Confirmed commands` with their results, an optional `Interrupted` reason, and `User` with the available transcript complete the header. The JPEG follows at up to 1,280 pixels on its long edge, with image detail set to `auto`.

The model writes one command per line. Coordinates use a 0–1000 grid with the origin at the top left of the captured display. Other lines are speech.

| Purpose | Commands |
| --- | --- |
| Pointer | `click X Y`, `double X Y`, `right X Y`, `move X Y`, `drag X1 Y1 X2 Y2`, `scroll X Y DX DY` |
| Text, shortcuts and apps | `type "text"`, `press cmd+l`, `open "App name"`, `url "https://example.com"` |
| Click-through marks | `point X Y "label"`, `circle X Y W H "label"`, `clear` |
| Pending clicks | `confirm MS X Y`, `confirm cancel` |
| Timing | `wait MS` or `wait until T`, where `T` is an absolute session time in seconds. Each wait is limited to 10 seconds. |

**Parsing.** Even pointer movement and typing wait for a complete command line. The client never types a partial string just because its first tokens arrived. Only a successfully completed response can terminate the last line without a newline. Malformed commands, failed actions and stale targets stop the remaining batch. The engine reports the failure on the next step. Actions already executed cannot be rolled back.

### Freshness

Before dispatching an action, the app captures the display again and checks for user control, held modifiers and a change of foreground app. The new image must be nonempty, at most two seconds old, at least as recent as the original and from the same display geometry. The [freshness check](../../macos/Sources/OpenDiveCore/Session/FrameFreshness.swift) compares 64 × 40 grayscale thumbnails on a 0–255 scale.

- The mean absolute change across the display must be below 12.
- At a pointer target, the mean change in a 3 × 3 neighborhood must be below 24 and the center cell’s change below 80. Drags check both ends.
- At the start of each model observation, the app remembers the focused Accessibility element locally. It must still match before keyboard dispatch, each key-down and each chunk of text. Missing or changed focus blocks input. Idle screen samples do not query keyboard focus.
- After a click, drag, app or URL launch, or a shortcut that may switch fields, keyboard input needs a new model observation. A pending command from the old view is discarded even if focus has yet to move.
- Pending clicks also use local samples during the countdown and a new capture immediately before clicking.

These checks can miss small changes, switches between similar windows in the same app, and changes after the final check. They can also reject an otherwise valid command when unrelated content changes.

## User control

**Speaking over a reply** stops local speech and cancels work in progress. The engine ignores late output and retires an interrupted request chain so the gateway cannot replay its pending inputs. This can lose earlier conversational context. The next turn includes the interruption reason.

**Taking the mouse or keyboard** interrupts the turn, clears marks and withdraws approval. The monitor ignores OpenDive’s tagged synthetic events. The same 1.5 seconds of quiet applies to pointer, keyboard and click input. A cancelled turn stays stopped until another spoken request. If the Core Graphics event tap is unavailable, AppKit monitoring provides partial coverage and the app disables confirmed clicks.

### Sensitive actions

The model is instructed to ask a short spoken question before sending, posting, deleting, buying or taking another outward action. A sensitive click must use `confirm MS X Y`. The parser accepts 3,000–10,000 ms. It waits for the completed response before showing the marker, so `confirm cancel` can withdraw a pending click in that response.

| Evidence available to the app | Behavior at the marker |
| --- | --- |
| A marked button and a matching spoken question, followed after playback by a verified final affirmative within 30 seconds, with the same foreground app, screen, coordinates and Accessibility label | The countdown can click on expiry. An unmodified physical Tab clicks early. |
| No verified approval, including unavailable recognition, a partial transcript or a final result that ends before the speaker’s last correction | The marker requires a physical Tab. It waits at least 6 seconds and cancels on expiry. |

[SpokenApproval](../../macos/Sources/OpenDiveCore/Session/SessionProtection.swift) checks a limited English and Chinese vocabulary. The model must first point at the button. The question must name a single recognized action matching the button and end in a question mark. The 30-second window starts when the engine queues the question for speech. The next utterance must begin after playback finishes and match an accepted phrase such as “yes”, “go ahead” or “确认”. The recognizer’s final result must cover the last voiced frame when the utterance ends. The app does not wait for a later transcription. Approval is single use. An intervening action that changes the computer clears it.

Esc, other physical input, new speech, Stop or a stale target cancels the countdown. A result following a confirmation allows one final observation and spoken reply. Another action requires a new request.

[ActionTarget](../../macos/Sources/OpenDive/Hands/ActionTarget.swift) examines Accessibility titles and descriptions on a control and its parent. It rejects plain clicks on recognized sensitive controls. A missing hit-test target stops the click even after confirmation. The app rechecks foreground and target identity before mouse-down and between typing chunks. Keyboard input is limited to navigation and a few editing shortcuts. Typing and deletion require a recognized text field, text area or combo box. Return is restricted to recognized search fields. **These checks cannot guarantee that every outward action is caught.** Mislabeled controls, custom shortcuts and background speech can defeat the assumptions behind them. Matching a transcript cannot establish who spoke or whether they intended that exact action.

## Measurement

When writable, `~/Library/Application Support/OpenDive/sessions/<session>.jsonl` records event names, turn numbers, elapsed milliseconds and action kinds. It omits audio, images, transcripts, typed text, URLs and credentials.

After a session ends, run the following from `macos/` to summarize the timing files you select. The example includes every local session. Pass a single file to examine just one. Report mode runs before AppKit starts and makes no network requests.

```sh
build/OpenDive.app/Contents/MacOS/OpenDive --timing-report \
  "$HOME/Library/Application Support/OpenDive/sessions/"*.jsonl
```

The [report](../../macos/Sources/OpenDiveCore/Session/SessionTimingReport.swift) shows the sample count and median for each interval. Use the per-turn onset line to evaluate the whole path. Adding the stage medians can combine different turns.

| Stage | Recorded events | Interpretation |
| --- | --- | --- |
| End of speech | `speechEnded` → `vadCommitted` | Last voiced frame to receipt of the listener event, including silence detection. |
| Capture | `captureStarted` → `captureReady` | Fresh request frame including JPEG encoding. |
| Gateway | `requestSent` → `responseCreated` or `firstText` | Client-observed events, including local request work. Some gateways deliver both together. |
| Parsing | `firstText` → `commandReady` or `speechReady` | First complete command or sentence observed by the engine. A prior action can delay the reading of subsequent deltas. |
| Validation | `validationStarted` → `validationReady` | Fresh frame for a proposed action. A countdown adds another check before the click. |
| Dispatch | `action` → `actionFinished` | An action handed to MacHands and reported as successful. `actionBlocked` and `actionFailed` count rejections and unsuccessful dispatches separately. |

The stage medians use the first request in each turn. Onset uses the earliest successful dispatch or planned audio start across the turn, measured from the last voiced frame. A missing event contributes no sample. Check the onset sample count against the number of ended utterances. Logs from older builds may lack individual stages.

Two interruption lines report the median, sample count, worst time and number strictly over the target. Each pair must occur in order in the same turn and session. An interruption can count without a `speechEnded` event. The report skips unmatched events and never infers a mute from an older `bargeIn` marker.

| Interval | Target | What the clock measures |
| --- | ---: | --- |
| `speechStarted` → `playbackMuted` | ≤ 300 ms | First voiced frame to setting the player volume to zero during scheduled playback. Audio already buffered for the speakers can still play. |
| `takeover` → `inputReleased` | ≤ 100 ms | Detection of physical input to dispatch of the final synthetic key-up or mouse-up event. Only takeovers with a held key or button produce a sample. The target app can receive the event later. |

The [north star](north-star.md#guardrails) remains completion without user repair, with median reply onset at or below 1 second, barge-in within 300 ms, takeover within 100 ms and zero unwanted outward actions. The timing log captures software events. Audible silence, a visible desktop effect and task correctness still need real-device observations. The 500 ms speech-end delay consumes half the reply budget before capture and model inference.

From `macos/`, run the offline suite with `swift test --skip GatewayLive`. The following opt-in test sends synthetic English and Mandarin speech and a generated email image to the default gateway. Set `OPENDIVE_GATEWAY_URL` and `OPENDIVE_GATEWAY_KEY` in the test environment if needed. This test can incur model charges. It uses fake speech output and hands, and records time from submission to first text, speech ready and action ready.

```sh
OPENDIVE_LIVE_TESTS=1 swift test --filter 'SessionEngineGatewayLiveTests/handlesSpokenInputAgainstASyntheticScreen'
```

### Synthetic screen check

On December 15, 2026 the [test](../../macos/Tests/OpenDiveCoreTests/SessionEngineTests.swift) sent a generated 1,280 × 800 email form, synthetic speech and the known transcript to `codex/gpt-6.3-astra` through Magpie. Each request asked the model to point to Send without clicking. All four trials below returned only pointing commands within 40 horizontal and 25 vertical grid units of the expected position (898, 100). The second pair ran after updating the instructions for confirmations.

| Trial | First text (ms) | Point ready (ms) | Speech ready (ms) |
| --- | ---: | ---: | ---: |
| Initial English | 1,755 | 1,756 | 1,919 |
| Initial Mandarin | 1,890 | 1,893 | 2,074 |
| Revised English | 1,680 | 1,683 | 1,823 |
| Revised Mandarin | 1,813 | 1,815 | 1,871 |

All times start at submission. The harness bypassed microphone capture, speech detection, screen acquisition, actual drawing and speech playback. Every trial exceeded the one-second budget even with those stages excluded. The sample is too small to attribute the variation to the instructions. The supplied transcript also means these trials cannot establish speech recognition accuracy.

### Voice-only screen targeting

In a [separate comparison](../research/spoken-pointing.md), the same spoken requests went to both models with no transcript. Both located the large Send button. Realtime produced coordinates earlier and missed both trials on a smaller button. Astra hit both. To keep gateway tests reproducible and avoid sending personal data, live tests now use generated images by default. The legacy real-display tests require both `OPENDIVE_LIVE_TESTS=1` and `OPENDIVE_LIVE_SCREEN=1`. Enabling both can send the main display to the gateway. The small-button test always uses a synthetic image.

## Code layout

- [SessionEngine](../../macos/Sources/OpenDiveCore/Session/SessionEngine.swift) runs the turn loop. [StepParser](../../macos/Sources/OpenDiveCore/Session/StepParser.swift) separates speech from commands. [GatewayConversation](../../macos/Sources/OpenDiveCore/Gateway/GatewayConversation.swift) maintains the response chain.
- [SessionRunner](../../macos/Sources/OpenDive/SessionRunner.swift) connects the panel, permissions, voice, capture, hands, takeover monitor and [countdown](../../macos/Sources/OpenDive/Hands/ClickCountdown.swift). [TimingLog](../../macos/Sources/OpenDiveCore/Session/TimingLog.swift) writes local measurements.
