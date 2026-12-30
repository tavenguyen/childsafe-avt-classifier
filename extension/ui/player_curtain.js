(() => {
  "use strict";

  if (globalThis.ChildSafePlayerCurtain) return;

  const HOST_ID = "childsafe-player-curtain-host";
  const CURTAIN_Z_INDEX = "2147483640";
  const DEFAULT_NOTICE_TEXT =
    "ChildSafe đã tạm dừng và che video do phát hiện nội dung nhạy cảm (18+)";
  const HOME_BUTTON_TEXT = "Quay lại trang chủ";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const RING_SIZE = 56;
  const RING_CENTER = 28;
  const RING_RADIUS = 24;
  const RING_STROKE_WIDTH = 4;
  const RING_CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;
  const RING_INDETERMINATE_OFFSET = RING_CIRCUMFERENCE * 0.72;

  let activeHost = null;
  let activeOverlay = null;
  let activeTargetEl = null;
  let activePauseAll = false;
  let activeResizeObserver = null;
  let activeMutationObserver = null;
  let activeListenersAttached = false;
  let activeMediaListenersAttached = false;
  let neutralizingInObserver = false;

  let activeRingWrap = null;
  let activeRingSvg = null;
  let activeRingArc = null;
  let activeRingLabel = null;
  let activeTextEl = null;
  let activeNoticeText = DEFAULT_NOTICE_TEXT;
  let activeShadowRoot = null;
  let activeRingStyleInjected = false;

  let countdownTimer = null;
  let countdownTotalSec = 0;
  let countdownRemainingSec = 0;
  let countdownActive = false;
  let countdownOvertime = false;
  let activePhase = null;
  let activeLatencyMs = null;
  let lastSpinDurationSec = null;

  function computeSpinDurationSec(opts) {
    const { phase, latencyMs, remainingSec, totalSec, overtime } =
      opts && typeof opts === "object" ? opts : {};
    let dur = 0.9;
    if (overtime === true || phase === "reconnecting") {
      dur = 1.8;
    } else if (Number.isFinite(latencyMs) && latencyMs >= 0) {
      const clampedMs = Math.max(150, Math.min(1500, latencyMs));
      const t = (clampedMs - 150) / (1500 - 150);
      dur = 0.6 + t * (1.8 - 0.6);
    } else if (Number.isFinite(totalSec) && totalSec > 0 && Number.isFinite(remainingSec)) {
      const progress = Math.max(0, Math.min(1, 1 - remainingSec / totalSec));
      dur = 1.6 - progress * (1.6 - 0.7);
    }
    const clamped = Math.max(0.6, Math.min(2.0, dur));
    return Math.round(clamped * 100) / 100;
  }

  function updateSpinDuration() {
    if (!activeRingSvg) return;
    const dur = computeSpinDurationSec({
      phase: activePhase,
      latencyMs: activeLatencyMs,
      remainingSec: countdownActive ? countdownRemainingSec : undefined,
      totalSec: countdownActive ? countdownTotalSec : undefined,
      overtime: countdownOvertime,
    });
    if (dur === lastSpinDurationSec) return;
    if (activeRingSvg.style && typeof activeRingSvg.style.setProperty === "function") {
      activeRingSvg.style.setProperty("--cs-pc-spin-duration", `${dur.toFixed(2)}s`);
      lastSpinDurationSec = dur;
    }
  }

  function createSvgEl(tag, attrs) {
    const el = document.createElementNS(SVG_NS, tag);
    if (attrs && typeof el.setAttribute === "function") {
      for (const [key, val] of Object.entries(attrs)) {
        el.setAttribute(key, String(val));
      }
    }
    return el;
  }

  function injectRingStyles(root) {
    if (!root || activeRingStyleInjected || typeof document === "undefined") return;
    if (typeof document.createElement !== "function" || typeof root.appendChild !== "function") {
      return;
    }
    const style = document.createElement("style");
    style.textContent = `
      .cs-pc-ring-svg {
        width: 56px;
        height: 56px;
        display: block;
      }
      .cs-pc-ring-svg.cs-pc-ring-spinning {
        animation: cs-pc-spin var(--cs-pc-spin-duration, 0.9s) linear infinite;
      }
      .cs-pc-ring-progress {
        transition: stroke-dashoffset 0.9s linear;
      }
      @keyframes cs-pc-spin {
        to { transform: rotate(360deg); }
      }
      @media (prefers-reduced-motion: reduce) {
        .cs-pc-ring-svg.cs-pc-ring-spinning {
          animation: cs-pc-spin var(--cs-pc-spin-duration, 0.9s) linear infinite;
        }
        .cs-pc-ring-progress {
          transition: none;
        }
      }
    `;
    root.appendChild(style);
    activeRingStyleInjected = true;
  }

  function setSvgClass(svg, spinning) {
    if (!svg) return;
    const cls = spinning ? "cs-pc-ring-svg cs-pc-ring-spinning" : "cs-pc-ring-svg";
    if (typeof svg.setAttribute === "function") {
      svg.setAttribute("class", cls);
    }
  }

  function ensureProgressRing() {
    if (activeRingWrap) return activeRingWrap;
    if (!activeOverlay || typeof document === "undefined" || typeof document.createElementNS !== "function") {
      return null;
    }
    injectRingStyles(activeShadowRoot || activeOverlay);

    const wrap = document.createElement("div");
    wrap.style.position = "relative";
    wrap.style.width = `${RING_SIZE}px`;
    wrap.style.height = `${RING_SIZE}px`;
    wrap.style.display = "flex";
    wrap.style.alignItems = "center";
    wrap.style.justifyContent = "center";
    if (typeof wrap.setAttribute === "function") {
      wrap.setAttribute("aria-hidden", "true");
      wrap.setAttribute("data-childsafe-ring", "1");
    }

    const svg = createSvgEl("svg", {
      class: "cs-pc-ring-svg cs-pc-ring-spinning",
      width: RING_SIZE,
      height: RING_SIZE,
      viewBox: `0 0 ${RING_SIZE} ${RING_SIZE}`,
    });

    const track = createSvgEl("circle", {
      cx: RING_CENTER,
      cy: RING_CENTER,
      r: RING_RADIUS,
      fill: "none",
      stroke: "rgba(148, 163, 184, 0.22)",
      "stroke-width": RING_STROKE_WIDTH,
    });

    const arc = createSvgEl("circle", {
      class: "cs-pc-ring-progress",
      cx: RING_CENTER,
      cy: RING_CENTER,
      r: RING_RADIUS,
      fill: "none",
      stroke: "#38bdf8",
      "stroke-width": RING_STROKE_WIDTH,
      "stroke-linecap": "round",
      "stroke-dasharray": RING_CIRCUMFERENCE.toFixed(2),
      "stroke-dashoffset": RING_INDETERMINATE_OFFSET.toFixed(2),
      transform: `rotate(-90 ${RING_CENTER} ${RING_CENTER})`,
    });

    svg.appendChild(track);
    svg.appendChild(arc);

    const label = document.createElement("span");
    label.textContent = "";
    label.style.position = "absolute";
    label.style.inset = "0";
    label.style.display = "flex";
    label.style.alignItems = "center";
    label.style.justifyContent = "center";
    label.style.fontSize = "13px";
    label.style.fontWeight = "700";
    label.style.fontVariantNumeric = "tabular-nums";
    label.style.color = "#e0f2fe";
    label.style.lineHeight = "1";
    label.style.pointerEvents = "none";

    wrap.appendChild(svg);
    wrap.appendChild(label);

    if (activeTextEl && typeof activeOverlay.insertBefore === "function") {
      activeOverlay.insertBefore(wrap, activeTextEl);
    } else if (typeof activeOverlay.appendChild === "function") {
      activeOverlay.appendChild(wrap);
    }

    activeRingWrap = wrap;
    activeRingSvg = svg;
    activeRingArc = arc;
    activeRingLabel = label;
    return wrap;
  }

  function renderCountdown() {
    if (!activeRingSvg || !activeRingArc || !activeRingLabel) return;

    updateSpinDuration();

    if (!countdownActive) {
      setSvgClass(activeRingSvg, true);
      if (typeof activeRingArc.setAttribute === "function") {
        activeRingArc.setAttribute("stroke-dashoffset", RING_INDETERMINATE_OFFSET.toFixed(2));
      }
      activeRingLabel.textContent = "";
      if (activeTextEl) {
        activeTextEl.textContent = activeNoticeText;
      }
      return;
    }

    if (countdownOvertime || countdownRemainingSec <= 0) {
      setSvgClass(activeRingSvg, true);
      if (typeof activeRingArc.setAttribute === "function") {
        activeRingArc.setAttribute("stroke-dashoffset", RING_INDETERMINATE_OFFSET.toFixed(2));
      }
      activeRingLabel.textContent = "...";
      if (activeTextEl) {
        activeTextEl.textContent = "Sắp sẵn sàng...";
      }
      return;
    }

    setSvgClass(activeRingSvg, false);
    const progress = Math.min(1, Math.max(0, countdownRemainingSec / countdownTotalSec));
    const offset = RING_CIRCUMFERENCE * progress;
    if (typeof activeRingArc.setAttribute === "function") {
      activeRingArc.setAttribute("stroke-dashoffset", offset.toFixed(2));
    }
    activeRingLabel.textContent = `${countdownRemainingSec}s`;
    if (activeTextEl) {
      activeTextEl.textContent = "Đang kiểm tra an toàn";
    }
  }

  function stopCountdown() {
    if (countdownTimer !== null) {
      clearInterval(countdownTimer);
      countdownTimer = null;
    }
    countdownTotalSec = 0;
    countdownRemainingSec = 0;
    countdownActive = false;
    countdownOvertime = false;
    renderCountdown();
  }

  function tickCountdown() {
    if (!countdownActive || !isCurtainActive()) {
      stopCountdown();
      return;
    }
    countdownRemainingSec = Math.max(0, countdownRemainingSec - 1);
    if (countdownRemainingSec <= 0) {
      countdownOvertime = true;
      if (countdownTimer !== null) {
        clearInterval(countdownTimer);
        countdownTimer = null;
      }
    }
    renderCountdown();
  }

  function startCountdown(estimatedSec) {
    stopCountdown();
    const total = Math.ceil(Number(estimatedSec));
    if (!Number.isFinite(total) || total <= 0) return false;
    if (!isCurtainActive()) return false;

    ensureProgressRing();
    countdownTotalSec = total;
    countdownRemainingSec = total;
    countdownActive = true;
    countdownOvertime = false;
    renderCountdown();

    if (typeof setInterval === "function") {
      countdownTimer = setInterval(tickCountdown, 1000);
    }
    return true;
  }

  const DART_SCHEME_RE = /^\s*(?:javascript|vbscript):/i;

  function isSafeRestoreSrc(rawUrl) {
    if (typeof rawUrl !== "string") return false;
    const trimmed = rawUrl.trim();
    if (!trimmed || trimmed === "about:blank") return false;
    if (DART_SCHEME_RE.test(trimmed)) return false;
    return true;
  }

  function exitPictureInPictureSafely() {
    try {
      if (
        typeof document !== "undefined" &&
        document.pictureInPictureElement &&
        typeof document.exitPictureInPicture === "function"
      ) {
        const res = document.exitPictureInPicture();
        if (res && typeof res.catch === "function") {
          res.catch(() => {});
        }
      }
    } catch (_err) {
      // Ignore PiP exit errors.
    }
  }

  function queryAllMediaDeep(root, selector, maxDepth = 4) {
    const results = [];
    const seen = new Set();
    const visit = (node, depth) => {
      if (!node || depth > maxDepth) return;
      if (typeof node.querySelectorAll === "function") {
        try {
          const matches = node.querySelectorAll(selector);
          if (matches) {
            for (let i = 0; i < matches.length; i++) {
              const m = matches[i];
              if (m && !seen.has(m)) {
                seen.add(m);
                results.push(m);
              }
            }
          }
        } catch (_err) {
          // Ignore selector errors in minimal mocks.
        }
        if (depth < maxDepth) {
          try {
            const all = node.querySelectorAll("*");
            if (all) {
              for (let i = 0; i < all.length; i++) {
                const child = all[i];
                if (child && child.shadowRoot) {
                  visit(child.shadowRoot, depth + 1);
                }
              }
            }
          } catch (_err) {
            // Ignore shadow traversal errors.
          }
        }
      }
    };
    visit(root, 0);
    return results;
  }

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
  const savedIframeSrcdocs = new WeakMap();
  const neutralizedIframes = new Set();

  function observeNeutralizedIframe(iframeEl) {
    if (!activeMutationObserver || !iframeEl) return;
    try {
      activeMutationObserver.observe(iframeEl, {
        attributes: true,
        attributeFilter: ["src", "srcdoc"],
      });
    } catch (_err) {
      // Ignore observe errors on mock nodes.
    }
  }

  function neutralizeIframe(iframeEl) {
    if (!iframeEl || typeof iframeEl.tagName !== "string") return;
    if (iframeEl.tagName.toLowerCase() !== "iframe") return;
    try {
      const attrSrc =
        typeof iframeEl.getAttribute === "function"
          ? iframeEl.getAttribute("src")
          : null;
      const currentSrc = iframeEl.src || attrSrc || "";
      if (isSafeRestoreSrc(currentSrc) && !savedIframeSrcs.has(iframeEl)) {
        savedIframeSrcs.set(iframeEl, currentSrc);
      }

      const hasSrcdocAttr =
        typeof iframeEl.hasAttribute === "function"
          ? iframeEl.hasAttribute("srcdoc")
          : typeof iframeEl.getAttribute === "function" &&
            iframeEl.getAttribute("srcdoc") !== null;
      if (hasSrcdocAttr && !savedIframeSrcdocs.has(iframeEl)) {
        const currentSrcdoc =
          typeof iframeEl.getAttribute === "function"
            ? iframeEl.getAttribute("srcdoc")
            : iframeEl.srcdoc;
        if (typeof currentSrcdoc === "string") {
          savedIframeSrcdocs.set(iframeEl, currentSrcdoc);
        }
      }

      if (typeof iframeEl.removeAttribute === "function") {
        iframeEl.removeAttribute("srcdoc");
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
      observeNeutralizedIframe(iframeEl);
    } catch (_err) {
      // Ignore iframe neutralization errors.
    }
  }

  function restoreNeutralizedIframes() {
    for (const iframeEl of neutralizedIframes) {
      try {
        if (iframeEl && iframeEl.isConnected === false) {
          savedIframeSrcs.delete(iframeEl);
          savedIframeSrcdocs.delete(iframeEl);
          continue;
        }
        if (savedIframeSrcdocs.has(iframeEl)) {
          const origSrcdoc = savedIframeSrcdocs.get(iframeEl);
          if (typeof iframeEl.setAttribute === "function") {
            iframeEl.setAttribute("srcdoc", origSrcdoc);
          } else {
            iframeEl.srcdoc = origSrcdoc;
          }
          savedIframeSrcdocs.delete(iframeEl);
        }
        const origSrc = savedIframeSrcs.get(iframeEl);
        if (isSafeRestoreSrc(origSrc)) {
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

  function pauseAndMuteMediaEl(el) {
    if (!el || typeof el.tagName !== "string") return;
    const tag = el.tagName.toLowerCase();
    if (tag === "iframe") {
      neutralizeIframe(el);
      return;
    }
    if (tag === "video" || tag === "audio") {
      try {
        if (tag === "video") {
          el.disablePictureInPicture = true;
        }
        if (typeof el.pause === "function") el.pause();
        el.muted = true;
      } catch (_err) {
        // Ignore single media pause errors.
      }
    }
  }

  function silenceAllPageMedia() {
    exitPictureInPictureSafely();
    if (typeof document === "undefined") return;
    try {
      const videos = queryAllMediaDeep(document, "video");
      for (let i = 0; i < videos.length; i++) {
        pauseAndMuteMediaEl(videos[i]);
      }
      const audios = queryAllMediaDeep(document, "audio");
      for (let i = 0; i < audios.length; i++) {
        pauseAndMuteMediaEl(audios[i]);
      }
      const iframes = queryAllMediaDeep(document, "iframe");
      for (let i = 0; i < iframes.length; i++) {
        neutralizeIframe(iframes[i]);
      }
    } catch (_err) {
      // Ignore query errors.
    }
  }

  function pauseAndMuteTopFrameVideos(targetEl, pauseAll = false) {
    try {
      exitPictureInPictureSafely();
      const targetTag =
        targetEl && typeof targetEl.tagName === "string"
          ? targetEl.tagName.toLowerCase()
          : "";
      if (targetTag === "iframe") {
        neutralizeIframe(targetEl);
        if (!pauseAll) return;
      } else if (targetTag === "video" || targetTag === "audio") {
        pauseAndMuteMediaEl(targetEl);
        if (!pauseAll) return;
      } else if (targetEl) {
        // Target is a wrapper container: silence all nested media inside it.
        const nestedVideos = queryAllMediaDeep(targetEl, "video");
        for (let i = 0; i < nestedVideos.length; i++) {
          pauseAndMuteMediaEl(nestedVideos[i]);
        }
        const nestedAudios = queryAllMediaDeep(targetEl, "audio");
        for (let i = 0; i < nestedAudios.length; i++) {
          pauseAndMuteMediaEl(nestedAudios[i]);
        }
        const nestedIframes = queryAllMediaDeep(targetEl, "iframe");
        for (let i = 0; i < nestedIframes.length; i++) {
          neutralizeIframe(nestedIframes[i]);
        }
        if (!pauseAll) return;
      }

      if (pauseAll) {
        silenceAllPageMedia();
      }
    } catch (_err) {
      // Ignore query errors.
    }
  }

  function updateOverlayPosition() {
    if (!activeOverlay || !activeTargetEl) return;
    try {
      if (
        activeTargetEl.isConnected === false ||
        (typeof document !== "undefined" &&
          (activeTargetEl === document.documentElement ||
            activeTargetEl === document.body))
      ) {
        activeOverlay.style.display = "flex";
        activeOverlay.style.top = "0";
        activeOverlay.style.left = "0";
        activeOverlay.style.width = "100vw";
        activeOverlay.style.height = "100vh";
        return;
      }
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

  function shouldEnforceForTarget(el) {
    if (!isCurtainActive()) return false;
    if (activePauseAll || !activeTargetEl) return true;
    if (el === activeTargetEl) return true;
    if (
      activeTargetEl &&
      typeof activeTargetEl.contains === "function" &&
      el
    ) {
      try {
        if (activeTargetEl.contains(el)) return true;
      } catch (_err) {
        // Ignore contains errors.
      }
    }
    return false;
  }

  function handleActiveMediaEvent(event) {
    if (!isCurtainActive()) return;
    const type = event && typeof event.type === "string" ? event.type : "";
    const target = event ? event.target : null;
    if (type === "enterpictureinpicture") {
      if (!target || shouldEnforceForTarget(target)) {
        exitPictureInPictureSafely();
      }
      return;
    }
    if (target && shouldEnforceForTarget(target)) {
      pauseAndMuteMediaEl(target);
      exitPictureInPictureSafely();
    }
  }

  function handleCurtainMutations(mutations) {
    if (!isCurtainActive() || neutralizingInObserver) return;
    neutralizingInObserver = true;
    try {
      for (let i = 0; i < mutations.length; i++) {
        const m = mutations[i];
        if (!m) continue;
        if (m.type === "attributes" && m.target && neutralizedIframes.has(m.target)) {
          const curSrc =
            typeof m.target.getAttribute === "function"
              ? m.target.getAttribute("src")
              : m.target.src;
          const hasSrcdoc =
            typeof m.target.hasAttribute === "function"
              ? m.target.hasAttribute("srcdoc")
              : typeof m.target.getAttribute === "function" &&
                m.target.getAttribute("srcdoc") !== null;
          if (curSrc !== "about:blank" || hasSrcdoc) {
            neutralizeIframe(m.target);
          }
        } else if (m.type === "childList" && m.addedNodes) {
          for (let j = 0; j < m.addedNodes.length; j++) {
            const node = m.addedNodes[j];
            if (!node || typeof node.tagName !== "string") continue;
            if (!activePauseAll && !shouldEnforceForTarget(node)) continue;
            pauseAndMuteMediaEl(node);
            if (typeof node.querySelectorAll === "function") {
              const vs = queryAllMediaDeep(node, "video");
              for (let k = 0; k < vs.length; k++) pauseAndMuteMediaEl(vs[k]);
              const as = queryAllMediaDeep(node, "audio");
              for (let k = 0; k < as.length; k++) pauseAndMuteMediaEl(as[k]);
              const is = queryAllMediaDeep(node, "iframe");
              for (let k = 0; k < is.length; k++) neutralizeIframe(is[k]);
            }
          }
        }
      }
    } finally {
      neutralizingInObserver = false;
    }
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

    if (activeMutationObserver) {
      try {
        activeMutationObserver.disconnect();
      } catch (_err) {
        // Ignore disconnect errors.
      }
      activeMutationObserver = null;
    }

    if (activeMediaListenersAttached) {
      if (typeof document !== "undefined" && typeof document.removeEventListener === "function") {
        try {
          document.removeEventListener("play", handleActiveMediaEvent, true);
          document.removeEventListener("playing", handleActiveMediaEvent, true);
          document.removeEventListener("volumechange", handleActiveMediaEvent, true);
          document.removeEventListener("enterpictureinpicture", handleActiveMediaEvent, true);
        } catch (_err) {
          // Ignore removeEventListener errors.
        }
      }
      activeMediaListenersAttached = false;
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

  function hidePlayerCurtain(opts = {}) {
    stopCountdown();
    detachTracking();
    const shouldRestore = !opts || opts.restoreIframes !== false;
    if (shouldRestore) {
      restoreNeutralizedIframes();
    }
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
    activePauseAll = false;
    activeRingWrap = null;
    activeRingSvg = null;
    activeRingArc = null;
    activeRingLabel = null;
    activeTextEl = null;
    activeNoticeText = DEFAULT_NOTICE_TEXT;
    activeShadowRoot = null;
    activeRingStyleInjected = false;
    activePhase = null;
    activeLatencyMs = null;
    lastSpinDurationSec = null;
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
    const pauseAll = Boolean(opts.pauseAll);
    const noticeText =
      typeof opts.message === "string" && opts.message.trim()
        ? opts.message.trim()
        : DEFAULT_NOTICE_TEXT;

    if (activeHost) {
      hidePlayerCurtain({ restoreIframes: false });
    }

    exitFullscreenSafely();
    pauseAndMuteTopFrameVideos(targetEl, pauseAll);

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
    activePauseAll = pauseAll;
    activeTextEl = textEl;
    activeNoticeText = noticeText;
    activeShadowRoot = shadow;
    activeRingStyleInjected = false;
    activePhase = opts.phase ? String(opts.phase) : null;
    activeLatencyMs =
      typeof opts.latencyMs === "number" && Number.isFinite(opts.latencyMs) && opts.latencyMs >= 0
        ? opts.latencyMs
        : null;
    lastSpinDurationSec = null;
    if (opts.estimatedWaitSec !== undefined && opts.estimatedWaitSec !== null) {
      startCountdown(opts.estimatedWaitSec);
    }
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

    if (typeof MutationObserver === "function") {
      try {
        activeMutationObserver = new MutationObserver(handleCurtainMutations);
        const obsRoot = document.documentElement || document.body;
        if (obsRoot) {
          activeMutationObserver.observe(obsRoot, {
            childList: true,
            subtree: true,
          });
        }
        for (const iframeEl of neutralizedIframes) {
          observeNeutralizedIframe(iframeEl);
        }
      } catch (_err) {
        activeMutationObserver = null;
      }
    }

    if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
      try {
        document.addEventListener("play", handleActiveMediaEvent, true);
        document.addEventListener("playing", handleActiveMediaEvent, true);
        document.addEventListener("volumechange", handleActiveMediaEvent, true);
        document.addEventListener("enterpictureinpicture", handleActiveMediaEvent, true);
        activeMediaListenersAttached = true;
      } catch (_err) {
        // Ignore addEventListener errors.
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

  function findLargestMediaTarget() {
    if (typeof document === "undefined") return null;
    const candidates = [
      ...queryAllMediaDeep(document, "video"),
      ...queryAllMediaDeep(document, "iframe"),
    ];
    let best = null;
    let bestArea = 0;
    for (let i = 0; i < candidates.length; i++) {
      const el = candidates[i];
      if (!el || typeof el.getBoundingClientRect !== "function") continue;
      try {
        const rect = el.getBoundingClientRect();
        const area = rect ? Math.max(0, rect.width) * Math.max(0, rect.height) : 0;
        if (area > bestArea) {
          bestArea = area;
          best = el;
        }
      } catch (_err) {
        // Ignore rect errors.
      }
    }
    return best || document.documentElement || document.body || null;
  }

  if (
    typeof chrome !== "undefined" &&
    chrome.runtime &&
    chrome.runtime.onMessage &&
    typeof chrome.runtime.onMessage.addListener === "function"
  ) {
    try {
      chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
        if (!sender || sender.id !== chrome.runtime.id || sender.tab) return;
        if (!msg || msg.type !== "APPLY_PLAYER_CURTAIN") return;
        const target = findLargestMediaTarget();
        const applied = target
          ? showPlayerCurtain(target, {
              message: msg.message,
              reason: msg.reason,
              hostname: msg.hostname,
              pauseAll: msg.pauseAll !== false,
              estimatedWaitSec: msg.estimatedWaitSec,
              phase: msg.phase,
              latencyMs: msg.latencyMs,
            })
          : false;
        if (typeof sendResponse === "function") {
          sendResponse({ ok: true, applied });
        }
      });
    } catch (_err) {
      // Ignore message listener errors.
    }
  }

  globalThis.ChildSafePlayerCurtain = {
    showPlayerCurtain,
    hidePlayerCurtain,
    isCurtainActive,
    neutralizeIframe,
    silenceAllPageMedia,
    startCountdown,
    stopCountdown,
    computeSpinDurationSec,
  };
})();
