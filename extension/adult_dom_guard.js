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
  ]);

  const SAFE_TLD_SUFFIXES = [".edu", ".edu.vn", ".gov", ".gov.vn"];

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

  function readProtectionEnabled(callback) {
    try {
      if (
        typeof chrome === "undefined" ||
        !chrome.storage ||
        !chrome.storage.local ||
        typeof chrome.storage.local.get !== "function"
      ) {
        callback(true);
        return;
      }
      chrome.storage.local.get({ protectionEnabled: true }, (result) => {
        try {
          if (chrome.runtime && chrome.runtime.lastError) {
            callback(true);
            return;
          }
          callback(result ? result.protectionEnabled !== false : true);
        } catch (_err) {
          callback(true);
        }
      });
    } catch (_err) {
      callback(true);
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

    readProtectionEnabled((enabled) => {
      if (!enabled) return;

      let blocked = false;
      let observer = null;
      let rescanTimer = null;
      let observerTimer = null;

      function cleanup() {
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

      function evaluate() {
        if (blocked) return;
        const score = computeScore(hostname);
        if (score >= BLOCK_THRESHOLD) {
          blocked = true;
          cleanup();
          notifyBlock(hostname, score);
        }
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

  startGuard();
})();
