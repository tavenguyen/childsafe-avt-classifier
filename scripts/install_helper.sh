#!/usr/bin/env bash
# Installs (or uninstalls) the ChildSafe AVT Local Helper Service on Linux (systemd --user)
# or macOS (launchd). No sudo required.
set -euo pipefail

MODAL_URL="https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run"
PORT="8000"
DEMO_CODE=""
UNINSTALL="0"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --modal-url)
      MODAL_URL="${2:-}"
      shift 2
      ;;
    --port)
      PORT="${2:-}"
      shift 2
      ;;
    --demo-code)
      DEMO_CODE="${2:-}"
      shift 2
      ;;
    --uninstall)
      UNINSTALL="1"
      shift
      ;;
    -h|--help)
      echo "Usage: $0 [--modal-url URL] [--port PORT] [--demo-code CODE] [--uninstall]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
CONFIG_DIR="${HOME}/.config/childsafe-avt"
ENV_FILE="${CONFIG_DIR}/helper.env"
OS_NAME="$(uname -s)"

SYSTEMD_DIR="${HOME}/.config/systemd/user"
SERVICE_NAME="childsafe-helper.service"
SERVICE_PATH="${SYSTEMD_DIR}/${SERVICE_NAME}"

LAUNCHD_DIR="${HOME}/Library/LaunchAgents"
PLIST_LABEL="com.childsafe.helper"
PLIST_PATH="${LAUNCHD_DIR}/${PLIST_LABEL}.plist"

if [[ "${UNINSTALL}" == "1" ]]; then
  if [[ "${OS_NAME}" == "Linux" ]]; then
    if command -v systemctl >/dev/null 2>&1; then
      systemctl --user disable --now "${SERVICE_NAME}" >/dev/null 2>&1 || true
    fi
    rm -f "${SERVICE_PATH}"
    if command -v systemctl >/dev/null 2>&1; then
      systemctl --user daemon-reload >/dev/null 2>&1 || true
    fi
    echo "Removed systemd user service: ${SERVICE_PATH}"
  elif [[ "${OS_NAME}" == "Darwin" ]]; then
    if [[ -f "${PLIST_PATH}" ]]; then
      launchctl unload -w "${PLIST_PATH}" >/dev/null 2>&1 || true
      rm -f "${PLIST_PATH}"
    fi
    echo "Removed launchd agent: ${PLIST_PATH}"
  fi
  rm -f "${ENV_FILE}"
  echo "Removed config file: ${ENV_FILE}"
  echo "ChildSafe Local Helper uninstalled."
  exit 0
fi

# Validate port
if ! [[ "${PORT}" =~ ^[0-9]+$ ]] || (( PORT < 1024 || PORT > 65535 )); then
  echo "Error: --port must be an integer between 1024 and 65535." >&2
  exit 2
fi

# Validate modal URL
MODAL_URL="${MODAL_URL%/}"
if [[ ! "${MODAL_URL}" =~ ^https://[A-Za-z0-9.-]+\.(modal\.run|trycloudflare\.com)$ ]] && \
   [[ ! "${MODAL_URL}" =~ ^http://(127\.0\.0\.1|localhost):[0-9]{1,5}$ ]]; then
  echo "Error: --modal-url must be https://*.modal.run, https://*.trycloudflare.com, or http://127.0.0.1:<port>." >&2
  exit 2
fi

# Check prerequisites
if ! command -v uv >/dev/null 2>&1; then
  echo "Error: uv is not installed. Install via: curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
  exit 1
fi
UV_BIN="$(command -v uv)"

if ! command -v ffmpeg >/dev/null 2>&1; then
  if [[ "${OS_NAME}" == "Darwin" ]]; then
    echo "Error: ffmpeg is not installed. Install via: brew install ffmpeg" >&2
  else
    echo "Error: ffmpeg is not installed. Install via: sudo apt install ffmpeg" >&2
  fi
  exit 1
fi

# Install helper dependencies
echo "Syncing Python helper dependencies with uv..."
(cd "${REPO_ROOT}" && "${UV_BIN}" sync --extra helper)

# Write helper.env with chmod 600 (never echo DEMO_CODE)
mkdir -p "${CONFIG_DIR}"
umask 077
{
  printf 'CHILDSAFE_MODAL_URL=%s\n' "${MODAL_URL}"
  printf 'CHILDSAFE_HELPER_PORT=%s\n' "${PORT}"
  if [[ -n "${DEMO_CODE}" ]]; then
    printf 'CHILDSAFE_DEMO_ACCESS_CODE=%s\n' "${DEMO_CODE}"
  fi
} > "${ENV_FILE}"
chmod 600 "${ENV_FILE}"

if [[ "${OS_NAME}" == "Linux" ]]; then
  mkdir -p "${SYSTEMD_DIR}"
  cat > "${SERVICE_PATH}" <<EOF
[Unit]
Description=ChildSafe AVT Local Helper Service
After=network-online.target

[Service]
Type=simple
WorkingDirectory=${REPO_ROOT}
EnvironmentFile=${ENV_FILE}
ExecStart=${UV_BIN} run python scripts/local_helper.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now "${SERVICE_NAME}"
  echo "Installed and started systemd user service: ${SERVICE_PATH}"
  echo "Check status: systemctl --user status ${SERVICE_NAME}"
elif [[ "${OS_NAME}" == "Darwin" ]]; then
  mkdir -p "${LAUNCHD_DIR}"
  cat > "${PLIST_PATH}" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${PLIST_LABEL}</string>
  <key>WorkingDirectory</key>
  <string>${REPO_ROOT}</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/sh</string>
    <string>-c</string>
    <string>set -a &amp;&amp; . "${ENV_FILE}" &amp;&amp; set +a &amp;&amp; exec "${UV_BIN}" run python scripts/local_helper.py</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
</dict>
</plist>
EOF
  launchctl unload -w "${PLIST_PATH}" >/dev/null 2>&1 || true
  launchctl load -w "${PLIST_PATH}"
  echo "Installed and started launchd agent: ${PLIST_PATH}"
else
  echo "Unsupported OS: ${OS_NAME}. Run manually: uv run python scripts/local_helper.py" >&2
  exit 1
fi

echo "ChildSafe Local Helper listening on http://127.0.0.1:${PORT}"
echo "Config saved (mode 600): ${ENV_FILE}"
