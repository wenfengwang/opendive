"""Where a pointer target went between the frame a command was decided from and the newest frames.

`follow` looks for the patch around the target of the older frame in a newer one (sum of squared differences over a
search window, on grey half-resolution images) and gives its displacement in full-resolution pixels: (0, 0) when the
patch did not change, None when the patch is flat or is nowhere in the window (covered, closed, redrawn).
`aim` follows the target into the newest frames and moves the point with it; when the last three frames agree on a
steady velocity it also moves it on by that velocity for `ahead` seconds, the time until the input lands. It works on the
part of each frame the search can reach, so a click costs a few milliseconds whatever the screen size.
"""

import numpy as np

SCALE = 2
GREY = np.array([0.299, 0.587, 0.114], np.float32)


def grey(rgb: np.ndarray) -> np.ndarray:
    return rgb[::SCALE, ::SCALE, :3].astype(np.float32) @ GREY


def _window_ssd(region: np.ndarray, patch: np.ndarray) -> np.ndarray:
    ph, pw = patch.shape
    rh, rw = region.shape
    shape = (rh + ph, rw + pw)
    corr = np.fft.irfft2(np.fft.rfft2(region, shape) * np.conj(np.fft.rfft2(patch, shape)), shape)[: rh - ph + 1, : rw - pw + 1]
    squares = np.pad(np.square(region), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    sums = squares[ph:, pw:] - squares[:-ph, pw:] - squares[ph:, :-pw] + squares[:-ph, :-pw]
    return sums - 2 * corr + float(np.square(patch).sum())


def follow(before: np.ndarray, after: np.ndarray, x: float, y: float, *, half: tuple[int, int] = (48, 24), reach: int = 160,
           still: float = 6.0, flat: float = 6.0, ratio: float = 0.2) -> tuple[float, float] | None:
    """`before`, `after`: frames from `grey`; `x`, `y`, `half` (the patch's half width and height) and `reach` in full-resolution pixels.
    The patch counts as unchanged when its RMS difference is under `still` grey levels, as flat when its deviation is under `flat`;
    a match elsewhere must leave under `ratio` of the mean squared difference of the unchanged place and under 4 `still`²."""
    height, width = before.shape
    hw, hh, r = half[0] // SCALE, half[1] // SCALE, reach // SCALE
    cx, cy = int(round(x / SCALE)), int(round(y / SCALE))
    x0, y0, x1, y1 = max(0, cx - hw), max(0, cy - hh), min(width, cx + hw), min(height, cy + hh)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    patch = before[y0:y1, x0:x1]
    if float(patch.std()) < flat:
        return None
    here = float(np.mean(np.square(after[y0:y1, x0:x1] - patch)))
    if here < still**2:
        return 0.0, 0.0
    sx0, sy0, sx1, sy1 = max(0, x0 - r), max(0, y0 - r), min(width, x1 + r), min(height, y1 + r)
    ssd = _window_ssd(after[sy0:sy1, sx0:sx1], patch) / patch.size
    iy, ix = np.unravel_index(int(np.argmin(ssd)), ssd.shape)
    best = float(ssd[iy, ix])
    if best > ratio * here or best > 4 * still**2:
        return None
    return float((sx0 + ix - x0) * SCALE), float((sy0 + iy - y0) * SCALE)


def aim(before: np.ndarray, frames: list[tuple[np.ndarray, float]], x: float, y: float, ahead: float, *, half: tuple[int, int] = (48, 24),
        reach: int = 160, max_speed: float = 1500.0, agree: float = 0.35) -> tuple[float, float] | None:
    """Where to point at `ahead` seconds after the newest of `frames` (RGB frames of the size of `before` with their capture times, oldest
    first, all newer than `before`), or None when the target cannot be followed into the newest frame."""
    if not frames:
        return None
    height, width = before.shape[:2]
    x0, y0 = max(0, int(x) - half[0] - reach) & ~1, max(0, int(y) - half[1] - reach) & ~1
    x1, y1 = min(width, int(x) + half[0] + reach), min(height, int(y) + half[1] + reach)
    cut = lambda rgb: grey(rgb[y0:y1, x0:x1])
    old = cut(before)
    moved = [follow(old, cut(frame), x - x0, y - y0, half=half, reach=reach) for frame, _ in frames[-3:]]
    if moved[-1] is None:
        return None
    dx, dy = moved[-1]
    times = [t for _, t in frames[-3:]]
    if len(moved) == 3 and None not in moved and times[1] > times[0] and times[2] > times[1]:
        v1 = np.subtract(moved[1], moved[0]) / (times[1] - times[0])
        v2 = np.subtract(moved[2], moved[1]) / (times[2] - times[1])
        speed = float(np.hypot(*v2))
        if 0 < speed <= max_speed and float(np.hypot(*(v2 - v1))) <= agree * speed:
            dx, dy = dx + v2[0] * ahead, dy + v2[1] * ahead
    return x + dx, y + dy
