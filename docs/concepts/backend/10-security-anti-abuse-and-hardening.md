---
doc_id: CONCEPT-BACK-010
title: "An ninh mạng, Chống phá Server và Gia cố Extension theo Tài liệu 08"
subtitle: "Threat Model cho Modal Starter công khai trên GitHub và 5 lớp phòng thủ SEC-1 đến SEC-5 theo OWASP/CWE"
version: "0.1.0"
status: draft
date: "2026-12-22"
language: vi
scope: "Phân tích mô hình đe dọa khi công khai Extension và URL Modal Starter trên GitHub, đặc tả 5 lớp phòng thủ chống đốt credit, chống lợi dụng Extension phá Server, chống SSRF/Injection, bảo mật API/ML và chống vượt rào Chrome MV3"
related: "docs/concepts/backend/06-api-contract-and-code-blueprint.md, docs/concepts/backend/07-architecture-weaknesses-and-hardening-report.md, docs/concepts/backend/08-deployment-modal-and-selfhost.md, docs/concepts/client/01-extension-architecture-and-url-filter.md, docs/concepts/client/02-server-media-fetcher-and-hardening.md, docs/concepts/client/03-extension-ui-ux-and-beep-mechanism.md"
---

# An ninh mạng, Chống phá Server và Gia cố Extension theo Tài liệu 08

## Thông tin tài liệu

| Trường | Giá trị |
|---|---|
| Loại tài liệu | Explanation + Security Reference |
| Đối tượng đọc | Kỹ sư Backend, người triển khai Chrome Extension MV3 và người viết chương An ninh mạng & Rủi ro trong báo cáo |
| Mục tiêu | Xác định rõ kẻ xấu có thể lợi dụng chính Extension hoặc URL công khai để phá Server bằng cách nào, và chốt 5 lớp phòng thủ định lượng (`SEC-1..SEC-5`) bảo vệ container Modal `T4 / 12 GB RAM / $30` |
| Tài liệu liên quan | [06-api-contract-and-code-blueprint.md](./06-api-contract-and-code-blueprint.md) · [08-deployment-modal-and-selfhost.md](./08-deployment-modal-and-selfhost.md) · [02-server-media-fetcher-and-hardening.md](../client/02-server-media-fetcher-and-hardening.md) · [03-extension-ui-ux-and-beep-mechanism.md](../client/03-extension-ui-ux-and-beep-mechanism.md) |

---

## 1. Bối cảnh & Bản đồ Đe dọa (Threat Model) theo Tài liệu `08`

Theo kiến trúc triển khai đã chốt ở [08-deployment-modal-and-selfhost.md](./08-deployment-modal-and-selfhost.md), kho mã nguồn công khai trên GitHub chứa thư mục `extension/` gắn sẵn đường dẫn HTTPS `https://<ten-app>.modal.run` trỏ về **1 container Modal Starter duy nhất** (`gpu="T4"`, `cpu=4.0`, `memory=12288`, `max_containers=1`, `STORE_BACKEND=memory`, trần chi tiêu `$30` credit).

Vì mã nguồn Extension nằm công khai trên máy người dùng, hệ thống phải tuân theo nguyên tắc cốt lõi của an ninh mạng: **Client là vùng không đáng tin cậy (Untrusted Client)**. Kẻ xấu hoàn toàn có thể mở Chrome DevTools, đọc mã nguồn `extension/`, hoặc dùng `curl`/Python giả lập y hệt yêu cầu của Extension để tấn công Server.

Năm bề mặt tấn công chính cần chặn gồm:

1. **Đốt `$30` credit Modal & cạn quota API ngoài (`SEC-1`):** Gửi hàng nghìn `video_id` ngẫu nhiên để phá Shared Cache, giữ GPU T4 thức 24/24, hoặc spam `/api/v1/url/check` đốt cạn hạn mức Google Safe Browsing.
2. **Dùng chính Extension (hoặc script giả Extension) để đánh sập Server (`SEC-2`):** Bịa hàng chục nghìn `session_id` làm tràn RAM `STORE_BACKEND=memory` gây OOM Kill toàn container, phá phiên người khác bằng `/session/reset`, tạo nhiều `session_id` giả để đầu độc Global Quorum (`HARD_BLOCK` oan), hoặc bắn `video_id` rác ép YouTube khóa IP Modal (`429`).
3. **Khai thác Media Pipeline (`SEC-3`):** Lợi dụng `video_id` bắt đầu bằng dấu `-` (Argument Injection, `CWE-88`), URL CDN chuyển hướng vào mạng nội bộ / Cloud Metadata `169.254.169.254` (SSRF, `CWE-918`), giao thức `ffmpeg` nguy hiểm (`file:`, `concat:`), hoặc tiến trình zombie (`CWE-400`).
4. **Khai thác tầng API, quyền riêng tư & chuỗi cung ứng ML (`SEC-4`):** Gửi JSON body khổng lồ, dò IP mạng nội bộ qua `/url/check`, làm lộ secret qua log (`CWE-532`), hoặc nạp checkpoint độc hại (`CWE-502`).
5. **Vượt rào & tấn công phía trình duyệt (`SEC-5`):** Xóa màn che Shadow DOM trong DevTools, gửi message giả từ trang web vào `background.js`, chèn XSS vào `blocked.html` (`CWE-79`), hoặc dán URL độc hại vào ô cấu hình Popup.

![Mô hình đe dọa và 5 lớp phòng thủ an ninh mạng ChildSafe AVT](./assets/fig09_security_threat_model_and_defenses.png)

---

## 2. Lớp `SEC-1`: Chống đốt `$30` Credit Modal & Chống DoS Tầng Ứng dụng

### 2.1 Tiered Cost-Based Rate Limiting (Token Bucket theo chi phí)

Thay vì dùng một ngưỡng chung cho mọi đường dẫn, FastAPI áp dụng bộ giới hạn tần suất phân tầng theo **IP nguồn thực** (đọc từ header proxy tin cậy của Modal, bỏ qua header giả mạo từ client):

| Endpoint | Chi phí tài nguyên | Hạn mức / IP | Burst | Phản hồi khi vượt |
|---|---|---|---|---|
| `POST /api/v1/video/prepare` | Rất cao (`yt-dlp` + `ffmpeg`) | **`6 req / phút`** | `2` | `429` (`RATE_LIMIT_EXCEEDED`) + `Retry-After` |
| `POST /api/v1/infer/av` | Cao (Decode + GPU T4) | **`45 req / phút`** | `10` | `429` (1 video `1.0x` chỉ cần `30 req/phút`) |
| `POST /api/v1/infer/transcript` | Cao (CPU Whisper + RoBERTa) | **`15 req / phút`** | `4` | `429` (1 video chỉ cần `10 req/phút`) |
| `POST /api/v1/url/check` | Trung bình (Quota Safe Browsing) | **`30 req / phút`** | `10` | `429` |
| `POST /api/v1/session/reset` | Thấp | **`20 req / phút`** | `5` | `429` |
| `GET /readyz` | Thấp | **`10 req / phút`** | `3` | `429` |

### 2.2 Trần tải toàn container, Quota Safe Browsing & Nút ngắt `DEMO_ONLY_MODE`

- **Backpressure toàn container:** Khóa cứng tối đa **`MAX_CONCURRENT_PREFETCH = 3`** (`asyncio.Semaphore(3)`) cho `media_fetcher.py` và **`MAX_QUEUE_SIZE = 32`** cho hàng đợi `DynamicBatcher`. Khi chạm trần, trả ngay `503` trong `< 1 ms` để bảo vệ container.
- **Trần ngày cho Google Safe Browsing:** Đặt bộ đếm `MAX_DAILY_GSB_CALLS = 500` trong `url_checker.py`. Khi vượt hạn mức ngày hoặc Google trả `429/5xx`, chuyển sang chỉ tra danh sách `blocklist_longtail.txt` cục bộ.
- **Nút ngắt khẩn cấp `DEMO_ONLY_MODE`:** Biến môi trường `CHILDSAFE_DEMO_ONLY_MODE=false` (cấu hình trong Modal Secret). Nếu phát hiện bị bot phá công khai hoặc IP Modal bị YouTube chặn diện rộng, chỉ cần đổi sang `true`: Server khóa chặt chỉ phục vụ 4–6 video nằm trong **Pre-cached Demo Pack (`/demo-cache`)** và trả `403` (`DEMO_ONLY_RESTRICTED`) cho mọi video khác — demo giảng viên vẫn chạy 100% mà không tốn một lượt `yt-dlp` nào.
- **Khóa tài khoản Modal:** Cố định `max_containers=1`, `scaledown_window=180`, đặt Hard Spending Limit `$30` (kèm cảnh báo ở `$15` và `$25`), và giữ sẵn `CHILDSAFE_DEMO_ACCESS_CODE` (header `X-Demo-Code`, so sánh bằng `hmac.compare_digest` — `CWE-208`).

---

## 3. Lớp `SEC-2`: Chống dùng Extension (hoặc giả mạo Extension) để phá Server

> **Lưu ý quan trọng về CORS:** Ghim trường `"key"` công khai trong `manifest.json` để khóa CORS theo 1 Extension ID cố định chỉ ngăn **các trang web độc hại khác trên trình duyệt** gọi ké API. Kẻ xấu vẫn có thể dùng `curl` hoặc sửa mã nguồn `extension/` để giả header `Origin: chrome-extension://<id>`. Vì vậy, toàn bộ cơ chế chống phá phải thực thi phía Server.

1. **Ràng buộc quyền sở hữu phiên theo IP (IP-Bound Session Ownership):**
   - Lúc khởi tạo `session_id`, Server tính và lưu kèm `owner_fingerprint = hmac_sha256(SERVER_SALT, client_ip)[:16]`.
   - Mọi lệnh sửa/xóa trạng thái phiên (như `POST /api/v1/session/reset`) bắt buộc khớp `owner_fingerprint` qua `hmac.compare_digest`; nếu sai trả `403` (`SESSION_OWNERSHIP_MISMATCH`), chặn tấn công xóa lén phiên người khác.
   - Giới hạn cứng **`MAX_ACTIVE_SESSIONS_PER_IP = 5`** (mở thêm sẽ tự đuổi phiên cũ nhất của chính IP đó).
2. **Trần RAM toán học chống OOM Kill trên `STORE_BACKEND=memory` (`max_containers=1`):**
   - Toàn bộ cấu trúc lưu trữ trong `memory_store.py` dùng `OrderedDict` Bounded LRU bảo vệ bằng `asyncio.Lock` (thay thế vai trò nguyên tử của Redis Lua Script):
     - `MAX_SESSIONS = 200` ($\le 7.4\text{ MB}$), `MAX_AV_CACHE = 10_000` ($\le 2\text{ MB}$), `MAX_TR_CACHE = 5_000` ($\le 1.5\text{ MB}$), `MAX_FEAT_CACHE = 1_000` ($\le 4.6\text{ MB}$), `MAX_URL_CACHE = 5_000` ($\le 1\text{ MB}$).
   - Bộ đệm media trong `media_fetcher.py` khóa trần cứng **`MAX_MEDIA_BUFFER_BYTES = 256 MB`** (đếm theo dung lượng bytes thực của đoạn `240p` nén + PCM `16 kHz`; vượt trần tự đuổi theo LRU).
   - Tổng RAM cho trạng thái, cache và đệm media bị chặn cứng ở mức **`< 280 MB`** (chiếm dưới `2.5%` trong `12 GB` RAM Modal), triệt tiêu nguy cơ OOM Kill dù bị flood hàng triệu request.
3. **Chống thao túng Global Quorum (`HARD_BLOCK` Sabotage) & biên thời gian:**
   - Tập `quorum:{ver}:{vid}:voters` lưu băm **`ip_subnet_hash`** (IPv4 `/24` băm với `SERVER_SALT`), tuyệt đối **không** đếm theo `session_id` do Client tự sinh. Một máy tạo `500` `session_id` giả vẫn chỉ được tính đúng **1 phiếu**.
   - Từ chối ngay mọi yêu cầu có `timestamp_sec > min(video_duration + 5.0, 43200.0)` để tránh tua giả ra ngoài độ dài video.
4. **Negative Cache & `yt-dlp` Circuit Breaker (Chống ép YouTube khóa IP Modal):**
   - Lưu **Negative Cache** `invalid_video:{source}:{video_id}` (TTL `300 s`, tối đa `2.000` mục) cho các ID không tồn tại / private / `is_live` để chặn bot bắn lặp ID rác.
   - Áp **Uncached Resolve Budget**: tối đa `10` lần gọi mới `yt-dlp` / `10 phút` / IP.
   - **Global `yt-dlp` Circuit Breaker:** Nếu gặp `3` lỗi `429` hoặc bot-check liên tiếp trong `60 s`, mạch ngắt tự mở trong `120 s`: tạm ngừng mọi cuộc gọi `yt-dlp` mới (trả `YOUTUBE_BOT_BLOCKED`) trong khi `/demo-cache` và Shared Cache vẫn chạy bình thường.

---

## 4. Lớp `SEC-3`: An ninh Media Pipeline — Chống SSRF, Argument Injection & Sandbox `ffmpeg`

Áp dụng trực tiếp chuẩn `python-secure-coding`:

1. **Chống Argument Injection cho `video_id` bắt đầu bằng `-` (`CWE-88`):**
   - Regex `^[A-Za-z0-9_-]{11}$` cho phép `video_id` hợp lệ bắt đầu bằng dấu `-` (ví dụ `-abcDEF1234`). Do đó tuyệt đối không truyền `video_id` trần làm đối số CLI; Backend luôn ghép cố định thành `https://www.youtube.com/watch?v={video_id}` và gọi `yt_dlp.YoutubeDL` trực tiếp bằng thư viện Python.
2. **Kiểm định URL CDN chống SSRF (`CWE-918`):**
   - Trước khi đưa đường dẫn stream do `yt-dlp` trích xuất vào `ffmpeg`, hàm `validate_media_stream_url(url)` trong `core/net_guard.py` bắt buộc thỏa cả 3 điều kiện:
     1. Giao thức là `https` và không chứa `username`/`password`.
     2. `hostname` kết thúc bằng đuôi allowlist `.googlevideo.com`.
     3. Phân giải DNS qua `socket.getaddrinfo(host, 443)` và xác minh **mọi địa chỉ IP trả về đều là `ipaddress.ip_address(ip).is_global`** — chặn tuyệt đối IP private (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), loopback (`127.0.0.0/8`), và Cloud Metadata (`169.254.169.254`).
3. **Sandbox `ffmpeg` Subprocess & Chống Path Traversal (`CWE-78`, `CWE-22`):**
   - Luôn gọi `asyncio.create_subprocess_exec(..., shell=False)` với danh sách tham số tĩnh.
   - Khi kéo luồng CDN: bắt buộc **`-protocol_whitelist https,tls,tcp,crypto`**, **`-reconnect 0`**, **`-t 30`**, giới hạn đọc tối đa **`MAX_PREFETCH_BYTES = 10 MB`** và timeout cứng **`10 s`**.
   - Khi đọc file từ `/demo-cache`: xác minh `target.resolve().is_relative_to(demo_cache_dir.resolve())` và ép **`-protocol_whitelist file`**.
   - Chạy `ffmpeg` trong process group riêng (`start_new_session=True` trên Linux) để khi Seek hoặc quá hạn có thể gọi `os.killpg()` diệt sạch tiến trình con, tránh zombie process.

---

## 5. Lớp `SEC-4`: An ninh Tầng API, Quyền riêng tư & Chuỗi cung ứng ML

1. **Siết biên HTTP (ASGI Middleware):**
   - **Giới hạn kích thước body cứng `<= 16 KB` (`16.384 bytes`):** Vì Hướng 2 chỉ gửi tín hiệu JSON (`~200–400 B`), middleware đếm byte thực của request và trả ngay `413` (`PAYLOAD_TOO_LARGE`) nếu vượt trần.
   - Pydantic v2 bật `ConfigDict(frozen=True, extra="forbid")` kèm `max_length` trên mọi trường chuỗi (chống ReDoS `CWE-1333`).
   - Gắn Security Headers cho mọi phản hồi: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`.
   - Exception Handler tập trung không bao giờ trả stack trace hay đường dẫn nội bộ (`CWE-209`).
2. **Bảo vệ `/api/v1/url/check` & Privacy Hygiene (`CWE-532`):**
   - Validate `hostname` theo RFC 1035 (`max_length = 253`, chỉ `[a-z0-9.-]`, tối thiểu 1 dấu chấm, cấm `/`, `?`, `@`, `:`), từ chối mọi IP literal (`127.0.0.1`, `192.168.x.x`) và miền nội bộ (`.local`, `.internal`, `.localhost`, `.lan`).
   - Toàn bộ outbound HTTP tới Google Safe Browsing dùng `httpx.AsyncClient(verify=True, follow_redirects=False, timeout=3.0)`.
   - Mọi khóa bí mật khai báo bằng `pydantic.SecretStr`; gắn `logging.Filter` tự động che secret/cookie/token bằng `[REDACTED]`. Không lưu media ra đĩa và không ghi lịch sử xem kèm IP thô (Zero-Retention).
3. **An toàn Chuỗi cung ứng ML & SAST (`CWE-502`):**
   - Nạp `causal_fusion_v3` duy nhất bằng `safetensors` (`model_fp16.safetensors`), cấm `pickle`, `yaml.load`, và `torch.load(..., weights_only=False)`.
   - Pin cụ thể mã commit **`revision` SHA** cho 5 model Hugging Face khi build Modal Image và đối chiếu **SHA-256** cho tệp `roberta_toxic_int8.onnx`.
   - Bắt buộc qua 3 cổng SAST trước khi đóng gói: `uv run ruff check --select S src scripts`, `uv run bandit -r src`, và `uv run pip-audit --strict`.

---

## 6. Lớp `SEC-5`: An ninh & Chống vượt rào phía Chrome Extension (MV3)

1. **Manifest V3 Least-Privilege & Strict CSP:**
   - Giữ CSP nghiêm ngặt (`script-src 'self'; object-src 'self'`), không khai báo `externally_connectable`, không dùng `eval`.
   - Ghim trường `"key"` công khai trong `manifest.json` để cố định Extension ID trên mọi máy `Load unpacked`; thu hẹp `host_permissions` đúng 4 vùng (`*.modal.run`, `*.trycloudflare.com`, `localhost`, `127.0.0.1`).
2. **Xác thực Message & Validator URL Popup:**
   - Mọi listener `chrome.runtime.onMessage` trong `background.js` kiểm tra `sender.id === chrome.runtime.id` và allowlist loại lệnh; gom toàn bộ `fetch()` về `background.js`.
   - `blocked.html` chỉ gán chuỗi bằng `textContent` (`<= 253` ký tự, không dùng `innerHTML`, chống XSS `CWE-79`).
   - Ô nhập **Backend URL** trong `popup.js` chỉ chấp nhận `https://*.modal.run`, `https://*.trycloudflare.com`, hoặc `http://localhost:<port>` / `http://127.0.0.1:<port>` (chặn `javascript:`, `file:`, và IP mạng nội bộ).
3. **Chống phá màn che trên YouTube (`Closed Shadow DOM` + `Self-Healing`):**
   - Dùng `attachShadow({ mode: "closed" })` bên trong `#movie_player` / `#shorts-player` để script ngoài trang YouTube không truy cập được `host.shadowRoot`.
   - Gắn `MutationObserver` giám sát nút host lớp phủ: nếu bị xóa khỏi DOM hoặc bị sửa `style` thành ẩn qua DevTools khi đang `HARD_BLOCK` / `SAFE_CURTAIN`, lập tức gắn lại lớp phủ và cưỡng chế `video.pause()` + `video.muted = true` (phối hợp với `Enforcement Guard` chặn `Space/K/M`).
4. **Giới hạn trung thực (Limitations):**
   - Ở trình duyệt máy cá nhân, người có quyền quản trị vẫn có thể vào `chrome://extensions` gỡ bỏ Extension hoặc mở cửa sổ Ẩn danh nếu chưa bật *"Allow in Incognito"*. Để khóa cứng tuyệt đối trong môi trường gia đình/trường học, cần triển khai kèm Chrome Enterprise Policy (`ExtensionInstallForcelist`) hoặc tài khoản quản lý phụ huynh.

---

## 7. Bảng đối chiếu Chuẩn OWASP/CWE & Bộ kiểm thử tấn công tự động (`tests/security/`)

| Lớp | Rủi ro / Chuẩn tham chiếu | Chốt chặn cốt lõi | Bộ kiểm thử tự động kiểm chứng |
|---|---|---|---|
| **SEC-1** | OWASP API4 (Unrestricted Resource Consumption) | Tiered IP Rate Limit, `Semaphore(3)`, `MAX_DAILY_GSB_CALLS=500`, `DEMO_ONLY_MODE`, `$30` Spending Limit | `tests/security/test_rate_limit_and_killswitch.py` |
| **SEC-2** | OOM DoS, Session Hijack, Quorum Sabotage, IP Ban | IP-bound `owner_fingerprint`, Bounded LRU (`< 80 MB` + `<= 256 MB`), Quorum theo `ip_subnet_hash`, Negative Cache & Circuit Breaker | `tests/security/test_anti_extension_abuse.py` |
| **SEC-3** | `CWE-78`, `CWE-88`, `CWE-918`, `CWE-22` | Ghép URL chuẩn, `.googlevideo.com` + DNS `is_global`, `ffmpeg -protocol_whitelist` + `shell=False` + `killpg()`, `Path.is_relative_to` | `tests/security/test_ssrf_and_media_sandbox.py` |
| **SEC-4** | `CWE-209`, `CWE-502`, `CWE-532`, `CWE-1333` | Giới hạn body `16 KB`, RFC-1035 hostname, `SecretStr` + `logging.Filter`, `safetensors`, pin SHA + SAST | `tests/security/test_api_and_privacy_hardening.py` + `ruff S` / `bandit` / `pip-audit` |
| **SEC-5** | `CWE-79`, DOM Tampering, Message Spoofing | `Closed Shadow DOM` + `MutationObserver`, `sender.id` check, `textContent`, `validateBackendUrl`, Strict MV3 CSP | Test unit JS + kiểm thử DevTools thủ công (xóa overlay, dán URL LAN, mở `blocked.html` kèm payload XSS) |
