/**
 * ChildSafe AVT Guard — Forum Comment & Sexual Text Guard (Phase D, Tier D1)
 *
 * 100% local (0 ms, 0 network requests, 0 PII) comment-level profanity and
 * sexual text blurrer with compositional semantic scoring (RD-1), Unicode
 * de-obfuscation (PD-W6), strict DOM/privacy safety (PD-W2, PD-W3), and
 * disguised adult forum escalation (PD-W4).
 */
(() => {
  "use strict";

  const core =
    typeof globalThis !== "undefined" && globalThis.ChildSafeGuardCore
      ? globalThis.ChildSafeGuardCore
      : null;

  const BLUR_STYLE_ID = "childsafe-forum-blur-style";
  const BLUR_CLASS = "childsafe-forum-blur";
  const BADGE_CLASS = "childsafe-forum-badge";
  const BADGE_ATTR = "data-childsafe-forum-badge";
  const BADGE_TEXT = "ChildSafe đã làm mờ bình luận chứa ngôn từ nhạy cảm";
  const ESCALATE_SEXUAL_THRESHOLD = 5;
  const MUTATION_DEBOUNCE_MS = 180;
  const MAX_ELEMENTS_PER_BATCH = 80;
  const MIN_COMMENT_LEN = 15;
  const MAX_COMMENT_LEN = 2500;
  const GROUP_A_SCORE = 3;
  const SOFT_AXIS_SCORE = 2;
  const BLUR_THRESHOLD = 3;
  const MIN_SOFT_AXES_TO_BLUR = 2;

  const ZERO_WIDTH_RE = /[\u200B-\u200D\uFEFF]/g;
  const ELONGATED_CHARS_RE = /([\p{L}])\1{2,}/gu;
  const INTRA_WORD_SEP_RE =
    /(?<![\p{L}\p{N}])(\p{L})(?:[.\-_*·•]+(\p{L}))+(?![\p{L}\p{N}])/gu;
  const UNICODE_CHAR_RE = /[\p{L}\p{N}]/u;

  const SKIP_ANCESTOR_SELECTOR =
    'input, textarea, [contenteditable="true"], [contenteditable=""], [contenteditable="plaintext-only" i], code, pre, script, style, nav, header, footer';

  const URL_TOKEN_RE = /(?:https?:\/\/|www\.)\S+/gi;
  const WIN_PATH_RE = /[A-Za-z]:\\[^\s"'`<>|]+/g;
  const UNIX_PATH_RE = /(?:^|\s)\/(?:[A-Za-z0-9._-]+\/)+[A-Za-z0-9._-]+/g;

  const PRIORITY_COMMENT_SELECTORS = [
    ".message-body .bbWrapper", // XenForo
    ".cooked", // Discourse
    '[data-testid="comment"]', // Reddit (new)
    ".Comment", // Reddit (legacy/generic)
    ".comment-content", // WordPress
    '[data-role="post-content"]', // Disqus
    '[class*="comment"] p',
    '[class*="reply"] p',
    '[class*="post-body"] p',
  ];

  const FALLBACK_CONTAINER_SELECTOR = 'main, article, [role="main"]';
  const FALLBACK_LEAF_SELECTOR = "p, div, li";

  const PRIVATE_FORUM_HOST_DENYLIST = new Set([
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

  const GENERAL_COMMUNITY_ALLOWLIST = new Set([
    ...GENERAL_COMMUNITY_HOSTS,
    ...(core && core.SAFE_HOST_ALLOWLIST ? core.SAFE_HOST_ALLOWLIST : []),
  ]);

  // Group A — Explicit Profanity / Vulgar (accented VN + unambiguous EN + explicit adult phrases)
  const GROUP_A_EXACT_TERMS = [
    // Accented VN exact (aligned with ldnoobw_vi.txt)
    "địt",
    "đụ",
    "đéo",
    "đĩ",
    "lồn",
    "cặc",
    "buồi",
    "chịch",
    "xoạc",
    "đầu buồi",
    "cục cứt",
    "thủ dâm",
    "quay tay",
    "bú cu",
    "vét máng",
    "xuất tinh",
    "thác loạn",
    "địt mẹ",
    "đụ má",
    "đéo mẹ",
    "con đĩ",
    "con cặc",
    "địt nhau",
    "đụ nhau",
    "nứng lồn",
    "nứng cặc",
    "mặt lồn",
    "cái lồn",
    "lỗ lồn",
    "chó đẻ",
    "vãi lồn",
    "vãi cặc",
    "óc chó",
    // Unambiguous EN explicit
    "fuck",
    "motherfucker",
    "bitch",
    "pussy",
    "cock",
    "blowjob",
    "handjob",
    "cumshot",
    "send nudes",
    "nude pic",
    "sex tape",
    // Unambiguous teencode / abbreviated profanity
    "vcl",
    "vl",
    "dmm",
    "dcm",
    "clm",
    "cmm",
    "đmm",
    "đcm",
    "vkl",
    "đm",
    "clgt",
    // Unambiguous adult solicitation / porn-share phrases (sexualMatch = true)
    "pass rau",
    "check hàng",
    "gái gọi",
    "clip nóng",
    "clip sex",
    "ảnh nóng",
    "full không che",
    "phim sex",
  ];

  // Subset of Group A that marks strong sexual forum content (for PD-W4 escalation)
  const GROUP_A_SEXUAL_TERMS = new Set([
    "địt",
    "đụ",
    "lồn",
    "cặc",
    "buồi",
    "chịch",
    "xoạc",
    "thủ dâm",
    "quay tay",
    "bú cu",
    "vét máng",
    "xuất tinh",
    "thác loạn",
    "địt nhau",
    "đụ nhau",
    "nứng lồn",
    "nứng cặc",
    "pussy",
    "cock",
    "blowjob",
    "handjob",
    "cumshot",
    "send nudes",
    "nude pic",
    "sex tape",
    "pass rau",
    "check hàng",
    "gái gọi",
    "clip nóng",
    "clip sex",
    "ảnh nóng",
    "full không che",
    "phim sex",
  ]);

  // Masked / leetspeak obfuscated profanity (checked with Unicode boundaries)
  const OBFUSCATED_PROFANITY_PATTERNS = [
    { re: /(?<![\p{L}\p{N}])đ[*!@0]t(?![\p{L}\p{N}])/iu, term: "đ*t", sexual: true },
    { re: /(?<![\p{L}\p{N}])d[*!@0]t(?![\p{L}\p{N}])/iu, term: "d*t", sexual: true },
    { re: /(?<![\p{L}\p{N}])l[*!@0]n(?![\p{L}\p{N}])/iu, term: "l*n", sexual: true },
    { re: /(?<![\p{L}\p{N}])c[*!@0]c(?![\p{L}\p{N}])/iu, term: "c*c", sexual: true },
    { re: /(?<![\p{L}\p{N}])ch[*!@0¡]ch(?![\p{L}\p{N}])/iu, term: "ch*ch", sexual: true },
    { re: /(?<![\p{L}\p{N}])bu[*!@0]i(?![\p{L}\p{N}])/iu, term: "bu*i", sexual: true },
    { re: /(?<![\p{L}\p{N}])đ[*!@0]m(?![\p{L}\p{N}])/iu, term: "đ*m", sexual: false },
    { re: /(?<![\p{L}\p{N}])f[*!@]+ck(?![\p{L}\p{N}])/iu, term: "f*ck", sexual: true },
    { re: /(?<![\p{L}\p{N}])b[*!@0]tch(?![\p{L}\p{N}])/iu, term: "b*tch", sexual: false },
    { re: /(?<![\p{L}\p{N}])p[*!@0]ssy(?![\p{L}\p{N}])/iu, term: "p*ssy", sexual: true },
  ];

  // Group B — 3 Soft Semantic Axes (score +2 per distinct axis; blur when >= 2 axes hit)
  const SOFT_AXES = {
    body_sensitive: [
      "vú",
      "ngực trần",
      "mông",
      "cặp giò",
      "háng",
      "lỗ nhị",
      "bướm",
      "chim",
      "chỗ kín",
      "khoe body",
      "body nóng bỏng",
      "khoe hàng",
      "vòng 1",
      "vòng 3",
    ],
    sexual_action: [
      "chịch",
      "xoạc",
      "đè ra",
      "làm vài nháy",
      "làm tình",
      "quan hệ tình dục",
      "móc",
      "bú",
      "liếm",
      "cưỡi",
      "nện",
      "sờ mó",
      "lên đỉnh",
      "gạ",
      "húp",
      "xơi",
    ],
    adult_solicitation_or_share: [
      "rau sạch",
      "pass rau",
      "check hàng",
      "gái gọi",
      "phục vụ nhiệt tình",
      "nhà nghỉ",
      "khách sạn",
      "phòng sạch",
      "đi khách",
      "bao phòng",
      "clip nóng",
      "clip sex",
      "ảnh nóng",
      "full không che",
      "share link",
      "ib giá",
      "1 củ",
      "hàng ngon",
    ],
  };

  // Nature exclusions for polysemous nouns inside body_sensitive
  const NATURE_CONTEXT_EXCLUSIONS = {
    bướm: ["con bướm", "bướm bay", "bướm hoa", "cánh bướm", "loài bướm", "hồ điệp"],
    chim: [
      "con chim",
      "chim bay",
      "chim hót",
      "chim sẻ",
      "chim bồ câu",
      "tiếng chim",
      "loài chim",
      "chim cảnh",
      "nuôi chim",
      "lồng chim",
      "bán chim",
      "chim yến",
      "chim chào mào",
    ],
  };

  // Escort / room-service solicitation cues (no raw profanity, avoids clean hotel/homestay reviews)
  const ESCORT_UNAMBIGUOUS_CUES = [
    "đi khách",
    "bao phòng",
    "check hàng",
    "pass rau",
    "gái gọi",
  ];
  const ESCORT_PERSON_TERMS = ["em này", "bé này"];
  const ESCORT_SERVICE_TERMS = ["phục vụ nhiệt tình"];
  const ESCORT_ROOM_TERMS = ["phòng sạch", "nhà nghỉ"];

  const EXTRA_SAFE_CONTEXT_PHRASES = [
    // Medical / Education
    "giao duc gioi tinh",
    "suc khoe sinh san",
    "benh vien",
    "bac si",
    "phu khoa",
    "khoa san",
    // Food / Agriculture
    "am thuc",
    "quan an",
    "nong nghiep",
    "trong o",
    "da lat",
    "mon an",
    "bua tiec",
    "sinh nhat",
    "nha hang",
    // Hospitality / Travel / Housing
    "homestay",
    "resort",
    "du lich",
    "booking",
    "phong tro",
    "chu nha",
    "gia dinh",
    "nhan vien",
    "cho thue",
    "chung cu",
    // Study / Docs / Business
    "tai lieu",
    "on thi",
    "bai tap",
    "khoa hoc",
    "giao trinh",
    "quan he doi tac",
    "quan he quoc te",
    "quan he gia dinh",
    "moi quan he",
  ];

  const SAFE_CONTEXT_PHRASES = Array.from(
    new Set([
      ...(core && Array.isArray(core.T6_SAFE_CONTEXT_PHRASES)
        ? core.T6_SAFE_CONTEXT_PHRASES
        : []),
      ...EXTRA_SAFE_CONTEXT_PHRASES,
    ])
  );

  function normalizeHostname(rawHost) {
    if (core && typeof core.normalizeHostname === "function") {
      return core.normalizeHostname(rawHost);
    }
    return String(rawHost || "")
      .trim()
      .toLowerCase()
      .replace(/\.+$/, "");
  }

  function normalizeViText(str) {
    if (core && typeof core.normalizeViText === "function") {
      return core.normalizeViText(str);
    }
    return String(str || "")
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .replace(/[đĐ]/g, "d")
      .toLowerCase();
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

  function isGeneralCommunityHost(rawHostname) {
    return isHostInSet(rawHostname, GENERAL_COMMUNITY_HOSTS);
  }

  function isSafeHost(rawHostname) {
    if (core && typeof core.isSafeHost === "function") {
      return core.isSafeHost(rawHostname);
    }
    return isHostInSet(rawHostname, GENERAL_COMMUNITY_ALLOWLIST);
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

  function isTopFrame() {
    if (typeof window === "undefined") return true;
    try {
      return window.top === window.self;
    } catch (_err) {
      return false;
    }
  }

  function hasSensitiveInputs(doc) {
    if (!doc || typeof doc.querySelector !== "function") return false;
    return Boolean(
      doc.querySelector(
        'input[type="password" i], input[autocomplete^="cc-" i], input[autocomplete="one-time-code" i], input[autocomplete="current-password" i], input[autocomplete="new-password" i]'
      )
    );
  }

  function isAllowedForumHost(rawHostname, rawPathname, options) {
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
    if (isPrivateOrLocalHost(hostname)) return false;
    if (isHostInSet(hostname, PRIVATE_FORUM_HOST_DENYLIST)) return false;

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
    if (hasSensitiveInputs(doc)) return false;

    // General public communities (reddit.com, facebook.com, x.com, voz.vn, ...)
    // run local D1 per-comment blur, while never escalating to full-page block.
    if (isGeneralCommunityHost(hostname)) {
      return true;
    }

    // All other hosts respect shared privacy gate (banks, .edu, .gov, medical/news allowlist, etc.)
    // Pass doc: null so background tabs (visibilityState === "hidden") are NOT permanently skipped;
    // hasSensitiveInputs(doc) has already been checked above.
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

  function shouldEscalateForumPage(rawHostname, sexualCount) {
    if (typeof sexualCount !== "number" || sexualCount < ESCALATE_SEXUAL_THRESHOLD) {
      return false;
    }
    const hostname = normalizeHostname(rawHostname);
    if (!hostname) return false;
    if (isPrivateOrLocalHost(hostname)) return false;
    if (isHostInSet(hostname, PRIVATE_FORUM_HOST_DENYLIST)) return false;
    if (isHostInSet(hostname, GENERAL_COMMUNITY_ALLOWLIST)) return false;
    if (isSafeHost(hostname)) return false;
    return true;
  }

  /**
   * De-obfuscates common forum evasions (zero-width chars, elongated repeats,
   * intra-word separator dots/dashes/stars) while stripping URLs/paths and
   * keeping Vietnamese accents intact.
   */
  function deobfuscateForumText(rawText) {
    if (typeof rawText !== "string" || !rawText) return "";
    let text = rawText
      .replace(ZERO_WIDTH_RE, "")
      .replace(URL_TOKEN_RE, " ")
      .replace(WIN_PATH_RE, " ")
      .replace(UNIX_PATH_RE, " ")
      .normalize("NFC")
      .toLowerCase();
    // Collapse intra-word separator obfuscation: đ.ị.t -> địt, v.c.l -> vcl, m.ẹ -> mẹ
    text = text.replace(INTRA_WORD_SEP_RE, (full) =>
      full.replace(/[.\-_*·•]+/g, "")
    );
    // Collapse 3+ repeated letters: địtttt -> địt, lồnnnn -> lồn, fuuuuck -> fuck
    text = text.replace(ELONGATED_CHARS_RE, "$1");
    return text.replace(/\s+/g, " ").trim();
  }

  function isUnicodeWordChar(ch) {
    return Boolean(ch) && UNICODE_CHAR_RE.test(ch);
  }

  function hasUnicodeWordOrPhrase(text, phrase) {
    if (!text || !phrase) return false;
    let startIndex = 0;
    const limit = text.length - phrase.length;
    while (startIndex <= limit) {
      const idx = text.indexOf(phrase, startIndex);
      if (idx === -1) return false;
      const beforeOk = idx === 0 || !isUnicodeWordChar(text[idx - 1]);
      const endIdx = idx + phrase.length;
      const afterOk = endIdx === text.length || !isUnicodeWordChar(text[endIdx]);
      if (beforeOk && afterOk) return true;
      startIndex = idx + 1;
    }
    return false;
  }

  function hasSafeContext(normalizedAsciiText) {
    if (!normalizedAsciiText) return false;
    for (let i = 0; i < SAFE_CONTEXT_PHRASES.length; i++) {
      const phrase = SAFE_CONTEXT_PHRASES[i];
      if (core && typeof core.hasWordOrPhrase === "function") {
        if (core.hasWordOrPhrase(normalizedAsciiText, phrase)) return true;
      } else if (hasUnicodeWordOrPhrase(normalizedAsciiText, phrase)) {
        return true;
      }
    }
    return false;
  }

  function isNatureExcluded(deobfuscatedText, term) {
    const exclusions = NATURE_CONTEXT_EXCLUSIONS[term];
    if (!exclusions) return false;
    for (let i = 0; i < exclusions.length; i++) {
      if (hasUnicodeWordOrPhrase(deobfuscatedText, exclusions[i])) {
        return true;
      }
    }
    return false;
  }

  /**
   * Scores a single comment text using the Compositional Semantic Score Engine (RD-1).
   * - Group A (explicit profanity / unambiguous adult phrases / obfuscated): +3 -> blur immediately.
   * - Group B (3 soft axes): +2 per distinct axis hit; blur when >= 2 distinct axes hit (>= 4 pts).
   */
  function scoreForumText(rawText) {
    const cleaned = deobfuscateForumText(rawText);
    if (!cleaned) {
      return {
        shouldBlur: false,
        score: 0,
        sexualMatch: false,
        groupAHits: [],
        axesHit: [],
        safeContext: false,
      };
    }

    const asciiText = normalizeViText(cleaned);
    const safeContext = hasSafeContext(asciiText);

    const groupAHits = [];
    let sexualMatch = false;

    for (let i = 0; i < GROUP_A_EXACT_TERMS.length; i++) {
      const term = GROUP_A_EXACT_TERMS[i];
      if (hasUnicodeWordOrPhrase(cleaned, term)) {
        groupAHits.push(term);
        if (GROUP_A_SEXUAL_TERMS.has(term)) {
          sexualMatch = true;
        }
      }
    }

    for (let i = 0; i < OBFUSCATED_PROFANITY_PATTERNS.length; i++) {
      const entry = OBFUSCATED_PROFANITY_PATTERNS[i];
      if (entry.re.test(cleaned)) {
        groupAHits.push(entry.term);
        if (entry.sexual) {
          sexualMatch = true;
        }
      }
    }

    const axesHit = [];
    let score = 0;

    if (groupAHits.length > 0) {
      score += GROUP_A_SCORE;
    }

    if (!safeContext) {
      const axisNames = Object.keys(SOFT_AXES);
      for (let i = 0; i < axisNames.length; i++) {
        const axisName = axisNames[i];
        const terms = SOFT_AXES[axisName];
        let matched = false;
        for (let j = 0; j < terms.length; j++) {
          const term = terms[j];
          if (
            hasUnicodeWordOrPhrase(cleaned, term) &&
            !isNatureExcluded(cleaned, term)
          ) {
            matched = true;
            break;
          }
        }
        if (matched) {
          axesHit.push(axisName);
        }
      }

      if (axesHit.length > 0) {
        score += axesHit.length * SOFT_AXIS_SCORE;
      }

      // Escort / room-service solicitation combo without raw profanity:
      // Require either an unambiguous escort cue OR 3-way (person + service + room).
      if (axesHit.length < MIN_SOFT_AXES_TO_BLUR) {
        const hasUnambiguousEscort = ESCORT_UNAMBIGUOUS_CUES.some((t) =>
          hasUnicodeWordOrPhrase(cleaned, t)
        );
        const hasPerson = ESCORT_PERSON_TERMS.some((t) =>
          hasUnicodeWordOrPhrase(cleaned, t)
        );
        const hasService = ESCORT_SERVICE_TERMS.some((t) =>
          hasUnicodeWordOrPhrase(cleaned, t)
        );
        const hasRoom = ESCORT_ROOM_TERMS.some((t) =>
          hasUnicodeWordOrPhrase(cleaned, t)
        );
        if (hasUnambiguousEscort || (hasPerson && hasService && hasRoom)) {
          score += SOFT_AXIS_SCORE * 2;
          sexualMatch = true;
          if (!axesHit.includes("adult_solicitation_or_share")) {
            axesHit.push("adult_solicitation_or_share");
          }
        }
      }
    }

    const hasCompositionalSexual = axesHit.length >= MIN_SOFT_AXES_TO_BLUR;
    if (hasCompositionalSexual) {
      sexualMatch = true;
    }

    const shouldBlur =
      groupAHits.length > 0 ||
      hasCompositionalSexual ||
      score >= BLUR_THRESHOLD;

    return {
      shouldBlur,
      score,
      sexualMatch,
      groupAHits,
      axesHit,
      safeContext,
    };
  }

  const SKIPPED_TAGS = new Set([
    "HTML",
    "BODY",
    "MAIN",
    "ARTICLE",
    "SECTION",
    "UL",
    "OL",
    "TABLE",
    "FORM",
    "BUTTON",
    "SELECT",
    "SVG",
    "NOSCRIPT",
    "INPUT",
    "TEXTAREA",
    "CODE",
    "PRE",
    "SCRIPT",
    "STYLE",
    "NAV",
    "HEADER",
    "FOOTER",
  ]);

  const CONTAINER_CHILD_TAGS = new Set(["UL", "OL", "ARTICLE", "SECTION", "TABLE"]);
  const BLOCK_DESCENDANT_TAGS = new Set([
    "P",
    "DIV",
    "LI",
    "ARTICLE",
    "SECTION",
    "UL",
    "OL",
    "TABLE",
  ]);

  function isSkippedElement(el) {
    if (!el || typeof el !== "object") return true;
    if (el.isContentEditable) return true;
    if (
      typeof el.getAttribute === "function" &&
      el.getAttribute(BADGE_ATTR) === "1"
    ) {
      return true;
    }
    const tag = typeof el.tagName === "string" ? el.tagName.toUpperCase() : "";
    if (SKIPPED_TAGS.has(tag)) {
      return true;
    }
    if (typeof el.closest === "function") {
      try {
        if (el.closest(SKIP_ANCESTOR_SELECTOR)) return true;
        if (el.closest(`.${BLUR_CLASS}`)) return true;
      } catch (_err) {
        // Ignore invalid selector in minimal mocks
      }
    }
    return false;
  }

  function isSubtreeContainer(el) {
    if (!el || typeof el !== "object") return false;
    if (typeof el.querySelectorAll === "function") {
      try {
        if (el.querySelectorAll("ul, ol, article, section, table").length > 0) {
          return true;
        }
        if (el.querySelectorAll("p, div, li").length >= 2) {
          return true;
        }
        return false;
      } catch (_err) {
        // Fall back to manual children walk below
      }
    }
    let blockCount = 0;
    const stack =
      el.children && el.children.length > 0 ? Array.from(el.children) : [];
    while (stack.length > 0) {
      const child = stack.pop();
      if (!child || typeof child !== "object") continue;
      const tag =
        typeof child.tagName === "string" ? child.tagName.toUpperCase() : "";
      if (CONTAINER_CHILD_TAGS.has(tag)) return true;
      if (BLOCK_DESCENDANT_TAGS.has(tag)) {
        blockCount++;
        if (blockCount >= 2) return true;
      }
      if (child.children && child.children.length > 0) {
        for (let i = 0; i < child.children.length; i++) {
          stack.push(child.children[i]);
        }
      }
    }
    return false;
  }

  function hasAncestorInSet(el, nodeSet) {
    let cur = el && el.parentNode;
    while (cur) {
      if (nodeSet.has(cur)) return true;
      cur = cur.parentNode;
    }
    return false;
  }

  function collectCandidateElements(root) {
    if (!root || typeof root.querySelectorAll !== "function") return [];
    const seen = new Set();
    const candidates = [];

    for (let i = 0; i < PRIORITY_COMMENT_SELECTORS.length; i++) {
      let nodes;
      try {
        nodes = root.querySelectorAll(PRIORITY_COMMENT_SELECTORS[i]);
      } catch (_err) {
        continue;
      }
      for (let j = 0; j < nodes.length; j++) {
        const el = nodes[j];
        if (!el || seen.has(el)) continue;
        seen.add(el);
        candidates.push(el);
      }
    }

    // Universal structural fallback (RD-1) for custom forum frameworks
    let containers = [];
    try {
      containers = root.querySelectorAll(FALLBACK_CONTAINER_SELECTOR);
    } catch (_err) {
      containers = [];
    }
    for (let i = 0; i < containers.length; i++) {
      const container = containers[i];
      if (!container || typeof container.querySelectorAll !== "function") continue;
      let leaves;
      try {
        leaves = container.querySelectorAll(FALLBACK_LEAF_SELECTOR);
      } catch (_err) {
        continue;
      }
      for (let j = 0; j < leaves.length; j++) {
        const el = leaves[j];
        if (!el || seen.has(el)) continue;
        if (isSubtreeContainer(el)) continue;
        seen.add(el);
        candidates.push(el);
      }
    }

    // Deduplicate ancestor/descendant overlap via upward parentNode walk
    // (works identically for Chrome HTMLCollection and Array-based mocks)
    // so 1 comment = at most 1 blur, 1 badge, and +1 sexualCount.
    const candidateSet = new Set(candidates);
    const ancestorCandidates = new Set();
    for (let i = 0; i < candidates.length; i++) {
      let cur = candidates[i] && candidates[i].parentNode;
      while (cur) {
        if (candidateSet.has(cur)) ancestorCandidates.add(cur);
        cur = cur.parentNode;
      }
    }
    const leafCandidates = candidates.filter(
      (el) => !ancestorCandidates.has(el) && !isSubtreeContainer(el)
    );

    return leafCandidates;
  }

  function ensureBlurStyleInjected(doc) {
    if (!doc || typeof doc.getElementById !== "function") return;
    if (doc.getElementById(BLUR_STYLE_ID)) return;
    if (typeof doc.createElement !== "function") return;
    const style = doc.createElement("style");
    style.id = BLUR_STYLE_ID;
    style.textContent = [
      `.${BLUR_CLASS} { filter: blur(8px) !important; user-select: none !important; transition: filter 0.15s ease; }`,
      `.${BADGE_CLASS} { display: inline-block; margin: 2px 0 4px; padding: 2px 8px; border-radius: 6px; background: rgba(15, 23, 42, 0.9); color: #fde68a; font-size: 11px; font-weight: 600; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; line-height: 1.4; }`,
    ].join("\n");
    const target = doc.head || doc.documentElement;
    if (target && typeof target.appendChild === "function") {
      target.appendChild(style);
    }
  }

  function applyBlurToElement(el, doc) {
    if (!el || !el.classList) return;
    if (el.classList.contains(BLUR_CLASS)) return;
    el.classList.add(BLUR_CLASS);

    if (doc && typeof doc.createElement === "function" && el.parentNode && typeof el.parentNode.insertBefore === "function") {
      const prev = el.previousElementSibling;
      const alreadyBadged =
        prev &&
        typeof prev.getAttribute === "function" &&
        prev.getAttribute(BADGE_ATTR) === "1";
      if (!alreadyBadged) {
        const badge = doc.createElement("div");
        badge.className = BADGE_CLASS;
        if (typeof badge.setAttribute === "function") {
          badge.setAttribute(BADGE_ATTR, "1");
        }
        badge.textContent = BADGE_TEXT;
        el.parentNode.insertBefore(badge, el);
      }
    }
  }

  function removeAllBlurs(doc) {
    if (!doc || typeof doc.querySelectorAll !== "function") return;
    const blurred = doc.querySelectorAll(`.${BLUR_CLASS}`);
    for (let i = 0; i < blurred.length; i++) {
      if (blurred[i] && blurred[i].classList) {
        blurred[i].classList.remove(BLUR_CLASS);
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

  function scanCommentElements(root, options) {
    const opts = options && typeof options === "object" ? options : {};
    const scannedSet = opts.scannedSet || new WeakSet();
    const doc =
      opts.doc !== undefined
        ? opts.doc
        : typeof document !== "undefined"
          ? document
          : null;
    const limit =
      typeof opts.maxPerBatch === "number" && opts.maxPerBatch > 0
        ? opts.maxPerBatch
        : MAX_ELEMENTS_PER_BATCH;

    const candidates = collectCandidateElements(root);
    const blurredNow = new Set();
    let scannedCount = 0;
    let blurredCount = 0;
    let sexualCount = 0;
    let hasMore = false;

    for (let i = 0; i < candidates.length; i++) {
      const el = candidates[i];
      if (scannedSet.has(el)) continue;
      if (isSkippedElement(el)) {
        scannedSet.add(el);
        continue;
      }
      if (hasAncestorInSet(el, blurredNow)) {
        scannedSet.add(el);
        continue;
      }
      if (isSubtreeContainer(el)) {
        continue;
      }

      const text = typeof el.textContent === "string" ? el.textContent.trim() : "";
      if (text.length < MIN_COMMENT_LEN || text.length > MAX_COMMENT_LEN) {
        scannedSet.add(el);
        continue;
      }

      if (scannedCount >= limit) {
        hasMore = true;
        break;
      }

      scannedSet.add(el);
      scannedCount++;

      const result = scoreForumText(text);
      if (result.shouldBlur) {
        ensureBlurStyleInjected(doc);
        applyBlurToElement(el, doc);
        blurredNow.add(el);
        blurredCount++;
        if (result.sexualMatch) {
          sexualCount++;
        }
      }
    }

    return { scannedCount, blurredCount, sexualCount, hasMore };
  }

  function scheduleIdle(fn) {
    if (typeof requestIdleCallback === "function") {
      requestIdleCallback(fn, { timeout: 300 });
    } else {
      setTimeout(fn, 0);
    }
  }

  function sendEscalationMessage(hostname, sexualCount) {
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
          category: "adult_forum_comments",
          score: sexualCount,
        },
        () => {
          // Consume lastError safely
          void (chrome.runtime && chrome.runtime.lastError);
        }
      );
    } catch (_err) {
      // Ignore messaging failures during page unload
    }
  }

  function bootstrap() {
    if (!isTopFrame()) return;
    if (typeof window === "undefined" || !window.location) return;
    if (typeof document === "undefined") return;

    const hostname = normalizeHostname(window.location.hostname);
    const pathname = window.location.pathname || "/";
    if (
      !isAllowedForumHost(hostname, pathname, {
        protocol: window.location.protocol,
        hash: window.location.hash,
        doc: document,
      })
    ) {
      return;
    }

    let enabled = true;
    let scannedSet = new WeakSet();
    let totalSexualCount = 0;
    let escalated = false;
    let debounceTimer = null;
    let observer = null;

    const isOwnNode = (node) => {
      if (!node || typeof node !== "object") return false;
      if (node.id === BLUR_STYLE_ID) return true;
      if (
        typeof node.getAttribute === "function" &&
        node.getAttribute(BADGE_ATTR) === "1"
      ) {
        return true;
      }
      return false;
    };

    const isOwnMutationRecord = (record) => {
      if (!record) return true;
      const added = record.addedNodes ? Array.from(record.addedNodes) : [];
      const removed = record.removedNodes ? Array.from(record.removedNodes) : [];
      if (added.length === 0 && removed.length === 0) return true;
      return added.every(isOwnNode) && removed.every(isOwnNode);
    };

    const runScan = () => {
      if (!enabled) return;
      // [BLOCKER-3] Re-check SPA route changes into /messages, /inbox, /login, etc.
      if (
        core &&
        typeof core.hasSensitivePathSegment === "function" &&
        core.hasSensitivePathSegment(window.location.pathname, window.location.hash)
      ) {
        removeAllBlurs(document);
        return;
      }
      if (hasSensitiveInputs(document)) return;
      const res = scanCommentElements(document, {
        scannedSet,
        doc: document,
        maxPerBatch: MAX_ELEMENTS_PER_BATCH,
      });
      totalSexualCount += res.sexualCount;

      if (!escalated && shouldEscalateForumPage(hostname, totalSexualCount)) {
        escalated = true;
        sendEscalationMessage(hostname, totalSexualCount);
      }

      if (res.hasMore && enabled) {
        scheduleIdle(runScan);
      }
    };

    const scheduleScan = () => {
      if (!enabled) return;
      if (debounceTimer) clearTimeout(debounceTimer);
      debounceTimer = setTimeout(() => {
        debounceTimer = null;
        scheduleIdle(runScan);
      }, MUTATION_DEBOUNCE_MS);
    };

    const startObserver = () => {
      if (observer || typeof MutationObserver !== "function" || !document.body) {
        return;
      }
      observer = new MutationObserver((records) => {
        if (Array.isArray(records) && records.every(isOwnMutationRecord)) {
          return;
        }
        scheduleScan();
      });
      observer.observe(document.body, { childList: true, subtree: true });
    };

    const stopObserver = () => {
      if (observer) {
        observer.disconnect();
        observer = null;
      }
      if (debounceTimer) {
        clearTimeout(debounceTimer);
        debounceTimer = null;
      }
    };

    const applyEnabledState = (nextEnabled) => {
      enabled = Boolean(nextEnabled);
      if (enabled) {
        scannedSet = new WeakSet();
        totalSexualCount = 0;
        scheduleIdle(runScan);
        startObserver();
      } else {
        stopObserver();
        removeAllBlurs(document);
      }
    };

    if (
      typeof chrome !== "undefined" &&
      chrome.storage &&
      chrome.storage.local &&
      typeof chrome.storage.local.get === "function"
    ) {
      chrome.storage.local.get(
        { protectionEnabled: true, forumTextGuardEnabled: true },
        (stored) => {
          const active =
            stored &&
            stored.protectionEnabled !== false &&
            stored.forumTextGuardEnabled !== false;
          applyEnabledState(active);
        }
      );

      if (
        chrome.storage.onChanged &&
        typeof chrome.storage.onChanged.addListener === "function"
      ) {
        chrome.storage.onChanged.addListener((changes, areaName) => {
          if (areaName !== "local") return;
          if (!changes.protectionEnabled && !changes.forumTextGuardEnabled) {
            return;
          }
          chrome.storage.local.get(
            { protectionEnabled: true, forumTextGuardEnabled: true },
            (stored) => {
              const active =
                stored &&
                stored.protectionEnabled !== false &&
                stored.forumTextGuardEnabled !== false;
              applyEnabledState(active);
            }
          );
        });
      }
    } else {
      applyEnabledState(true);
    }
  }

  globalThis.__ChildSafeForumGuardTest = {
    deobfuscateForumText,
    scoreForumText,
    isAllowedForumHost,
    isGeneralCommunityHost,
    shouldEscalateForumPage,
    scanCommentElements,
    removeAllBlurs,
    BLUR_CLASS,
    BADGE_ATTR,
    ESCALATE_SEXUAL_THRESHOLD,
    GENERAL_COMMUNITY_ALLOWLIST,
  };

  if (typeof window !== "undefined" && typeof document !== "undefined") {
    bootstrap();
  }
})();
