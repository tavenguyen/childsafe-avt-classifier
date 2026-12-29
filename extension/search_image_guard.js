(() => {
  "use strict";

  const STYLE_ELEMENT_ID = "childsafe-search-query-blur";
  const BANNER_HOST_ID = "childsafe-search-guard-banner-host";
  const DEBOUNCE_MS = 150;
  const PROTECTION_ENABLED_KEY = "protectionEnabled";
  const VISUAL_HOST_CACHE_KEY = "visualHostCache";

  const FALLBACK_T2_STRONG_HOST_PATTERNS = [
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
    "manhwa18",
    "sayhentai",
    "hentaicube",
    "lxmanga",
  ];

  const FALLBACK_SAFE_CONTEXT_PHRASES = [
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

  function fallbackNormalizeViText(value) {
    return String(value || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/đ/g, "d")
      .replace(/Đ/g, "D")
      .toLowerCase()
      .replace(/[_-]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function escapeRegex(value) {
    return String(value).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function fallbackHasWordOrPhrase(text, phrase) {
    if (!text || !phrase) return false;
    const normPhrase = fallbackNormalizeViText(phrase);
    if (!normPhrase) return false;
    const pattern = new RegExp(`(?:^|[^a-z0-9+])${escapeRegex(normPhrase)}(?:$|[^a-z0-9+])`, "i");
    return pattern.test(text);
  }

  const core =
    globalThis.ChildSafeGuardCore && typeof globalThis.ChildSafeGuardCore === "object"
      ? globalThis.ChildSafeGuardCore
      : null;

  const baseNormalizeViText =
    core && typeof core.normalizeViText === "function"
      ? core.normalizeViText
      : fallbackNormalizeViText;

  // MAJOR-3: Always normalize underscores/hyphens and collapse whitespace whether guard_core.js is loaded or not
  const normalizeViText = (value) =>
    String(baseNormalizeViText(value) || "")
      .replace(/[_-]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();

  const matchesAdultHostPattern =
    core && typeof core.matchesAdultHostPattern === "function"
      ? core.matchesAdultHostPattern
      : null;

  const hasWordOrPhrase =
    core && typeof core.hasWordOrPhrase === "function"
      ? core.hasWordOrPhrase
      : fallbackHasWordOrPhrase;

  const T2_STRONG_HOST_PATTERNS =
    core && Array.isArray(core.T2_STRONG_HOST_PATTERNS) && core.T2_STRONG_HOST_PATTERNS.length > 0
      ? core.T2_STRONG_HOST_PATTERNS
      : FALLBACK_T2_STRONG_HOST_PATTERNS;

  const T6_SAFE_CONTEXT_PHRASES =
    core && Array.isArray(core.T6_SAFE_CONTEXT_PHRASES) && core.T6_SAFE_CONTEXT_PHRASES.length > 0
      ? core.T6_SAFE_CONTEXT_PHRASES
      : FALLBACK_SAFE_CONTEXT_PHRASES;

  const SEARCH_ADULT_QUERY_TERMS = [
    "sex",
    "porn",
    "pornhub",
    "xnxx",
    "xvideos",
    "xhamster",
    "xxx",
    "nsfw",
    "hentai",
    "rule34",
    "rule 34",
    "nhentai",
    "ecchi",
    "erotic",
    "jav",
    "nude",
    "naked",
    "milf",
    "blowjob",
    "vlxx",
    "xnhau",
    "rphang",
    "phim sex",
    "clip sex",
    "clip nong",
    "anh nong",
    "hinh nong",
    "khoa than",
    "lo hang",
    "khong che",
    "gai goi",
    "truyen 18",
    "truyen 18+",
    "truyen sex",
    "truyensex",
    "truyen18",
    "manhwa 18",
    "manhwa18",
    "manga 18",
    "truyen nguoi lon",
    "phim nguoi lon",
    "web sex",
    "sex viet",
    "vung trom",
    "loan luan",
    "18+",
  ];

  const SAFE_SEARCH_CONTEXT_PHRASES = Array.from(
    new Set([
      ...T6_SAFE_CONTEXT_PHRASES,
      "truyen co tich",
      "truyen thieu nhi",
      "truyen tranh thieu nhi",
      "ao thun unisex",
      "quan ao unisex",
      "bao ve tre em",
      "phong chong xam hai",
    ])
  );

  function safeParseUrl(rawUrl) {
    if (!rawUrl || typeof rawUrl !== "string") return null;
    try {
      return new URL(rawUrl);
    } catch (_err) {
      return null;
    }
  }

  function extractSearchQuery(rawUrl) {
    const parsed = safeParseUrl(rawUrl);
    if (!parsed) return "";
    const q = parsed.searchParams.get("q") || parsed.searchParams.get("query") || "";
    return q.trim();
  }

  function isImageSearchUrl(rawUrl) {
    const parsed = safeParseUrl(rawUrl);
    if (!parsed) return false;

    const pathname = parsed.pathname.toLowerCase();
    if (pathname === "/images" || pathname.startsWith("/images/") || pathname.includes("/images/")) {
      return true;
    }

    const tbm = (parsed.searchParams.get("tbm") || "").toLowerCase();
    const udm = (parsed.searchParams.get("udm") || "").toLowerCase();
    const iax = (parsed.searchParams.get("iax") || "").toLowerCase();
    const tab = (parsed.searchParams.get("tab") || "").toLowerCase();

    return tbm === "isch" || udm === "2" || iax === "images" || tab === "images";
  }

  function hasSafeContext(normalizedText) {
    if (!normalizedText) return false;
    for (let i = 0; i < SAFE_SEARCH_CONTEXT_PHRASES.length; i++) {
      if (hasWordOrPhrase(normalizedText, SAFE_SEARCH_CONTEXT_PHRASES[i])) {
        return true;
      }
    }
    return false;
  }

  function isSensitiveSearchQuery(rawQuery) {
    const norm = normalizeViText(rawQuery);
    if (!norm) return false;
    if (hasSafeContext(norm)) return false;

    for (let i = 0; i < SEARCH_ADULT_QUERY_TERMS.length; i++) {
      if (hasWordOrPhrase(norm, SEARCH_ADULT_QUERY_TERMS[i])) {
        return true;
      }
    }
    return false;
  }

  function normalizeHostname(rawHost) {
    return String(rawHost || "")
      .trim()
      .toLowerCase()
      .replace(/\.+$/, "");
  }

  function matchesBlockedHost(hostname, blockedHosts) {
    if (!hostname) return false;

    if (matchesAdultHostPattern) {
      const result = matchesAdultHostPattern(hostname);
      if (result && result.matched && result.tier === "strong") {
        return true;
      }
    }

    for (let i = 0; i < T2_STRONG_HOST_PATTERNS.length; i++) {
      const pat = String(T2_STRONG_HOST_PATTERNS[i] || "").toLowerCase();
      if (pat && hostname.includes(pat)) {
        return true;
      }
    }

    if (blockedHosts) {
      const entries =
        blockedHosts instanceof Set
          ? Array.from(blockedHosts)
          : Array.isArray(blockedHosts)
            ? blockedHosts
            : typeof blockedHosts === "object"
              ? Object.keys(blockedHosts)
              : [];
      for (let i = 0; i < entries.length; i++) {
        const host = normalizeHostname(entries[i]);
        if (host && (hostname === host || hostname.endsWith("." + host))) {
          return true;
        }
      }
    }

    return false;
  }

  function isSuspiciousResultCard(href, altText, blockedHosts) {
    if (href && typeof href === "string") {
      const parsed = safeParseUrl(href);
      if (parsed) {
        const host = normalizeHostname(parsed.hostname);
        if (matchesBlockedHost(host, blockedHosts)) {
          return true;
        }
        // Check Google/Bing redirect & image-preview wrapper URLs (/url?q=, /imgres?imgrefurl=&imgurl=, Bing mediaurl=)
        const wrapperParams = ["q", "url", "imgrefurl", "imgurl", "mediaurl"];
        for (let i = 0; i < wrapperParams.length; i++) {
          const wrapped = parsed.searchParams.get(wrapperParams[i]) || "";
          if (wrapped && /^https?:\/\//i.test(wrapped)) {
            const wrappedParsed = safeParseUrl(wrapped);
            if (wrappedParsed && matchesBlockedHost(normalizeHostname(wrappedParsed.hostname), blockedHosts)) {
              return true;
            }
          }
        }
      }
    }

    if (altText && typeof altText === "string") {
      const normAlt = normalizeViText(altText);
      if (normAlt && !hasSafeContext(normAlt)) {
        for (let i = 0; i < SEARCH_ADULT_QUERY_TERMS.length; i++) {
          if (hasWordOrPhrase(normAlt, SEARCH_ADULT_QUERY_TERMS[i])) {
            return true;
          }
        }
      }
    }

    return false;
  }

  // Expose pure helpers immediately for offline Node unit tests
  globalThis.__ChildSafeSearchImageGuardTest = {
    extractSearchQuery,
    isImageSearchUrl,
    isSensitiveSearchQuery,
    isSuspiciousResultCard,
    SEARCH_ADULT_QUERY_TERMS,
  };

  // Stop here if not running in a browser document environment
  if (typeof window === "undefined" || typeof document === "undefined") {
    return;
  }

  let protectionEnabled = true;
  let visualHostCache = null;
  let currentUrl = window.location.href;
  let mutationTimer = null;
  let queryBlurActive = false;

  function ensureBlurStyle() {
    let styleEl = document.getElementById(STYLE_ELEMENT_ID);
    if (styleEl) return styleEl;

    styleEl = document.createElement("style");
    styleEl.id = STYLE_ELEMENT_ID;
    // RA-4: Structural CSS blur outside header/nav/search form (no fragile #islrg dependency)
    styleEl.textContent = [
      "img, picture, video {",
      "  filter: blur(32px) !important;",
      "  transition: filter 0.12s ease !important;",
      "}",
      "header img, nav img, form[role=\"search\"] img, [role=\"search\"] img, #searchform img, .search-form img {",
      "  filter: none !important;",
      "}",
      "header, form[role=\"search\"], [role=\"search\"] {",
      "  filter: none !important;",
      "}",
    ].join("\n");

    const mount = document.head || document.documentElement;
    if (mount) {
      mount.appendChild(styleEl);
    }
    return styleEl;
  }

  function removeBlurStyle() {
    const styleEl = document.getElementById(STYLE_ELEMENT_ID);
    if (styleEl && styleEl.parentNode) {
      styleEl.parentNode.removeChild(styleEl);
    }
  }

  function ensureNoticeBanner(messageText) {
    let host = document.getElementById(BANNER_HOST_ID);
    if (host) return host;

    host = document.createElement("div");
    host.id = BANNER_HOST_ID;
    host.style.cssText =
      "position:fixed;bottom:16px;right:16px;z-index:2147483647;max-width:360px;pointer-events:auto;";

    const shadow = host.attachShadow({ mode: "closed" });
    const box = document.createElement("div");
    box.style.cssText =
      "background:#111827;color:#f9fafb;border:1px solid #ef4444;border-radius:10px;" +
      "padding:12px 14px;font-family:system-ui,-apple-system,sans-serif;font-size:13px;" +
      "line-height:1.45;box-shadow:0 10px 25px rgba(0,0,0,0.45);";

    const title = document.createElement("div");
    title.style.cssText = "font-weight:700;color:#fca5a5;margin-bottom:4px;";
    title.textContent = "ChildSafe: Đã che mờ kết quả nhạy cảm";

    const body = document.createElement("div");
    body.textContent = messageText;

    box.appendChild(title);
    box.appendChild(body);
    shadow.appendChild(box);

    const mount = document.body || document.documentElement;
    if (mount) {
      mount.appendChild(host);
    }
    return host;
  }

  function removeNoticeBanner() {
    const host = document.getElementById(BANNER_HOST_ID);
    if (host && host.parentNode) {
      host.parentNode.removeChild(host);
    }
  }

  function applyCardBlur(imgEl) {
    if (!imgEl || !imgEl.style) return;
    imgEl.dataset.childsafeBlurred = "1";
    imgEl.style.setProperty("filter", "blur(28px)", "important");
  }

  function clearCardBlur(imgEl) {
    if (!imgEl || !imgEl.style) return;
    if (imgEl.dataset && imgEl.dataset.childsafeBlurred === "1") {
      delete imgEl.dataset.childsafeBlurred;
      imgEl.style.removeProperty("filter");
    }
  }

  function scanResultCards() {
    if (typeof document.querySelectorAll !== "function") return;
    const imgs = document.querySelectorAll("a img");
    for (let i = 0; i < imgs.length; i++) {
      const img = imgs[i];
      if (!protectionEnabled) {
        clearCardBlur(img);
        continue;
      }
      if (queryBlurActive) continue;

      const anchor = typeof img.closest === "function" ? img.closest("a") : null;
      const href = anchor ? anchor.href || anchor.getAttribute("href") || "" : "";
      const altText = img.getAttribute ? img.getAttribute("alt") || "" : img.alt || "";

      if (isSuspiciousResultCard(href, altText, visualHostCache)) {
        applyCardBlur(img);
      }
    }
  }

  function evaluateCurrentUrl() {
    currentUrl = window.location.href;
    if (!protectionEnabled) {
      queryBlurActive = false;
      removeBlurStyle();
      removeNoticeBanner();
      scanResultCards();
      return;
    }

    const query = extractSearchQuery(currentUrl);
    const sensitive = isSensitiveSearchQuery(query);
    if (sensitive) {
      queryBlurActive = true;
      ensureBlurStyle();
      const suffix = isImageSearchUrl(currentUrl)
        ? "Các hình ảnh trong kết quả tìm kiếm này đã được làm mờ. Bạn vẫn có thể gõ từ khóa khác ở thanh tìm kiếm."
        : "Phát hiện từ khóa nhạy cảm. Hình ảnh kết quả đã được làm mờ để bảo vệ trẻ em.";
      ensureNoticeBanner(suffix);
    } else {
      queryBlurActive = false;
      removeBlurStyle();
      removeNoticeBanner();
      scanResultCards();
    }
  }

  function scheduleEvaluation() {
    if (mutationTimer !== null) {
      clearTimeout(mutationTimer);
    }
    mutationTimer = setTimeout(() => {
      mutationTimer = null;
      if (window.location.href !== currentUrl) {
        evaluateCurrentUrl();
      } else {
        scanResultCards();
      }
    }, DEBOUNCE_MS);
  }

  // Layer 1 runs synchronously at document_start (0 ms)
  evaluateCurrentUrl();

  // Sync protection setting and visualHostCache from chrome.storage.local
  if (typeof chrome !== "undefined" && chrome.storage && chrome.storage.local) {
    try {
      chrome.storage.local.get([PROTECTION_ENABLED_KEY, VISUAL_HOST_CACHE_KEY], (res) => {
        if (chrome.runtime && chrome.runtime.lastError) return;
        if (res && typeof res[PROTECTION_ENABLED_KEY] === "boolean") {
          protectionEnabled = res[PROTECTION_ENABLED_KEY];
        }
        if (res && res[VISUAL_HOST_CACHE_KEY]) {
          visualHostCache = res[VISUAL_HOST_CACHE_KEY];
        }
        evaluateCurrentUrl();
      });

      if (chrome.storage.onChanged && typeof chrome.storage.onChanged.addListener === "function") {
        chrome.storage.onChanged.addListener((changes, areaName) => {
          if (areaName !== "local" || !changes) return;
          if (changes[PROTECTION_ENABLED_KEY]) {
            protectionEnabled = changes[PROTECTION_ENABLED_KEY].newValue !== false;
            evaluateCurrentUrl();
          }
          if (changes[VISUAL_HOST_CACHE_KEY]) {
            visualHostCache = changes[VISUAL_HOST_CACHE_KEY].newValue || null;
            scanResultCards();
          }
        });
      }
    } catch (_err) {
      // Fail safe: keep default protectionEnabled = true
    }
  }

  // PA-W4: Track SPA tab switches (All -> Images) via popstate + debounced MutationObserver
  window.addEventListener("popstate", () => {
    evaluateCurrentUrl();
  });

  if (typeof MutationObserver === "function") {
    const startObserver = () => {
      const target = document.documentElement || document.body;
      if (!target) return;
      const observer = new MutationObserver(() => {
        scheduleEvaluation();
      });
      observer.observe(target, {
        childList: true,
        subtree: true,
      });
    };
    startObserver();
  }
})();
