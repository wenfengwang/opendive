import wave
from pathlib import Path

import numpy as np

RATE = 16_000


def resample(audio: np.ndarray, rate_in: int, rate_out: int = RATE) -> np.ndarray:
    audio = np.asarray(audio, dtype=np.float32)
    if rate_in == rate_out or not len(audio):
        return audio
    pad = 2048
    padded = np.concatenate([np.zeros(pad, np.float32), audio, np.zeros(pad, np.float32)])
    n_out = int(round(len(padded) * rate_out / rate_in))
    spectrum = np.fft.rfft(padded)
    bins = n_out // 2 + 1
    out_spec = np.zeros(bins, dtype=complex)
    keep = min(bins, len(spectrum))
    out_spec[:keep] = spectrum[:keep]
    out = np.fft.irfft(out_spec, n_out) * (n_out / len(padded))
    cut = int(round(pad * rate_out / rate_in))
    return out[cut : cut + int(round(len(audio) * rate_out / rate_in))].astype(np.float32)


def read_wav(path) -> tuple[np.ndarray, int]:
    with wave.open(path if hasattr(path, "read") else str(path), "rb") as w:
        rate, width, channels = w.getframerate(), w.getsampwidth(), w.getnchannels()
        raw = w.readframes(w.getnframes())
    if width == 2:
        data = np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    elif width == 4:
        data = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648.0
    elif width == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3)
        data = ((b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16)) << 8 >> 8).astype(np.float32) / 8388608.0
    else:
        data = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128) / 128.0
    return data.reshape(-1, channels).mean(axis=1).astype(np.float32), rate


def load(path: str | Path, rate: int = RATE) -> np.ndarray:
    path = Path(path)
    if path.suffix == ".wav":
        try:
            data, sr = read_wav(path)
            return resample(data, sr, rate)
        except wave.Error:
            pass
    import av

    container = av.open(str(path))
    resampler = av.AudioResampler(format="flt", layout="mono", rate=rate)
    chunks = [r.to_ndarray().reshape(-1) for frame in container.decode(audio=0) for r in resampler.resample(frame)]
    container.close()
    return np.concatenate(chunks).astype(np.float32) if chunks else np.zeros(0, np.float32)


def write_wav(path, audio: np.ndarray, rate: int = RATE) -> None:
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2")
    if not hasattr(path, "write"):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        path = str(path)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())


def stretch(audio: np.ndarray, rate: float, sr: int = RATE) -> np.ndarray:
    """WSOLA time-scale change: rate > 1 is faster, pitch unchanged."""
    if abs(rate - 1.0) < 1e-3 or len(audio) < sr // 10:
        return audio.astype(np.float32)
    frame = int(0.04 * sr)
    hop_out = frame // 2
    hop_in = hop_out * rate
    tolerance = int(0.012 * sr)
    window = np.hanning(frame).astype(np.float32)
    padded = np.concatenate([np.zeros(frame + tolerance, np.float32), audio.astype(np.float32), np.zeros(2 * frame + tolerance, np.float32)])
    n_frames = int((len(audio) / rate) / hop_out) + 2
    out = np.zeros(n_frames * hop_out + frame, np.float32)
    norm = np.zeros_like(out)
    prev = frame + tolerance
    for k in range(n_frames):
        nominal = int(frame + tolerance + k * hop_in)
        if k == 0:
            pos = nominal
        else:
            natural = padded[prev + hop_out : prev + hop_out + frame]
            lo, hi = max(0, nominal - tolerance), min(len(padded) - frame, nominal + tolerance)
            if hi <= lo or len(natural) < frame:
                pos = min(nominal, len(padded) - frame)
            else:
                region = padded[lo : hi + frame]
                corr = np.correlate(region, natural, mode="valid")
                pos = lo + int(np.argmax(corr))
        seg = padded[pos : pos + frame]
        if len(seg) < frame:
            break
        out[k * hop_out : k * hop_out + frame] += seg * window
        norm[k * hop_out : k * hop_out + frame] += window
        prev = pos
    out = out / np.maximum(norm, 1e-3)
    return out[: int(round(len(audio) / rate))].astype(np.float32)
