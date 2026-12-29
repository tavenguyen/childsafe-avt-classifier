/**
 * ChildSafe AVT - In-page Shadow DOM Overlay (Phase 3)
 *
 * Implements:
 * - U1: Attached inside #movie_player / #shorts-player so overlays remain visible in Fullscreen.
 * - U2: Enforcement Guard intercepting play/volumechange and YouTube shortcuts while blocked.
 * - SEC-5: Closed Shadow DOM, strict textContent DOM construction (no innerHTML),
 *          and MutationObserver self-healing if removed or hidden via DevTools.
 */
(() => {
  "use strict";

  const HOST_TAG = "childsafe-overlay-host";
  const HOME_URL = "https://www.youtube.com/";
  const BLOCKED_KEYS = new Set([
    " ", "Spacebar",
    "k", "K", "m", "M", "i", "I", "f", "F", "j", "J", "l", "L",
    "ArrowLeft", "ArrowRight", "Home", "End",
    ",", ".",
    "0", "1", "2", "3", "4", "5", "6", "7", "8", "9"
  ]);

  const SAFE_MESSAGES = {
    checking: {
      title: "Đang kiểm tra an toàn...",
      subtitle: "Hệ thống đang phân tích nội dung video trước khi phát."
    },
    waking: {
      title: "Đang đánh thức máy chủ GPU...",
      subtitle: "Máy chủ đang khởi động lại, vui lòng chờ trong giây lát."
    },
    reconnecting: {
      title: "Đang kết nối lại máy chủ an toàn...",
      subtitle: "Tạm dừng video để đảm bảo an toàn khi mất kết nối."
    },
    bot_blocked: {
      title: "Chặn tải video YouTube",
      subtitle:
        "YouTube đang chặn IP máy chủ đám mây nên chưa thể tải video để kiểm duyệt. Vui lòng thử video mẫu hoặc chuyển sang Colab Tunnel."
    },
    livestream: {
      title: "Không hỗ trợ Livestream",
      subtitle: "Video phát trực tiếp chưa thể kiểm tra trước toàn bộ nội dung."
    },
    demo_only: {
      title: "Chặn tải video YouTube",
      subtitle:
        "Chế độ Demo chỉ phân tích các video đã có sẵn trên máy chủ đám mây."
    },
    video_unavailable: {
      title: "Không thể phát video này",
      subtitle:
        "Video bị hạn chế, đã xóa hoặc không có định dạng phù hợp để kiểm tra an toàn."
    }
  };

  function createEl(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function isVisibleEl(el) {
    return Boolean(el && el.isConnected && (el.offsetWidth > 0 || el.offsetHeight > 0));
  }

  function findPlayerContainer() {
    const shortsEl = document.querySelector("#shorts-player");
    const movieEl = document.querySelector("#movie_player");
    const isShorts = location.pathname.startsWith("/shorts/");
    const first = isShorts ? shortsEl : movieEl;
    const second = isShorts ? movieEl : shortsEl;
    if (isVisibleEl(first)) return first;
    if (isVisibleEl(second)) return second;
    return first || second || document.body;
  }

  function findActiveVideo(container) {
    if (location.pathname.startsWith("/shorts/")) {
      const activeShortVideo = document.querySelector("ytd-reel-video-renderer[is-active] video");
      if (activeShortVideo) return activeShortVideo;
    }
    if (container && container.querySelector) {
      const scoped = container.querySelector("video");
      if (scoped) return scoped;
    }
    return document.querySelector("video");
  }

  function buildStyles() {
    const style = document.createElement("style");
    style.textContent = `
      :host {
        all: initial;
        position: absolute !important;
        inset: 0 !important;
        width: 100% !important;
        height: 100% !important;
        z-index: 2147483640 !important;
        pointer-events: none !important;
        display: block !important;
        visibility: visible !important;
        opacity: 1 !important;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      }

      *, *::before, *::after {
        box-sizing: border-box;
      }

      .cs-layer {
        position: absolute;
        inset: 0;
        width: 100%;
        height: 100%;
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 24px;
        text-align: center;
        pointer-events: auto;
        color: #f8fafc;
      }

      .cs-hidden {
        display: none !important;
      }

      .cs-curtain {
        background: rgba(10, 14, 24, 0.78);
        backdrop-filter: blur(18px) brightness(0.65);
        -webkit-backdrop-filter: blur(18px) brightness(0.65);
      }

      .cs-hard-block {
        background: #0b1120;
      }

      .cs-card {
        max-width: 460px;
        width: 100%;
        background: rgba(15, 23, 42, 0.92);
        border: 1px solid rgba(148, 163, 184, 0.28);
        border-radius: 16px;
        padding: 28px 24px;
        box-shadow: 0 20px 50px rgba(0, 0, 0, 0.55);
      }

      .cs-hard-block .cs-card {
        border-color: rgba(248, 113, 113, 0.45);
      }

      .cs-spinner {
        width: 44px;
        height: 44px;
        margin: 0 auto 18px;
        border: 4px solid rgba(148, 163, 184, 0.28);
        border-top-color: #38bdf8;
        border-radius: 50%;
        animation: cs-spin 0.85s linear infinite;
      }

      @keyframes cs-spin {
        to { transform: rotate(360deg); }
      }

      .cs-shield {
        width: 48px;
        height: 48px;
        margin: 0 auto 16px;
        border-radius: 50%;
        background: rgba(239, 68, 68, 0.16);
        border: 1px solid rgba(248, 113, 113, 0.5);
        display: flex;
        align-items: center;
        justify-content: center;
        color: #fca5a5;
        font-size: 24px;
        font-weight: 700;
      }

      .cs-notice-icon {
        width: 48px;
        height: 48px;
        margin: 0 auto 16px;
        border-radius: 50%;
        background: rgba(245, 158, 11, 0.16);
        border: 1px solid rgba(251, 191, 36, 0.55);
        display: flex;
        align-items: center;
        justify-content: center;
        color: #fcd34d;
        font-size: 24px;
        font-weight: 700;
      }

      .cs-notice-badge {
        display: inline-block;
        margin: 14px 0 4px;
        padding: 4px 10px;
        border-radius: 999px;
        background: rgba(245, 158, 11, 0.18);
        border: 1px solid rgba(251, 191, 36, 0.42);
        color: #fde68a;
        font-size: 11px;
        font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
        font-weight: 600;
      }

      .cs-title {
        margin: 0 0 8px;
        font-size: 20px;
        font-weight: 700;
        line-height: 1.35;
        color: #f8fafc;
      }

      .cs-subtitle {
        margin: 0;
        font-size: 14px;
        line-height: 1.5;
        color: #cbd5e1;
      }

      .cs-reason-badge {
        display: inline-block;
        margin: 14px 0 6px;
        padding: 4px 10px;
        border-radius: 999px;
        background: rgba(239, 68, 68, 0.2);
        border: 1px solid rgba(248, 113, 113, 0.45);
        color: #fecaca;
        font-size: 12px;
        font-weight: 600;
      }

      .cs-actions {
        margin-top: 20px;
        display: flex;
        gap: 10px;
        justify-content: center;
        flex-wrap: wrap;
      }

      .cs-btn {
        appearance: none;
        border: none;
        border-radius: 10px;
        padding: 10px 18px;
        font-size: 14px;
        font-weight: 600;
        cursor: pointer;
        transition: background-color 0.15s ease, transform 0.1s ease;
      }

      .cs-btn:active {
        transform: scale(0.98);
      }

      .cs-btn-primary {
        background: #2563eb;
        color: #ffffff;
      }

      .cs-btn-primary:hover {
        background: #1d4ed8;
      }

      .cs-btn-secondary {
        background: rgba(148, 163, 184, 0.2);
        color: #e2e8f0;
        border: 1px solid rgba(148, 163, 184, 0.35);
      }

      .cs-btn-secondary:hover {
        background: rgba(148, 163, 184, 0.3);
      }

      .cs-btn-bypass {
        margin-top: 12px;
        width: 100%;
        background: transparent;
        color: #cbd5e1;
        border: 1px dashed rgba(148, 163, 184, 0.45);
        font-size: 13px;
        font-weight: 500;
        padding: 9px 14px;
      }

      .cs-btn-bypass:hover {
        background: rgba(148, 163, 184, 0.14);
        border-color: rgba(203, 213, 225, 0.65);
        color: #f8fafc;
      }

      .cs-hud {
        position: absolute;
        top: 12px;
        right: 12px;
        min-width: 220px;
        max-width: 300px;
        padding: 10px 12px;
        border-radius: 10px;
        background: rgba(15, 23, 42, 0.86);
        border: 1px solid rgba(56, 189, 248, 0.38);
        color: #e2e8f0;
        font-size: 11px;
        line-height: 1.45;
        text-align: left;
        pointer-events: none;
        box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
      }

      .cs-hud-title {
        font-size: 11px;
        font-weight: 700;
        color: #38bdf8;
        margin-bottom: 6px;
        text-transform: uppercase;
        letter-spacing: 0.04em;
      }

      .cs-hud-row {
        display: flex;
        justify-content: space-between;
        gap: 10px;
        padding: 1px 0;
      }

      .cs-hud-key {
        color: #94a3b8;
      }

      .cs-hud-val {
        color: #f8fafc;
        font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
        font-weight: 600;
      }

      .cs-hud-probs {
        margin-top: 6px;
        padding-top: 6px;
        border-top: 1px solid rgba(148, 163, 184, 0.22);
      }
    `;
    return style;
  }

  class ShadowOverlayController {
    constructor() {
      this._host = null;
      this._shadow = null;
      this._container = null;
      this._video = null;

      this._mode = "idle"; // "idle" | "safe_curtain" | "notice" | "hard_block"
      this._curtainPayload = {
        title: SAFE_MESSAGES.checking.title,
        subtitle: SAFE_MESSAGES.checking.subtitle
      };
      this._noticePayload = {
        title: SAFE_MESSAGES.bot_blocked.title,
        subtitle: SAFE_MESSAGES.bot_blocked.subtitle,
        code: "",
        allowBypass: false,
        bypassLabel: "Xem livestream (tắt tạm phiên này)",
        onBypass: null
      };
      this._blockPayload = {
        title: "Video đã bị chặn để bảo vệ trẻ em",
        subtitle: "Nội dung này không phù hợp với lứa tuổi.",
        reason: ""
      };

      this._demoHudEnabled = false;
      this._demoHudData = null;

      this._curtainEl = null;
      this._curtainSpinnerEl = null;
      this._curtainNoticeIconEl = null;
      this._curtainTitleEl = null;
      this._curtainSubEl = null;
      this._curtainBadgeEl = null;
      this._curtainActionsEl = null;
      this._els = {};

      this._blockEl = null;
      this._blockTitleEl = null;
      this._blockSubEl = null;
      this._blockReasonEl = null;

      this._hudEl = null;
      this._hudBodyEl = null;

      this._observer = null;
      this._hostAttrObserver = null;
      this._healing = false;
      this._guardsAttached = false;
      this._docGuardsAttached = false;
      this._savedUserMuted = null;
      this._savedDisablePip = null;
      this._pausedByOverlay = false;

      this._onPlayGuard = this._handlePlayGuard.bind(this);
      this._onVolumeGuard = this._handleVolumeGuard.bind(this);
      this._onPipGuard = this._handlePipGuard.bind(this);
      this._onKeyGuard = this._handleKeyGuard.bind(this);
      this._onMutations = this._handleMutations.bind(this);
    }

    isBlocking() {
      return (
        this._mode === "safe_curtain" ||
        this._mode === "notice" ||
        this._mode === "hard_block"
      );
    }

    getState() {
      return {
        mode: this._mode,
        demoHudEnabled: this._demoHudEnabled,
        mounted: Boolean(this._host && this._host.isConnected)
      };
    }

    attach(targetContainer) {
      const container = targetContainer || findPlayerContainer();
      if (!container) return false;

      if (this._container !== container) {
        this._detachObservers();
        this._container = container;
      }

      if (container !== document.body) {
        const computed = window.getComputedStyle(container);
        if (computed.position === "static") {
          container.style.position = "relative";
        }
      }

      if (!this._host) {
        this._buildHost();
      }

      if (!this._host.isConnected || this._host.parentElement !== container) {
        this._healing = true;
        try {
          container.appendChild(this._host);
        } finally {
          this._healing = false;
        }
      }

      this._enforceHostVisibility();
      this._bindVideoGuards();
      this._attachObservers();
      this._render();
      return true;
    }

    showSafeCurtain(messageOrKey, subtitleOverride) {
      const preset =
        typeof messageOrKey === "string" && Object.prototype.hasOwnProperty.call(SAFE_MESSAGES, messageOrKey)
          ? SAFE_MESSAGES[messageOrKey]
          : null;

      if (preset) {
        this._curtainPayload = {
          title: preset.title,
          subtitle: subtitleOverride ? String(subtitleOverride) : preset.subtitle
        };
      } else if (messageOrKey) {
        this._curtainPayload = {
          title: String(messageOrKey),
          subtitle: subtitleOverride ? String(subtitleOverride) : SAFE_MESSAGES.checking.subtitle
        };
      } else {
        this._curtainPayload = { ...SAFE_MESSAGES.checking };
      }

      this._mode = "safe_curtain";
      this.attach();
      this._enforceVideoLock();
      this._render();
    }

    showNotice(options) {
      const opts =
        options && typeof options === "object"
          ? options
          : typeof options === "string"
            ? { key: options }
            : {};
      const preset =
        typeof opts.key === "string" && Object.prototype.hasOwnProperty.call(SAFE_MESSAGES, opts.key)
          ? SAFE_MESSAGES[opts.key]
          : null;

      this._noticePayload = {
        title: opts.title
          ? String(opts.title)
          : preset
            ? preset.title
            : "Thông báo kiểm duyệt",
        subtitle: opts.subtitle
          ? String(opts.subtitle)
          : preset
            ? preset.subtitle
            : "Không thể phân tích video này lúc này.",
        code: opts.code ? String(opts.code) : "",
        allowBypass: Boolean(opts.allowBypass),
        bypassLabel: opts.bypassLabel
          ? String(opts.bypassLabel)
          : "Xem livestream (tắt tạm phiên này)",
        onBypass: typeof opts.onBypass === "function" ? opts.onBypass : null
      };

      this._mode = "notice";
      this.attach();
      this._enforceVideoLock();
      this._render();
    }

    showHardBlock(options) {
      const opts =
        typeof options === "string"
          ? { reason: options }
          : options && typeof options === "object"
            ? options
            : {};

      this._blockPayload = {
        title: opts.title ? String(opts.title) : "Video đã bị chặn để bảo vệ trẻ em",
        subtitle: opts.subtitle
          ? String(opts.subtitle)
          : "Hệ thống phát hiện nội dung không phù hợp với lứa tuổi.",
        reason: opts.reason || opts.label || opts.category ? String(opts.reason || opts.label || opts.category) : ""
      };

      this._mode = "hard_block";
      this.attach();
      this._enforceVideoLock();
      this._render();
    }

    hide(resumeVideo) {
      const prevMode = this._mode;
      const shouldResume =
        resumeVideo !== undefined ? Boolean(resumeVideo) : prevMode === "safe_curtain";
      this._mode = "idle";
      this._render();
      this._unbindDocMediaGuards();
      if (prevMode === "safe_curtain" || prevMode === "notice") {
        this._restoreVideoLock(shouldResume);
      }
    }

    clear() {
      this.hide();
    }

    setDemoHudEnabled(enabled) {
      this._demoHudEnabled = Boolean(enabled);
      if (this._demoHudEnabled) {
        this.attach();
      }
      this._render();
    }

    updateDemoHud(data) {
      this._demoHudData = data && typeof data === "object" ? data : null;
      if (this._demoHudEnabled) {
        this.attach();
      }
      this._renderHud();
    }

    destroy() {
      const prevMode = this._mode;
      this._mode = "idle";
      if (prevMode === "safe_curtain" || prevMode === "notice") {
        this._restoreVideoLock(false);
      } else {
        this._savedUserMuted = null;
        this._savedDisablePip = null;
        this._pausedByOverlay = false;
      }
      this._detachObservers();
      this._unbindVideoGuards();
      if (this._host && this._host.parentElement) {
        this._host.parentElement.removeChild(this._host);
      }
      this._host = null;
      this._shadow = null;
      this._container = null;
      this._video = null;
    }

    _buildHost() {
      const host = document.createElement(HOST_TAG);
      host.setAttribute("data-childsafe", "overlay");
      const shadow = host.attachShadow({ mode: "closed" });
      shadow.appendChild(buildStyles());

      // Safe Curtain & Notice layer
      const curtain = createEl("div", "cs-layer cs-curtain cs-hidden");
      const curtainCard = createEl("div", "cs-card");
      const spinner = createEl("div", "cs-spinner");
      spinner.setAttribute("aria-hidden", "true");
      const noticeIcon = createEl("div", "cs-notice-icon cs-hidden", "!");
      noticeIcon.setAttribute("aria-hidden", "true");
      const curtainTitle = createEl("h2", "cs-title");
      const curtainSub = createEl("p", "cs-subtitle");
      const curtainBadge = createEl("div", "cs-notice-badge cs-hidden");
      const curtainActions = this._buildNavActions();
      curtainActions.classList.add("cs-hidden");
      const bypassBtn = createEl(
        "button",
        "cs-btn cs-btn-bypass cs-hidden",
        "Xem livestream (tắt tạm phiên này)"
      );
      bypassBtn.type = "button";
      bypassBtn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        const cb = this._noticePayload && this._noticePayload.onBypass;
        this.hide(true);
        if (typeof cb === "function") cb();
      });
      curtainCard.appendChild(spinner);
      curtainCard.appendChild(noticeIcon);
      curtainCard.appendChild(curtainTitle);
      curtainCard.appendChild(curtainSub);
      curtainCard.appendChild(curtainBadge);
      curtainCard.appendChild(curtainActions);
      curtainCard.appendChild(bypassBtn);
      curtain.appendChild(curtainCard);

      // Hard Block layer
      const block = createEl("div", "cs-layer cs-hard-block cs-hidden");
      const blockCard = createEl("div", "cs-card");
      const shield = createEl("div", "cs-shield", "!");
      shield.setAttribute("aria-hidden", "true");
      const blockTitle = createEl("h2", "cs-title");
      const blockSub = createEl("p", "cs-subtitle");
      const blockReason = createEl("div", "cs-reason-badge cs-hidden");
      const actions = this._buildNavActions();
      blockCard.appendChild(shield);
      blockCard.appendChild(blockTitle);
      blockCard.appendChild(blockSub);
      blockCard.appendChild(blockReason);
      blockCard.appendChild(actions);
      block.appendChild(blockCard);

      // Demo HUD layer (default OFF)
      const hud = createEl("div", "cs-hud cs-hidden");
      const hudTitle = createEl("div", "cs-hud-title", "ChildSafe Demo HUD");
      const hudBody = createEl("div");
      hud.appendChild(hudTitle);
      hud.appendChild(hudBody);

      shadow.appendChild(curtain);
      shadow.appendChild(block);
      shadow.appendChild(hud);

      this._host = host;
      this._shadow = shadow;
      this._curtainEl = curtain;
      this._curtainSpinnerEl = spinner;
      this._curtainNoticeIconEl = noticeIcon;
      this._curtainTitleEl = curtainTitle;
      this._curtainSubEl = curtainSub;
      this._curtainBadgeEl = curtainBadge;
      this._curtainActionsEl = curtainActions;
      this._els = { bypassBtn };
      this._blockEl = block;
      this._blockTitleEl = blockTitle;
      this._blockSubEl = blockSub;
      this._blockReasonEl = blockReason;
      this._hudEl = hud;
      this._hudBodyEl = hudBody;
    }

    _buildNavActions() {
      const actions = createEl("div", "cs-actions");

      const backBtn = createEl("button", "cs-btn cs-btn-secondary", "Quay lại");
      backBtn.type = "button";
      backBtn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        if (window.history.length > 1) {
          window.history.back();
        } else {
          window.location.assign(HOME_URL);
        }
      });

      const homeBtn = createEl("button", "cs-btn cs-btn-primary", "Quay về Trang chủ YouTube");
      homeBtn.type = "button";
      homeBtn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        window.location.assign(HOME_URL);
      });

      actions.appendChild(backBtn);
      actions.appendChild(homeBtn);
      return actions;
    }

    _enforceHostVisibility() {
      if (!this._host) return;
      this._healing = true;
      try {
        const s = this._host.style;
        s.setProperty("display", "block", "important");
        s.setProperty("visibility", "visible", "important");
        s.setProperty("opacity", "1", "important");
        s.setProperty("position", "absolute", "important");
        s.setProperty("inset", "0", "important");
        s.setProperty("width", "100%", "important");
        s.setProperty("height", "100%", "important");
        s.setProperty("z-index", "2147483640", "important");
        s.setProperty("pointer-events", "none", "important");
        s.setProperty("transform", "none", "important");
        s.setProperty("clip-path", "none", "important");
      } finally {
        this._healing = false;
      }
    }

    _render() {
      if (!this._shadow) return;

      const isCurtain = this._mode === "safe_curtain";
      const isNotice = this._mode === "notice";
      const isBlock = this._mode === "hard_block";

      this._curtainEl.classList.toggle("cs-hidden", !(isCurtain || isNotice));
      this._blockEl.classList.toggle("cs-hidden", !isBlock);

      const bypassBtn = this._els && this._els.bypassBtn;
      const showBypass = Boolean(
        isNotice &&
          this._noticePayload &&
          this._noticePayload.allowBypass &&
          this._noticePayload.onBypass
      );
      if (bypassBtn) {
        if (showBypass) {
          bypassBtn.textContent =
            this._noticePayload.bypassLabel || "Xem livestream (tắt tạm phiên này)";
        }
        bypassBtn.classList.toggle("cs-hidden", !showBypass);
      }

      if (isCurtain) {
        this._curtainSpinnerEl.classList.remove("cs-hidden");
        this._curtainNoticeIconEl.classList.add("cs-hidden");
        this._curtainBadgeEl.classList.add("cs-hidden");
        this._curtainActionsEl.classList.add("cs-hidden");
        this._curtainTitleEl.textContent = this._curtainPayload.title;
        this._curtainSubEl.textContent = this._curtainPayload.subtitle;
      }

      if (isNotice) {
        this._curtainSpinnerEl.classList.add("cs-hidden");
        this._curtainNoticeIconEl.classList.remove("cs-hidden");
        this._curtainActionsEl.classList.remove("cs-hidden");
        this._curtainTitleEl.textContent = this._noticePayload.title;
        this._curtainSubEl.textContent = this._noticePayload.subtitle;
        if (this._demoHudEnabled && this._noticePayload.code) {
          this._curtainBadgeEl.textContent = this._noticePayload.code;
          this._curtainBadgeEl.classList.remove("cs-hidden");
        } else {
          this._curtainBadgeEl.textContent = "";
          this._curtainBadgeEl.classList.add("cs-hidden");
        }
      }

      if (isBlock) {
        this._blockTitleEl.textContent = this._blockPayload.title;
        this._blockSubEl.textContent = this._blockPayload.subtitle;
        if (this._blockPayload.reason) {
          this._blockReasonEl.textContent = `Lý do: ${this._blockPayload.reason}`;
          this._blockReasonEl.classList.remove("cs-hidden");
        } else {
          this._blockReasonEl.textContent = "";
          this._blockReasonEl.classList.add("cs-hidden");
        }
      }

      this._renderHud();
    }

    _renderHud() {
      if (!this._hudEl || !this._hudBodyEl) return;

      const shouldShow = this._demoHudEnabled && this._demoHudData !== null;
      this._hudEl.classList.toggle("cs-hidden", !shouldShow);
      if (!shouldShow) return;

      const d = this._demoHudData;
      while (this._hudBodyEl.firstChild) {
        this._hudBodyEl.removeChild(this._hudBodyEl.firstChild);
      }

      const addRow = (parent, key, value) => {
        const row = createEl("div", "cs-hud-row");
        row.appendChild(createEl("span", "cs-hud-key", key));
        row.appendChild(createEl("span", "cs-hud-val", value));
        parent.appendChild(row);
      };

      const stream =
        d.kind === "transcript"
          ? "transcript"
          : d.kind === "av"
            ? "av"
            : (d.kind || "-");
      addRow(this._hudBodyEl, "stream", stream);
      addRow(this._hudBodyEl, "domain", d.domain ?? "—");
      addRow(this._hudBodyEl, "latency_ms", d.latency_ms !== undefined ? `${d.latency_ms} ms` : "—");
      addRow(this._hudBodyEl, "cache_hit", String(Boolean(d.cache_hit)));
      addRow(this._hudBodyEl, "source_mode", d.source_mode ?? "—");

      if (d.probs && typeof d.probs === "object") {
        const probsBox = createEl("div", "cs-hud-probs");
        for (const [label, val] of Object.entries(d.probs)) {
          const num = Number(val);
          const formatted = Number.isFinite(num) ? num.toFixed(3) : String(val);
          addRow(probsBox, label, formatted);
        }
        this._hudBodyEl.appendChild(probsBox);
      }
    }

    _enforceAllPageMedia() {
      try {
        if (document.pictureInPictureElement && typeof document.exitPictureInPicture === "function") {
          document.exitPictureInPicture().catch(() => {});
        }
      } catch (_) {
        // ignore PiP exit errors
      }
      const mediaEls = document.querySelectorAll("video, audio");
      for (let i = 0; i < mediaEls.length; i++) {
        const el = mediaEls[i];
        if (!el) continue;
        if (el.tagName && el.tagName.toUpperCase() === "VIDEO") {
          el.disablePictureInPicture = true;
        }
        if (!el.paused && typeof el.pause === "function") {
          try {
            el.pause();
          } catch (_) {
            // ignore media pause race
          }
        }
        if (!el.muted) {
          el.muted = true;
        }
      }
    }

    _enforceVideoLock() {
      if (!this.isBlocking()) return;
      this._bindDocMediaGuards();
      if (this._mode === "hard_block") {
        this._enforceAllPageMedia();
      }
      const video = findActiveVideo(this._container);
      if (!video) return;
      if (this._video !== video) {
        this._unbindVideoOnly();
        this._video = video;
        this._video.addEventListener("play", this._onPlayGuard, true);
        this._video.addEventListener("playing", this._onPlayGuard, true);
        this._video.addEventListener("volumechange", this._onVolumeGuard, true);
        this._video.addEventListener("enterpictureinpicture", this._onPipGuard, true);
      }
      if (this._savedUserMuted === null) {
        this._savedUserMuted = Boolean(video.muted);
      }
      if (this._savedDisablePip === null) {
        this._savedDisablePip = Boolean(video.disablePictureInPicture);
      }
      video.disablePictureInPicture = true;
      try {
        if (document.pictureInPictureElement === video || document.pictureInPictureElement) {
          document.exitPictureInPicture().catch(() => {});
        }
      } catch (_) {
        // ignore PiP exit errors
      }
      if (!video.paused) {
        this._pausedByOverlay = true;
        try {
          video.pause();
        } catch (_) {
          // ignore media pause race
        }
      }
      if (!video.muted) {
        video.muted = true;
      }
    }

    _restoreVideoLock(shouldResumePlay) {
      const video = this._video || findActiveVideo(this._container);
      const savedMuted = this._savedUserMuted;
      const savedDisablePip = this._savedDisablePip;
      const wasPausedByOverlay = this._pausedByOverlay;
      this._savedUserMuted = null;
      this._savedDisablePip = null;
      this._pausedByOverlay = false;

      if (!video) return;
      if (savedMuted !== null) {
        video.muted = savedMuted;
      }
      if (savedDisablePip !== null) {
        video.disablePictureInPicture = savedDisablePip;
      }
      const shouldPlay =
        Boolean(shouldResumePlay) &&
        (wasPausedByOverlay || (video.currentTime < 1.0 && !video.ended));
      if (shouldPlay && video.paused) {
        try {
          const playPromise = video.play();
          if (playPromise && typeof playPromise.catch === "function") {
            playPromise.catch(() => {});
          }
        } catch (_) {
          // ignore autoplay restriction errors
        }
      }
    }

    _bindDocMediaGuards() {
      if (!this._docGuardsAttached && typeof document.addEventListener === "function") {
        document.addEventListener("play", this._onPlayGuard, true);
        document.addEventListener("playing", this._onPlayGuard, true);
        document.addEventListener("volumechange", this._onVolumeGuard, true);
        document.addEventListener("enterpictureinpicture", this._onPipGuard, true);
        this._docGuardsAttached = true;
      }
    }

    _unbindDocMediaGuards() {
      if (this._docGuardsAttached && typeof document.removeEventListener === "function") {
        document.removeEventListener("play", this._onPlayGuard, true);
        document.removeEventListener("playing", this._onPlayGuard, true);
        document.removeEventListener("volumechange", this._onVolumeGuard, true);
        document.removeEventListener("enterpictureinpicture", this._onPipGuard, true);
        this._docGuardsAttached = false;
      }
    }

    _bindVideoGuards() {
      const video = findActiveVideo(this._container);
      if (video && this._video !== video) {
        this._unbindVideoOnly();
        this._video = video;
        this._video.addEventListener("play", this._onPlayGuard, true);
        this._video.addEventListener("playing", this._onPlayGuard, true);
        this._video.addEventListener("volumechange", this._onVolumeGuard, true);
        this._video.addEventListener("enterpictureinpicture", this._onPipGuard, true);
      }
      if (this.isBlocking()) {
        this._bindDocMediaGuards();
      }
      if (!this._guardsAttached) {
        window.addEventListener("keydown", this._onKeyGuard, true);
        this._guardsAttached = true;
      }
    }

    _unbindVideoOnly() {
      if (this._video) {
        this._video.removeEventListener("play", this._onPlayGuard, true);
        this._video.removeEventListener("playing", this._onPlayGuard, true);
        this._video.removeEventListener("volumechange", this._onVolumeGuard, true);
        this._video.removeEventListener("enterpictureinpicture", this._onPipGuard, true);
        this._video = null;
      }
    }

    _unbindVideoGuards() {
      this._unbindVideoOnly();
      this._unbindDocMediaGuards();
      if (this._guardsAttached) {
        window.removeEventListener("keydown", this._onKeyGuard, true);
        this._guardsAttached = false;
      }
    }

    _handlePlayGuard(event) {
      if (!this.isBlocking()) return;
      if (event && typeof event.stopImmediatePropagation === "function") {
        event.stopImmediatePropagation();
      }
      if (this._mode === "safe_curtain") {
        this._pausedByOverlay = true;
      }
      if (event && event.target && this._mode === "hard_block") {
        const tag = event.target.tagName ? event.target.tagName.toUpperCase() : "";
        if (tag === "VIDEO" || tag === "AUDIO") {
          try {
            if (tag === "VIDEO") event.target.disablePictureInPicture = true;
            if (typeof event.target.pause === "function") event.target.pause();
            event.target.muted = true;
          } catch (_) {
            // ignore pause race
          }
        }
      }
      this._enforceVideoLock();
    }

    _handleVolumeGuard(event) {
      if (!this.isBlocking()) return;
      if (this._mode === "hard_block" && event && event.target) {
        const tag = event.target.tagName ? event.target.tagName.toUpperCase() : "";
        if ((tag === "VIDEO" || tag === "AUDIO") && !event.target.muted) {
          event.target.muted = true;
        }
        return;
      }
      const video = findActiveVideo(this._container);
      if (video && !video.muted) {
        video.muted = true;
      }
    }

    _handlePipGuard(event) {
      if (!this.isBlocking()) return;
      if (event && typeof event.stopImmediatePropagation === "function") {
        event.stopImmediatePropagation();
      }
      this._enforceVideoLock();
    }

    _handleKeyGuard(event) {
      if (!this.isBlocking()) return;
      if (!event) return;
      const target = event.target;
      const tag = target && target.tagName ? target.tagName.toUpperCase() : "";
      if (tag === "INPUT" || tag === "TEXTAREA" || (target && target.isContentEditable)) {
        return;
      }
      if (BLOCKED_KEYS.has(event.key) || event.code === "Space") {
        event.preventDefault();
        event.stopImmediatePropagation();
        this._enforceVideoLock();
      }
    }

    _attachObservers() {
      if (!this._container) return;

      if (!this._observer) {
        this._observer = new MutationObserver(this._onMutations);
        this._observer.observe(this._container, {
          childList: true,
          subtree: false
        });
      }

      if (this._host && !this._hostAttrObserver) {
        this._hostAttrObserver = new MutationObserver(this._onMutations);
        this._hostAttrObserver.observe(this._host, {
          attributes: true,
          attributeFilter: ["style", "class", "hidden"]
        });
      }
    }

    _detachObservers() {
      if (this._observer) {
        this._observer.disconnect();
        this._observer = null;
      }
      if (this._hostAttrObserver) {
        this._hostAttrObserver.disconnect();
        this._hostAttrObserver = null;
      }
    }

    _handleMutations() {
      if (this._healing) return;
      if (!this.isBlocking() && !this._demoHudEnabled) return;

      const container = findPlayerContainer();
      if (!container) return;

      const removed = !this._host || !this._host.isConnected || this._host.parentElement !== container;
      let tampered = false;
      if (this._host) {
        const cs = window.getComputedStyle(this._host);
        const containerLargeEnough =
          container.offsetWidth >= 100 && container.offsetHeight >= 100;
        const rect = this._host.getBoundingClientRect();
        if (
          this._host.hidden ||
          cs.display === "none" ||
          cs.visibility === "hidden" ||
          Number(cs.opacity) === 0 ||
          (containerLargeEnough &&
            (rect.width < 100 ||
              rect.height < 100 ||
              !(Number(cs.zIndex) >= 2147483640)))
        ) {
          tampered = true;
        }
      }

      if (removed || tampered) {
        this._healing = true;
        try {
          if (!this._host) {
            this._buildHost();
          }
          this._host.hidden = false;
          if (this._host.parentElement !== container) {
            container.appendChild(this._host);
          }
          this._enforceHostVisibility();
          this._render();
          if (this.isBlocking()) {
            this._enforceVideoLock();
          }
        } finally {
          this._healing = false;
        }
      }
    }
  }

  globalThis.ChildSafeShadowOverlay = new ShadowOverlayController();
})();
