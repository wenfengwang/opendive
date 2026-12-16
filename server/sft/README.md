# LoRA SFT of MiniCPM-o 4.5 for the command language

Scripts for the experiment in `docs/research/explore-e-sft.md`. Data, caches and weights live on `opendive-gpu-3` under `/home/user/work/trackE/` and are not in the repository.

Order of use:

| Step | Script | Environment |
| --- | --- | --- |
| 1. Sample lists and frames from OS-Atlas, ScreenSpot-v2 | `build_data.py` (spoken request wording in `templates.py`) | main |
| 2. Rendered-page cases for the out-of-distribution test | `make_synth_eval.py` | main, needs `espeak-ng` |
| 3. Speech for every request | `tts_kokoro.py` | separate (kokoro, misaki[zh,en], scipy) |
| 4. Vision and audio embeddings per sample | `embed_cache.py` (unit layout in `layout.py`) | main, GPU |
| 5. LoRA training | `train_lora.py` | main, GPU |
| 6. Evaluation through the server's backend | `eval_duplex.py`, then `summarize.py` | main, GPU |

## Data

| Source | License (Hugging Face card) | Used for | Content |
| --- | --- | --- | --- |
| `OS-Copilot/OS-Atlas-data`, `desktop_domain` linux and macos | apache-2.0 | train and held-out eval | screenshots of real Ubuntu (1280x720, 2560x1440) and macOS (1440x900, 2880x1800) with accessibility-tree element names and boxes |
| `OS-Copilot/OS-Atlas-data`, `web_domain/fineweb_3m` (images from `fineweb_3m_s11.zip`) | apache-2.0 | train and held-out eval | 1920x1080 crawled page screenshots with text-element boxes |
| `OS-Copilot/ScreenSpot-v2` desktop and web | apache-2.0 | out-of-distribution eval only | human-written instructions on real desktop and web screenshots |
| `hexgrad/Kokoro-82M` | apache-2.0 | speech synthesis of the requests (13 voices, English and Mandarin) | |

The OS-Atlas card puts the whole repository under apache-2.0; the web screenshots show third-party pages, and whether the page content itself may be redistributed is not stated by the card. Windows desktop data (80 GB, split archive) was not used. Excluded on purpose: `agent-studio/GroundUI-18K` (card says test set, do not train), `showlab/ShowUI-desktop` (no license on the card; GPT-4o rewritten instructions), Mind2Web (OpenRAIL), UI-Vision (benchmark).

Train and eval never share a screenshot: the split is a hash of the image name (10 % to eval). A sample is one screenshot, one spoken request, one command. Boxes are normalized, the command is the box centre on the 0..1000 grid.

Request kinds: point verbs (click 80 %, double, rclick, move) on a labelled element; `type`, `scroll`, `press`, `hotkey`, `wait`, `finish` on a random screenshot; and no-request speech or silence, where the model must stay silent. 30 % of the point requests and 30 % of the others are Mandarin. Mandarin requests use a dictionary translation for about 80 common labels and otherwise quote the English label.
