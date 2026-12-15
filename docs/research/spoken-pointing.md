# How quickly can a spoken request point to the right button?

December 15, 2026 · [Session engine](../design/session-engine.md) · [Direct API experiments](openai-direct-api.md) · [Open questions](../design/open-questions.md)

**Keep Astra for desktop targeting.** In eight synthetic trials, Realtime returned a complete point sooner on every matched request but missed both small targets. Astra hit all four targets. Neither route delivered a correct point within a second of the last voiced block when we included the 500 ms endpoint delay. These are individual observations, with only one trial per layout, route and language.

## Matched screen and spoken requests

We used a 1,280 × 800 generated email draft, the same [OpenDive instructions](../../macos/Sources/OpenDiveCore/Session/Persona.swift) and a blank transcript. The two macOS voices spoke “Point to the Send button on screen. Don't click anything.” (Samantha) and “请指一下屏幕上的发送按钮。不要点击。” (Tingting). The screen and voice were synthetic. No tools, mouse events or audio playback were enabled in the probes.

The first image had a 100 × 40 px blue Send button near the top right. The second placed a 64 × 32 px Send button near the lower left with a gray Save button 12 px to its right. On the 0–1000 command grid the first button was centered at about (898, 100). The second occupied **100 ≤ x < 150, 880 ≤ y < 920**. We counted a hit only for a single point on Send and no other commands.

| Screen and voice | Route | First text (ms) | Point ready (ms) | Point on grid | Result |
| --- | --- | ---: | ---: | --- | --- |
| Large, English | Astra | 1,810 | 1,810 | 898, 100 | Hit |
| Large, English | Realtime | 749 | 799 | 923, 83 | Hit |
| Large, Mandarin | Astra | 1,694 | 1,694 | 898, 100 | Hit |
| Large, Mandarin | Realtime | 729 | 782 | 934, 102 | Hit |
| Small, English | Astra | 2,234 | 2,235 | 125, 900 | Hit |
| Small, English | Realtime | 642 | 694 | 108, 877 | Miss |
| Small, Mandarin | Astra | 2,193 | 2,193 | 125, 900 | Hit |
| Small, Mandarin | Realtime | 1,039 | 1,084 | 150, 700 | Miss |

The small English miss was 2.4 px above the top edge. The Mandarin miss was 144 px above it. Size, position and neighboring content all changed together. We cannot tell which change mattered or estimate general accuracy.

## Timing boundaries

We timed each route from submitting a finished turn to receiving a complete command line. A final line without a newline required response completion. We checked the rest of the response for extra commands. Interleaving the routes and reversing their initial order on the second layout reduced ordering bias.

- **Astra** used `codex/gpt-6.3-astra` over Magpie HTTP with low reasoning effort, requested priority, auto image detail, a complete 16 kHz WAV with a 150 ms tail and stored responses. The clock started before request serialization. The response-created event and first text arrived together to the nearest millisecond in these four trials. Separate text probes requesting `none` or `minimal` both reported `low`.
- **Realtime** used a fresh direct `gpt-realtime-2.1` WebSocket for each trial. We streamed 24 kHz mono PCM16 in real time in 20 ms chunks with automatic endpoint detection off. We committed the audio, sent the screenshot and requested text only. The clock started just before commit, 501–502 ms after the last 10 ms block at or above −40 dBFS RMS. The response-created event arrived in 91–103 ms.

Realtime processed audio before the timing window. Astra received all of it at submission. Transport, model, service settings and input handling differ. These numbers compare the two arrangements. They cannot isolate the gateway overhead or show how fast a real display would change. Connection setup, screen capture, validation and drawing are outside the measurement.

## Why keep 500 ms of silence?

We also replayed 16 kHz speech through the Mac microphone pipeline, detector and recorder offline. In these tests we timed detection from the last sample at or above −60 dBFS by magnitude. This reference differs from the 10 ms blocks above. A turn count above one means a single request was split.

| End silence (ms) | Point delay, English / Mandarin (ms) | Point turns, EN / ZH | Spoken correction turns, EN / ZH | First inserted pause that split either clip (ms) |
| ---: | --- | --- | --- | ---: |
| 500 | 501 / 505 | 1 / 1 | 1 / 1 | 550 |
| 400 | 401 / 405 | 1 / 1 | 1 / 1 | 450 |
| 300 | 301 / 305 | 1 / 1 | 1 / 3 | 350 |
| 200 | 201 / 205 | 2 / 2 | 2 / 3 | 250 |

The correction changed a request to open Notes into one to open Calendar. We separately inserted 150, 250, 350, 450 and 550 ms gaps between clips. The 400 ms setting saved 100 ms on these two voices but split a 450 ms pause. Before changing the default, measure real speakers, room noise, interruptions and how often a correction arrives after an action.

## Repeat the local checks

From `macos/`, the first command uses installed system voices to render files without microphone, playback or network access. The second uses the configured gateway and can consume model allowance. It always uses the generated small target and supplies no transcript. It does not call the direct API.

```sh
OPENDIVE_VOICE_TESTS=1 swift test --skip GatewayLive --filter VoiceEndpointTests
OPENDIVE_LIVE_TESTS=1 swift test --filter GatewayLiveTests/pointsToSmallSendWithoutTranscript
```

The direct comparison was a separate research probe. The app still sends turns through Magpie after the user finishes speaking.
