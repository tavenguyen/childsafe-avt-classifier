# Khắc phục sự cố ChildSafe AVT Local Helper

- **Loại tài liệu:** How-to Guide / Troubleshooting (theo khung Diátaxis)
- **Đối tượng đọc:** Người dùng cuối, người demo và lập trình viên chạy ChildSafe AVT Chrome Extension kèm Local Helper trên Windows, Linux hoặc macOS
- **Mục tiêu:** Chẩn đoán và xử lý nhanh các lỗi phổ biến khi cài đặt, chạy ngầm hoặc kết nối Local Helper tới Modal GPU backend

**Kết luận nhanh:** Trong hầu hết trường hợp, hãy chạy lại installer với `-Status` (Windows) hoặc `--status` (Linux/macOS), kiểm tra `helper.log`, và đối chiếu URL backend trong Chrome Extension Popup (`http://127.0.0.1:8000` hoặc cổng bạn đã chọn). **Không bao giờ chia sẻ nội dung file `helper.env`** khi gửi báo lỗi vì file này có thể chứa `CHILDSAFE_DEMO_ACCESS_CODE`.

---

## 1. Bảng tra cứu nhanh theo triệu chứng

| Triệu chứng | Nguyên nhân khả dĩ | Mục xử lý |
|---|---|---|
| Popup báo "Chưa sẵn sàng (lỗi)" hoặc không đánh thức được server | Helper chưa chạy, Modal đang cold-start, sai `DEMO_ACCESS_CODE` hoặc sai URL | [Mục 3](#3-popup-báo-chưa-sẵn-sàng-lỗi-hoặc-không-đánh-thức-được-server) |
| Báo lỗi `Port 8000 is already in use` | Tiến trình khác (`local_mock`, helper cũ, web server cục bộ) đang giữ cổng `8000` | [Mục 4](#4-trùng-cổng-8000) |
| Thiếu `uv`, `ffmpeg`, `node` hoặc `deno` | Chưa cài công cụ nền hoặc `PATH` của service không thấy thư mục cài đặt | [Mục 5](#5-thiếu-công-cụ-nền-uv-ffmpeg-node-deno) |
| Windows chặn script (`ExecutionPolicy`), lỗi Scheduled Task, chạy nhầm quyền Admin, lỗi proxy/VPN hoặc nháy cửa sổ terminal | Chính sách bảo mật Windows, profile người dùng lệch hoặc cấu hình proxy cục bộ | [Mục 6](#6-sự-cố-đặc-thù-trên-windows) |
| Linux không có `systemd --user` (WSL/container) hoặc macOS `launchd` không thấy Homebrew | Môi trường không chạy user systemd hoặc `PATH` mặc định của `launchd` thiếu `/opt/homebrew/bin` | [Mục 7](#7-sự-cố-đặc-thù-trên-linux--macos) |
| Video YouTube lỗi format, tải chậm hoặc báo Livestream không hỗ trợ | `yt-dlp` cũ hoặc nguồn phát là livestream trực tiếp | [Mục 8](#8-video-youtube-lỗi-format-tải-chậm-hoặc-livestream-không-hỗ-trợ) |
| Cần dừng tạm, đổi Modal URL hoặc gỡ cài đặt hoàn toàn | Quản lý vòng đời service và dọn cấu hình cũ | [Mục 9](#9-dừng-tạm-khởi-động-lại-cập-nhật-modal-url-và-gỡ-cài-đặt) |

---

## 2. Kiểm tra trạng thái và xem log trong 10 giây

Chạy lệnh trạng thái tương ứng với hệ điều hành để xem service có đang chạy và endpoint `/healthz` có trả về `mode=local_helper` hay không.

### Windows (PowerShell)

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Status
```

Xem 40 dòng cuối của log (thay `-Tail 40` nếu cần nhiều hơn):

```powershell
Get-Content -LiteralPath "$env:LOCALAPPDATA\ChildSafeAVT\helper.log" -Tail 40
Get-Content -LiteralPath "$env:LOCALAPPDATA\ChildSafeAVT\install.log" -Tail 40
```

Đường dẫn cấu hình và log trên Windows:
- Config: `%LOCALAPPDATA%\ChildSafeAVT\helper.env`
- Log chạy ngầm: `%LOCALAPPDATA%\ChildSafeAVT\helper.log` (tự xoay vòng ở `2 MB`)
- Log cài đặt: `%LOCALAPPDATA%\ChildSafeAVT\install.log`
- Scheduled Task: `ChildSafeAVT_LocalHelper`
- Shortcut dự phòng (nếu Group Policy chặn Scheduled Task): `$StartupDir\ChildSafeAVT Local Helper.lnk`

### Linux

```bash
./scripts/install_helper.sh --status
tail -n 40 "${XDG_STATE_HOME:-$HOME/.local/state}/childsafe-avt/helper.log"
```

Đường dẫn trên Linux:
- Unit file (`systemd --user`): `~/.config/systemd/user/childsafe-avt-helper.service`
- Config: `${XDG_CONFIG_HOME:-$HOME/.config}/childsafe-avt/helper.env`
- Log: `${XDG_STATE_HOME:-$HOME/.local/state}/childsafe-avt/helper.log`

### macOS

```bash
./scripts/install_helper.sh --status
tail -n 40 "$HOME/Library/Logs/ChildSafeAVT/helper.log"
tail -n 40 "$HOME/Library/Logs/ChildSafeAVT/helper.stderr.log"
```

Đường dẫn trên macOS:
- LaunchAgent: `~/Library/LaunchAgents/com.childsafe.avt.helper.plist` (`com.childsafe.avt.helper`)
- Config: `${XDG_CONFIG_HOME:-$HOME/.config}/childsafe-avt/helper.env`
- Log: `~/Library/Logs/ChildSafeAVT/helper.log` và `~/Library/Logs/ChildSafeAVT/helper.stderr.log`

> **Cảnh báo bảo mật:** Khi gửi báo lỗi hoặc dán log lên GitHub Issue/chat, **chỉ gửi `helper.log` hoặc `install.log`**. **Tuyệt đối không chia sẻ `helper.env`** vì file này lưu `CHILDSAFE_DEMO_ACCESS_CODE` và cấu hình riêng tư của máy.

---

## 3. Popup báo "Chưa sẵn sàng (lỗi)" hoặc không đánh thức được server

Kiểm tra theo đúng thứ tự 4 nguyên nhân sau:

1. **Helper chưa chạy:** Chạy `-Status` (Windows) hoặc `--status` (Linux/macOS). Nếu báo `NOT RUNNING` hoặc `FAILED`, chạy lại installer (xem [Mục 9](#9-dừng-tạm-khởi-động-lại-cập-nhật-modal-url-và-gỡ-cài-đặt)) và kiểm tra `helper.log`.
2. **Modal cold-start:** Container Modal tự ngủ sau `180 s` không có yêu cầu và cần khoảng `~24.1 s` để thức dậy. Mở Popup Extension, bấm **Wake server** (*Đánh thức server*) và chờ thêm vài giây trước khi mở lại video.
3. **Sai `DEMO_ACCESS_CODE`:** Nếu backend Modal bật xác thực demo code, mã trong `helper.env` phải khớp chính xác với mã trên Modal. Chạy lại installer với `-PromptDemoCode` (Windows, để tránh lưu vào lịch sử lệnh) hoặc `--demo-code <CODE>` (Linux/macOS).
4. **Sai Backend URL hoặc Upstream Modal URL:**
   - Trong **Chrome Extension Popup**, Backend URL phải trỏ về helper cục bộ: `http://127.0.0.1:8000` (hoặc cổng bạn đã đổi).
   - Khi cài helper, `-ModalUrl` / `--modal-url` mặc định là:
     `https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run`
   - Nếu tự deploy Modal riêng, đảm bảo URL là `https://*.modal.run`, `https://*.trycloudflare.com` hoặc loopback (`http://127.0.0.1:<port>`), không kèm path, query string hay fragment.

---

## 4. Trùng cổng `8000`

Khi thấy lỗi `Port 8000 on 127.0.0.1 is already in use`, một tiến trình khác (ví dụ `local_mock` hoặc bản helper chạy từ repo khác) đang giữ cổng `8000`.

### Bước 1: Tìm PID đang chiếm cổng `8000`

- **Windows (PowerShell):**
  ```powershell
  Get-NetTCPConnection -LocalPort 8000 -State Listen | Select-Object LocalAddress, LocalPort, OwningProcess
  Get-Process -Id <PID>
  ```
- **Linux / macOS:**
  ```bash
  lsof -iTCP:8000 -sTCP:LISTEN
  ```

### Bước 2: Tắt tiến trình cũ hoặc đổi sang cổng `8080`

Nếu không muốn tắt dịch vụ đang dùng cổng `8000`, cài lại helper trên cổng `8080`:

- **Windows:**
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Port 8080
  ```
- **Linux / macOS:**
  ```bash
  ./scripts/install_helper.sh --port 8080
  ```

Sau đó mở **Chrome Extension Popup**, đổi Backend URL thành `http://127.0.0.1:8080` rồi bấm **Save** → **Wake server**.

Lưu ý: Khi kiểm tra trạng thái cổng khác mặc định trên Windows, truyền thêm `-Port 8080`:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Status -Port 8080
```

---

## 5. Thiếu công cụ nền (`uv`, `ffmpeg`, `node`, `deno`)

Installer yêu cầu `uv` và `ffmpeg`; một số video YouTube cần thêm runtime JS (`node` hoặc `deno`) cho `yt-dlp`.

### Lệnh cài đặt nhanh

- **Windows (PowerShell):**
  ```powershell
  winget install --id=astral-sh.uv -e
  winget install Gyan.FFmpeg
  ```
  *(Tùy chọn cho `yt-dlp` JS challenge: cài `winget install OpenJS.NodeJS.LTS` hoặc `winget install DenoLand.Deno`.)*
- **Ubuntu / Debian:**
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  sudo apt install -y ffmpeg
  ```
- **macOS (Homebrew):**
  ```bash
  brew install uv ffmpeg
  ```

Sau khi cài xong, **đóng và mở lại terminal** để nạp `PATH` mới rồi chạy lại installer.

### Lưu ý về `PATH` cho `systemd` và `launchd`

Service chạy nền không đọc đầy đủ file shell profile tương tác (`.bashrc`, `.zshrc`). Trên Linux/macOS, `scripts/install_helper.sh` tự dò vị trí của `ffmpeg`, `node`, `deno` tại thời điểm cài và ghi cứng `PATH` vào unit file hoặc `.plist`. Nếu bạn mới cài thêm `ffmpeg`, `node` hoặc `deno` sau này, hãy **chạy lại `scripts/install_helper.sh`** để cập nhật `PATH` cho service.

---

## 6. Sự cố đặc thù trên Windows

### `ExecutionPolicy` chặn chạy script

Dùng lệnh sau để chạy installer mà không làm thay đổi cấu hình hệ thống:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1
```

Cờ `-ExecutionPolicy Bypass` chỉ áp dụng trong phạm vi **Process hiện tại** (tức phiên PowerShell đang chạy lệnh này). Khi lệnh kết thúc, `ExecutionPolicy` của máy không bị thay đổi.

### Group Policy chặn tạo Scheduled Task

Trên máy công ty/trường học, Group Policy có thể chặn `Register-ScheduledTask`. Khi đó installer sẽ tự cảnh báo và chuyển sang cơ chế dự phòng: tạo shortcut khởi động cùng Windows tại `$StartupDir\ChildSafeAVT Local Helper.lnk` trỏ trực tiếp tới `pythonw.exe` trong `.venv`.

Nếu muốn kiểm tra file shortcut này:

```powershell
Get-Item ([IO.Path]::Combine([Environment]::GetFolderPath("Startup"), "ChildSafeAVT Local Helper.lnk"))
```

### Lỡ mở PowerShell bằng quyền Administrator

Không chạy installer bằng quyền **Run as Administrator**. Chạy nhầm quyền Admin có thể tạo config hoặc Scheduled Task lệch user profile/quyền ACL. Hãy đóng cửa sổ Admin, mở lại PowerShell thường (user bình thường) rồi chạy lại lệnh cài.

### Chạy thử bằng `-WhatIf` và tránh lộ code qua `-PromptDemoCode`

- Xem trước thay đổi mà installer sẽ thực hiện mà không ghi file hay tạo task:
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -WhatIf
  ```
- Nhập `DEMO_ACCESS_CODE` tương tác (ẩn ký tự, không lưu vào lịch sử PSReadLine) thay vì truyền thẳng qua `-DemoCode`:
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -PromptDemoCode
  ```

### System proxy / VPN / Clash làm lỗi probe `127.0.0.1`

Một số phần mềm VPN/proxy (như Clash hoặc system proxy trên Windows) có thể chặn hoặc chuyển hướng nhầm yêu cầu loopback tới `http://127.0.0.1:<port>/healthz`.

- Installer Windows đặt `Proxy = $null` khi gọi kiểm tra `/healthz` nội bộ để đi thẳng tới loopback thay vì qua system proxy.
- Nếu trình duyệt Chrome vẫn bị proxy chuyển hướng `127.0.0.1`, hãy thêm `127.0.0.1;localhost` vào danh sách bypass proxy trong Windows Settings hoặc cấu hình VPN/Clash.

### Nháy cửa sổ terminal đen khi phát YouTube

Lỗi nháy console khi helper gọi `yt-dlp`/`ffmpeg` trên Windows đã được khắc phục bằng cờ `CREATE_NO_WINDOW` trong `scripts/local_helper.py`. Nếu máy bạn vẫn bị nháy cửa sổ, hãy `git pull` bản mới nhất rồi chạy lại installer để cập nhật service và tiến trình đang chạy.

---

## 7. Sự cố đặc thù trên Linux & macOS

### Linux / WSL / container không có `systemd --user`

Nếu `scripts/install_helper.sh` báo `systemd --user is not available`, file cấu hình vẫn đã được lưu an toàn (mode `600`) tại `${XDG_CONFIG_HOME:-$HOME/.config}/childsafe-avt/helper.env`. Bạn có thể chạy thủ công ở nền bằng `nohup`:

```bash
nohup "$(pwd)/.venv/bin/python" "$(pwd)/scripts/local_helper.py" \
  --env-file "${XDG_CONFIG_HOME:-$HOME/.config}/childsafe-avt/helper.env" \
  --log-file "${XDG_STATE_HOME:-$HOME/.local/state}/childsafe-avt/helper.log" \
  >/dev/null 2>&1 &
```

### macOS Apple Silicon (`launchd` thiếu `/opt/homebrew/bin`)

Trên macOS chip Apple Silicon, Homebrew cài nhị phân tại `/opt/homebrew/bin` nhưng môi trường mặc định của `launchd` thường không có đường dẫn này.

1. `scripts/install_helper.sh` tự chèn `/opt/homebrew/bin` vào `EnvironmentVariables.PATH` trong `~/Library/LaunchAgents/com.childsafe.avt.helper.plist`.
2. Nếu helper không khởi động hoặc không tìm thấy `ffmpeg`, kiểm tra trạng thái thực tế của LaunchAgent bằng:
   ```bash
   launchctl print "gui/$(id -u)/com.childsafe.avt.helper"
   ```
3. Kiểm tra thêm log lỗi chuẩn:
   ```bash
   tail -n 40 "$HOME/Library/Logs/ChildSafeAVT/helper.stderr.log"
   ```
4. Sau khi cài hoặc nâng cấp `ffmpeg`/`node`/`deno`, chạy lại `./scripts/install_helper.sh` để ghi lại file `.plist` và nạp lại service.

---

## 8. Video YouTube lỗi format, tải chậm hoặc Livestream không hỗ trợ

### Cập nhật `yt-dlp`

YouTube thường xuyên thay đổi cơ chế format và chữ ký luồng media. Nếu thấy lỗi tải video, định dạng không khả dụng hoặc tốc độ trích xuất chậm bất thường, hãy nâng cấp `yt-dlp` trong môi trường `uv` rồi khởi động lại helper:

```bash
uv sync --extra helper --upgrade-package yt-dlp
```

Sau đó chạy lại installer (hoặc dừng/chạy lại service) để tiến trình nền dùng bản `yt-dlp` mới.

### Livestream không hỗ trợ

Local Helper chỉ hỗ trợ cắt chunk cho video VOD có thời lượng cố định. Với video **Livestream**, hãy dùng nút bỏ qua tạm thời cho phiên xem (*Livestream session bypass*) trong Extension Popup khi cần xem trực tiếp.

---

## 9. Dừng tạm, khởi động lại, cập nhật Modal URL và gỡ cài đặt

### Dừng tạm (giữ nguyên cấu hình và service)

- **Windows:**
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Stop
  ```
- **Linux / macOS:**
  ```bash
  ./scripts/install_helper.sh --stop
  ```

### Khởi động lại hoặc cập nhật Modal URL

Chạy lại đúng lệnh installer (với `-ModalUrl` / `--modal-url` mới nếu cần). Installer sẽ tự dừng phiên cũ, cập nhật `helper.env` và khởi động lại service:

- **Windows:**
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -ModalUrl https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run
  ```
- **Linux / macOS:**
  ```bash
  ./scripts/install_helper.sh --modal-url https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run
  ```

### Gỡ cài đặt hoàn toàn

Bước 1: Gỡ Scheduled Task / shortcut Startup / systemd unit / LaunchAgent:

- **Windows:**
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Uninstall
  ```
- **Linux / macOS:**
  ```bash
  ./scripts/install_helper.sh --uninstall
  ```

Bước 2: Lệnh gỡ cài đặt giữ lại thư mục cấu hình và log để tiện tra cứu. Nếu muốn xóa sạch hoàn toàn, chạy thêm:

- **Windows (PowerShell):**
  ```powershell
  Remove-Item -LiteralPath "$env:LOCALAPPDATA\ChildSafeAVT" -Recurse -Force
  ```
- **Linux:**
  ```bash
  rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/childsafe-avt" "${XDG_STATE_HOME:-$HOME/.local/state}/childsafe-avt"
  ```
- **macOS:**
  ```bash
  rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/childsafe-avt" "$HOME/Library/Logs/ChildSafeAVT"
  ```
