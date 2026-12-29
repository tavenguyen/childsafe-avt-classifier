(() => {
  "use strict";

  const core =
    typeof globalThis !== "undefined" && globalThis.ChildSafeGuardCore
      ? globalThis.ChildSafeGuardCore
      : null;

  const BLOCK_THRESHOLD = 4;
  const MAX_META_TEXT_LEN = 500;
  const MAX_BODY_SAMPLE_LEN = 400;
  const SHORT_META_THRESHOLD = 120;
  const MAX_NAV_ELEMENTS = 80;
  const MAX_NAV_TEXT_LEN = 40;
  const RESCAN_DELAY_MS = 1200;
  const OBSERVER_TTL_MS = 10000;
  const PREPAINT_BLUR_STYLE_ID = "childsafe-prepaint-blur";
  const PREPAINT_BLUR_MAX_MS = 1800;
  const MAX_PREPAINT_IMAGE_URLS = 5;
  const MIN_PREPAINT_IMG_NATURAL_WIDTH = 120;
  const MIN_PREPAINT_IMG_NATURAL_HEIGHT = 80;

  const SAFE_HOST_ALLOWLIST = core
    ? core.SAFE_HOST_ALLOWLIST
    : new Set(["google.com", "localhost", "127.0.0.1"]);

  const SAFE_TLD_SUFFIXES = core
    ? core.SAFE_TLD_SUFFIXES
    : [".edu", ".edu.vn", ".gov", ".gov.vn"];

  const SENSITIVE_PATH_SEGMENTS = core
    ? core.SENSITIVE_PATH_SEGMENTS
    : new Set(["login", "signin", "checkout", "payment", "banking", "admin"]);

  const MIN_PLAYER_WIDTH_PX = 320;
  const MIN_PLAYER_HEIGHT_PX = 200;
  const MIN_LARGE_IMG_WIDTH_PX = 150;
  const MIN_LARGE_IMG_HEIGHT_PX = 100;
  const MIN_ICON_NATURAL_WIDTH_PX = 48;
  const LARGE_IMG_ESCALATE_COUNT = 6;
  const VISUAL_SAFE_HOST_CACHE_KEY = "visualSafeHostCache";

  const PLAYER_WATCH_INTERVAL_MS = 8000;
  const PLAYER_WATCH_SUSPICION_INTERVAL_MS = 4000;
  const PLAYER_WATCH_BOOST_INTERVAL_MS = 2500;
  const PLAYER_WATCH_BACKOFF_INTERVAL_MS = 15000;
  const PLAYER_WATCH_BOOST_MAX_TICKS = 3;
  const PLAYER_WATCH_CLEAN_BACKOFF_TICKS = 5;
  const PLAYER_WATCH_BOOST_THRESHOLD = 0.45;
  const PLAYER_WATCH_CLEAN_THRESHOLD = 0.25;
  const PLAYER_WATCH_HYSTERESIS_THRESHOLD = 0.55;
  const PLAYER_WATCH_HYSTERESIS_SUSPICION_THRESHOLD = 0.50;
  const PLAYER_WATCH_HYSTERESIS_HITS = 2;
  const PLAYER_WATCH_HIGH_CONF_THRESHOLD = 0.88;

  const EPISODE_EXPLICIT_LABELS = [
    "rx - hentai",
    "phim cap 3",
    "phim 18+",
    "hentai",
    "jav",
  ];

  const EPISODE_BORDERLINE_LABELS = [
    "r+ - mild nudity",
    "canh nong",
    "ecchi",
    "smut",
    "18+",
  ];

  const EPISODE_LD_TYPES = new Set(["videoobject", "movie", "tvepisode"]);
  const EXCLUDED_LANDMARK_TAGS = new Set(["header", "nav", "footer", "aside"]);

  const T2_STRONG_HOST_PATTERNS = core
    ? core.T2_STRONG_HOST_PATTERNS
    : [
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

  const T2_MEDIUM_HOST_PATTERNS = core
    ? core.T2_MEDIUM_HOST_PATTERNS
    : [
        "porn",
        "hentai",
        "cliphot",
        "gaigoi",
        "sexviet",
        "adultcam",
        "livecam",
      ];

  const T2_MORPHOLOGICAL_HOST_RE = core
    ? core.T2_MORPHOLOGICAL_HOST_RE
    : /(?:^|[-_.])(?:(?:truyen|manga|manhwa|comic|anime|phim|clip|anh|hinh)[-_]?(?:18|69|xxx|sex|hentai|dam|nguoilon)|web[-_]?(?:xxx|sex|hentai|dam|nguoilon))(?:$|[-_.]|plus|vn|hd|vip|cc|fx|x(?=$|[-_.]))/i;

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
    // Comic / Manga / Image 18+ (Phase A2)
    "truyen sex",
    "doc truyen sex",
    "truyen 18+",
    "truyen 18",
    "truyen tranh 18+",
    "truyen tranh 18",
    "truyen nguoi lon",
    "truyen dam",
    "truyen hentai",
    "manhwa 18+",
    "manhwa 18",
    "manga 18+",
    "hentai khong che",
    "truyen khong che",
    "anh sex",
    "hinh sex",
    "anh khoa than",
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
    // Comic / Manga 18+ (Phase A2)
    "truyen 18+",
    "truyen 18",
    "truyen sex",
    "manhwa 18",
    "manga 18",
    "doujinshi",
    "netorare",
    "ntr",
    "smut",
    "dam my 18+",
    "adult manga",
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
    // Comic / Manga 18+ (Phase A2)
    "doujinshi",
    "netorare",
    "truyen nguoi lon",
    "manhwa 18",
    "manga 18",
  ];

  const T6_SAFE_CONTEXT_PHRASES = core
    ? core.T6_SAFE_CONTEXT_PHRASES
    : [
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
    if (core) return core.normalizeHostname(rawHost);
    return String(rawHost || "")
      .trim()
      .toLowerCase()
      .replace(/\.+$/, "");
  }

  function isSafeHost(hostname) {
    if (core) return core.isSafeHost(hostname);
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
    if (core) return core.isPrivateOrLocalHost(rawHostname);
    const hostname = normalizeHostname(rawHostname);
    if (!hostname) return true;
    return hostname === "localhost" || hostname === "127.0.0.1";
  }

  function hasSensitivePathSegment(pathname, hash) {
    if (core) return core.hasSensitivePathSegment(pathname, hash);
    if (typeof pathname !== "string" || !pathname) return false;
    const segments = pathname.split("?")[0].split("/");
    for (let i = 0; i < segments.length; i++) {
      const seg = segments[i].trim().toLowerCase();
      if (seg && SENSITIVE_PATH_SEGMENTS.has(seg)) return true;
    }
    return false;
  }

  function isSensitivePageForCapture(rawHostname, rawPathname, options) {
    if (core) return core.isSensitivePageForCapture(rawHostname, rawPathname, options);
    const hostname = normalizeHostname(rawHostname);
    if (isPrivateOrLocalHost(hostname) || isSafeHost(hostname)) return true;
    return hasSensitivePathSegment(rawPathname, options && options.hash);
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
    if (core) return core.normalizeViText(str);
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
    if (core) return core.hasWordOrPhrase(text, phrase);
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
    if (core) return core.getHostWithoutTld(hostname);
    const lastDot = hostname.lastIndexOf(".");
    if (lastDot <= 0) return hostname;
    return hostname.slice(0, lastDot);
  }

  let prepaintBlurTimer = null;

  function injectPrepaintBlur(doc) {
    const targetDoc = doc || (typeof document !== "undefined" ? document : null);
    if (!targetDoc || typeof targetDoc.createElement !== "function") return false;
    if (typeof targetDoc.getElementById === "function" && targetDoc.getElementById(PREPAINT_BLUR_STYLE_ID)) {
      return true;
    }
    const parent = targetDoc.head || targetDoc.documentElement;
    if (!parent || typeof parent.appendChild !== "function") return false;
    try {
      const style = targetDoc.createElement("style");
      style.id = PREPAINT_BLUR_STYLE_ID;
      style.textContent =
        "img, picture { filter: blur(32px) !important; transition: filter 150ms ease !important; }";
      parent.appendChild(style);
      return true;
    } catch (_err) {
      return false;
    }
  }

  function removePrepaintBlur(doc) {
    if (prepaintBlurTimer !== null) {
      clearTimeout(prepaintBlurTimer);
      prepaintBlurTimer = null;
    }
    const targetDoc = doc || (typeof document !== "undefined" ? document : null);
    if (!targetDoc || typeof targetDoc.getElementById !== "function") return false;
    try {
      const existing = targetDoc.getElementById(PREPAINT_BLUR_STYLE_ID);
      if (!existing) return false;
      if (typeof existing.remove === "function") {
        existing.remove();
      } else if (existing.parentNode && typeof existing.parentNode.removeChild === "function") {
        existing.parentNode.removeChild(existing);
      }
      return true;
    } catch (_err) {
      return false;
    }
  }

  function collectTopImageUrls(options) {
    const opts = options && typeof options === "object" ? options : {};
    const doc =
      opts.doc !== undefined
        ? opts.doc
        : typeof document !== "undefined"
          ? document
          : null;
    if (!doc || typeof doc.querySelectorAll !== "function") return [];

    const imgs = doc.querySelectorAll("img");
    const seen = new Set();
    const candidates = [];

    for (let i = 0; i < imgs.length; i++) {
      const el = imgs[i];
      if (!el) continue;
      if (el.complete !== true) continue;
      const nw = typeof el.naturalWidth === "number" ? el.naturalWidth : 0;
      const nh = typeof el.naturalHeight === "number" ? el.naturalHeight : 0;
      if (nw < MIN_PREPAINT_IMG_NATURAL_WIDTH || nh < MIN_PREPAINT_IMG_NATURAL_HEIGHT) {
        continue;
      }
      const rawUrl = String(el.currentSrc || el.src || "").trim();
      if (!rawUrl || seen.has(rawUrl)) continue;
      if (!/^https?:\/\//i.test(rawUrl)) continue;
      seen.add(rawUrl);
      candidates.push({ url: rawUrl, area: nw * nh });
    }

    candidates.sort((a, b) => b.area - a.area);
    const out = [];
    for (let i = 0; i < candidates.length && i < MAX_PREPAINT_IMAGE_URLS; i++) {
      out.push(candidates[i].url);
    }
    return out;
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

    const metaAndTitleText = metaTexts.join(" \n ");

    // Phase A2: sample first 400 chars from main/article when title + meta text is short.
    if (metaAndTitleText.length < SHORT_META_THRESHOLD && typeof document.querySelector === "function") {
      const mainEl = document.querySelector("main, article");
      if (mainEl && mainEl.textContent) {
        const sample = String(mainEl.textContent).replace(/\s+/g, " ").trim().slice(0, MAX_BODY_SAMPLE_LEN);
        if (sample) {
          parts.push(normalizeViText(sample));
        }
      }
    }

    return {
      ratingContent: normalizeViText(ratingContent),
      combinedText: parts.join(" \n "),
      metaAndTitleText,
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
    if (core && typeof core.matchesAdultHostPattern === "function") {
      return core.matchesAdultHostPattern(hostname).score;
    }
    const hostCore = getHostWithoutTld(hostname);
    if (!hostCore) return 0;

    for (let i = 0; i < T2_STRONG_HOST_PATTERNS.length; i++) {
      if (hostCore.includes(T2_STRONG_HOST_PATTERNS[i])) return 4;
    }
    if (T2_MORPHOLOGICAL_HOST_RE && T2_MORPHOLOGICAL_HOST_RE.test(hostCore)) {
      return 4;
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

  function diagnosePrivacyGate(rawHostname, rawPathname, options) {
    if (core && typeof core.diagnosePrivacyGate === "function") {
      return core.diagnosePrivacyGate(rawHostname, rawPathname, options);
    }
    const sensitive = isSensitivePageForCapture(rawHostname, rawPathname, options);
    return {
      passed: !sensitive,
      reason: sensitive ? "sensitive_page" : "ok",
      hiddenSensitiveInputsIgnored: 0,
      visibleSensitiveInputs: 0,
    };
  }

  function computeScoreBreakdown(hostname) {
    const { ratingContent, combinedText, metaAndTitleText } = collectMetadataFields();

    const t1 = scoreT1Rating(ratingContent);
    if (t1 >= 5) {
      return { t1, t2: 0, t3: 0, t4: 0, t5: 0, t6: 0, total: t1 };
    }

    const t2 = scoreT2Hostname(hostname);
    const t3 = scoreT3StrongPhrases(combinedText);
    const t4 = scoreT4NavAndAgeGate();
    const t5 = scoreT5WeakWords(combinedText);
    const t6 = scoreT6SafeContext(metaAndTitleText);

    return { t1, t2, t3, t4, t5, t6, total: t1 + t2 + t3 + t4 + t5 + t6 };
  }

  function computeScore(hostname) {
    return computeScoreBreakdown(hostname).total;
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

  function findProminentPlayerElement(options) {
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
    if (!doc || typeof doc.querySelectorAll !== "function" || vw <= 0 || vh <= 0) {
      return null;
    }

    let bestEl = null;
    let bestRect = null;
    let bestArea = 0;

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
          bestEl = el;
          bestRect = clamped;
        }
      }
    }

    return bestEl ? { el: bestEl, rect: bestRect } : null;
  }

  function isInsideExcludedLandmark(el) {
    if (!el) return false;
    if (typeof el.closest === "function") {
      try {
        if (el.closest('header, nav, footer, aside, [role="navigation"]')) {
          return true;
        }
      } catch (_err) {
        // Fall through to manual parent walk.
      }
    }
    let cur = el.parentElement || el.parentNode || null;
    let depth = 0;
    while (cur && depth < 32) {
      const tag = typeof cur.tagName === "string" ? cur.tagName.toLowerCase() : "";
      if (EXCLUDED_LANDMARK_TAGS.has(tag)) return true;
      if (typeof cur.getAttribute === "function") {
        const role = String(cur.getAttribute("role") || "").toLowerCase().trim();
        if (role === "navigation") return true;
      }
      cur = cur.parentElement || cur.parentNode || null;
      depth++;
    }
    return false;
  }

  function extractLdJsonEpisodeTexts(doc) {
    const out = [];
    if (!doc || typeof doc.querySelectorAll !== "function") return out;
    const scripts = doc.querySelectorAll('script[type="application/ld+json"]');
    if (!scripts) return out;

    const visit = (node) => {
      if (!node || typeof node !== "object") return;
      if (Array.isArray(node)) {
        for (let i = 0; i < node.length; i++) visit(node[i]);
        return;
      }
      if (Array.isArray(node["@graph"])) {
        visit(node["@graph"]);
      }
      const rawType = node["@type"];
      const types = Array.isArray(rawType) ? rawType : [rawType];
      const matchesType = types.some(
        (t) => typeof t === "string" && EPISODE_LD_TYPES.has(t.toLowerCase().trim())
      );
      if (!matchesType) return;

      const pushVal = (v) => {
        if (typeof v === "string" && v.trim()) {
          out.push(v.trim());
        } else if (Array.isArray(v)) {
          for (let i = 0; i < v.length; i++) pushVal(v[i]);
        }
      };
      pushVal(node.genre);
      pushVal(node.contentRating);
    };

    for (let i = 0; i < scripts.length; i++) {
      const s = scripts[i];
      const raw = s && typeof s.textContent === "string" ? s.textContent.trim() : "";
      if (!raw) continue;
      try {
        visit(JSON.parse(raw));
      } catch (_err) {
        // Ignore malformed JSON-LD blocks.
      }
    }
    return out;
  }

  function classifyEpisodeMetadata(options) {
    const opts = options && typeof options === "object" ? options : {};
    const doc =
      opts.doc !== undefined
        ? opts.doc
        : typeof document !== "undefined"
          ? document
          : null;

    const cleanResult = { tier: "clean", matched: [], sources: [] };
    if (!doc) return cleanResult;

    const samples = [];

    // 1. JSON-LD (VideoObject, Movie, TVEpisode -> genre, contentRating)
    const ldTexts = extractLdJsonEpisodeTexts(doc);
    for (let i = 0; i < ldTexts.length; i++) {
      samples.push({ source: "json_ld", text: normalizeViText(ldTexts[i]) });
    }

    // 2. og:title, og:description, <h1>
    const metas =
      typeof doc.getElementsByTagName === "function"
        ? doc.getElementsByTagName("meta")
        : [];
    for (let i = 0; i < metas.length; i++) {
      const meta = metas[i];
      if (!meta || typeof meta.getAttribute !== "function") continue;
      const prop = String(meta.getAttribute("property") || "").toLowerCase().trim();
      if (prop === "og:title" || prop === "og:description") {
        const content = meta.getAttribute("content") || "";
        if (content) {
          samples.push({ source: prop, text: truncateNormalized(content) });
        }
      }
    }

    if (typeof doc.querySelector === "function") {
      const h1 = doc.querySelector("h1");
      if (h1 && h1.textContent && !isInsideExcludedLandmark(h1)) {
        samples.push({ source: "h1", text: truncateNormalized(h1.textContent) });
      }
    }

    // 3. Genre/tag links inside main content (excluding header/nav/footer/aside)
    if (typeof doc.querySelectorAll === "function") {
      const mainContainers = doc.querySelectorAll('main, article, [role="main"]');
      for (let c = 0; c < mainContainers.length; c++) {
        const container = mainContainers[c];
        if (!container || typeof container.querySelectorAll !== "function") continue;
        if (isInsideExcludedLandmark(container)) continue;
        const links = container.querySelectorAll("a");
        for (let i = 0; i < links.length && i < 120; i++) {
          const link = links[i];
          if (!link || isInsideExcludedLandmark(link)) continue;
          const rawText = String(link.textContent || "").trim();
          if (!rawText || rawText.length > 60) continue;
          samples.push({ source: "main_tag", text: normalizeViText(rawText) });
        }
      }
    }

    const explicitMatched = [];
    const explicitSources = new Set();
    const borderlineMatched = [];
    const borderlineSources = new Set();

    for (let s = 0; s < samples.length; s++) {
      const { source, text } = samples[s];
      if (!text) continue;
      for (let i = 0; i < EPISODE_EXPLICIT_LABELS.length; i++) {
        const label = EPISODE_EXPLICIT_LABELS[i];
        if (hasWordOrPhrase(text, label)) {
          if (!explicitMatched.includes(label)) explicitMatched.push(label);
          explicitSources.add(source);
        }
      }
      for (let i = 0; i < EPISODE_BORDERLINE_LABELS.length; i++) {
        const label = EPISODE_BORDERLINE_LABELS[i];
        if (hasWordOrPhrase(text, label)) {
          if (!borderlineMatched.includes(label)) borderlineMatched.push(label);
          borderlineSources.add(source);
        }
      }
    }

    if (explicitMatched.length > 0) {
      return {
        tier: "episode_explicit",
        matched: explicitMatched,
        sources: Array.from(explicitSources),
      };
    }
    if (borderlineMatched.length > 0) {
      return {
        tier: "episode_borderline",
        matched: borderlineMatched,
        sources: Array.from(borderlineSources),
      };
    }
    return cleanResult;
  }

  function computeAdaptivePollInterval(state) {
    const s = state && typeof state === "object" ? state : {};
    const episodeSuspicion = Boolean(s.episodeSuspicion);
    const boostTicksRemaining =
      typeof s.boostTicksRemaining === "number" ? s.boostTicksRemaining : 0;
    const cleanConsecutiveTicks =
      typeof s.cleanConsecutiveTicks === "number" ? s.cleanConsecutiveTicks : 0;
    const maxTileNsfw =
      typeof s.maxTileNsfw === "number" && Number.isFinite(s.maxTileNsfw)
        ? s.maxTileNsfw
        : null;

    if (
      boostTicksRemaining > 0 ||
      (maxTileNsfw !== null && maxTileNsfw >= PLAYER_WATCH_BOOST_THRESHOLD)
    ) {
      return PLAYER_WATCH_BOOST_INTERVAL_MS;
    }
    if (cleanConsecutiveTicks >= PLAYER_WATCH_CLEAN_BACKOFF_TICKS) {
      return PLAYER_WATCH_BACKOFF_INTERVAL_MS;
    }
    return episodeSuspicion
      ? PLAYER_WATCH_SUSPICION_INTERVAL_MS
      : PLAYER_WATCH_INTERVAL_MS;
  }

  function sendEscalateVisualScan(payload, onResponse) {
    try {
      if (
        typeof chrome !== "undefined" &&
        chrome.runtime &&
        typeof chrome.runtime.sendMessage === "function"
      ) {
        const msg = {
          type: "ESCALATE_VISUAL_SCAN",
          mode: payload.mode,
          score: payload.score,
          playerRect: payload.playerRect,
          viewportWidth: payload.viewportWidth,
          viewportHeight: payload.viewportHeight,
        };
        if (Array.isArray(payload.imageUrls) && payload.imageUrls.length > 0) {
          msg.imageUrls = payload.imageUrls;
        }
        if (payload.isUgcFeed) {
          msg.isUgcFeed = true;
        }
        if (payload.mode === "player_watch") {
          msg.hasPlayingVideo = Boolean(payload.hasPlayingVideo);
          msg.iframeInteracted = Boolean(payload.iframeInteracted);
          msg.episodeSuspicion = Boolean(payload.episodeSuspicion);
        }
        chrome.runtime.sendMessage(
          msg,
          (response) => {
            if (chrome.runtime && chrome.runtime.lastError) {
              if (typeof onResponse === "function") onResponse(null);
              return;
            }
            if (typeof onResponse === "function") onResponse(response || null);
          }
        );
      } else if (typeof onResponse === "function") {
        onResponse(null);
      }
    } catch (_err) {
      if (typeof onResponse === "function") onResponse(null);
    }
  }

  const BLOCK_RESTORE_TIMEOUT_MS = 1500;

  function restoreBlockedVisibility() {
    try {
      if (document.documentElement && document.documentElement.style) {
        document.documentElement.style.visibility = "";
      }
    } catch (_err) {
      // Ignore DOM style errors.
    }
    removePrepaintBlur(document);
  }

  function stripHash(rawUrl) {
    try {
      const u = new URL(String(rawUrl || ""));
      return u.origin + u.pathname + u.search;
    } catch (_err) {
      return String(rawUrl || "").split("#")[0];
    }
  }

  function notifyBlock(hostname, score, category) {
    try {
      if (
        typeof globalThis !== "undefined" &&
        globalThis.ChildSafePlayerCurtain &&
        typeof globalThis.ChildSafePlayerCurtain.silenceAllPageMedia === "function"
      ) {
        globalThis.ChildSafePlayerCurtain.silenceAllPageMedia();
      }
    } catch (_err) {
      // Ignore media silencing errors.
    }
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

    let settled = false;
    const restoreTimer = setTimeout(() => {
      if (!settled) {
        settled = true;
        restoreBlockedVisibility();
      }
    }, BLOCK_RESTORE_TIMEOUT_MS);

    try {
      if (
        typeof chrome !== "undefined" &&
        chrome.runtime &&
        typeof chrome.runtime.sendMessage === "function"
      ) {
        chrome.runtime.sendMessage(
          {
            type: "BLOCK_ADULT_PAGE",
            domain: hostname,
            category: category || "adult_heuristic",
            score,
          },
          (response) => {
            if (settled) return;
            settled = true;
            clearTimeout(restoreTimer);
            const hasErr = Boolean(chrome.runtime && chrome.runtime.lastError);
            const explicitlyUnblocked = Boolean(
              response && response.data && response.data.blocked === false
            );
            if (hasErr || explicitlyUnblocked) {
              restoreBlockedVisibility();
            }
          }
        );
      } else {
        settled = true;
        clearTimeout(restoreTimer);
        restoreBlockedVisibility();
      }
    } catch (_err) {
      if (!settled) {
        settled = true;
        clearTimeout(restoreTimer);
        restoreBlockedVisibility();
      }
    }
  }

  function sendMuteCurrentTab(reason) {
    try {
      if (
        typeof chrome !== "undefined" &&
        chrome.runtime &&
        typeof chrome.runtime.sendMessage === "function"
      ) {
        chrome.runtime.sendMessage(
          { type: "MUTE_CURRENT_TAB", reason: reason || "episode_explicit" },
          () => {
            if (chrome.runtime && chrome.runtime.lastError) {
              // Ignore lastError.
            }
          }
        );
      }
    } catch (_err) {
      // Ignore sendMessage errors.
    }
  }

  function startGuard() {
    if (!isTopFrame()) return;

    const protocol = String(window.location.protocol || "").toLowerCase();
    if (protocol !== "http:" && protocol !== "https:") return;

    const hostname = normalizeHostname(window.location.hostname);
    if (!hostname || isSafeHost(hostname)) return;

    const initialPathname = String(window.location.pathname || "");
    const initialHash = String(window.location.hash || "");

    // Phase A0: Synchronous T2 hostname block at t = 0 ms (< 5 ms before first paint).
    const earlyT2Score = scoreT2Hostname(hostname);
    if (earlyT2Score >= BLOCK_THRESHOLD) {
      notifyBlock(hostname, earlyT2Score);
      return;
    }

    // Phase A0: Inject Zero-Reveal Pre-Paint Blur synchronously at t = 0 ms for non-sensitive hosts.
    const sensitiveAtStart = isSensitivePageForCapture(hostname, initialPathname, {
      hash: initialHash,
    });
    if (!sensitiveAtStart) {
      injectPrepaintBlur(document);
      prepaintBlurTimer = setTimeout(() => {
        prepaintBlurTimer = null;
        removePrepaintBlur(document);
      }, PREPAINT_BLUR_MAX_MS);
    }

    readGuardSettings(hostname, (settings) => {
      if (!settings.protectionEnabled) {
        removePrepaintBlur(document);
        return;
      }

      if (!settings.visualLayer4Enabled || settings.isVisualSafeCached) {
        removePrepaintBlur(document);
      }

      let blocked = false;
      let blockedCategory = "adult_heuristic";
      let latestScore = earlyT2Score;
      let staticScanSent = false;
      let videoBurstSent = false;
      let videoBurstInFlight = false;
      let playListenerAttached = false;
      const attachedVideos = [];
      let observer = null;
      let rescanTimer = null;
      let observerTimer = null;
      let domReadyHandler = null;
      let messageListener = null;
      let storageListener = null;
      let blurListener = null;
      let visibilityListener = null;
      let unsubForumSuspicion = null;

      // Phase B: Continuous Non-YouTube Player Watch & Episode Guard state
      let episodeGuardChecked = false;
      let episodeSuspicion = false;
      let forumSuspicionBoost = 0;
      let isUgcFeedDetected = (() => {
        try {
          const pathLower = String(window.location.pathname || "").toLowerCase();
          const urlMarkers = [
            "/threads/",
            "/thread/",
            "/forum",
            "/topic/",
            "/topics/",
            "/r/",
            "/comments/",
            "/diendan",
          ];
          if (urlMarkers.some((m) => pathLower.includes(m))) return true;
          if (typeof document.querySelectorAll === "function") {
            const blocks = document.querySelectorAll(
              '.message-body, article, [data-testid="comment"], [class*="post"]'
            );
            if (blocks && blocks.length >= 3) return true;
          }
        } catch (_err) {
          // Ignore detection errors.
        }
        return false;
      })();
      let curtainActiveForUrl = null;
      let playerWatchTimer = null;
      let playerWatchInFlight = false;
      let iframeInteracted = false;
      let boostTicksRemaining = 0;
      let cleanConsecutiveTicks = 0;
      let hysteresisHitCount = 0;
      let lastKnownHref = stripHash(window.location.href);

      const initialPrivacy = diagnosePrivacyGate(hostname, initialPathname, {
        hash: initialHash,
      });

      const lastDiagState = {
        privacyGate: initialPrivacy,
        domScore: { t1: 0, t2: earlyT2Score, t3: 0, t4: 0, t5: 0, t6: 0, total: earlyT2Score },
        isVisualSafeCached: Boolean(settings.isVisualSafeCached),
        lastVisualScan: null,
        episodeTier: "clean",
        curtainActive: false,
      };

      const refreshPrivacyDiag = () => {
        lastDiagState.privacyGate = diagnosePrivacyGate(
          hostname,
          String(window.location.pathname || ""),
          { hash: String(window.location.hash || "") }
        );
      };

      function getCurtainApi() {
        return typeof globalThis !== "undefined" && globalThis.ChildSafePlayerCurtain
          ? globalThis.ChildSafePlayerCurtain
          : null;
      }

      function stopPlayerWatchTimer() {
        if (playerWatchTimer !== null) {
          clearTimeout(playerWatchTimer);
          playerWatchTimer = null;
        }
      }

      function resetPlayerCurtainState() {
        curtainActiveForUrl = null;
        lastDiagState.curtainActive = false;
        hysteresisHitCount = 0;
        boostTicksRemaining = 0;
        cleanConsecutiveTicks = 0;
        const api = getCurtainApi();
        if (api && typeof api.hidePlayerCurtain === "function") {
          api.hidePlayerCurtain();
        }
      }

      function activatePlayerCurtain(targetEl, reason) {
        const currentHref = stripHash(window.location.href);
        let resolvedTarget =
          targetEl || (findProminentPlayerElement({ doc: document, win: window }) || {}).el;
        if (!resolvedTarget && typeof document !== "undefined" && typeof document.querySelectorAll === "function") {
          const fallbackPlayers = document.querySelectorAll("video, iframe");
          let bestArea = -1;
          for (let i = 0; i < fallbackPlayers.length; i++) {
            const el = fallbackPlayers[i];
            if (!el) continue;
            let area = 0;
            if (typeof el.getBoundingClientRect === "function") {
              const r = el.getBoundingClientRect();
              if (r && typeof r.width === "number" && typeof r.height === "number") {
                area = Math.max(0, r.width * r.height);
              }
            }
            if (area > bestArea) {
              bestArea = area;
              resolvedTarget = el;
            }
          }
        }
        const api = getCurtainApi();
        if (api && typeof api.showPlayerCurtain === "function" && resolvedTarget) {
          const shown = api.showPlayerCurtain(resolvedTarget, {
            reason: reason || "adult_visual",
            hostname,
            pauseAll: true,
          });
          if (shown) {
            curtainActiveForUrl = currentHref;
            lastDiagState.curtainActive = true;
            stopPlayerWatchTimer();
            removePrepaintBlur(document);
            sendMuteCurrentTab(reason || "adult_visual");
            return true;
          }
        }
        return false;
      }

      function syncUrlChangeIfNeeded() {
        const currentHref = stripHash(window.location.href);
        if (currentHref === lastKnownHref) return false;
        lastKnownHref = currentHref;
        episodeGuardChecked = false;
        episodeSuspicion = false;
        iframeInteracted = false;
        staticScanSent = false;
        videoBurstSent = false;
        hysteresisHitCount = 0;
        boostTicksRemaining = 0;
        cleanConsecutiveTicks = 0;
        if (curtainActiveForUrl !== null && curtainActiveForUrl !== currentHref) {
          resetPlayerCurtainState();
        }
        return true;
      }

      function hasTopFramePlayingVideo() {
        if (typeof document.querySelectorAll !== "function") return false;
        const videos = document.querySelectorAll("video");
        for (let i = 0; i < videos.length; i++) {
          const v = videos[i];
          if (v && v.paused === false && v.ended === false) {
            return true;
          }
        }
        return false;
      }

      function scheduleNextPlayerWatch(delayMs) {
        stopPlayerWatchTimer();
        if (blocked || !settings.protectionEnabled || !settings.visualLayer4Enabled) return;
        if (curtainActiveForUrl === stripHash(window.location.href)) return;
        if (
          typeof document !== "undefined" &&
          document.visibilityState === "hidden"
        ) {
          return;
        }
        const safeDelay =
          typeof delayMs === "number" && Number.isFinite(delayMs) && delayMs >= 1000
            ? delayMs
            : computeAdaptivePollInterval({
                episodeSuspicion,
                boostTicksRemaining,
                cleanConsecutiveTicks,
              });
        playerWatchTimer = setTimeout(() => {
          playerWatchTimer = null;
          runPlayerWatchTick();
        }, safeDelay);
        if (playerWatchTimer && typeof playerWatchTimer.unref === "function") {
          playerWatchTimer.unref();
        }
      }

      function runPlayerWatchTick() {
        syncUrlChangeIfNeeded();
        if (blocked || !settings.protectionEnabled || !settings.visualLayer4Enabled) return;
        if (curtainActiveForUrl === stripHash(window.location.href)) return;
        if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
        if (playerWatchInFlight) {
          scheduleNextPlayerWatch();
          return;
        }

        const pathname = String(window.location.pathname || "");
        const hash = String(window.location.hash || "");
        if (isSensitivePageForCapture(hostname, pathname, { hash })) {
          return;
        }

        const player = findProminentPlayerElement({ doc: document, win: window });
        if (!player) {
          scheduleNextPlayerWatch(PLAYER_WATCH_BACKOFF_INTERVAL_MS);
          return;
        }

        const tickHref = stripHash(window.location.href);
        const hasPlayingVideo = hasTopFramePlayingVideo();
        playerWatchInFlight = true;
        sendEscalateVisualScan(
          {
            mode: "player_watch",
            score: latestScore + forumSuspicionBoost,
            hasPlayingVideo,
            iframeInteracted,
            episodeSuspicion: episodeSuspicion || forumSuspicionBoost >= 2,
            isUgcFeed: isUgcFeedDetected,
            playerRect: player.rect,
            viewportWidth: window.innerWidth,
            viewportHeight: window.innerHeight,
          },
          (response) => {
            playerWatchInFlight = false;
            if (blocked || !settings.protectionEnabled || !settings.visualLayer4Enabled) {
              return;
            }
            const latestHref = stripHash(window.location.href);
            if (latestHref !== tickHref) {
              syncUrlChangeIfNeeded();
              evaluateEpisodeGuardAndStartWatch();
              return;
            }
            if (curtainActiveForUrl === tickHref) {
              return;
            }

            const data = response && response.data ? response.data : null;
            const action = data && typeof data.action === "string" ? data.action : "";
            const reason = data && typeof data.reason === "string" ? data.reason : null;
            const maxTileNsfw =
              data && typeof data.max_tile_nsfw === "number" && Number.isFinite(data.max_tile_nsfw)
                ? data.max_tile_nsfw
                : null;
            lastDiagState.lastVisualScan = {
              mode: "player_watch",
              action: action || null,
              maxTileNsfw,
              reason,
            };

            if (action === "HARD_BLOCK") {
              if (!data || !data.redirected) {
                activatePlayerCurtain(player.el, "adult_visual");
              } else {
                curtainActiveForUrl = stripHash(window.location.href);
                stopPlayerWatchTimer();
              }
              return;
            }

            if (maxTileNsfw !== null) {
              if (maxTileNsfw >= PLAYER_WATCH_HIGH_CONF_THRESHOLD) {
                activatePlayerCurtain(player.el, "adult_visual");
                sendMuteCurrentTab("adult_visual");
                return;
              }

              const hitThreshold = episodeSuspicion
                ? PLAYER_WATCH_HYSTERESIS_SUSPICION_THRESHOLD
                : PLAYER_WATCH_HYSTERESIS_THRESHOLD;
              if (maxTileNsfw >= hitThreshold) {
                hysteresisHitCount += 1;
                if (hysteresisHitCount >= PLAYER_WATCH_HYSTERESIS_HITS) {
                  activatePlayerCurtain(player.el, "adult_visual");
                  sendMuteCurrentTab("adult_visual");
                  return;
                }
              } else {
                hysteresisHitCount = 0;
              }

              if (maxTileNsfw >= PLAYER_WATCH_BOOST_THRESHOLD) {
                boostTicksRemaining = PLAYER_WATCH_BOOST_MAX_TICKS;
                cleanConsecutiveTicks = 0;
              } else if (maxTileNsfw < PLAYER_WATCH_CLEAN_THRESHOLD) {
                if (boostTicksRemaining > 0) boostTicksRemaining -= 1;
                cleanConsecutiveTicks += 1;
              } else {
                if (boostTicksRemaining > 0) boostTicksRemaining -= 1;
                cleanConsecutiveTicks = 0;
              }
            }

            const nextInterval = computeAdaptivePollInterval({
              episodeSuspicion,
              boostTicksRemaining,
              cleanConsecutiveTicks,
              maxTileNsfw,
            });
            scheduleNextPlayerWatch(nextInterval);
          }
        );
      }

      function evaluateEpisodeGuardAndStartWatch() {
        syncUrlChangeIfNeeded();
        if (blocked || !settings.protectionEnabled) return;
        if (curtainActiveForUrl === stripHash(window.location.href)) return;

        const pathname = String(window.location.pathname || "");
        const hash = String(window.location.hash || "");
        if (isSensitivePageForCapture(hostname, pathname, { hash })) return;

        const player = findProminentPlayerElement({ doc: document, win: window });
        if (!player) return;

        // RB-1 / PB-W7: Structural Episode Genre/Rating Guard on any non-root page with a prominent player
        if (!episodeGuardChecked && pathname !== "/") {
          episodeGuardChecked = true;
          const classification = classifyEpisodeMetadata({ doc: document, pathname });
          lastDiagState.episodeTier = classification.tier;
          if (classification.tier === "episode_explicit") {
            activatePlayerCurtain(player.el, "episode_explicit");
            sendMuteCurrentTab("episode_explicit");
            return;
          }
          if (classification.tier === "episode_borderline") {
            episodeSuspicion = true;
          }
        }

        if (settings.visualLayer4Enabled && playerWatchTimer === null && !playerWatchInFlight) {
          scheduleNextPlayerWatch(
            computeAdaptivePollInterval({
              episodeSuspicion,
              boostTicksRemaining,
              cleanConsecutiveTicks,
            })
          );
        }
      }

      function detachMessageListener() {
        if (
          messageListener &&
          typeof chrome !== "undefined" &&
          chrome.runtime &&
          chrome.runtime.onMessage &&
          typeof chrome.runtime.onMessage.removeListener === "function"
        ) {
          try {
            chrome.runtime.onMessage.removeListener(messageListener);
          } catch (_err) {
            // Ignore removeListener errors.
          }
        }
        messageListener = null;
      }

      if (
        typeof chrome !== "undefined" &&
        chrome.runtime &&
        chrome.runtime.onMessage &&
        typeof chrome.runtime.onMessage.addListener === "function"
      ) {
        messageListener = (msg, sender, sendResponse) => {
          if (!sender || sender.id !== chrome.runtime.id || sender.tab) return;
          if (msg && msg.type === "UNBLUR_FOR_FALLBACK") {
            removePrepaintBlur(document);
            if (typeof sendResponse === "function") {
              sendResponse({ ok: true });
            }
          } else if (msg && msg.type === "APPLY_PLAYER_CURTAIN") {
            curtainActiveForUrl = stripHash(window.location.href);
            lastDiagState.curtainActive = true;
            stopPlayerWatchTimer();
            removePrepaintBlur(document);
            return false;
          } else if (msg && msg.type === "GET_TAB_DIAGNOSTIC") {
            if (msg.target !== "guard") return false;
            refreshPrivacyDiag();
            if (typeof sendResponse === "function") {
              sendResponse({ guard: lastDiagState });
            }
          }
        };
        try {
          chrome.runtime.onMessage.addListener(messageListener);
        } catch (_err) {
          messageListener = null;
        }
      }

      if (
        typeof chrome !== "undefined" &&
        chrome.storage &&
        chrome.storage.onChanged &&
        typeof chrome.storage.onChanged.addListener === "function"
      ) {
        storageListener = (changes, areaName) => {
          if (areaName !== "local" || !changes) return;
          if (changes.protectionEnabled) {
            settings.protectionEnabled = changes.protectionEnabled.newValue !== false;
          }
          if (changes.visualLayer4Enabled) {
            settings.visualLayer4Enabled = changes.visualLayer4Enabled.newValue !== false;
          }
          if (!settings.protectionEnabled || !settings.visualLayer4Enabled) {
            stopPlayerWatchTimer();
            resetPlayerCurtainState();
          }
        };
        try {
          chrome.storage.onChanged.addListener(storageListener);
        } catch (_err) {
          storageListener = null;
        }
      }

      if (core && typeof core.onForumSuspicion === "function") {
        unsubForumSuspicion = core.onForumSuspicion((detail) => {
          isUgcFeedDetected = true;
          const sexualCount =
            detail && typeof detail.sexualCount === "number"
              ? detail.sexualCount
              : 0;
          if (sexualCount >= 2) {
            forumSuspicionBoost = 2;
          }
        });
      }

      if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
        blurListener = () => {
          try {
            const active =
              typeof document !== "undefined" ? document.activeElement : null;
            if (
              active &&
              typeof active.tagName === "string" &&
              active.tagName.toLowerCase() === "iframe" &&
              typeof active.getBoundingClientRect === "function"
            ) {
              const r = active.getBoundingClientRect();
              if (r && r.width >= MIN_PLAYER_WIDTH_PX && r.height >= MIN_PLAYER_HEIGHT_PX) {
                iframeInteracted = true;
                if (
                  settings.protectionEnabled &&
                  settings.visualLayer4Enabled &&
                  curtainActiveForUrl !== stripHash(window.location.href) &&
                  playerWatchTimer === null &&
                  !playerWatchInFlight
                ) {
                  scheduleNextPlayerWatch(
                    computeAdaptivePollInterval({
                      episodeSuspicion,
                      boostTicksRemaining,
                      cleanConsecutiveTicks,
                    })
                  );
                }
              }
            }
          } catch (_err) {
            // Ignore activeElement access errors.
          }
        };
        try {
          window.addEventListener("blur", blurListener);
        } catch (_err) {
          blurListener = null;
        }
      }

      if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
        visibilityListener = () => {
          if (document.visibilityState === "hidden") {
            stopPlayerWatchTimer();
          } else if (
            !blocked &&
            settings.protectionEnabled &&
            settings.visualLayer4Enabled &&
            curtainActiveForUrl !== stripHash(window.location.href)
          ) {
            evaluateEpisodeGuardAndStartWatch();
          }
        };
        try {
          document.addEventListener("visibilitychange", visibilityListener);
        } catch (_err) {
          visibilityListener = null;
        }
      }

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
        stopPlayerWatchTimer();
        detachPlayListeners();
        detachMessageListener();
        if (
          storageListener &&
          typeof chrome !== "undefined" &&
          chrome.storage &&
          chrome.storage.onChanged &&
          typeof chrome.storage.onChanged.removeListener === "function"
        ) {
          try {
            chrome.storage.onChanged.removeListener(storageListener);
          } catch (_err) {
            // Ignore removeListener errors.
          }
          storageListener = null;
        }
        if (typeof unsubForumSuspicion === "function") {
          try {
            unsubForumSuspicion();
          } catch (_err) {
            // Ignore unsubscribe errors.
          }
          unsubForumSuspicion = null;
        }
        if (
          blurListener &&
          typeof window !== "undefined" &&
          typeof window.removeEventListener === "function"
        ) {
          try {
            window.removeEventListener("blur", blurListener);
          } catch (_err) {
            // Ignore removeEventListener errors.
          }
          blurListener = null;
        }
        if (
          visibilityListener &&
          typeof document !== "undefined" &&
          typeof document.removeEventListener === "function"
        ) {
          try {
            document.removeEventListener("visibilitychange", visibilityListener);
          } catch (_err) {
            // Ignore removeEventListener errors.
          }
          visibilityListener = null;
        }
        if (
          domReadyHandler &&
          typeof document !== "undefined" &&
          typeof document.removeEventListener === "function"
        ) {
          try {
            document.removeEventListener("DOMContentLoaded", domReadyHandler);
          } catch (_err) {
            // Ignore removeEventListener errors.
          }
          domReadyHandler = null;
        }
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
          // MAJOR-1: When score === 0, route play trigger through player_watch so PB-W2
          // curtain+mute guard applies instead of poisoning visualHostCache 24h.
          if (latestScore === 0) {
            runPlayerWatchTick();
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
        if (blocked || !settings.visualLayer4Enabled) {
          if (!blocked) removePrepaintBlur(document);
          return;
        }
        const pathname = String(window.location.pathname || "");
        const hash = String(window.location.hash || "");
        if (isSensitivePageForCapture(hostname, pathname, { hash })) {
          removePrepaintBlur(document);
          return;
        }

        // PERF-4: skip detectGreyZoneSignals() when static_tiles was already sent or host is cached safe.
        if (!staticScanSent && !settings.isVisualSafeCached) {
          const effectiveScore = currentScore + forumSuspicionBoost;
          const signals = detectGreyZoneSignals(effectiveScore);
          if (signals.shouldEscalate) {
            staticScanSent = true;
            const scanHref = stripHash(window.location.href);
            const imageUrls = collectTopImageUrls({ doc: document });
            // P2-W3: Keep documentElement.style untouched; pre-paint blur uses <style> only.
            sendEscalateVisualScan(
              {
                mode: "static_tiles",
                score: effectiveScore,
                isUgcFeed: isUgcFeedDetected,
                playerRect: signals.playerRect,
                viewportWidth: window.innerWidth,
                viewportHeight: window.innerHeight,
                imageUrls,
              },
              (response) => {
                if (
                  blocked ||
                  !settings.protectionEnabled ||
                  !settings.visualLayer4Enabled ||
                  stripHash(window.location.href) !== scanHref
                ) {
                  removePrepaintBlur(document);
                  return;
                }
                const data = response && response.data ? response.data : null;
                const action =
                  data && typeof data.action === "string" ? data.action : "";
                const maxTileNsfw =
                  data && typeof data.max_tile_nsfw === "number" && Number.isFinite(data.max_tile_nsfw)
                    ? data.max_tile_nsfw
                    : null;
                const reason =
                  data && typeof data.reason === "string" ? data.reason : null;
                lastDiagState.lastVisualScan = {
                  mode: "static_tiles",
                  action: action || null,
                  maxTileNsfw,
                  reason,
                };
                if (action === "HARD_BLOCK") {
                  if (data && data.redirected === false) {
                    const player = findProminentPlayerElement({ doc: document, win: window });
                    if (!activatePlayerCurtain(player ? player.el : null, "adult_visual")) {
                      notifyBlock(hostname, effectiveScore, "adult_visual");
                    }
                  } else {
                    blocked = true;
                    blockedCategory = "adult_visual";
                    cleanup();
                  }
                } else {
                  removePrepaintBlur(document);
                }
              }
            );
          } else {
            removePrepaintBlur(document);
          }
        } else if (settings.isVisualSafeCached) {
          removePrepaintBlur(document);
        }

        attachVideoPlayBurstListener();
      }

      function evaluate() {
        if (blocked) return;
        syncUrlChangeIfNeeded();
        refreshPrivacyDiag();
        const breakdown = computeScoreBreakdown(hostname);
        lastDiagState.domScore = breakdown;
        const score = breakdown.total;
        latestScore = score;
        if (score >= BLOCK_THRESHOLD) {
          blocked = true;
          blockedCategory = "adult_heuristic";
          cleanup();
          notifyBlock(hostname, score, blockedCategory);
          return;
        }
        evaluateEpisodeGuardAndStartWatch();
        if (curtainActiveForUrl === stripHash(window.location.href)) {
          return;
        }
        maybeEscalateVisualScan(score);
      }

      function runLifecycle() {
        if (blocked) return;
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
      }

      // Guard against Chrome bfcache restoring a blocked page when spamming Back.
      if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
        window.addEventListener("pageshow", (event) => {
          if (!event || !event.persisted) return;
          readGuardSettings(hostname, (fresh) => {
            settings.protectionEnabled = fresh.protectionEnabled;
            settings.visualLayer4Enabled = fresh.visualLayer4Enabled;
            settings.isVisualSafeCached = fresh.isVisualSafeCached;
            if (!fresh.protectionEnabled) {
              restoreBlockedVisibility();
              return;
            }
            if (blocked) {
              try {
                if (
                  typeof globalThis !== "undefined" &&
                  globalThis.ChildSafePlayerCurtain &&
                  typeof globalThis.ChildSafePlayerCurtain.silenceAllPageMedia === "function"
                ) {
                  globalThis.ChildSafePlayerCurtain.silenceAllPageMedia();
                }
              } catch (_err) {
                // Ignore media silencing errors.
              }
              injectPrepaintBlur(document);
              notifyBlock(hostname, latestScore, blockedCategory);
            } else {
              removePrepaintBlur(document);
            }
          });
        });
      }

      if (
        document.readyState === "loading" &&
        typeof document.addEventListener === "function"
      ) {
        domReadyHandler = () => {
          domReadyHandler = null;
          runLifecycle();
        };
        document.addEventListener("DOMContentLoaded", domReadyHandler, { once: true });
      } else {
        runLifecycle();
      }
    });
  }

  globalThis.__ChildSafeAdultGuardTest = {
    SAFE_HOST_ALLOWLIST,
    SENSITIVE_PATH_SEGMENTS,
    PREPAINT_BLUR_MAX_MS,
    PREPAINT_BLUR_STYLE_ID,
    PLAYER_WATCH_INTERVAL_MS,
    isSafeHost,
    isPrivateOrLocalHost,
    hasSensitivePathSegment,
    isSensitivePageForCapture,
    detectGreyZoneSignals,
    findProminentPlayerElement,
    classifyEpisodeMetadata,
    computeAdaptivePollInterval,
    collectTopImageUrls,
    injectPrepaintBlur,
    removePrepaintBlur,
    normalizeHostname,
    scoreT2Hostname,
    computeScore,
  };

  if (typeof window !== "undefined" && typeof document !== "undefined") {
    startGuard();
  }
})();
