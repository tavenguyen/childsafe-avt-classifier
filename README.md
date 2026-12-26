[Tiếng Việt](README.vi.md) | **English**

# ChildSafe AVT Classifier

Research notes and system design for filtering unsafe video content on web browsers in real time. Instead of scanning an entire video upfront, the browser extension sends short look-ahead buffer windows to a backend GPU service and blocks harmful segments before playback reaches them.

## Project Showcase

### Key Metrics Snapshot

| Offline Model (`causal_fusion_v3`) | Live AV (Modal T4 GPU) | Live Transcript (4 vCPU) | Security & Static Audit |
|---|---|---|---|
| `Macro PR-AUC = 0.9891` · `Macro F2 = 0.9530` | `449–479 ms` steady-state · `0.111 ms` cache hit · `~24.1 s` cold-start | `RoBERTa ONNX INT8` `mean_abs_diff = 0.004689` · `2341.6 ms` / `8 s` chunk | `SEC-1..SEC-5` · `29,500` `porn`-first MV3 rules · `0` `pip-audit` CVEs |

### Live Product Screenshots

| Hard Block + Demo HUD on YouTube (`1HsnvozTrhI`, `disturbing: 0.972`) | Safe Curtain (Closed Shadow DOM + Blur) |
|---|---|
| ![Hard Block with Demo HUD](docs/assets/showcase/hard_block_demo_hud.png) | ![Safe Curtain loading overlay](docs/assets/showcase/safe_curtain_loading.png) |

| Anti-XSS `blocked.html` + Popup Ready State (`SEC-5`) | Popup Backend URL Allowlist Guard (`SEC-5`) |
|---|---|
| ![Blocked page XSS test and Popup ready](docs/assets/showcase/blocked_page_xss_and_popup.png) | ![Popup rejecting LAN IP](docs/assets/showcase/popup_url_allowlist_guard.png) |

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

The **Transcript path** runs `faster-whisper` for word-level timestamps followed by a toxic text classifier to flag `Toxic Speech`.

## Running the Chrome Extension & Backend API (Live MVP / Local Mock)

### 1. Install the Chrome Extension (3 steps)

1. Open `chrome://extensions` in Chrome.
2. Enable **Developer mode** (top-right toggle).
3. Click **Load unpacked** and select [extension/](extension/) (fixed Extension ID: `doobekkkkfpppkegogiihocbcpihbdbe`).

### 2. Configure the Backend URL

Set the backend URL in the extension popup:

- **Cloud (Modal GPU — live default):** pre-configured in [extension/background.js](extension/background.js) as:
  ```text
  https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run
  ```
  To deploy your own instance, run `uv run modal deploy deploy/modal_app.py` (see [deploy/modal_app.py](deploy/modal_app.py)).
- **Local testing / Local Helper:** switch the URL in the popup to `http://127.0.0.1:8000` (or `http://localhost:8000`). See [Local Helper Service (`127.0.0.1:8000`)](#local-helper-service-1270018000) to scan arbitrary YouTube videos with your home IP.

### 3. Cold-Start Note

The serverless Modal container sleeps after `180 s` of idle time (`scaledown_window=180`). Verified cold-start to `/healthz = 200` is `~24.1 s`. Click **"Đánh thức server"** (*Wake up server*) in the Extension Popup before opening YouTube (`Safe Curtain` displays for up to `35 s` during wake-up).

### 4. Local Mock API Quick-Start

PowerShell:

```powershell
$env:CHILDSAFE_MOCK_MODE="true"; $env:CHILDSAFE_ALLOWED_EXTENSION_ID="doobekkkkfpppkegogiihocbcpihbdbe"; uv run uvicorn --app-dir src childsafe_api.main:app --host 127.0.0.1 --port 8000
```

Bash:

```bash
CHILDSAFE_MOCK_MODE=true CHILDSAFE_ALLOWED_EXTENSION_ID=doobekkkkfpppkegogiihocbcpihbdbe uv run uvicorn --app-dir src childsafe_api.main:app --host 127.0.0.1 --port 8000
```

### 5. Cloud IP Bot-Block Reality & Limitations

Anonymous YouTube extraction from Modal datacenter IPs was blocked across all tested clients (`9/9` with `node + ejs:github`, `5/5` with `yt-dlp-ejs`). Even with secondary-account cookies, Modal still received `HTTP 429` and missing `GVS PO Token / Data Sync ID` (`Requested format is not available`).

- **What runs live 100% on Modal (`$0`):** both `Audio-Visual` (GPU T4: **`449–479 ms`** steady-state, **`0.111 ms`** cache hit, `HARD_BLOCK` verified live on `1HsnvozTrhI` at `t=12 s` with `disturbing = 0.972`) and `Transcript` (CPU `faster-whisper small` + `RoBERTa ONNX INT8`, `mean_abs_diff = 0.004689`, `2341.6 ms`) run end-to-end on the **4 pre-cached demo videos** in `/demo-cache` (`-CZ0r6ZnyNc`, `1HsnvozTrhI`, `198ZAbIoi-k`, `2UXz_cw9HAw`).
- **Known limitations:**
  1. New arbitrary YouTube links on the `$0` Modal cloud backend fail closed (`YOUTUBE_BOT_BLOCKED` / `INVALID_VIDEO`) without an ISP Proxy or residential IP.
  2. Cold-start after `180 s` idle takes `~24.1 s` to wake the Modal T4 container; click **"Đánh thức server"** in the popup beforehand.
  3. On a single IP, pressing `F5` replays cached window results (`~0.1 ms`, `0` GPU) rather than locking globally from `t=0 s` until `quorum_min_voters = 3` distinct `/24` subnets agree (`SEC-2` anti-sabotage).
  4. Popup status text resets to *"Chưa kiểm tra"* on close/reopen even while the Modal container remains warm.
  5. Single-user steady-state latency is verified; multi-user `P50/P95/P99` and `Peak VRAM` require running [scripts/benchmark_backend_batching.py](scripts/benchmark_backend_batching.py).
  6. Google Safe Browsing focuses on phishing/malware rather than newly created NSFW domains outside `StevenBlack/hosts`.
  7. In the `29,500`-rule MV3 static cap (`porn -> gambling -> malware` priority), all Layer-1 slots (`< 1 ms`) are currently filled by `porn`; remaining `porn`, `gambling`, and `malware` domains are checked at Layer 2 (`blocklist_longtail.txt`, `52,960` domains).

### 6. Future Work & Scaling Path

- **Support arbitrary new YouTube videos 24/7 on cloud:** plug a Static Residential / **ISP Proxy** (e.g., Webshare `~$6/mo` for 20 IPs) into `CHILDSAFE_YTDLP_PROXY_URL` inside `childsafe-secrets` — no code changes required.
- **Zero-cost residential hosting:** run the backend locally or on a home IP where `yt-dlp` does not hit datacenter `429`/PO-Token blocks, or use [notebooks/colab_backend_server.ipynb](notebooks/colab_backend_server.ipynb).
- **Complete demo & benchmark pack:** add `toxic_speech` (Beep `1000 Hz` + Silent Mute) and `youtube_shorts` clips to `/demo-cache` and record T4 steady-state benchmarks.

Full empirical logs and production fixes: [11-live-deployment-findings-and-limitations.md](docs/concepts/backend/11-live-deployment-findings-and-limitations.md).

### 7. Verification & Security Tests

```bash
uv run ruff check --select S src
uv run bandit -r src
uv run pip-audit --strict
uv run pytest -q tests/api tests/security tests/integration
```

Test suites live under [tests/api](tests/api), [tests/security](tests/security), and [tests/integration](tests/integration).

### Backup Demo Video

Synchronized side-by-side comparison on real footage: the unblocked stream (left) continues straight toward the shooting scene, while **ChildSafe AVT** (right, with live Demo HUD showing `stream: av | transcript`) triggers `HARD_BLOCK` right before it.

![Side-by-side comparison: without extension vs ChildSafe AVT live HARD_BLOCK](docs/assets/showcase/hard_block_demo.gif)

## Local Helper Service (`127.0.0.1:8000`)

Modal runs in a US datacenter whose shared IP YouTube often blocks (`Sign in to confirm you're not a bot` / geo-block). The Local Helper runs silently on `127.0.0.1:8000` using your home IP to cut only tiny `2 s` AV (`~80–180 KB`) and `8 s` audio (`~256 KB`) chunks and forwards them to Modal GPU — **$0 proxy cost, no GPU needed locally**.

### One-time setup (3 steps)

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
   *(If you self-host your own Modal backend, replace the URL above with your own `.modal.run` URL.)*

3. **Connect the Chrome Extension:** open `chrome://extensions` → **Load unpacked** `extension/` → open Popup → set Backend URL to **`http://127.0.0.1:8000`** → **Save** → **Wake server**.

From then on, just turn on your PC and open YouTube — the helper runs automatically in the background.

### Manage & uninstall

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

### Quick manual run (optional, no auto-start)

```bash
uv sync --extra helper
uv run python scripts/local_helper.py --modal-url https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run
```

### Security notes

- Strictly binds to `127.0.0.1` (refuses `0.0.0.0` / LAN addresses).
- Never uses `shell=True`; temporary media chunks are deleted immediately after forwarding.
- Config and optional demo access code are stored with user-only permissions (`chmod 600` on Linux/macOS, `%LOCALAPPDATA%` on Windows).

### Troubleshooting

Quick check: run `.\scripts\install_helper.ps1 -Status` (Windows) or `./scripts/install_helper.sh --status` (Linux/macOS).

| Symptom | Quick fix |
|---|---|
| `ffmpeg` / `uv` missing | Install via `winget` / `apt` / `brew`, restart terminal, then re-run installer. |
| Port `8000` already in use | Stop the process occupying `8000` or re-run with `-Port 8080` / `--port 8080`. |
| Popup not ready / wake timeout | Check helper status; if Modal slept (`180 s` idle), click **Wake server** (`~24 s`). |
| `DEMO_ACCESS_CODE` mismatch | Re-run installer with `-PromptDemoCode` (Windows) or `--demo-code` (Linux/macOS). |
| Silent failure on Windows | Inspect `%LOCALAPPDATA%\ChildSafeAVT\helper.log` and `install.log` (never share `helper.env`). |

For full step-by-step fixes (port conflicts, proxy/VPN, Group Policy `.lnk`, console flash, WSL, macOS Apple Silicon, `yt-dlp` updates, and uninstall), see [docs/local-helper-troubleshooting.md](docs/local-helper-troubleshooting.md) (Vietnamese).

## Documentation (Vietnamese)

| Document | Topic |
|---|---|
| [00-idea.md](docs/00-idea.md) | Problem specification, datasets, system architecture, and design decisions |
| [datasets-and-citations.md](docs/datasets-and-citations.md) | Dataset copyright protection rules, protocols, and full citations |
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
| ASR (word timestamps) | `Systran/faster-whisper-small` | `16 kHz` mono PCM (`8 s` chunk) | Text + timestamps | `CHILDSAFE_WHISPER_MODEL` |
| Toxicity classifier (EN) | `s-nlp/roberta_toxicity_classifier` (ONNX INT8) | Sentence text | `toxic_prob` | `CHILDSAFE_ROBERTA_ONNX_PATH` |
| Toxicity classifier (VI) | `nd-khoa/vihsd-uit-visobert` (ONNX INT8 / FP32 fallback) | Sentence text (no segmentation) | `P(OFFENSIVE) + P(HATE)` | — |
