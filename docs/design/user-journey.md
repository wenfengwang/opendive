# User journey

**December 2026.** Open the [offline preview](prototype.html) in a browser to try the controls, drag the bar and see sample dialogue. It uses no microphone, screen capture or network access.

The [current control study](assets/control-detail.png) shows the launcher, session bar and control states together for comparison. The app shows one surface at a time. The [original blue Figma frames](assets/figma/) define the layout and timing. The current design uses neutral frosted surfaces with teal accents, adapting to light and dark appearance.

## Core idea

**A person lives in your computer.** Press ▶ and they sit down next to you. They watch your screen, hear what you say and reach over to help when it makes sense. Press Stop and they leave.

Any moment, any content, any interaction. You can talk to them whenever you like, about anything. They can answer whenever it makes sense, in whatever form fits.

Don't import concepts from other AI products. OpenDive has:

- **No tasks.** Nothing starts, completes or gets cancelled as a unit. There is no step counter, task label or task history.
- **No text input.** You talk. There is no prompt box and no typing mode.
- **No push-to-talk.** Once a session starts, OpenDive is always listening to the microphone and always watching the screen.
- **No confirmation dialogs.** OpenDive points at an outward or irreversible action and asks out loud. The pending click appears at its target with a countdown. After verified spoken approval it can click on expiry. Otherwise only a physical Tab can confirm it. Esc, speaking or touching the mouse cancels it. See [confirmation checks](session-engine.md#sensitive-actions).

## Journey

```
Install → First launch → main window ⇄ Session (bar)
                          ↑               │
                          └───── Stop ────┘
```

### 1. Install

The planned release uses a signed, notarized disk image and Sparkle updates. The current [Mac build instructions](../../README.md#build-from-source) builds a local app from source.

### 2. First launch

Opening OpenDive shows the launcher. Capture stays off. Settings lets the user sign in with a ChatGPT account and check permissions. The first-run walkthrough is still open.

### 3. The main window

Compare the original [window layout](assets/figma/main-window.png) and [pressed state](assets/figma/main-window-pressed.png). Closing the launcher leaves OpenDive in the menu bar. Choose **Open OpenDive** there to bring it back.

```
┌──────────────── OpenDive ────────────────┐   ← standard title bar, window buttons
├───────────────────────────────────────────┤
│                                   📌  ⚙︎  │
│                                           │
│                  ( ▶ )                    │
│          Click to start a session         │
│                                           │
└───────────────────────────────────────────┘
```

- The centred 378 × 299 pt window has a semibold title, a hairline under the title bar and a soft teal tint near the centre. Graphite text turns light in dark mode.
- **Pin** and **Settings** sit 32 pt apart in the top right. The pin changes from a neutral outline to a filled teal pin when the window stays on top. A rounded highlight appears behind either control on hover. Settings also opens with ⌘, or from the menu bar.
- The 74 pt **play button** keeps its white face, thin rim and teal triangle in both appearances. The 12 pt hint reads “Click to start a session”. Clicking the button, pressing Return or choosing **Start Session** from the menu bar starts preparation.

### 4. Starting a session

| Time | What happens |
| --- | --- |
| 0–100 ms | The play button takes on a deeper teal tint and an inset shadow. Its diameter stays at 74 pt. |
| 100–250 ms | Hold the pressed state for 150 ms. |
| After 250 ms | The session bar replaces the launcher. |

These times describe the animation. The app checks the ChatGPT account, then requests permissions. Microphone, Screen Recording and Accessibility are required. On macOS 27.2 the last two appear as one Device Control and Data Access permission. The menu bar offers **Cancel Session Start** during preparation.

Capture begins only once the session bar is visible and Stop is available. With Reduce Motion enabled, the two surfaces cross-fade over 150 ms. If startup fails, the launcher returns and Settings explains the problem.

### 5. In a session

The original [first](assets/figma/session-bar-a.png) and [last](assets/figma/session-bar-b.png) Figma frames show the ends of the scrolling animation.

```
(  ılıılı   …she said Thursday at three, so I moved it…   [ Stop ]  )
```

- The 293 × 55 pt frosted bar first appears centred 27 pt below the menu bar. A thin outline separates it from the desktop. Drag it to move it. OpenDive remembers the position.
- **Voice.** Six teal strokes form a 22 pt waveform. At rest their heights are 5, 13, 20, 9, 15 and 5 pt. They move with speech from either side.
- **Transcript.** Recognised words and spoken replies scroll on one line with faded edges. The last words drift out over 6 seconds. Reduce Motion keeps the waveform still and shows the latest line without scrolling.
- **Stop.** The always-visible 58 × 32 pt pill sits 16 pt from the right edge. Its teal tint strengthens on hover and press. The label stays dark on the light pill and turns pale teal on the dark pill.
- Talk at any time. OpenDive can speak, point, circle or operate the Mac. Taking the mouse or keyboard interrupts the current action. The session stays open, including through long silences.

The design for richer annotations and writing is still open.

### 6. Leaving a session

Click **Stop** on the bar or choose **Stop Session** from the menu bar. OpenDive cancels the current turn, stops capture and returns to the centred launcher. A new session waits for shutdown to finish. **Quit OpenDive** ends the session and exits the app. Stopping cannot undo earlier actions.

## Consequences to design for

- **Who is being addressed.** With the microphone always open, OpenDive hears phone calls, colleagues and video audio. Telling instructions apart from everything else is the hardest part of this model and shapes the whole experience.
- **Cost.** Idle frames stay on the Mac. Detected speech, including background conversations, can trigger uploads and model charges. A forgotten session keeps listening.
- **Visibility.** Because OpenDive is always watching during a session, it must always be obvious that a session is running.
