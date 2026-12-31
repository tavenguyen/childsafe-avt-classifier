[Tiếng Việt](README.vi.md) | **English**

# ChildSafe AVT Classifier

Research notes and system design for filtering unsafe video content on web browsers in real time. Instead of scanning an entire video upfront, the browser extension sends short look-ahead buffer windows to a backend GPU service and blocks harmful segments before playback reaches them.

## Demo

Synchronized side-by-side comparison on real footage: the unblocked stream (left) continues straight toward the shooting scene, while **ChildSafe AVT** (right, with live Demo HUD showing `stream: av | transcript`) triggers `HARD_BLOCK` right before it.

![Side-by-side comparison: without extension vs ChildSafe AVT live HARD_BLOCK](docs/assets/showcase/hard_block_demo.gif)

## Project Showcase

### Key Metrics Snapshot

| Offline Model (`causal_fusion_v3`) | Live AV (Modal T4 GPU) | Live Transcript (4 vCPU) | Security & Static Audit |
|---|---|---|---|
| `Macro PR-AUC = 0.9891` · `Macro F2 = 0.9530` | `449–479 ms` steady-state · `0.111 ms` cache hit · `~24.1 s` cold-start | `RoBERTa ONNX INT8` `mean_abs_diff = 0.004689` · `2341.6 ms` / `8 s` chunk | `SEC-1..SEC-5` · `29,500` `porn`-first MV3 rules · `0` `pip-audit` CVEs |

### Live Product Screenshots

| Hard Block + Demo HUD on YouTube (`1HsnvozTrhI`, `disturbing: 0.972`) | Safe Curtain (Closed Shadow DOM + Blur) |
|---|---|
| ![Hard Block with Demo HUD](docs/assets/showcase/hard_block_demo_hud.png) | ![Safe Curtain loading overlay](docs/assets/showcase/safe_curtain_loading.png) |

### Architecture Visuals

![Complete ChildSafe AVT System Architecture](docs/concepts/architecture/assets/fig23_complete_system_architecture.png)

<details>
<summary>Expand subsystem diagrams (Backend, Transcript, UI/Beep, Security)</summary>

**Backend 4-Layer Architecture**

![Backend 4-layer architecture](docs/concepts/backend/assets/fig01_backend_4layer_architecture.png)

**Transcript Pipeline & Word-Level Beep**

![Transcript pipeline and word-level beep](docs/concepts/backend/assets/fig08_transcript_pipeline_and_word_beep.png)

**Extension Shadow DOM UI & Web Audio Beep Pipeline**

![Extension Shadow DOM UI and beep pipeline](docs/concepts/client/assets/fig04_extension_ui_shadowdom_and_beep_pipeline.png)

**Security Threat Model & Defenses (`SEC-1..SEC-5`)**

![Security threat model and defenses](docs/concepts/backend/assets/fig09_security_threat_model_and_defenses.png)

</details>

## How the pipeline works

The model runs two parallel paths on each sliding window:

The **Audio-Visual path** freezes pretrained encoders — VideoMAE (`16 × 3 × 224 × 224`), CLIP/SigLIP (`N_CLIP × 3 × 224 × 224`), and an audio encoder on `16 kHz` Log-Mel spectrograms — and trains a **Causal Cross-Modal Attention** fusion head with Top-K MIL pooling and Masked BCE loss for `Violence`, `Disturbing/Horror`, and `NSFW/Sexual`.

The **Transcript path** runs `bkai-gipformer-rs` (`onnx-int8`) for Vietnamese (`vi`) and `faster-whisper-small` for English / auto-detect (with `CHILDSAFE_VI_ASR_BACKEND=phowhisper` fallback), followed by a toxic text classifier to flag `Toxic Speech`.

## Running the Chrome Extension & Local Helper

### 1. Install the Chrome Extension (3 steps)

1. Open `chrome://extensions` in Chrome.
2. Enable **Developer mode** (top-right toggle).
3. Click **Load unpacked** and select [extension/](extension/) (fixed Extension ID: `doobekkkkfpppkegogiihocbcpihbdbe`).

### 2. Set up the Local Helper (`127.0.0.1:8000`)

The Local Helper runs silently on `127.0.0.1:8000` using your home IP to avoid YouTube datacenter bot checks, cuts tiny `2 s` AV (`~80–180 KB`) and `8 s` audio (`~256 KB`) chunks, and forwards them to the GPU backend — **$0 proxy cost, no local GPU required**.

1. **Install `git`, `uv`, and `ffmpeg`:**
   - **Windows (PowerShell):**
     ```powershell
     winget install Git.Git Gyan.FFmpeg
     powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
     ```
   - **Ubuntu / Debian:**
     ```bash
     sudo apt install -y git ffmpeg && curl -LsSf https://astral.sh/uv/install.sh | sh
     ```
   - **macOS:**
     ```bash
     brew install git ffmpeg uv
     ```

2. **Clone and install the auto-start helper** (runs silently on login, no terminal needed afterwards):
   - **Windows PowerShell:**
     ```powershell
     git clone https://github.com/tavenguyen/childsafe-avt-classifier.git
     cd childsafe-avt-classifier
     powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -ModalUrl https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run
     ```
     *(`-ExecutionPolicy Bypass` applies only to the current PowerShell process and does not change the system ExecutionPolicy. Add `-WhatIf` to preview changes or `-PromptDemoCode` to enter a demo access code without saving it to shell history.)*
   - **Linux / macOS:**
     ```bash
     git clone https://github.com/tavenguyen/childsafe-avt-classifier.git
     cd childsafe-avt-classifier
     chmod +x scripts/install_helper.sh && ./scripts/install_helper.sh --modal-url https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run
     ```
   *(If you self-host your own GPU backend, replace the `-ModalUrl` / `--modal-url` value above.)*

3. **Connect the Extension Popup:** set Backend URL to **`http://127.0.0.1:8000`** → **Save** → **Wake server**. *(Do not enter the Modal URL in the extension popup.)*

From then on, just turn on your PC and open YouTube — the helper runs automatically in the background.

### 3. Cold-Start Note

The serverless GPU backend behind the helper sleeps after `180 s` of idle time (`scaledown_window=180`). Verified cold-start to `/healthz = 200` is `~24.1 s`. Click **"Đánh thức server"** (*Wake up server*) in the Extension Popup before opening YouTube (`Safe Curtain` displays for up to `35 s` during wake-up).

### 4. Manage, Manual Run & Uninstall

- **Windows:**
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Status     # check service & /healthz
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Stop       # stop without removing config
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Uninstall  # remove task/shortcut
  ```
- **Linux / macOS:**
  ```bash
  ./scripts/install_helper.sh --status     # check service & /healthz
  ./scripts/install_helper.sh --stop       # stop without removing config
  ./scripts/install_helper.sh --uninstall  # remove systemd unit / LaunchAgent
  ```

Optional manual run (no auto-start):

```bash
uv sync --extra helper
uv run python scripts/local_helper.py --modal-url https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run
```

Security notes:
- Strictly binds to `127.0.0.1` (refuses `0.0.0.0` / LAN addresses).
- Never uses `shell=True`; temporary media chunks are deleted immediately after forwarding.
- Config and optional demo access code are stored with user-only permissions (`chmod 600` on Linux/macOS, `%LOCALAPPDATA%` on Windows).

### 5. Troubleshooting

Quick check: run `.\scripts\install_helper.ps1 -Status` (Windows) or `./scripts/install_helper.sh --status` (Linux/macOS).

| Symptom | Quick fix |
|---|---|
| `ffmpeg` / `uv` missing | Install via `winget` / `apt` / `brew`, restart terminal, then re-run installer. |
| Port `8000` already in use | Stop the process occupying `8000` or re-run with `-Port 8080` / `--port 8080`. |
| Popup not ready / wake timeout | Check helper status; if Modal slept (`180 s` idle), click **Wake server** (`~24 s`). |
| `DEMO_ACCESS_CODE` mismatch | Re-run installer with `-PromptDemoCode` (Windows) or `--demo-code` (Linux/macOS). |
| Silent failure on Windows | Inspect `%LOCALAPPDATA%\ChildSafeAVT\helper.log` and `install.log` (never share `helper.env`). |

For full step-by-step fixes (port conflicts, proxy/VPN, Group Policy `.lnk`, console flash, WSL, macOS Apple Silicon, `yt-dlp` updates, and uninstall), see [docs/local-helper-troubleshooting.md](docs/local-helper-troubleshooting.md) (Vietnamese).

### 6. Verification & Security Tests

```bash
uv run ruff check --select S src
uv run bandit -r src
uv run pip-audit --strict
uv run pytest -q tests/api tests/security tests/integration
```

Test suites live under [tests/api](tests/api), [tests/security](tests/security), and [tests/integration](tests/integration).

## Documentation (Vietnamese)

| Document | Topic |
|---|---|
| [00-idea.md](docs/00-idea.md) | Problem specification, datasets, system architecture, and design decisions |
| [datasets-and-citations.md](docs/datasets-and-citations.md) | Dataset copyright protection rules, protocols, and full citations |
| [asr-benchmark.md](docs/asr-benchmark.md) | Vietnamese ASR CPU benchmark (`PhoWhisper-medium` vs `bkai-gipformer-int8`) and `.lower()` normalization evidence |
| [local-helper-troubleshooting.md](docs/local-helper-troubleshooting.md) | Troubleshooting guide for Local Helper on Windows, Linux, and macOS |
| [00-architecture-overview.md](docs/concepts/architecture/00-architecture-overview.md) | End-to-end Audio-Visual-Transcript architecture map & 7 concept docs |
| [00-training-pipeline-overview.md](docs/concepts/training/00-training-pipeline-overview.md) | End-to-end Colab training & feature extraction blueprint |
| [01-window-size-and-frame-sampling.md](docs/concepts/architecture/01-window-size-and-frame-sampling.md) | Window size $W$, frame sampling $N / N_{\text{CLIP}}$, $224 \times 224$ normalization, and tensor flow |
| [02-audio-log-mel-and-encoder-benchmark.md](docs/concepts/architecture/02-audio-log-mel-and-encoder-benchmark.md) | $16\text{ kHz}$ Audio branch, Log-Mel Spectrogram, and encoder benchmark criteria |
| [03-cross-modal-attention.md](docs/concepts/architecture/03-cross-modal-attention.md) | Cross-Modal Attention, Causal Masking, and Frozen vs. Trainable boundaries |
| [04-look-ahead-buffering.md](docs/concepts/architecture/04-look-ahead-buffering.md) | Look-ahead Buffering and Safe Start UX on the browser extension |

## Datasets & Citations

> [!IMPORTANT]
> **Data privacy & copyright:** This repository does not host raw videos, audio tracks, extracted feature tensors, or original label files. All four datasets below are kept offline for research only and blocked by [.gitignore](.gitignore). Contact the original authors directly if you need access to the data.

### 1. XD-Violence

```bibtex
@inproceedings{Wu2020not,
  title={Not only Look, but also Listen: Learning Multimodal Violence Detection under Weak Supervision},
  author={Wu, Peng and Liu, Jing and Shi, Yujia and Sun, Yujia and Shao, Fangtao and Wu, Zhaoyang and Yang, Zhiwei},
  booktitle={European Conference on Computer Vision (ECCV)},
  year={2020}
}
```

### 2. Pornography-2k

- D. Moreira, S. Avila, M. Perez, D. Moraes, V. Testoni, E. Valle, S. Goldenstein, A. Rocha, *"Pornography classification: The hidden clues in video space-time"*, Forensic Science International, vol. 268, pp. 46–61, 2016, DOI: [`10.1016/j.forsciint.2016.09.010`](https://doi.org/10.1016/j.forsciint.2016.09.010).
- Related baseline (Pornography-800): S. Avila, N. Thome, M. Cord, E. Valle, A. Araújo, *"Pooling in image representation: the visual codeword point of view"*, Computer Vision and Image Understanding (CVIU), vol. 117, pp. 453–465, 2013, DOI: [`10.1016/j.cviu.2012.09.007`](https://doi.org/10.1016/j.cviu.2012.09.007).

### 3. Elsagate Dataset

- Akari Ishikawa, Edson Bollis and Sandra Avila, *"Combating the Elsagate Phenomenon: Deep Learning Architectures for Disturbing Cartoons"*, 7th IAPR/IEEE International Workshop on Biometrics and Forensics (IWBF), 2019. *(Private access granted by Sandra Avila, `avilas@unicamp.br`; official repo: [AkariUeda/DLAforElsagate](https://github.com/AkariUeda/DLAforElsagate)).*

```bibtex
@inproceedings{ishikawa2019dlaelsagate,
  title={Combating the {Elsagate} Phenomenon: {D}eep Learning Architectures for Disturbing Cartoons},
  author={Akari Ishikawa and Edson Bollis and Sandra Avila},
  booktitle={7th IAPR/IEEE International Workshop on Biometrics and Forensics (IWBF)},
  year={2019}
}
```

### 4. Disturbed YouTube for Kids

- Dataset: Kostantinos Papadamou et al., *"Dataset for: 'Disturbed YouTube for Kids: Characterizing and Detecting Inappropriate Videos Targeting Young Children'"*, Zenodo, Jan. 31, 2020, DOI: [`10.5281/zenodo.3632781`](https://doi.org/10.5281/zenodo.3632781).
- Paper: Kostantinos Papadamou et al., *"Disturbed YouTube for Kids: Characterizing and Detecting Inappropriate Videos Targeting Young Children"*, ICWSM 2020.

## Core Architecture & Method Papers

### 1. VideoMAE (Spatio-Temporal Backbone)

```bibtex
@inproceedings{tong2022videomae,
  title={Video{MAE}: Masked Autoencoders are Data-Efficient Learners for Self-Supervised Video Pre-Training},
  author={Zhan Tong and Yibing Song and Jue Wang and Limin Wang},
  booktitle={Advances in Neural Information Processing Systems (NeurIPS)},
  volume={35},
  pages={10078--10093},
  year={2022}
}
```

### 2. Multimodal Transformer — MulT (Cross-Modal Attention)

```bibtex
@inproceedings{tsai2019multimodal,
  title={Multimodal Transformer for Unaligned Multimodal Language Sequences},
  author={Tsai, Yao-Hung Hubert and Bai, Shaojie and Liang, Paul Pu and Kolter, J. Zico and Morency, Louis-Philippe and Salakhutdinov, Ruslan},
  booktitle={Proceedings of the 57th Annual Meeting of the Association for Computational Linguistics (ACL)},
  pages={6558--6569},
  year={2019},
  doi={10.18653/v1/P19-1656}
}
```

### 3. SigLIP (Static Visual Backbone)

Default checkpoint: `google/siglip-base-patch16-224` (outputs `768`-d pooled features directly, matching VideoMAE and AST without extra projection; configurable via `--clip-id`).

```bibtex
@inproceedings{zhai2023sigmoid,
  title={Sigmoid Loss for Language Image Pre-Training},
  author={Zhai, Xiaohua and Mustafa, Basil and Kolesnikov, Alexander and Beyer, Lucas},
  booktitle={Proceedings of the IEEE/CVF International Conference on Computer Vision (ICCV)},
  pages={11975--11986},
  year={2023}
}
```

### 4. AST (Audio Spectrogram Transformer Backbone)

Default checkpoint: `MIT/ast-finetuned-audioset-10-10-0.4593` (`16 kHz` Log-Mel spectrogram, `768`-d; configurable via `--ast-id`).

```bibtex
@inproceedings{gong2021ast,
  title={{AST}: Audio Spectrogram Transformer},
  author={Gong, Yuan and Chung, Yu-An and Glass, James},
  booktitle={Proc. Interspeech 2021},
  pages={571--575},
  year={2021}
}
```

### 5. Whisper & `faster-whisper` (ASR with Word-Level Timestamps)

Default serving checkpoint: `Systran/faster-whisper-small` (`CTranslate2` runtime, CPU `int8` on Modal / CUDA `int8_float16` on Colab; repo: [SYSTRAN/faster-whisper](https://github.com/SYSTRAN/faster-whisper)).

```bibtex
@inproceedings{radford2023robust,
  title={Robust Speech Recognition via Large-Scale Weak Supervision},
  author={Radford, Alec and Kim, Jong Wook and Xu, Tao and Brockman, Greg and McLeavey, Christine and Sutskever, Ilya},
  booktitle={Proceedings of the 40th International Conference on Machine Learning (ICML)},
  pages={28492--28518},
  year={2023},
  volume={202},
  series={Proceedings of Machine Learning Research},
  publisher={PMLR},
  url={https://proceedings.mlr.press/v202/radford23a.html}
}
```

### 6. RoBERTa & `s-nlp/roberta_toxicity_classifier` (Toxicity Classification)

Default serving checkpoint: `s-nlp/roberta_toxicity_classifier` (pinned SHA `048c25bb1e199b98802784f96325f4840f22145d`, dynamically quantized to ONNX INT8 with SHA-256 verification). The official citation on the model card is **ParaDetox** (Logacheva et al., ACL 2022), built on the **RoBERTa** architecture (Liu et al., 2019, `arXiv:1907.11692`).

```bibtex
@inproceedings{logacheva-etal-2022-paradetox,
  title={{P}ara{D}etox: Detoxification with Parallel Data},
  author={Logacheva, Varvara and Dementieva, Daryna and Ustyantsev, Sergey and Moskovskiy, Daniil and Dale, David and Krotova, Irina and Semenov, Nikita and Panchenko, Alexander},
  booktitle={Proceedings of the 60th Annual Meeting of the Association for Computational Linguistics (Volume 1: Long Papers)},
  month=may,
  year={2022},
  address={Dublin, Ireland},
  publisher={Association for Computational Linguistics},
  pages={6804--6818},
  url={https://aclanthology.org/2022.acl-long.469}
}
```

### 7. ViSoBERT & ViHSD (Vietnamese Toxicity Classification)

Default Vietnamese serving checkpoint: `nd-khoa/vihsd-uit-visobert` (MIT License, pinned SHA `2996d7495edae8e963581fb90985706035656475`, based on `uitnlp/visobert`, XLM-RoBERTa 12-layer / 768 hidden, no word segmentation required). Predicts 3 classes (`0=CLEAN`, `1=OFFENSIVE`, `2=HATE`) with `P(toxic) = P(OFFENSIVE) + P(HATE)`. Exported to ONNX INT8 (`~110–150 MB`, parity gate `mean_abs_diff < 0.02`, automatic FP32 fallback if INT8 exceeds `0.02`) and validated by an automated Label-Order Sanity Check (`mean_toxic >= 0.65`, `mean_clean <= 0.25`).

```bibtex
@inproceedings{nguyen-etal-2023-visobert,
  title     = {{ViSoBERT}: A Pre-Trained Language Model for Vietnamese Social Media Text Processing},
  author    = {Nguyen, Nam and Phan, Thang and Nguyen, Duc-Vu and Nguyen, Kiet},
  booktitle = {Proceedings of the 2023 Conference on Empirical Methods in Natural Language Processing},
  month     = dec,
  year      = {2023},
  address   = {Singapore},
  publisher = {Association for Computational Linguistics},
  pages     = {5191--5207}
}
```

```bibtex
@inproceedings{luu2021large,
  title     = {A Large-Scale Dataset for Hate Speech Detection on Vietnamese Social Media Texts},
  author    = {Luu, Son T. and Nguyen, Kiet Van and Nguyen, Ngan Luu-Thuy},
  booktitle = {International Conference on Industrial, Engineering and Other Applications of Applied Intelligent Systems (IEA/AIE)},
  pages     = {415--426},
  year      = {2021},
  publisher = {Springer}
}
```

### 8. Silero VAD (Voice Activity Detection)

Integrated via `faster-whisper` to filter silence before ASR decoding: Silero Team, *Silero VAD: pre-trained enterprise-grade Voice Activity Detector (VAD)*, [snakers4/silero-vad](https://github.com/snakers4/silero-vad).

### Static Filter Lists (Non-ML Resources)

- **LDNOOBW:** [LDNOOBW/List-of-Dirty-Naughty-Obscene-and-Otherwise-Bad-Words](https://github.com/LDNOOBW/List-of-Dirty-Naughty-Obscene-and-Otherwise-Bad-Words) — base lexicon source for [src/childsafe_api/assets/ldnoobw_en.txt](src/childsafe_api/assets/ldnoobw_en.txt) and [src/childsafe_api/assets/ldnoobw_vi.txt](src/childsafe_api/assets/ldnoobw_vi.txt).
- **StevenBlack/hosts:** [StevenBlack/hosts](https://github.com/StevenBlack/hosts) — unified `porn`, `gambling`, and `malware` source compiled by [scripts/build_blocklist.py](scripts/build_blocklist.py).

### Default Frozen Backbones & Transcript Models

| Stream | Checkpoint ID | Input Contract | Output | CLI / Env Override |
|---|---|---|---|---|
| Spatio-temporal | `MCG-NJU/videomae-base` | `16 × 3 × 224 × 224` | `768`-d | `--videomae-id` |
| Static visual | `google/siglip-base-patch16-224` | `N_CLIP × 3 × 224 × 224` | `768`-d | `--clip-id` |
| Audio (non-speech) | `MIT/ast-finetuned-audioset-10-10-0.4593` | `16 kHz` mono PCM | `768`-d | `--ast-id` |
| VAD | `snakers4/silero-vad` | `16 kHz` mono PCM | Speech segments | built into `faster-whisper` |
| ASR (word timestamps, EN/auto) | `Systran/faster-whisper-small` | `16 kHz` mono PCM (`8 s` chunk) | Text + timestamps | `CHILDSAFE_WHISPER_MODEL` |
| ASR (word timestamps, VI default) | `bkai-foundation-models/bkai-gipformer-rs` (`onnx-int8`) | `16 kHz` mono PCM (`8 s` chunk) | Text + timestamps | `CHILDSAFE_VI_ASR_BACKEND=phowhisper` (fallback: `qbsmlabs/PhoWhisper-medium`) |
| Toxicity classifier (EN) | `s-nlp/roberta_toxicity_classifier` (ONNX INT8) | Sentence text | `toxic_prob` | `CHILDSAFE_ROBERTA_ONNX_PATH` |
| Toxicity classifier (VI) | `nd-khoa/vihsd-uit-visobert` (ONNX INT8 / FP32 fallback) | Sentence text (no segmentation) | `P(OFFENSIVE) + P(HATE)` | — |

### Vietnamese ASR Benchmark Snapshot (Local CPU, `n = 5` videos / `26` chunks)

| Metric | `PhoWhisper-medium` (`beam=1`, FP32) | `bkai-gipformer-int8` (`beam=4`, INT8) |
|---|---|---|
| Model size | `2,917.9 MiB` (`bsd-3-clause`) | `75.39 MiB` (`cc-by-nc-4.0`) |
| `med_lat` / `p95_lat` | `6,514.4 ms` / `18,255.5 ms` | `217.9 ms` / `233.6 ms` (`29.9x` / `78.1x` faster) |
| `ΔRSS` median `[min–max]` | `1,230.7 MB [1217.6–1236.0]` | `260.5 MB [254.4–264.2]` (`4.7x` lighter) |
| Timeout `>= 15s` / VI toxic chunks | `5/26` / `5/12` (`8` strict hits) | `0/26` / `6/12` (`17` strict hits) |
| Clean VI FP / non-VI forced `vi` FP | `0/10` / `1/4` | `0/10` / `0/4` |

Full per-video breakdown, `.lower()` impact evidence for `nd-khoa/vihsd-uit-visobert`, and methodology limits are documented in [docs/asr-benchmark.md](docs/asr-benchmark.md).

## Attribution & Weights License

- **BKAI-HUST Foundation Models Lab** — [`bkai-foundation-models/bkai-gipformer-rs`](https://huggingface.co/bkai-foundation-models/bkai-gipformer-rs) (pinned SHA `130795a0ec4410b7b88c248db27506dd73e3971e`), licensed under [`CC BY-NC 4.0`](https://creativecommons.org/licenses/by-nc/4.0/) (research and non-commercial use only).
- **Base model:** `g-group-ai-lab/gipformer1.5-68M-rnnt` (per the author's `NOTICE`).
- `.onnx` weights are **not** committed to this repository and are downloaded at image build / runtime from Hugging Face. For commercial deployments, set `CHILDSAFE_VI_ASR_BACKEND=phowhisper` to switch to `qbsmlabs/PhoWhisper-medium` (`BSD-3-Clause`).
