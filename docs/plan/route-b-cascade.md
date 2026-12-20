# Route B: Cascade back end (`--backend cascade`)

[Roadmap](sota-plan.md) · [Survey findings (combination one)](scout-2026-12-18.md) · [Deployment and run checklist](../../server/tools/cascade/README.md) · [Server guide](../../server/README.md)

## 1. Goal

Implement “combination one” from the survey as an sd server back end: streaming speech recognition, Qwen3.8-27B with thinking disabled as the executor (one action per line, streaming up to 4 lines per step), Holo-3.1-4B for grounding, and a rule-based “reflex layer.” Reuse the client protocol, sessions, engine, command language, and grounder without changing how the other back ends behave.

Status: code and tests complete (all using mock recognition and OpenAI-compatible services). **Not yet run on a GPU.** Section seven lists what to verify on hardware.

## 2. How a request flows through the system

```
Microphone audio (WebRTC) ──► Engine: one unit every 0.25 s ──► CascadeBackend.prefill: save latest frame; on speech, feed the ASR Utterance
                                                            │
                                 0.25 s of silence (DraftGate signals “draft”)
                                                            ▼
          Draft step (separate thread): transcribe utterance ──► Reflex rule matched? ──yes──► Command lines from rule
                                                            │ no
                                                            ├──► Executor (text + latest frame + 8 turns of history) streams command lines
                                                            └──► Judge (reads transcript, returns one word: complete / unfinished)
                                                            ▼
                    Router: after the first line, release say immediately and hold the rest
                                                            ▼
                    DraftGate signals “commit” (judge says complete and silence reaches --turn-seconds, or silence reaches --turn-patience)
                                                            ▼
                    Release held lines to engine in order ──► commandlang parses ──► Engine (Holo first if grounding needed) ──► computer.commands
```

- If the user speaks again before commit, discard the draft and immediately cancel its recognition, judge, and executor requests by closing the connections. Continue accumulating the same utterance and transcribe it in full again on the next draft.
- If the executor is still writing after commit, spend at most `slice_seconds` (0.2 seconds) per unit passing on newly arrived lines, then return so the next unit can pick up new speech. If the user speaks, discard unfinished lines and cancel the request. Lines already passed on have gone to the client and stay in history. The next call includes a note (English gloss): “The user spoke again. Your unfinished commands were discarded.”
- When command results arrive (`computer.command.results`), call the executor again with a fresh frame, result text, and history unless the previous turn ended in `finish` or `none` or came from a reflex rule. The new call also streams and can be interrupted by new speech.
- If the client takes over (`audio_clear` or an `interrupted` acknowledgment), cancel all running steps. The next call includes the existing “The user took over” message (English gloss; `INTERRUPTED` in `model/turn.py`).

## 3. Interfaces

The code is in `server/src/sd_server/cascade/`.

| Module | Interface | Description |
| --- | --- | --- |
| `asr.py` | `Transcriber.open() -> Utterance`; `Utterance.feed(audio, speech)`, `partial()`, `stable(token) -> Transcript`, `close()` | One `Utterance` per utterance. Starting with the first block containing speech, the back end feeds it every 16 kHz mono block and flags whether it contains speech. `stable` returns a speculative transcript of everything so far. Further speech invalidates it and triggers a fresh transcription next time; silence alone allows reuse (draft and commit share one transcription). `HttpTranscriber` calls the OpenAI transcription endpoint `POST /v1/audio/transcriptions` (available in SGLang-Omni, vLLM, and `qwen-asr-serve`). It retranscribes the entire utterance each time because Qwen3-ASR over HTTP has no resumable incremental state |
| `judge.py` | `judge(said, audio, token) -> bool` | `TextJudge` sends the transcript to the service hosting the executor model, disables thinking, allows up to 3 tokens, and reads complete / unfinished. `AudioJudge` reuses the Qwen3-Omni back end's audio judge and requires an audio-capable model. A reflex match or empty transcript counts as complete without calling the judge |
| `executor.py` | `Executor.stream(system, said, frame, texts, history, token, mark) -> Iterator[str]` | Streams from an OpenAI-compatible chat API. Input: `The user said: …` plus result text, the latest frame (longest side scaled down to 1280, JPEG), and the last 8 turns of text history (no old screenshots). Defaults: `chat_template_kwargs: {enable_thinking: false}`, temperature 0, `max_tokens` 192. Passes on only complete, valid command lines with newlines. Skips pleasantries, code fences, list numbering, and `<think>…</think>`. Discards partial lines cut off by `max_tokens`. On normal stream completion, parses the final line even without a newline. Closes the request after line 4 (`--exec-lines`) or a first line of `none` |
| `prompt.py` | `executor_prompt(lines, described)`, `TEXT_JUDGE_PROMPT` | Two pointing formats: by default, write coordinates on a 0..1000 grid. With `--grounder-url`, write a quoted description instead; the existing grounder locates the target in the frame used for drafting. The execution side accepts both formats |
| `reflex.py`, `reflex_rules.json` | `Reflex.match(said) -> Hit \| None`, `fired(hit)` | The rule table is data. Apply NFKC normalization, lowercase the text, strip punctuation, and remove prefixes and suffixes such as “qing / bang wo / please / yi xia / ba” (Chinese examples romanized), then require a whole-utterance match. Longer or different utterances always go to the model. Rules emit command-language lines that follow the same gating, parsing, and `computer.commands` path as model output. Current rules: scroll up or down, “a little more” (English gloss; repeat the last scroll within 15 seconds), Enter, Esc, Tab, copy, paste, undo, redo, select all, save, new tab, and open an allowlisted app (via Spotlight). Disable with `--reflex off` |
| `calls.py` | `Token.cancel(reason)`, `Call` | One cancellation token per step. Cancellation closes the sockets for all requests under that token, immediately waking threads blocked on connection or read. The server stops generation when it detects the disconnect |
| `backend.py` | `CascadeBackend` (implements `StreamingBackend`), `cascade_backend(...)` factory | See section two; one `trace` entry per step |
| `fake.py` | `FakeTranscriber`, `FakeOpenAI` | Mock services for tests and GPU-free runs. A local HTTP service streams scripted responses with optional pauses and records requests and streams the client closes early |

**Instrumentation.** `backend.trace` contains one `{"kind": "step", "source", "said", "reply", "outcome", "judged", "asr_ms", "judge_ms", "times": {...}}` record per step. `times` contains wall-clock timestamps: `speech_end` (end of the last unit with speech), `started` (silence confirmed, drafting starts), `transcribed`, `judged`, `exec_started`, `first_token`, `first_line`, `committed`, `released` (first line passed to the engine), `cancel_requested`, `ended`. Cancellation latency is `ended − cancel_requested`. The closed-loop tool writes the record to `model_calls` for each turn, using the same clock as the turn's `speech_end`. The deployment checklist includes the breakdown script.

## 4. Relationship to existing back ends

- **Reused:** the engine, sessions, protocol, `commandlang` parser, grounder (`grounding/`), `turn_policy.DraftGate` (including patience), `gated_turn.Router` (takes the verdict from the first line and holds lines by verb), and `INTERRUPTED`. Gating uses the same settings as the default Qwen3-Omni approach: draft after 0.25 seconds of silence, release at `--turn-seconds`, fall back to `--turn-patience` (default 2.5 seconds), and give up after 8 seconds without new speech.
- **New state machine rather than reusing `GatedTurnBackend` itself:** That back end drafts from audio, stores audio in history, applies cancellation only when the next text chunk arrives, and blocks within one unit after commit until the stream ends. The cascade needs text history, immediately cancellable requests, and streams that new speech can interrupt even after commit. It therefore has a separate state machine with the same turn-taking rules.
- **Unchanged files:** other back ends, the engine, sessions, and all files under `model/`. The only existing files changed were `__main__.py` (added `--backend cascade` and its flags), `pyproject.toml` (package the rule table), and `server/README.md` (one new row in the back-end table).
- **Closed-loop tool:** `server/tools/cascade/worker.py` swaps in the cascade back end and system prompt for `closed_loop.worker` and forwards all other arguments unchanged. No changes to `tools/closed_loop/`.

## 5. Flags

| Flag | Default | Meaning |
| --- | --- | --- |
| `--chat-url`, `--chat-model` | — | OpenAI-compatible endpoint and model name for the executor (also the text judge) |
| `--chat-extra` | `{"chat_template_kwargs": {"enable_thinking": false}}` | JSON merged into every chat request |
| `--exec-lines` | 4 | Maximum lines per call |
| `--asr-url`, `--asr-model`, `--asr-language` | `http://127.0.0.1:30001/v1`, `Qwen/Qwen3-ASR-1.7B`, automatic | Recognition service |
| `--judge` | `text` | `text` / `audio` (with `--judge-url`, `--judge-model`) / `off` (wait only for the silence window) |
| `--reflex`, `--reflex-rules` | `on`, built-in table | Reflex layer |
| `--turn-seconds`, `--turn-patience` | 0.5 (recommended 0.25), 2.5 | Same as the Qwen3-Omni back end |
| `--grounder-url` | None | When set, the prompt requests descriptions and Holo grounds them |
| `--screen-words` | `off` | `ocr`: read the screen with OCR when speech starts, use short lines of on-screen text as recognition context, then replace transcript spans that sound like on-screen labels with those labels ([x2-results.md](x2-results.md)). Requires the `screen-words` extra |

## 6. Known risks

- **Latency floor.** Silence confirmation takes 0.25 seconds (unit boundaries can add up to 0.25 seconds), plus 0.11–0.45 seconds to transcribe the whole utterance, the judge (runs in parallel with execution, but release waits for it), and about 0.2 seconds for the executor's first line (SGLive: 228 ms per step on H200). We expect 0.7–1.1 seconds from the end of speech to the first command, with no way to get below 0.5 seconds.
- **Retranscribing the whole utterance.** Each draft retranscribes everything. Longer utterances take longer, and each mid-utterance pause triggers another transcription. SGLang-Omni's realtime WebSocket (`/v1/realtime?intent=transcription`) can provide revisable partial results while listening. It could support a second `Transcriber` implementation.
- **Text loses prosody.** The decision about whether the user has finished uses only text, so it misses intonation and drawn-out sounds. Recognition might add a period even to an unfinished phrase (unverified). We need to measure the judge's error rate anew rather than assume the audio judge's figure of about one in ten.
- **Unknown execution quality with thinking disabled.** The authors reported an OSWorld score of 84.3 without specifying whether thinking was enabled. Closed-loop evaluation needs to check for loops on multi-step tasks and failure to stop after completion.
- **Recognition errors translate directly into wrong actions.** For example, “search for vLLM” (Chinese, English gloss) was recognized as “LLM” (reported in SGLive comments). The reflex layer requires a full match, so most misrecognized phrases will go to the model.
- **False reflex triggers.** Rules are conservative, but single words like “save” and “copy” (English glosses) can be conversational in other contexts. Opening apps through Spotlight relies on cmd+space on macOS.
- **Risks of writing multiple lines at once.** The later lines of a 4-line response use the screen as it appeared before the first line. They execute even if the screen changes. SGLive's executor ends a step early on scroll, Enter, or opening an app; we currently cap only the line count.
- **Long sessions.** History retains only 8 turns of text and no older screenshots. There is no summary covering a longer period.
- **GPU memory estimates not verified on hardware.** When three processes share a GPU, SGLang's static pool allocation depends on startup order. The calculation is inferred.

## 7. GPU verification checklist

1. Start all three services together on a single 96 GB GPU following the deployment checklist. Check actual GPU memory use, KV token capacity, and whether `--mem-fraction-static` needs adjustment.
2. Verify thinking is off: no reasoning content in the stream. Measure time to first token and time per step (compare with SGLive's 94 ms and 228 ms).
3. Check the actual Qwen3-ASR transcription response format (whether it includes a `language …<asr_text>` prefix), recognition time for 1–5 seconds of speech, and accuracy in Chinese and English.
4. Measure text judge accuracy and latency on track F pauses, incomplete utterances, and self-corrections. Compare with the audio judge.
5. Break down latency from end of speech to the first command taking effect (using the instrumentation in section three), p50 and p90.
6. Cancellation: measure time from new speech to the server actually aborting the request. Check whether canceled requests really free up the GPU.
7. Execution quality: run a closed-loop S2 smoke check (`--reps 1` first), then compare success rates with the default Qwen3-Omni approach under the same conditions. Compare `--exec-lines 1` and 4.
8. Reflex layer: measure hit rates and false triggers on actual transcripts, not the canonical sentences we wrote.
9. Compare click accuracy for descriptions plus Holo grounding against grid coordinates.
10. Concurrent sessions: how many can one GPU handle (S4)?

## 8. Design trade-offs still to verify

- **The recognition interface retranscribes whole utterances.** `Utterance` is designed to accept blocks and return partial results, but its only current implementation retranscribes the entire utterance each time. Whether to prioritize a realtime WebSocket version depends on recognition time in item 3.
- **By default, the judge uses text and calls the service hosting the executor.** This saves a model at the cost of an extra request. Alternatively, the executor could make the judgment itself on its first line (SGLive removed separate routing, which together with two other changes cut end-of-speech-to-first-action latency from 2–3 seconds to about 1 second). The existing `DraftGate(use_verdict=True)` could support this, but we have not wired it up.
- **A reflex match counts as a complete utterance without consulting the judge.** Because rules require a whole-utterance match, we assume the utterance is complete. If the user says “scroll down,” pauses, then adds “to the bottom” (English glosses), the system will already have scrolled once.
- **New speech can interrupt a stream after commit.** Unlike the Qwen3-Omni back end, which follows a committed stream to the end, this means even a cough can discard unfinished lines in a step.
- **Stop policies (`--stop loop`, etc.) are not connected to the cascade back end.** Add them if closed-loop results show a need.
