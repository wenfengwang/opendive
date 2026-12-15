# What `/realtime/sd` does in Skydive

[Open Skydive](../../README.md) · [Media path](skydive-media-path.md) · [Mac app teardown](skydive-teardown.md)

**December 15, 2026 · Research note · Skydive for macOS 26.1213.1002518**

**Skydive uses `/realtime/sd` for signaling.** Signaling is the initial exchange that lets the Mac and a remote service agree on a WebRTC connection. Once that connection opens, WebRTC carries the desktop video, microphone audio and action updates. The distinction matters when measuring latency. A faster handshake can shorten the wait for the first action. Each later action depends on how quickly a new observation reaches the model and a decision returns.

This account draws on the [media review](skydive-media-path.md#how-to-read-the-evidence) and [static inspection of the Mac app](skydive-teardown.md#how-to-read-the-evidence). The researchers examined the installed app's types, strings and settings. They did not capture traffic or test the private service.

## From launch to action

| Stage | What the evidence supports | Evidence |
| --- | --- | --- |
| Prepare | The client can warm up its encoder and reserve a connection before the user finishes entering a request. How often it does so in production remains unclear. | [Observed capabilities and inferred timing](skydive-teardown.md#from-shortcut-to-first-action) |
| Negotiate | The two sides exchange descriptions of a proposed session, called an offer and an answer. The app associates the exchange with conversation state and can reuse a valid reservation. | [Observed in the app](skydive-teardown.md#transport) |
| Send media | The desktop keeps updating while actions run. The Mac client supports H.264 video and Opus audio over WebRTC. | [Documented behavior and staff attribution](skydive-media-path.md#what-openai-and-its-staff-say), [observed codec support](skydive-media-path.md#2-encode) |
| Return actions | The server sends structured updates over a data channel. Each update identifies the source picture by capture time. The client can preview an action, execute it when ready, or discard it. | [Observed in the client decoder](skydive-media-path.md#7-actions) |
| Check the result | The client reports what happened. If the user takes control, the client can skip remaining actions and wait for a fresh picture. | [Observed in the app](skydive-teardown.md#4-user-control) |

For example, the model might choose a button just as the user moves the window. The capture time lets the client relate the proposed click to the earlier view. A fresh observation can invalidate the click before it lands. The research did not measure how often the client catches such changes.

## What the public Realtime API offers

The [public API review](skydive-media-path.md#what-public-apis-allow-today) found different input and output contracts even where products share a transport.

| Question | Skydive on the Mac | Public OpenAI Realtime API in the review |
| --- | --- | --- |
| How does the screen arrive? | The client streams desktop video while the model acts. | The application chooses individual images and adds them to the conversation. |
| Which model hears speech? | OpenAI describes native audio tokens reaching the acting model, based on Terra. | A Realtime voice model receives live audio. The separately listed public Terra model accepts text and images. |
| Who coordinates desktop actions? | The service returns phased command updates tied to captured pictures. | The application supplies desktop tools and coordinates execution. The review found no public equivalent of Skydive's command stream. |

The shared word *realtime* does not establish API compatibility. The reviewed developer documentation provides no public Skydive interface.

## What remains uncertain

- **Inferred.** Telemetry names suggest the server queues timestamped pictures and inserts them into model context. OpenAI describes native audio tokens and images. Its description leaves the internal video representation open. See [inference evidence](skydive-media-path.md#5-inference-loop).
- **Unknown.** A continuous media connection could serve one uninterrupted generation or a sequence of requests sharing context. The client evidence cannot distinguish those designs. It also leaves the meaning of the abbreviation `sd` unresolved.
- **Unknown.** The [capture setting](skydive-teardown.md#screen-capture) defaults to 60 fps in this build. The model has a separate cadence. The analysis cannot tell how many frames it receives, which frames it drops or how it aligns them with speech.

## Implications for OpenDive

Compare the parts the user can feel. Measure startup separately from the time between a screen change and the next action. Track the age of the picture when a click executes, and how quickly user input cancels a pending action. Those measures apply to a public model integration even when it works one request at a time. The [teardown recommendations](skydive-teardown.md#what-opendive-should-copy) explain how to associate commands with observations and check their freshness locally.
