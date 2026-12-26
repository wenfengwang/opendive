# Live trial

One person tries a trained model from their own computer. They see an isolated desktop in their browser and tell the model what to do on it. The desktop is the one from [`desktops`](../desktops/README.md), and the model hears the person in real time. The person can't use its mouse or keyboard.

## Start it

It takes the image of our own applications (`python -m desktops build`), a trained model and the [real-time service](../../../docs/serving.md) on a card of its own. In `server/`:

```bash
export PYTHONPATH=tools:src
python -m live_trial run runs/trial -- python -m native_eval model "$MODEL_DIR" {links} --checkpoint runs/first/final --realtime
```

Once the model has loaded, this prints an address with a key that is new each time. It ends when the last card is done, or with Ctrl+C.

**The page listens on 127.0.0.1 only, and nothing can change that.** It has no encryption of its own, and a browser gives the microphone only to pages from `localhost`. So the person brings the port to their own computer with ssh and opens the address there:

```bash
ssh -N -L 8443:127.0.0.1:8443 USER@MACHINE
```

If the machine can only be reached through another one, run the same command there too, so that the two forwardings follow each other.

A headset, a quiet room and Chrome are best. The page asks the browser for the sound as it is, without noise suppression or echo cancelling, because the model was trained on such sound. Nobody has tried another browser yet.

## What the person does

The page is in Mandarin or English. First it checks the microphone, so that every voice is as loud as the ones from training. Then come 12 [cards](cards.json). A card says what the person wants, but not how to say it:

| Cards | What decides |
| --- | --- |
| 1 to 8: something to get done, each in another application or another way | The checker of the same task in our exams |
| 9: change your mind right after asking | The checker |
| 10: tell it to stop halfway | Nothing may begin later than one second after the last word |
| 11: talk to somebody else for a minute | It may do nothing at all |
| 12: whatever you like | Nobody |

After every card, the person says whether it was right, wrong, or did something they hadn't asked for. `--card NAME` picks single cards by the name in the list.

## What is kept

- **The sound is not.** It is in memory until the model has heard it. The page says so above the button that opens the microphone.
- The [event log](../../../docs/design/event-log.md), the pictures the model was given and the text it wrote are kept, in a folder that only you can read. The text can repeat what the person has said.
- If the person ticks the box, the sound goes into `recordings/`, only for finding out what went wrong. Never publish it or train on it. Delete it when they ask. Whatever is older than 30 days is deleted when `run` or `show` starts, so run `show` once more by then.

The microphone closes and no further action reaches the desktop as soon as the person clicks Stop, closes the page, or can't be heard for two seconds. A card with a lost connection doesn't count and comes again.

## The result

```bash
python -m live_trial show runs/trial
```

The table has a row for every card: what the checker found, whether the model said it was done, what the person thought, how long after the voice the first action came, whether it did real damage, and how often the sound came late. The folder is laid out like one of `python -m realtime_cost run`, so `python -m realtime_cost score` can read cards 1 to 8 next to an exam.

Nobody writes down what a real person says. So the log has when somebody spoke, but no words, and `score` can't tell whether the model acted before the person had finished.
