# User journey

**Status:** agreed direction, December 2026. Onboarding steps and in-session visuals are still open.

## Core idea

**A person lives in your computer.** Press ▶ and they sit down next to you. They watch your screen, hear what you say and reach over to help when it makes sense. Press ■ and they leave.

Any moment, any content, any interaction. You can talk to them whenever you like, about anything. They can answer whenever it makes sense, in whatever form fits.

Don't import concepts from other AI products. OpenDive has:

- **No tasks.** Nothing starts, completes or gets cancelled as a unit. There is no step counter, task label or task history.
- **No text input.** You talk. There is no prompt box and no typing mode.
- **No push-to-talk.** Once a session starts, OpenDive is always listening to the microphone and always watching the screen.
- **No confirmation buttons.** If either side wants to check something, they ask out loud, as people do.
- **No "listening" indicator state.** A person sitting next to you doesn't announce that they are listening. They are simply there.

## Journey

```
Install → First launch → ▶ window ⇄ Session (floating bar)
                           ↑              │
                           └──── ■ ───────┘
```

### 1. Install

Download a disk image from the website and drag OpenDive into Applications. The app must be signed and notarized, or macOS blocks the first launch. Sparkle handles updates.

### 2. First launch

Welcome, permissions and model setup. **Open:** the exact steps. A session needs the microphone, Screen Recording and Accessibility at once, which makes this the step where people are most likely to hesitate.

### 3. The ▶ window

This is what OpenDive looks like whenever no session is running. It appears when you open the app and again after you leave a session. Closing it leaves OpenDive in the menu bar; opening the app brings it back.

```
┌────────────────────────────────────────┐
│ ●●●                               ⚙︎   │
│                                        │
│                  ( ▶ )                 │
│                                        │
└────────────────────────────────────────┘
```

- One large ▶ in the centre.
- Settings (⚙︎) in the top-right corner, dimmed until the pointer is over the window. Settings also open with ⌘, and from the menu bar.
- Permission status, model choice and everything else live in Settings, not here.

### 4. Starting a session

Press ▶. The window morphs into the floating bar.

| Time | What happens |
| --- | --- |
| 0–80 ms | ▶ presses in and springs back to acknowledge the click. |
| 80–300 ms | The window background fades. The window shrinks into a rounded capsule and travels along an arc to the top centre of the screen. |
| 300–500 ms | ▶ becomes the orb. The rest of the bar unfolds from it. |

From that moment OpenDive hears the microphone and sees the screen continuously.

Animation rules:

- Spring easing, 500 ms at most.
- If the user acts mid-animation, continue from the current position instead of waiting.
- With Reduce Motion enabled, cross-fade instead.
- The bar appears on the display where the ▶ window was, at its last remembered position.
- Build it as **one borderless floating panel** whose size, position and content change. Two separate windows cannot hand off without a visible seam.

### 5. In a session

```
( ◉ )
```

- The floating bar sits at the top centre, below the notch. It can be dragged and remembers its position.
- Talk at any time. OpenDive responds at any time, in any form: speaking, writing or drawing on screen, pointing at something, or operating the computer.
- When you take the mouse or keyboard, OpenDive steps back, as a person would let go. They are still there and the conversation continues.
- Sessions never end on their own, however long they sit idle.
- Usage is not shown.

**Open:** what the orb and bar look like while OpenDive is speaking, acting or stepping back, and how on-screen writing and annotations look.

### 6. Leaving a session

Hover over the floating bar to reveal ■. It appears only on hover. Press it to end the session. The bar plays the start animation in reverse and becomes the ▶ window again in the centre of the screen. OpenDive stops listening and watching.

■ is the only way a session ends.

## Consequences to design for

- **Who is being addressed.** With the microphone always open, OpenDive hears phone calls, colleagues and video audio. Telling instructions apart from everything else is the hardest part of this model and shapes the whole experience.
- **Cost.** A session consumes model usage whether or not anyone speaks, and it never ends automatically. A forgotten session keeps costing money. This is an accepted tradeoff.
- **Visibility.** Because OpenDive is always watching during a session, it must always be obvious that a session is running.
