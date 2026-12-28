"""Gives each recorded session on the Ubuntu desktop its own order of the icons on the bar at the left, and lets some programs seem to be running that it has nothing to do with, without recording it again.

    python -m moved_icons move  LIST NEW_LIST --icons icons.npz [--fills fills.npz] [--pool OTHER_LIST ...]
    python -m moved_icons check LIST NEW_LIST --icons icons.npz

`move` writes the same sessions in the same order. In a session that shows the bar, some icons that it doesn't need are gone, some of other programs are new, and all of them are in another order. The programs after the line that run from the beginning change places too. A click on an icon moves with it, and so does its name if the pointer rests on it.

In a recording, only the programs that it needs are running. So a click on the one that has a dot and isn't in front would always be right, and nobody would have to look at the icon. That's why up to three other icons get a dot too, the same ones in all pictures of the session. A program never gets one if it could be right as well: if the session uses it, if it opens the same things as a program that the session uses, or if somebody mentions what it's for. If the user doesn't say what kind of program to go to, only the star map, the globe and the program for physics experiments can get one, because hardly any request fits them. If something has to be looked up, it could also be in a mail or on a page, so the mail program and the browser don't get one. There are no new dots if it isn't clear what a request is about or if it means other open windows, if the session looks at all running programs at once, or if its dots have another color than the usual one.

Nothing else changes. A session that can't be changed stays as it is. One that was recorded with an order of its own (`dock` in its info) keeps it, and gets only the dots and another order after the line. `NEW_LIST` with the ending `.icons.jsonl` says for each session what was drawn, or why it stays.

What lies under the name of an icon comes from another picture of the session, or from a picture of another session that is the same all around it. For that, LIST and the lists after `--pool` are searched, and what was found stays in `--fills` for the next time.

`check` reads both lists again. Each click has to hit the same place on the same icon as before, and never one that only seems to be running. Every picture has to show the icons and dots that were drawn, and nothing but the bar and the names beside it may be different.

`icons.npz` isn't in this repository, because the icons belong to the programs. It holds `bg`, the empty bar with 1080×70 pixels, and for each of the `names` one of the `icons`: what a cell of 68×70 pixels with this icon adds to the empty bar.
"""
