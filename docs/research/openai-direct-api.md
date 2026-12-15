# Direct OpenAI experiments with speech, screen updates and delegation

[Open Skydive](../../README.md) · [North star](../design/north-star.md) · [Open questions](../design/open-questions.md) · [Gateway experiments](realtime-experiments.md)

**The first audio packet arrived a median 962 ms after speech ended.** That was the fastest setting to complete all six English and Mandarin trials on `gpt-realtime-2.1`. In six separate interruptions, the server reported cancellation after a median 154 ms. We never played the audio through speakers, so both [product targets](../design/north-star.md#guardrails) still need an audible test.

These December 15, 2026 experiments used direct Realtime, Responses and Live WebSockets with synthetic inputs. OpenDive's [session engine](../design/session-engine.md) uses the Magpie gateway. The paths have different inputs, outputs and timing boundaries.

## Reply onset

We streamed three English and three Mandarin clips of synthetic speech in that order, once per setting. Each setting used one established session. We asked for a short spoken answer in the speaker's language. A local clock measured time from the end of the last voiced block in the input file to each event arriving at the client.

| Model | Voice activity detection | Completed | Speech stopped (ms) | First reply transcript (ms) | First audio (ms) | Audio within 1 s |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 2.1 | Server, 500 ms | 6/6 | 680 | 1,013 | 1,171 | 0/6 |
| 2.1 | Server, 200 ms | 6/6 | 383 | 750 | 962 | 4/6 |
| 2.1 | Semantic, high | 6/6 | 860 | 1,367 | 1,555 | 0/6 |
| 2.1-mini | Server, 200 ms | 3/6 | 415 | 784 | 896 | 3/6 |

Times are medians of completed trials, rounded after taking the median. The last column counts all six attempts. The transcript column measures the start of the model's answer. The speech-stopped column measures receipt of the server's end-of-speech event. No column includes connection setup, microphone capture, speaker buffering or time to a desktop action.

With **200 ms of silence**, first audio ranged from 871 to 1,067 ms on 2.1. The median was 944 ms for English and 1,049 ms for Mandarin, with only three samples each. Compared with the 500 ms setting, the server signalled the end of speech about 297 ms earlier at the median. The median time from that signal to audio actually rose from 484 to 554 ms. The shorter wait for silence accounts for the improvement in these trials.

The mini run completed the English clips. All three Mandarin attempts ended with a cancellation before the scheduled end of the input. The harness stopped sending each clip on the first `response.done` event. These observations cannot tell us why the responses ended early or how mini would perform on the complete clips.

## What happened when the speaker interrupted?

We asked for a long answer. About 1.5 seconds after the first reply audio arrived, we began streaming a second clip that interrupted the answer. We repeated each of two language pairs three times in one session, using server detection with a 300 ms silence setting. The server cancelled the first response in all six trials. The client also requested truncation at the estimated playback position.

| Start of interruption → event received | Median (ms) | Range (ms) |
| --- | ---: | ---: |
| `input_audio_buffer.speech_started` | 98 | 87–113 |
| Original `response.done` with status `cancelled` | 154 | 136–174 |
| `conversation.item.truncated` | 254 | 203–281 |

| End of interruption → event received | Median (ms) | Range (ms) |
| --- | ---: | ---: |
| First audio for the new answer | 993 | 865–1,075 |

**Local playback control matters.** The original responses delivered 1.77–5.32 seconds more audio in total than could have played by the interruption. This is the difference between all received audio and simulated playback at speech onset. Some packets arrived after that point. Server cancellation alone cannot silence audio already queued on the Mac.

### Cancelling from the client

We repeated the six interruptions with `interrupt_response: false`. The client simulated a local detector firing 60 ms after the known speech onset and sent cancellation and truncation itself. Real detection on a microphone may take longer.

| From interruption onset | Median (ms) | Range (ms) |
| --- | ---: | ---: |
| Client sent cancel | 62 | 62–62 |
| Server speech-start event arrived | 98 | 89–108 |
| Original response cancelled, 6/6 | 150 | 146–159 |
| Truncation acknowledged | 156 | 150–169 |

First audio for the new answer arrived a median **938 ms after the interruption ended** (886–1,202 ms). The 4 ms difference in median cancellation time between the two approaches is too small to choose one from six trials each. In both cases the client should silence playback immediately when local speech starts.

## Can a new picture change a reply in progress?

**Realtime.** We added a green card after the first red answer in a request for 32 numbered color readings. The server acknowledged the new item after 66 ms. Three readings before acknowledgement and 29 after it all said red. The last delta arrived 760 ms after insertion and the reply ended after 783 ms. A new turn asking about the latest image correctly identified green. An earlier attempt yielded no usable text. This one interpretable run demonstrates next-turn use of an image, with no evidence of a change during the original answer. The two responses together reported 932 input and 148 output tokens. See [Realtime conversations](https://developers.openai.com/api/docs/guides/realtime-conversations).

**Responses.** We asked `gpt-6.3-astra` to count to 45 over a direct WebSocket with low effort, `store: false` and a 128-token output limit per response. At the first text delta (1,553 ms), we sent `response.steer` with a marker word and a new 256 × 64 four-color chart. The server accepted it in **39 ms**. The original response completed. A separate automatic continuation produced its first text **1,661 ms after steering**, with the requested word and correct colors in order. Both responses completed. In this one trial we could correct the conversation, but the original generation finished first. The [gateway experiments](realtime-experiments.md) saw four rejections on a different route. See [Responses steering](https://developers.openai.com/api/docs/guides/steering).

## Can a voice session delegate work to the Mac?

In one [GPT-Live client delegation](https://developers.openai.com/api/docs/guides/live-delegation) trial, we streamed a 3.237 s synthetic English question about a fictional appointment, preceded by 250 ms of silence. We used `gpt-live-1.1`, 24 kHz mono PCM16 in 50 ms chunks, an 800 ms acknowledgement delay and `store: false`. The [WebSocket session](https://developers.openai.com/api/docs/guides/voice-websockets?api=live) started 436 ms after our start request. It delegated a lookup 864 ms after the nominal end of the file. We immediately returned a fixed room name. No calendar or computer was accessed.

| From sending the simulated result | Time (ms) |
| --- | ---: |
| First output transcript delta | 675 |
| Server acknowledged the result | 677 |
| First received audio at or above −40 dBFS RMS | 835 |
| Room name “Juniper” appeared in the output transcript | 1,078 |

The session closed cleanly and reported 5 seconds of usage for 6.25 seconds streamed. We did not play the audio or measure a physical speaker. File end and last voiced sample are different reference points. The experiment establishes that client results reached the spoken response transcript. It leaves screen grounding, actual action latency and cost under continuous use unmeasured.

## How to repeat the Realtime voice measurements

The client connected to `/v1/realtime` with the model selected by query parameter. After `session.created`, it sent the following update for the 200 ms trial and waited for `session.updated`.

```json
{
  "type": "session.update",
  "session": {
    "type": "realtime",
    "instructions": "You are a friendly voice assistant. Reply in the user's language, in one short sentence.",
    "output_modalities": ["audio"],
    "audio": {
      "input": {
        "format": { "type": "audio/pcm", "rate": 24000 },
        "turn_detection": {
          "type": "server_vad",
          "threshold": 0.5,
          "prefix_padding_ms": 300,
          "silence_duration_ms": 200,
          "create_response": true,
          "interrupt_response": true
        },
        "transcription": { "model": "gpt-realtime-whisper" }
      },
      "output": {
        "format": { "type": "audio/pcm", "rate": 24000 },
        "voice": "marin"
      }
    }
  }
}
```

1. Stream mono, signed 16-bit PCM at 24 kHz in real time. Each `input_audio_buffer.append` event carries 20 ms of base64-encoded audio in its `audio` field. For the onset test, prepend 400 ms of silence and keep sending silence after each clip until the response ends.
2. Use a monotonic clock and the scheduled start of the clip. Mark speech onset and end from the first and last 10 ms blocks at or above −40 dBFS RMS. Record receipt times for `input_audio_buffer.speech_stopped`, `response.output_audio_transcript.delta` and `response.output_audio.delta`.
3. For the interruption test, switch to a long-answer prompt and omit input transcription. On `speech_started`, send `conversation.item.truncate` with the original assistant item ID, `content_index` zero and `audio_end_ms` equal to the simulated playback time. Match cancellation and replacement audio by response ID.
4. For the client variant, disable automatic interruption and send `response.cancel` and truncation at the simulated local detection time. Record the actual send time.

## Cost and architecture

**Measured usage.** The six completed 200 ms trials on 2.1 reported 1,416 input tokens, including 733 audio tokens, and 966 output tokens, including 658 audio tokens. Of the input, 448 tokens were cached. Session history contributed to these counts. We have no comparable usage totals for the interruption runs, billing records or long idle periods.

**Recommendation.** Keep the gateway as the baseline for screen actions. If direct model access is added, evaluate Realtime as a voice interface with immediate local playback cancellation. Compare it with local speech synthesis on the same spoken desktop tasks. Include pauses, background voices and corrections, and measure audible reply onset, audible silence after interruption and [done without repair](../design/north-star.md#the-metric).

**Remaining questions.** [Questions 1, 3, 6, 8 and 12](../design/open-questions.md) remain open. The card and delegation probes are single examples. We still need matched desktop trials, including interruptions during an action and an explicit comparison with the gateway. We did not evaluate direct video input, priority service or maximum session length.
