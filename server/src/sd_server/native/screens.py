"""Cuts a screen into the overview and tiles that the model sees, on the graphics card. Every value is the same as from encoder.cut."""

import math
from collections.abc import Callable
from functools import lru_cache
from typing import Any

import numpy as np
import torch

from .encoder import enlarged

PRECISION = 22


def bicubic(x: np.ndarray) -> np.ndarray:
    x = np.abs(x)
    return np.where(x < 1, (1.5 * x - 2.5) * x * x + 1, np.where(x < 2, (((x - 5) * x + 8) * x - 4) * -0.5, 0.0))


@lru_cache(64)
def kernel(before: int, after: int) -> tuple[np.ndarray, np.ndarray]:
    """What Pillow's bicubic resize multiplies: for each new pixel the old ones, and their weights as whole numbers."""
    scale = before / after
    stretch = max(scale, 1.0)
    center = (np.arange(after) + 0.5) * scale
    first = np.maximum((center - 2 * stretch + 0.5).astype(np.int64), 0)
    last = np.minimum((center + 2 * stretch + 0.5).astype(np.int64), before)
    pixels = first[:, None] + np.arange((last - first).max())
    weights = np.where(pixels < last[:, None], bicubic((pixels - center[:, None] + 0.5) * (1.0 / stretch)), 0.0)
    total = np.zeros(after)
    for column in weights.T:
        total += column
    whole = weights / total[:, None] * (1 << PRECISION)
    return np.minimum(pixels, before - 1), np.trunc(whole + np.where(whole < 0, -0.5, 0.5)).astype(np.int32)


class Tiler:
    def __init__(self, processor: Any, device: str):
        self.processor, self.device = processor, device
        values = (np.arange(256, dtype=np.uint8).astype(np.float32) / 255 - processor.mean.astype(np.float32)[0]) / processor.std.astype(np.float32)[0]
        self.values = torch.from_numpy(values).to(device)

    def resize(self, picture: torch.Tensor, size: tuple[int, int]) -> torch.Tensor:
        """picture is height x width x 3 bytes, as Pillow keeps it: first the width changes, then the height, and both round to bytes."""
        for axis, after in ((1, size[0]), (0, size[1])):
            if picture.shape[axis] != after:
                pixels, weights = (torch.from_numpy(part).to(self.device) for part in kernel(picture.shape[axis], after))
                shape = (1, *pixels.shape, 1) if axis else (*pixels.shape, 1, 1)
                old = picture.index_select(axis, pixels.flatten()).unflatten(axis, pixels.shape).int()
                total = (old * weights.view(shape)).sum(axis + 1, dtype=torch.int32)
                picture = (total + (1 << PRECISION - 1) >> PRECISION).clamp(0, 255).byte()
        return picture

    def rows(self, size: tuple[int, int], tiles: int) -> list[int]:
        """How many views each row of a Unit has."""
        columns, lines = self.processor.get_sliced_grid(enlarged(size, self.processor, tiles), tiles) or (0, 0)
        return [1] + [columns] * lines

    def __call__(self, size: tuple[int, int], pixels: bytes, tiles: int) -> tuple[list[torch.Tensor], torch.Tensor]:
        rules, patch = self.processor, self.processor.patch_size
        screen = torch.frombuffer(bytearray(pixels), dtype=torch.uint8).to(self.device).view(size[1], size[0], 3)
        size = enlarged(size, rules, tiles)
        screen, grid = self.resize(screen, size), rules.get_sliced_grid(size, tiles)
        small = rules.find_best_resize(size, rules.scale_resolution, patch, allow_upscale=grid is None)
        views = [self.resize(screen, small)]
        if grid:
            large = self.resize(screen, rules.get_refine_size(size, grid, rules.scale_resolution, patch, allow_upscale=True))
            views += [tile for row in large.chunk(grid[1], 0) for tile in row.chunk(grid[0], 1)]
        shapes = [(view.shape[0] // patch, view.shape[1] // patch) for view in views]
        parts = [
            self.values[view.int()].view(rows, patch, columns, patch, 3).permute(4, 1, 0, 2, 3).reshape(3, patch, -1)
            for view, (rows, columns) in zip(views, shapes, strict=True)
        ]
        return parts, torch.tensor(shapes)


class Memory:
    """Keeps the vectors of the last screen. On a desktop, about half of the views of the next one are the same."""

    def __init__(self) -> None:
        self.views: list[torch.Tensor] = []
        self.vectors: list[torch.Tensor] = []

    def __call__(self, views: list[torch.Tensor], shapes: torch.Tensor, encode: Callable[[list[torch.Tensor], torch.Tensor], torch.Tensor]) -> torch.Tensor:
        new = [k for k, view in enumerate(views) if k >= len(self.views) or not torch.equal(view, self.views[k])]
        vectors = [*self.vectors, *[None] * len(views)][:len(views)]
        if new:
            for k, part in zip(new, encode([views[k] for k in new], shapes[new]).chunk(len(new)), strict=True):
                vectors[k] = part
        self.views, self.vectors = views, vectors
        return torch.cat(vectors)
