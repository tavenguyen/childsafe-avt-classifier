(() => {
  "use strict";

  const SAFE_HOST_ALLOWLIST = new Set([
    "google.com",
    "google.com.vn",
    "bing.com",
    "duckduckgo.com",
    "search.brave.com",
    "coccoc.com",
    "github.com",
    "gitlab.com",
    "stackoverflow.com",
    "npmjs.com",
    "pypi.org",
    "localhost",
    "127.0.0.1",
    "wikipedia.org",
    "wikimedia.org",
    "who.int",
    "cdc.gov",
    "nih.gov",
    "vinmec.com",
    "hellobacsi.com",
    "tamanhhospital.vn",
    "vnexpress.net",
    "tuoitre.vn",
    "thanhnien.vn",
    "dantri.com.vn",
    "vietnamnet.vn",
    "znews.vn",
    "tienphong.vn",
    "laodong.vn",
    "vtv.vn",
    "vov.vn",
    "bbc.com",
    "reuters.com",
    "cnn.com",
    "youtube.com",
    "facebook.com",
    "messenger.com",
    "zalo.me",
    "shopee.vn",
    "lazada.vn",
    "tiki.vn",
    "netflix.com",
    "spotify.com",
    "reddit.com",
    "x.com",
    "discord.com",
    "notion.so",
    "figma.com",
    "canva.com",
    "microsoft.com",
    "apple.com",
    "amazon.com",
    "accounts.google.com",
    "mail.google.com",
    "docs.google.com",
    "drive.google.com",
    "login.microsoftonline.com",
    "outlook.live.com",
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

  const SAFE_TLD_SUFFIXES = [".edu", ".edu.vn", ".gov", ".gov.vn"];

  const SENSITIVE_PATH_SEGMENTS = new Set([
    "login",
    "signin",
    "sign-in",
    "signup",
    "sign-up",
    "log-in",
    "register",
    "account",
    "auth",
    "oauth",
    "sso",
    "otp",
    "2fa",
    "mfa",
    "checkout",
    "payment",
    "billing",
    "banking",
    "wallet",
    "mail",
    "inbox",
    "messages",
    "admin",
    "wp-login.php",
    "wp-admin",
  ]);

  const T2_STRONG_HOST_PATTERNS = [
    "pornhub",
    "xnxx",
    "xvideos",
    "xhamster",
    "vlxx",
    "xxvn",
    "xnhau",
    "rphang",
    "phimsex",
    "websex",
    "javhd",
    "hentaivn",
    "redtube",
    "youporn",
    "spankbang",
    "chaturbate",
    "stripchat",
    "rule34",
    "nhentai",
    "hanime",
    "hentaihaven",
    "e-hentai",
    "exhentai",
    "gelbooru",
    "danbooru",
    // Comic / Manga / Image 18+ (Phase A2)
    "truyen18",
    "truyensex",
    "truyenhentai",
    "sextruyen",
    "manhwa18",
    "manga18",
    "comic18",
    "sayhentai",
    "hentaicube",
    "dochentai",
    "lxmanga",
    "toonily",
    "anhsex",
    "hinhsex",
  ];

  const T2_MEDIUM_HOST_PATTERNS = [
    "porn",
    "hentai",
    "cliphot",
    "gaigoi",
    "sexviet",
    "adultcam",
    "livecam",
  ];

  // Morphological host matcher with label/delimiter boundaries to reduce false positives
  // (e.g. matches truyen18, comic-18, manhwa18, truyennguoilon, anh18, truyendam, web-sex;
  // avoids web18, phim1800, clip180, anime690, anh180, truyendammy, truyenfull, mangaupdates).
  const T2_MORPHOLOGICAL_HOST_RE =
    /(?:^|[-_.])(?:(?:truyen|manga|manhwa|comic|anime|phim|clip|anh|hinh)[-_]?(?:18|69|xxx|sex|hentai|dam|nguoilon)|web[-_]?(?:xxx|sex|hentai|dam|nguoilon))(?:$|[-_.]|plus|vn|hd|vip|cc|fx|x(?=$|[-_.]))/i;

  const T6_SAFE_CONTEXT_PHRASES = [
    "giao duc gioi tinh",
    "suc khoe sinh san",
    "benh vien",
    "bac si",
    "canh bao",
    "cong an",
    "khoi to",
    "review phim",
    "lich chieu",
    "unisex",
    "thoi trang",
    "documentation",
    "research paper",
    "dataset",
  ];

  function normalizeHostname(rawHost) {
    return String(rawHost || "")
      .trim()
      .toLowerCase()
      .replace(/\.+$/, "");
  }

  function normalizeViText(str) {
    return String(str || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[đĐ]/g, "d")
      .toLowerCase();
  }

  function safeDecodeURIComponent(value) {
    try {
      return decodeURIComponent(value);
    } catch (_err) {
      return value;
    }
  }

  function isSafeHost(rawHostname) {
    const hostname = normalizeHostname(rawHostname);
    if (!hostname) return false;
    if (SAFE_HOST_ALLOWLIST.has(hostname)) return true;

    for (let i = 0; i < SAFE_TLD_SUFFIXES.length; i++) {
      if (hostname.endsWith(SAFE_TLD_SUFFIXES[i])) return true;
    }

    for (const allowed of SAFE_HOST_ALLOWLIST) {
      if (hostname.endsWith("." + allowed)) return true;
    }
    return false;
  }

  function isPrivateOrLocalHost(rawHostname) {
    const hostname = normalizeHostname(rawHostname);
    if (!hostname) return true;

    if (
      hostname === "localhost" ||
      hostname.endsWith(".localhost") ||
      hostname === "127.0.0.1"
    ) {
      return true;
    }

    if (
      hostname.endsWith(".local") ||
      hostname.endsWith(".internal") ||
      hostname.endsWith(".lan") ||
      hostname.endsWith(".home.arpa")
    ) {
      return true;
    }

    // IPv6 literals (including IPv4-mapped like [::ffff:127.0.0.1], [fe80::1], [fc00::1])
    if (hostname.includes("[") || hostname.includes(":")) {
      return true;
    }

    // Single-label intranet hostnames (e.g., "intranet", "router", "nas")
    if (!hostname.includes(".")) {
      return true;
    }

    // Compact / hex / octal IPv4 literals (e.g., 127.1, 0x7f000001, 0x7f.0.0.1)
    const parts = hostname.split(".");
    if (
      parts.length >= 2 &&
      parts.length <= 4 &&
      parts.every((p) => /^(?:0x[0-9a-f]+|\d+)$/i.test(p))
    ) {
      if (parts.length < 4 || parts.some((p) => /^0x/i.test(p))) {
        return true;
      }
      const a = Number(parts[0]);
      const b = Number(parts[1]);
      if (a === 0) return true; // 0.0.0.0/8
      if (a === 127) return true; // 127.0.0.0/8
      if (a === 10) return true; // 10.0.0.0/8
      if (a === 100 && b >= 64 && b <= 127) return true; // 100.64.0.0/10 (CGNAT/Tailscale)
      if (a === 172 && b >= 16 && b <= 31) return true; // 172.16.0.0/12
      if (a === 192 && b === 168) return true; // 192.168.0.0/16
      if (a === 169 && b === 254) return true; // 169.254.0.0/16 link-local
    }

    return false;
  }

  function hasSensitivePathSegment(pathname, hash) {
    const checkPart = (raw) => {
      if (typeof raw !== "string" || !raw) return false;
      const decoded = safeDecodeURIComponent(raw);
      const noQuery = decoded.split("?")[0];
      const segments = noQuery.split("/");
      for (let i = 0; i < segments.length; i++) {
        const seg = segments[i].trim().toLowerCase();
        if (seg && SENSITIVE_PATH_SEGMENTS.has(seg)) {
          return true;
        }
      }
      return false;
    };

    if (typeof pathname === "string" && pathname) {
      const hashIdx = pathname.indexOf("#");
      if (hashIdx !== -1) {
        if (checkPart(pathname.slice(0, hashIdx))) return true;
        if (checkPart(pathname.slice(hashIdx + 1))) return true;
      } else if (checkPart(pathname)) {
        return true;
      }
    }

    if (typeof hash === "string" && hash) {
      const trimmedHash = hash.startsWith("#") ? hash.slice(1) : hash;
      if (checkPart(trimmedHash)) return true;
    }

    return false;
  }

  const SENSITIVE_INPUT_SELECTOR =
    'input[type="password" i], input[autocomplete^="cc-" i], input[autocomplete="one-time-code" i], input[autocomplete="current-password" i], input[autocomplete="new-password" i]';

  function isElementVisibleForPrivacy(el, win) {
    if (!el || typeof el !== "object") return false;
    if (el.hidden === true) return false;
    if (
      typeof el.getAttribute === "function" &&
      el.getAttribute("aria-hidden") === "true"
    ) {
      return false;
    }
    if (typeof el.closest === "function") {
      try {
        if (el.closest('[hidden], [aria-hidden="true"]')) {
          return false;
        }
      } catch (_err) {
        // Ignore invalid selector in minimal mocks.
      }
    }

    let hasLayoutInfo = false;
    const view =
      win !== undefined
        ? win
        : typeof window !== "undefined"
          ? window
          : null;

    if (el.style && typeof el.style === "object") {
      if (
        el.style.display === "none" ||
        el.style.visibility === "hidden" ||
        el.style.opacity === "0"
      ) {
        return false;
      }
    }

    if (view && typeof view.getComputedStyle === "function") {
      try {
        const style = view.getComputedStyle(el);
        if (style && typeof style === "object") {
          if (
            style.display !== undefined ||
            style.visibility !== undefined ||
            style.opacity !== undefined
          ) {
            hasLayoutInfo = true;
          }
          if (
            style.display === "none" ||
            style.visibility === "hidden" ||
            style.opacity === "0"
          ) {
            return false;
          }
        }
      } catch (_err) {
        // Ignore getComputedStyle errors on detached/mock nodes.
      }
    }

    if (typeof el.getBoundingClientRect === "function") {
      hasLayoutInfo = true;
      try {
        const rect = el.getBoundingClientRect();
        if (rect && (rect.width <= 0 || rect.height <= 0)) {
          return false;
        }
      } catch (_err) {
        // Ignore layout API errors.
      }
    }

    if (
      typeof el.offsetWidth === "number" &&
      typeof el.offsetHeight === "number"
    ) {
      hasLayoutInfo = true;
      if (el.offsetWidth <= 0 || el.offsetHeight <= 0) {
        return false;
      }
    }

    // Fail-closed for minimal test mocks lacking layout/style APIs.
    if (!hasLayoutInfo) {
      return true;
    }

    return true;
  }

  function findVisibleSensitiveInputs(doc, win) {
    if (!doc) {
      return { hasVisible: false, visibleCount: 0, hiddenCount: 0 };
    }
    let nodes = [];
    if (typeof doc.querySelectorAll === "function") {
      try {
        nodes = doc.querySelectorAll(SENSITIVE_INPUT_SELECTOR) || [];
      } catch (_err) {
        nodes = [];
      }
    }
    if ((!nodes || nodes.length === 0) && typeof doc.querySelector === "function") {
      try {
        const found = doc.querySelector(SENSITIVE_INPUT_SELECTOR);
        if (found) nodes = [found];
      } catch (_err) {
        nodes = [];
      }
    }

    let visibleCount = 0;
    let hiddenCount = 0;
    for (let i = 0; i < nodes.length; i++) {
      const el = nodes[i];
      if (!el) continue;
      if (isElementVisibleForPrivacy(el, win)) {
        visibleCount++;
      } else {
        hiddenCount++;
      }
    }
    return {
      hasVisible: visibleCount > 0,
      visibleCount,
      hiddenCount,
    };
  }

  function diagnosePrivacyGate(rawHostname, rawPathname, options) {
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
    if (protocol !== "http:" && protocol !== "https:") {
      return {
        passed: false,
        reason: "non_http_protocol",
        hiddenSensitiveInputsIgnored: 0,
        visibleSensitiveInputs: 0,
      };
    }

    const hostname = normalizeHostname(rawHostname);
    // Layer 1: empty, local, RFC1918, CGNAT, 0/8, link-local, IPv6 literals, single-label, internal TLDs
    if (isPrivateOrLocalHost(hostname)) {
      return {
        passed: false,
        reason: "private_or_local_host",
        hiddenSensitiveInputsIgnored: 0,
        visibleSensitiveInputs: 0,
      };
    }

    // Layer 2: allowlist + .edu/.gov TLDs
    if (isSafeHost(hostname)) {
      return {
        passed: false,
        reason: "safe_host_allowlist",
        hiddenSensitiveInputsIgnored: 0,
        visibleSensitiveInputs: 0,
      };
    }

    // Layer 3: sensitive URL path & hash segments (segment-boundary match)
    const rawHash =
      typeof opts.hash === "string"
        ? opts.hash
        : typeof window !== "undefined" &&
            window.location &&
            typeof window.location.hash === "string"
          ? window.location.hash
          : "";
    if (hasSensitivePathSegment(rawPathname, rawHash)) {
      return {
        passed: false,
        reason: "sensitive_path_segment",
        hiddenSensitiveInputsIgnored: 0,
        visibleSensitiveInputs: 0,
      };
    }

    // Layer 4: live DOM visibility & visible-only PII inputs (GUARD-W1)
    const doc =
      opts.doc !== undefined
        ? opts.doc
        : typeof document !== "undefined"
          ? document
          : null;
    if (doc) {
      if (typeof doc.visibilityState === "string" && doc.visibilityState !== "visible") {
        return {
          passed: false,
          reason: "document_hidden",
          hiddenSensitiveInputsIgnored: 0,
          visibleSensitiveInputs: 0,
        };
      }
      const scan = findVisibleSensitiveInputs(doc, opts.win);
      if (scan.hasVisible) {
        return {
          passed: false,
          reason: "visible_sensitive_input",
          hiddenSensitiveInputsIgnored: scan.hiddenCount,
          visibleSensitiveInputs: scan.visibleCount,
        };
      }
      return {
        passed: true,
        reason: "ok",
        hiddenSensitiveInputsIgnored: scan.hiddenCount,
        visibleSensitiveInputs: 0,
      };
    }

    return {
      passed: true,
      reason: "ok",
      hiddenSensitiveInputsIgnored: 0,
      visibleSensitiveInputs: 0,
    };
  }

  function isSensitivePageForCapture(rawHostname, rawPathname, options) {
    return !diagnosePrivacyGate(rawHostname, rawPathname, options).passed;
  }

  function isAsciiAlnum(code) {
    return (code >= 48 && code <= 57) || (code >= 97 && code <= 122);
  }

  function hasWordOrPhrase(text, phrase) {
    if (!text || !phrase) return false;
    let startIndex = 0;
    const limit = text.length - phrase.length;
    while (startIndex <= limit) {
      const idx = text.indexOf(phrase, startIndex);
      if (idx === -1) return false;
      const beforeOk = idx === 0 || !isAsciiAlnum(text.charCodeAt(idx - 1));
      const endIdx = idx + phrase.length;
      const afterOk = endIdx === text.length || !isAsciiAlnum(text.charCodeAt(endIdx));
      if (beforeOk && afterOk) return true;
      startIndex = idx + 1;
    }
    return false;
  }

  function getHostWithoutTld(hostname) {
    const norm = normalizeHostname(hostname);
    const lastDot = norm.lastIndexOf(".");
    if (lastDot <= 0) return norm;
    return norm.slice(0, lastDot);
  }

  function matchesAdultHostPattern(rawHostname) {
    const hostCore = getHostWithoutTld(rawHostname);
    if (!hostCore) {
      return { matched: false, score: 0, tier: "none", pattern: null };
    }

    for (let i = 0; i < T2_STRONG_HOST_PATTERNS.length; i++) {
      const pat = T2_STRONG_HOST_PATTERNS[i];
      if (hostCore.includes(pat)) {
        return { matched: true, score: 4, tier: "strong", pattern: pat };
      }
    }

    const morphMatch = T2_MORPHOLOGICAL_HOST_RE.exec(hostCore);
    if (morphMatch) {
      return {
        matched: true,
        score: 4,
        tier: "strong",
        pattern: morphMatch[0],
      };
    }

    for (let i = 0; i < T2_MEDIUM_HOST_PATTERNS.length; i++) {
      const pat = T2_MEDIUM_HOST_PATTERNS[i];
      if (hostCore.includes(pat)) {
        return { matched: true, score: 3, tier: "medium", pattern: pat };
      }
    }

    return { matched: false, score: 0, tier: "none", pattern: null };
  }

  const forumSuspicionListeners = new Set();

  function emitForumSuspicion(detail) {
    const payload =
      detail && typeof detail === "object" ? { ...detail } : {};
    for (const listener of Array.from(forumSuspicionListeners)) {
      try {
        listener(payload);
      } catch (_err) {
        // Ignore subscriber errors.
      }
    }
  }

  function onForumSuspicion(handler) {
    if (typeof handler !== "function") return () => {};
    forumSuspicionListeners.add(handler);
    return () => {
      forumSuspicionListeners.delete(handler);
    };
  }

  globalThis.ChildSafeGuardCore = {
    SAFE_HOST_ALLOWLIST,
    SAFE_TLD_SUFFIXES,
    SENSITIVE_PATH_SEGMENTS,
    SENSITIVE_INPUT_SELECTOR,
    T2_STRONG_HOST_PATTERNS,
    T2_MEDIUM_HOST_PATTERNS,
    T2_MORPHOLOGICAL_HOST_RE,
    T6_SAFE_CONTEXT_PHRASES,
    normalizeHostname,
    normalizeViText,
    isSafeHost,
    isPrivateOrLocalHost,
    hasSensitivePathSegment,
    isElementVisibleForPrivacy,
    findVisibleSensitiveInputs,
    diagnosePrivacyGate,
    isSensitivePageForCapture,
    hasWordOrPhrase,
    getHostWithoutTld,
    matchesAdultHostPattern,
    emitForumSuspicion,
    onForumSuspicion,
  };
})();
