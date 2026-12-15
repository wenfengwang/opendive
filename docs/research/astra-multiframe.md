# Can Astra follow eight screen frames in one request?

[Open Skydive](../../README.md) · [Session engine](../design/session-engine.md) · [Open questions](../design/open-questions.md) · [Earlier gateway experiments](realtime-experiments.md)

**Yes, as ordered images.** On December 15, 2026, Astra answered every field correctly in 72 synthetic trials through the Magpie gateway. Terra did the same in 36. The two models saw the same nine short sequences in several formats. The gateway rejected the MP4 requests we tried. The experiment says nothing about whether new frames can change an answer already in progress.

**Keep one fresh frame for ordinary actions.** When a question depends on motion or a transient message, try up to eight timestamped images at 4 Hz. The synthetic results support that option. Six real-screen requests took roughly eight seconds each to start answering, and we could not verify their accuracy.

## What the models saw

We generated three variations of each scene. Each sequence contained eight 768 × 432 PNGs, starting at 0.00 s and ending at 1.75 s. We sent all eight at once and asked a written question.

| Scene | Required answers |
| --- | --- |
| Moving dot | Direction of travel, first frame showing a square and the corner it occupied |
| Moving pointer | Starting button, final button and first frame where the pointer stayed still |
| Changing progress bar | Direction of change, text of a temporary pop-up and its first and last frames |

The pop-up disappeared before the final image in every sequence. All 36 answers for this scene recovered the text and both frame numbers. We regenerated the expected values for all nine sequences from their seeds and checked every returned JSON field. There was no single-frame control.

## Request time and token use

Each row covers nine requests. We shuffled the order of formats within each sequence. Times are medians in milliseconds from sending the prepared request to the first text delta and to the end of the stream. They exclude screen capture, resizing and displaying an answer. **Sequence tokens** include the pictures and their labels. **Total input** includes the question and all other input the service counted, including cached tokens.

| Route | Format | Detail | Correct | Sequence tokens | Total input | First text (ms) | End (ms) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Astra | Labelled | low | 9/9 | 1,475 | 5,037 | 2,341 | 2,370 |
| Astra | Labelled | auto | 9/9 | 3,323 | 6,885 | 2,155 | 2,266 |
| Astra | Labelled | high | 9/9 | 3,323 | 6,885 | 2,118 | 2,310 |
| Astra | Unlabelled | low | 9/9 | 1,387 | 4,949 | 2,225 | 2,503 |
| Astra | Unlabelled | auto | 9/9 | 3,235 | 6,797 | 2,238 | 2,301 |
| Astra | Unlabelled | high | 9/9 | 3,235 | 6,797 | 2,307 | 2,396 |
| Astra | Sheet | auto | 9/9 | 868 | 4,453 | 2,398 | 2,592 |
| Astra | Sheet | high | 9/9 | 868 | 4,453 | 1,940 | 2,149 |
| Terra | Labelled | low | 9/9 | 1,475 | 5,645 | 1,322 | 1,560 |
| Terra | Labelled | auto | 9/9 | 3,323 | 7,493 | 1,182 | 1,683 |
| Terra | Labelled | high | 9/9 | 3,323 | 7,493 | 1,285 | 1,470 |
| Terra | Sheet | high | 9/9 | 868 | 5,061 | 1,335 | 1,742 |

For labelled images, the service attributed **173 tokens per picture at low detail** and **404 at auto or high**. The eight time labels cost 91 tokens, including three tokens of message overhead attributed to the first item. Without labels, those three tokens moved to the first picture. A contact sheet placed eight 384 × 216 thumbnails and time labels in a 4 × 2 grid. It cost 868 tokens, about 109 per thumbnail, at the expense of fine detail.

Across the 27 matched labelled requests per model, median time to first text was 2,155 ms for Astra and 1,285 ms for Terra. One Terra request took 12,888 ms. We varied neither the frame count nor the request length systematically, so dividing the time by eight would give a misleading estimate of the delay to add a frame. The token counts measure usage. Billing and the effect of caching on latency remain unknown.

## What worked on the gateway

We streamed HTTP responses from `POST /v1/responses`. This abbreviated example shows one pair of content items. The labelled runs repeated the pair eight times in capture order, then added the question and required JSON fields. The other route used `codex/gpt-6.1-terra`.

```json
{
  "model": "codex/gpt-6.3-astra",
  "stream": true,
  "store": false,
  "reasoning": { "effort": "low" },
  "input": [{
    "type": "message",
    "role": "user",
    "content": [
      { "type": "input_text", "text": "Frame 1 · t=+0.00s" },
      { "type": "input_image", "image_url": "data:image/png;base64,<PNG>", "detail": "low" },
      { "type": "input_text", "text": "<question and required fields>" }
    ]
  }]
}
```

| Separate format probe | Observed response |
| --- | --- |
| MP4 or WebM in `input_file` | HTTP 400. The gateway said the route lacked video input. |
| `input_video` or `input_video_reference` with `video_read` | HTTP 400. The former content type or the latter tool was rejected. |
| Upload via `POST /v1/files` | HTTP 404 for all three purposes tried. |
| Animated GIF in `input_image` | HTTP 200 once. The answer got the direction right and missed the appearance frame and corner. |

These results describe that gateway route on the test date. They cannot establish what a direct API or the underlying model supports.

## Real-screen check

We sampled three short desktop sequences at about 4 Hz. A test notification was requested about a second into each capture. We sent each sequence twice as eight labelled JPEGs. The code in the notification never appeared in the model's answers. We did not verify that the notification was visible in the captured frames, so this cannot serve as a recognition score.

| Astra input | Trials | Code returned | Median input tokens | First text (ms) | End (ms) |
| --- | ---: | ---: | ---: | ---: | ---: |
| 768 px wide, low | 3 | 0/3 | 5,342 | 7,987 | 8,116 |
| 1,024 px wide, auto | 3 | 0/3 | 10,102 | 8,161 | 8,287 |

The questions and image content differed from the synthetic trials. The timing gap cannot be attributed to resolution alone. No completed trial combined a spoken question with eight frames in one request. The [earlier audio and frame experiment](realtime-experiments.md) staged them across several linked requests.

## Implications for OpenDive

For [question 4](../design/open-questions.md), ordered images work. For a history request, start with 768 × 432 at low detail on a 16:9 screen, preserve the aspect ratio on other displays, and label each frame with its actual capture time. Keep action coordinates tied to the newest full-resolution observation and recheck the target before input. These are recommendations. We have yet to test this policy on desktop actions.

Before changing the default, compare a single frame, two frames and eight frames on the same tasks with known visible transitions, small text and spoken questions. Measure whether users need fewer corrections and how long they wait for the first visible action. The text-only comparison above leaves [model choice](../design/open-questions.md) open.
