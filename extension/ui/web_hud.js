/**
 * ChildSafe AVT - Web Telemetry HUD (Non-YouTube external pages)
 *
 * Strictly off by default (demoHudEnabled === false).
 * Mounts a Shadow DOM overlay matching .cs-hud in shadow_overlay.js
 * only when toggled ON in the extension popup.
 * Uses document.createElement + textContent exclusively (zero innerHTML).
 */
(() => {
  "use strict";

  const HOST_ID = "childsafe-web-hud-host";
  const STORAGE_KEY = "demoHudEnabled";
  const UPDATE_MSG_TYPE = "CHILDSAFE_WEB_HUD_UPDATE";
  const GET_LAST_MSG_TYPE = "GET_WEB_HUD_LAST";
  const YOUTUBE_HOST_RE = /(^|\.)youtube\.com$/i;
  const MAX_DETAIL_LEN = 80;
  const MAX_PROB_ROWS = 8;
  const DANGEROUS_KEYS = new Set(["__proto__", "constructor", "prototype"]);

  function getHostname() {
    try {
      if (typeof location !== "undefined" && typeof location.hostname === "string") {
        return location.hostname.toLowerCase();
      }
    } catch (_) {
      // Ignore location access errors.
    }
    return "";
  }

  function isSkippedHost(hostname) {
    const h = String(hostname || "").trim().toLowerCase().replace(/\.+$/, "");
    return YOUTUBE_HOST_RE.test(h);
  }

  function safeText(value) {
    if (typeof value === "string") return value;
    if (typeof value === "number" || typeof value === "boolean") return String(value);
    return "—";
  }

  function createEl(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = safeText(text);
    return el;
  }

  function clearChildren(node) {
    if (!node) return;
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function truncateDetail(raw) {
    if (typeof raw !== "string") return "";
    const trimmed = raw.trim();
    if (!trimmed) return "";
    return trimmed.length > MAX_DETAIL_LEN
      ? `${trimmed.slice(0, MAX_DETAIL_LEN - 1)}…`
      : trimmed;
  }

  function getDotClass(action) {
    const norm = String(action || "").trim().toUpperCase();
    if (norm === "ALLOW") return "cs-hud-dot cs-dot-green";
    if (norm === "HARD_BLOCK" || norm === "BLUR") return "cs-hud-dot cs-dot-red";
    if (norm === "SKIPPED_COLD" || norm === "WARMING") return "cs-hud-dot cs-dot-amber";
    return "cs-hud-dot cs-dot-cyan";
  }

  function buildStyles() {
    const style = document.createElement("style");
    style.textContent = `
      :host {
        all: initial;
        position: fixed;
        top: 12px;
        right: 12px;
        z-index: 2147483646;
        pointer-events: none;
        display: block;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      }

      *, *::before, *::after {
        box-sizing: border-box;
      }

      .cs-hud {
        min-width: 220px;
        max-width: 310px;
        padding: 10px 12px;
        border-radius: 10px;
        background: rgba(15, 23, 42, 0.88);
        border: 1px solid rgba(56, 189, 248, 0.42);
        color: #e2e8f0;
        font-size: 11px;
        line-height: 1.45;
        text-align: left;
        pointer-events: none;
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
      }

      .cs-hud-header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        margin-bottom: 6px;
      }

      .cs-hud-title-wrap {
        display: flex;
        align-items: center;
        gap: 6px;
        min-width: 0;
      }

      .cs-hud-dot {
        width: 8px;
        height: 8px;
        border-radius: 50%;
        flex-shrink: 0;
        background: #38bdf8;
      }

      .cs-dot-green { background: #22c55e; }
      .cs-dot-amber { background: #f59e0b; }
      .cs-dot-red { background: #ef4444; }
      .cs-dot-cyan { background: #38bdf8; }

      .cs-hud-title {
        font-size: 11px;
        font-weight: 700;
        color: #38bdf8;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        white-space: nowrap;
      }

      .cs-hud-close {
        appearance: none;
        border: 1px solid rgba(148, 163, 184, 0.3);
        background: rgba(30, 41, 59, 0.9);
        color: #cbd5e1;
        border-radius: 5px;
        width: 18px;
        height: 18px;
        line-height: 15px;
        padding: 0;
        font-size: 12px;
        font-weight: 700;
        cursor: pointer;
        pointer-events: auto;
        flex-shrink: 0;
      }

      .cs-hud-close:hover {
        color: #f8fafc;
        border-color: rgba(56, 189, 248, 0.65);
      }

      .cs-hud-placeholder {
        color: #94a3b8;
        font-style: italic;
        padding: 2px 0;
      }

      .cs-hud-row {
        display: flex;
        justify-content: space-between;
        gap: 10px;
        padding: 1px 0;
      }

      .cs-hud-key {
        color: #94a3b8;
        flex-shrink: 0;
      }

      .cs-hud-val {
        color: #f8fafc;
        font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
        font-variant-numeric: tabular-nums;
        font-weight: 600;
        text-align: right;
        word-break: break-word;
      }

      .cs-hud-probs {
        margin-top: 6px;
        padding-top: 6px;
        border-top: 1px solid rgba(148, 163, 184, 0.22);
      }

      .cs-hud-detail {
        margin-top: 5px;
        padding-top: 4px;
        border-top: 1px dashed rgba(148, 163, 184, 0.22);
        color: #cbd5e1;
        font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
        font-size: 10px;
        word-break: break-word;
      }
    `;
    return style;
  }

  class WebHudController {
    constructor() {
      this._enabled = false;
      this._dismissed = false;
      this._lastPayload = null;
      this._host = null;
      this._shadow = null;
      this._dotEl = null;
      this._bodyEl = null;
    }

    _shouldSkip() {
      return isSkippedHost(getHostname());
    }

    _mount() {
      if (this._shouldSkip() || !this._enabled || this._dismissed) return;
      if (typeof document === "undefined" || !document.documentElement) return;
      if (this._host && this._host.isConnected) return;

      const existing =
        typeof document.getElementById === "function"
          ? document.getElementById(HOST_ID)
          : null;
      if (existing && existing.parentNode) {
        existing.parentNode.removeChild(existing);
      }

      const host = document.createElement("div");
      host.id = HOST_ID;
      host.style.position = "fixed";
      host.style.top = "12px";
      host.style.right = "12px";
      host.style.zIndex = "2147483646";
      host.style.pointerEvents = "none";

      let shadow = null;
      if (typeof host.attachShadow === "function") {
        shadow = host.attachShadow({ mode: "closed" });
      }
      const root = shadow || host;

      root.appendChild(buildStyles());

      const card = createEl("div", "cs-hud");
      const header = createEl("div", "cs-hud-header");
      const titleWrap = createEl("div", "cs-hud-title-wrap");
      const dot = createEl("span", "cs-hud-dot cs-dot-cyan");
      const title = createEl("span", "cs-hud-title", "ChildSafe Telemetry");
      titleWrap.appendChild(dot);
      titleWrap.appendChild(title);

      const closeBtn = createEl("button", "cs-hud-close", "×");
      closeBtn.type = "button";
      closeBtn.setAttribute("aria-label", "Ẩn bảng thông số");
      closeBtn.addEventListener("click", () => {
        this._dismissed = true;
        this._unmount();
      });

      header.appendChild(titleWrap);
      header.appendChild(closeBtn);

      const body = createEl("div", "cs-hud-body");
      card.appendChild(header);
      card.appendChild(body);
      root.appendChild(card);

      (document.body || document.documentElement).appendChild(host);

      this._host = host;
      this._shadow = shadow;
      this._dotEl = dot;
      this._bodyEl = body;
      this._render();
    }

    _unmount() {
      if (this._host && this._host.parentNode) {
        this._host.parentNode.removeChild(this._host);
      }
      this._host = null;
      this._shadow = null;
      this._dotEl = null;
      this._bodyEl = null;
    }

    _render() {
      if (!this._host || !this._bodyEl) return;

      clearChildren(this._bodyEl);
      const d = this._lastPayload;

      if (!d || typeof d !== "object") {
        if (this._dotEl) this._dotEl.className = "cs-hud-dot cs-dot-cyan";
        this._bodyEl.appendChild(
          createEl("div", "cs-hud-placeholder", "Chờ dữ liệu kiểm tra...")
        );
        return;
      }

      if (this._dotEl) {
        this._dotEl.className = getDotClass(d.action);
      }

      const addRow = (parent, key, value) => {
        const row = createEl("div", "cs-hud-row");
        row.appendChild(createEl("span", "cs-hud-key", key));
        row.appendChild(createEl("span", "cs-hud-val", value));
        parent.appendChild(row);
      };

      const latencyText =
        typeof d.latency_ms === "number" && Number.isFinite(d.latency_ms)
          ? `${Math.round(d.latency_ms)} ms`
          : d.latency_ms !== undefined && d.latency_ms !== null
            ? `${d.latency_ms} ms`
            : "—";

      addRow(this._bodyEl, "stream", safeText(d.stream));
      addRow(this._bodyEl, "action", safeText(d.action));
      addRow(this._bodyEl, "host", safeText(d.host));
      addRow(this._bodyEl, "latency_ms", latencyText);
      addRow(this._bodyEl, "cache_hit", String(Boolean(d.cache_hit)));
      addRow(this._bodyEl, "source_mode", safeText(d.source_mode));

      if (d.probs && typeof d.probs === "object" && !Array.isArray(d.probs)) {
        const entries = Object.entries(d.probs)
          .filter(([label]) => !DANGEROUS_KEYS.has(label))
          .slice(0, MAX_PROB_ROWS);
        if (entries.length > 0) {
          const probsBox = createEl("div", "cs-hud-probs");
          for (const [label, val] of entries) {
            let formatted;
            if (typeof val === "number" && Number.isFinite(val)) {
              formatted = val.toFixed(3);
            } else if (typeof val === "string" && val.trim() !== "" && Number.isFinite(Number(val))) {
              formatted = Number(val).toFixed(3);
            } else {
              formatted = safeText(val);
            }
            addRow(probsBox, label, formatted);
          }
          this._bodyEl.appendChild(probsBox);
        }
      }

      const detail = truncateDetail(d.detail);
      if (detail) {
        this._bodyEl.appendChild(createEl("div", "cs-hud-detail", detail));
      }
    }

    _fetchLastTelemetry() {
      if (
        !globalThis.chrome ||
        !chrome.runtime ||
        typeof chrome.runtime.sendMessage !== "function"
      ) {
        return;
      }
      try {
        chrome.runtime.sendMessage({ type: GET_LAST_MSG_TYPE }, (resp) => {
          if (chrome.runtime && chrome.runtime.lastError) return;
          if (resp && resp.ok && resp.data && typeof resp.data === "object") {
            this.handleUpdate(resp.data);
          }
        });
      } catch (_) {
        // Ignore missing receiver / context invalidation.
      }
    }

    setEnabled(enabled) {
      const next = Boolean(enabled);
      this._enabled = next;
      if (next) {
        this._dismissed = false;
        const alreadyMounted = Boolean(this._host && this._host.isConnected);
        this._mount();
        if (alreadyMounted) {
          this._render();
        }
        this._fetchLastTelemetry();
      } else {
        this._unmount();
      }
    }

    handleUpdate(payload) {
      if (this._shouldSkip()) return;
      if (!payload || typeof payload !== "object") return;
      this._lastPayload = payload;
      if (!this._enabled || this._dismissed) return;
      const alreadyMounted = Boolean(this._host && this._host.isConnected);
      this._mount();
      if (alreadyMounted) {
        this._render();
      }
    }

    init() {
      if (this._shouldSkip()) return;

      if (globalThis.chrome && chrome.storage && chrome.storage.local) {
        try {
          chrome.storage.local.get([STORAGE_KEY], (result) => {
            const enabled = Boolean(result && result[STORAGE_KEY]);
            this.setEnabled(enabled);
          });
        } catch (_) {
          this.setEnabled(false);
        }
      }

      if (
        globalThis.chrome &&
        chrome.storage &&
        chrome.storage.onChanged &&
        typeof chrome.storage.onChanged.addListener === "function"
      ) {
        chrome.storage.onChanged.addListener((changes, areaName) => {
          if (areaName !== "local" || !changes || !changes[STORAGE_KEY]) return;
          this.setEnabled(Boolean(changes[STORAGE_KEY].newValue));
        });
      }

      if (
        globalThis.chrome &&
        chrome.runtime &&
        chrome.runtime.onMessage &&
        typeof chrome.runtime.onMessage.addListener === "function"
      ) {
        chrome.runtime.onMessage.addListener((message, sender) => {
          if (
            !sender ||
            !chrome.runtime ||
            sender.id !== chrome.runtime.id ||
            sender.tab
          ) {
            return;
          }
          if (!message || message.type !== UPDATE_MSG_TYPE) return;
          this.handleUpdate(message.payload);
        });
      }
    }
  }

  const controller = new WebHudController();
  controller.init();

  globalThis.__ChildSafeWebHudTest = {
    HOST_ID,
    STORAGE_KEY,
    UPDATE_MSG_TYPE,
    GET_LAST_MSG_TYPE,
    MAX_PROB_ROWS,
    isSkippedHost,
    safeText,
    getDotClass,
    truncateDetail,
    controller,
    getHost: () => controller._host,
    getShadowRoot: () => controller._shadow,
    isVisible: () => Boolean(controller._host && controller._host.isConnected),
    getLastPayload: () => controller._lastPayload,
    isEnabled: () => controller._enabled,
  };
})();
