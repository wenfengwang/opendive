from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from public_data.sessions import Grid

from sd_server.native.encoder import cut, enlarged, outline
from sd_server.native.stream import Stream


@pytest.mark.parametrize("size", [(1920, 1080), (1280, 720), (1366, 768), (1024, 768), (1080, 1920), (960, 1080), (440, 440)])
def test_most_screens_are_cut_as_they_are(size):
    assert enlarged(size, Grid, 8) == size


@pytest.mark.parametrize("size, factor", [((960, 540), 2), ((1024, 576), 2), ((1152, 648), 2), ((640, 360), 2), ((720, 280), 3)])
def test_a_screen_with_a_single_row_of_tiles_is_enlarged_until_it_has_two(size, factor):
    assert Grid.get_sliced_grid(size, 8)[1] == 1
    assert enlarged(size, Grid, 8) == (factor * size[0], factor * size[1])


def test_a_strip_that_never_has_two_rows_stays_as_it_is():
    assert enlarged((1600, 300), Grid, 8) == (1600, 300)


def test_a_screen_without_tiles_stays_as_it_is():
    assert enlarged((960, 540), Grid, 1) == (960, 540)


class Processor(Grid):
    def slice_image(self, image, tiles):
        self.cut = image
        return Image.new("RGB", (14, 14)), [], None


@pytest.mark.parametrize("size, larger, rows", [((1280, 720), (1280, 720), [1, 3, 3]), ((960, 540), (1920, 1080), [1, 4, 4])])
def test_training_and_the_live_engine_cut_the_same_picture(tmp_path, size, larger, rows):
    screen, processor = Image.fromarray(np.random.default_rng(0).integers(0, 256, (size[1], size[0], 3), np.uint8)), Processor()
    screen.save(tmp_path / "screen.png")
    cut(tmp_path / "screen.png", processor, 9)
    views = Stream.views(SimpleNamespace(processor=SimpleNamespace(image_processor=processor), tiles=8), screen)
    assert [len(row) for row in views] == rows
    expected = np.asarray(screen if size == larger else screen.resize(larger, Image.Resampling.BICUBIC))
    assert all(np.array_equal(picture, expected) for picture in (processor.cut, *(view for row in views for view in row)))


class Tiles(Grid):
    def slice_image(self, image, tiles):
        columns, rows = self.get_sliced_grid(image.size, tiles) or (0, 0)
        return Image.new("RGB", (14, 14)), [[Image.new("RGB", (14, 14))] * columns] * rows, None


@pytest.mark.parametrize("most", [1, 9])
@pytest.mark.parametrize("size, views", [((1280, 720), 7), ((960, 540), 9), ((1080, 1920), 9), ((1600, 300), 5), ((440, 440), 1)])
def test_an_outline_names_every_view_without_cutting_the_picture(tmp_path, size, views, most):
    picture = tmp_path / "screen.png"
    Image.new("RGB", size).save(picture)
    names = outline(picture, Tiles(), most)
    assert names == tuple(tuple((picture, row, column) for column in range(len(line))) for row, line in enumerate(cut(picture, Tiles(), most)))
    assert sum(map(len, names)) == (views if most > 1 else 1)
