import numpy as np
import pytest

from sd_server.track import aim, follow, grey


def screen(button_x: float, button_y: float = 300, seed: int = 1) -> np.ndarray:
    """A 1280x720 page: light background with faint noise, a textured 150x50 button at (button_x, button_y) (its top left)."""
    rng = np.random.default_rng(seed)
    image = np.full((720, 1280, 3), 235, np.uint8) + rng.integers(0, 3, (720, 1280, 1), dtype=np.uint8)
    x, y = int(round(button_x)), int(round(button_y))
    image[y:y + 50, x:x + 150] = (40, 90, 200)
    image[y + 18:y + 32, x + 30:x + 120] = 250
    image[y + 22:y + 28, x + 50:x + 60] = 40
    return image


def test_a_still_target_stays_where_it_was():
    before = grey(screen(400))
    assert follow(before, grey(screen(400, seed=2)), 475, 325) == (0.0, 0.0)


def test_a_moved_target_is_found_with_its_displacement():
    before = grey(screen(400))
    dx, dy = follow(before, grey(screen(484, 300)), 475, 325)
    assert dx == pytest.approx(84, abs=2) and dy == pytest.approx(0, abs=2)
    dx, dy = follow(before, grey(screen(400, 384)), 475, 325)
    assert dx == pytest.approx(0, abs=2) and dy == pytest.approx(84, abs=2)


def test_a_flat_patch_or_a_target_that_is_gone_is_not_followed():
    before = grey(screen(400))
    assert follow(before, grey(screen(400)), 1000, 600) is None
    gone = screen(400)
    gone[300:350, 400:550] = 235
    assert follow(before, grey(gone), 475, 325) is None


def test_a_target_out_of_reach_is_not_followed():
    before = grey(screen(200))
    assert follow(before, grey(screen(600)), 275, 325) is None


def test_aim_follows_into_the_newest_frame_and_leads_a_steady_motion():
    before = screen(400)
    frames = [(screen(400 + 220 * t), t) for t in (0.2, 0.267, 0.333)]
    x, y = aim(before, frames, 475, 325, ahead=0.1)
    assert x == pytest.approx(475 + 220 * 0.333 + 22, abs=4) and y == pytest.approx(325, abs=2)


def test_aim_does_not_lead_a_jump():
    before = screen(400)
    frames = [(screen(400), 0.2), (screen(400), 0.267), (screen(400, 384), 0.333)]
    x, y = aim(before, frames, 475, 325, ahead=0.1)
    assert x == pytest.approx(475, abs=2) and y == pytest.approx(409, abs=2)


def test_aim_gives_up_when_the_newest_frame_lost_the_target():
    before = screen(400)
    gone = screen(400)
    gone[300:350, 400:550] = 235
    assert aim(before, [(screen(420), 0.1), (gone, 0.2)], 475, 325, ahead=0.05) is None


def test_aim_near_the_edge_of_the_screen():
    before = screen(10, 650)
    x, y = aim(before, [(screen(60, 650), 0.1)], 85, 675, ahead=0.0)
    assert x == pytest.approx(135, abs=2) and y == pytest.approx(675, abs=2)
