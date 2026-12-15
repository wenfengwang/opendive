# Can a desktop assistant keep listening while it acts?

[Open Skydive](../../README.md) · [Launch walkthrough](skydive-ux.md) · [Architecture](skydive.md) · [Published benchmarks](performance.md) · [Product specification](../product-spec.md)

**December 15, 2026 · Experimental results · Apple M1 Pro, 32 GB**

**Yes, at the application level.** While an earlier model request was pending, our test application kept reading audio and screen changes, withdrew an obsolete choice and checked the new target before acting. In eight Mandarin replays it rejected all eight superseded answers. Six runs opened the intended app on a simulated desktop. Two stopped without a click.

**One question remains open.** Can a single model generation consume new audio and video and change course while producing output? The gateway accepted audio fragments and successive images across linked requests. It rejected every attempt to steer an active response. Separate connections let us overlap requests, but we could not observe what happened inside the model.

| Capability | Evidence from this run | Limit |
| --- | --- | --- |
| Incremental audio | The client processed 20 ms audio blocks. All four trials with fragmented speech ended in the right decision. | Staging acknowledgements reveal little about when the upstream model processed the sound. |
| Incremental vision | Four sequences of 12 frames each produced the right answer about three moments in time. | We sent discrete PNGs. A continuous encoded video stream remains untested. |
| Listen, watch, reason and act concurrently | Local recognition and target tracking continued while the gateway worked. Late answers could no longer trigger an action. | We recorded actions in memory. We did not operate a real desktop. |

## One correction, from Mail to Photos

The first trial captures a failure that the final score hides. The speaker starts asking for Mail, then changes to Photos. The grid moves again while the final answer is in flight. All times below start at playback.

| Elapsed | Recorded event |
| ---: | --- |
| 1,102 ms | The client sends the first audio prefix for a preliminary decision. |
| 1,150 ms | The local transcript highlights Mail in tile 7. |
| 1,301 ms | Speech resumes. The client withdraws the preview and invalidates the pending decision. |
| 1,466–1,799 ms | An older transcript briefly brings the Mail highlight back. No click occurs. |
| 3,080 ms | The last voiced audio block ends. |
| 3,208 ms | The preview switches to Photos, then in tile 5. |
| 3,823 ms | The preliminary answer, Mail 7, arrives. The client rejects it. |
| 6,179 ms | The final answer identifies Photos in tile 5 of the submitted image. |
| 6,180 ms | A fresh local observation places Photos in tile 3. The client records exactly one open there. |

The preview briefly showed an obsolete choice even though the final action was right. **Version the preview as well as the action.** When the user resumes speaking, discard outstanding transcript updates from the previous speech segment.

## What we tested

We used two synthetic voices, 16 kHz mono WAV files and a 3 × 3 grid of nine labeled apps. The test harness knew the answer from the layout and the latest intended command. The model received the instruction and test inputs without the answer key. We used no microphone, private screen capture or OS input injection.

The local [Magpie gateway](https://usemagpie.ai/docs/integrate) forwarded requests to a hosted ChatGPT service. Terra and Astra below refer to the observed route names `codex/gpt-6.1-terra` and `codex/gpt-6.3-astra`. The experiment did not identify the model deployed in OpenAI Skydive. Even when a local decision won a race, the client could already have sent audio upstream.

We measured three different intervals. The first experiment times a completed decision from a ready input. The moving-grid experiment times a simulated action from the end of voiced audio. The interruption experiment times a freeze from the start of a spoken stop. We report medians, averaging the two middle observations for even sample sizes. Repeated clips give us matched comparisons on one machine. They do not tell us how often people will succeed in everyday use.

## 1. Which input path handles corrections?

We replayed eight short commands in two layouts each, then added eight requests in which the speaker changed their mind. Each route saw the same 24 tasks. A response had to finish with the correct tile or command, such as `STOP`, `DOWN` or `WAIT`. We rotated the route order between tasks and ran requests sequentially. Each cell gives correct decisions and median elapsed time across all attempts.

| Matched tasks | Terra, exact text | Terra, local transcript | Astra, recorded audio |
| --- | ---: | ---: | ---: |
| All 24 | 24/24 · 1,438.5 ms | 21/24 · 1,537 ms | 24/24 · 2,345.5 ms |
| English | 12/12 · 1,315 ms | 12/12 · 1,362 ms | 12/12 · 2,319.5 ms |
| Mandarin | 12/12 · 1,479.5 ms | 9/12 · 1,849 ms | 12/12 · 2,345.5 ms |
| Mid-sentence revisions, both languages | 8/8 · 1,486.5 ms | 7/8 · 1,330 ms | 8/8 · 2,281.5 ms |

The language rows include the revisions. Exact text assumes a perfect transcript at zero cost. The transcript column adds separately measured recognition time to the gateway request. We used Apple SpeechTranscriber for English and multilingual Whisper tiny on CPU with the language fixed for Mandarin. The audio route sent an entire prerecorded clip. All three paths omit natural speech endpoint detection, encoding, live capture, desktop input and rendering.

All three transcript failures involved the Mandarin name for Notes. Two returned `WAIT` and one picked the wrong tile. The distinction matters because a wrong click can cost more than asking the user to clarify. A separate Astra text control got 16/16 on the short tasks. All eight probes that requested priority reported the default tier, so we cannot estimate a priority speedup.

**What changed when the target moved?** In eight additional tasks, we identified an app by its position in a previous frame and asked for its current tile. Terra with exact text scored 7/8 at 4,631.5 ms and Astra with audio scored 8/8 at 2,583.5 ms. One Terra response produced the right digit but lost the connection before completion. We counted it as a failure. The seven completed trials had a median of 4,342 ms. Both routes waited on both missing-app trials. Since the model and input format changed together, we cannot attribute the difference to audio alone.

## 2. What could the gateway accept during a session?

The Responses WebSocket upgraded successfully (HTTP 101). The tested Live and Realtime paths returned 404. The gateway rejected four `response.steer` probes with `unsupported_message` for text, image, audio and combined image/audio payloads. Those probes describe one route at one point in time. Consult the separate OpenAI guides to [WebSocket mode](https://developers.openai.com/api/docs/guides/websocket-mode) and [mid-turn steering](https://developers.openai.com/api/docs/guides/steering) for the public protocol.

We then sent new `response.create` events linked by `previous_response_id`. For staging we set `generate=false`, waited for the acknowledgement and requested output at the end.

| Test | Procedure | Observed result |
| --- | --- | --- |
| Cross-turn memory | For six English or Mandarin commands, send initial speech, a grid, a spoken correction and a new grid. Wait for each response. | Six initial `READY` replies and 18/18 correct tile decisions. Median decision time 1,787.5 ms. |
| Audio fragments | Play four clips at normal speed in roughly 400 ms non-overlapping fragments. Attach images at the beginning and end. | 29 staging acknowledgements, median 1 ms. All four final answers correct. Median final request to completion 3,587.5 ms. |
| Frame history | Send 12 numbered PNGs at 6 Hz over two seconds, with audio fragments on frames 3, 6 and 9. Ask about frames 1, 6 and 12 afterward. | 48 staging acknowledgements, median 1.5 ms. All four histories correct. Median final question to completion 3,674 ms. |

Two grid sequences ended on the same layout. We paired each with a spoken request for Notes and another for Mail. The answers were `298` and `421` for the first sequence, `458` and `671` for the second. For example, `298` means Notes was in tile 2 on frame 1, tile 9 on frame 6 and tile 8 on frame 12. The final image alone could not distinguish the histories. All 77 staging replies in these two fragment tests reported zero input tokens. The short acknowledgement times measure the gateway exchange and leave upstream encoding time unknown.

**Concurrency check.** We compared the intervals between `response.created` and `response.completed`. Two requests on one ordinary connection ran sequentially in the control. Adding `stream_id` returned HTTP 400. On two independent connections, the second response finished 3,046 ms and 95 ms before the first in two trials. This establishes client-visible overlap. GPU scheduling remains unknown.

## 3. Can local perception keep up?

**Vision.** A persistent Swift process ran Apple Vision OCR on 54 synthetic 810 × 510 frames at 6 Hz, including unchanged frames. It read all 486 labels correctly. After warmup, median frame round trip was 14.5 ms and the 95th percentile was 34.3 ms. The validator rejected the old location on all 26 moves and retained the right location on all 27 stationary transitions. The fixed grid and small vocabulary make this a much easier task than reading a dense application.

In a separate scheduling test we varied how long before command end the layout changed, from 125 to 875 ms. OCR was real, but we simulated sampling waits. At 1 Hz the new location was ready by command end in 16/30 cases. At 6 Hz it was ready in 28/30. Assuming instantaneous change notification gave 30/30. That last result is an optimistic bound. The experiment omitted screen capture and change detection costs.

**Speech.** We replayed four corrections per language twice. For Mandarin we accumulated 20 ms blocks and decoded the available prefix after at least 320 ms of new audio or at file end. English used previously recorded Apple transcription events for the same clips. Both produced partial text before file end in 8/8 trials. Final transcripts contained the corrected target in 4/8 Mandarin and 8/8 English trials. The earliest Mandarin partial was the same unrelated phrase in all eight runs. Early text can prepare a preview, but a partial match alone is a poor basis for a write.

## 4. Can the client keep a correction from turning into a stale click?

We played four Mandarin clips twice and ran two strategies. While requests were pending, both strategies continued speech recognition and checked the grid locally six times per second. We classified each 20 ms audio block as voiced at or above −40 dBFS RMS. We used 160 ms of quiet to submit a fragment and 460 ms to mark the end of an utterance. The table starts the clock at the end of the last voiced block and stops it at the recorded open or stop. The stop rows are excluded from open medians.

- **Audio and images.** Stage audio fragments and changed frames, send an early guess on a separate connection and invalidate that guess if speech resumes. After the final request leaves, move the grid again. Resolve the returned app against the latest OCR before opening it.
- **Audio with local targeting.** Send overlapping audio prefixes without images. Accept a local app name only if the last two transcripts agree and match a limited command vocabulary. Otherwise use the current Astra answer. Look up the app locally. A recognized stop blocks action immediately.

| Run | Final intent | Audio and images (ms) | Audio with local targeting (ms) | Decision source for the latter |
| ---: | --- | ---: | ---: | --- |
| 1 | Photos | 3,100 | 461 | Local |
| 2 | Calendar | 2,953 | 3,245 | Astra |
| 3 | STOP | 116 | 51 | Local |
| 4 | Notes | 3,255 | 8,399 | Astra |
| 5 | Notes | 4,057 | 2,141 | Astra |
| 6 | STOP | 170 | 26 | Local |
| 7 | Calendar | 2,959 | 2,172 | Astra |
| 8 | Photos | 3,233 | 461 | Local |

The first strategy processed 1,520 audio blocks including padded silence and 286 valid OCR frames. It rejected eight obsolete answers, relocated all six opens and suppressed a duplicate attempt for each. Both stops produced zero clicks. In two additional missing-target trials the second strategy returned `WAIT` for Weather and Calculator.

The six opens took a median **3,166.5 ms** with images and **2,156.5 ms** with local targeting. Both 461 ms decisions came from the same Photos recording. The other four relied on Astra, with a median of 2,708.5 ms and a worst case of 8,399 ms. Request timing, overlapping audio, layout changes and service load varied. The lower median alone cannot justify dropping images for every task.

## 5. Will a spoken stop arrive before the text does?

We started a synthetic Mandarin stop at the first text delta and fed each of four real gateway streams to three simulated editors simultaneously. Each stream delivered 374 characters. A freeze required two consecutive voiced blocks. Recognition of the stop word then cancelled remaining writes.

| Write policy | Characters committed in each of four trials |
| --- | ---: |
| Write immediately until the stop word is recognized | 374 |
| Write immediately until speech triggers a freeze | 374 |
| Write at most eight characters every 25 ms and freeze on speech | 8 |

The median freeze came **41 ms** after playback began. Recognizing the stop took **823 ms**. In every trial the full burst arrived before even the early freeze could block an unpaced editor. Pacing kept the other 366 characters out of the draft and preserved what was already there. It also slows long writes, and noise may cause unnecessary pauses. These timings exclude a physical microphone, keyboard takeover and key release.

Separately, we tested the [draft state machine at revision 64b762d](https://github.com/wenfengwang/openskydive/tree/64b762d388f9767b381b45f802ebbde0b39f4e2f/macos/Sources/OpenDiveCore) with 150 delayed fake responses, then with nine real Terra streams. We triggered stop, takeover or correction at the first chunk and deliberately let old output continue. All nine preserved the intended draft state while ignoring 315 obsolete text deltas. The median last obsolete delta arrived 547.8 ms after intervention. In the three corrections, the first replacement delta arrived after a median 850.3 ms. This checks in-memory state protection only.

## How to interpret and repeat the comparison

The streaming experiments logged 216 attempts to send `response.create`, including compatibility probes. Of these, 122 requested no generation and 94 requested generation. We sent four additional steering probes. Requests on separate connections sometimes repeated part of the audio. These counts cannot establish cost or unique audio duration.

The [OpenAI launch article](https://openai.com/index/meet-skydive/) describes a continuously observed desktop and a visual reaction benchmark. We also reviewed [Opensky’s published demo](https://github.com/saadkamal/opensky/blob/5dd3a07babe86a4aa2757c79a0e4684f41cc1242/demo/README.md#L11-L45) and [OpenSkydive’s practice-note tests](https://github.com/nafisfaysal/OpenSkydive/blob/31a802258e014d49736a31bfc43c8b57ef35be0b/docs/TESTING.md#L30-L70). The former measures proposals on a simulated page and the latter measures changes inside a practice note. We reviewed their published data without running those projects. Ranking those numbers alongside our request times would mix different starting points and outcomes.

To repeat the design, use a known layout sequence, cross it with different spoken targets and hold the last frame constant. Keep warmups separate. Rotate route order, retain failures in the denominator and record both the first output and completed decision. Inject a layout change after submission, replay the old answer twice and check the target and action count. For interruption tests, feed the same stream to every policy. Report speech onset, first feedback, freeze, confirmed stop, visible effect and any unwanted edits separately.

**Our next test would measure how often users have to repair a result after correcting it.** Use unfamiliar speakers, background speech, long pauses, ambiguous corrections and moved windows. Verify physical takeover and key release separately from voice. Keep a manual stop available independently of the model. The [offline Notes pilot](../product-spec.md) still needs its own acceptance run. These hosted, synthetic experiments establish neither offline operation nor readiness to control a real desktop.
