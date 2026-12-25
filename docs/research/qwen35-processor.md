# Qwen3.5-4B inputs for native action training

The official processor preserved the [training adapter's](https://github.com/wenfengwang/opendive/blob/946e3c896dd3867cc42b6d70d6d2b77a7ecda54d/server/tools/native_train/qwen35.py) header and readout exactly. An answer can occupy at most 48 positions, including its terminator. One generated screen left **7,112 of 8,192 positions** for audio and other history after reserving the answer.

## Reproduce the input check

Use [OpenDive at the tested revision](https://github.com/wenfengwang/opendive/commit/390025affc51fa3d1bce24118af91f1299ddeb63) and the [pinned Qwen/Qwen3.5-4B files](https://huggingface.co/Qwen/Qwen3.5-4B/tree/851bf6e806efd8d0a36b00ddf55e13ccb7b8cd0a). The single-thread CPU check used Python 3.12.3, Transformers 5.17.0, Tokenizers 0.23.3, PyTorch 2.8.0, torchvision 0.23.0, Pillow 10.4.0 and NumPy 1.26.4.

Use only `config.json`, `tokenizer.json`, `tokenizer_config.json`, `vocab.json`, `merges.txt`, `preprocessor_config.json` and `video_preprocessor_config.json`. Load `Qwen3_5Config` and `AutoProcessor` locally with remote code disabled. The latter returned `Qwen3VLProcessor` with `Qwen2Tokenizer` (248,077 entries; `text_config.vocab_size` is 248,320) and `Qwen2VLImageProcessor`.

This revision has no `generation_config.json`. When `GenerationConfig.from_pretrained` cannot find it, retry with `config_file_name="config.json", _from_model_config=True`. The fallback and `text_config.eos_token_id` both gave **248044** (`<|endoftext|>`, also the padding ID). The tokenizer's EOS was **248046** (`<|im_end|>`). Both round-tripped as single tokens.

## Action boundaries

Construct `_Text(processor.tokenizer, config, generation.eos_token_id, 48)`. With `add_special_tokens=False`, `_HEADER` and `_READOUT` round-tripped in 141 and 9 tokens. Pass each line to `answer` both alone and with its encoded body followed by either stop ID. Both stops were accepted for in-budget lines, but every training target ended in 248046.

| Line | Tokens including stop |
| --- | ---: |
| `<wait>` | 4 |
| `click 500,500` | 10 |
| Chinese “Lit up” reply from the [public fixture](../../server/tools/native_data/sample.py#L16) | 5 |
| `say Lit up` | 4 |
| `say "hello"` | 5 |
| `type "ab"` | 5 |
| `press enter` | 3 |
| `finish` | 2 |
| `type "…"` with the first 44 digits of `0123456789` repeated five times | 48, accepted |
| Same construction with 45 digits | 49, rejected |

For these ten lines only, encoding `_READOUT + line` produced exactly the IDs from encoding the two parts separately and concatenating them. This comparison excludes the stop.

## One screen

Create a Pillow RGB image of size `(1280, 720)` filled with `(51, 26, 114)` and paste `(4, 104, 95)` into box `(128, 72, 640, 360)`. Process it directly with `image_processor(images=[image], return_tensors="pt")`, then with the full processor using the same image, no truncation and this literal prompt construction:

```python
_HEADER + "<|vision_start|><|image_pad|><|vision_end|>" + _READOUT
```

Both paths produced identical `pixel_values` (float32, 3520 × 1536) and `image_grid_thw` (1 × 44 × 80). The resized image was 1280 × 704. With 16-pixel patches and 2 × 2 spatial merging, `mm_token_type_ids` marked exactly 880 image positions. `input_ids` contained those 880 copies of 248056 between 248053 and 248054. All `141 + 882 + 9 = 1,032` positions were active in `attention_mask`, leaving `8192 - 1032 - 48 = 7112` before audio or history.

For the [four pilot histories](https://github.com/wenfengwang/opendive/blob/946e3c896dd3867cc42b6d70d6d2b77a7ecda54d/server/tools/native_train/qwen35.md), the measured header and readout together cost 150 positions instead of the conservative 639-byte allowance. Keeping the same bounds for prior commands and results reduces the largest estimated requirement from 7,790 to 7,301 positions. This calculation excludes optional internal steps and does not replay the recordings.

This processor-only check used no weights, model inference, chat-template execution or speech. It did not verify the outstanding pilot reply's length, run training or measure task success.
