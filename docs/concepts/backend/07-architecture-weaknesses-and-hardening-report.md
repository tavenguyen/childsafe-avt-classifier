---
doc_id: CONCEPT-BACK-007
title: "Báo cáo Rà soát 10 Điểm yếu Kiến trúc Backend API"
subtitle: "Tổng hợp 3 điểm yếu nền tảng, 7 điểm yếu nâng cao và các ràng buộc đồng bộ sang Web Extension & Hạ tầng"
version: "0.1.0"
status: draft
date: "2026-12-19"
language: vi
scope: "Tổng hợp toàn bộ 10 điểm yếu kiến trúc Backend API (#1-#10), phân tích kịch bản lỗi, hướng vá kỹ thuật và đầu mối liên kết sang các thành phần khác"
related: "docs/concepts/backend/00-backend-architecture-overview.md, docs/concepts/backend/02-state-management-redis-and-caching.md, docs/concepts/backend/03-decoding-and-gpu-dynamic-batching.md, docs/concepts/backend/04-policy-fail-closed-and-resilience.md"
---

# Báo cáo Rà soát 10 Điểm yếu Kiến trúc Backend API (ChildSafe AVT)

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Architecture Risk & Hardening Report (bản tóm tắt dễ đọc để đối chiếu khi chốt kiến trúc tổng thể) |
| Phạm vi | Backend API 4 tầng (FastAPI, Redis, CPU/GPU Worker, Tiered Action Policy) gắn với mô hình `causal_fusion_v3` |
| Mục tiêu | Tổng hợp đầy đủ 10 điểm yếu phát hiện qua 2 vòng rà soát (3 điểm yếu nền tảng + 7 điểm yếu nâng cao), giải thích ngắn gọn nguyên nhân, tác động và hướng xử lý |
| Tham chiếu mô hình | `runs/causal_fusion_v3/model_config.json`, `calibration.json`, `ablation_L_report.json` ($W = 2.0\text{s}$, $N_{\text{CLIP}} = 4$, `P95 <= 500ms`) |

---

## 1. Bảng tổng hợp nhanh 10 điểm yếu

| Mã | Mức độ | Tầng ảnh hưởng | Điểm yếu | Hướng xử lý cốt lõi |
|---|---|---|---|---|
| **#1** | Blocker | Redis / State | Xung đột hàng đợi 8–16 vector giữa nhiều người xem & lệch thứ tự thời gian (`t+1` xong trước `t`) | Tách khóa theo `session:{sid}:video:{vid}:hist` dạng `ZSET` sắp theo `window_idx`, kèm Seek Flush |
| **#2** | Đã cập nhật (Hướng 2) | Server-Fetch / CPU | Thay vì bắt Client gửi clip 1080p/4K hay chụp `<canvas>` 16 ảnh JPEG `224×224`, Backend dùng `media_fetcher.py` kéo đệm `20–30 s` (**video nén `240p` ~2–4 MB** + **PCM `16 kHz` ~960 KB**) rồi giải mã RGB cuốn chiếu trên CPU Decoder Pool | Giải quyết tận gốc bài toán CORS/DRM & tải máy trẻ em; theo dõi điểm yếu mới `H1–H6` ở tài liệu Client |
| **#3** | Major | Redis / Cache | Tua mốc lẻ (`121.4s`) gây trượt khóa cache; một ca báo động giả ghi `HARD_BLOCK` làm chặn oan toàn hệ thống | Lượng tử hóa `window_idx = floor(t / W)`; gắn `model_version` vào khóa; đặt TTL ngắn + điều kiện xác nhận trước khi khóa toàn video |
| **#4** | Blocker | ML / Redis | **Cache-Hit History Hole:** chuỗi Cache Hit làm rỗng `ZSET` của user mới; sang cửa sổ Cache Miss kế tiếp, `causal_fusion_v3` mất sạch ngữ cảnh quá khứ. Ngược lại, cold-start sau khi tua dễ làm bẩn Shared Cache | Chỉ ghi Shared Verdict Cache khi `context_len >= L_min`; thêm Hot Feature Cache (`FP16`, `4,6 KB/cửa sổ`, TTL 5–10 phút) để nạp lại lịch sử trong `< 2ms` |
| **#5** | Major | Concurrency | **Cache Stampede:** nhiều người mở cùng 1 video mới tại `t = 0s` gây hàng chục Cache Miss giống hệt nhau đổ vào GPU | Áp dụng Single-Flight / Request Coalescing theo `(video_id, window_idx)` để các request trùng chờ chung 1 `asyncio.Future` |
| **#6** | Blocker | GPU Hardware | **GPU Contention & Dual Allocator OOM:** AV (PyTorch) và Transcript (`Faster-Whisper` CTranslate2 + `RoBERTa`) chạy chung 1 GPU làm kẹt hàng đợi CUDA kernel và tranh chấp 2 pool VRAM rời nhau | Đưa `Faster-Whisper` (`int8`) + `ONNX INT8 RoBERTa` sang CPU Pool hoặc GPU riêng; nếu bắt buộc chung 1 GPU thì dùng `beam_size=1`, giới hạn fraction VRAM và ưu tiên tuyệt đối cho AV |
| **#7** | Major | YouTube / Policy | Cắt biên câu ở Transcript làm đứt từ; quảng cáo YouTube nằm chung `<video>` làm bẩn cache video chính; tốc độ `2.0x` cắt đôi thời gian đệm; vách đá ngưỡng `8×` (`0.10` vs `0.8077`) khi phân miền từng cửa sổ | Cắt audio Transcript chồng lấn (`8s`, overlap `2s`); Extension bỏ qua trạng thái quảng cáo & gửi `playback_rate`; khóa miền `animation`/`live_action` theo EMA cấp phiên |
| **#8** | Đã giảm thiểu lớn (Hướng 2) | Security / Privacy | Hướng 2 **tự triệt tiêu** rủi ro Client giả mạo khung hình đầu độc Cache, JPEG Decompression Bomb từ Client và lệch pha tiền xử lý Client–Server; phần còn lại là SSRF/Amplification qua `video_id`, GPU DoS và quyền riêng tư | Kiểm tra regex `^[A-Za-z0-9_-]{11}$` cho YouTube `video_id`, `1 active prefetch/session`, API Key, Rate Limit; `/url/check` chỉ nhận `hostname`; Zero-Retention RAM-only + `session_id` tạm |
| **#9** | Major | Deployment | Chạy `uvicorn --workers N` chung tiến trình với model làm nhân $N$ lần VRAM và xé vụn lô Dynamic Batching; Redis sập làm chết cả API; sốc độ trễ lúc mới khởi động CUDA | Tách FastAPI Gateway khỏi GPU Inference Worker (1 process/GPU); đặt Redis timeout `50–100ms` + fallback In-Memory cục bộ; chỉ mở `/readyz` sau khi xong CUDA Warmup |
| **#10** | Medium | Redis / Policy | **Hysteresis State Drift:** xóa `ZSET` khi tua video nhưng quên xóa nguyên tử bộ đếm Hysteresis khiến 2 cảnh rời nhau bị cộng dồn thành `HARD_BLOCK` | Lưu `last_window_idx` + `consecutive_hits` cùng vòng đời phiên và cập nhật/xóa nguyên tử (Redis Lua / Pipeline) chung với `ZSET` |

---

## 2. Nhóm A: Ba điểm yếu nền tảng (Vòng review 1)

### #1. Xung đột trạng thái và sai thứ tự chuỗi trên Redis (`Blocker`)

- **Tình huống lỗi:** Hàng đợi lịch sử `L` vector gần nhất (ví dụ `L = 8` hoặc `16` cửa sổ) dùng khóa `video_id`. Khi hai trẻ xem cùng một video ở hai mốc khác nhau (phút 1 và phút 10), các vector bị ghi đè lẫn nhau. Ngoài ra, do xử lý bất đồng bộ, cửa sổ `t + 1` có thể giải mã xong trước cửa sổ `t`, làm đảo thứ tự nhân quả của `Causal Cross-Modal Attention`.
- **Tác động:** Đầu vào của `causal_fusion_v3` bị trộn ngữ cảnh sai lệch, khiến xác suất dự đoán nhảy loạn hoặc bỏ sót cảnh nguy hiểm.
- **Hướng vá:** Đổi khóa sang `session:{session_id}:video:{video_id}:hist`, dùng cấu trúc **Redis Sorted Set (`ZSET`)** lấy `window_idx` làm điểm sắp xếp (`score`), tự động cắt giữ đúng `L` phần tử mới nhất và xóa sạch (`Flush Queue`) mỗi khi phát hiện bước nhảy `|new_idx - prev_idx| > 1` hoặc cờ `is_seek = true`.

### #2. Nút thắt giải mã CPU và băng thông upload (`Đã cập nhật — Hướng 2`)

- **Tình huống lỗi ban đầu:** Thiết kế cũ định để Extension gửi clip 1080p/4K nén hoặc chụp `<canvas>` 16 ảnh JPEG `224×224` + audio gửi lên Backend API. Cách này vừa dễ vỡ do CORS/DRM trên trình duyệt, vừa dồn tải CPU sang máy trẻ em và tạo rủi ro lệch pha tiền xử lý Client–Server.
- **Hướng xử lý đã chốt (Hướng 2):** Chuyển sang **Thin Extension + Server-Fetch Gọn `240p`/Audio Prefetch**: Extension chỉ gửi tín hiệu nhẹ (`source`, `video_id`, `session_id`, `timestamp_sec`, `playback_rate`, `is_ad`, `audio_lang`). Backend dùng `media_fetcher.py` (`yt_dlp.YoutubeDL` persistent) kéo đệm `20–30 s` (**video nén `240p` ~2–4 MB** + **audio PCM `16 kHz` ~960 KB**) vào RAM và giải mã RGB cuốn chiếu từng cửa sổ `2 s` trên **CPU Decoder Worker Pool** độc lập. Các rủi ro mới phía `media_fetcher.py` được theo dõi ở `H1–H6` trong [02-server-media-fetcher-and-hardening.md](../client/02-server-media-fetcher-and-hardening.md).

### #3. Trượt khóa Cache và đầu độc Cache toàn cục do báo động giả (`Major`)

- **Tình huống lỗi:** Cache kết quả dùng trực tiếp mốc thời gian dạng số thực do trình duyệt gửi lên (ví dụ `121.4s` thay vì `120.0s`). Ngoài ra, nếu một ca báo động giả trên video lành mạnh bị ghi ngay thành cờ `HARD_BLOCK` dùng chung toàn cầu, mọi người dùng sau mở video đó từ giây `0s` đều bị chặn oan.
- **Tác động:** Tỷ lệ trúng cache (Cache Hit Rate) tụt mạnh mỗi khi người xem tua tự do, còn một lỗi đơn lẻ của mô hình có thể khóa nhầm vĩnh viễn video sạch cho toàn bộ hệ thống.
- **Hướng vá:** Lượng tử hóa thời gian về lưới cố định `window_idx = floor(timestamp_sec / W)` (với `W = 2.0s`, mọi mốc trong `[120.0, 122.0)` đều quy về `window_idx = 60`), đưa `source` và phiên bản mô hình vào khóa (`av_v3:{source}:{video_id}:w2:{idx}`), và đặt **TTL hữu hạn** kèm điều kiện xác nhận lặp lại trước khi nâng trạng thái video lên `HARD_BLOCK` toàn cục.

---

## 3. Nhóm B: Bảy điểm yếu nâng cao (Vòng review 2)

### #4. Lỗ hổng lịch sử sau chuỗi Cache Hit và ô nhiễm Cache do Cold-Start (`Blocker`)

- **Tình huống lỗi:** Người xem A xem video `V` từ `0s` đến `60s` (`w = 0..29`), Redis chỉ lưu kết quả JSON (`Safe` / xác suất). Người xem B mở `V` từ đầu: toàn bộ `w = 0..29` trúng Cache nên trả lời ngay mà không chạy GPU, dẫn đến hàng đợi lịch sử `session:B:video:V:hist` trống rỗng. Sang `w = 30` (Cache Miss), `causal_fusion_v3` buộc phải chạy với 0 giây ngữ cảnh quá khứ dù B đã xem liên tục 60 giây. Chiều ngược lại, nếu A tua thẳng tới phút thứ 5 (vừa Flush queue, chỉ có 1 cửa sổ ngữ cảnh) rồi Server ghi kết quả suy luận thiếu ngữ cảnh này vào Shared Cache, người xem B chạy liên tục qua phút thứ 5 sẽ nhận lại kết quả kém chính xác đó.
- **Tác động:** Phá vỡ bản chất suy luận nhân quả trên chuỗi lịch sử của `causal_fusion_v3`, làm giảm độ chính xác cục bộ ngay tại các ranh giới giữa Cache Hit và Cache Miss.
- **Hướng vá:**
  1. Chỉ ghi vào Shared Verdict Cache khi cửa sổ được suy luận đủ ngữ cảnh (`context_len >= L_min`, ví dụ $\ge 4$ cửa sổ liên tiếp).
  2. Lưu thêm kho **Hot Feature Cache** (`feat:av:v3:{video_id}:w:{idx}`) chứa vector đặc trưng `FP16` (`2304 × 2 bytes ≈ 4,6 KB/cửa sổ`) với TTL ngắn (5–10 phút) và chính sách LRU chặt. Khi chuyển từ Cache Hit sang Cache Miss, Server đọc lại `L - 1` vector gần nhất từ Redis trong dưới `2ms` mà không cần chạy lại 3 backbone nặng.

### #5. Bão Cache Miss đồng thời (`Cache Stampede / Thundering Herd`) (`Major`)

- **Tình huống lỗi:** Hai mươi trẻ cùng mở một video mới đang thịnh hành trong cùng một giây tại `t = 0s`. Cả 20 request kiểm tra Redis trước khi lượt đầu tiên tính xong, đều thấy Cache Miss và cùng đẩy 20 bản sao giống hệt nhau của `(video_id, w = 0)` vào hàng đợi GPU.
- **Tác động:** GPU tiêu tốn tài nguyên gấp 20 lần cho cùng một cửa sổ, làm kéo dài thời gian chờ lô và đẩy `P95 Latency` của các người dùng khác vượt ngưỡng `500ms`.
- **Hướng vá:** Cài cơ chế **Single-Flight (Request Coalescing)** ở tầng Orchestrator theo khóa `(video_id, window_idx)`: khi một request đang tính toán cửa sổ đó, các request trùng khóa đến sau cùng chờ chung một `asyncio.Future` (có giới hạn timeout) để nhận chung kết quả thay vì chạy GPU lặp lại.

### #6. Cạnh tranh phần cứng GPU và xung đột hai bộ cấp phát VRAM (`Blocker`)

- **Tình huống lỗi:** Dù nhánh Audio-Visual và nhánh Transcript đã được tách thành hai request HTTP bất đồng bộ ở FastAPI, nếu cả hai vẫn chạy trên cùng một GPU vật lý thì các đợt giải mã beam search (`beam_size = 5`) của `Faster-Whisper` sẽ chiếm hàng đợi CUDA kernel, làm đứng lệnh của nhánh AV. Đồng thời, PyTorch và CTranslate2 duy trì hai bộ quản lý bộ nhớ đệm VRAM riêng biệt và không chia sẻ thông tin cho nhau.
- **Tác động:** Độ trễ `P95` của nhánh AV bị kéo vọt lên theo nhánh Transcript ngay dưới tầng GPU, còn hệ thống dễ gặp lỗi `CUDA Out-of-Memory` bất ngờ dù thông số `torch.cuda.max_memory_allocated()` vẫn báo còn dư bộ nhớ.
- **Hướng vá:** Tách biệt thiết bị thực thi: chạy `Faster-Whisper` (`int8`) và `ONNX INT8 RoBERTa` trên **CPU Pool riêng** (nhánh Transcript có biên độ trễ rộng hơn AV) hoặc trên một GPU/MIG slice độc lập. Trường hợp buộc phải dùng chung 1 GPU (như máy demo đồ án), chuyển `Faster-Whisper` sang `compute_type="int8_float16"` với `beam_size = 1`, giới hạn phần trăm VRAM cho PyTorch (`set_per_process_memory_fraction`), và cấp quyền ưu tiên hàng đợi tuyệt đối cho nhánh AV.

### #7. Ba bẫy thực tế trên YouTube và vách đá ngưỡng `8×` khi phân miền (`Major`)

- **Tình huống lỗi:**
  1. *Cắt biên câu Transcript (`Window Boundary Split`):* Cắt đoạn audio rời `[0–8s]`, `[8–16s]` dễ chẻ đôi một từ thô tục rơi ngay mốc `8,0s`, làm `Faster-Whisper` nhận sai và `RoBERTa` mất ngữ cảnh câu.
  2. *Quảng cáo YouTube và tốc độ phát `1.5x / 2.0x`:* Quảng cáo phát ngay trong thẻ `<video>` của video chính khi URL vẫn giữ `video_id` gốc; nếu Extension vẫn gửi khung hình quảng cáo phim hành động dưới `video_id` phim thiếu nhi, Shared Cache sẽ khóa oan phim sạch. Khi trẻ bật tốc độ `2.0x`, thời gian thực cho mỗi cửa sổ `2s` giảm còn `1s`, làm tăng gấp đôi tốc độ gọi API và thu hẹp vùng đệm Look-ahead.
  3. *Vách đá ngưỡng phân miền:* Trong `runs/causal_fusion_v3/calibration.json`, nhãn `disturbing` có `tau_high = 0.10` cho `animation` nhưng `0.8077` cho `live_action` (lệch hơn `8×`). Nếu router phân miền lật kết quả theo từng cửa sổ đơn lẻ, một đoạn intro hoạt hình 2 giây trong vlog người thật sẽ đẩy xác suất nền `0.15` thành lệnh chặn cứng ngay lập tức.
- **Hướng vá:**
  1. Cắt audio Transcript **chồng lấn** (cửa sổ `8s`, bước trượt `6s`, trùng nhau `2s`) rồi khử trùng word timestamp theo mốc trung điểm.
  2. Extension phát hiện trạng thái quảng cáo (`.ad-showing`) để tách luồng và cấm ghi Shared Cache dưới `video_id` chính trong lúc quảng cáo đang chạy; gửi kèm `playback_rate` để tự co giãn khoảng Look-ahead.
  3. Khóa miền `animation` / `live_action` theo **EMA hoặc bỏ phiếu đa số cấp phiên** trên $K$ cửa sổ đầu thay vì quyết định từng cửa sổ, đồng thời hiệu chỉnh lại ngưỡng `tau_high` cho vận hành online theo từng cửa sổ đơn lẻ.

### #8. Ranh giới tin cậy (Trust Boundary), SSRF/Amplification và quyền riêng tư (`Đã giảm thiểu lớn — Hướng 2`)

- **Điểm đã tự triệt tiêu nhờ Hướng 2:** Vì Client không còn gửi khung hình/audio thô lên Server, các rủi ro **Client giả mạo khung hình để đầu độc Cache toàn cục**, **JPEG Decompression Bomb từ Client** và **lệch pha tiền xử lý Client–Server** đã bị loại bỏ từ gốc.
- **Phần rủi ro còn lại cần kiểm soát:**
  1. *SSRF / Amplification qua `media_fetcher.py`:* Nếu nhận URL thô hoặc `video_id` không kiểm tra chặt, kẻ tấn công có thể ép Server tải tài nguyên nội bộ hoặc mở nhiều luồng `ffmpeg` đồng thời.
  2. *GPU DoS:* Thiếu xác thực/giới hạn tần suất làm đầy hàng đợi GPU, ép người xem rơi vào màn che Fail-Closed Safe Curtain.
  3. *Quyền riêng tư trẻ em:* Cặp `(session_id, video_id, timestamp)` và các URL duyệt web lớp 2 cần được giữ tối thiểu hóa.
- **Hướng vá:**
  1. Không nhận URL thô; kiểm tra `video_id` YouTube theo regex chặt **`^[A-Za-z0-9_-]{11}$`**, giới hạn **`1 active prefetch/session`**, Single-Flight theo `(video_id, segment_idx)` và tự `kill()` `ffmpeg` cũ khi Seek.
  2. Vẫn tách chặn tức thì theo phiên với ghi Global `HARD_BLOCK` Cache (Quorum đếm theo `ip_subnet_hash`, không đếm theo `session_id`); áp Tiered IP Rate Limit, trần RAM cứng cho `STORE_BACKEND=memory`, `X-Demo-Code` tùy chọn và nút ngắt `DEMO_ONLY_MODE` (chi tiết xem [10-security-anti-abuse-and-hardening.md](./10-security-anti-abuse-and-hardening.md)).
  3. `/api/v1/url/check` chỉ nhận `hostname` (không gửi path/query). Giữ nguyên tắc **Zero-Retention** (đệm `240p` + PCM `16 kHz` chỉ nằm trên RAM, không lưu đĩa và không ghi log) và dùng `session_id` ngẫu nhiên theo tab (TTL 5 phút).

### #9. Bẫy triển khai `uvicorn --workers N`, điểm lỗi đơn Redis và sốc khởi động CUDA (`Major`)

- **Tình huống lỗi:**
  1. Chạy FastAPI với `--workers 4` khi mô hình AI và Dynamic Batcher nằm chung trong tiến trình web sẽ tạo ra 4 bản sao đầy đủ của các backbone trên GPU (nhân 4 lần VRAM gây OOM) và chia nhỏ lưu lượng vào 4 hàng đợi tách biệt (làm giảm kích thước lô gom được).
  2. Nếu Redis gặp sự cố mạng hoặc khởi động lại, toàn bộ request kiểm tra cache bị nghẽn và trả lỗi `503`.
  3. Sau khi triển khai hoặc khởi động lại container, các request đầu tiên đi vào trước khi CUDA biên dịch xong kernel sẽ bị trễ nhiều giây và kích hoạt Safe Curtain hàng loạt.
- **Hướng vá:**
  1. Tách **FastAPI Gateway** (stateless, nhẹ, chỉ xử lý HTTP/validation/Redis) khỏi **GPU Inference Worker** (chính xác 1 tiến trình giữ mô hình trên mỗi GPU, giao tiếp qua IPC / ZeroMQ / Redis Streams). Ở quy mô 1 GPU đơn lẻ, chạy 1 tiến trình `uvicorn` bất đồng bộ là đủ cho hàng nghìn kết nối đồng thời.
  2. Đặt socket/connect timeout cho Redis thật ngắn (`50–100ms`) kèm **Graceful Degradation**: khi Redis mất kết nối, bỏ qua Shared Cache và lùi về bộ nhớ In-Memory cục bộ có giới hạn thay vì làm sập toàn bộ API.
  3. Giữ endpoint `/readyz` trả `503` cho tới khi nhánh AV đã nạp xong và hoàn tất tối thiểu 3–5 lượt **CUDA Warmup** (`av_ready: true`), sau đó mở sớm `/readyz = 200` trong lúc nhánh Transcript tiếp tục nạp nền (`08` §3.2).

### #10. Lệch đồng bộ bộ đếm Hysteresis (`Hysteresis State Drift`) (`Medium`)

- **Tình huống lỗi:** Tại `w = 10`, xác suất nhãn `violence` nằm giữa `tau_med` (`0.31`) và `tau_high` (`0.6578`), làm bộ đếm Hysteresis tăng lên `1`. Người dùng tua video sang `w = 50`. Nếu lệnh Seek Flush chỉ xóa `ZSET` lịch sử (`hist`) mà không xóa đồng thời bộ đếm `hyst` (hoặc hai thao tác chạy tách rời bị xen ngang bởi một request cũ đang bay trên mạng), cảnh `w = 50` đạt `0.35` sẽ cộng dồn thành `2` và kích hoạt `HARD_BLOCK` nhầm từ hai phân đoạn không liên quan.
- **Tác động:** Tạo ra các ca báo động giả khó tái hiện khi người xem tua qua tua lại hoặc khi có gói tin đến trễ xen kẽ Cache Hit/Miss.
- **Hướng vá:** Lưu trạng thái Hysteresis (`last_window_idx` và `consecutive_hits` cho từng nhãn) gắn liền với phiên, chỉ tăng bộ đếm khi thỏa điều kiện liền kề chặt (`window_idx == last_window_idx + 1`), và dùng **Redis Lua Script / Pipeline nguyên tử** để cập nhật hoặc xóa sạch cả `hist` và `hyst` trong cùng một thao tác.

---

## 4. Ràng buộc cần mang sang khi thiết kế các phần kiến trúc tiếp theo

### 4.1 Ràng buộc đồng bộ sang Web Extension (Thin Client) và Hạ tầng

Để các phần tiếp theo khớp chặt với Backend API (Hướng 2), cần giữ sẵn 3 nhóm đầu mối sau:

1. **Khi thiết kế Web Extension (Thin Client — `BaseVideoAdapter` + `YouTubeAdapter`):**
   - Lọc URL 2 lớp: (1) blocklist tĩnh chọn lọc `StevenBlack/hosts` (Adult/Gambling/Malware, nén eTLD+1 `<= 30.000` rules cho `declarativeNetRequest`, không nhồi `OISD` full); (2) Background Service Worker gọi `POST /api/v1/url/check` (chỉ gửi `hostname`). Bỏ hẳn lọc từ khóa Metadata.
   - Không dùng `<video>` ẩn, không chụp `<canvas>`, không gửi ảnh/audio. Chỉ gửi tín hiệu nhẹ (`source`, `video_id`, `session_id`, `timestamp_sec`, `playback_rate`, `is_ad`, `audio_lang`).
   - Hỗ trợ cả `/watch?v=` và `/shorts/`, debounce Seek `350 ms`, bắn sớm `POST /api/v1/video/prepare` lúc `onCommitted`.
   - Áp 3 ngưỡng Safe Curtain (Fail-Closed): **`waking_up_timeout = 35 s`** (đánh thức container Modal), **`cold_start_timeout = 8 s`** (giây `0 s` video mới) và **`steady_state_timeout = 3 s`** (steady-state).
2. **Khi thiết kế Hạ tầng triển khai (Deployment / Infra — theo [08-deployment-modal-and-selfhost.md](./08-deployment-modal-and-selfhost.md)):**
   - Phạm vi đồ án chạy **1 container GPU duy nhất** (`max_containers=1` trên Modal Starter hoặc `uvicorn --workers 1` trên Colab dự phòng) với `STORE_BACKEND=memory` có trần RAM cứng (`< 80 MB` state + `<= 256 MB` media); tách Gateway/Worker qua Redis giữ làm hướng mở rộng ngang (`08` §7).
   - Chạy nhánh Transcript trên CPU Modal (`4 vCPU`, `Faster-Whisper small int8` + `RoBERTa ONNX INT8`) và trên GPU Colab (`2 vCPU`, `int8_float16, beam_size=1`) để không làm nghẽn nhánh AV (`#6`).
   - Toàn bộ kế hoạch gia cố bảo mật và chống phá Server công khai được đặc tả tại [10-security-anti-abuse-and-hardening.md](./10-security-anti-abuse-and-hardening.md).
3. **Khi viết Báo cáo đồ án sau này:**
   - Bộ 10 điểm yếu trên là khung chuẩn cho tiểu mục **"Phân tích thách thức triển khai & Gia cố kiến trúc hệ thống"**, gắn trực tiếp số liệu từ `causal_fusion_v3` (`calibration.json`, `ablation_L_report.json`) với các quyết định thiết kế thực tế.

### 4.2 Liên kết sang 6 điểm yếu mới (`H1–H6`) của Hướng 2

Việc chuyển sang Server-Fetch Gọn `240p`/Audio Prefetch tự triệt tiêu các lỗi từ Client upload (giả mạo frame đầu độc Cache, JPEG Decompression Bomb từ Client, lệch pha tiền xử lý Client–Server), nhưng sinh ra **6 rủi ro vận hành mới (`H1–H6`)** phía `media_fetcher.py`. Chi tiết phân tích và biện pháp gia cố xem tại [02-server-media-fetcher-and-hardening.md](../client/02-server-media-fetcher-and-hardening.md).
