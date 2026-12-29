(() => {
  "use strict";

  const HOST_ID = "childsafe-player-curtain-host";
  const CURTAIN_Z_INDEX = "2147483640";
  const DEFAULT_NOTICE_TEXT =
    "ChildSafe đã tạm dừng và che video do phát hiện nội dung nhạy cảm (18+)";
  const HOME_BUTTON_TEXT = "Quay lại trang chủ";

  let activeHost = null;
  let activeOverlay = null;
  let activeTargetEl = null;
  let activeResizeObserver = null;
  let activeListenersAttached = false;

  function exitFullscreenSafely() {
    try {
      if (
        typeof document !== "undefined" &&
        document.fullscreenElement &&
        typeof document.exitFullscreen === "function"
      ) {
        const res = document.exitFullscreen();
        if (res && typeof res.catch === "function") {
          res.catch(() => {});
        }
      }
    } catch (_err) {
      // Ignore fullscreen exit errors.
    }
  }

  const savedIframeSrcs = new WeakMap();
  const neutralizedIframes = new Set();

  function neutralizeIframe(iframeEl) {
    if (!iframeEl || typeof iframeEl.tagName !== "string") return;
    if (iframeEl.tagName.toLowerCase() !== "iframe") return;
    try {
      const currentSrc =
        typeof iframeEl.getAttribute === "function"
          ? iframeEl.getAttribute("src")
          : iframeEl.src;
      if (currentSrc && currentSrc !== "about:blank" && !savedIframeSrcs.has(iframeEl)) {
        savedIframeSrcs.set(iframeEl, currentSrc);
      }
      if (typeof iframeEl.setAttribute === "function") {
        iframeEl.setAttribute("src", "about:blank");
      } else {
        iframeEl.src = "about:blank";
      }
      if (iframeEl.style) {
        iframeEl.style.pointerEvents = "none";
      }
      neutralizedIframes.add(iframeEl);
    } catch (_err) {
      // Ignore iframe neutralization errors.
    }
  }

  function restoreNeutralizedIframes() {
    for (const iframeEl of neutralizedIframes) {
      try {
        const origSrc = savedIframeSrcs.get(iframeEl);
        if (origSrc) {
          if (typeof iframeEl.setAttribute === "function") {
            iframeEl.setAttribute("src", origSrc);
          } else {
            iframeEl.src = origSrc;
          }
          savedIframeSrcs.delete(iframeEl);
        }
        if (iframeEl.style && iframeEl.style.pointerEvents === "none") {
          iframeEl.style.pointerEvents = "";
        }
      } catch (_err) {
        // Ignore iframe restore errors.
      }
    }
    neutralizedIframes.clear();
  }

  function pauseAndMuteTopFrameVideos(targetEl, pauseAll = false) {
    try {
      const isIframeTarget = Boolean(
        targetEl &&
          typeof targetEl.tagName === "string" &&
          targetEl.tagName.toLowerCase() === "iframe"
      );
      if (isIframeTarget) {
        neutralizeIframe(targetEl);
        if (!pauseAll) return;
      }
      const isVideoTarget = Boolean(
        targetEl &&
          typeof targetEl.tagName === "string" &&
          targetEl.tagName.toLowerCase() === "video"
      );
      if (isVideoTarget) {
        try {
          if (typeof targetEl.pause === "function") targetEl.pause();
          targetEl.muted = true;
        } catch (_err) {
          // Ignore single video pause errors.
        }
        if (!pauseAll) return;
      }
      if (typeof document !== "undefined" && typeof document.querySelectorAll === "function") {
        const videos = document.querySelectorAll("video");
        for (let i = 0; i < videos.length; i++) {
          const v = videos[i];
          if (!v) continue;
          try {
            if (typeof v.pause === "function") v.pause();
            v.muted = true;
          } catch (_err) {
            // Ignore video pause errors.
          }
        }
        if (pauseAll) {
          const iframes = document.querySelectorAll("iframe");
          for (let i = 0; i < iframes.length; i++) {
            neutralizeIframe(iframes[i]);
          }
        }
      }
    } catch (_err) {
      // Ignore query errors.
    }
  }

  function updateOverlayPosition() {
    if (!activeOverlay || !activeTargetEl) return;
    try {
      if (typeof activeTargetEl.getBoundingClientRect !== "function") return;
      const rect = activeTargetEl.getBoundingClientRect();
      if (!rect || rect.width <= 0 || rect.height <= 0) {
        activeOverlay.style.display = "none";
        return;
      }
      activeOverlay.style.display = "flex";
      activeOverlay.style.top = `${Math.round(rect.top)}px`;
      activeOverlay.style.left = `${Math.round(rect.left)}px`;
      activeOverlay.style.width = `${Math.round(rect.width)}px`;
      activeOverlay.style.height = `${Math.round(rect.height)}px`;
    } catch (_err) {
      // Ignore layout measurement errors.
    }
  }

  function handleFullscreenChange() {
    exitFullscreenSafely();
    updateOverlayPosition();
  }

  function detachTracking() {
    if (activeResizeObserver) {
      try {
        activeResizeObserver.disconnect();
      } catch (_err) {
        // Ignore disconnect errors.
      }
      activeResizeObserver = null;
    }

    if (activeListenersAttached) {
      if (typeof window !== "undefined" && typeof window.removeEventListener === "function") {
        try {
          window.removeEventListener("scroll", updateOverlayPosition, true);
          window.removeEventListener("resize", updateOverlayPosition);
        } catch (_err) {
          // Ignore removeEventListener errors.
        }
      }
      if (typeof document !== "undefined" && typeof document.removeEventListener === "function") {
        try {
          document.removeEventListener("fullscreenchange", handleFullscreenChange);
        } catch (_err) {
          // Ignore removeEventListener errors.
        }
      }
      activeListenersAttached = false;
    }
  }

  function hidePlayerCurtain() {
    detachTracking();
    restoreNeutralizedIframes();
    if (activeHost) {
      try {
        if (typeof activeHost.remove === "function") {
          activeHost.remove();
        } else if (activeHost.parentNode && typeof activeHost.parentNode.removeChild === "function") {
          activeHost.parentNode.removeChild(activeHost);
        }
      } catch (_err) {
        // Ignore DOM removal errors.
      }
    }
    activeHost = null;
    activeOverlay = null;
    activeTargetEl = null;
  }

  function isCurtainActive() {
    return Boolean(activeHost && activeOverlay);
  }

  function showPlayerCurtain(targetEl, options) {
    if (typeof document === "undefined" || typeof document.createElement !== "function") {
      return false;
    }
    if (!targetEl) return false;

    const opts = options && typeof options === "object" ? options : {};
    const noticeText =
      typeof opts.message === "string" && opts.message.trim()
        ? opts.message.trim()
        : DEFAULT_NOTICE_TEXT;

    exitFullscreenSafely();
    pauseAndMuteTopFrameVideos(targetEl, Boolean(opts.pauseAll));

    if (activeHost) {
      hidePlayerCurtain();
    }

    const host = document.createElement("div");
    host.id = HOST_ID;
    host.style.all = "initial";

    const shadow =
      typeof host.attachShadow === "function"
        ? host.attachShadow({ mode: "closed" })
        : host;

    const overlay = document.createElement("div");
    overlay.setAttribute("role", "alertdialog");
    overlay.setAttribute("aria-label", "ChildSafe Player Curtain");
    overlay.style.position = "fixed";
    overlay.style.zIndex = CURTAIN_Z_INDEX;
    overlay.style.display = "flex";
    overlay.style.flexDirection = "column";
    overlay.style.alignItems = "center";
    overlay.style.justifyContent = "center";
    overlay.style.gap = "14px";
    overlay.style.padding = "20px";
    overlay.style.boxSizing = "border-box";
    overlay.style.background = "rgba(15, 23, 42, 0.96)";
    overlay.style.color = "#f8fafc";
    overlay.style.fontFamily =
      "system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";
    overlay.style.textAlign = "center";
    overlay.style.pointerEvents = "auto";
    overlay.style.overflow = "hidden";

    const badge = document.createElement("div");
    badge.textContent = "ChildSafe";
    badge.style.fontSize = "12px";
    badge.style.fontWeight = "700";
    badge.style.letterSpacing = "0.08em";
    badge.style.textTransform = "uppercase";
    badge.style.padding = "4px 10px";
    badge.style.borderRadius = "999px";
    badge.style.background = "rgba(239, 68, 68, 0.2)";
    badge.style.color = "#fca5a5";
    badge.style.border = "1px solid rgba(239, 68, 68, 0.4)";

    const textEl = document.createElement("p");
    textEl.textContent = noticeText;
    textEl.style.margin = "0";
    textEl.style.maxWidth = "420px";
    textEl.style.fontSize = "15px";
    textEl.style.lineHeight = "1.5";
    textEl.style.color = "#f1f5f9";

    const homeBtn = document.createElement("button");
    homeBtn.type = "button";
    homeBtn.textContent = HOME_BUTTON_TEXT;
    homeBtn.style.cursor = "pointer";
    homeBtn.style.padding = "9px 18px";
    homeBtn.style.fontSize = "14px";
    homeBtn.style.fontWeight = "600";
    homeBtn.style.color = "#0f172a";
    homeBtn.style.background = "#e2e8f0";
    homeBtn.style.border = "none";
    homeBtn.style.borderRadius = "8px";
    if (typeof homeBtn.addEventListener === "function") {
      homeBtn.addEventListener("click", () => {
        try {
          const origin =
            typeof window !== "undefined" &&
            window.location &&
            typeof window.location.origin === "string" &&
            window.location.origin &&
            window.location.origin !== "null"
              ? window.location.origin
              : "/";
          if (typeof window !== "undefined" && window.location) {
            window.location.href = origin;
          }
        } catch (_err) {
          // Ignore navigation errors.
        }
      });
    }

    overlay.appendChild(badge);
    overlay.appendChild(textEl);
    overlay.appendChild(homeBtn);
    shadow.appendChild(overlay);

    const mountTarget = document.documentElement || document.body;
    if (!mountTarget || typeof mountTarget.appendChild !== "function") {
      return false;
    }
    mountTarget.appendChild(host);

    activeHost = host;
    activeOverlay = overlay;
    activeTargetEl = targetEl;
    updateOverlayPosition();

    if (typeof ResizeObserver === "function") {
      try {
        activeResizeObserver = new ResizeObserver(() => {
          updateOverlayPosition();
        });
        activeResizeObserver.observe(targetEl);
      } catch (_err) {
        activeResizeObserver = null;
      }
    }

    if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
      try {
        window.addEventListener("scroll", updateOverlayPosition, {
          capture: true,
          passive: true,
        });
        window.addEventListener("resize", updateOverlayPosition, { passive: true });
      } catch (_err) {
        // Ignore addEventListener errors.
      }
    }
    if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
      try {
        document.addEventListener("fullscreenchange", handleFullscreenChange);
      } catch (_err) {
        // Ignore addEventListener errors.
      }
    }
    activeListenersAttached = true;
    return true;
  }

  globalThis.ChildSafePlayerCurtain = {
    showPlayerCurtain,
    hidePlayerCurtain,
    isCurtainActive,
  };
})();
