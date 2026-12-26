#!/usr/bin/env bash
# Installs, inspects, stops, or uninstalls the ChildSafe AVT Local Helper Service
# on Linux (systemd --user) or macOS (launchd). No sudo required.
set -euo pipefail

MODAL_URL="https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run"
PORT="8000"
PORT_EXPLICIT="0"
DEMO_CODE=""
EXTENSION_ID=""
ACTION="install"

usage() {
  cat <<EOF
Usage: $0 [options]

Options:
  --modal-url URL      Modal backend URL (default: ${MODAL_URL})
  --port PORT          Local helper port, 1024..65535 (default: 8000)
  --demo-code CODE     Optional demo access code
  --extension-id ID    Optional browser extension ID
  --status             Report service state and check /healthz (exit 0 if healthy)
  --stop               Stop the running service without removing config or unit files
  --uninstall          Stop/disable service and delete unit/plist file (keeps config dir)
  -h, --help           Show this help message
EOF
}

require_arg() {
  if [[ $# -lt 2 ]]; then
    echo "Error: $1 requires a value." >&2
    exit 2
  fi
}

validate_no_control_chars() {
  local flag_name="$1"
  local value="$2"
  local stripped
  if [[ "${value}" == *$'\r'* || "${value}" == *$'\n'* ]]; then
    echo "Error: ${flag_name} must not contain newline or carriage return characters." >&2
    exit 2
  fi
  stripped="$(LC_ALL=C printf '%s' "${value}" | tr -d '[:cntrl:]')"
  if [[ "${stripped}" != "${value}" ]]; then
    echo "Error: ${flag_name} must not contain control characters." >&2
    exit 2
  fi
}

xml_escape() {
  local input="$1"
  local out=""
  local ch
  local i
  for (( i = 0; i < ${#input}; i++ )); do
    ch="${input:i:1}"
    case "${ch}" in
      '&') out="${out}&amp;" ;;
      '<') out="${out}&lt;" ;;
      '>') out="${out}&gt;" ;;
      '"') out="${out}&quot;" ;;
      "'") out="${out}&apos;" ;;
      *)   out="${out}${ch}" ;;
    esac
  done
  printf '%s' "${out}"
}

add_path_dir() {
  local current="$1"
  local dir="$2"
  if [[ -z "${dir}" ]]; then
    printf '%s' "${current}"
    return
  fi
  dir="${dir%/}"
  [[ -z "${dir}" ]] && dir="/"
  if [[ -z "${current}" ]]; then
    printf '%s' "${dir}"
    return
  fi
  case ":${current}:" in
    *":${dir}:"*) printf '%s' "${current}" ;;
    *)            printf '%s:%s' "${current}" "${dir}" ;;
  esac
}

build_helper_path() {
  local result=""
  local bin_name bin_path bin_dir dir
  local IFS_OLD="${IFS}"

  for bin_name in ffmpeg node deno; do
    if bin_path="$(command -v "${bin_name}" 2>/dev/null || true)" && [[ -n "${bin_path}" ]]; then
      bin_dir="$(dirname "${bin_path}")"
      result="$(add_path_dir "${result}" "${bin_dir}")"
    fi
  done

  if [[ "${OS_NAME}" == "Darwin" ]]; then
    for dir in /opt/homebrew/bin /usr/local/bin /usr/bin /bin /usr/sbin /sbin; do
      result="$(add_path_dir "${result}" "${dir}")"
    done
  else
    IFS=':'
    for dir in ${PATH:-}; do
      result="$(add_path_dir "${result}" "${dir}")"
    done
    IFS="${IFS_OLD}"
    for dir in /usr/local/bin /usr/bin /bin /usr/sbin /sbin; do
      result="$(add_path_dir "${result}" "${dir}")"
    done
  fi

  printf '%s' "${result}"
}

find_python() {
  if [[ -x "${VENV_PYTHON}" ]]; then
    printf '%s' "${VENV_PYTHON}"
    return 0
  fi
  if command -v python3 >/dev/null 2>&1; then
    command -v python3
    return 0
  fi
  if command -v python >/dev/null 2>&1; then
    command -v python
    return 0
  fi
  return 1
}

read_port_from_env() {
  local env_file="$1"
  local py_bin="$2"
  "${py_bin}" - "${env_file}" <<'PY'
import sys
from pathlib import Path

env_path = Path(sys.argv[1])
if not env_path.is_file():
    sys.exit(0)
try:
    for raw in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("CHILDSAFE_HELPER_PORT="):
            val = line.split("=", 1)[1].strip()
            if val.isdigit():
                port = int(val)
                if 1024 <= port <= 65535:
                    print(port)
            break
except OSError:
    pass
PY
}

check_healthz() {
  local py_bin="$1"
  local port="$2"
  "${py_bin}" - "${port}" <<'PY'
import json
import sys
import urllib.request

port = int(sys.argv[1])
url = f"http://127.0.0.1:{port}/healthz"
try:
    with urllib.request.urlopen(url, timeout=2.0) as resp:
        if resp.status != 200:
            sys.exit(1)
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if isinstance(data, dict) and data.get("mode") == "local_helper":
            sys.exit(0)
except Exception:
    pass
sys.exit(1)
PY
}

check_port_collision() {
  local py_bin="$1"
  local port="$2"
  "${py_bin}" - "${port}" <<'PY'
import json
import socket
import sys
import urllib.request

port = int(sys.argv[1])
sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.settimeout(1.0)
try:
    in_use = sock.connect_ex(("127.0.0.1", port)) == 0
finally:
    sock.close()

if not in_use:
    sys.exit(0)

url = f"http://127.0.0.1:{port}/healthz"
try:
    with urllib.request.urlopen(url, timeout=2.0) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if isinstance(data, dict) and data.get("mode") == "local_helper":
            sys.exit(0)
except Exception:
    pass

sys.exit(1)
PY
}

wait_for_healthz() {
  local py_bin="$1"
  local port="$2"
  local attempt
  for (( attempt = 1; attempt <= 20; attempt++ )); do
    if check_healthz "${py_bin}" "${port}"; then
      return 0
    fi
    sleep 0.5
  done
  return 1
}

tail_if_exists() {
  local label="$1"
  local path="$2"
  if [[ -f "${path}" ]]; then
    echo "--- Last 20 lines of ${label} (${path}) ---" >&2
    tail -n 20 "${path}" >&2 || true
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --modal-url)
      require_arg "$@"
      MODAL_URL="$2"
      shift 2
      ;;
    --port)
      require_arg "$@"
      PORT="$2"
      PORT_EXPLICIT="1"
      shift 2
      ;;
    --demo-code)
      require_arg "$@"
      DEMO_CODE="$2"
      shift 2
      ;;
    --extension-id)
      require_arg "$@"
      EXTENSION_ID="$2"
      shift 2
      ;;
    --status)
      ACTION="status"
      shift
      ;;
    --stop)
      ACTION="stop"
      shift
      ;;
    --uninstall)
      ACTION="uninstall"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
VENV_PYTHON="${REPO_ROOT}/.venv/bin/python"
OS_NAME="$(uname -s)"

CONFIG_DIR="${XDG_CONFIG_HOME:-${HOME}/.config}/childsafe-avt"
ENV_FILE="${CONFIG_DIR}/helper.env"

SYSTEMD_DIR="${XDG_CONFIG_HOME:-${HOME}/.config}/systemd/user"
SERVICE_NAME="childsafe-avt-helper.service"
SERVICE_PATH="${SYSTEMD_DIR}/${SERVICE_NAME}"

LAUNCHD_DIR="${HOME}/Library/LaunchAgents"
PLIST_LABEL="com.childsafe.avt.helper"
PLIST_PATH="${LAUNCHD_DIR}/${PLIST_LABEL}.plist"

if [[ "${OS_NAME}" == "Darwin" ]]; then
  LOG_DIR="${HOME}/Library/Logs/ChildSafeAVT"
  STDOUT_LOG="${LOG_DIR}/helper.stdout.log"
  STDERR_LOG="${LOG_DIR}/helper.stderr.log"
else
  LOG_DIR="${XDG_STATE_HOME:-${HOME}/.local/state}/childsafe-avt"
  STDOUT_LOG=""
  STDERR_LOG=""
fi
LOG_FILE="${LOG_DIR}/helper.log"

stop_service() {
  if [[ "${OS_NAME}" == "Linux" ]]; then
    if command -v systemctl >/dev/null 2>&1; then
      systemctl --user stop "${SERVICE_NAME}" >/dev/null 2>&1 || true
      echo "Stopped systemd user service: ${SERVICE_NAME}"
    else
      echo "Warning: systemctl not found; cannot stop ${SERVICE_NAME}." >&2
    fi
  elif [[ "${OS_NAME}" == "Darwin" ]]; then
    local domain_target="gui/$(id -u)"
    if ! launchctl bootout "${domain_target}/${PLIST_LABEL}" >/dev/null 2>&1; then
      if [[ -f "${PLIST_PATH}" ]]; then
        launchctl unload "${PLIST_PATH}" >/dev/null 2>&1 || true
      fi
    fi
    echo "Stopped launchd agent: ${PLIST_LABEL}"
  else
    echo "Unsupported OS: ${OS_NAME}" >&2
    exit 1
  fi
}

if [[ "${ACTION}" == "stop" ]]; then
  stop_service
  echo "Config preserved: ${ENV_FILE}"
  exit 0
fi

if [[ "${ACTION}" == "uninstall" ]]; then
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
    DOMAIN_TARGET="gui/$(id -u)"
    launchctl bootout "${DOMAIN_TARGET}/${PLIST_LABEL}" >/dev/null 2>&1 || true
    if [[ -f "${PLIST_PATH}" ]]; then
      launchctl unload -w "${PLIST_PATH}" >/dev/null 2>&1 || true
      rm -f "${PLIST_PATH}"
    fi
    echo "Removed launchd agent: ${PLIST_PATH}"
  else
    echo "Unsupported OS: ${OS_NAME}" >&2
    exit 1
  fi
  echo "Config directory kept: ${CONFIG_DIR}"
  if [[ -f "${ENV_FILE}" ]]; then
    echo "Existing config file retained: ${ENV_FILE}"
  fi
  echo "ChildSafe Local Helper uninstalled."
  exit 0
fi

if [[ "${ACTION}" == "status" ]]; then
  if [[ "${PORT_EXPLICIT}" == "1" ]]; then
    if ! [[ "${PORT}" =~ ^[0-9]+$ ]] || (( PORT < 1024 || PORT > 65535 )); then
      echo "Error: --port must be an integer between 1024 and 65535." >&2
      exit 2
    fi
  elif PY_STATUS="$(find_python)"; then
    DETECTED_PORT="$(read_port_from_env "${ENV_FILE}" "${PY_STATUS}")"
    if [[ -n "${DETECTED_PORT}" ]]; then
      PORT="${DETECTED_PORT}"
    fi
  fi

  if [[ "${OS_NAME}" == "Linux" ]]; then
    if command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; then
      STATE="$(systemctl --user is-active "${SERVICE_NAME}" 2>/dev/null || true)"
      echo "Service (${SERVICE_NAME}): ${STATE:-unknown}"
    else
      echo "Service (${SERVICE_NAME}): systemd --user unavailable"
    fi
  elif [[ "${OS_NAME}" == "Darwin" ]]; then
    DOMAIN_TARGET="gui/$(id -u)"
    if launchctl print "${DOMAIN_TARGET}/${PLIST_LABEL}" >/dev/null 2>&1; then
      echo "Service (${PLIST_LABEL}): loaded"
    else
      echo "Service (${PLIST_LABEL}): not loaded"
    fi
  else
    echo "Service: unsupported OS (${OS_NAME})"
  fi

  if ! PY_STATUS="$(find_python)"; then
    echo "Health check: Python interpreter not found (cannot query /healthz)." >&2
    exit 1
  fi

  if check_healthz "${PY_STATUS}" "${PORT}"; then
    echo "Health check: OK (http://127.0.0.1:${PORT}/healthz mode=local_helper)"
    exit 0
  else
    echo "Health check: FAILED (http://127.0.0.1:${PORT}/healthz)"
    exit 1
  fi
fi

# Validate inputs strictly (S2)
validate_no_control_chars "--modal-url" "${MODAL_URL}"
validate_no_control_chars "--demo-code" "${DEMO_CODE}"
validate_no_control_chars "--extension-id" "${EXTENSION_ID}"

if ! [[ "${PORT}" =~ ^[0-9]+$ ]] || (( PORT < 1024 || PORT > 65535 )); then
  echo "Error: --port must be an integer between 1024 and 65535." >&2
  exit 2
fi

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

if [[ ! -x "${VENV_PYTHON}" ]]; then
  echo "Error: Expected virtualenv Python at '${VENV_PYTHON}', but it was not found or is not executable." >&2
  exit 1
fi

# Foreign port collision check (C5)
if ! check_port_collision "${VENV_PYTHON}" "${PORT}"; then
  echo "Error: Port ${PORT} on 127.0.0.1 is already in use by a non-ChildSafe process. Choose another --port or stop that process." >&2
  exit 1
fi

# Prepare config and log directories safely (S3)
umask 077
mkdir -p "${CONFIG_DIR}" "${LOG_DIR}"
chmod 700 "${CONFIG_DIR}" "${LOG_DIR}"

# Write helper.env atomically with allowlisted keys only (S3; never echo DEMO_CODE)
TMP_ENV=""
cleanup_tmp() {
  if [[ -n "${TMP_ENV}" && -f "${TMP_ENV}" ]]; then
    rm -f "${TMP_ENV}"
  fi
}
trap cleanup_tmp EXIT

TMP_ENV="$(mktemp "${CONFIG_DIR}/helper.env.XXXXXX")"
{
  printf 'CHILDSAFE_MODAL_URL=%s\n' "${MODAL_URL}"
  printf 'CHILDSAFE_HELPER_PORT=%s\n' "${PORT}"
  if [[ -n "${DEMO_CODE}" ]]; then
    printf 'CHILDSAFE_DEMO_ACCESS_CODE=%s\n' "${DEMO_CODE}"
  fi
  if [[ -n "${EXTENSION_ID}" ]]; then
    printf 'CHILDSAFE_ALLOWED_EXTENSION_ID=%s\n' "${EXTENSION_ID}"
  fi
} > "${TMP_ENV}"
chmod 600 "${TMP_ENV}"
mv -f "${TMP_ENV}" "${ENV_FILE}"
TMP_ENV=""

# Build enriched PATH for background service (C2)
HELPER_PATH="$(build_helper_path)"

if [[ "${OS_NAME}" == "Linux" ]]; then
  if ! command -v systemctl >/dev/null 2>&1 || ! systemctl --user show-environment >/dev/null 2>&1; then
    echo "Warning: systemd --user is not available in this environment (e.g., WSL/container without user systemd)." >&2
    echo "Config saved (mode 600): ${ENV_FILE}" >&2
    echo "Run manually in the background:" >&2
    echo "  nohup \"${VENV_PYTHON}\" \"${REPO_ROOT}/scripts/local_helper.py\" --env-file \"${ENV_FILE}\" --log-file \"${LOG_FILE}\" >/dev/null 2>&1 &" >&2
    exit 1
  fi

  mkdir -p "${SYSTEMD_DIR}"
  cat > "${SERVICE_PATH}" <<EOF
[Unit]
Description=ChildSafe AVT Local Helper Service
After=network-online.target
StartLimitIntervalSec=60
StartLimitBurst=5

[Service]
Type=simple
WorkingDirectory=${REPO_ROOT}
Environment="PATH=${HELPER_PATH}"
ExecStart="${VENV_PYTHON}" "${REPO_ROOT}/scripts/local_helper.py" --env-file "${ENV_FILE}" --log-file "${LOG_FILE}"
Restart=on-failure
RestartSec=5
Nice=10
MemoryMax=512M
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now "${SERVICE_NAME}"
  systemctl --user restart "${SERVICE_NAME}"
  ACTIVE_SERVICE="${SERVICE_NAME}"
elif [[ "${OS_NAME}" == "Darwin" ]]; then
  mkdir -p "${LAUNCHD_DIR}"
  ESC_LABEL="$(xml_escape "${PLIST_LABEL}")"
  ESC_WORKDIR="$(xml_escape "${REPO_ROOT}")"
  ESC_PYTHON="$(xml_escape "${VENV_PYTHON}")"
  ESC_SCRIPT="$(xml_escape "${REPO_ROOT}/scripts/local_helper.py")"
  ESC_ENV_FILE="$(xml_escape "${ENV_FILE}")"
  ESC_LOG_FILE="$(xml_escape "${LOG_FILE}")"
  ESC_PATH="$(xml_escape "${HELPER_PATH}")"
  ESC_STDOUT_LOG="$(xml_escape "${STDOUT_LOG}")"
  ESC_STDERR_LOG="$(xml_escape "${STDERR_LOG}")"

  cat > "${PLIST_PATH}" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${ESC_LABEL}</string>
  <key>WorkingDirectory</key>
  <string>${ESC_WORKDIR}</string>
  <key>ProgramArguments</key>
  <array>
    <string>${ESC_PYTHON}</string>
    <string>${ESC_SCRIPT}</string>
    <string>--env-file</string>
    <string>${ESC_ENV_FILE}</string>
    <string>--log-file</string>
    <string>${ESC_LOG_FILE}</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>${ESC_PATH}</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>
  <key>ThrottleInterval</key>
  <integer>10</integer>
  <key>ProcessType</key>
  <string>Background</string>
  <key>StandardOutPath</key>
  <string>${ESC_STDOUT_LOG}</string>
  <key>StandardErrorPath</key>
  <string>${ESC_STDERR_LOG}</string>
</dict>
</plist>
EOF
  DOMAIN_TARGET="gui/$(id -u)"
  launchctl bootout "${DOMAIN_TARGET}/${PLIST_LABEL}" >/dev/null 2>&1 || true
  if ! launchctl bootstrap "${DOMAIN_TARGET}" "${PLIST_PATH}" >/dev/null 2>&1; then
    launchctl unload -w "${PLIST_PATH}" >/dev/null 2>&1 || true
    launchctl load -w "${PLIST_PATH}"
  fi
  ACTIVE_SERVICE="${PLIST_LABEL}"
else
  echo "Unsupported OS: ${OS_NAME}." >&2
  echo "Run manually: \"${VENV_PYTHON}\" \"${REPO_ROOT}/scripts/local_helper.py\" --env-file \"${ENV_FILE}\" --log-file \"${LOG_FILE}\"" >&2
  exit 1
fi

# Post-start /healthz verification (C1)
if ! wait_for_healthz "${VENV_PYTHON}" "${PORT}"; then
  echo "Error: Service '${ACTIVE_SERVICE}' did not become healthy on http://127.0.0.1:${PORT}/healthz within 10s." >&2
  tail_if_exists "helper log" "${LOG_FILE}"
  if [[ -n "${STDERR_LOG}" ]]; then
    tail_if_exists "launchd stderr" "${STDERR_LOG}"
  fi
  exit 1
fi

echo "ChildSafe Local Helper installed and healthy."
echo "  Service: ${ACTIVE_SERVICE}"
echo "  Endpoint: http://127.0.0.1:${PORT}"
echo "  Config (mode 600): ${ENV_FILE}"
echo "  Log: ${LOG_FILE}"
echo "  Manage: $0 --status | --stop | --uninstall"
