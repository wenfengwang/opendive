"""Offline acoustic features from a caller-verified VoxtralRealtime frontend and encoder.

Pass only new mono float32 PCM at 16 kHz, e.g. stream.push(step.audio). No model
loading, processor prefill, decoding or end padding. The first complete pair of
centered frames needs 360 samples, then 320 per row. These are input cutoffs,
not packet sizes, runtime measurements or evidence of speech understanding.
"""

from dataclasses import dataclass

import numpy as np

_RATE = 16_000
_HOP = 160
_WINDOW = 400
_STRIDE = 2 * _HOP
_FIRST = _HOP + _WINDOW // 2
_BLOCK = 128


def _positions(samples: int) -> int:
    return max(0, 1 + (samples - _FIRST) // _STRIDE)


def _cutoff(positions: int) -> int:
    return _FIRST + (positions - 1) * _STRIDE if positions else 0


@dataclass(frozen=True)
class AcousticBatch:
    """New rows [positions, hidden] as CPU float32 and the cumulative coverage after this push."""

    states: np.ndarray
    covered_samples: int
    held_samples: int

    @property
    def sample_ends(self) -> range:
        """Exclusive sample count required for each new row, from the start of the recording."""
        stop = self.covered_samples + _STRIDE
        return range(stop - len(self.states) * _STRIDE, stop, _STRIDE)


class VoxtralStream:
    """One serial stream per recording. Incomplete pairs wait for more PCM, even at EOF."""

    def __init__(self, feature_extractor, encoder):
        f, config = feature_extractor, encoder.config
        if (f.sampling_rate, f.hop_length, f.n_fft, f.win_length, f.feature_size) != (_RATE, _HOP, _WINDOW, _WINDOW, 128):
            raise ValueError('expected the VoxtralRealtime 16 kHz frontend')
        if f.global_log_mel_max is None or not np.isfinite(f.global_log_mel_max):
            raise ValueError('a fixed log-mel reference is required for prefix stability')
        if (config.model_type != 'voxtral_realtime_encoder' or config.num_mel_bins != f.feature_size
                or config.sliding_window != 750 or encoder.training):
            raise ValueError('expected a VoxtralRealtime acoustic encoder in evaluation mode')
        self._frontend = f
        self._encoder = encoder
        self._pcm = np.empty(0, np.float32)
        self._received = 0
        self._kv = self._padding = None
        self._failed = False

    def push(self, pcm: np.ndarray) -> AcousticBatch:
        """An empty push reports coverage without advancing either cache. Never flush a partial row."""
        if self._failed:
            raise RuntimeError('discard this stream after an encoding failure')
        if not isinstance(pcm, np.ndarray) or pcm.ndim != 1 or pcm.dtype != np.float32 or not np.isfinite(pcm).all():
            raise ValueError('expected finite mono float32 PCM')

        received = self._received + len(pcm)
        first, stop = _positions(self._received), _positions(received)
        states = np.empty((stop - first, self._encoder.config.hidden_size), np.float32)
        consumed = 0
        # Both caches mutate in place. A failed block cannot safely be retried on this stream.
        self._failed = True
        for start in range(first, stop, _BLOCK):
            end = min(stop, start + _BLOCK)
            cutoff = _cutoff(end) - self._received
            wave = np.concatenate((self._pcm, pcm[consumed:cutoff]))
            states[start - first:end - first] = self._encode(wave, start, end)
            # Recompute two hop-aligned frames so no retained window touches a synthetic left edge.
            self._pcm = wave[-_FIRST:]
            consumed = cutoff
        self._pcm = np.concatenate((self._pcm, pcm[consumed:]))
        self._received = received
        self._failed = False
        covered = _cutoff(stop)
        return AcousticBatch(states, covered, received - covered)

    def _encode(self, wave, start, end):
        import torch

        skip = 2 if start else 0
        with torch.inference_mode():
            mel = self._frontend(wave, sampling_rate=_RATE, center=True, padding=False,
                                 truncation=False, return_tensors='pt').input_features
            if mel.shape != (1, 128, skip + 2 * (end - start)):
                raise RuntimeError('unexpected number of centered mel frames')
            x = mel[..., skip:].contiguous().to(device=self._encoder.device, dtype=self._encoder.dtype)
            out = self._encoder(input_features=x, use_cache=True, use_padding_cache=True, return_dict=True,
                                past_key_values=self._kv, padding_cache=self._padding)
            self._kv, self._padding = out.past_key_values, out.padding_cache
            if self._padding is None or self._kv is None or self._kv.get_seq_length() != end:
                raise RuntimeError('missing or misaligned acoustic history')
            y = out.last_hidden_state
            if y.shape != (1, end - start, self._encoder.config.hidden_size):
                raise RuntimeError('unexpected acoustic output shape')
            rows = y[0].float().cpu().numpy()
            if not np.isfinite(rows).all():
                raise RuntimeError('non-finite acoustic output')
            return rows
