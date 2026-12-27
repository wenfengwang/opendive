"""Gives each recorded session on the Ubuntu desktop its own order of the icons on the bar at the left, without recording it again.

    python -m moved_icons move  LIST NEW_LIST --icons icons.npz [--fills fills.npz] [--pool OTHER_LIST ...]
    python -m moved_icons check LIST NEW_LIST --icons icons.npz

`move` writes the same sessions in the same order. In a session that shows the bar, some icons that it doesn't need are gone, some of other programs are new, and all of them are in another order. A click on an icon moves with it, and so does its name if the pointer rests on it. Nothing else changes. A session that can't be changed stays as it is, and so does one that was recorded with an order of its own (`dock` in its info). `NEW_LIST` with the ending `.icons.jsonl` says for each session what was drawn, or why it stays.

What lies under the name of an icon comes from another picture of the session, or from a picture of another session that is the same all around it. For that, LIST and the lists after `--pool` are searched, and what was found stays in `--fills` for the next time.

`check` reads both lists again. Each click has to hit the same icon as before, and nothing but the bar and the names beside it may be different.

`icons.npz` isn't in this repository, because the icons belong to the programs. It holds `bg`, the empty bar with 1080×70 pixels, and for each of the `names` one of the `icons`: what a cell of 68×70 pixels with this icon adds to the empty bar.
"""
