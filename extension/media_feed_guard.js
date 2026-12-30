/**
 * ChildSafe AVT Guard — Universal Per-Media Scroll Guard (Phase E2)
 *
 * Automatically detects UGC/forum/media-feed pages (zero hardcoded adult domains),
 * watches large post <img> and <video>/<iframe> elements via IntersectionObserver,
 * batches viewport-settled images to ESCALATE_MEDIA_BATCH, and applies per-item
 * blur/badge or player curtain based on tile_nsfw_probs.
 *
 * Security invariants:
 * - Zero innerHTML (textContent only).
 * - Never runs on private/sensitive pages (email, chat, banking, LAN, /login, /inbox).
 * - Re-checks visible sensitive inputs right before sending every batch (PE-W3).
 */
(() => {
  "use strict";

  const core =
    typeof globalThis !== "undefined" && globalThis.ChildSafeGuardCore
      ? globalThis.ChildSafeGuardCore
      : null;

  const STYLE_ID = "childsafe-media-guard-style";
  const PENDING_BLUR_CLASS = "childsafe-media-pending-blur";
  const NSFW_BLUR_CLASS = "childsafe-media-nsfw-blur";
  const BADGE_CLASS = "childsafe-media-badge";
  const BADGE_ATTR = "data-childsafe-media-badge";
  const BADGE_TEXT = "ChildSafe đã che ảnh nhạy cảm (18+)";
  const VIDEO_BADGE_TEXT = "ChildSafe đã che video nhạy cảm (18+)";

  const IO_ROOT_MARGIN = "300px";
  const PENDING_FAILSAFE_MS = 2200;
  const VIDEO_PENDING_FAILSAFE_MS = 2500;
  const VIDEO_LOADEDDATA_FALLBACK_MS = 800;
  const VIDEO_WATCH_INTERVAL_MS = 8000;
  const VIDEO_CAPTURE_SIZE = 224;
  const VIDEO_CAPTURE_QUALITY = 0.65;
  const DWELL_MS = 180;
  const MUTATION_DEBOUNCE_MS = 200;
  const BATCH_MAX_SIZE = 5;
  const BATCH_MIN_INTERVAL_MS = 1200;

  const MIN_IMG_WIDTH = 150;
  const MIN_IMG_HEIGHT = 100;
  const MIN_VIDEO_WIDTH = 200;
  const MIN_VIDEO_HEIGHT = 140;

  const NSFW_THRESHOLD_DEFAULT = 0.88;
  const NSFW_THRESHOLD_SUSPICIOUS = 0.75;
  const UNBLUR_THRESHOLD = 0.55;
  const ESCALATE_NSFW_COUNT = 3;

  const UGC_URL_MARKERS = [
    "/threads/",
    "/thread/",
    "/forum",
    "/topic/",
    "/topics/",
    "/r/",
    "/comments/",
    "/diendan",
  ];
  const FORUM_GENERATOR_RE = /(?:discourse|vbulletin|phpbb|flarum|xenforo)/i;
  const UGC_POST_BLOCK_SELECTOR =
    '.message-body, article, [data-testid="comment"], .post-body, .post-content, .post_content, .postbody, .forum-post, .comment-body, [data-testid="post"]';
  const EXPLICIT_UGC_POST_CLASS_RE =
    /(?:^|[\s_-])(?:message-body|forum-post|comment-body|post-body|post-content|post_content|postbody)(?:$|[\s_-])/i;
  const MEDIA_CARD_CLASS_RE =
    /\btpost(?:mv|[a-z0-9_-]*)?\b|(?:^|[\s_-])(?:movie|film|anime|video|media)[_-]?(?:card|item|poster|thumb|thumbnail|box|tile)(?:$|[\s_-])|(?:^|[\s_-])(?:poster|thumbnail)(?:$|[\s_-])/i;
  const EXCLUDED_ANCESTOR_SELECTOR =
    'header, nav, footer, .avatar, [class*="avatar"], [class*="emoji"], [class*="smilie"]';
  const EXCLUDED_CLASS_RE = /(?:avatar|emoji|smilie)/i;
  const EXCLUDED_TAGS = new Set(["HEADER", "NAV", "FOOTER"]);

  const PRIVATE_MEDIA_HOST_DENYLIST = new Set([
    "mail.google.com",
    "accounts.google.com",
    "docs.google.com",
    "drive.google.com",
    "outlook.live.com",
    "outlook.office.com",
    "outlook.office365.com",
    "login.microsoftonline.com",
    "messenger.com",
    "zalo.me",
    "chat.zalo.me",
    "discord.com",
    "web.whatsapp.com",
    "web.telegram.org",
    "slack.com",
    "teams.microsoft.com",
    "appleid.apple.com",
    "icloud.com",
    "vietcombank.com.vn",
    "techcombank.com.vn",
    "mbbank.com.vn",
    "bidv.com.vn",
    "acb.com.vn",
    "tpb.vn",
    "vpbank.com.vn",
    "agribank.com.vn",
    "momo.vn",
    "zalopay.vn",
    "vnpay.vn",
    "paypal.com",
    "stripe.com",
  ]);

  const GENERAL_COMMUNITY_HOSTS = new Set([
    "reddit.com",
    "facebook.com",
    "x.com",
    "twitter.com",
    "voz.vn",
    "tinhte.vn",
    "webtretho.com",
    "spiderum.com",
    "threads.net",
    "instagram.com",
  ]);

  function normalizeHostname(rawHost) {
    if (core && typeof core.normalizeHostname === "function") {
      return core.normalizeHostname(rawHost);
    }
    return String(rawHost || "")
      .trim()
      .toLowerCase()
      .replace(/\.+$/, "");
  }

  function isHostInSet(rawHostname, hostSet) {
    const hostname = normalizeHostname(rawHostname);
    if (!hostname) return false;
    if (hostSet.has(hostname)) return true;
    for (const allowed of hostSet) {
      if (hostname.endsWith("." + allowed)) return true;
    }
    return false;
  }

  function isSafeHost(rawHostname) {
    if (core && typeof core.isSafeHost === "function") {
      return core.isSafeHost(rawHostname);
    }
    return false;
  }

  function isCommunityOrSafeHost(rawHostname) {
    return (
      isHostInSet(rawHostname, GENERAL_COMMUNITY_HOSTS) ||
      isSafeHost(rawHostname)
    );
  }

  function isPrivateOrLocalHost(rawHostname) {
    if (core && typeof core.isPrivateOrLocalHost === "function") {
      return core.isPrivateOrLocalHost(rawHostname);
    }
    const hostname = normalizeHostname(rawHostname);
    if (!hostname) return true;
    return (
      hostname === "localhost" ||
      hostname.endsWith(".localhost") ||
      hostname === "127.0.0.1" ||
      hostname.endsWith(".local") ||
      hostname.endsWith(".internal") ||
      hostname.endsWith(".lan") ||
      hostname.includes(":") ||
      !hostname.includes(".") ||
      /^192\.168\./.test(hostname) ||
      /^10\./.test(hostname) ||
      /^172\.(1[6-9]|2\d|3[01])\./.test(hostname)
    );
  }

  function hasVisibleSensitiveInputs(doc, win) {
    if (!doc) return false;
    if (core && typeof core.findVisibleSensitiveInputs === "function") {
      return core.findVisibleSensitiveInputs(doc, win).hasVisible;
    }
    if (typeof doc.querySelector === "function") {
      return Boolean(doc.querySelector('input[type="password" i]'));
    }
    return false;
  }

  function isAllowedMediaFeedUrl(rawHostname, rawPathname, options) {
    const opts = options && typeof options === "object" ? options : {};
    const protocolRaw =
      typeof opts.protocol === "string"
        ? opts.protocol
        : typeof window !== "undefined" &&
            window.location &&
            typeof window.location.protocol === "string"
          ? window.location.protocol
          : "https:";
    const protocol = protocolRaw.toLowerCase();
    if (protocol !== "http:" && protocol !== "https:") return false;

    const hostname = normalizeHostname(rawHostname);
    if (!hostname) return false;
    if (hostname === "youtube.com" || hostname.endsWith(".youtube.com")) {
      return false;
    }
    if (isPrivateOrLocalHost(hostname)) return false;
    if (isHostInSet(hostname, PRIVATE_MEDIA_HOST_DENYLIST)) return false;

    const hash =
      typeof opts.hash === "string"
        ? opts.hash
        : typeof window !== "undefined" &&
            window.location &&
            typeof window.location.hash === "string"
          ? window.location.hash
          : "";
    if (
      core &&
      typeof core.hasSensitivePathSegment === "function" &&
      core.hasSensitivePathSegment(rawPathname, hash)
    ) {
      return false;
    }

    const doc =
      opts.doc !== undefined
        ? opts.doc
        : typeof document !== "undefined"
          ? document
          : null;
    const win =
      opts.win !== undefined
        ? opts.win
        : typeof window !== "undefined"
          ? window
          : null;
    if (hasVisibleSensitiveInputs(doc, win)) return false;

    if (isHostInSet(hostname, GENERAL_COMMUNITY_HOSTS)) {
      return true;
    }

    if (core && typeof core.isSensitivePageForCapture === "function") {
      if (
        core.isSensitivePageForCapture(hostname, rawPathname, {
          protocol,
          hash,
          doc: null,
        })
      ) {
        return false;
      }
    }

    return true;
  }

  function isUgcMediaFeedPage(doc, url) {
    let urlStr = "";
    if (typeof url === "string") {
      urlStr = url;
    } else if (url && typeof url.href === "string") {
      urlStr = url.href;
    } else if (url && typeof url.pathname === "string") {
      urlStr = url.pathname;
    }

    if (urlStr) {
      let pathname = urlStr.toLowerCase();
      try {
        pathname = new URL(urlStr).pathname.toLowerCase();
      } catch (_err) {
        pathname = urlStr.split("?")[0].split("#")[0].toLowerCase();
      }
      for (let i = 0; i < UGC_URL_MARKERS.length; i++) {
        if (pathname.includes(UGC_URL_MARKERS[i])) {
          return true;
        }
      }
    }

    if (!doc) return false;

    if (typeof doc.querySelector === "function") {
      try {
        if (doc.querySelector('html[data-app="public"]')) return true;
        if (doc.querySelector(".p-body, .message-body")) return true;
        const genMeta = doc.querySelector('meta[name="generator"]');
        if (
          genMeta &&
          typeof genMeta.getAttribute === "function" &&
          FORUM_GENERATOR_RE.test(String(genMeta.getAttribute("content") || ""))
        ) {
          return true;
        }
      } catch (_err) {
        // Ignore invalid selector in minimal mocks.
      }
    }

    if (typeof doc.querySelectorAll === "function") {
      try {
        const postBlocks = doc.querySelectorAll(UGC_POST_BLOCK_SELECTOR);
        if (postBlocks && postBlocks.length >= 3) {
          let ugcCount = 0;
          for (let i = 0; i < postBlocks.length; i++) {
            const el = postBlocks[i];
            const tag =
              el && typeof el.tagName === "string"
                ? el.tagName.toUpperCase()
                : "";
            if (tag === "ARTICLE") {
              let cls = "";
              if (el && typeof el.className === "string") {
                cls = el.className;
              } else if (el && typeof el.getAttribute === "function") {
                cls = String(el.getAttribute("class") || "");
              }
              const testId =
                el && typeof el.getAttribute === "function"
                  ? String(el.getAttribute("data-testid") || "").toLowerCase()
                  : "";
              const isExplicitUgc =
                testId === "comment" ||
                testId === "post" ||
                (cls && EXPLICIT_UGC_POST_CLASS_RE.test(cls));
              if (!isExplicitUgc && cls && MEDIA_CARD_CLASS_RE.test(cls)) {
                continue;
              }
            }
            ugcCount += 1;
            if (ugcCount >= 3) {
              return true;
            }
          }
        }
      } catch (_err) {
        // Ignore invalid selector in minimal mocks.
      }
    }

    return false;
  }

  function getElementDimensions(el) {
    if (!el || typeof el !== "object") return { width: 0, height: 0 };
    if (typeof el.getBoundingClientRect === "function") {
      try {
        const rect = el.getBoundingClientRect();
        if (
          rect &&
          typeof rect.width === "number" &&
          typeof rect.height === "number"
        ) {
          return { width: rect.width, height: rect.height };
        }
      } catch (_err) {
        // Fall through to attribute/natural sizes.
      }
    }
    const nw = typeof el.naturalWidth === "number" ? el.naturalWidth : 0;
    const nh = typeof el.naturalHeight === "number" ? el.naturalHeight : 0;
    if (nw > 0 || nh > 0) {
      return { width: nw, height: nh };
    }
    const w = typeof el.width === "number" ? el.width : 0;
    const h = typeof el.height === "number" ? el.height : 0;
    return { width: w, height: h };
  }

  function hasExcludedAncestor(el) {
    if (!el || typeof el !== "object") return true;
    if (typeof el.closest === "function") {
      try {
        if (el.closest(EXCLUDED_ANCESTOR_SELECTOR)) return true;
      } catch (_err) {
        // Fall through to manual walk.
      }
    }
    let cur = el;
    let depth = 0;
    while (cur && depth < 32) {
      const tag =
        typeof cur.tagName === "string" ? cur.tagName.toUpperCase() : "";
      if (EXCLUDED_TAGS.has(tag)) return true;
      const cls =
        typeof cur.className === "string"
          ? cur.className
          : cur.classList && typeof cur.classList.toString === "function"
            ? cur.classList.toString()
            : "";
      if (cls && EXCLUDED_CLASS_RE.test(cls)) return true;
      cur = cur.parentElement || cur.parentNode || null;
      depth++;
    }
    return false;
  }

  function getImageUrl(el) {
    if (!el || typeof el !== "object") return "";
    const raw = String(
      el.currentSrc ||
        el.src ||
        (typeof el.getAttribute === "function" &&
          (el.getAttribute("data-src") || el.getAttribute("src"))) ||
        ""
    ).trim();
    if (!/^https?:\/\//i.test(raw)) return "";
    return raw;
  }

  function isEligibleMediaImage(el) {
    if (!el || typeof el !== "object") return false;
    const tag = typeof el.tagName === "string" ? el.tagName.toUpperCase() : "";
    if (tag && tag !== "IMG") return false;
    if (hasExcludedAncestor(el)) return false;
    const { width, height } = getElementDimensions(el);
    if (width < MIN_IMG_WIDTH || height < MIN_IMG_HEIGHT) return false;
    const url = getImageUrl(el);
    if (!url) return false;
    return true;
  }

  function ensureStyleInjected(doc) {
    if (!doc || typeof doc.getElementById !== "function") return;
    if (doc.getElementById(STYLE_ID)) return;
    if (typeof doc.createElement !== "function") return;
    const parent = doc.head || doc.documentElement;
    if (!parent || typeof parent.appendChild !== "function") return;
    try {
      const style = doc.createElement("style");
      style.id = STYLE_ID;
      style.textContent = [
        `.${PENDING_BLUR_CLASS} { filter: blur(28px) !important; transition: filter 150ms ease !important; }`,
        `.${NSFW_BLUR_CLASS} { filter: blur(28px) !important; pointer-events: none !important; transition: filter 150ms ease !important; }`,
        `.${BADGE_CLASS} { position: relative; display: block; width: fit-content; max-width: calc(100% - 16px); white-space: normal; text-align: center; margin: 6px auto; padding: 5px 12px; border-radius: 999px; background: rgba(15, 23, 42, 0.94); color: #fde68a; border: 1px solid rgba(253, 230, 138, 0.35); font-size: 12px; font-weight: 600; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; line-height: 1.4; z-index: 2147483000; box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35); }`,
      ].join("\n");
      parent.appendChild(style);
    } catch (_err) {
      // Ignore style injection errors.
    }
  }

  function attachNsfwBadge(el, doc, customText) {
    if (!el || !doc || typeof doc.createElement !== "function") return;
    const parent = el.parentNode;
    if (!parent || typeof parent.insertBefore !== "function") return;
    const prev = el.previousElementSibling;
    if (
      prev &&
      typeof prev.getAttribute === "function" &&
      prev.getAttribute(BADGE_ATTR) === "1"
    ) {
      return;
    }
    const badge = doc.createElement("div");
    badge.className = BADGE_CLASS;
    if (typeof badge.setAttribute === "function") {
      badge.setAttribute(BADGE_ATTR, "1");
    }
    badge.textContent =
      typeof customText === "string" && customText ? customText : BADGE_TEXT;
    parent.insertBefore(badge, el);
  }

  function tryCaptureVideoFrameDataUrl(videoEl) {
    if (!videoEl || typeof videoEl !== "object") return null;
    const readyState =
      typeof videoEl.readyState === "number" ? videoEl.readyState : 0;
    const videoWidth =
      typeof videoEl.videoWidth === "number" ? videoEl.videoWidth : 0;
    const videoHeight =
      typeof videoEl.videoHeight === "number" ? videoEl.videoHeight : 0;
    if (readyState < 2 || videoWidth <= 0 || videoHeight <= 0) return null;
    if (
      typeof document === "undefined" ||
      typeof document.createElement !== "function"
    ) {
      return null;
    }
    try {
      const canvas = document.createElement("canvas");
      if (
        !canvas ||
        typeof canvas.getContext !== "function" ||
        typeof canvas.toDataURL !== "function"
      ) {
        return null;
      }
      canvas.width = VIDEO_CAPTURE_SIZE;
      canvas.height = VIDEO_CAPTURE_SIZE;
      const ctx = canvas.getContext("2d");
      if (!ctx || typeof ctx.drawImage !== "function") return null;
      ctx.drawImage(videoEl, 0, 0, VIDEO_CAPTURE_SIZE, VIDEO_CAPTURE_SIZE);
      const dataUrl = canvas.toDataURL("image/jpeg", VIDEO_CAPTURE_QUALITY);
      if (
        typeof dataUrl !== "string" ||
        !dataUrl.startsWith("data:image/jpeg;base64,")
      ) {
        return null;
      }
      return dataUrl;
    } catch (_err) {
      return null;
    }
  }

  const savedIframeSrcs = new WeakMap();
  const savedIframeSrcdocs = new WeakMap();
  const DART_SCHEME_RE = /^\s*(?:javascript|vbscript):/i;

  function isSafeRestoreSrc(rawUrl) {
    if (typeof rawUrl !== "string") return false;
    const trimmed = rawUrl.trim();
    if (!trimmed || trimmed === "about:blank") return false;
    if (DART_SCHEME_RE.test(trimmed)) return false;
    return true;
  }

  function saveIframeAttrs(iframeEl) {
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
    } catch (_err) {
      // Ignore attribute read errors.
    }
  }

  function neutralizeIframeLocal(iframeEl) {
    if (!iframeEl || typeof iframeEl.tagName !== "string") return;
    if (iframeEl.tagName.toUpperCase() !== "IFRAME") return;
    saveIframeAttrs(iframeEl);
    try {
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
    } catch (_err) {
      // Ignore iframe neutralization errors.
    }
  }

  function restoreIframeLocal(iframeEl) {
    if (!iframeEl || typeof iframeEl.tagName !== "string") return;
    if (iframeEl.tagName.toUpperCase() !== "IFRAME") return;
    try {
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

  function silenceBlurredVideoEl(videoEl, doc) {
    try {
      videoEl.disablePictureInPicture = true;
      const d = doc !== undefined ? doc : typeof document !== "undefined" ? document : null;
      if (
        d &&
        d.pictureInPictureElement === videoEl &&
        typeof d.exitPictureInPicture === "function"
      ) {
        const res = d.exitPictureInPicture();
        if (res && typeof res.catch === "function") res.catch(() => {});
      }
      if (typeof videoEl.pause === "function") videoEl.pause();
      videoEl.muted = true;
    } catch (_err) {
      // Ignore single video pause errors.
    }
  }

  function applyNsfwVideoBlur(videoEl, options) {
    if (!videoEl || typeof videoEl !== "object") {
      return { newlyBlocked: false, tag: "", reason: "", hostname: "" };
    }
    const opts = options && typeof options === "object" ? options : {};
    const doc =
      opts.doc !== undefined
        ? opts.doc
        : typeof document !== "undefined"
          ? document
          : null;
    const reason = typeof opts.reason === "string" ? opts.reason : "adult_visual";
    const hostname = normalizeHostname(opts.hostname || "");
    const blockedVideoEls =
      opts.blockedVideoEls instanceof Set ? opts.blockedVideoEls : null;

    ensureStyleInjected(doc);
    if (videoEl.classList) {
      videoEl.classList.remove(PENDING_BLUR_CLASS);
      if (!videoEl.classList.contains(NSFW_BLUR_CLASS)) {
        videoEl.classList.add(NSFW_BLUR_CLASS);
      }
    }
    attachNsfwBadge(videoEl, doc, VIDEO_BADGE_TEXT);

    const tag =
      typeof videoEl.tagName === "string" ? videoEl.tagName.toUpperCase() : "";
    if (tag === "VIDEO") {
      silenceBlurredVideoEl(videoEl, doc);
    } else if (tag === "IFRAME") {
      neutralizeIframeLocal(videoEl);
    }

    let newlyBlocked = false;
    if (blockedVideoEls) {
      if (!blockedVideoEls.has(videoEl)) {
        blockedVideoEls.add(videoEl);
        newlyBlocked = true;
      }
    } else {
      newlyBlocked = true;
    }

    return { newlyBlocked, tag, reason, hostname };
  }

  function removeAllMediaBlurs(doc) {
    if (!doc || typeof doc.querySelectorAll !== "function") return;
    const pending = doc.querySelectorAll(`.${PENDING_BLUR_CLASS}`);
    for (let i = 0; i < pending.length; i++) {
      if (pending[i] && pending[i].classList) {
        pending[i].classList.remove(PENDING_BLUR_CLASS);
      }
    }
    const blocked = doc.querySelectorAll(`.${NSFW_BLUR_CLASS}`);
    for (let i = 0; i < blocked.length; i++) {
      const el = blocked[i];
      if (!el) continue;
      if (el.classList) {
        el.classList.remove(NSFW_BLUR_CLASS);
      }
      if (typeof el.tagName === "string" && el.tagName.toUpperCase() === "IFRAME") {
        restoreIframeLocal(el);
      }
    }
    const badges = doc.querySelectorAll(`[${BADGE_ATTR}="1"]`);
    for (let i = 0; i < badges.length; i++) {
      const b = badges[i];
      if (b && b.parentNode && typeof b.parentNode.removeChild === "function") {
        b.parentNode.removeChild(b);
      }
    }
  }

  function applyMediaBatchVerdicts(items, results, options) {
    const opts = options && typeof options === "object" ? options : {};
    const doc =
      opts.doc !== undefined
        ? opts.doc
        : typeof document !== "undefined"
          ? document
          : null;
    const hostname = normalizeHostname(opts.hostname || "");
    const forumSuspicion = Boolean(opts.forumSuspicion);
    const score = typeof opts.score === "number" ? opts.score : 0;
    const blockedUrlSet = opts.blockedUrlSet || new Set();
    const threshold =
      forumSuspicion || score >= 1
        ? NSFW_THRESHOLD_SUSPICIOUS
        : NSFW_THRESHOLD_DEFAULT;

    const probById = new Map();
    if (Array.isArray(results)) {
      for (let i = 0; i < results.length; i++) {
        const r = results[i];
        if (!r || typeof r !== "object") continue;
        if (r.id !== undefined && r.id !== null) {
          probById.set(r.id, r.prob);
        }
      }
    }

    let newlyBlocked = 0;
    let unblurred = 0;

    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      if (!item || !item.el) continue;
      const el = item.el;
      const prob = probById.get(item.id);

      if (el.classList) {
        el.classList.remove(PENDING_BLUR_CLASS);
      }

      if (
        typeof prob === "number" &&
        Number.isFinite(prob) &&
        prob >= threshold
      ) {
        const tag =
          typeof el.tagName === "string" ? el.tagName.toUpperCase() : "";
        if (tag === "VIDEO" || tag === "IFRAME") {
          applyNsfwVideoBlur(el, {
            doc,
            reason: "adult_visual",
            hostname,
            blockedVideoEls: opts.blockedVideoEls,
          });
        } else {
          ensureStyleInjected(doc);
          if (el.classList && !el.classList.contains(NSFW_BLUR_CLASS)) {
            el.classList.add(NSFW_BLUR_CLASS);
          }
          attachNsfwBadge(el, doc);
        }
        const key = String(item.url || item.id);
        if (!blockedUrlSet.has(key)) {
          blockedUrlSet.add(key);
          newlyBlocked += 1;
        }
      } else {
        unblurred += 1;
      }
    }

    let escalated = false;
    if (
      hostname &&
      !isCommunityOrSafeHost(hostname) &&
      blockedUrlSet.size >= ESCALATE_NSFW_COUNT
    ) {
      escalated = true;
      if (typeof opts.onEscalate === "function") {
        opts.onEscalate({
          type: "BLOCK_ADULT_PAGE",
          domain: hostname,
          category: "adult_visual",
          score: blockedUrlSet.size,
        });
      }
    }

    return {
      threshold,
      newlyBlocked,
      unblurred,
      totalBlocked: blockedUrlSet.size,
      escalated,
    };
  }

  function isTopFrame() {
    if (typeof window === "undefined") return true;
    try {
      return window.top === window.self;
    } catch (_err) {
      return false;
    }
  }

  function clampRect(rect, vw, vh) {
    if (!rect || typeof rect.width !== "number" || typeof rect.height !== "number") {
      return null;
    }
    const left = Math.max(0, Math.round(rect.left || 0));
    const top = Math.max(0, Math.round(rect.top || 0));
    const right = Math.min(vw, Math.round((rect.left || 0) + rect.width));
    const bottom = Math.min(vh, Math.round((rect.top || 0) + rect.height));
    const width = right - left;
    const height = bottom - top;
    if (width <= 0 || height <= 0) return null;
    return { x: left, y: top, width, height };
  }

  function sendBlockAdultPage(hostname, count) {
    try {
      const curtain =
        typeof globalThis !== "undefined" ? globalThis.ChildSafePlayerCurtain : null;
      if (curtain && typeof curtain.silenceAllPageMedia === "function") {
        curtain.silenceAllPageMedia();
      }
    } catch (_err) {
      // Ignore silence errors.
    }
    if (
      typeof chrome === "undefined" ||
      !chrome.runtime ||
      typeof chrome.runtime.sendMessage !== "function"
    ) {
      return;
    }
    try {
      chrome.runtime.sendMessage(
        {
          type: "BLOCK_ADULT_PAGE",
          domain: hostname,
          category: "adult_visual",
          score: count,
        },
        () => {
          void (chrome.runtime && chrome.runtime.lastError);
        }
      );
    } catch (_err) {
      // Ignore messaging failures.
    }
  }

  function bootstrap() {
    if (!isTopFrame()) return;
    if (typeof window === "undefined" || !window.location) return;
    if (typeof document === "undefined") return;

    const hostname = normalizeHostname(window.location.hostname);
    const pathname = String(window.location.pathname || "/");
    const allowed = isAllowedMediaFeedUrl(hostname, pathname, {
      protocol: window.location.protocol,
      hash: window.location.hash,
      doc: document,
      win: window,
    });

    const state = {
      enabled: true,
      active: false,
      isUgcFeed: isUgcMediaFeedPage(document, window.location.href),
      forumSuspicion: false,
      score: 0,
      scannedImages: 0,
      blockedImages: 0,
      blockedVideos: 0,
      escalated: false,
    };

    const registerDiagListener = () => {
      if (
        typeof chrome === "undefined" ||
        !chrome.runtime ||
        !chrome.runtime.onMessage ||
        typeof chrome.runtime.onMessage.addListener !== "function"
      ) {
        return;
      }
      try {
        chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
          if (!sender || sender.id !== chrome.runtime.id || sender.tab) return;
          if (msg && msg.type === "GET_TAB_DIAGNOSTIC") {
            if (msg.target !== "media") return false;
            if (typeof sendResponse === "function") {
              sendResponse({
                media: {
                  active: state.active,
                  isUgcFeed: state.isUgcFeed,
                  forumSuspicion: state.forumSuspicion,
                  scannedImages: state.scannedImages,
                  blockedImages: state.blockedImages,
                  blockedVideos: state.blockedVideos,
                },
              });
            }
          }
        });
      } catch (_err) {
        // Ignore listener errors.
      }
    };

    registerDiagListener();
    if (!allowed) return;

    const blockedUrlSet = new Set();
    const blockedVideoEls = new Set();
    const watchedIframes = new Set();
    const iframeTriggerMap = new WeakMap();
    const videoWatchIntervals = new Map();
    const videoFallbackTimers = new Map();
    const videoListenerCleanups = new Set();
    let observedEls = new WeakSet();
    let scoredEls = new WeakSet();
    const activeItemEls = new Map();
    const queuedIds = new Set();
    const pendingTimers = new Map();
    const dwellTimers = new Map();
    const queue = [];
    let itemSeq = 0;
    let lastBatchSentAt = 0;
    let batchFlushTimer = null;
    let mutationDebounceTimer = null;
    let imgObserver = null;
    let videoObserver = null;
    let domObserver = null;
    let windowBlurListener = null;

    const registerRuntimeMessageListener = () => {
      if (
        typeof chrome === "undefined" ||
        !chrome.runtime ||
        !chrome.runtime.onMessage ||
        typeof chrome.runtime.onMessage.addListener !== "function"
      ) {
        return;
      }
      try {
        chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
          if (!sender || sender.id !== chrome.runtime.id || sender.tab) return;
          if (!msg || typeof msg.type !== "string") return;
          if (msg.type === "UNBLUR_MEDIA_FOR_FALLBACK") {
            const ids = Array.isArray(msg.itemIds) ? msg.itemIds : [];
            for (let i = 0; i < ids.length; i++) {
              const el = activeItemEls.get(ids[i]);
              if (el && el.classList) {
                el.classList.remove(PENDING_BLUR_CLASS);
              }
            }
            if (typeof sendResponse === "function") sendResponse({ ok: true });
          } else if (msg.type === "REBLUR_MEDIA_AFTER_FALLBACK") {
            const ids = Array.isArray(msg.itemIds) ? msg.itemIds : [];
            for (let i = 0; i < ids.length; i++) {
              const el = activeItemEls.get(ids[i]);
              if (
                el &&
                el.classList &&
                pendingTimers.has(ids[i]) &&
                !el.classList.contains(NSFW_BLUR_CLASS) &&
                !scoredEls.has(el)
              ) {
                el.classList.add(PENDING_BLUR_CLASS);
              }
            }
            if (typeof sendResponse === "function") sendResponse({ ok: true });
          }
        });
      } catch (_err) {
        // Ignore listener errors.
      }
    };
    registerRuntimeMessageListener();

    const clearTimerMap = (map) => {
      for (const t of map.values()) {
        clearTimeout(t);
      }
      map.clear();
    };

    const stopVideoWatchInterval = (videoEl) => {
      const iv = videoWatchIntervals.get(videoEl);
      if (iv !== undefined) {
        clearInterval(iv);
        videoWatchIntervals.delete(videoEl);
      }
    };

    const stopAll = () => {
      state.active = false;
      clearTimerMap(pendingTimers);
      clearTimerMap(dwellTimers);
      clearTimerMap(videoFallbackTimers);
      for (const iv of videoWatchIntervals.values()) {
        clearInterval(iv);
      }
      videoWatchIntervals.clear();
      for (const cleanup of videoListenerCleanups) {
        try {
          cleanup();
        } catch (_err) {
          // Ignore listener cleanup errors.
        }
      }
      videoListenerCleanups.clear();
      if (windowBlurListener && typeof window.removeEventListener === "function") {
        try {
          window.removeEventListener("blur", windowBlurListener);
        } catch (_err) {
          // Ignore removeEventListener errors.
        }
      }
      windowBlurListener = null;
      watchedIframes.clear();
      if (batchFlushTimer !== null) {
        clearTimeout(batchFlushTimer);
        batchFlushTimer = null;
      }
      if (mutationDebounceTimer !== null) {
        clearTimeout(mutationDebounceTimer);
        mutationDebounceTimer = null;
      }
      queue.length = 0;
      queuedIds.clear();
      activeItemEls.clear();
      blockedUrlSet.clear();
      blockedVideoEls.clear();
      observedEls = new WeakSet();
      scoredEls = new WeakSet();
      state.blockedImages = 0;
      state.blockedVideos = 0;
      if (imgObserver) {
        imgObserver.disconnect();
        imgObserver = null;
      }
      if (videoObserver) {
        videoObserver.disconnect();
        videoObserver = null;
      }
      if (domObserver) {
        domObserver.disconnect();
        domObserver = null;
      }
    };

    const unblurPendingItem = (id, el) => {
      const timer = pendingTimers.get(id);
      if (timer !== undefined) {
        clearTimeout(timer);
        pendingTimers.delete(id);
      }
      if (el && el.classList) {
        el.classList.remove(PENDING_BLUR_CLASS);
      }
    };

    const readNowMs = () =>
      typeof performance !== "undefined" &&
      typeof performance.now === "function"
        ? performance.now()
        : Date.now();

    const applyPendingBlur = (id, el, failsafeMs) => {
      if (!el || !el.classList) return;
      if (el.classList.contains(NSFW_BLUR_CLASS)) return;
      if (
        typeof failsafeMs === "number" &&
        Number.isFinite(failsafeMs) &&
        failsafeMs <= 0
      ) {
        const prevTimer = pendingTimers.get(id);
        if (prevTimer !== undefined) {
          clearTimeout(prevTimer);
          pendingTimers.delete(id);
        }
        el.classList.remove(PENDING_BLUR_CLASS);
        return;
      }
      ensureStyleInjected(document);
      el.classList.add(PENDING_BLUR_CLASS);
      const prevTimer = pendingTimers.get(id);
      if (prevTimer !== undefined) clearTimeout(prevTimer);
      const waitMs =
        typeof failsafeMs === "number" &&
        Number.isFinite(failsafeMs) &&
        failsafeMs > 0
          ? failsafeMs
          : PENDING_FAILSAFE_MS;
      const t = setTimeout(() => {
        pendingTimers.delete(id);
        if (el.classList) el.classList.remove(PENDING_BLUR_CLASS);
      }, waitMs);
      pendingTimers.set(id, t);
    };

    const scheduleFlush = () => {
      if (!state.enabled || !state.active || queue.length === 0) return;
      if (batchFlushTimer !== null) return;
      const elapsed = Date.now() - lastBatchSentAt;
      const waitMs = Math.max(0, BATCH_MIN_INTERVAL_MS - elapsed);
      batchFlushTimer = setTimeout(() => {
        batchFlushTimer = null;
        flushBatch();
      }, waitMs);
    };

    const flushBatch = () => {
      if (!state.enabled || !state.active || queue.length === 0) return;
      if (
        !isAllowedMediaFeedUrl(hostname, window.location.pathname || "/", {
          protocol: window.location.protocol,
          hash: window.location.hash,
          doc: document,
          win: window,
        })
      ) {
        stopAll();
        removeAllMediaBlurs(document);
        return;
      }

      const batchHref = String(window.location.href || "");
      const batch = queue.splice(0, BATCH_MAX_SIZE);
      for (let i = 0; i < batch.length; i++) {
        queuedIds.delete(batch[i].id);
        activeItemEls.set(batch[i].id, batch[i].el);
      }
      lastBatchSentAt = Date.now();
      state.scannedImages += batch.length;

      const vw = typeof window.innerWidth === "number" ? window.innerWidth : 0;
      const vh = typeof window.innerHeight === "number" ? window.innerHeight : 0;
      const payloadItems = batch.map((item) => ({
        id: item.id,
        url: item.url,
        dataUrl: item.dataUrl || null,
        rect:
          vw > 0 && vh > 0 && typeof item.el.getBoundingClientRect === "function"
            ? clampRect(item.el.getBoundingClientRect(), vw, vh)
            : null,
      }));

      const cleanupBatchRefs = () => {
        for (let i = 0; i < batch.length; i++) {
          activeItemEls.delete(batch[i].id);
        }
      };

      if (
        typeof chrome === "undefined" ||
        !chrome.runtime ||
        typeof chrome.runtime.sendMessage !== "function"
      ) {
        for (let i = 0; i < batch.length; i++) {
          unblurPendingItem(batch[i].id, batch[i].el);
        }
        cleanupBatchRefs();
        return;
      }

      try {
        chrome.runtime.sendMessage(
          {
            type: "ESCALATE_MEDIA_BATCH",
            items: payloadItems,
            viewportWidth: vw,
            viewportHeight: vh,
            forumSuspicion: state.forumSuspicion,
            score: state.score,
            isUgcFeed: true,
          },
          (response) => {
            cleanupBatchRefs();
            if (chrome.runtime && chrome.runtime.lastError) {
              for (let i = 0; i < batch.length; i++) {
                unblurPendingItem(batch[i].id, batch[i].el);
              }
              return;
            }
            if (
              !state.enabled ||
              !state.active ||
              String(window.location.href || "") !== batchHref ||
              hasVisibleSensitiveInputs(document, window)
            ) {
              for (let i = 0; i < batch.length; i++) {
                unblurPendingItem(batch[i].id, batch[i].el);
              }
              return;
            }

            const data = response && response.data ? response.data : null;
            const results = data && Array.isArray(data.results) ? data.results : [];

            for (let i = 0; i < batch.length; i++) {
              const t = pendingTimers.get(batch[i].id);
              if (t !== undefined) {
                clearTimeout(t);
                pendingTimers.delete(batch[i].id);
              }
            }

            // MAJOR-5: apply cached/returned verdicts BEFORE unblurring skipped items
            if (results.length > 0) {
              const verdict = applyMediaBatchVerdicts(batch, results, {
                doc: document,
                hostname,
                forumSuspicion: state.forumSuspicion,
                score: state.score,
                blockedUrlSet,
                blockedVideoEls,
                onEscalate: (msg) => {
                  if (!state.escalated) {
                    state.escalated = true;
                    sendBlockAdultPage(msg.domain, msg.score);
                  }
                },
              });
              state.blockedImages = verdict.totalBlocked;
              state.blockedVideos = blockedVideoEls.size;

              const scoredIds = new Set();
              for (let i = 0; i < results.length; i++) {
                const r = results[i];
                if (
                  r &&
                  typeof r.prob === "number" &&
                  Number.isFinite(r.prob)
                ) {
                  scoredIds.add(r.id);
                }
              }
              for (let i = 0; i < batch.length; i++) {
                if (scoredIds.has(batch[i].id)) {
                  scoredEls.add(batch[i].el);
                  if (imgObserver && typeof imgObserver.unobserve === "function") {
                    try {
                      imgObserver.unobserve(batch[i].el);
                    } catch (_err) {
                      // Ignore unobserve errors.
                    }
                  }
                }
              }
            }

            if (!response || !response.ok || !data || data.skipped || data.action === "SKIPPED_COLD") {
              for (let i = 0; i < batch.length; i++) {
                const el = batch[i].el;
                if (el && el.classList && !el.classList.contains(NSFW_BLUR_CLASS)) {
                  unblurPendingItem(batch[i].id, el);
                }
              }
            }
          }
        );
      } catch (_err) {
        cleanupBatchRefs();
        for (let i = 0; i < batch.length; i++) {
          unblurPendingItem(batch[i].id, batch[i].el);
        }
      }

      if (queue.length > 0) {
        scheduleFlush();
      }
    };

    const enqueueMediaItem = (el, url, options) => {
      if (!state.enabled || !state.active || !el) return;
      const opts = options && typeof options === "object" ? options : {};
      const cleanUrl = typeof url === "string" && url ? url : null;
      const cleanDataUrl =
        typeof opts.dataUrl === "string" && opts.dataUrl ? opts.dataUrl : null;
      const id = `m_${++itemSeq}`;
      if (queuedIds.has(id)) return;
      applyPendingBlur(id, el, opts.failsafeMs);
      queuedIds.add(id);
      queue.push({ id, el, url: cleanUrl, dataUrl: cleanDataUrl });
      scheduleFlush();
    };

    const attachVideoGuard = (videoEl) => {
      if (!videoEl || observedEls.has(videoEl)) return;
      if (hasExcludedAncestor(videoEl)) return;
      const { width, height } = getElementDimensions(videoEl);
      if (width < MIN_VIDEO_WIDTH || height < MIN_VIDEO_HEIGHT) return;
      observedEls.add(videoEl);

      const tag =
        typeof videoEl.tagName === "string" ? videoEl.tagName.toUpperCase() : "";
      if (tag === "VIDEO") {
        const poster = String(
          (typeof videoEl.getAttribute === "function" &&
            videoEl.getAttribute("poster")) ||
            videoEl.poster ||
            ""
        ).trim();
        if (/^https?:\/\//i.test(poster)) {
          enqueueMediaItem(videoEl, poster, {
            failsafeMs: VIDEO_PENDING_FAILSAFE_MS,
          });
        } else {
          // Immediately blur posterless <video> while capturing its first frame.
          const pendingId = `v_${++itemSeq}`;
          const pendingStart = readNowMs();
          applyPendingBlur(pendingId, videoEl, VIDEO_PENDING_FAILSAFE_MS);

          const remainingFailsafeMs = () =>
            Math.max(
              0,
              VIDEO_PENDING_FAILSAFE_MS -
                Math.max(0, readNowMs() - pendingStart)
            );

          const readyState =
            typeof videoEl.readyState === "number" ? videoEl.readyState : 0;
          const videoWidth =
            typeof videoEl.videoWidth === "number" ? videoEl.videoWidth : 0;
          if (readyState >= 2 && videoWidth > 0) {
            unblurPendingItem(pendingId, videoEl);
            const dataUrl = tryCaptureVideoFrameDataUrl(videoEl);
            enqueueMediaItem(videoEl, null, {
              dataUrl,
              failsafeMs: remainingFailsafeMs(),
            });
          } else {
            let captured = false;
            const removeLoadedDataListener = () => {
              if (typeof videoEl.removeEventListener === "function") {
                try {
                  videoEl.removeEventListener("loadeddata", capturePosterless);
                } catch (_err) {
                  // Ignore removeEventListener errors.
                }
              }
            };
            const capturePosterless = () => {
              if (captured) return;
              captured = true;
              removeLoadedDataListener();
              videoListenerCleanups.delete(removeLoadedDataListener);
              const ft = videoFallbackTimers.get(videoEl);
              if (ft !== undefined) {
                clearTimeout(ft);
                videoFallbackTimers.delete(videoEl);
              }
              unblurPendingItem(pendingId, videoEl);
              if (!state.enabled || !state.active) return;
              if (hasVisibleSensitiveInputs(document, window)) return;
              const dataUrl = tryCaptureVideoFrameDataUrl(videoEl);
              enqueueMediaItem(videoEl, null, {
                dataUrl,
                failsafeMs: remainingFailsafeMs(),
              });
            };
            if (typeof videoEl.addEventListener === "function") {
              videoEl.addEventListener("loadeddata", capturePosterless, {
                once: true,
              });
              videoListenerCleanups.add(removeLoadedDataListener);
            }
            const ft = setTimeout(
              capturePosterless,
              VIDEO_LOADEDDATA_FALLBACK_MS
            );
            videoFallbackTimers.set(videoEl, ft);
          }
        }
      } else if (tag === "IFRAME") {
        watchedIframes.add(videoEl);
        enqueueMediaItem(videoEl, null, {
          dataUrl: null,
          failsafeMs: VIDEO_PENDING_FAILSAFE_MS,
        });
      }

      const triggerVideoWatch = (isIframe) => {
        if (!state.enabled || !state.active) return;
        if (hasVisibleSensitiveInputs(document, window)) return;
        if (videoEl.classList && videoEl.classList.contains(NSFW_BLUR_CLASS)) {
          stopVideoWatchInterval(videoEl);
          if (tag === "VIDEO") {
            try {
              if (typeof videoEl.pause === "function") videoEl.pause();
              videoEl.muted = true;
            } catch (_err) {
              // Ignore pause errors.
            }
          }
          return;
        }
        const watchHref = String(window.location.href || "");
        const vw = typeof window.innerWidth === "number" ? window.innerWidth : 0;
        const vh = typeof window.innerHeight === "number" ? window.innerHeight : 0;
        const rect =
          vw > 0 && vh > 0 && typeof videoEl.getBoundingClientRect === "function"
            ? clampRect(videoEl.getBoundingClientRect(), vw, vh)
            : null;
        if (!rect) return;
        if (
          typeof chrome === "undefined" ||
          !chrome.runtime ||
          typeof chrome.runtime.sendMessage !== "function"
        ) {
          return;
        }
        try {
          chrome.runtime.sendMessage(
            {
              type: "ESCALATE_VISUAL_SCAN",
              mode: "player_watch",
              score: state.score,
              hasPlayingVideo: !isIframe,
              iframeInteracted: Boolean(isIframe),
              episodeSuspicion: state.forumSuspicion,
              isUgcFeed: true,
              playerRect: rect,
              viewportWidth: vw,
              viewportHeight: vh,
            },
            (response) => {
              if (chrome.runtime && chrome.runtime.lastError) return;
              if (
                !state.enabled ||
                !state.active ||
                String(window.location.href || "") !== watchHref ||
                hasVisibleSensitiveInputs(document, window)
              ) {
                return;
              }
              const data = response && response.data ? response.data : null;
              if (data && data.action === "HARD_BLOCK") {
                stopVideoWatchInterval(videoEl);
                applyNsfwVideoBlur(videoEl, {
                  doc: document,
                  reason: "adult_visual",
                  hostname,
                  blockedVideoEls,
                });
                state.blockedVideos = blockedVideoEls.size;
                const key = String(
                  videoEl.currentSrc || videoEl.src || `vid_${blockedVideoEls.size}`
                );
                if (!blockedUrlSet.has(key)) {
                  blockedUrlSet.add(key);
                }
                state.blockedImages = blockedUrlSet.size;
                if (
                  hostname &&
                  !isCommunityOrSafeHost(hostname) &&
                  blockedUrlSet.size >= ESCALATE_NSFW_COUNT &&
                  !state.escalated
                ) {
                  state.escalated = true;
                  sendBlockAdultPage(hostname, blockedUrlSet.size);
                }
              }
            }
          );
        } catch (_err) {
          // Ignore messaging errors.
        }
      };

      const startVideoWatchInterval = () => {
        if (videoWatchIntervals.has(videoEl)) return;
        const iv = setInterval(() => {
          if (
            !state.enabled ||
            !state.active ||
            (document && document.hidden) ||
            videoEl.isConnected === false ||
            videoEl.paused ||
            videoEl.ended ||
            (videoEl.classList && videoEl.classList.contains(NSFW_BLUR_CLASS))
          ) {
            stopVideoWatchInterval(videoEl);
            return;
          }
          triggerVideoWatch(false);
        }, VIDEO_WATCH_INTERVAL_MS);
        videoWatchIntervals.set(videoEl, iv);
      };

      if (tag === "VIDEO" && typeof videoEl.addEventListener === "function") {
        const enforceIfBlurred = () => {
          if (videoEl.classList && videoEl.classList.contains(NSFW_BLUR_CLASS)) {
            silenceBlurredVideoEl(videoEl, document);
            stopVideoWatchInterval(videoEl);
            return true;
          }
          return false;
        };
        const onPlay = () => {
          // Autoplay/loop enforcement guard for already-blurred NSFW videos.
          if (enforceIfBlurred()) return;
          triggerVideoWatch(false);
          startVideoWatchInterval();
        };
        const onPlaying = () => {
          enforceIfBlurred();
        };
        const onVolumeChange = () => {
          enforceIfBlurred();
        };
        const onPause = () => stopVideoWatchInterval(videoEl);
        const onEnded = () => stopVideoWatchInterval(videoEl);
        videoEl.addEventListener("play", onPlay, { once: false });
        videoEl.addEventListener("playing", onPlaying, { once: false });
        videoEl.addEventListener("volumechange", onVolumeChange, { once: false });
        videoEl.addEventListener("pause", onPause, { once: false });
        videoEl.addEventListener("ended", onEnded, { once: false });
        videoListenerCleanups.add(() => {
          if (typeof videoEl.removeEventListener === "function") {
            try {
              videoEl.removeEventListener("play", onPlay);
              videoEl.removeEventListener("playing", onPlaying);
              videoEl.removeEventListener("volumechange", onVolumeChange);
              videoEl.removeEventListener("pause", onPause);
              videoEl.removeEventListener("ended", onEnded);
            } catch (_err) {
              // Ignore removeEventListener errors.
            }
          }
        });
        // Start periodic watch immediately if <video> is already autoplaying.
        if (
          !videoEl.paused &&
          !videoEl.ended &&
          !(videoEl.classList && videoEl.classList.contains(NSFW_BLUR_CLASS))
        ) {
          startVideoWatchInterval();
        }
      } else if (tag === "IFRAME") {
        iframeTriggerMap.set(videoEl, triggerVideoWatch);
      }
    };

    const startObserving = () => {
      if (!state.enabled || state.active) return;
      if (
        !isUgcMediaFeedPage(document, window.location.href) &&
        state.forumSuspicion !== true
      ) {
        return;
      }
      if (!isAllowedMediaFeedUrl(hostname, window.location.pathname || "/", { doc: document, win: window })) {
        return;
      }
      state.active = true;

      const observeImg = (el) => {
        if (!el || observedEls.has(el) || scoredEls.has(el)) return;
        if (!isEligibleMediaImage(el)) return;
        observedEls.add(el);
        if (imgObserver) {
          imgObserver.observe(el);
        } else {
          enqueueMediaItem(el, getImageUrl(el));
        }
      };

      const scanAllMedia = () => {
        if (!state.enabled || !state.active) return;
        const imgs = document.querySelectorAll("img");
        for (let i = 0; i < imgs.length; i++) observeImg(imgs[i]);
        const players = document.querySelectorAll("video, iframe");
        for (let i = 0; i < players.length; i++) {
          const p = players[i];
          if (videoObserver && !observedEls.has(p)) {
            videoObserver.observe(p);
          } else {
            attachVideoGuard(p);
          }
        }
      };

      if (typeof IntersectionObserver === "function") {
        imgObserver = new IntersectionObserver(
          (entries) => {
            for (let i = 0; i < entries.length; i++) {
              const entry = entries[i];
              const el = entry.target;
              if (entry.isIntersecting) {
                if (dwellTimers.has(el)) continue;
                const t = setTimeout(() => {
                  dwellTimers.delete(el);
                  const url = getImageUrl(el);
                  if (url && isEligibleMediaImage(el)) {
                    enqueueMediaItem(el, url);
                  }
                }, DWELL_MS);
                dwellTimers.set(el, t);
              } else {
                const t = dwellTimers.get(el);
                if (t !== undefined) {
                  clearTimeout(t);
                  dwellTimers.delete(el);
                }
              }
            }
          },
          { rootMargin: IO_ROOT_MARGIN }
        );

        videoObserver = new IntersectionObserver(
          (entries) => {
            for (let i = 0; i < entries.length; i++) {
              if (entries[i].isIntersecting) {
                attachVideoGuard(entries[i].target);
              }
            }
          },
          { rootMargin: IO_ROOT_MARGIN }
        );
      }

      scanAllMedia();

      // Single window.blur listener detects cross-origin <iframe> player clicks.
      if (
        !windowBlurListener &&
        typeof window.addEventListener === "function"
      ) {
        windowBlurListener = () => {
          if (!state.enabled || !state.active) return;
          const active = document.activeElement;
          if (active && watchedIframes.has(active)) {
            const trigger = iframeTriggerMap.get(active);
            if (typeof trigger === "function") {
              trigger(true);
            }
          }
        };
        window.addEventListener("blur", windowBlurListener);
      }

      if (typeof MutationObserver === "function" && document.body) {
        domObserver = new MutationObserver(() => {
          if (mutationDebounceTimer !== null) {
            clearTimeout(mutationDebounceTimer);
          }
          mutationDebounceTimer = setTimeout(() => {
            mutationDebounceTimer = null;
            scanAllMedia();
          }, MUTATION_DEBOUNCE_MS);
        });
        domObserver.observe(document.body, { childList: true, subtree: true });
      }
    };

    if (core && typeof core.onForumSuspicion === "function") {
      core.onForumSuspicion((detail) => {
        const sc =
          detail && typeof detail.sexualCount === "number"
            ? detail.sexualCount
            : 0;
        if (sc >= 1) {
          state.isUgcFeed = true;
          state.forumSuspicion = true;
          state.score = Math.max(state.score, sc >= 2 ? 2 : 1);
          if (state.enabled && !state.active) {
            startObserving();
          }
        }
      });
    }

    const applySettings = (enabled) => {
      state.enabled = Boolean(enabled);
      if (!state.enabled) {
        stopAll();
        removeAllMediaBlurs(document);
        const curtain =
          typeof globalThis !== "undefined"
            ? globalThis.ChildSafePlayerCurtain
            : null;
        if (curtain && typeof curtain.hidePlayerCurtain === "function") {
          curtain.hidePlayerCurtain();
        }
      } else if (state.isUgcFeed) {
        startObserving();
      }
    };

    if (
      typeof chrome !== "undefined" &&
      chrome.storage &&
      chrome.storage.local &&
      typeof chrome.storage.local.get === "function"
    ) {
      chrome.storage.local.get(
        { protectionEnabled: true, visualLayer4Enabled: true },
        (stored) => {
          const active =
            stored &&
            stored.protectionEnabled !== false &&
            stored.visualLayer4Enabled !== false;
          applySettings(active);
        }
      );

      if (
        chrome.storage.onChanged &&
        typeof chrome.storage.onChanged.addListener === "function"
      ) {
        chrome.storage.onChanged.addListener((changes, areaName) => {
          if (areaName !== "local") return;
          if (!changes.protectionEnabled && !changes.visualLayer4Enabled) return;
          chrome.storage.local.get(
            { protectionEnabled: true, visualLayer4Enabled: true },
            (stored) => {
              const active =
                stored &&
                stored.protectionEnabled !== false &&
                stored.visualLayer4Enabled !== false;
              applySettings(active);
            }
          );
        });
      }
    } else {
      applySettings(true);
    }
  }

  globalThis.__ChildSafeMediaFeedGuardTest = {
    isUgcMediaFeedPage,
    isEligibleMediaImage,
    applyMediaBatchVerdicts,
    tryCaptureVideoFrameDataUrl,
    applyNsfwVideoBlur,
    isAllowedMediaFeedUrl,
    isCommunityOrSafeHost,
    removeAllMediaBlurs,
    NSFW_THRESHOLD_DEFAULT,
    NSFW_THRESHOLD_SUSPICIOUS,
    UNBLUR_THRESHOLD,
    ESCALATE_NSFW_COUNT,
    PENDING_BLUR_CLASS,
    NSFW_BLUR_CLASS,
    BADGE_ATTR,
    BADGE_TEXT,
    VIDEO_BADGE_TEXT,
    VIDEO_PENDING_FAILSAFE_MS,
    VIDEO_WATCH_INTERVAL_MS,
  };

  if (typeof window !== "undefined" && typeof document !== "undefined") {
    bootstrap();
  }
})();
