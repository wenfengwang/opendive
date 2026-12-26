import hashlib
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from sd_server.native.base import MODEL_ID, RESAMPLER, REVISION, load_base, use_resampler


def test_load_base_pins_code_and_weights_and_disables_tts(monkeypatch, tmp_path):
    hf = MagicMock()
    monkeypatch.setitem(sys.modules, "transformers", hf)
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(bfloat16="bf16"))
    for path, revision in ((MODEL_ID, REVISION), (tmp_path, None)):
        model, processor = load_base(path, device="cuda:1")
        hf.AutoModel.from_pretrained.assert_called_with(
            str(path), revision=revision, trust_remote_code=True, use_safetensors=True,
            init_tts=False, attn_implementation="sdpa", torch_dtype="bf16",
        )
        hf.AutoProcessor.from_pretrained.assert_called_with(str(path), revision=revision, trust_remote_code=True)
        model.prepare_processor.assert_called_with(processor=processor)
        hf.AutoModel.from_pretrained.return_value.eval.return_value.to.assert_called_with("cuda:1")
    with pytest.raises(ValueError):
        load_base("untrusted/other")


def test_a_checkpoint_can_bring_its_own_resampler(tmp_path):
    torch = pytest.importorskip("torch")
    from safetensors.torch import save_file

    model, trained = (SimpleNamespace(resampler=torch.nn.Linear(2, 3)) for _ in range(2))
    before = model.resampler.weight.clone()
    assert use_resampler(model, tmp_path) is None
    assert model.resampler.weight.equal(before)

    save_file(trained.resampler.state_dict(), tmp_path / RESAMPLER)
    assert use_resampler(model, tmp_path) == hashlib.sha256((tmp_path / RESAMPLER).read_bytes()).hexdigest()
    assert model.resampler.weight.equal(trained.resampler.weight) and model.resampler.bias.equal(trained.resampler.bias)

    save_file({"weight": before}, tmp_path / RESAMPLER)
    with pytest.raises(RuntimeError, match="Missing key"):
        use_resampler(model, tmp_path)
