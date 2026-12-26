import hashlib
from pathlib import Path

MODEL_ID = "openbmb/MiniCPM-o-4_5"
REVISION = "fb09628e98b1f55d8d5b863e0eccfcdd11bff499"
RESAMPLER = "resampler.safetensors"


def load_base(model_path: str | Path = MODEL_ID, *, device: str = "cuda"):
    """Shared by training and inference. A local path must contain trusted model code and weights."""
    import torch
    from transformers import AutoModel, AutoProcessor

    path = str(model_path)
    if path != MODEL_ID and not Path(path).is_dir():
        raise ValueError(f"expected {MODEL_ID} or a local weights directory, got {path}")
    revision = REVISION if path == MODEL_ID else None
    model = AutoModel.from_pretrained(
        path, revision=revision, trust_remote_code=True, use_safetensors=True,
        init_tts=False, attn_implementation="sdpa", torch_dtype=torch.bfloat16,
    ).eval().to(device)
    processor = AutoProcessor.from_pretrained(path, revision=revision, trust_remote_code=True)
    model.prepare_processor(processor=processor)
    return model, processor


def use_resampler(model, adapter: Path) -> str | None:
    """Puts in the resampler that was trained together with the LoRA in this folder, and returns the SHA-256 of its file. If there is none, the one of the base model stays."""
    from safetensors.torch import load

    if not (path := adapter / RESAMPLER).exists():
        return None
    weights = path.read_bytes()
    model.resampler.load_state_dict(load(weights))
    return hashlib.sha256(weights).hexdigest()
