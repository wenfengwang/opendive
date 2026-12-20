"""MiniCPMBackend whose `reset` restores the prefilled system prompt from a copy of the language model cache.

`duplex.prepare` feeds the system prompt one token per forward pass, which costs seconds per reset; the copy is made once per prompt.
"""

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "src"))
from sd_server.model.minicpm import MiniCPMBackend

DECODER_STATE = ("_system_preserve_length", "_preserve_prefix_length", "_previous_content_length", "_suffix_token_ids", "_previous_marker",
                 "_previous_marker_token_ids", "_has_previous", "_previous_text", "_previous_token_ids")
DUPLEX_STATE = ("_prefix_system_prompt", "_suffix_system_prompt", "_ref_audio")


def clone_cache(cache):
    cloned = type(cache)()
    cloned.key_cache = [t.clone() for t in cache.key_cache]
    cloned.value_cache = [t.clone() for t in cache.value_cache]
    cloned._seen_tokens = cache._seen_tokens
    return cloned


class FastMiniCPM(MiniCPMBackend):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._snapshots: dict[str, tuple] = {}

    def reset(self, system_prompt: str) -> None:
        snapshot = self._snapshots.get(system_prompt)
        if snapshot is None:
            super().reset(system_prompt)
            decoder = self.duplex.decoder
            self._snapshots[system_prompt] = (
                clone_cache(decoder.cache), {n: copy.deepcopy(getattr(decoder, n)) for n in DECODER_STATE if hasattr(decoder, n)},
                {n: copy.deepcopy(getattr(self.duplex, n)) for n in DUPLEX_STATE if hasattr(self.duplex, n)}, decoder.get_cache_length(),
            )
            return
        cache, decoder_state, duplex_state, length = snapshot
        self._texts.clear()
        self.trace.clear()
        self._interrupted = False
        duplex, decoder = self.duplex, self.duplex.decoder
        duplex.clear_break_event()
        duplex.clear_session_stop()
        duplex._reset_streaming_state()
        decoder.reset()
        duplex.model.init_streaming_processor()
        decoder.cache = clone_cache(cache)
        for name, value in decoder_state.items():
            setattr(decoder, name, copy.deepcopy(value))
        for name, value in duplex_state.items():
            setattr(duplex, name, copy.deepcopy(value))
        assert decoder.get_cache_length() == length
