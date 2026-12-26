import os
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from sd_server.native.encoder import cut, enlarge

torch = pytest.importorskip("torch")

from sd_server.native.screens import Memory, Tiler  # noqa: E402

MODEL = os.environ.get("SD_MINICPM_MODEL")


def noise(size):
    return Image.fromarray(np.random.default_rng(0).integers(0, 256, (size[1], size[0], 3), np.uint8))


@pytest.mark.parametrize("before, after", [
    ((1920, 1080), (602, 336)),
    ((1920, 1080), (1792, 1008)),
    ((300, 200), (546, 364)),
    ((960, 540), (1920, 1080)),
    ((333, 777), (333, 448)),
    ((448, 448), (448, 448)),
])
def test_a_picture_is_scaled_as_in_pillow(before, after):
    rules, picture = SimpleNamespace(mean=np.full(3, 0.5), std=np.full(3, 0.5), patch_size=14), noise(before)
    scaled = Tiler(rules, "cpu").resize(torch.from_numpy(np.array(picture)), after)
    assert np.array_equal(scaled.numpy(), np.asarray(picture.resize(after, Image.Resampling.BICUBIC)))


def test_only_views_that_changed_are_encoded_again():
    memory, encoded = Memory(), []

    def encode(views, shapes):
        assert shapes.tolist() == [[1, view.shape[2]] for view in views]
        encoded.append([int(view[0, 0, 0]) for view in views])
        return torch.cat([torch.full((2, 4), float(view[0, 0, 0])) for view in views])

    def see(*views):
        vectors = memory([torch.full((3, 2, width), value) for value, width in views], torch.tensor([[1, width] for _, width in views]), encode)
        assert vectors[::2, 0].tolist() == [value for value, _ in views]

    see((1, 4), (2, 6), (3, 6))
    see((9, 4), (2, 6), (4, 6))
    see((9, 4), (2, 6), (4, 6))
    see((9, 4), (2, 4))
    see((9, 4), (2, 4), (5, 6))
    assert encoded == [[1, 2, 3], [9, 4], [2], [5]]


@pytest.mark.gpu
@pytest.mark.skipif(not MODEL, reason="SD_MINICPM_MODEL is not set")
@pytest.mark.parametrize("tiles", [1, 8])
@pytest.mark.parametrize("size", [(1920, 1080), (1280, 720), (1080, 1920), (3024, 1964), (960, 540), (1152, 648), (440, 440), (300, 200)])
def test_a_screen_is_cut_as_in_the_official_program(tmp_path, size, tiles):
    from transformers import AutoProcessor

    processor, screen = AutoProcessor.from_pretrained(MODEL, trust_remote_code=True), noise(size)
    screen.save(tmp_path / "screen.png")
    tiler = Tiler(processor.image_processor, "cuda")
    official = processor.process_image([enlarge(screen, processor.image_processor, tiles)], max_slice_nums=tiles)
    values, shapes = tiler(size, screen.tobytes(), tiles)
    assert len(values) == len(official["pixel_values"][0])
    assert all(torch.equal(mine.cpu(), theirs) for mine, theirs in zip(values, official["pixel_values"][0]))
    assert torch.equal(shapes, official["tgt_sizes"][0].cpu())
    assert tiler.rows(size, tiles) == [len(row) for row in cut(tmp_path / "screen.png", processor.image_processor, tiles + 1)]
