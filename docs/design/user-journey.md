# User journey

**Status:** agreed direction, December 2026. The main window and session bar follow the Figma design in `assets/figma/`. Onboarding is still open.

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

The planned release uses a signed, notarized disk image and Sparkle updates. The current [Mac quickstart](../../README.md#mac-quickstart) builds a local app from source.

### 2. First launch

Welcome, permissions and model setup. **Open:** the exact steps. A session needs the microphone, Screen Recording and Accessibility at once, which makes this the step where people are most likely to hesitate.

### 3. The main window

Figma: [main window](assets/figma/main-window.png), [pressed](assets/figma/main-window-pressed.png). This is what OpenDive looks like whenever no session is running. It appears when you open the app and again after you leave a session. Closing it leaves OpenDive in the menu bar; opening the app brings it back.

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

- A centred macOS **utility panel**, about 378 × 299 pt including its standard title bar ("OpenDive", semibold, white).
- **Warm blue translucent glass**: the desktop shows through, tinted around `#4B668F`–`#395A8D`, with a hairline under the title bar.
- Top right of the content: thin-line **Pin** and **Settings** icons (about 16 pt), white and dimmed (~60 %), 32 pt apart. Pin keeps the window above other windows; the pinned state shows a filled pin. Settings also open with ⌘, and from the menu bar.
- Centre: a **round play button**, about 74 pt across, filled with ~10 % white, a faint white ring and a white play glyph.
- Below it, 12 pt text in white at ~70 %: **"Click to start a session"**. Return also starts a session.

### 4. Starting a session

| Time | What happens |
| --- | --- |
| 0–100 ms | Pressed state: the play button visibly presses in (slightly smaller, brighter fill). |
| 100–250 ms | Hold for 150 ms. |
| 250 ms → | The main window hides and the session bar appears at the top centre of the screen. |

These are animation targets. Gateway and permission checks can postpone the transition. Once the session starts, OpenDive listens continuously and samples the screen locally. With Reduce Motion enabled, the window and bar cross-fade without movement.

### 5. In a session

Figma: [session bar](assets/figma/session-bar-a.png) (the two Figma frames are the ends of the scrolling animation).

```
(  ılıılı   …she said Thursday at three, so I moved it…   [ Stop ]  )
```

- A **semi-transparent rounded bar**, about 293 × 55 pt with fully rounded ends, centred horizontally about 27 pt below the menu bar (below the notch). Same warm blue glass as the main window.
- **Left: live voice** — a waveform glyph (about 22 pt, white) whose bars move with the voice in the room: the user speaking and OpenDive speaking. Still when it is quiet.
- **Right: Stop** — a pill about 58 × 32 pt, ~25 % white fill, "Stop" in white, 16 pt from the bar's right end. Always visible.
- **Middle: what is being said**, scrolling right to left in one line, clipped with soft faded edges: the live transcript of the conversation, both the user's words as they are recognised and OpenDive's spoken replies. Linear scrolling at the pace of the Figma prototype (one 6-second loop across the text area). When nothing new is said, the last words drift out and the middle stays empty.
- The bar can be dragged and remembers its position.
- Talk at any time. OpenDive responds at any time, in any form: speaking, writing or drawing on screen, pointing at something, or operating the computer.
- When you take the mouse or keyboard, OpenDive steps back, as a person would let go. They are still there and the conversation continues.
- Sessions never end on their own, however long they sit idle. Usage is not shown.

**Open:** how on-screen writing and annotations look.

### 6. Leaving a session

Click **Stop**. The session ends, the bar disappears and the main window returns in the centre of the screen. OpenDive stops listening and watching. Stop is the only way a session ends.

## Consequences to design for

- **Who is being addressed.** With the microphone always open, OpenDive hears phone calls, colleagues and video audio. Telling instructions apart from everything else is the hardest part of this model and shapes the whole experience.
- **Cost.** Idle frames stay on the Mac. Detected speech, including background conversations, can trigger uploads and model charges. A forgotten session keeps listening.
- **Visibility.** Because OpenDive is always watching during a session, it must always be obvious that a session is running.
