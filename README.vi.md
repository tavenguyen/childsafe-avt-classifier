**Tiếng Việt** | [English](README.md)

# ChildSafe AVT Classifier

Tài liệu nghiên cứu và thiết kế hệ thống lọc video không an toàn cho trẻ em ngay trên trình duyệt. Thay vì tải cả video về mới quét, extension cắt các cửa sổ đệm nằm trước con trỏ phát gửi lên backend để chấm điểm và chặn kịp trước khi khung hình nguy hiểm hiện ra.

## Project Showcase

### Các chỉ số nổi bật

| Mô hình Offline (`causal_fusion_v3`) | Live AV (Modal T4 GPU) | Live Transcript (4 vCPU) | Bảo mật & Kiểm toán |
|---|---|---|---|
| `Macro PR-AUC = 0.9891` · `Macro F2 = 0.9530` | `449–479 ms` steady-state · `0.111 ms` cache hit · `~24.1 s` cold-start | `RoBERTa ONNX INT8` `mean_abs_diff = 0.004689` · `2341.6 ms` / chunk `8 s` | `SEC-1..SEC-5` · `29,500` rule MV3 ưu tiên `porn` · `0` CVE `pip-audit` |

### Ảnh chụp sản phẩm chạy thật

| Màn khóa Hard Block + Demo HUD trên YouTube (`1HsnvozTrhI`, `disturbing: 0.972`) | Màn che Safe Curtain (Closed Shadow DOM + Blur) |
|---|---|
| ![Hard Block kèm Demo HUD](docs/assets/showcase/hard_block_demo_hud.png) | ![Màn che Safe Curtain](docs/assets/showcase/safe_curtain_loading.png) |

| Trang `blocked.html` chống XSS + Popup Sẵn sàng (`SEC-5`) | Popup chặn URL nội bộ không hợp lệ (`SEC-5`) |
|---|---|
| ![Trang blocked chống XSS và Popup](docs/assets/showcase/blocked_page_xss_and_popup.png) | ![Popup từ chối IP nội bộ](docs/assets/showcase/popup_url_allowlist_guard.png) |

### Sơ đồ kiến trúc minh họa

![Kiến trúc tổng thể hệ thống ChildSafe AVT](docs/concepts/architecture/assets/fig23_complete_system_architecture.png)

<details>
<summary>Mở rộng các sơ đồ phân hệ (Backend, Transcript, UI/Beep, Bảo mật)</summary>

**Kiến trúc Backend 4 tầng**

![Kiến trúc Backend 4 tầng](docs/concepts/backend/assets/fig01_backend_4layer_architecture.png)

**Nhánh Transcript & Word-Level Beep**

![Nhánh Transcript và Word-Level Beep](docs/concepts/backend/assets/fig08_transcript_pipeline_and_word_beep.png)

**Giao diện Shadow DOM & Cơ chế Beep Web Audio**

![Giao diện Shadow DOM và Beep Web Audio](docs/concepts/client/assets/fig04_extension_ui_shadowdom_and_beep_pipeline.png)

**Mô hình đe dọa & 5 lớp phòng thủ bảo mật (`SEC-1..SEC-5`)**

![Mô hình đe dọa và 5 lớp phòng thủ bảo mật](docs/concepts/backend/assets/fig09_security_threat_model_and_defenses.png)

</details>

## Cách hệ thống xử lý

Mỗi cửa sổ trượt đi qua hai nhánh song song:

Nhánh **Audio-Visual** giữ nguyên (đóng băng) các encoder tiền huấn luyện — VideoMAE (`16 × 3 × 224 × 224`), CLIP/SigLIP (`N_CLIP × 3 × 224 × 224`) và encoder âm thanh trên phổ Log-Mel `16 kHz` — rồi tự huấn luyện khối **Causal Cross-Modal Attention** cùng Top-K MIL pooling và Masked BCE loss cho ba nhãn `Violence`, `Disturbing/Horror`, `NSFW/Sexual`.

Nhánh **Transcript** chạy `faster-whisper` lấy mốc thời gian cấp từ, sau đó đưa qua bộ phân loại văn bản độc hại để bắt nhãn `Toxic Speech`.

## Chạy Chrome Extension & Backend API (Live MVP / Local Mock)

### 1. Cài đặt Chrome Extension (3 bước)

1. Mở `chrome://extensions` trên Chrome.
2. Bật chế độ **Developer mode** (công tắc góc trên bên phải).
3. Chọn **Load unpacked** rồi trỏ vào thư mục [extension/](extension/) (Extension ID cố định: `doobekkkkfpppkegogiihocbcpihbdbe`).

### 2. Cấu hình Backend URL

Cập nhật backend URL trong popup của extension:

- **Cloud (Modal GPU — mặc định đang live):** đã cấu hình sẵn trong [extension/background.js](extension/background.js):
  ```text
  https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run
  ```
  Nếu tự deploy bản riêng, chạy `uv run modal deploy deploy/modal_app.py` (xem [deploy/modal_app.py](deploy/modal_app.py)).
- **Chạy thử cục bộ / Local Helper:** đổi URL trong popup sang `http://127.0.0.1:8000` (hoặc `http://localhost:8000`). Xem mục [Local Helper Service (`127.0.0.1:8000`)](#local-helper-service-1270018000) để quét video YouTube bất kỳ bằng IP nhà.

### 3. Lưu ý Cold-Start

Container serverless trên Modal sẽ ngủ sau `180 s` không hoạt động (`scaledown_window=180`). Thời gian cold-start thực đo tới `/healthz = 200` là `~24.1 s`. Hãy nhấn **"Đánh thức server"** (*Wake up server*) trong Extension Popup trước khi mở YouTube (`Safe Curtain` hiển thị tối đa `35 s` trong lúc đánh thức server).

### 4. Chạy nhanh Local Mock API

PowerShell:

```powershell
$env:CHILDSAFE_MOCK_MODE="true"; $env:CHILDSAFE_ALLOWED_EXTENSION_ID="doobekkkkfpppkegogiihocbcpihbdbe"; uv run uvicorn --app-dir src childsafe_api.main:app --host 127.0.0.1 --port 8000
```

Bash:

```bash
CHILDSAFE_MOCK_MODE=true CHILDSAFE_ALLOWED_EXTENSION_ID=doobekkkkfpppkegogiihocbcpihbdbe uv run uvicorn --app-dir src childsafe_api.main:app --host 127.0.0.1 --port 8000
```

### 5. Thực tế chặn bot trên Cloud IP & Hạn chế hệ thống

Các truy vấn YouTube ẩn danh từ IP datacenter của Modal bị chặn trên mọi client thử nghiệm (`9/9` với `node + ejs:github`, `5/5` với `yt-dlp-ejs`). Ngay cả khi nạp cookies tài khoản phụ, Modal vẫn gặp `HTTP 429` và thiếu `GVS PO Token / Data Sync ID` (`Requested format is not available`).

- **Những gì đang chạy thật 100% trên Modal (`$0`):** cả 2 nhánh `Audio-Visual` (GPU T4: **`449–479 ms`** steady-state, **`0.111 ms`** khi trúng cache, đã kiểm chứng `HARD_BLOCK` thật trên `1HsnvozTrhI` ở `t=12 s` với `disturbing = 0.972`) và `Transcript` (CPU `faster-whisper small` + `RoBERTa ONNX INT8`, `mean_abs_diff = 0.004689`, `2341.6 ms`) chạy end-to-end trên **4 video mẫu trong `/demo-cache`** (`-CZ0r6ZnyNc`, `1HsnvozTrhI`, `198ZAbIoi-k`, `2UXz_cw9HAw`).
- **Hạn chế hiện tại:**
  1. Video YouTube mới bất kỳ trên Modal `$0` bị từ chối an toàn (fail-closed `YOUTUBE_BOT_BLOCKED` / `INVALID_VIDEO`) nếu chưa có ISP Proxy hoặc IP dân cư.
  2. Cold-start sau `180 s` rảnh mất `~24.1 s` để đánh thức container T4; nên bấm **"Đánh thức server"** trong Popup trước khi demo.
  3. Với chỉ 1 IP, khi `F5` hệ thống trả kết quả từng cửa sổ từ cache (`~0.1 ms`, `0` GPU) chứ chưa khóa toàn cục từ `t=0 s` cho tới khi đủ `quorum_min_voters = 3` dải mạng `/24` khác nhau (`SEC-2` chống đầu độc cache).
  4. Dòng chữ trạng thái trong Popup đặt lại thành *"Chưa kiểm tra"* mỗi lần đóng/mở dù container Modal vẫn đang thức.
  5. Độ trễ steady-state đơn người dùng đã đo thực tế; cần chạy [scripts/benchmark_backend_batching.py](scripts/benchmark_backend_batching.py) để đo `P50/P95/P99` và `Peak VRAM` khi nhiều người dùng đồng thời.
  6. Google Safe Browsing chuyên phát hiện phishing/malware, chưa chuyên phân loại trang web 18+ mới mở ngoài `StevenBlack/hosts`.
  7. Do giới hạn `29,500` static rules MV3 (ưu tiên cắt `porn -> gambling -> malware`), toàn bộ slot Lớp 1 (`< 1 ms`) hiện ưu tiên cho web 18+ (`porn`); phần dư `porn`, `gambling` và `malware` được kiểm tra ở Lớp 2 (`blocklist_longtail.txt`, `52,960` domain).

### 6. Hướng mở rộng sản phẩm

- **Hỗ trợ mọi video YouTube mới 24/7 trên cloud:** cắm **ISP Proxy** (Static Residential, tham khảo Webshare `~$6/tháng` cho 20 IP) vào biến `CHILDSAFE_YTDLP_PROXY_URL` trong `childsafe-secrets` — không cần sửa code.
- **Chạy `$0` trên IP dân cư:** tự chạy Backend trên máy nhà/mạng hộ gia đình để tránh chặn IP datacenter/PO Token, hoặc dùng dự phòng [notebooks/colab_backend_server.ipynb](notebooks/colab_backend_server.ipynb).
- **Hoàn thiện Demo Pack & Benchmark:** bổ sung 2 video `toxic_speech` (Beep `1000 Hz` + Silent Mute) và `youtube_shorts`, sau đó đo benchmark steady-state trên T4.

Báo cáo thực nghiệm chi tiết và toàn bộ lỗi đã vá: [11-live-deployment-findings-and-limitations.md](docs/concepts/backend/11-live-deployment-findings-and-limitations.md).

### 7. Lệnh kiểm thử & quét bảo mật

```bash
uv run ruff check --select S src
uv run bandit -r src
uv run pip-audit --strict
uv run pytest -q tests/api tests/security tests/integration
```

Các bộ test nằm tại [tests/api](tests/api), [tests/security](tests/security) và [tests/integration](tests/integration).

### Video demo dự phòng

So sánh đồng bộ theo đúng giây trên cùng một video thực tế: bản không bật Extension (trái) tiếp tục chạy tới cảnh nổ súng, trong khi **ChildSafe AVT** (phải, kèm Demo HUD hiển thị `stream: av | transcript`) kích hoạt **`HARD_BLOCK`** ngay trước đó.

![So sánh song song: không bật Extension vs ChildSafe AVT HARD_BLOCK trực tiếp](docs/assets/showcase/hard_block_demo.gif)

## Local Helper Service (`127.0.0.1:8000`)

Modal chạy trong datacenter tại Mỹ nên IP dùng chung thường bị YouTube chặn (`Sign in to confirm you're not a bot` / chặn theo vùng). Local Helper chạy ngầm tại `127.0.0.1:8000` bằng IP mạng nhà của bạn, chỉ cắt các đoạn rất nhỏ `2 s` AV (`~80–180 KB`) và `8 s` audio (`~256 KB`) rồi gửi lên GPU Modal — **tốn $0 proxy, không cần GPU tại máy**.

### Cài đặt một lần (3 bước)

1. **Cài `git`, `uv` và `ffmpeg`:**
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

2. **Clone repo và cài helper tự khởi động** (chạy ngầm khi đăng nhập, sau đó không cần mở terminal):
   - **Windows PowerShell:**
     ```powershell
     git clone https://github.com/tavenguyen/childsafe-avt-classifier.git
     cd childsafe-avt-classifier
     powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -ModalUrl https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run
     ```
     *(`-ExecutionPolicy Bypass` chỉ áp dụng cho phiên PowerShell hiện tại, không thay đổi `ExecutionPolicy` của hệ thống. Thêm `-WhatIf` để xem trước thay đổi hoặc `-PromptDemoCode` để nhập mã demo mà không lưu vào lịch sử lệnh.)*
   - **Linux / macOS:**
     ```bash
     git clone https://github.com/tavenguyen/childsafe-avt-classifier.git
     cd childsafe-avt-classifier
     chmod +x scripts/install_helper.sh && ./scripts/install_helper.sh --modal-url https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run
     ```
   *(Nếu bạn tự deploy Modal riêng, chỉ cần thay URL trên bằng URL `.modal.run` của bạn.)*

3. **Kết nối Chrome Extension:** mở `chrome://extensions` → **Load unpacked** `extension/` → mở Popup → đặt Backend URL thành **`http://127.0.0.1:8000`** → **Save** → **Wake server** (*Đánh thức server*).

Từ lần sau, chỉ cần bật máy và mở YouTube — helper sẽ tự chạy ngầm.

### Quản lý & gỡ cài đặt

- **Windows:**
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Status     # kiểm tra service & /healthz
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Stop       # dừng tạm, giữ cấu hình
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Uninstall  # gỡ task/shortcut
  ```
- **Linux / macOS:**
  ```bash
  ./scripts/install_helper.sh --status     # kiểm tra service & /healthz
  ./scripts/install_helper.sh --stop       # dừng tạm, giữ cấu hình
  ./scripts/install_helper.sh --uninstall  # gỡ systemd unit / LaunchAgent
  ```

### Chạy thủ công nhanh (tùy chọn, không tự khởi động)

```bash
uv sync --extra helper
uv run python scripts/local_helper.py --modal-url https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run
```

### Lưu ý bảo mật

- Chỉ bind cứng vào `127.0.0.1` (từ chối `0.0.0.0` / địa chỉ LAN).
- Không dùng `shell=True`; các chunk tạm được xóa ngay sau khi gửi lên Modal.
- File cấu hình và mã truy cập demo (nếu có) chỉ cấp quyền cho user hiện tại (`chmod 600` trên Linux/macOS, `%LOCALAPPDATA%` trên Windows).

### Xử lý sự cố thường gặp

Kiểm tra nhanh: chạy `.\scripts\install_helper.ps1 -Status` (Windows) hoặc `./scripts/install_helper.sh --status` (Linux/macOS).

| Triệu chứng | Xử lý nhanh |
|---|---|
| Thiếu `ffmpeg` / `uv` | Cài bằng `winget` / `apt` / `brew`, mở lại terminal rồi chạy lại installer. |
| Cổng `8000` đang bận | Tắt tiến trình đang chiếm cổng `8000` hoặc đổi sang `-Port 8080` / `--port 8080`. |
| Popup lỗi / không đánh thức được | Kiểm tra helper đang chạy; nếu Modal đang ngủ (`180 s` rảnh), bấm **Đánh thức server** (`~24 s`). |
| Lệch `DEMO_ACCESS_CODE` | Chạy lại installer với `-PromptDemoCode` (Windows) hoặc `--demo-code` (Linux/macOS). |
| Helper lỗi ngầm trên Windows | Xem `%LOCALAPPDATA%\ChildSafeAVT\helper.log` và `install.log` (không gửi `helper.env`). |

Xem hướng dẫn chi tiết từng bước (trùng cổng, proxy/VPN, Group Policy `.lnk`, chớp cửa sổ terminal, WSL, macOS Apple Silicon, cập nhật `yt-dlp` và gỡ cài đặt) tại [docs/local-helper-troubleshooting.md](docs/local-helper-troubleshooting.md).

## Tài liệu kỹ thuật

| Tài liệu | Nội dung |
|---|---|
| [00-idea.md](docs/00-idea.md) | Đặc tả bài toán, dữ liệu, kiến trúc hệ thống và nhật ký quyết định |
| [datasets-and-citations.md](docs/datasets-and-citations.md) | Quy định bảo vệ dữ liệu, cấu trúc kỹ thuật và trích dẫn 4 bộ dữ liệu |
| [local-helper-troubleshooting.md](docs/local-helper-troubleshooting.md) | Hướng dẫn kiểm tra và khắc phục sự cố Local Helper (Windows, Linux, macOS) |
| [00-architecture-overview.md](docs/concepts/architecture/00-architecture-overview.md) | Bản đồ kiến trúc tổng thể Audio-Visual-Transcript & danh mục 7 tài liệu kiến trúc |
| [00-training-pipeline-overview.md](docs/concepts/training/00-training-pipeline-overview.md) | Chiến lược trích xuất & huấn luyện End-to-End (Local Tunnel → Colab T4 → Drive 5TB) |
| [01-window-size-and-frame-sampling.md](docs/concepts/architecture/01-window-size-and-frame-sampling.md) | Chọn cửa sổ $W$, lấy mẫu $N / N_{\text{CLIP}}$, chuẩn hóa $224 \times 224$ và biến đổi Tensor |
| [02-audio-log-mel-and-encoder-benchmark.md](docs/concepts/architecture/02-audio-log-mel-and-encoder-benchmark.md) | Nhánh Audio $16\text{ kHz}$, Log-Mel Spectrogram và khung Benchmark Encoder |
| [03-cross-modal-attention.md](docs/concepts/architecture/03-cross-modal-attention.md) | Cross-Modal Attention, Causal Masking và ranh giới Frozen vs Trainable |
| [04-look-ahead-buffering.md](docs/concepts/architecture/04-look-ahead-buffering.md) | Cơ chế Look-ahead Buffering và Safe Start UX trên Extension |

## Datasets & Citations

> [!IMPORTANT]
> **Bảo vệ bản quyền & dữ liệu:** Repo này không chứa video, âm thanh, tensor đặc trưng hay file nhãn gốc. Dữ liệu từ 4 bộ sưu tập dưới đây chỉ lưu cục bộ để nghiên cứu và được chặn bởi [.gitignore](.gitignore). Liên hệ trực tiếp tác giả gốc nếu bạn cần xin quyền sử dụng dữ liệu.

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
- Tham chiếu nền tảng (Pornography-800): S. Avila, N. Thome, M. Cord, E. Valle, A. Araújo, *"Pooling in image representation: the visual codeword point of view"*, Computer Vision and Image Understanding (CVIU), vol. 117, pp. 453–465, 2013, DOI: [`10.1016/j.cviu.2012.09.007`](https://doi.org/10.1016/j.cviu.2012.09.007).

### 3. Elsagate Dataset

- Akari Ishikawa, Edson Bollis and Sandra Avila, *"Combating the Elsagate Phenomenon: Deep Learning Architectures for Disturbing Cartoons"*, 7th IAPR/IEEE International Workshop on Biometrics and Forensics (IWBF), 2019. *(Dữ liệu được cấp quyền truy cập riêng tư bởi Sandra Avila, `avilas@unicamp.br`; repo chính thức: [AkariUeda/DLAforElsagate](https://github.com/AkariUeda/DLAforElsagate)).*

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
- Bài báo: Kostantinos Papadamou et al., *"Disturbed YouTube for Kids: Characterizing and Detecting Inappropriate Videos Targeting Young Children"*, ICWSM 2020.

## Các bài báo kiến trúc & phương pháp nền tảng

### 1. VideoMAE (Backbone Không gian – Thời gian)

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

### 3. SigLIP (Backbone Hình ảnh tĩnh)

Checkpoint mặc định: `google/siglip-base-patch16-224` (xuất thẳng vector `768`-d đồng bộ với VideoMAE và AST thay vì `512`-d của CLIP-base; tùy biến qua `--clip-id`).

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

Checkpoint mặc định: `MIT/ast-finetuned-audioset-10-10-0.4593` (phổ Log-Mel `16 kHz`, xuất `768`-d; tùy biến qua `--ast-id`).

```bibtex
@inproceedings{gong2021ast,
  title={{AST}: Audio Spectrogram Transformer},
  author={Gong, Yuan and Chung, Yu-An and Glass, James},
  booktitle={Proc. Interspeech 2021},
  pages={571--575},
  year={2021}
}
```

### 5. Whisper & `faster-whisper` (ASR kèm mốc thời gian cấp từ)

Checkpoint serving mặc định: `Systran/faster-whisper-small` (`CTranslate2`, CPU `int8` trên Modal / CUDA `int8_float16` trên Colab; repo: [SYSTRAN/faster-whisper](https://github.com/SYSTRAN/faster-whisper)).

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

### 6. RoBERTa & `s-nlp/roberta_toxicity_classifier` (Phân loại ngôn từ độc hại)

Checkpoint serving mặc định: `s-nlp/roberta_toxicity_classifier` (pin SHA `048c25bb1e199b98802784f96325f4840f22145d`, lượng tử hóa động sang ONNX INT8 kèm kiểm tra SHA-256). Trích dẫn chính thức trên model card là **ParaDetox** (Logacheva et al., ACL 2022), xây dựng trên kiến trúc **RoBERTa** (Liu et al., 2019, `arXiv:1907.11692`).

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

### 7. ViSoBERT & ViHSD (Phân loại ngôn từ độc hại tiếng Việt)

Checkpoint serving tiếng Việt mặc định: `nd-khoa/vihsd-uit-visobert` (MIT License, pin SHA `2996d7495edae8e963581fb90985706035656475`, dựa trên `uitnlp/visobert`, XLM-RoBERTa 12 lớp / 768 chiều, không cần tách từ tiếng Việt). Dự đoán 3 lớp (`0=CLEAN`, `1=OFFENSIVE`, `2=HATE`) với `P(toxic) = P(OFFENSIVE) + P(HATE)`. Xuất sang ONNX INT8 (`~110–150 MB`, cổng parity `mean_abs_diff < 0.02`, tự động fallback FP32 nếu INT8 vượt `0.02`) kèm kiểm tra tự động Label-Order Sanity Check (`mean_toxic >= 0.65`, `mean_clean <= 0.25`).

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

### 8. Silero VAD (Phát hiện đoạn có tiếng nói)

Tích hợp trong `faster-whisper` để lọc khoảng lặng trước khi nhận dạng: Silero Team, *Silero VAD: pre-trained enterprise-grade Voice Activity Detector (VAD)*, [snakers4/silero-vad](https://github.com/snakers4/silero-vad).

### Danh sách lọc tĩnh (Tài nguyên phi ML)

- **LDNOOBW:** [LDNOOBW/List-of-Dirty-Naughty-Obscene-and-Otherwise-Bad-Words](https://github.com/LDNOOBW/List-of-Dirty-Naughty-Obscene-and-Otherwise-Bad-Words) — nguồn từ điển cơ sở cho [src/childsafe_api/assets/ldnoobw_en.txt](src/childsafe_api/assets/ldnoobw_en.txt) và [src/childsafe_api/assets/ldnoobw_vi.txt](src/childsafe_api/assets/ldnoobw_vi.txt).
- **StevenBlack/hosts:** [StevenBlack/hosts](https://github.com/StevenBlack/hosts) — nguồn hợp nhất `porn`, `gambling`, `malware` cho [scripts/build_blocklist.py](scripts/build_blocklist.py).

### Bảng các mô hình mặc định (Audio-Visual & Transcript)

| Luồng tín hiệu | Checkpoint ID | Chuẩn đầu vào | Đầu ra | Cờ / Biến tùy biến |
|---|---|---|---|---|
| Hình ảnh động | `MCG-NJU/videomae-base` | `16 × 3 × 224 × 224` | `768`-d | `--videomae-id` |
| Hình ảnh tĩnh | `google/siglip-base-patch16-224` | `N_CLIP × 3 × 224 × 224` | `768`-d | `--clip-id` |
| Âm thanh phi ngôn ngữ | `MIT/ast-finetuned-audioset-10-10-0.4593` | `16 kHz` mono PCM | `768`-d | `--ast-id` |
| VAD | `snakers4/silero-vad` | `16 kHz` mono PCM | Speech segments | tích hợp `faster-whisper` |
| ASR (mốc thời gian từ) | `Systran/faster-whisper-small` | `16 kHz` mono PCM (chunk `8 s`) | Text + timestamps | `CHILDSAFE_WHISPER_MODEL` |
| Phân loại độc hại (EN) | `s-nlp/roberta_toxicity_classifier` (ONNX INT8) | Câu văn bản | `toxic_prob` | `CHILDSAFE_ROBERTA_ONNX_PATH` |
| Phân loại độc hại (VI) | `nd-khoa/vihsd-uit-visobert` (ONNX INT8 / FP32 fallback) | Câu văn bản (không cần tách từ) | `P(OFFENSIVE) + P(HATE)` | — |
