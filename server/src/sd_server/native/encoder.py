"""The picture and sound encoders of the base model, run on many sessions at once.

The vectors are the ones the base model's live session computes second by second, up to rounding.
"""

from collections.abc import Sequence
from functools import cache, partial
from pathlib import Path

import numpy as np
from PIL import Image

PATCH = 14
LEAD = 560  # the live session puts this many zero samples before the recording
MEL_FRAMES = 104  # one second and the overlap for its convolutions. The first second has 102
SECOND = 50  # positions of one second in the sound encoder, before pooling
MEMORY = 29  # after this many seconds the sound encoder forgets everything and starts again
VIEWS_AT_ONCE = 64


def enlarged(size: tuple[int, int], image_processor, tiles: int) -> tuple[int, int]:
    """The size at which a screen is cut: its own, unless that gives a single row of tiles. Then it is the smallest multiple that gives two rows or more.

    A model that has learned from two rows clicks at half the height when it sees only one. A strip that has one row even at four times its size stays as it is.
    """
    for factor in range(1, 5):
        larger = (factor * size[0], factor * size[1])
        grid = image_processor.get_sliced_grid(larger, tiles)
        if grid is None or grid[1] > 1:
            return larger
    return size


def enlarge(screen: Image.Image, image_processor, tiles: int) -> Image.Image:
    return screen.resize(enlarged(screen.size, image_processor, tiles), Image.Resampling.BICUBIC)


def cut(picture: Path, image_processor, max_views: int) -> tuple[tuple[np.ndarray, ...], ...]:
    """The views of a Unit. Each view is an array of patches: (rows, columns, 14, 14, 3)."""
    most = max(1, max_views - 1)
    with Image.open(picture) as image:
        overview, tiles, _ = image_processor.slice_image(enlarge(image.convert("RGB"), image_processor, most), most)
    return tuple(tuple(np.asarray(view).reshape(view.height // PATCH, PATCH, view.width // PATCH, PATCH, 3).swapaxes(1, 2) for view in row)
                 for row in ([overview], *tiles))


def outline(picture: Path, image_processor, max_views: int) -> tuple[tuple[tuple[Path, int, int], ...], ...]:
    """In place of each view that cut() gives, where it is found there: the picture, the row and the place in the row. Only the size of the picture is read."""
    most = max(1, max_views - 1)
    with Image.open(picture) as image:
        columns, rows = image_processor.get_sliced_grid(enlarged(image.size, image_processor, most), most) or (0, 0)
    return tuple(tuple((picture, row, column) for column in range(columns if row else 1)) for row in range(rows + 1))


def spectrogram(sound: np.ndarray, processor) -> np.ndarray:
    """(seconds, 80, 104) for (seconds, 16000) samples. Each second is scaled by what was heard up to then."""
    processor.set_streaming_mode(mode="exact", chunk_ms=1000, first_chunk_ms=1035, cnn_redundancy_ms=20,
                                 enable_sliding_window=True, slide_trigger_seconds=30.0, slide_stride_seconds=10.0)
    processor.reset_streaming()
    samples = np.concatenate([np.zeros(LEAD, np.float32), sound.reshape(-1)])
    out, start = np.zeros((len(sound), 80, MEL_FRAMES), np.float32), 0
    for k in range(len(sound)):
        end = start + processor.get_streaming_chunk_size()
        mel, _ = processor.process_audio_streaming(samples[start:end])
        out[k, :, :mel.shape[-1]] = mel[0]
        start = end
    return out


@cache
def places(rows: int, columns: int, side: int, device):
    """Where the patches of a view are in the encoder's table of positions, which has this many rows and columns. The base model's code works this out again for every view."""
    import torch

    edges = torch.arange(1 / side, 1.0, 1 / side)
    row, column = (torch.bucketize(torch.arange(0, 1 - 1e-6, 1 / torch.tensor(n)), edges, right=True) for n in (rows, columns))
    return (row[:, None] * side + column).flatten().to(device)


def resample(resampler, x, rows: int, columns: int):
    """Turns what the encoder has made of each view into 64 vectors."""
    query = resampler.ln_q(resampler.query)[:, None]
    x = resampler.ln_kv(resampler.kv_proj(x)).transpose(0, 1)
    where = resampler.pos_embed[:rows, :columns].flatten(0, 1)[:, None].to(x.dtype)
    x = resampler.attn(query.expand(-1, x.shape[1], -1), x + where, x, need_weights=False)[0].transpose(0, 1)
    return resampler.ln_post(x) @ resampler.proj


def encode_pictures(model, patches, sizes):
    """(views, 64, width) for patches of (views, longest view or more, 14, 14, 3). sizes has the rows and columns of each view.

    Views of one size go through together. Then nothing is padded, and the attention needs no mask, which would make PyTorch take a slower way.
    If the resampler learns, it is computed again for the gradient. Otherwise it would keep about 20 times as much as it is given.
    """
    import torch
    from torch.nn.functional import scaled_dot_product_attention
    from torch.utils.checkpoint import checkpoint

    vision, resampler = model.vpm, model.resampler
    table, learns = vision.embeddings, torch.is_grad_enabled() and resampler.query.requires_grad
    last = partial(checkpoint, resample, use_reentrant=False, preserve_rng_state=False) if learns else resample
    resampler._adjust_pos_cache(sizes, patches.device)
    out = resampler.query.new_empty(len(sizes), *resampler.query.shape)
    kinds, kind = sizes.unique(dim=0, return_inverse=True)
    for number, (rows, columns) in enumerate(kinds.tolist()):
        for some in (kind == number).nonzero()[:, 0].split(VIEWS_AT_ONCE):
            pixels = patches[some, :rows * columns].permute(0, 4, 2, 1, 3).flatten(3)
            pixels = ((pixels.float() / 255 - 0.5) / 0.5).to(vision.dtype)
            x = table.patch_embedding(pixels).flatten(2).transpose(1, 2) + table.position_embedding(places(rows, columns, table.num_patches_per_side, pixels.device))
            for layer in vision.encoder.layers:
                attention, y = layer.self_attn, layer.layer_norm1(x)
                q, k, v = (project(y).unflatten(-1, (attention.num_heads, -1)).transpose(1, 2)
                           for project in (attention.q_proj, attention.k_proj, attention.v_proj))
                x = x + attention.out_proj(scaled_dot_product_attention(q, k, v).transpose(1, 2).flatten(2))
                x = x + layer.mlp(layer.layer_norm2(x))
            out[some] = last(resampler, vision.post_layernorm(x), rows, columns)
    return out


def encode_sound(model, mel, seconds: Sequence[int]):
    """(all seconds, 10, width) for mel of (all seconds, 80, 104). seconds has the length of each session, in order."""
    import torch
    from torch.nn.functional import gelu

    encoder, device = model.apm, mel.device
    x = gelu(encoder.conv2(gelu(encoder.conv1(mel.to(encoder.dtype)))))
    first = torch.tensor([k == 0 for n in seconds for k in range(n)], device=device)
    x = torch.where(first[:, None, None], x[..., :SECOND], x[..., 1:SECOND + 1]).transpose(1, 2)

    place = torch.tensor([k % MEMORY for n in seconds for k in range(n)], device=device)
    row = (place == 0).cumsum(0) - 1
    rows = x.new_zeros(int(row[-1]) + 1, int(place.max()) + 1, *x.shape[1:])
    rows[row, place] = x
    x = rows.flatten(1, 2)
    x = x + encoder.embed_positions.weight[:x.shape[1]]
    second = torch.arange(x.shape[1], device=device) // SECOND
    mask = (second[:, None] >= second)[None, None]
    for layer in encoder.layers:
        x = layer(x, mask, layer_head_mask=None)[0]
    x = model.audio_projection_layer(encoder.layer_norm(x))
    x = model.audio_avg_pooler(x.transpose(1, 2)).transpose(1, 2)
    return x.unflatten(1, (rows.shape[1], -1))[row, place]
