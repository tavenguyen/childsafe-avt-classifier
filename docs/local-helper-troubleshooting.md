# Khắc phục sự cố ChildSafe AVT Local Helper

Tài liệu này dành cho người dùng, người demo và lập trình viên chạy ChildSafe AVT Chrome Extension kèm Local Helper trên Windows, Linux hoặc macOS. Mục tiêu là kiểm tra nhanh và xử lý dứt điểm lỗi cài đặt, chạy ngầm hoặc kết nối tới Modal GPU backend.

Khi gặp lỗi, chạy `-Status` (Windows) hoặc `--status` (Linux/macOS), đọc `helper.log`, và kiểm tra Backend URL trong Extension Popup (`http://127.0.0.1:8000` hoặc cổng bạn đã đổi). Khi gửi báo lỗi, không gửi file `helper.env` vì file này có thể chứa `CHILDSAFE_DEMO_ACCESS_CODE`.

## 1. Tra cứu nhanh theo triệu chứng

| Triệu chứng | Mục xử lý |
|---|---|
| Popup báo "Chưa sẵn sàng (lỗi)" hoặc không đánh thức được server | [Mục 3](#3-popup-báo-chưa-sẵn-sàng-lỗi-hoặc-không-đánh-thức-được-server) |
| Báo lỗi `Port 8000 on 127.0.0.1 is already in use` | [Mục 4](#4-trùng-cổng-8000) |
| Thiếu `uv`, `ffmpeg`, `node` hoặc `deno` | [Mục 5](#5-thiếu-công-cụ-nền-uv-ffmpeg-node-deno) |
| Lỗi `ExecutionPolicy`, Scheduled Task, quyền Admin, proxy/VPN hoặc nháy terminal trên Windows | [Mục 6](#6-sự-cố-trên-windows) |
| Linux thiếu `systemd --user` (WSL/container) hoặc macOS `launchd` không thấy Homebrew | [Mục 7](#7-sự-cố-trên-linux-và-macos) |
| YouTube lỗi format, tải chậm hoặc báo Livestream không hỗ trợ | [Mục 8](#8-youtube-lỗi-format-tải-chậm-hoặc-livestream-không-hỗ-trợ) |
| Cần dừng tạm, cập nhật Modal URL hoặc gỡ cài đặt | [Mục 9](#9-dừng-tạm-cập-nhật-modal-url-và-gỡ-cài-đặt) |

## 2. Kiểm tra trạng thái và xem log

Lệnh trạng thái báo service có đang chạy và `/healthz` có trả về `mode=local_helper` hay không.

### Windows (PowerShell)

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Status
Get-Content -LiteralPath "$env:LOCALAPPDATA\ChildSafeAVT\helper.log" -Tail 40
Get-Content -LiteralPath "$env:LOCALAPPDATA\ChildSafeAVT\install.log" -Tail 40
```

- Config: `%LOCALAPPDATA%\ChildSafeAVT\helper.env`
- Log chạy ngầm: `%LOCALAPPDATA%\ChildSafeAVT\helper.log` (tự xoay vòng ở `2 MB`)
- Log cài đặt: `%LOCALAPPDATA%\ChildSafeAVT\install.log`
- Scheduled Task: `ChildSafeAVT_LocalHelper`
- Shortcut dự phòng: `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ChildSafeAVT Local Helper.lnk`

### Linux

```bash
./scripts/install_helper.sh --status
tail -n 40 "${XDG_STATE_HOME:-$HOME/.local/state}/childsafe-avt/helper.log"
```

- Unit `systemd --user`: `~/.config/systemd/user/childsafe-avt-helper.service`
- Config: `${XDG_CONFIG_HOME:-$HOME/.config}/childsafe-avt/helper.env`
- Log: `${XDG_STATE_HOME:-$HOME/.local/state}/childsafe-avt/helper.log`

### macOS

```bash
./scripts/install_helper.sh --status
tail -n 40 "$HOME/Library/Logs/ChildSafeAVT/helper.log"
tail -n 40 "$HOME/Library/Logs/ChildSafeAVT/helper.stderr.log"
```

- LaunchAgent: `~/Library/LaunchAgents/com.childsafe.avt.helper.plist` (`com.childsafe.avt.helper`)
- Config: `${XDG_CONFIG_HOME:-$HOME/.config}/childsafe-avt/helper.env`
- Log: `~/Library/Logs/ChildSafeAVT/helper.log` và `~/Library/Logs/ChildSafeAVT/helper.stderr.log`

> Chỉ đính kèm `helper.log` hoặc `install.log` khi báo lỗi. Tuyệt đối không chia sẻ `helper.env`.

## 3. Popup báo "Chưa sẵn sàng (lỗi)" hoặc không đánh thức được server

1. Kiểm tra helper có đang chạy bằng `-Status` hoặc `--status`. Nếu báo `NOT RUNNING` hoặc `FAILED`, chạy lại installer ở [Mục 9](#9-dừng-tạm-cập-nhật-modal-url-và-gỡ-cài-đặt) và đọc `helper.log`.
2. Đợi Modal thức dậy. Container Modal ngủ sau `180 s` rảnh và mất khoảng `~24.1 s` để cold-start; bấm **Wake server** (*Đánh thức server*) trong Popup rồi chờ vài giây trước khi mở lại video.
3. Đối chiếu `DEMO_ACCESS_CODE`. Nếu backend bật xác thực demo code, mã trong `helper.env` phải khớp với mã trên Modal. Chạy lại installer kèm `-PromptDemoCode` (Windows) hoặc `--demo-code <CODE>` (Linux/macOS).
4. Kiểm tra hai URL. Backend URL trong Extension Popup phải trỏ về helper cục bộ (`http://127.0.0.1:8000` hoặc cổng đã đổi). Còn `-ModalUrl` / `--modal-url` mặc định là `https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run`. Nếu tự deploy Modal, URL phải có dạng `https://*.modal.run`, `https://*.trycloudflare.com` hoặc `http://127.0.0.1:<port>`, không kèm path, query string hay fragment.

## 4. Trùng cổng `8000`

Lỗi `Port 8000 on 127.0.0.1 is already in use` xảy ra khi một tiến trình khác (ví dụ `local_mock` hoặc helper từ repo khác) đang giữ cổng `8000`.

Tìm PID đang nghe trên cổng `8000`:

- Windows (PowerShell):
  ```powershell
  Get-NetTCPConnection -LocalPort 8000 -State Listen | Select-Object LocalAddress, LocalPort, OwningProcess
  Get-Process -Id <PID>
  ```
- Linux / macOS:
  ```bash
  lsof -iTCP:8000 -sTCP:LISTEN
  ```

Nếu không muốn tắt tiến trình cũ, cài helper sang cổng `8080`:

- Windows:
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Port 8080
  ```
- Linux / macOS:
  ```bash
  ./scripts/install_helper.sh --port 8080
  ```

Sau đó mở Extension Popup, đổi Backend URL thành `http://127.0.0.1:8080`, bấm **Save**, rồi bấm **Wake server**. Khi kiểm tra trạng thái cổng khác mặc định trên Windows, truyền thêm `-Port 8080`:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Status -Port 8080
```

## 5. Thiếu công cụ nền (`uv`, `ffmpeg`, `node`, `deno`)

Installer bắt buộc có `uv` và `ffmpeg`. Một số video YouTube cần thêm `node` hoặc `deno` để `yt-dlp` giải JS challenge.

- Windows (PowerShell):
  ```powershell
  winget install --id=astral-sh.uv -e
  winget install Gyan.FFmpeg
  ```
  Nếu `yt-dlp` cần JS runtime, cài thêm `winget install OpenJS.NodeJS.LTS` hoặc `winget install DenoLand.Deno`.
- Ubuntu / Debian:
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  sudo apt install -y ffmpeg
  ```
- macOS (Homebrew):
  ```bash
  brew install uv ffmpeg
  ```

Cài xong, đóng rồi mở lại terminal để nhận `PATH` mới, sau đó chạy lại installer.

Service nền (`systemd`, `launchd`) không nạp đầy đủ `.bashrc` hay `.zshrc`. Trên Linux/macOS, `scripts/install_helper.sh` dò đường dẫn `ffmpeg`, `node`, `deno` lúc cài và ghi thẳng vào `PATH` của service. Nếu bạn cài thêm công cụ sau này, chạy lại `scripts/install_helper.sh` để cập nhật `PATH`.

## 6. Sự cố trên Windows

### `ExecutionPolicy` chặn chạy script

Chạy installer bằng cờ `-ExecutionPolicy Bypass`:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1
```

Cờ này chỉ mở quyền trong phiên PowerShell đang chạy lệnh, không đổi `ExecutionPolicy` của máy.

### Group Policy chặn tạo Scheduled Task

Trên máy công ty hoặc trường học, Group Policy có thể chặn `Register-ScheduledTask`. Khi đó installer tự chuyển sang tạo shortcut `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ChildSafeAVT Local Helper.lnk` trỏ thẳng tới `pythonw.exe` trong `.venv`. Kiểm tra shortcut bằng lệnh:

```powershell
Get-Item ([IO.Path]::Combine([Environment]::GetFolderPath("Startup"), "ChildSafeAVT Local Helper.lnk"))
```

### Chạy nhầm bằng quyền Administrator

Không chạy installer bằng **Run as Administrator**. Quyền Admin có thể tạo config hoặc Scheduled Task lệch profile người dùng và ACL. Đóng cửa sổ Admin, mở PowerShell thường rồi chạy lại lệnh cài.

### Chạy thử và nhập mã demo an toàn

Dùng `-WhatIf` để xem trước thay đổi mà không ghi file hay tạo task:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -WhatIf
```

Dùng `-PromptDemoCode` để nhập `DEMO_ACCESS_CODE` ẩn ký tự, tránh lưu mã vào lịch sử PSReadLine:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -PromptDemoCode
```

### Proxy hệ thống, VPN hoặc Clash chặn `127.0.0.1`

Installer đặt `Proxy = $null` khi gọi `/healthz` cục bộ nên không đi qua system proxy. Nếu Chrome vẫn chuyển hướng `127.0.0.1` qua VPN/proxy, thêm `127.0.0.1;localhost` vào danh sách bypass proxy trong Windows Settings hoặc cấu hình VPN/Clash.

### Nháy cửa sổ terminal đen khi xem YouTube

`scripts/local_helper.py` truyền cờ `CREATE_NO_WINDOW` khi gọi `ffmpeg` và `yt-dlp` dưới `pythonw.exe`. Nếu vẫn thấy cửa sổ đen chớp lên, chạy `git pull` để lấy bản mới rồi chạy lại installer.

## 7. Sự cố trên Linux và macOS

### Linux, WSL hoặc container không có `systemd --user`

Khi `scripts/install_helper.sh` báo `systemd --user is not available`, file `helper.env` vẫn đã được ghi với quyền `600` tại `${XDG_CONFIG_HOME:-$HOME/.config}/childsafe-avt/helper.env`. Chạy helper thủ công ở nền bằng `nohup`:

```bash
nohup "$(pwd)/.venv/bin/python" "$(pwd)/scripts/local_helper.py" \
  --env-file "${XDG_CONFIG_HOME:-$HOME/.config}/childsafe-avt/helper.env" \
  --log-file "${XDG_STATE_HOME:-$HOME/.local/state}/childsafe-avt/helper.log" \
  >/dev/null 2>&1 &
```

### macOS Apple Silicon (`launchd` thiếu `/opt/homebrew/bin`)

`scripts/install_helper.sh` tự thêm `/opt/homebrew/bin` vào `EnvironmentVariables.PATH` trong `~/Library/LaunchAgents/com.childsafe.avt.helper.plist`. Nếu helper không khởi động hoặc không tìm thấy `ffmpeg`, kiểm tra LaunchAgent và log lỗi chuẩn:

```bash
launchctl print "gui/$(id -u)/com.childsafe.avt.helper"
tail -n 40 "$HOME/Library/Logs/ChildSafeAVT/helper.stderr.log"
```

Nếu bạn mới cài hoặc nâng cấp `ffmpeg`, `node` hay `deno`, chạy lại `./scripts/install_helper.sh` để tạo lại `.plist` và nạp lại service.

## 8. YouTube lỗi format, tải chậm hoặc Livestream không hỗ trợ

YouTube hay đổi format và chữ ký luồng media. Khi video báo lỗi format hoặc tải chậm bất thường, cập nhật `yt-dlp` rồi chạy lại installer để tiến trình nền nạp bản mới:

```bash
uv sync --extra helper --upgrade-package yt-dlp
```

Local Helper chỉ cắt chunk cho video VOD có thời lượng cố định. Với Livestream, bấm nút **Xem livestream (tắt tạm phiên này)** trên màn hình overlay `UNSUPPORTED_LIVESTREAM` của trình phát video.

## 9. Dừng tạm, cập nhật Modal URL và gỡ cài đặt

Dừng tạm (giữ nguyên cấu hình và service):

- Windows: `powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Stop`
- Linux / macOS: `./scripts/install_helper.sh --stop`

Khởi động lại hoặc đổi Modal URL (installer tự dừng phiên cũ, cập nhật `helper.env` và chạy lại service):

- Windows:
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -ModalUrl https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run
  ```
- Linux / macOS:
  ```bash
  ./scripts/install_helper.sh --modal-url https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run
  ```

Gỡ service:

- Windows: `powershell -ExecutionPolicy Bypass -File .\scripts\install_helper.ps1 -Uninstall`
- Linux / macOS: `./scripts/install_helper.sh --uninstall`

Xóa sạch thư mục cấu hình và log còn giữ lại (tùy chọn):

- Windows (PowerShell):
  ```powershell
  Remove-Item -LiteralPath "$env:LOCALAPPDATA\ChildSafeAVT" -Recurse -Force
  ```
- Linux:
  ```bash
  rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/childsafe-avt" "${XDG_STATE_HOME:-$HOME/.local/state}/childsafe-avt"
  ```
- macOS:
  ```bash
  rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/childsafe-avt" "$HOME/Library/Logs/ChildSafeAVT"
  ```
