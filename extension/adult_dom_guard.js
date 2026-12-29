(() => {
  "use strict";

  const BLOCK_THRESHOLD = 4;
  const MAX_META_TEXT_LEN = 500;
  const MAX_NAV_ELEMENTS = 80;
  const MAX_NAV_TEXT_LEN = 40;
  const RESCAN_DELAY_MS = 1200;
  const OBSERVER_TTL_MS = 10000;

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

  const MIN_PLAYER_WIDTH_PX = 320;
  const MIN_PLAYER_HEIGHT_PX = 200;
  const MIN_LARGE_IMG_WIDTH_PX = 150;
  const MIN_LARGE_IMG_HEIGHT_PX = 100;
  const MIN_ICON_NATURAL_WIDTH_PX = 48;
  const LARGE_IMG_ESCALATE_COUNT = 6;
  const VISUAL_SAFE_HOST_CACHE_KEY = "visualSafeHostCache";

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

  const T3_STRONG_PHRASES = [
    "phim sex",
    "xem phim sex",
    "sex khong che",
    "jav khong che",
    "jav hd",
    "dien dan nguoi lon",
    "phim nguoi lon",
    "gai goi",
    "web sex",
    "clip sex",
    "free porn",
    "porn videos",
    "porno movies",
    "xxx videos",
    "xxx pics",
    "live sex cams",
    "hentai videos",
    "vlxx",
    "xxvn",
    "rule 34",
    "rule34",
    "ai porn",
    "ai hentai",
    "nsfw ai",
    "hentai ai",
    "porn ai",
  ];

  const T4_NAV_LABELS = [
    "khong che",
    "jav",
    "hentai",
    "loan luan",
    "vung trom",
    "au my 18+",
    "phim sex",
    "gai goi",
    "viet sub 18+",
    "hd porn",
    "cams",
    "clip nong",
    "sex viet",
  ];

  const T4_AGE_GATE_LABELS = [
    "toi da du 18 tuoi",
    "i am 18 or older",
    "over 18",
    "enter 18+",
    "du 18 tuoi",
  ];

  const T5_WEAK_WORDS = [
    "porn",
    "xxx",
    "nsfw",
    "hentai",
    "erotic",
    "milf",
    "pussy",
    "18+",
    "khong che",
    "nguoi lon",
    "clip nong",
    "sex",
  ];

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

  function isTopFrame() {
    try {
      return window === window.top;
    } catch (_err) {
      return false;
    }
  }

  function normalizeHostname(rawHost) {
    return String(rawHost || "")
      .trim()
      .toLowerCase()
      .replace(/\.+$/, "");
  }

  function isSafeHost(hostname) {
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

  function safeDecodeURIComponent(value) {
    try {
      return decodeURIComponent(value);
    } catch (_err) {
      return value;
    }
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

  /**
   * 4-layer Never-Capture Privacy Gate (P2-W4).
   * Returns true if the page MUST NOT be captured by Layer 4 visual scan.
   *
   * @param {string} rawHostname
   * @param {string} rawPathname
   * @param {{ protocol?: string, hash?: string, doc?: Document }} [options]
   * @returns {boolean}
   */
  function isSensitivePageForCapture(rawHostname, rawPathname, options) {
    const opts = options && typeof options === "object" ? options : {};
    const protocolRaw =
      typeof opts.protocol === "string"
        ? opts.protocol
        : typeof window !== "undefined" && window.location && typeof window.location.protocol === "string"
          ? window.location.protocol
          : "https:";
    const protocol = protocolRaw.toLowerCase();
    if (protocol !== "http:" && protocol !== "https:") return true;

    const hostname = normalizeHostname(rawHostname);
    // Layer 1: empty, local, RFC1918, CGNAT, 0/8, link-local, IPv6 literals, single-label, internal TLDs
    if (isPrivateOrLocalHost(hostname)) return true;

    // Layer 2: allowlist + .edu/.gov TLDs
    if (isSafeHost(hostname)) return true;

    // Layer 3: sensitive URL path & hash segments (segment-boundary match)
    const rawHash =
      typeof opts.hash === "string"
        ? opts.hash
        : typeof window !== "undefined" && window.location && typeof window.location.hash === "string"
          ? window.location.hash
          : "";
    if (hasSensitivePathSegment(rawPathname, rawHash)) return true;

    // Layer 4: live DOM visibility & PII inputs
    const doc =
      opts.doc !== undefined
        ? opts.doc
        : typeof document !== "undefined"
          ? document
          : null;
    if (doc) {
      if (typeof doc.visibilityState === "string" && doc.visibilityState !== "visible") {
        return true;
      }
      if (typeof doc.querySelector === "function") {
        const sensitiveInput = doc.querySelector(
          'input[type="password" i], input[autocomplete^="cc-" i], input[autocomplete="one-time-code" i], input[autocomplete="current-password" i], input[autocomplete="new-password" i]'
        );
        if (sensitiveInput) return true;
      }
    }

    return false;
  }

  function isRectIntersectingViewport(rect, vw, vh) {
    if (!rect || typeof rect.width !== "number" || typeof rect.height !== "number") {
      return false;
    }
    if (rect.width <= 0 || rect.height <= 0) return false;
    const right = typeof rect.right === "number" ? rect.right : rect.left + rect.width;
    const bottom = typeof rect.bottom === "number" ? rect.bottom : rect.top + rect.height;
    return right > 0 && bottom > 0 && rect.left < vw && rect.top < vh;
  }

  function clampRectToViewport(rect, vw, vh) {
    const right = typeof rect.right === "number" ? rect.right : rect.left + rect.width;
    const bottom = typeof rect.bottom === "number" ? rect.bottom : rect.top + rect.height;
    const x = Math.max(0, Math.round(rect.left));
    const y = Math.max(0, Math.round(rect.top));
    const clampedRight = Math.min(vw, Math.round(right));
    const clampedBottom = Math.min(vh, Math.round(bottom));
    return {
      x,
      y,
      width: Math.max(0, clampedRight - x),
      height: Math.max(0, clampedBottom - y),
    };
  }

  /**
   * Detects grey-zone visual signals on a non-sensitive page.
   *
   * @param {number} score
   * @param {{ doc?: Document, win?: Window }} [options]
   * @returns {{ shouldEscalate: boolean, playerRect: { x: number, y: number, width: number, height: number } | null, largeImgCount: number }}
   */
  function detectGreyZoneSignals(score, options) {
    const opts = options && typeof options === "object" ? options : {};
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

    const vw = win && typeof win.innerWidth === "number" ? win.innerWidth : 0;
    const vh = win && typeof win.innerHeight === "number" ? win.innerHeight : 0;

    let playerRect = null;
    let bestArea = 0;
    let largeImgCount = 0;

    if (doc && typeof doc.querySelectorAll === "function" && vw > 0 && vh > 0) {
      const players = doc.querySelectorAll("video, iframe");
      for (let i = 0; i < players.length; i++) {
        const el = players[i];
        if (!el || typeof el.getBoundingClientRect !== "function") continue;
        const rect = el.getBoundingClientRect();
        if (
          rect.width >= MIN_PLAYER_WIDTH_PX &&
          rect.height >= MIN_PLAYER_HEIGHT_PX &&
          isRectIntersectingViewport(rect, vw, vh)
        ) {
          const clamped = clampRectToViewport(rect, vw, vh);
          const clampedArea = clamped.width * clamped.height;
          if (
            clamped.width >= MIN_PLAYER_WIDTH_PX &&
            clamped.height >= MIN_PLAYER_HEIGHT_PX &&
            clampedArea > bestArea
          ) {
            bestArea = clampedArea;
            playerRect = clamped;
          }
        }
      }

      const imgs = doc.querySelectorAll("img");
      for (let i = 0; i < imgs.length; i++) {
        if (largeImgCount >= LARGE_IMG_ESCALATE_COUNT) {
          break;
        }
        const el = imgs[i];
        if (!el || typeof el.getBoundingClientRect !== "function") continue;
        // PERF-4: skip tiny loaded icon images before triggering layout reflow
        // (use 48px so CSS-stretched thumbnails / LQIP placeholders are still measured).
        if (
          el.complete === true &&
          typeof el.naturalWidth === "number" &&
          el.naturalWidth > 0 &&
          el.naturalWidth < MIN_ICON_NATURAL_WIDTH_PX
        ) {
          continue;
        }
        const rect = el.getBoundingClientRect();
        if (
          rect.width >= MIN_LARGE_IMG_WIDTH_PX &&
          rect.height >= MIN_LARGE_IMG_HEIGHT_PX &&
          isRectIntersectingViewport(rect, vw, vh)
        ) {
          largeImgCount++;
          if (largeImgCount >= LARGE_IMG_ESCALATE_COUNT) {
            break;
          }
        }
      }
    }

    const shouldEscalate =
      score >= 1 || playerRect !== null || largeImgCount >= LARGE_IMG_ESCALATE_COUNT;

    return { shouldEscalate, playerRect, largeImgCount };
  }

  function normalizeViText(str) {
    return String(str || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[đĐ]/g, "d")
      .toLowerCase();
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

  function truncateNormalized(str) {
    if (!str) return "";
    return normalizeViText(String(str).slice(0, MAX_META_TEXT_LEN));
  }

  function getHostWithoutTld(hostname) {
    const lastDot = hostname.lastIndexOf(".");
    if (lastDot <= 0) return hostname;
    return hostname.slice(0, lastDot);
  }

  function collectMetadataFields() {
    const parts = [];
    const metaTexts = [];

    if (typeof document.title === "string" && document.title) {
      const t = truncateNormalized(document.title);
      parts.push(t);
      metaTexts.push(t);
    }

    const metas = document.getElementsByTagName ? document.getElementsByTagName("meta") : [];
    let ratingContent = "";

    for (let i = 0; i < metas.length; i++) {
      const meta = metas[i];
      if (!meta || typeof meta.getAttribute !== "function") continue;

      const nameAttr = String(meta.getAttribute("name") || "").toLowerCase().trim();
      const propAttr = String(meta.getAttribute("property") || "").toLowerCase().trim();
      const contentAttr = meta.getAttribute("content") || "";

      if (nameAttr === "rating" && contentAttr) {
        ratingContent = contentAttr;
      }

      if (
        propAttr === "og:title" ||
        propAttr === "og:description" ||
        nameAttr === "description" ||
        nameAttr === "keywords"
      ) {
        if (contentAttr) {
          const norm = truncateNormalized(contentAttr);
          parts.push(norm);
          metaTexts.push(norm);
        }
      }
    }

    if (typeof document.querySelector === "function") {
      const h1 = document.querySelector("h1");
      if (h1 && h1.textContent) {
        parts.push(truncateNormalized(h1.textContent));
      }
    }

    return {
      ratingContent: normalizeViText(ratingContent),
      combinedText: parts.join(" \n "),
      metaAndTitleText: metaTexts.join(" \n "),
    };
  }

  function scoreT1Rating(ratingContent) {
    if (!ratingContent) return 0;
    if (ratingContent.includes("rta-5042-1996-1400-1577-rta")) {
      return 5;
    }
    const isGameRating =
      hasWordOrPhrase(ratingContent, "esrb") || hasWordOrPhrase(ratingContent, "pegi");
    if (
      !isGameRating &&
      (hasWordOrPhrase(ratingContent, "adult") ||
        hasWordOrPhrase(ratingContent, "mature") ||
        hasWordOrPhrase(ratingContent, "18+"))
    ) {
      return 5;
    }
    return 0;
  }

  function scoreT2Hostname(hostname) {
    const hostCore = getHostWithoutTld(hostname);
    if (!hostCore) return 0;

    for (let i = 0; i < T2_STRONG_HOST_PATTERNS.length; i++) {
      if (hostCore.includes(T2_STRONG_HOST_PATTERNS[i])) return 4;
    }
    for (let i = 0; i < T2_MEDIUM_HOST_PATTERNS.length; i++) {
      if (hostCore.includes(T2_MEDIUM_HOST_PATTERNS[i])) return 3;
    }
    return 0;
  }

  function scoreT3StrongPhrases(combinedText) {
    let score = 0;
    for (let i = 0; i < T3_STRONG_PHRASES.length; i++) {
      if (hasWordOrPhrase(combinedText, T3_STRONG_PHRASES[i])) {
        score += 3;
        if (score >= 6) return 6;
      }
    }
    return score;
  }

  function scoreT4NavAndAgeGate() {
    if (typeof document.querySelectorAll !== "function") return 0;

    const containers = document.querySelectorAll(
      'header, nav, [role="navigation"], [role="dialog"]'
    );
    const matchedNavLabels = new Set();
    let ageGateMatched = false;
    let scanned = 0;

    for (let c = 0; c < containers.length && scanned < MAX_NAV_ELEMENTS; c++) {
      const container = containers[c];
      if (!container || typeof container.querySelectorAll !== "function") continue;
      const items = container.querySelectorAll("a, button");

      for (let i = 0; i < items.length && scanned < MAX_NAV_ELEMENTS; i++) {
        scanned++;
        const rawText = String(items[i].textContent || "").trim();
        if (!rawText || rawText.length > MAX_NAV_TEXT_LEN) continue;

        const normText = normalizeViText(rawText).replace(/\s+/g, " ");

        if (matchedNavLabels.size < 3) {
          for (let j = 0; j < T4_NAV_LABELS.length; j++) {
            const label = T4_NAV_LABELS[j];
            if (!matchedNavLabels.has(label) && hasWordOrPhrase(normText, label)) {
              matchedNavLabels.add(label);
            }
          }
        }

        if (!ageGateMatched) {
          for (let k = 0; k < T4_AGE_GATE_LABELS.length; k++) {
            if (hasWordOrPhrase(normText, T4_AGE_GATE_LABELS[k])) {
              ageGateMatched = true;
              break;
            }
          }
        }

        if (matchedNavLabels.size >= 3 && ageGateMatched) {
          return 4;
        }
      }
    }

    let score = 0;
    if (matchedNavLabels.size >= 3) score += 2;
    if (ageGateMatched) score += 2;
    return score;
  }

  function scoreT5WeakWords(combinedText) {
    let score = 0;
    for (let i = 0; i < T5_WEAK_WORDS.length; i++) {
      if (hasWordOrPhrase(combinedText, T5_WEAK_WORDS[i])) {
        score += 1;
        if (score >= 2) return 2;
      }
    }
    return score;
  }

  function scoreT6SafeContext(metaAndTitleText) {
    for (let i = 0; i < T6_SAFE_CONTEXT_PHRASES.length; i++) {
      if (hasWordOrPhrase(metaAndTitleText, T6_SAFE_CONTEXT_PHRASES[i])) {
        return -3;
      }
    }
    return 0;
  }

  function computeScore(hostname) {
    const { ratingContent, combinedText, metaAndTitleText } = collectMetadataFields();

    const t1 = scoreT1Rating(ratingContent);
    if (t1 >= 5) return t1;

    const t2 = scoreT2Hostname(hostname);
    const t3 = scoreT3StrongPhrases(combinedText);
    const t4 = scoreT4NavAndAgeGate();
    const t5 = scoreT5WeakWords(combinedText);
    const t6 = scoreT6SafeContext(metaAndTitleText);

    return t1 + t2 + t3 + t4 + t5 + t6;
  }

  function readGuardSettings(hostname, callback) {
    if (typeof hostname === "function") {
      callback = hostname;
      hostname = "";
    }
    const defaults = {
      protectionEnabled: true,
      visualLayer4Enabled: true,
      isVisualSafeCached: false,
    };
    const storageDefaults = {
      protectionEnabled: true,
      visualLayer4Enabled: true,
      [VISUAL_SAFE_HOST_CACHE_KEY]: {},
    };
    try {
      if (
        typeof chrome === "undefined" ||
        !chrome.storage ||
        !chrome.storage.local ||
        typeof chrome.storage.local.get !== "function"
      ) {
        callback(defaults);
        return;
      }
      chrome.storage.local.get(storageDefaults, (result) => {
        try {
          if (chrome.runtime && chrome.runtime.lastError) {
            callback(defaults);
            return;
          }
          const safeMap = result && result[VISUAL_SAFE_HOST_CACHE_KEY];
          const expiresAt =
            hostname && safeMap && typeof safeMap === "object"
              ? safeMap[hostname]
              : undefined;
          const isVisualSafeCached =
            typeof expiresAt === "number" && expiresAt > Date.now();
          callback({
            protectionEnabled: result ? result.protectionEnabled !== false : true,
            visualLayer4Enabled: result ? result.visualLayer4Enabled !== false : true,
            isVisualSafeCached,
          });
        } catch (_err) {
          callback(defaults);
        }
      });
    } catch (_err) {
      callback(defaults);
    }
  }

  function sendEscalateVisualScan(payload, onResponse) {
    try {
      if (
        typeof chrome !== "undefined" &&
        chrome.runtime &&
        typeof chrome.runtime.sendMessage === "function"
      ) {
        chrome.runtime.sendMessage(
          {
            type: "ESCALATE_VISUAL_SCAN",
            mode: payload.mode,
            score: payload.score,
            playerRect: payload.playerRect,
            viewportWidth: payload.viewportWidth,
            viewportHeight: payload.viewportHeight,
          },
          (response) => {
            if (chrome.runtime && chrome.runtime.lastError) {
              if (typeof onResponse === "function") onResponse(null);
              return;
            }
            if (typeof onResponse === "function") onResponse(response || null);
          }
        );
      }
    } catch (_err) {
      // Ignore Extension context invalidated errors.
    }
  }

  function notifyBlock(hostname, score) {
    try {
      if (
        document.documentElement &&
        document.documentElement.style
      ) {
        document.documentElement.style.visibility = "hidden";
      }
    } catch (_err) {
      // Ignore DOM style errors.
    }

    try {
      if (
        typeof chrome !== "undefined" &&
        chrome.runtime &&
        typeof chrome.runtime.sendMessage === "function"
      ) {
        chrome.runtime.sendMessage({
          type: "BLOCK_ADULT_PAGE",
          domain: hostname,
          category: "adult_heuristic",
          score,
        });
      }
    } catch (_err) {
      // Ignore Extension context invalidated errors.
    }
  }

  function startGuard() {
    if (!isTopFrame()) return;

    const protocol = String(window.location.protocol || "").toLowerCase();
    if (protocol !== "http:" && protocol !== "https:") return;

    const hostname = normalizeHostname(window.location.hostname);
    if (!hostname || isSafeHost(hostname)) return;

    readGuardSettings(hostname, (settings) => {
      if (!settings.protectionEnabled) return;

      let blocked = false;
      let latestScore = 0;
      let staticScanSent = false;
      let videoBurstSent = false;
      let videoBurstInFlight = false;
      let playListenerAttached = false;
      const attachedVideos = [];
      let observer = null;
      let rescanTimer = null;
      let observerTimer = null;

      function detachPlayListeners() {
        for (let i = 0; i < attachedVideos.length; i++) {
          const entry = attachedVideos[i];
          try {
            entry.el.removeEventListener("play", entry.handler);
          } catch (_err) {
            // Ignore removeEventListener errors.
          }
        }
        attachedVideos.length = 0;
        playListenerAttached = false;
      }

      function cleanup() {
        detachPlayListeners();
        if (observer) {
          try {
            observer.disconnect();
          } catch (_err) {
            // Ignore disconnect errors.
          }
          observer = null;
        }
        if (rescanTimer !== null) {
          clearTimeout(rescanTimer);
          rescanTimer = null;
        }
        if (observerTimer !== null) {
          clearTimeout(observerTimer);
          observerTimer = null;
        }
      }

      function attachVideoPlayBurstListener() {
        if (playListenerAttached || videoBurstSent || !settings.visualLayer4Enabled) return;
        if (typeof document.querySelectorAll !== "function") return;
        const videos = document.querySelectorAll("video");
        if (!videos || videos.length === 0) return;

        playListenerAttached = true;
        const onPlay = () => {
          if (blocked || videoBurstSent || videoBurstInFlight) return;
          if (
            isSensitivePageForCapture(
              hostname,
              String(window.location.pathname || ""),
              { hash: String(window.location.hash || "") }
            )
          ) {
            return;
          }
          const signals = detectGreyZoneSignals(latestScore);
          if (!signals.playerRect) return;
          videoBurstInFlight = true;
          sendEscalateVisualScan(
            {
              mode: "video_burst",
              score: latestScore,
              playerRect: signals.playerRect,
              viewportWidth: window.innerWidth,
              viewportHeight: window.innerHeight,
            },
            (response) => {
              videoBurstInFlight = false;
              const reason =
                response && response.data && typeof response.data.reason === "string"
                  ? response.data.reason
                  : "";
              if (reason === "cooldown") {
                return;
              }
              videoBurstSent = true;
              detachPlayListeners();
            }
          );
        };

        for (let i = 0; i < videos.length; i++) {
          const videoEl = videos[i];
          if (!videoEl || typeof videoEl.addEventListener !== "function") continue;
          videoEl.addEventListener("play", onPlay);
          attachedVideos.push({ el: videoEl, handler: onPlay });
        }
      }

      function maybeEscalateVisualScan(currentScore) {
        if (blocked || !settings.visualLayer4Enabled) return;
        const pathname = String(window.location.pathname || "");
        const hash = String(window.location.hash || "");
        if (isSensitivePageForCapture(hostname, pathname, { hash })) return;

        // PERF-4: skip detectGreyZoneSignals() when static_tiles was already sent or host is cached safe.
        if (!staticScanSent && !settings.isVisualSafeCached) {
          const signals = detectGreyZoneSignals(currentScore);
          if (signals.shouldEscalate) {
            staticScanSent = true;
            // P2-W3: NEVER blur DOM before sending ESCALATE_VISUAL_SCAN.
            sendEscalateVisualScan({
              mode: "static_tiles",
              score: currentScore,
              playerRect: signals.playerRect,
              viewportWidth: window.innerWidth,
              viewportHeight: window.innerHeight,
            });
          }
        }

        attachVideoPlayBurstListener();
      }

      function evaluate() {
        if (blocked) return;
        const score = computeScore(hostname);
        latestScore = score;
        if (score >= BLOCK_THRESHOLD) {
          blocked = true;
          cleanup();
          notifyBlock(hostname, score);
          return;
        }
        maybeEscalateVisualScan(score);
      }

      // Immediate scan (0 ms)
      evaluate();
      if (blocked) return;

      // Single re-scan at 1,200 ms (SPA / Cloudflare challenge transition)
      rescanTimer = setTimeout(() => {
        rescanTimer = null;
        evaluate();
      }, RESCAN_DELAY_MS);

      // MutationObserver strictly on <title>, auto-disconnect after 10,000 ms
      if (typeof MutationObserver === "function" && typeof document.querySelector === "function") {
        const titleEl = document.querySelector("title");
        if (titleEl) {
          observer = new MutationObserver(() => {
            evaluate();
          });
          try {
            observer.observe(titleEl, {
              childList: true,
              characterData: true,
              subtree: true,
            });
          } catch (_err) {
            observer = null;
          }

          if (observer) {
            observerTimer = setTimeout(() => {
              observerTimer = null;
              if (observer) {
                try {
                  observer.disconnect();
                } catch (_err) {
                  // Ignore disconnect errors.
                }
                observer = null;
              }
            }, OBSERVER_TTL_MS);
          }
        }
      }
    });
  }

  globalThis.__ChildSafeAdultGuardTest = {
    SAFE_HOST_ALLOWLIST,
    SENSITIVE_PATH_SEGMENTS,
    isSafeHost,
    isPrivateOrLocalHost,
    hasSensitivePathSegment,
    isSensitivePageForCapture,
    detectGreyZoneSignals,
    normalizeHostname,
    computeScore,
  };

  if (typeof window !== "undefined" && typeof document !== "undefined") {
    startGuard();
  }
})();
