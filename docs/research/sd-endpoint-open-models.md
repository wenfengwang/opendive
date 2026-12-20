# An sd endpoint on open models: what was tried, what works, what is left

[Server README](../../server/README.md) · [MiniCPM-o step 4](minicpm-o-step4.md) · [Plan A, step 5](minicpm-o-step5.md) · [D: bases](explore-d-bases.md) · [E: LoRA](explore-e-sft.md) · [F: turn-taking](explore-f-turn.md) · [H: closed loop](explore-h-closed-loop.md) · [I: stopping](explore-i-stop.md) · [B: elements](explore-b-elements.md) · [C: zoom](explore-c-zoom.md)

The goal is a server that speaks the `chatgpt.com/realtime/sd` protocol with open models behind it, so that the unchanged OpenDive macOS client can drive a computer by voice. This note is the summary of the routes that were built and measured. Every number is quoted from the document named next to it, with its sample size; intervals are Wilson 95% where given there. All speech in the tests is synthetic (Piper, Kokoro or espeak) and all screens are rendered or Linux/web captures; no real macOS client and no human speech was used anywhere.

## The routes and what they measured

| Route | Idea | Result | Source |
| --- | --- | --- | --- |
| MiniCPM-o 4.5 alone | The duplex model hears, decides when to speak and writes click coordinates | First click inside the target 4/12; 448 px frames are too coarse for coordinates | step 4 |
| MiniCPM-o 4.5 + Holo-3.1-4B grounder (plan A) | The model writes `click "the blue Submit button"`, a grounder finds the pixel on the full frame | Click inside the target 24/25 end to end against 3/25 for its own coordinates; multi-step 8/30 finished; after an interrupt the new request was acted on 1 time in 3 | step 5 |
| MiniCPM-o 4.5 + LoRA (E) | Train the language model on the command language, pauses, interrupts and one-command-per-turn forms | Valid commands 31% to 100% of requests; command before the user finished a paused request 24/45 (base) to 3/45; Mandarin interrupts followed 1/10 to 11/11; closed-loop form tasks 2/15 to 12/15 (5 runs per cell); clicks still 22% to 48% inside the target on real screens (n 60 to 180 per group) | explore-e-sft |
| Other bases (D) | Look for an open model whose screen understanding is better | Qwen3-Omni-30B-A3B: synthetic buttons 36/36, ScreenSpot-v2 87/96 at 1280x720 and 90/96 native; MiniCPM-o 10/36 and 8/96; Gander 0/36 as tool calls and 12/96; Nemotron 3 Nano Omni 36/36 and 80/96; Gemma 4 12B 36/36 and 68/96 | explore-d-bases |
| Elements (B) and zoom (C) | Give MiniCPM-o detected elements or a zoomed crop instead of a grounder | Negative: code stays on its branches; the reports are kept | explore-b-elements, explore-c-zoom |
| Qwen3-Omni, turn-based (D) | Whole frame and speech in one request, answer is command text; the engine decides when the request is finished | Answers in about 180 ms; first command 0.22 s on an idle card with one silent 0.25 s unit, but a pause of 0.6 s inside a request sends the first half to the model with every silence window up to 1 s | explore-d-bases |
| + draft and completeness judge (F) | Start answering after 0.25 s of silence, hold pointer and keyboard commands until a one-word judge says the sentence is finished | Paused requests (0.3 to 2.0 s inside) 64/64 correct against 0/64 for a 0.25 s window and 48/64 for 1.5 s; half sentences 16/16 held; first click 464 ms (p50, 16 runs, one stream); 2 of 36 early clicks over WebRTC | explore-f-turn |
| Closed loop on a desktop (H) | Xvfb with Chromium, Mousepad and PCManFM, spoken tasks, success read from the application | Qwen3-Omni with D's prompt completes 218/320 = 68% [63%, 73%]; the task was done at some point in 252/320 = 79%; the first command is right in 275/320 = 86% | explore-h-closed-loop |
| Stopping (I) | Make the model stop once the task is done | A reminder or a done judge removes "done, then lost" but also lowers "done at some point" (74% to 64% to 67%), so the success stays 64% to 67%; dropping a repeat of the last click (`--stop loop`) raised it from 65% to 66% (gated, 4 runs, 1,280 episodes) to 72% and 73% (2 runs, 640 episodes, rerun p = 0.001) | explore-i-stop |

## What the measurements say

- **Click accuracy follows the base model's view of the screen, not duplex.** Models that read 448 px frames (MiniCPM-o 4.5, Gander) land 0% to 28% of synthetic buttons and 7% to 12% of ScreenSpot-v2 targets without help; Qwen3-Omni lands 100% and 91% to 94%. A grounder repairs MiniCPM-o (24/25) at the price of a second model and an extra step. A LoRA does not (22% to 48%). (D, step 5, E.)
- **Duplex is not what the endpoint needs from the model; turn-taking is.** Qwen3-Omni has none, and the engine supplies it: a silence window cannot be both fast and safe, and the draft-plus-judge policy is the one measured that is fast (about 0.46 s to the first command) and survives pauses and half sentences. The judge errs about 1 in 10 (held finished requests 4 to 6 of 48; early action on cut sentences 3 to 5 of 48). (D, F.)
- **The loop, not the first command, is where the closed loop fails.** With Qwen3-Omni the first command is right 86% of the time and single-step tasks reach 74%, two to three steps 55%, scroll or search 48%. The model answers `none` after a result only 7% of the time; 30% of the failures are commands issued after the task was done, 26% loops, 27% wrong targets, 13% no command at all. (H.)
- **A live system loses tasks a paused one keeps.** On the headline set frozen and live agree (67% against 68%); on six tasks with windows of 1.1 to 1.7 s or fast sliders live success is 57% against 100% frozen. The command lands about 1.0 s after the end of the speech, 0.5 s of it being the silence window H used. (H, F.)
- **Prompt text moves the failure mode, not the success rate.** A reminder appended to every result text cut commands per episode from 21.0 to 4.5 and repeated-command episodes from 28% to 9%, with success 71% against 68% (paired p = 0.34). (H.)

## Recommendation

Mainline: **Qwen3-Omni-30B-A3B-Instruct behind vLLM with the draft-and-judge turn policy**, `--backend qwen --turn-policy draft --turn-seconds 0.25 --unit-seconds 0.25` (C1k: fastest, literal) or a hold of 0.5 s to 1.25 s when users correct themselves after finishing a sentence (F measured 2/16 corrected at 0.25 s and 14/16 at 1.25 s, a product choice). Keep MiniCPM-o with the grounder and the LoRA as the route when a single small duplex model on one card matters more than click accuracy and multi-step reliability; it needs the grounder for clicks and the adapter for turns. The stop rule `--stop loop` of track I is optional and off by default; it is worth about seven points of closed-loop success on the headline tasks and costs scroll tasks that need a repeated click.

## Open problems

- **Real use.** No test used human speech, a real macOS client, real capture or the OpenDive app. Tasks are short single requests on large, labelled elements; multi-stage chains, bystander speech and "changed my mind" cues are not covered. (H, F, E.)
- **Latency floor.** A 0.25 s unit bounds the first command to about 0.35 s to 0.45 s after the speech; 0.1 s units were not reliable over WebRTC. Windows shorter than about 1.4 s are lost live. The decision frame is the newest at call time, not the frame at the end of the speech. (F, H.)
- **Scrolling and finding elements** (48%), and multi-step state such as typing before a field has focus. (H.)
- **Corrections inside a request** are handled only by holding the commit; a command that has run cannot be taken back. (F.)
- **Judge error rate** (about 1 in 10, higher in Chinese) goes straight into the product as held or early actions. (F.)
- **Concurrency.** Three streams were run; throughput under many sessions, with a draft and a judge call per pause, was not measured. (F.)
- **The unmeasured side of MiniCPM-o routes:** the grounder together with the adapter, human speech, long sessions with the adapter merged. (E.)
