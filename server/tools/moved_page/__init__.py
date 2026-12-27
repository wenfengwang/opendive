"""Gives each recorded session on our web desktop a larger screen, on which the page stands at another place, without recording it again.

    python -m moved_page move  LIST NEW_LIST
    python -m moved_page check LIST NEW_LIST

`move` writes the same sessions in the same order. Until sessions got a desk of their own (`desktop_sessions/desk.py`), the page always filled the screen above the bar, so a model could learn where a button always is and not what it looks like. In the new list, a session has a screen of up to 1456×819 pixels instead of 1280×720, and the page is somewhere on it. The page itself stays the same, pixel by pixel, and nothing of it is cut off. Around it is the empty desktop. It is dark if any session of the same person shows a dark page before the look is changed in the settings, and otherwise light. The browser and the bar become wider in the middle, where they are empty. Clicks, drags and boxes move along. One session in ten stays as it is, because a page often does fill the screen, and so do all that aren't on the web desktop or have a window of their own already. `NEW_LIST` with the ending `.page.jsonl` says for each session what was drawn, or why it stays.

While the pointer rests on a button of the bar, the name of the program lies over the page. It stays above its button. What it has hidden comes from another picture of the session that is the same all around it. If there is none, the page keeps its place right above the bar, at the left.

`check` reads both lists again. What is around each click has to be the same as before, and nothing but the place of the page may be different.
"""
