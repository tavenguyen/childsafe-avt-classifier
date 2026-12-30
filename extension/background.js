/**
 * ChildSafe AVT Guard - Background Service Worker (MV3)
 *
 * Centralizes all outbound fetch() calls, enforces SEC-5 message sender
 * verification and backend URL allowlisting, runs Layer-2 hostname URL checks
 * on webNavigation.onCommitted, and dispatches early /video/prepare requests.
 */

const DEFAULT_BACKEND_URL =
  "https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run";
const URL_CACHE_TTL_MS = 60 * 60 * 1000; // 60 min
const URL_CACHE_MAX_ENTRIES = 500;
const URL_CACHE_PREFIX = "url_check:";
const STATIC_RULESET_ID = "childsafe_static_blocklist";
const SAFESEARCH_RULESET_ID = "childsafe_safesearch";
const MANAGED_RULESET_IDS = Object.freeze([STATIC_RULESET_ID, SAFESEARCH_RULESET_ID]);
const OFFLINE_LONGTAIL_PATH = "rules/blocklist_longtail.txt";
const POPUNDER_BLOCK_TTL_MS = 5_000; // 5 s popunder correlation window
const PREPAINT_IMAGE_FETCH_TIMEOUT_MS = 1_200;
const PREPAINT_IMAGE_MAX_BYTES = 2 * 1024 * 1024;
const PREPAINT_IMAGE_MAX_COUNT = 5;
const FALLBACK_UNBLUR_YIELD_MS = 60;

const TRUSTED_SKIP_DOMAINS = Object.freeze([
  "github.com",
  "githubusercontent.com",
  "google.com",
  "googleapis.com",
  "youtube.com",
  "wikipedia.org",
  "microsoft.com",
  "apple.com",
  "mozilla.org",
  "stackoverflow.com",
  "openai.com",
  "anthropic.com",
  "cloudflare.com",
]);

const TIMEOUT_MS = Object.freeze({
  WAKING_UP: 15_000,
  COLD_START: 15_000,
  STEADY_STATE: 12_000,
  URL_CHECK: 3_000,
  READY: 5_000,
  CAPTIONS: 4_000,
});

const MAX_RETRIES = 2;
const BASE_BACKOFF_MS = 250;
const YOUTUBE_VIDEO_ID_RE = /^[A-Za-z0-9_-]{11}$/;
const RFC1035_HOSTNAME_RE =
  /^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/;

const ALLOWED_MESSAGE_TYPES = new Set([
  "GET_READY",
  "PREPARE_VIDEO",
  "INFER_AV",
  "INFER_TRANSCRIPT",
  "RESET_SESSION",
  "GET_VIDEO_STATUS",
  "GET_VIDEO_CAPTIONS",
  "ABORT_TAB",
  "BLOCK_ADULT_PAGE",
  "ESCALATE_VISUAL_SCAN",
  "MUTE_CURRENT_TAB",
  "INFER_TEXT_BATCH",
  "ESCALATE_MEDIA_BATCH",
  "GET_TAB_DIAGNOSTIC",
  "START_TAB_CAPTURE",
  "STOP_TAB_CAPTURE",
  "GET_TAB_CAPTURE_STATUS",
  "OFFSCREEN_HEARTBEAT",
  "TAB_CAPTURE_HARD_BLOCK",
  "TAB_CAPTURE_DRM_DETECTED",
  "TAB_CAPTURE_HUD_TELEMETRY",
  "GET_WEB_HUD_LAST",
]);

const MEDIA_URL_CACHE_MAX_ENTRIES = 1000;
const MEDIA_URL_CACHE_TTL_MS = 30 * 60 * 1000;
const MEDIA_BATCH_MAX_ITEMS = 5;
/** @type {Map<string, { prob: number, expiresAt: number }>} */
const mediaUrlScoreCache = new Map();

async function hashMediaUrl(rawUrl) {
  const input = String(rawUrl || "");
  if (
    typeof crypto !== "undefined" &&
    crypto.subtle &&
    typeof crypto.subtle.digest === "function" &&
    typeof TextEncoder === "function"
  ) {
    try {
      const data = new TextEncoder().encode(input);
      const buf = await crypto.subtle.digest("SHA-256", data);
      const bytes = new Uint8Array(buf);
      let hex = "";
      for (let i = 0; i < 8 && i < bytes.length; i++) {
        hex += bytes[i].toString(16).padStart(2, "0");
      }
      return hex;
    } catch {
      // Fall through to deterministic FNV-1a fallback.
    }
  }
  let h = 2166136261;
  for (let i = 0; i < input.length; i++) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0).toString(16).padStart(8, "0");
}

function getMediaUrlCacheEntry(hash) {
  const entry = mediaUrlScoreCache.get(hash);
  if (!entry) return null;
  if (entry.expiresAt <= Date.now()) {
    mediaUrlScoreCache.delete(hash);
    return null;
  }
  return entry.prob;
}

function setMediaUrlCacheEntry(hash, prob) {
  if (!hash || typeof prob !== "number" || !Number.isFinite(prob)) return;
  if (mediaUrlScoreCache.has(hash)) {
    mediaUrlScoreCache.delete(hash);
  } else if (mediaUrlScoreCache.size >= MEDIA_URL_CACHE_MAX_ENTRIES) {
    const oldest = mediaUrlScoreCache.keys().next().value;
    if (oldest !== undefined) mediaUrlScoreCache.delete(oldest);
  }
  mediaUrlScoreCache.set(hash, {
    prob,
    expiresAt: Date.now() + MEDIA_URL_CACHE_TTL_MS,
  });
}

const TEXT_BATCH_TIMEOUT_MS = 4_000;
const TEXT_BATCH_MAX_ITEMS = 16;
const TEXT_BATCH_MAX_LEN = 280;

const GENERAL_COMMUNITY_HOSTS_BG = new Set([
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

const PRIVATE_FORUM_HOST_DENYLIST_BG = new Set([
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

const VISUAL_HOST_CACHE_KEY = "visualHostCache";
const VISUAL_HOST_CACHE_TTL_MS = 24 * 60 * 60 * 1000; // 24 hours
const VISUAL_HOST_CACHE_MAX_ENTRIES = 500;
const VISUAL_DNR_RULE_ID_START = 50000;
const VISUAL_DNR_RULE_ID_MAX = 50499;
const VISUAL_DNR_HOST_RE = /^[a-z0-9.-]+$/;
const VISUAL_SAFE_HOST_CACHE_KEY = "visualSafeHostCache";
const VISUAL_SAFE_HOST_CACHE_TTL_MS = 24 * 60 * 60 * 1000; // 24 hours
const VISUAL_SAFE_HOST_CACHE_MAX_ENTRIES = 500;
const VISUAL_SAFE_MAX_TILE_NSFW = 0.35;
const VISUAL_SCAN_COOLDOWN_MS = 10_000;
const MAX_VISUAL_SCANS_PER_PAGE = 2;
const PLAYER_WATCH_COOLDOWN_MS = 2_000;
const MAX_PLAYER_WATCH_SCANS_PER_HOUR = 120;
const PLAYER_WATCH_HOUR_MS = 60 * 60 * 1000;
const PLAYER_WATCH_AUDIBLE_WAKE_MS = 5_000;
const PLAYER_WATCH_BURST_FRAMES = 3;
const VISUAL_BURST_FRAMES = 4;
const VISUAL_BURST_INTERVAL_MS = 550;
const VISUAL_MAX_PAYLOAD_BYTES = 200 * 1024;
const VISUAL_TILE_SIZE = 224;
const VISUAL_JPEG_QUALITY = 0.65;
const VISUAL_JPEG_FALLBACK_QUALITY = 0.50;
const VISUAL_CAPTURE_QUALITY = 72;
const VISUAL_HIGH_CONF_TILE_THRESHOLD = 0.88;
const VISUAL_INFER_TIMEOUT_MS = 8_000;

const SAFE_HOST_ALLOWLIST_BG = new Set([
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

const SAFE_TLD_SUFFIXES_BG = [".edu", ".edu.vn", ".gov", ".gov.vn"];

const SENSITIVE_PATH_SEGMENTS_BG = new Set([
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

/** @type {Map<number, Set<AbortController>>} */
const tabControllers = new Map();

/** @type {Map<number, string>} */
const tabSessionIds = new Map();

/** @type {Map<number, string>} */
const tabVideoIds = new Map();

/** @type {Map<number, number>} */
const recentlyBlockedTabs = new Map();

/**
 * Active Layer 4 visual scans keyed by tabId for anti-tab-switch cancellation (P2-W1).
 * @type {Map<number, { abortToken: number, expectedUrl: string, windowId: number, cancelled: boolean, abortController: AbortController }>}
 */
const activeVisualScans = new Map();

/**
 * Active Phase E2 media batch scans keyed by tabId (supports concurrent batches without clobbering activeVisualScans).
 * @type {Map<number, Set<{ abortToken: number, expectedUrl: string, windowId: number | undefined, cancelled: boolean, abortController: AbortController }>>}
 */
const activeMediaScans = new Map();

/**
 * Per-tab visual scan rate-limit state (cooldown tracked per mode while capping total per page).
 * @type {Map<number, { url: string, count: number, lastAtByMode: { static_tiles: number, video_burst: number } }>}
 */
const visualScanStats = new Map();

/**
 * Per-tab continuous player_watch rate-limit state (separate from static_tiles cap).
 * @type {Map<number, { windowStartAt: number, count: number, lastAt: number }>}
 */
const playerWatchStats = new Map();

/**
 * Timestamp when each tab first became continuously audible (PB-W4).
 * @type {Map<number, number>}
 */
const tabAudibleSince = new Map();

/**
 * Tabs muted automatically by ChildSafe so they can be auto-unmuted on safe navigation (RB-3).
 * @type {Set<number>}
 */
const mutedByChildSafeTabs = new Set();

/**
 * URL for which ChildSafe muted each tab (RB-3).
 * @type {Map<number, string>}
 */
const mutedUrlByTab = new Map();

/**
 * Distinct blocked URLs per host for player_watch score===0 escalation (PB-W2).
 * @type {Map<string, Set<string>>}
 */
const visualBlockedUrlsByHost = new Map();

/**
 * In-memory mirror of visualHostCache for < 1 ms webNavigation.onCommitted lookup.
 * @type {Record<string, number>}
 */
let visualHostCacheMemory = Object.create(null);
let visualHostCacheHydrated = false;
/** @type {Promise<void> | null} */
let visualHostCacheReady = null;
/**
 * In-memory mirror of visualSafeHostCache for < 1 ms static_tiles skip lookup.
 * @type {Record<string, number>}
 */
let visualSafeHostCacheMemory = Object.create(null);
let visualSafeHostCacheHydrated = false;
/** @type {Promise<void> | null} */
let visualSafeHostCacheReady = null;
/**
 * In-memory URL check cache (bounded to URL_CACHE_MAX_ENTRIES) checked before chrome.storage.session.
 * @type {Map<string, { blocked: boolean, category: string | null, expiresAt: number }>}
 */
const urlCheckMemoryCache = new Map();
let settingsHydrated = false;
/** @type {Promise<void> | null} */
let settingsReady = null;
let protectionEnabledMemory = true;
let visualLayer4EnabledMemory = true;
let demoHudEnabledMemory = false;
let demoHudStorageTouched = false;
let visualScanTokenSeq = 0;

const LAST_WEB_HUD_MAX_TABS = 50;
/** @type {Map<number, Record<string, any>>} */
const lastWebHudByTabId = new Map();

function safeHostnameFromUrl(rawUrl) {
  if (typeof rawUrl !== "string" || !rawUrl) return "";
  try {
    return new URL(rawUrl).hostname.toLowerCase();
  } catch {
    return "";
  }
}

function recordLastWebHud(tabId, payload) {
  if (!Number.isInteger(tabId) || tabId < 0) return;
  if (lastWebHudByTabId.has(tabId)) {
    lastWebHudByTabId.delete(tabId);
  } else if (lastWebHudByTabId.size >= LAST_WEB_HUD_MAX_TABS) {
    const oldest = lastWebHudByTabId.keys().next().value;
    if (oldest !== undefined) lastWebHudByTabId.delete(oldest);
  }
  lastWebHudByTabId.set(tabId, payload);
}

/**
 * Best-effort telemetry push to extension/ui/web_hud.js on non-YouTube tabs.
 * Zero-overhead no-op when demoHudEnabled is false.
 * @param {number | undefined} tabId
 * @param {Record<string, any>} payload
 */
function emitWebHudUpdate(tabId, payload) {
  if (!demoHudEnabledMemory) return;
  if (!Number.isInteger(tabId) || tabId < 0) return;
  if (!payload || typeof payload !== "object") return;
  recordLastWebHud(tabId, payload);
  if (
    !globalThis.chrome ||
    !chrome.tabs ||
    typeof chrome.tabs.sendMessage !== "function"
  ) {
    return;
  }
  try {
    const maybePromise = chrome.tabs.sendMessage(
      tabId,
      {
        type: "CHILDSAFE_WEB_HUD_UPDATE",
        payload,
      },
      { frameId: 0 }
    );
    if (maybePromise && typeof maybePromise.catch === "function") {
      maybePromise.catch(() => {});
    }
  } catch {
    // Ignore tabs without active receivers or unloaded scripts.
  }
}

/** @type {Promise<Set<string>> | null} */
let offlineLongtailPromise = null;

/**
 * Records a tab as blocked so immediate popunders spawned from it can be intercepted.
 * @param {number | undefined} tabId
 */
function markTabBlocked(tabId) {
  if (typeof tabId !== "number" || tabId < 0) return;
  recentlyBlockedTabs.set(tabId, Date.now());
}

/**
 * Checks whether a tab was blocked within POPUNDER_BLOCK_TTL_MS.
 * @param {number | undefined} tabId
 * @returns {boolean}
 */
function isTabRecentlyBlocked(tabId) {
  if (typeof tabId !== "number" || tabId < 0) return false;
  const blockedAt = recentlyBlockedTabs.get(tabId);
  if (typeof blockedAt !== "number") return false;
  if (Date.now() - blockedAt > POPUNDER_BLOCK_TTL_MS) {
    recentlyBlockedTabs.delete(tabId);
    return false;
  }
  return true;
}

/**
 * Redirects a tab to the extension's blocked.html page.
 * @param {number} tabId
 * @param {string} hostname
 * @param {string} category
 */
async function redirectTabToBlocked(tabId, hostname, category, currentUrl = "") {
  if (typeof tabId !== "number" || tabId < 0) return;
  const redirectUrl =
    chrome.runtime.getURL("blocked.html") +
    "?domain=" +
    encodeURIComponent(hostname || "unknown") +
    "&category=" +
    encodeURIComponent(category || "unsafe");
  try {
    mutedByChildSafeTabs.add(tabId);
    if (typeof currentUrl === "string" && currentUrl) {
      mutedUrlByTab.set(tabId, normalizeUrlForHostBlockKey(currentUrl));
    }
    await chrome.tabs.update(tabId, { muted: true, url: redirectUrl });
    persistMutedUrlsToSession().catch(() => {});
  } catch {
    // Tab may already be closed.
  }
}

/**
 * Lazily loads rules/blocklist_longtail.txt once into a lowercase Set in RAM.
 * Gracefully falls back to an empty Set if the file is missing or unreadable.
 * @returns {Promise<Set<string>>}
 */
function loadOfflineLongtailSet() {
  if (!offlineLongtailPromise) {
    offlineLongtailPromise = (async () => {
      const domainSet = new Set();
      try {
        const res = await fetch(chrome.runtime.getURL(OFFLINE_LONGTAIL_PATH));
        if (!res.ok) return domainSet;
        const text = await res.text();
        const lines = text.split(/\r?\n/);
        for (let i = 0; i < lines.length; i++) {
          const line = lines[i].trim().toLowerCase();
          if (!line || line.startsWith("#")) continue;
          domainSet.add(line);
        }
      } catch {
        // File missing or unavailable; fall back to remote URL check.
      }
      return domainSet;
    })();
  }
  return offlineLongtailPromise;
}

/**
 * Suffix-matches a normalized hostname against the offline long-tail Set.
 * Example: "a.b.example.com" checks "a.b.example.com", "b.example.com", "example.com".
 * @param {string} hostname
 * @param {Set<string>} domainSet
 * @returns {boolean}
 */
function matchesOfflineLongtail(hostname, domainSet) {
  if (!hostname || !domainSet || domainSet.size === 0) return false;
  let candidate = hostname.toLowerCase();
  while (candidate) {
    if (domainSet.has(candidate)) return true;
    const dotIdx = candidate.indexOf(".");
    if (dotIdx === -1) break;
    candidate = candidate.slice(dotIdx + 1);
  }
  return false;
}

/**
 * Validates and normalizes the configured Backend URL (SEC-5).
 * Allows only:
 *   - https://*.modal.run
 *   - https://*.trycloudflare.com
 *   - http://localhost[:port]
 *   - http://127.0.0.1[:port]
 *
 * @param {string} rawUrl
 * @returns {string | null} Normalized origin without trailing slash, or null.
 */
function validateBackendUrl(rawUrl) {
  if (typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;

  let parsed;
  try {
    parsed = new URL(trimmed);
  } catch {
    return null;
  }

  if (parsed.username || parsed.password) return null;
  if (parsed.search || parsed.hash) return null;
  if (parsed.pathname && parsed.pathname !== "/") return null;

  const hostname = parsed.hostname.toLowerCase();
  const isHttpsAllowed =
    parsed.protocol === "https:" &&
    (hostname.endsWith(".modal.run") || hostname.endsWith(".trycloudflare.com"));
  const isLocalHttpAllowed =
    parsed.protocol === "http:" &&
    (hostname === "localhost" || hostname === "127.0.0.1");

  if (!isHttpsAllowed && !isLocalHttpAllowed) {
    return null;
  }

  return parsed.origin;
}

/**
 * Checks if a hostname is an IP literal (IPv4 or IPv6) or local/internal domain.
 * @param {string} hostname
 * @returns {boolean}
 */
function isSkippableHostname(hostname) {
  if (!hostname) return true;
  const lower = hostname.toLowerCase();

  if (lower === "localhost" || lower.endsWith(".localhost")) return true;
  if (
    lower.endsWith(".local") ||
    lower.endsWith(".internal") ||
    lower.endsWith(".lan")
  ) {
    return true;
  }

  for (const trustedDomain of TRUSTED_SKIP_DOMAINS) {
    if (lower === trustedDomain || lower.endsWith(`.${trustedDomain}`)) {
      return true;
    }
  }

  // IPv4 literal check
  if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(lower)) return true;
  // IPv6 literal check
  if (lower.includes(":") || lower.startsWith("[")) return true;

  return !RFC1035_HOSTNAME_RE.test(lower);
}

/**
 * Generates an ephemeral UUIDv4 for a tab session.
 * @returns {string}
 */
function generateUuidV4() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/**
 * Reads extension settings from chrome.storage.local safely.
 * @returns {Promise<{backendUrl: string, demoAccessCode: string, demoHudEnabled: boolean, beepMode: string, protectionEnabled: boolean, visualLayer4Enabled: boolean, forumTextGuardEnabled: boolean}>}
 */
async function getSettings() {
  const stored = await chrome.storage.local.get({
    backendUrl: DEFAULT_BACKEND_URL,
    demoAccessCode: "",
    demoHudEnabled: false,
    beepMode: "beep",
    protectionEnabled: true,
    visualLayer4Enabled: true,
    forumTextGuardEnabled: true,
  });

  const validUrl = validateBackendUrl(stored.backendUrl) || DEFAULT_BACKEND_URL;
  const demoAccessCode =
    typeof stored.demoAccessCode === "string"
      ? stored.demoAccessCode.trim()
      : "";

  return {
    backendUrl: validUrl,
    demoAccessCode,
    demoHudEnabled: Boolean(stored.demoHudEnabled),
    beepMode: stored.beepMode === "silent_mute" ? "silent_mute" : "beep",
    protectionEnabled: stored.protectionEnabled !== false,
    visualLayer4Enabled: stored.visualLayer4Enabled !== false,
    forumTextGuardEnabled: stored.forumTextGuardEnabled !== false,
  };
}

function clampVisualScore(raw) {
  const num = typeof raw === "number" && Number.isFinite(raw) ? raw : 0;
  return Math.max(0, Math.min(10, Math.trunc(num)));
}

function safeDecodeURIComponentBg(value) {
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

function isPrivateOrLocalHostBg(rawHostname) {
  const hostname = String(rawHostname || "")
    .trim()
    .toLowerCase()
    .replace(/\.+$/, "");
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
  if (hostname.includes("[") || hostname.includes(":")) return true;
  if (!hostname.includes(".")) return true;

  const parts = hostname.split(".");
  if (
    parts.length >= 2 &&
    parts.length <= 4 &&
    parts.every((p) => /^(?:0x[0-9a-f]+|\d+)$/i.test(p))
  ) {
    if (parts.length < 4 || parts.some((p) => /^0x/i.test(p))) return true;
    const a = Number(parts[0]);
    const b = Number(parts[1]);
    if (a === 0) return true;
    if (a === 127) return true;
    if (a === 10) return true;
    if (a === 100 && b >= 64 && b <= 127) return true;
    if (a === 172 && b >= 16 && b <= 31) return true;
    if (a === 192 && b === 168) return true;
    if (a === 169 && b === 254) return true;
  }
  return false;
}

function isSafeHostBg(rawHostname) {
  const hostname = String(rawHostname || "")
    .trim()
    .toLowerCase()
    .replace(/\.+$/, "");
  if (!hostname) return false;
  if (SAFE_HOST_ALLOWLIST_BG.has(hostname)) return true;
  for (let i = 0; i < SAFE_TLD_SUFFIXES_BG.length; i++) {
    if (hostname.endsWith(SAFE_TLD_SUFFIXES_BG[i])) return true;
  }
  for (const allowed of SAFE_HOST_ALLOWLIST_BG) {
    if (hostname.endsWith("." + allowed)) return true;
  }
  return false;
}

function isFastSafeHost(rawHostname) {
  return isSafeHostBg(rawHostname);
}

function isLocalHelperUrl(rawUrl) {
  if (typeof rawUrl !== "string" || !rawUrl) return false;
  try {
    const parsed = new URL(rawUrl);
    const host = parsed.hostname.toLowerCase();
    return (
      parsed.protocol === "http:" &&
      (host === "127.0.0.1" || host === "localhost") &&
      parsed.port !== ""
    );
  } catch {
    return false;
  }
}

function isLocalHelperBackendUrl(backendUrl) {
  if (typeof backendUrl !== "string" || !backendUrl) return false;
  try {
    const parsed = new URL(backendUrl);
    const host = parsed.hostname.toLowerCase();
    return parsed.protocol === "http:" && (host === "127.0.0.1" || host === "localhost");
  } catch {
    return false;
  }
}

function hasSensitivePathSegmentBg(pathname, hash) {
  const checkPart = (raw) => {
    if (typeof raw !== "string" || !raw) return false;
    const decoded = safeDecodeURIComponentBg(raw);
    const noQuery = decoded.split("?")[0];
    const segments = noQuery.split("/");
    for (let i = 0; i < segments.length; i++) {
      const seg = segments[i].trim().toLowerCase();
      if (seg && SENSITIVE_PATH_SEGMENTS_BG.has(seg)) return true;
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
    const trimmed = hash.startsWith("#") ? hash.slice(1) : hash;
    if (checkPart(trimmed)) return true;
  }
  return false;
}

/**
 * Defense-in-depth URL-level Never-Capture Privacy Gate inside the Service Worker.
 * @param {string} rawUrl
 * @returns {boolean}
 */
function isSensitiveUrlForCaptureBg(rawUrl) {
  if (typeof rawUrl !== "string" || !rawUrl) return true;
  let parsed;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return true;
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return true;
  const hostname = parsed.hostname.toLowerCase().replace(/\.+$/, "");
  if (isPrivateOrLocalHostBg(hostname)) return true;
  if (isSafeHostBg(hostname)) return true;
  if (hasSensitivePathSegmentBg(parsed.pathname, parsed.hash)) return true;
  return false;
}

const MUTED_URLS_SESSION_KEY = "mutedUrlByTabSession";
const VISUAL_BLOCKED_URLS_MAX_HOSTS = 500;
let mutedStateHydrated = false;
let mutedStateReady = null;

async function syncMutedUrlsFromSession() {
  if (
    typeof chrome === "undefined" ||
    !chrome.storage ||
    !chrome.storage.session ||
    typeof chrome.storage.session.get !== "function"
  ) {
    mutedStateHydrated = true;
    return;
  }
  try {
    const stored = await chrome.storage.session.get({ [MUTED_URLS_SESSION_KEY]: {} });
    const raw = stored && stored[MUTED_URLS_SESSION_KEY];
    if (raw && typeof raw === "object") {
      for (const [k, v] of Object.entries(raw)) {
        const id = Number(k);
        if (Number.isInteger(id) && id >= 0 && typeof v === "string") {
          mutedByChildSafeTabs.add(id);
          mutedUrlByTab.set(id, v);
        }
      }
    }
  } catch {
    // Ignore session storage errors.
  } finally {
    mutedStateHydrated = true;
  }
}

async function persistMutedUrlsToSession() {
  if (
    typeof chrome === "undefined" ||
    !chrome.storage ||
    !chrome.storage.session ||
    typeof chrome.storage.session.set !== "function"
  ) {
    return;
  }
  const obj = {};
  for (const id of mutedByChildSafeTabs) {
    obj[String(id)] = mutedUrlByTab.get(id) || "";
  }
  try {
    await chrome.storage.session.set({ [MUTED_URLS_SESSION_KEY]: obj });
  } catch {
    // Ignore session storage errors.
  }
}

function normalizeUrlForHostBlockKey(rawUrl) {
  try {
    const u = new URL(rawUrl);
    return u.origin + u.pathname + u.search;
  } catch {
    return String(rawUrl || "").split("#")[0];
  }
}

async function muteTabByChildSafe(tabId, url) {
  if (typeof tabId !== "number" || tabId < 0) return;
  mutedByChildSafeTabs.add(tabId);
  if (typeof url === "string" && url) {
    mutedUrlByTab.set(tabId, normalizeUrlForHostBlockKey(url));
  }
  if (chrome.tabs && typeof chrome.tabs.update === "function") {
    try {
      await chrome.tabs.update(tabId, { muted: true });
    } catch {
      // Tab may already be closed.
    }
  }
  await persistMutedUrlsToSession();
}

async function unmuteTabIfChildSafeMuted(tabId) {
  if (typeof tabId !== "number" || tabId < 0) return;
  if (!mutedByChildSafeTabs.has(tabId)) return;
  mutedByChildSafeTabs.delete(tabId);
  mutedUrlByTab.delete(tabId);
  await persistMutedUrlsToSession();
  if (chrome.tabs && typeof chrome.tabs.update === "function") {
    try {
      await chrome.tabs.update(tabId, { muted: false });
    } catch {
      // Tab may already be closed.
    }
  }
}

async function unmuteAllChildSafeMutedTabs() {
  if (!mutedStateHydrated) {
    await syncMutedUrlsFromSession();
  }
  const ids = Array.from(mutedByChildSafeTabs);
  for (let i = 0; i < ids.length; i++) {
    await unmuteTabIfChildSafeMuted(ids[i]);
  }
}

/**
 * Encodes visual frame request metadata into a base64url JSON string for X-ChildSafe-Meta.
 * @param {{ mode: string, score: number, wake_if_audible?: boolean }} meta
 * @returns {string}
 */
function encodeVisualMetaHeader(meta) {
  const mode = meta && meta.mode === "video_burst" ? "video_burst" : "static_tiles";
  const obj = {
    mode,
    score: clampVisualScore(meta && meta.score),
  };
  if (meta && meta.wake_if_audible === true) {
    obj.wake_if_audible = true;
  }
  const payload = JSON.stringify(obj);
  const bytes = new TextEncoder().encode(payload);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  const b64 =
    typeof btoa === "function"
      ? btoa(binary)
      : Buffer.from(bytes).toString("base64");
  return b64.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/**
 * Packs JPEG frames into the Plan P1 binary batch format:
 *   [u8 count][count * (u32_be len + jpeg)]
 *
 * @param {Uint8Array[]} jpegUint8Arrays
 * @returns {Uint8Array}
 */
function packVisualBinaryBatch(jpegUint8Arrays) {
  if (!Array.isArray(jpegUint8Arrays)) {
    throw new TypeError("jpegUint8Arrays must be an array");
  }
  const count = jpegUint8Arrays.length;
  if (count > 255) {
    throw new RangeError("Binary batch frame count exceeds uint8 max (255)");
  }

  let totalBytes = 1;
  for (let i = 0; i < count; i++) {
    const frame = jpegUint8Arrays[i];
    if (!(frame instanceof Uint8Array)) {
      throw new TypeError(`Frame ${i} must be a Uint8Array`);
    }
    totalBytes += 4 + frame.byteLength;
  }

  const out = new Uint8Array(totalBytes);
  const view = new DataView(out.buffer, out.byteOffset, out.byteLength);
  out[0] = count;
  let offset = 1;
  for (let i = 0; i < count; i++) {
    const frame = jpegUint8Arrays[i];
    view.setUint32(offset, frame.byteLength, false); // big-endian
    offset += 4;
    out.set(frame, offset);
    offset += frame.byteLength;
  }
  return out;
}

/**
 * Zeros out and clears an array of Uint8Array frame buffers in RAM.
 * @param {Uint8Array[]} frames
 */
function clearFrameBuffers(frames) {
  if (!Array.isArray(frames)) return;
  for (let i = 0; i < frames.length; i++) {
    const buf = frames[i];
    if (buf instanceof Uint8Array) {
      buf.fill(0);
    }
  }
  frames.length = 0;
}

/**
 * Cancels a single scanState (marks cancelled, aborts in-flight fetch, removes from map).
 * @param {number} tabId
 * @param {{ cancelled: boolean, abortController?: AbortController }} scanState
 */
function cancelScanState(tabId, scanState) {
  if (!scanState) return;
  scanState.cancelled = true;
  if (scanState.abortController && typeof scanState.abortController.abort === "function") {
    try {
      scanState.abortController.abort("scan_cancelled");
    } catch {
      // Ignore abort errors.
    }
  }
  if (activeVisualScans.get(tabId) === scanState) {
    activeVisualScans.delete(tabId);
  }
  const mediaSet = activeMediaScans.get(tabId);
  if (mediaSet && mediaSet.has(scanState)) {
    mediaSet.delete(scanState);
    if (mediaSet.size === 0) activeMediaScans.delete(tabId);
  }
}

/**
 * Cancels an active visual scan and all active media batch scans for a specific tab.
 * @param {number} tabId
 */
function cancelVisualScan(tabId) {
  const active = activeVisualScans.get(tabId);
  if (active) {
    cancelScanState(tabId, active);
  }
  const mediaSet = activeMediaScans.get(tabId);
  if (mediaSet) {
    for (const s of Array.from(mediaSet)) {
      cancelScanState(tabId, s);
    }
  }
}

/**
 * Cancels all active visual and media scans except optionally one tabId.
 * @param {number} [keepTabId]
 */
function cancelAllVisualScans(keepTabId) {
  for (const [tabId, active] of activeVisualScans.entries()) {
    if (typeof keepTabId === "number" && tabId === keepTabId) continue;
    cancelScanState(tabId, active);
  }
  for (const [tabId, mediaSet] of activeMediaScans.entries()) {
    if (typeof keepTabId === "number" && tabId === keepTabId) continue;
    for (const s of Array.from(mediaSet)) {
      cancelScanState(tabId, s);
    }
  }
}

async function reencodeFramesAtQuality(sourceFrames, quality) {
  const reencoded = await Promise.all(
    sourceFrames.map(async (bytes) => {
      if (!(bytes instanceof Uint8Array) || bytes.byteLength === 0) return null;
      let bmp = null;
      try {
        bmp = await createImageBitmap(new Blob([bytes], { type: "image/jpeg" }));
        if (!bmp || bmp.width <= 0 || bmp.height <= 0) return null;
        return await cropBitmapToJpegBytes(bmp, 0, 0, bmp.width, bmp.height, quality);
      } catch {
        return null;
      } finally {
        if (bmp && typeof bmp.close === "function") bmp.close();
      }
    })
  );
  return reencoded.filter((f) => f instanceof Uint8Array && f.byteLength > 0);
}

/**
 * Loads visualHostCache from chrome.storage.local into memory and prunes expired entries.
 */
async function syncVisualHostCacheFromStorage(options = {}) {
  const shouldSyncDnr = options.syncDnr !== false;
  try {
    const stored = await chrome.storage.local.get({ [VISUAL_HOST_CACHE_KEY]: {} });
    const raw = stored && stored[VISUAL_HOST_CACHE_KEY];
    const next = Object.create(null);
    const now = Date.now();
    if (raw && typeof raw === "object") {
      for (const [domain, expiresAt] of Object.entries(raw)) {
        if (typeof expiresAt === "number" && expiresAt > now) {
          next[domain.toLowerCase()] = expiresAt;
        }
      }
    }
    visualHostCacheMemory = next;
  } catch {
    visualHostCacheMemory = Object.create(null);
  } finally {
    visualHostCacheHydrated = true;
  }
  if (shouldSyncDnr) {
    await syncVisualHostDynamicDnrRules();
  }
}

/**
 * Checks in-memory visualHostCache (< 1 ms) for a blocked hostname.
 * @param {string} hostname
 * @returns {boolean}
 */
function isHostInVisualCache(hostname) {
  if (!hostname) return false;
  const key = hostname.toLowerCase();
  const expiresAt = visualHostCacheMemory[key];
  if (typeof expiresAt !== "number") return false;
  if (expiresAt <= Date.now()) {
    delete visualHostCacheMemory[key];
    return false;
  }
  return true;
}

/**
 * Cache poisoning guard (P2-W5): determines if a HARD_BLOCK verdict is high-confidence
 * enough to persist the entire domain in visualHostCache for 24h.
 *
 * @param {{ score?: number, mode?: string, tileScores?: number[], highConfidenceTiles?: number }} info
 * @returns {boolean}
 */
function shouldPersistVisualBlock(info) {
  if (!info || typeof info !== "object") return false;
  if (typeof info.score === "number" && info.score >= 1) return true;
  if (info.mode === "video_burst") return true;

  if (
    typeof info.highConfidenceTiles === "number" &&
    info.highConfidenceTiles >= 2
  ) {
    return true;
  }

  if (Array.isArray(info.tileScores)) {
    let highCount = 0;
    for (let i = 0; i < info.tileScores.length; i++) {
      if (
        typeof info.tileScores[i] === "number" &&
        info.tileScores[i] >= VISUAL_HIGH_CONF_TILE_THRESHOLD
      ) {
        highCount++;
      }
    }
    if (highCount >= 2) return true;
  }

  return false;
}

/**
 * Persists a domain into visualHostCache (TTL 24h, max 500 entries).
 * @param {string} hostname
 */
async function persistVisualBlockedHost(hostname) {
  const key = typeof hostname === "string" ? hostname.trim().toLowerCase() : "";
  if (!key) return;
  if (visualHostCacheReady) {
    await visualHostCacheReady;
  } else if (!visualHostCacheHydrated) {
    await syncVisualHostCacheFromStorage();
  }
  if (visualSafeHostCacheReady) {
    await visualSafeHostCacheReady;
  } else if (!visualSafeHostCacheHydrated) {
    await syncVisualSafeHostCacheFromStorage();
  }
  const now = Date.now();
  const expiresAt = now + VISUAL_HOST_CACHE_TTL_MS;

  const next = Object.create(null);
  for (const [domain, exp] of Object.entries(visualHostCacheMemory)) {
    if (typeof exp === "number" && exp > now) {
      next[domain] = exp;
    }
  }
  next[key] = expiresAt;

  // Enforce max entries by dropping earliest-expiring domains.
  const entries = Object.entries(next);
  if (entries.length > VISUAL_HOST_CACHE_MAX_ENTRIES) {
    entries.sort((a, b) => a[1] - b[1]);
    const trimCount = entries.length - VISUAL_HOST_CACHE_MAX_ENTRIES;
    for (let i = 0; i < trimCount; i++) {
      delete next[entries[i][0]];
    }
  }

  visualHostCacheMemory = next;
  const storagePatch = { [VISUAL_HOST_CACHE_KEY]: { ...next } };
  if (visualSafeHostCacheReady) {
    await visualSafeHostCacheReady;
  } else if (!visualSafeHostCacheHydrated) {
    await syncVisualSafeHostCacheFromStorage();
  }
  if (Object.prototype.hasOwnProperty.call(visualSafeHostCacheMemory, key)) {
    delete visualSafeHostCacheMemory[key];
    storagePatch[VISUAL_SAFE_HOST_CACHE_KEY] = { ...visualSafeHostCacheMemory };
  }
  try {
    await chrome.storage.local.set(storagePatch);
  } catch {
    // Ignore storage quota errors.
  }
  await syncVisualHostDynamicDnrRules();
}

/**
 * Loads visualSafeHostCache from chrome.storage.local into memory and prunes expired entries.
 */
async function syncVisualSafeHostCacheFromStorage() {
  try {
    const stored = await chrome.storage.local.get({ [VISUAL_SAFE_HOST_CACHE_KEY]: {} });
    const raw = stored && stored[VISUAL_SAFE_HOST_CACHE_KEY];
    const next = Object.create(null);
    const now = Date.now();
    if (raw && typeof raw === "object") {
      for (const [domain, expiresAt] of Object.entries(raw)) {
        if (typeof expiresAt === "number" && expiresAt > now) {
          next[domain.toLowerCase()] = expiresAt;
        }
      }
    }
    visualSafeHostCacheMemory = next;
  } catch {
    visualSafeHostCacheMemory = Object.create(null);
  } finally {
    visualSafeHostCacheHydrated = true;
  }
}

/**
 * Checks in-memory visualSafeHostCache (< 1 ms) for a verified-safe hostname.
 * @param {string} hostname
 * @returns {boolean}
 */
function isHostInVisualSafeCache(hostname) {
  if (!hostname) return false;
  const key = hostname.toLowerCase();
  const expiresAt = visualSafeHostCacheMemory[key];
  if (typeof expiresAt !== "number") return false;
  if (expiresAt <= Date.now()) {
    delete visualSafeHostCacheMemory[key];
    return false;
  }
  return true;
}

/**
 * Persists a verified-safe domain into visualSafeHostCache (TTL 24h, max 500 entries).
 * @param {string} hostname
 */
async function persistVisualSafeHost(hostname) {
  const key = typeof hostname === "string" ? hostname.trim().toLowerCase() : "";
  if (!key) return;
  if (visualSafeHostCacheReady) {
    await visualSafeHostCacheReady;
  } else if (!visualSafeHostCacheHydrated) {
    await syncVisualSafeHostCacheFromStorage();
  }
  const now = Date.now();
  const expiresAt = now + VISUAL_SAFE_HOST_CACHE_TTL_MS;

  const next = Object.create(null);
  for (const [domain, exp] of Object.entries(visualSafeHostCacheMemory)) {
    if (typeof exp === "number" && exp > now) {
      next[domain] = exp;
    }
  }
  next[key] = expiresAt;

  const entries = Object.entries(next);
  if (entries.length > VISUAL_SAFE_HOST_CACHE_MAX_ENTRIES) {
    entries.sort((a, b) => a[1] - b[1]);
    const trimCount = entries.length - VISUAL_SAFE_HOST_CACHE_MAX_ENTRIES;
    for (let i = 0; i < trimCount; i++) {
      delete next[entries[i][0]];
    }
  }

  visualSafeHostCacheMemory = next;
  try {
    await chrome.storage.local.set({ [VISUAL_SAFE_HOST_CACHE_KEY]: { ...next } });
  } catch {
    // Ignore storage quota errors.
  }
}

/**
 * Verifies the target tab is still active in the expected window on the exact expected URL (P2-W1).
 * @param {number} tabId
 * @param {number} windowId
 * @param {string} expectedUrl
 * @param {{ cancelled: boolean }} scanState
 * @returns {Promise<boolean>}
 */
async function verifyActiveTabMatches(tabId, windowId, expectedUrl, scanState) {
  if (!scanState || scanState.cancelled) return false;
  try {
    const tab = await chrome.tabs.get(tabId);
    if (!tab) {
      scanState.cancelled = true;
      return false;
    }
    const ok =
      tab.active === true &&
      tab.windowId === windowId &&
      tab.url === expectedUrl;
    if (!ok) {
      scanState.cancelled = true;
    }
    return ok;
  } catch {
    scanState.cancelled = true;
    return false;
  }
}

/**
 * Crops a rectangle from an ImageBitmap onto a 224x224 OffscreenCanvas and encodes as JPEG Uint8Array.
 * @param {ImageBitmap} bitmap
 * @param {number} sx
 * @param {number} sy
 * @param {number} sw
 * @param {number} sh
 * @param {number} quality
 * @returns {Promise<Uint8Array>}
 */
async function cropBitmapToJpegBytes(bitmap, sx, sy, sw, sh, quality) {
  const clampedX = Math.max(0, Math.min(bitmap.width - 1, Math.floor(sx)));
  const clampedY = Math.max(0, Math.min(bitmap.height - 1, Math.floor(sy)));
  const clampedW = Math.max(1, Math.min(bitmap.width - clampedX, Math.round(sw)));
  const clampedH = Math.max(1, Math.min(bitmap.height - clampedY, Math.round(sh)));

  const canvas = new OffscreenCanvas(VISUAL_TILE_SIZE, VISUAL_TILE_SIZE);
  const ctx = canvas.getContext("2d");
  ctx.drawImage(
    bitmap,
    clampedX,
    clampedY,
    clampedW,
    clampedH,
    0,
    0,
    VISUAL_TILE_SIZE,
    VISUAL_TILE_SIZE
  );
  const blob = await canvas.convertToBlob({ type: "image/jpeg", quality });
  const arrayBuffer = await blob.arrayBuffer();
  return new Uint8Array(arrayBuffer);
}

/**
 * Converts a data URL into an ImageBitmap.
 * @param {string} dataUrl
 * @returns {Promise<ImageBitmap>}
 */
async function dataUrlToImageBitmap(dataUrl) {
  const res = await fetch(dataUrl);
  const blob = await res.blob();
  return createImageBitmap(blob);
}

/**
 * Encodes 1 full + 4 quadrant (2x2) tiles from a single captured data URL.
 * @param {string} dataUrl
 * @param {number} quality
 * @returns {Promise<Uint8Array[]>}
 */
async function encodeStaticTiles(dataUrl, quality) {
  const bitmap = await dataUrlToImageBitmap(dataUrl);
  try {
    const w = bitmap.width;
    const h = bitmap.height;
    const hw = Math.max(1, Math.floor(w / 2));
    const hh = Math.max(1, Math.floor(h / 2));

    // 1 full frame + 4 quadrants (2x2), encoded in parallel
    const regions = [
      [0, 0, w, h],
      [0, 0, hw, hh],
      [hw, 0, w - hw, hh],
      [0, hh, hw, h - hh],
      [hw, hh, w - hw, h - hh],
    ];
    return await Promise.all(
      regions.map(([sx, sy, sw, sh]) =>
        cropBitmapToJpegBytes(bitmap, sx, sy, sw, sh, quality)
      )
    );
  } finally {
    if (typeof bitmap.close === "function") {
      bitmap.close();
    }
  }
}

/**
 * Validates that a candidate image URL is http(s) and NOT targeting a private/local host (PA-W1).
 * @param {string} rawUrl
 * @returns {boolean}
 */
function isAllowedPublicImageUrl(rawUrl) {
  if (typeof rawUrl !== "string" || !rawUrl) return false;
  let parsed;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return false;
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
  return !isPrivateOrLocalHostBg(parsed.hostname);
}

/**
 * Fetches up to PREPAINT_IMAGE_MAX_COUNT public image URLs in parallel (no credentials/referrer,
 * <= 2 MB cap, 1200 ms timeout) and encodes them to 224x224 JPEG Uint8Array frames (PA-W1).
 * Rejects private/local hostnames BOTH before fetch AND on res.url after redirects.
 *
 * @param {string[]} imageUrls
 * @param {number} quality
 * @param {{ cancelled: boolean, abortController?: AbortController }} [scanState]
 * @returns {Promise<Uint8Array[]>}
 */
async function fetchAndEncodeImageUrls(imageUrls, quality, scanState) {
  if (!Array.isArray(imageUrls) || imageUrls.length === 0) return [];
  if (scanState && scanState.cancelled) return [];

  const uniqueUrls = [];
  const seen = new Set();
  for (let i = 0; i < imageUrls.length && uniqueUrls.length < PREPAINT_IMAGE_MAX_COUNT; i++) {
    const raw = typeof imageUrls[i] === "string" ? imageUrls[i].trim() : "";
    if (!raw || seen.has(raw)) continue;
    if (!isAllowedPublicImageUrl(raw)) continue;
    seen.add(raw);
    uniqueUrls.push(raw);
  }
  if (uniqueUrls.length === 0) return [];

  const fetchOne = async (targetUrl) => {
    if (scanState && scanState.cancelled) return null;
    const controller = new AbortController();
    const onScanAbort = () => {
      try {
        controller.abort("scan_cancelled");
      } catch {
        // Ignore abort errors.
      }
    };
    if (scanState && scanState.abortController && scanState.abortController.signal) {
      if (scanState.abortController.signal.aborted) return null;
      scanState.abortController.signal.addEventListener("abort", onScanAbort, { once: true });
    }
    const timer = setTimeout(() => {
      try {
        controller.abort("image_fetch_timeout");
      } catch {
        // Ignore abort errors.
      }
    }, PREPAINT_IMAGE_FETCH_TIMEOUT_MS);

    let bitmap = null;
    let res = null;
    const cancelAndAbort = (response, reason) => {
      try {
        if (response && response.body && typeof response.body.cancel === "function") {
          const cancelPromise = response.body.cancel(reason);
          if (cancelPromise && typeof cancelPromise.catch === "function") {
            cancelPromise.catch(() => {});
          }
        }
      } catch {
        // Ignore body cancel errors.
      }
      try {
        controller.abort(reason || "image_rejected");
      } catch {
        // Ignore abort errors.
      }
    };

    const readResponseBlobWithCap = async (response) => {
      if (response.body && typeof response.body.getReader === "function") {
        const reader = response.body.getReader();
        const chunks = [];
        let totalBytes = 0;
        try {
          while (true) {
            if (scanState && scanState.cancelled) {
              for (let i = 0; i < chunks.length; i++) chunks[i].fill(0);
              chunks.length = 0;
              try {
                const p = reader.cancel("scan_cancelled");
                if (p && typeof p.catch === "function") p.catch(() => {});
              } catch {
                // Ignore cancel errors.
              }
              cancelAndAbort(response, "scan_cancelled");
              return null;
            }
            const { done, value } = await reader.read();
            if (done) break;
            if (!value) continue;
            const chunk =
              value instanceof Uint8Array
                ? value
                : new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
            totalBytes += chunk.byteLength;
            if (totalBytes > PREPAINT_IMAGE_MAX_BYTES) {
              chunk.fill(0);
              for (let i = 0; i < chunks.length; i++) chunks[i].fill(0);
              chunks.length = 0;
              try {
                const p = reader.cancel("image_too_large");
                if (p && typeof p.catch === "function") p.catch(() => {});
              } catch {
                // Ignore cancel errors.
              }
              cancelAndAbort(response, "image_too_large");
              return null;
            }
            chunks.push(chunk);
          }
          if (totalBytes <= 0) return null;
          const mimeType =
            response.headers && typeof response.headers.get === "function"
              ? response.headers.get("content-type") || "image/jpeg"
              : "image/jpeg";
          return new Blob(chunks, { type: mimeType });
        } finally {
          for (let i = 0; i < chunks.length; i++) chunks[i].fill(0);
          chunks.length = 0;
          if (typeof reader.releaseLock === "function") {
            try {
              reader.releaseLock();
            } catch {
              // Ignore releaseLock errors.
            }
          }
        }
      }
      // Fallback for minimal mock responses without ReadableStream getReader().
      const fallbackBlob = await response.blob();
      if (!fallbackBlob || fallbackBlob.size <= 0 || fallbackBlob.size > PREPAINT_IMAGE_MAX_BYTES) {
        cancelAndAbort(response, "image_too_large");
        return null;
      }
      return fallbackBlob;
    };

    try {
      res = await fetch(targetUrl, {
        credentials: "omit",
        referrerPolicy: "no-referrer",
        cache: "force-cache",
        signal: controller.signal,
      });
      if (!res || !res.ok) {
        cancelAndAbort(res, "non_ok_response");
        return null;
      }

      // PA-W1: re-validate final URL after any HTTP redirect.
      const finalUrl = typeof res.url === "string" && res.url ? res.url : targetUrl;
      if (!isAllowedPublicImageUrl(finalUrl)) {
        cancelAndAbort(res, "redirect_blocked");
        return null;
      }

      if (res.headers && typeof res.headers.get === "function") {
        const lenHeader = res.headers.get("content-length");
        if (lenHeader) {
          const parsedLen = Number(lenHeader);
          if (Number.isFinite(parsedLen) && parsedLen > PREPAINT_IMAGE_MAX_BYTES) {
            cancelAndAbort(res, "content_length_too_large");
            return null;
          }
        }
      }

      const blob = await readResponseBlobWithCap(res);
      if (!blob) {
        return null;
      }

      if (scanState && scanState.cancelled) return null;
      bitmap = await createImageBitmap(blob);
      if (!bitmap || bitmap.width <= 0 || bitmap.height <= 0) {
        return null;
      }
      if (scanState && scanState.cancelled) return null;
      return await cropBitmapToJpegBytes(
        bitmap,
        0,
        0,
        bitmap.width,
        bitmap.height,
        quality
      );
    } catch {
      if (res) {
        cancelAndAbort(res, "image_fetch_error");
      }
      return null;
    } finally {
      clearTimeout(timer);
      if (scanState && scanState.abortController && scanState.abortController.signal) {
        scanState.abortController.signal.removeEventListener("abort", onScanAbort);
      }
      if (bitmap && typeof bitmap.close === "function") {
        bitmap.close();
      }
    }
  };

  const results = await Promise.all(uniqueUrls.map((u) => fetchOne(u)));
  const frames = [];
  for (let i = 0; i < results.length; i++) {
    const item = results[i];
    if (item instanceof Uint8Array && item.byteLength > 0) {
      frames.push(item);
    }
  }
  if (scanState && scanState.cancelled) {
    clearFrameBuffers(frames);
    return [];
  }
  return frames;
}

function normalizeClampedPlayerRect(rawRect, viewportWidth, viewportHeight) {
  if (
    !rawRect ||
    typeof rawRect !== "object" ||
    !Number.isFinite(rawRect.x) ||
    !Number.isFinite(rawRect.y) ||
    !Number.isFinite(rawRect.width) ||
    !Number.isFinite(rawRect.height) ||
    rawRect.width <= 0 ||
    rawRect.height <= 0 ||
    !Number.isFinite(viewportWidth) ||
    !Number.isFinite(viewportHeight) ||
    viewportWidth <= 0 ||
    viewportHeight <= 0
  ) {
    return null;
  }

  const left = Math.max(0, rawRect.x);
  const top = Math.max(0, rawRect.y);
  const right = Math.min(viewportWidth, rawRect.x + rawRect.width);
  const bottom = Math.min(viewportHeight, rawRect.y + rawRect.height);
  const width = right - left;
  const height = bottom - top;
  if (width <= 0 || height <= 0) return null;

  return { x: left, y: top, width, height };
}

/**
 * Encodes a DPI-scaled playerRect crop from a captured data URL.
 * @param {string} dataUrl
 * @param {{ x: number, y: number, width: number, height: number }} playerRect
 * @param {number} viewportWidth
 * @param {number} viewportHeight
 * @param {number} quality
 * @returns {Promise<Uint8Array>}
 */
async function encodePlayerRectCrop(
  dataUrl,
  playerRect,
  viewportWidth,
  viewportHeight,
  quality
) {
  const clamped = normalizeClampedPlayerRect(playerRect, viewportWidth, viewportHeight);
  if (!clamped) {
    throw new RangeError("Invalid playerRect or viewport dimensions");
  }
  const bitmap = await dataUrlToImageBitmap(dataUrl);
  try {
    const scaleX = bitmap.width / viewportWidth;
    const scaleY = bitmap.height / viewportHeight;

    const sx = clamped.x * scaleX;
    const sy = clamped.y * scaleY;
    const sw = clamped.width * scaleX;
    const sh = clamped.height * scaleY;
    return await cropBitmapToJpegBytes(bitmap, sx, sy, sw, sh, quality);
  } finally {
    if (typeof bitmap.close === "function") {
      bitmap.close();
    }
  }
}

/**
 * Cancellable sleep helper used between video burst captures.
 * @param {number} ms
 * @param {{ cancelled: boolean }} scanState
 */
async function sleepForScan(ms, scanState) {
  const step = 50;
  let elapsed = 0;
  while (elapsed < ms) {
    if (!scanState || scanState.cancelled) return false;
    const wait = Math.min(step, ms - elapsed);
    await new Promise((resolve) => setTimeout(resolve, wait));
    elapsed += wait;
  }
  return Boolean(scanState && !scanState.cancelled);
}

/**
 * Handles ESCALATE_VISUAL_SCAN from adult_dom_guard.js with:
 * - anti-tab-switch cancellation (P2-W1)
 * - DPI-safe OffscreenCanvas cropping (P2-W2)
 * - binary batch packing & strict zero-PII headers
 * - cache poisoning guard (P2-W5)
 *
 * @param {any} message
 * @param {any} sender
 * @param {number | undefined} tabId
 */
async function handleEscalateVisualScan(message, sender, tabId) {
  const settings = await getSettings();
  protectionEnabledMemory = settings.protectionEnabled;
  visualLayer4EnabledMemory = settings.visualLayer4Enabled;

  if (!settings.protectionEnabled || !settings.visualLayer4Enabled) {
    return {
      ok: true,
      status: 200,
      data: { action: "SKIPPED", reason: "disabled" },
      error_code: null,
      detail: null,
      aborted: false,
      timed_out: false,
    };
  }

  // BLOCKER-3: require sender.tab.id + top frame (strictly frameId === 0); never trust message.tabId.
  if (
    !sender ||
    !sender.tab ||
    typeof sender.tab.id !== "number" ||
    sender.tab.id < 0 ||
    sender.frameId !== 0
  ) {
    return {
      ok: false,
      status: 403,
      data: null,
      error_code: "INVALID_SENDER",
      detail: "ESCALATE_VISUAL_SCAN must originate from a top-level content frame",
      aborted: false,
      timed_out: false,
    };
  }
  const effectiveTabId = sender.tab.id;

  if (visualHostCacheReady) {
    await visualHostCacheReady;
  } else if (!visualHostCacheHydrated) {
    await syncVisualHostCacheFromStorage();
  }
  if (visualSafeHostCacheReady) {
    await visualSafeHostCacheReady;
  } else if (!visualSafeHostCacheHydrated) {
    await syncVisualSafeHostCacheFromStorage();
  }

  let initialTab;
  try {
    initialTab = await chrome.tabs.get(effectiveTabId);
  } catch {
    return {
      ok: false,
      status: 0,
      data: null,
      error_code: "TAB_UNAVAILABLE",
      detail: "Unable to read tab state",
      aborted: true,
      timed_out: false,
    };
  }

  if (
    !initialTab ||
    !initialTab.active ||
    typeof initialTab.url !== "string" ||
    typeof sender.tab.url !== "string" ||
    initialTab.url !== sender.tab.url
  ) {
    return {
      ok: true,
      status: 200,
      data: { action: "SKIPPED", reason: "inactive_or_url_mismatch" },
      error_code: null,
      detail: null,
      aborted: true,
      timed_out: false,
    };
  }

  const expectedUrl = initialTab.url;
  const windowId = initialTab.windowId;

  // BLOCKER-3: re-run URL-level Never-Capture Gate on authoritative initialTab.url;
  // NEVER trust message.hostname.
  if (isSensitiveUrlForCaptureBg(expectedUrl)) {
    return {
      ok: true,
      status: 200,
      data: { action: "SKIPPED", reason: "sensitive_url" },
      error_code: null,
      detail: null,
      aborted: false,
      timed_out: false,
    };
  }

  let parsedExpectedUrl;
  try {
    parsedExpectedUrl = new URL(expectedUrl);
  } catch {
    return {
      ok: true,
      status: 200,
      data: { action: "SKIPPED", reason: "invalid_url" },
      error_code: null,
      detail: null,
      aborted: false,
      timed_out: false,
    };
  }
  const hostname = parsedExpectedUrl.hostname.toLowerCase().replace(/\.+$/, "");

  if (!hostname || isHostInVisualCache(hostname)) {
    if (hostname && isHostInVisualCache(hostname)) {
      markTabBlocked(effectiveTabId);
      await redirectTabToBlocked(effectiveTabId, hostname, "adult_visual");
    }
    return {
      ok: true,
      status: 200,
      data: { action: hostname ? "HARD_BLOCK" : "SKIPPED", cached: Boolean(hostname) },
      error_code: null,
      detail: null,
      aborted: false,
      timed_out: false,
    };
  }

  const isPlayerWatch = message.mode === "player_watch";
  const wireMode =
    isPlayerWatch || message.mode === "video_burst" ? "video_burst" : "static_tiles";
  const mode = isPlayerWatch ? "player_watch" : wireMode;

  if (mode === "static_tiles" && isHostInVisualSafeCache(hostname)) {
    return {
      ok: true,
      status: 200,
      data: { action: "SKIPPED", reason: "safe_cache_hit" },
      error_code: null,
      detail: null,
      aborted: false,
      timed_out: false,
    };
  }

  // PB-W1 / RB-2: iframe gating for continuous player_watch.
  if (isPlayerWatch) {
    const hasPlayingVideo = message.hasPlayingVideo === true;
    const isAudible = initialTab.audible === true;
    const iframeInteracted = message.iframeInteracted === true;
    const episodeSuspicion = message.episodeSuspicion === true;
    if (!hasPlayingVideo && !isAudible && !iframeInteracted && !episodeSuspicion) {
      return {
        ok: true,
        status: 200,
        data: { action: "SKIPPED", reason: "idle_iframe" },
        error_code: null,
        detail: null,
        aborted: false,
        timed_out: false,
      };
    }
  }

  // MAJOR-5: verify host permission via chrome.permissions.contains when API exists.
  if (
    typeof chrome !== "undefined" &&
    chrome.permissions &&
    typeof chrome.permissions.contains === "function"
  ) {
    try {
      const hasPerm = await chrome.permissions.contains({
        origins: [`${parsedExpectedUrl.origin}/*`],
      });
      if (!hasPerm) {
        return {
          ok: true,
          status: 200,
          data: { action: "SKIPPED", reason: "missing_permission" },
          error_code: null,
          detail: null,
          aborted: false,
          timed_out: false,
        };
      }
    } catch {
      return {
        ok: true,
        status: 200,
        data: { action: "SKIPPED", reason: "permission_check_failed" },
        error_code: null,
        detail: null,
        aborted: false,
        timed_out: false,
      };
    }
  }

  const score = clampVisualScore(message.score);

  // Enforce per-mode rate limits: player_watch uses separate cooldown + hourly safety cap.
  const now = Date.now();
  let wakeIfAudible = false;

  if (isPlayerWatch) {
    if (initialTab.audible === true) {
      if (!tabAudibleSince.has(effectiveTabId)) {
        tabAudibleSince.set(effectiveTabId, now);
      }
    } else {
      tabAudibleSince.delete(effectiveTabId);
    }

    const prevPw = playerWatchStats.get(effectiveTabId);
    const pwStats =
      prevPw && now - prevPw.windowStartAt < PLAYER_WATCH_HOUR_MS
        ? prevPw
        : { windowStartAt: now, count: 0, lastAt: 0 };

    if (pwStats.count >= MAX_PLAYER_WATCH_SCANS_PER_HOUR) {
      return {
        ok: true,
        status: 200,
        data: { action: "SKIPPED", reason: "hourly_cap_reached" },
        error_code: null,
        detail: null,
        aborted: false,
        timed_out: false,
      };
    }
    if (pwStats.lastAt > 0 && now - pwStats.lastAt < PLAYER_WATCH_COOLDOWN_MS) {
      return {
        ok: true,
        status: 200,
        data: { action: "SKIPPED", reason: "cooldown" },
        error_code: null,
        detail: null,
        aborted: false,
        timed_out: false,
      };
    }
  } else {
    const prevStats = visualScanStats.get(effectiveTabId);
    const stats =
      prevStats && prevStats.url === expectedUrl
        ? prevStats
        : {
            url: expectedUrl,
            count: 0,
            lastAtByMode: { static_tiles: 0, video_burst: 0 },
          };

    if (stats.count >= MAX_VISUAL_SCANS_PER_PAGE) {
      return {
        ok: true,
        status: 200,
        data: { action: "SKIPPED", reason: "max_scans_reached" },
        error_code: null,
        detail: null,
        aborted: false,
        timed_out: false,
      };
    }
    const lastModeAt = stats.lastAtByMode[mode] || 0;
    if (lastModeAt > 0 && now - lastModeAt < VISUAL_SCAN_COOLDOWN_MS) {
      return {
        ok: true,
        status: 200,
        data: { action: "SKIPPED", reason: "cooldown" },
        error_code: null,
        detail: null,
        aborted: false,
        timed_out: false,
      };
    }
  }

  const viewportWidth =
    typeof message.viewportWidth === "number" &&
    Number.isFinite(message.viewportWidth) &&
    message.viewportWidth > 0
      ? message.viewportWidth
      : 0;
  const viewportHeight =
    typeof message.viewportHeight === "number" &&
    Number.isFinite(message.viewportHeight) &&
    message.viewportHeight > 0
      ? message.viewportHeight
      : 0;
  const playerRect = normalizeClampedPlayerRect(
    message.playerRect,
    viewportWidth,
    viewportHeight
  );

  if (
    (wireMode === "video_burst") &&
    (!playerRect || viewportWidth <= 0 || viewportHeight <= 0)
  ) {
    return {
      ok: true,
      status: 200,
      data: { action: "SKIPPED", reason: "invalid_player_rect" },
      error_code: null,
      detail: null,
      aborted: false,
      timed_out: false,
    };
  }

  // PB-W4: compute wake_if_audible strictly for player_watch video_burst uploads.
  if (isPlayerWatch) {
    const audibleSince = tabAudibleSince.get(effectiveTabId);
    const audibleLongEnough =
      initialTab.audible === true &&
      typeof audibleSince === "number" &&
      now - audibleSince >= PLAYER_WATCH_AUDIBLE_WAKE_MS;
    wakeIfAudible =
      !isFastSafeHost(hostname) &&
      initialTab.active === true &&
      Boolean(playerRect) &&
      (audibleLongEnough || message.episodeSuspicion === true || score >= 1);
  }

  // Cancel any prior scan on this tab and register the new one.
  cancelVisualScan(effectiveTabId);
  const scanState = {
    abortToken: ++visualScanTokenSeq,
    expectedUrl,
    windowId,
    cancelled: false,
    abortController: new AbortController(),
  };
  activeVisualScans.set(effectiveTabId, scanState);
  if (isPlayerWatch) {
    const prevPw = playerWatchStats.get(effectiveTabId);
    const pwStats =
      prevPw && now - prevPw.windowStartAt < PLAYER_WATCH_HOUR_MS
        ? prevPw
        : { windowStartAt: now, count: 0, lastAt: 0 };
    pwStats.count += 1;
    pwStats.lastAt = now;
    playerWatchStats.set(effectiveTabId, pwStats);
  } else {
    const prevStats = visualScanStats.get(effectiveTabId);
    const stats =
      prevStats && prevStats.url === expectedUrl
        ? prevStats
        : {
            url: expectedUrl,
            count: 0,
            lastAtByMode: { static_tiles: 0, video_burst: 0 },
          };
    stats.count += 1;
    stats.lastAtByMode[mode] = now;
    visualScanStats.set(effectiveTabId, stats);
  }

  /** @type {string[]} */
  const rawDataUrls = [];
  /** @type {Uint8Array[]} */
  let frames = [];
  /** @type {Uint8Array | null} */
  let batchBytes = null;

  try {
    let usedDirectFetch = false;

    // Phase A0: for static_tiles with direct imageUrls, fetch & encode in parallel without captureVisibleTab.
    if (
      mode === "static_tiles" &&
      Array.isArray(message.imageUrls) &&
      message.imageUrls.length > 0
    ) {
      const directFrames = await fetchAndEncodeImageUrls(
        message.imageUrls,
        VISUAL_JPEG_QUALITY,
        scanState
      );
      if (scanState.cancelled) {
        clearFrameBuffers(directFrames);
        return {
          ok: false,
          status: 0,
          data: null,
          error_code: "SCAN_CANCELLED",
          detail: "Visual scan cancelled during image fetch",
          aborted: true,
          timed_out: false,
        };
      }
      if (directFrames.length > 0) {
        frames = directFrames;
        usedDirectFetch = true;
      }
    }

    if (!usedDirectFetch) {
      // PA-W5 / BLOCKER-2: ALWAYS unblur before captureVisibleTab fallback (even when imageUrls is empty).
      if (chrome.tabs && typeof chrome.tabs.sendMessage === "function") {
        try {
          await chrome.tabs.sendMessage(effectiveTabId, { type: "UNBLUR_FOR_FALLBACK" });
        } catch {
          // Content script may have unloaded.
        }
      }
      const stillAliveBeforeCapture = await sleepForScan(FALLBACK_UNBLUR_YIELD_MS, scanState);
      if (!stillAliveBeforeCapture) {
        return {
          ok: false,
          status: 0,
          data: null,
          error_code: "SCAN_CANCELLED",
          detail: "Visual scan cancelled before capture fallback",
          aborted: true,
          timed_out: false,
        };
      }

      const captureCount = isPlayerWatch
        ? PLAYER_WATCH_BURST_FRAMES
        : mode === "video_burst"
          ? VISUAL_BURST_FRAMES
          : 1;

      for (let i = 0; i < captureCount; i++) {
        if (i > 0) {
          const stillAlive = await sleepForScan(VISUAL_BURST_INTERVAL_MS, scanState);
          if (!stillAlive) {
            return {
              ok: false,
              status: 0,
              data: null,
              error_code: "SCAN_CANCELLED",
              detail: "Visual scan cancelled due to tab/window change",
              aborted: true,
              timed_out: false,
            };
          }
        }

        // P2-W1: verify immediately BEFORE captureVisibleTab
        const okBefore = await verifyActiveTabMatches(
          effectiveTabId,
          windowId,
          expectedUrl,
          scanState
        );
        if (!okBefore) {
          return {
            ok: false,
            status: 0,
            data: null,
            error_code: "SCAN_CANCELLED",
            detail: "Visual scan cancelled before capture",
            aborted: true,
            timed_out: false,
          };
        }

        let dataUrl;
        try {
          dataUrl = await chrome.tabs.captureVisibleTab(windowId, {
            format: "jpeg",
            quality: VISUAL_CAPTURE_QUALITY,
          });
        } catch {
          return {
            ok: true,
            status: 200,
            data: { action: "SKIPPED", reason: "capture_failed" },
            error_code: null,
            detail: null,
            aborted: false,
            timed_out: false,
          };
        }

        // P2-W1: verify immediately AFTER captureVisibleTab
        const okAfter = await verifyActiveTabMatches(
          effectiveTabId,
          windowId,
          expectedUrl,
          scanState
        );
        if (!okAfter || !dataUrl) {
          return {
            ok: false,
            status: 0,
            data: null,
            error_code: "SCAN_CANCELLED",
            detail: "Visual scan cancelled after capture",
            aborted: true,
            timed_out: false,
          };
        }

        rawDataUrls.push(dataUrl);
      }

      if (scanState.cancelled) {
        return {
          ok: false,
          status: 0,
          data: null,
          error_code: "SCAN_CANCELLED",
          detail: "Visual scan cancelled before encoding",
          aborted: true,
          timed_out: false,
        };
      }
    }

    const encodeWithQuality = async (quality) => {
      if (mode === "static_tiles") {
        return encodeStaticTiles(rawDataUrls[0], quality);
      }
      const burstFrames = [];
      for (let i = 0; i < rawDataUrls.length; i++) {
        burstFrames.push(
          await encodePlayerRectCrop(
            rawDataUrls[i],
            playerRect,
            viewportWidth,
            viewportHeight,
            quality
          )
        );
      }
      return burstFrames;
    };

    if (!usedDirectFetch) {
      frames = await encodeWithQuality(VISUAL_JPEG_QUALITY);
    }

    if (frames.length === 0) {
      return {
        ok: true,
        status: 200,
        data: { action: "SKIPPED", reason: "no_frames" },
        error_code: null,
        detail: null,
        aborted: false,
        timed_out: false,
      };
    }

    batchBytes = packVisualBinaryBatch(frames);

    if (batchBytes.byteLength > VISUAL_MAX_PAYLOAD_BYTES) {
      batchBytes.fill(0);
      batchBytes = null;
      if (usedDirectFetch) {
        // MAJOR-1: re-encode in-memory frames locally without re-fetching URLs over the network.
        const previousFrames = frames;
        frames = [];
        try {
          frames = await reencodeFramesAtQuality(previousFrames, VISUAL_JPEG_FALLBACK_QUALITY);
        } finally {
          clearFrameBuffers(previousFrames);
        }
      } else {
        clearFrameBuffers(frames);
        frames = await encodeWithQuality(VISUAL_JPEG_FALLBACK_QUALITY);
      }
      if (frames.length === 0) {
        return {
          ok: true,
          status: 200,
          data: { action: "SKIPPED", reason: "no_frames" },
          error_code: null,
          detail: null,
          aborted: false,
          timed_out: false,
        };
      }
      batchBytes = packVisualBinaryBatch(frames);
    }

    // MAJOR-4: if still over cap after fallback quality, zero buffer & skip fetch.
    if (batchBytes.byteLength > VISUAL_MAX_PAYLOAD_BYTES) {
      return {
        ok: false,
        status: 413,
        data: null,
        error_code: "PAYLOAD_TOO_LARGE",
        detail: "Visual payload exceeded max size even after fallback compression",
        aborted: false,
        timed_out: false,
      };
    }

    // Drop raw data URLs before network call.
    rawDataUrls.length = 0;

    if (scanState.cancelled) {
      return {
        ok: false,
        status: 0,
        data: null,
        error_code: "SCAN_CANCELLED",
        detail: "Visual scan cancelled before upload",
        aborted: true,
        timed_out: false,
      };
    }

    const headers = {
      "Content-Type": "application/octet-stream",
      "X-ChildSafe-Meta": encodeVisualMetaHeader({
        mode: wireMode,
        score,
        wake_if_audible: isPlayerWatch ? wakeIfAudible : false,
      }),
    };
    if (settings.demoAccessCode) {
      headers["X-Demo-Code"] = settings.demoAccessCode;
    }

    const fetchController = new AbortController();
    let timedOut = false;
    const onScanAbort = () => fetchController.abort("scan_cancelled");
    scanState.abortController.signal.addEventListener("abort", onScanAbort, {
      once: true,
    });
    const timeoutId = setTimeout(() => {
      timedOut = true;
      fetchController.abort("timeout");
    }, VISUAL_INFER_TIMEOUT_MS);

    let res;
    let payload = null;
    try {
      res = await fetch(`${settings.backendUrl}/api/v1/infer/visual-frame`, {
        method: "POST",
        headers,
        body: batchBytes,
        signal: fetchController.signal,
        credentials: "omit",
        cache: "no-store",
        referrerPolicy: "no-referrer",
      });
      try {
        payload = await res.json();
      } catch {
        payload = null;
      }
    } catch (err) {
      if (scanState.cancelled) {
        return {
          ok: false,
          status: 0,
          data: null,
          error_code: "SCAN_CANCELLED",
          detail: "Visual scan cancelled during upload",
          aborted: true,
          timed_out: false,
        };
      }
      if (timedOut) {
        return {
          ok: false,
          status: 0,
          data: null,
          error_code: "CLIENT_TIMEOUT",
          detail: `Visual inference timed out after ${VISUAL_INFER_TIMEOUT_MS} ms`,
          aborted: false,
          timed_out: true,
        };
      }
      return {
        ok: false,
        status: 0,
        data: null,
        error_code: "NETWORK_ERROR",
        detail: err instanceof Error ? err.message : "Network error",
        aborted: false,
        timed_out: false,
      };
    } finally {
      clearTimeout(timeoutId);
      scanState.abortController.signal.removeEventListener("abort", onScanAbort);
      clearFrameBuffers(frames);
      if (batchBytes) {
        batchBytes.fill(0);
        batchBytes = null;
      }
    }

    if (!res.ok || !payload) {
      return {
        ok: false,
        status: res ? res.status : 0,
        data: payload,
        error_code: res ? `HTTP_${res.status}` : "NETWORK_ERROR",
        detail: "Visual frame inference failed",
        aborted: false,
        timed_out: false,
      };
    }

    emitWebHudUpdate(effectiveTabId, {
      stream: "visual_frame",
      action: payload.action || "ALLOW",
      host: hostname,
      latency_ms: payload.latency_ms,
      cache_hit: Boolean(payload.cache_hit),
      source_mode: payload.source_mode || mode || "visual_frame",
      probs:
        payload.probs && typeof payload.probs === "object"
          ? payload.probs
          : typeof payload.max_tile_nsfw === "number"
            ? { max_tile_nsfw: payload.max_tile_nsfw }
            : undefined,
      detail: payload.reason || payload.error_code || undefined,
    });

    if (payload.action === "HARD_BLOCK") {
      // BLOCKER-1: read real backend schema field tile_nsfw_probs (fallback to tile_scores).
      const tileScores = Array.isArray(payload.tile_nsfw_probs)
        ? payload.tile_nsfw_probs
        : payload.tile_scores;

      if (isPlayerWatch || (mode === "video_burst" && score === 0)) {
        // PB-W2 / MAJOR-1: Avoid poisoning whole clean movie/anime domain on a single score===0 episode.
        const normalizedUrlKey = normalizeUrlForHostBlockKey(expectedUrl);
        let blockedUrls = visualBlockedUrlsByHost.get(hostname);
        if (!blockedUrls) {
          if (visualBlockedUrlsByHost.size >= VISUAL_BLOCKED_URLS_MAX_HOSTS) {
            const oldestHost = visualBlockedUrlsByHost.keys().next().value;
            if (oldestHost !== undefined) {
              visualBlockedUrlsByHost.delete(oldestHost);
            }
          }
          blockedUrls = new Set();
          visualBlockedUrlsByHost.set(hostname, blockedUrls);
        }
        blockedUrls.add(normalizedUrlKey);

        const escalateToDomainBlock = score >= 1 || blockedUrls.size >= 2;
        if (escalateToDomainBlock) {
          await persistVisualBlockedHost(hostname);
          let didRedirect = false;
          if (!scanState.cancelled) {
            let stillSameTab = false;
            try {
              const latestTab = await chrome.tabs.get(effectiveTabId);
              stillSameTab = Boolean(latestTab && latestTab.url === expectedUrl);
            } catch {
              stillSameTab = false;
            }
            if (!scanState.cancelled && stillSameTab) {
              markTabBlocked(effectiveTabId);
              await redirectTabToBlocked(effectiveTabId, hostname, "adult_visual");
              didRedirect = true;
            }
          }
          return {
            ok: true,
            status: res.status,
            data: { ...payload, redirected: didRedirect },
            error_code: null,
            detail: null,
            aborted: false,
            timed_out: false,
          };
        }

        // First score===0 episode hit: mute tab + apply player curtain, do NOT cache host 24h.
        let didCurtain = false;
        if (!scanState.cancelled) {
          let stillSameTab = false;
          try {
            const latestTab = await chrome.tabs.get(effectiveTabId);
            stillSameTab = Boolean(latestTab && latestTab.url === expectedUrl);
          } catch {
            stillSameTab = false;
          }
          if (!scanState.cancelled && stillSameTab) {
            await muteTabByChildSafe(effectiveTabId, expectedUrl);
            if (chrome.tabs && typeof chrome.tabs.sendMessage === "function") {
              try {
                await chrome.tabs.sendMessage(effectiveTabId, {
                  type: "APPLY_PLAYER_CURTAIN",
                  reason: "adult_visual",
                  hostname,
                });
                didCurtain = true;
              } catch {
                // Content script may have unloaded.
              }
            }
          }
        }
        return {
          ok: true,
          status: res.status,
          data: { ...payload, redirected: false, curtain_applied: didCurtain },
          error_code: null,
          detail: null,
          aborted: false,
          timed_out: false,
        };
      }

      // P2-W5: only persist whole domain for 24h when high-confidence.
      if (
        shouldPersistVisualBlock({
          score,
          mode,
          tileScores,
          highConfidenceTiles: payload.high_confidence_tiles,
        })
      ) {
        await persistVisualBlockedHost(hostname);
      }

      let didRedirect = false;
      // BLOCKER-4: re-verify tab is still on expectedUrl & not cancelled before redirecting.
      if (!scanState.cancelled) {
        let stillSameTab = false;
        try {
          const latestTab = await chrome.tabs.get(effectiveTabId);
          stillSameTab = Boolean(latestTab && latestTab.url === expectedUrl);
        } catch {
          stillSameTab = false;
        }
        if (!scanState.cancelled && stillSameTab) {
          markTabBlocked(effectiveTabId);
          await redirectTabToBlocked(effectiveTabId, hostname, "adult_visual");
          didRedirect = true;
        }
      }
      return {
        ok: true,
        status: res.status,
        data: { ...payload, redirected: didRedirect },
        error_code: null,
        detail: null,
        aborted: false,
        timed_out: false,
      };
    } else if (
      mode === "static_tiles" &&
      !scanState.cancelled &&
      payload.action === "ALLOW" &&
      score === 0 &&
      !message.isUgcFeed
    ) {
      let maxTileNsfw = 1.0;
      if (typeof payload.max_tile_nsfw === "number" && Number.isFinite(payload.max_tile_nsfw)) {
        maxTileNsfw = payload.max_tile_nsfw;
      } else if (Array.isArray(payload.tile_nsfw_probs) && payload.tile_nsfw_probs.length > 0) {
        let localMax = -Infinity;
        for (let i = 0; i < payload.tile_nsfw_probs.length; i++) {
          const v = payload.tile_nsfw_probs[i];
          if (typeof v === "number" && Number.isFinite(v) && v > localMax) {
            localMax = v;
          }
        }
        if (localMax !== -Infinity) {
          maxTileNsfw = localMax;
        }
      }
      if (maxTileNsfw >= 0 && maxTileNsfw < VISUAL_SAFE_MAX_TILE_NSFW) {
        await persistVisualSafeHost(hostname);
      }
    }

    return {
      ok: true,
      status: res.status,
      data: payload,
      error_code: null,
      detail: null,
      aborted: false,
      timed_out: false,
    };
  } finally {
    rawDataUrls.length = 0;
    clearFrameBuffers(frames);
    if (batchBytes) {
      batchBytes.fill(0);
      batchBytes = null;
    }
    const current = activeVisualScans.get(effectiveTabId);
    if (current && current.abortToken === scanState.abortToken) {
      activeVisualScans.delete(effectiveTabId);
    }
  }
}

/**
 * Syncs managed declarativeNetRequest rulesets (blocklist + SafeSearch) with protectionEnabled.
 * @param {boolean} enabled
 */
async function syncDnrRuleset(enabled) {
  if (
    !chrome.declarativeNetRequest ||
    typeof chrome.declarativeNetRequest.updateEnabledRulesets !== "function"
  ) {
    return;
  }
  try {
    let enableRulesetIds = enabled ? [...MANAGED_RULESET_IDS] : [];
    let disableRulesetIds = enabled ? [] : [...MANAGED_RULESET_IDS];

    if (typeof chrome.declarativeNetRequest.getEnabledRulesets === "function") {
      try {
        const currentEnabled = await chrome.declarativeNetRequest.getEnabledRulesets();
        const currentSet = new Set(Array.isArray(currentEnabled) ? currentEnabled : []);
        if (enabled) {
          enableRulesetIds = MANAGED_RULESET_IDS.filter((id) => !currentSet.has(id));
          disableRulesetIds = [];
        } else {
          enableRulesetIds = [];
          disableRulesetIds = MANAGED_RULESET_IDS.filter((id) => currentSet.has(id));
        }
        if (enableRulesetIds.length === 0 && disableRulesetIds.length === 0) {
          return;
        }
      } catch {
        // Fall through to updateEnabledRulesets if getEnabledRulesets probe fails.
      }
    }
    await chrome.declarativeNetRequest.updateEnabledRulesets({
      enableRulesetIds,
      disableRulesetIds,
    });
  } catch {
    // Ignore errors when ruleset is unavailable or unchanged.
  }
}

let visualDnrSyncChain = Promise.resolve();

/**
 * Syncs dynamic declarativeNetRequest redirect rules for visualHostCache
 * within the reserved ID range [VISUAL_DNR_RULE_ID_START, VISUAL_DNR_RULE_ID_MAX].
 * Serialized via visualDnrSyncChain so concurrent triggers never race or collide on rule IDs.
 */
function syncVisualHostDynamicDnrRules() {
  const run = async () => {
    if (
      typeof chrome === "undefined" ||
      !chrome.declarativeNetRequest ||
      typeof chrome.declarativeNetRequest.getDynamicRules !== "function" ||
      typeof chrome.declarativeNetRequest.updateDynamicRules !== "function"
    ) {
      return;
    }
    if (!settingsHydrated && settingsReady) {
      await settingsReady;
    }
    try {
      const existingRules = await chrome.declarativeNetRequest.getDynamicRules();
      const removeRuleIds = [];
      if (Array.isArray(existingRules)) {
        for (let i = 0; i < existingRules.length; i++) {
          const rule = existingRules[i];
          if (
            rule &&
            typeof rule.id === "number" &&
            rule.id >= VISUAL_DNR_RULE_ID_START &&
            rule.id <= VISUAL_DNR_RULE_ID_MAX
          ) {
            removeRuleIds.push(rule.id);
          }
        }
      }

      const addRules = [];
      if (protectionEnabledMemory && visualLayer4EnabledMemory) {
        const now = Date.now();
        const maxRules = VISUAL_DNR_RULE_ID_MAX - VISUAL_DNR_RULE_ID_START + 1;
        const seenHosts = new Set();
        const entries = Object.entries(visualHostCacheMemory || {});
        for (let i = 0; i < entries.length && addRules.length < maxRules; i++) {
          const [rawHost, expiresAt] = entries[i];
          if (typeof expiresAt !== "number" || expiresAt <= now) continue;
          const host = String(rawHost || "")
            .trim()
            .toLowerCase()
            .replace(/\.+$/, "");
          if (
            !host ||
            seenHosts.has(host) ||
            !VISUAL_DNR_HOST_RE.test(host) ||
            host.startsWith(".") ||
            host.endsWith(".") ||
            host.includes("..") ||
            isPrivateOrLocalHostBg(host) ||
            isSafeHostBg(host)
          ) {
            continue;
          }
          seenHosts.add(host);
          addRules.push({
            id: VISUAL_DNR_RULE_ID_START + addRules.length,
            priority: 1,
            action: {
              type: "redirect",
              redirect: {
                extensionPath: `/blocked.html?domain=${encodeURIComponent(host)}&category=adult_visual`,
              },
            },
            condition: {
              urlFilter: `||${host}^`,
              resourceTypes: ["main_frame"],
            },
          });
        }
      }

      if (removeRuleIds.length === 0 && addRules.length === 0) {
        return;
      }
      await chrome.declarativeNetRequest.updateDynamicRules({
        removeRuleIds,
        addRules,
      });
    } catch {
      // Ignore DNR quota/platform errors so the Service Worker never crashes.
    }
  };

  visualDnrSyncChain = visualDnrSyncChain.then(run, run);
  return visualDnrSyncChain;
}

/**
 * Fires a best-effort /api/v1/session/reset when a tab closes or navigates away
 * from a tracked YouTube video. Intentionally not bound to the tab AbortController.
 * @param {number} tabId
 */
function sendTabClosedReset(tabId) {
  if (typeof tabId !== "number" || tabId < 0) return;
  const videoId = tabVideoIds.get(tabId);
  const sessionId = tabSessionIds.get(tabId);
  tabVideoIds.delete(tabId);
  if (!videoId) return;

  backendFetch({
    path: "/api/v1/session/reset",
    method: "POST",
    body: {
      session_id: sessionId || generateUuidV4(),
      video_id: videoId,
      reason: "tab_closed",
    },
    timeoutMs: 3000,
    maxRetries: 0,
  }).catch(() => {});
}

/**
 * Registers an AbortController for a tab.
 * @param {number | undefined} tabId
 * @returns {AbortController}
 */
function trackController(tabId) {
  const controller = new AbortController();
  if (typeof tabId === "number" && tabId >= 0) {
    let set = tabControllers.get(tabId);
    if (!set) {
      set = new Set();
      tabControllers.set(tabId, set);
    }
    set.add(controller);
  }
  return controller;
}

/**
 * Unregisters an AbortController for a tab.
 * @param {number | undefined} tabId
 * @param {AbortController} controller
 */
function untrackController(tabId, controller) {
  if (typeof tabId !== "number" || tabId < 0) return;
  const set = tabControllers.get(tabId);
  if (!set) return;
  set.delete(controller);
  if (set.size === 0) {
    tabControllers.delete(tabId);
  }
}

/**
 * Aborts all in-flight backend requests associated with a tab.
 * @param {number | undefined} tabId
 */
function abortTabRequests(tabId) {
  if (typeof tabId !== "number" || tabId < 0) return;
  const set = tabControllers.get(tabId);
  if (!set) return;
  for (const controller of set) {
    try {
      controller.abort("tab_navigation");
    } catch {
      // Ignore abort errors.
    }
  }
  set.clear();
  tabControllers.delete(tabId);
}

/**
 * Extracts a validated 11-char YouTube video_id from /watch?v= or /shorts/.
 * @param {string} rawUrl
 * @returns {string | null}
 */
function extractYouTubeVideoId(rawUrl) {
  let parsed;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return null;
  }

  const host = parsed.hostname.toLowerCase();
  if (host !== "www.youtube.com" && host !== "youtube.com") {
    return null;
  }

  let candidate = null;
  if (parsed.pathname === "/watch") {
    candidate = parsed.searchParams.get("v");
  } else if (parsed.pathname.startsWith("/shorts/")) {
    const parts = parsed.pathname.split("/").filter(Boolean);
    candidate = parts.length >= 2 ? parts[1] : null;
  }

  if (candidate && YOUTUBE_VIDEO_ID_RE.test(candidate)) {
    return candidate;
  }
  return null;
}

/**
 * Sleeps for the given milliseconds, abortable via AbortSignal.
 * @param {number} ms
 * @param {AbortSignal} signal
 */
function sleepWithSignal(ms, signal) {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    };
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

/**
 * Performs a fetch against the configured Backend API with AbortController timeout,
 * optional X-Demo-Code header, and exponential backoff + jitter for retryable failures.
 *
 * @param {Object} options
 * @param {string} options.path
 * @param {string} [options.method="GET"]
 * @param {unknown} [options.body]
 * @param {number} [options.timeoutMs]
 * @param {number} [options.tabId]
 * @param {number} [options.maxRetries]
 * @returns {Promise<{ok: boolean, status: number, data: any, error_code: string | null, detail: string | null, aborted: boolean, timed_out: boolean}>}
 */
function parseRetryAfterMs(headerValue) {
  if (typeof headerValue !== "string") return null;
  const trimmed = headerValue.trim();
  if (!trimmed) return null;
  const num = Number(trimmed);
  if (Number.isFinite(num)) {
    if (num < 0) return null;
    return Math.min(60_000, Math.max(1_000, Math.round(num * 1_000)));
  }
  const parsedDate = Date.parse(trimmed);
  if (Number.isFinite(parsedDate)) {
    const deltaMs = parsedDate - Date.now();
    return Math.min(60_000, Math.max(1_000, Math.round(deltaMs)));
  }
  return null;
}

async function backendFetch({
  path,
  method = "GET",
  body = undefined,
  timeoutMs = TIMEOUT_MS.STEADY_STATE,
  tabId = undefined,
  maxRetries = MAX_RETRIES,
}) {
  const settings = await getSettings();
  const url = `${settings.backendUrl}${path}`;

  const headers = {
    Accept: "application/json",
  };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (settings.demoAccessCode) {
    headers["X-Demo-Code"] = settings.demoAccessCode;
  }

  const tabController = trackController(tabId);

  try {
    for (let attempt = 0; attempt <= maxRetries; attempt++) {
      if (tabController.signal.aborted) {
        return {
          ok: false,
          status: 0,
          data: null,
          error_code: "ABORTED",
          detail: "Request cancelled due to navigation",
          aborted: true,
          timed_out: false,
        };
      }

      const attemptController = new AbortController();
      let timedOut = false;

      const onTabAbort = () => attemptController.abort("tab_navigation");
      tabController.signal.addEventListener("abort", onTabAbort, { once: true });

      const timeoutId = setTimeout(() => {
        timedOut = true;
        attemptController.abort("timeout");
      }, timeoutMs);

      try {
        const res = await fetch(url, {
          method,
          headers,
          body: body !== undefined ? JSON.stringify(body) : undefined,
          signal: attemptController.signal,
          credentials: "omit",
          cache: "no-store",
        });

        let payload = null;
        try {
          payload = await res.json();
        } catch {
          payload = null;
        }

        if (res.ok) {
          return {
            ok: true,
            status: res.status,
            data: payload,
            error_code: null,
            detail: null,
            aborted: false,
            timed_out: false,
          };
        }

        const errorCode =
          payload && typeof payload.error_code === "string"
            ? payload.error_code
            : null;
        const detail =
          payload && typeof payload.detail === "string"
            ? payload.detail
            : `HTTP ${res.status}`;

        const isRateLimited = res.status === 429;
        const retryAfterMs = isRateLimited
          ? parseRetryAfterMs(
              res.headers && typeof res.headers.get === "function"
                ? res.headers.get("Retry-After")
                : null
            )
          : null;

        // Do not retry non-retryable client errors (including 429) or structured domain errors.
        const isRetryableHttp =
          res.status >= 500 &&
          res.status !== 503 &&
          errorCode !== "TRANSCRIPT_WARMING_UP" &&
          errorCode !== "YOUTUBE_BOT_BLOCKED" &&
          errorCode !== "INFERENCE_TIMEOUT";

        if (!isRetryableHttp || attempt >= maxRetries) {
          return {
            ok: false,
            status: res.status,
            data: payload,
            error_code: errorCode || `HTTP_${res.status}`,
            detail,
            aborted: false,
            timed_out: false,
            ...(isRateLimited ? { retry_after_ms: retryAfterMs } : {}),
          };
        }
      } catch (err) {
        if (tabController.signal.aborted) {
          return {
            ok: false,
            status: 0,
            data: null,
            error_code: "ABORTED",
            detail: "Request cancelled due to navigation",
            aborted: true,
            timed_out: false,
          };
        }

        if (timedOut) {
          return {
            ok: false,
            status: 0,
            data: null,
            error_code: "CLIENT_TIMEOUT",
            detail: `Request timed out after ${timeoutMs} ms`,
            aborted: false,
            timed_out: true,
          };
        }

        if (attempt >= maxRetries) {
          return {
            ok: false,
            status: 0,
            data: null,
            error_code: isLocalHelperUrl(url) ? "HELPER_OFFLINE" : "NETWORK_ERROR",
            detail: err instanceof Error ? err.message : "Network error",
            aborted: false,
            timed_out: false,
          };
        }
      } finally {
        clearTimeout(timeoutId);
        tabController.signal.removeEventListener("abort", onTabAbort);
      }

      // Exponential backoff with jitter before next retry.
      const backoff = BASE_BACKOFF_MS * Math.pow(2, attempt);
      const jitter = Math.floor(Math.random() * 150);
      try {
        await sleepWithSignal(backoff + jitter, tabController.signal);
      } catch {
        return {
          ok: false,
          status: 0,
          data: null,
          error_code: "ABORTED",
          detail: "Request cancelled during backoff",
          aborted: true,
          timed_out: false,
        };
      }
    }

    return {
      ok: false,
      status: 0,
      data: null,
      error_code: "NETWORK_ERROR",
      detail: "Exhausted retries",
      aborted: false,
      timed_out: false,
    };
  } finally {
    untrackController(tabId, tabController);
  }
}

function getUrlCheckMemoryEntry(hostname) {
  const entry = urlCheckMemoryCache.get(hostname);
  if (!entry) return null;
  if (typeof entry.expiresAt !== "number" || entry.expiresAt <= Date.now()) {
    urlCheckMemoryCache.delete(hostname);
    return null;
  }
  return entry;
}

function setUrlCheckMemoryEntry(hostname, value) {
  if (!hostname || !value) return;
  if (urlCheckMemoryCache.has(hostname)) {
    urlCheckMemoryCache.delete(hostname);
  }
  urlCheckMemoryCache.set(hostname, value);
  while (urlCheckMemoryCache.size > URL_CACHE_MAX_ENTRIES) {
    const oldestKey = urlCheckMemoryCache.keys().next().value;
    if (oldestKey === undefined) break;
    urlCheckMemoryCache.delete(oldestKey);
  }
}

/**
 * Checks a hostname via in-memory Map / chrome.storage.session cache (TTL 60 min)
 * or POST /api/v1/url/check. Sends ONLY the hostname (never path or query).
 * When using Local Helper (127.0.0.1 / localhost), skips V8 parsing of blocklist_longtail.txt
 * and only falls back to it if the local HTTP check fails with a network error.
 *
 * @param {string} hostname
 * @param {number} tabId
 */
async function checkHostnameAndRedirect(hostname, tabId) {
  const settings = await getSettings();
  if (!settings.protectionEnabled) return;

  const isLocalHelper = isLocalHelperBackendUrl(settings.backendUrl);
  const cacheKey = `${URL_CACHE_PREFIX}${hostname}`;

  const tryOfflineLongtailBlock = async () => {
    const offlineSet = await loadOfflineLongtailSet();
    if (!matchesOfflineLongtail(hostname, offlineSet)) return false;
    markTabBlocked(tabId);
    const offlineEntry = {
      blocked: true,
      category: "adult_offline",
      expiresAt: Date.now() + URL_CACHE_TTL_MS,
    };
    setUrlCheckMemoryEntry(hostname, offlineEntry);
    try {
      await chrome.storage.session.set({ [cacheKey]: offlineEntry });
    } catch {
      // Ignore session storage quota errors.
    }
    await redirectTabToBlocked(tabId, hostname, "adult_offline");
    return true;
  };

  // Remote backend mode: check offline long-tail blocklist before any network call.
  if (!isLocalHelper) {
    const hitOffline = await tryOfflineLongtailBlock();
    if (hitOffline) return;
  }

  let cached = getUrlCheckMemoryEntry(hostname);
  if (!cached) {
    try {
      const entry = await chrome.storage.session.get(cacheKey);
      const val = entry[cacheKey];
      if (val && typeof val.expiresAt === "number" && val.expiresAt > Date.now()) {
        cached = val;
        setUrlCheckMemoryEntry(hostname, val);
      }
    } catch {
      cached = null;
    }
  }

  let blocked = false;
  let category = null;
  let apiCacheHit = false;

  if (cached) {
    blocked = Boolean(cached.blocked);
    category = typeof cached.category === "string" ? cached.category : null;
  } else {
    const result = await backendFetch({
      path: "/api/v1/url/check",
      method: "POST",
      body: { hostname },
      timeoutMs: TIMEOUT_MS.URL_CHECK,
      tabId,
      maxRetries: 0,
    });

    if (!result.ok || !result.data) {
      if (
        isLocalHelper &&
        (result.error_code === "NETWORK_ERROR" ||
          result.error_code === "HELPER_OFFLINE" ||
          result.error_code === "CLIENT_TIMEOUT")
      ) {
        await tryOfflineLongtailBlock();
      }
      return;
    }

    blocked = Boolean(result.data.blocked);
    category =
      typeof result.data.category === "string" ? result.data.category : null;
    apiCacheHit = Boolean(result.data.cache_hit);

    const cacheEntry = {
      blocked,
      category,
      expiresAt: Date.now() + URL_CACHE_TTL_MS,
    };
    setUrlCheckMemoryEntry(hostname, cacheEntry);
    try {
      await chrome.storage.session.set({ [cacheKey]: cacheEntry });
    } catch {
      // Ignore session storage quota errors.
    }
  }

  emitWebHudUpdate(tabId, {
    stream: "url_check",
    action: blocked ? "HARD_BLOCK" : "ALLOW",
    host: hostname,
    cache_hit: Boolean(cached || apiCacheHit),
    source_mode: cached ? "session_cache" : "url_check_api",
    detail: category || undefined,
  });

  if (blocked) {
    markTabBlocked(tabId);
    await redirectTabToBlocked(tabId, hostname, category || "unsafe");
  }
}

/**
 * Layer 2 URL Filter + early YouTube /video/prepare on top-frame navigation commit.
 */
chrome.webNavigation.onCommitted.addListener((details) => {
  if (details.frameId !== 0) return;
  const rawUrl = details.url;
  if (typeof rawUrl !== "string") return;

  const trackedVideoId = tabVideoIds.get(details.tabId);

  if (
    rawUrl.startsWith("chrome://") ||
    rawUrl.startsWith("chrome-extension://") ||
    rawUrl.startsWith("about:") ||
    rawUrl.startsWith("edge://") ||
    rawUrl.startsWith("devtools://") ||
    rawUrl.startsWith("file://")
  ) {
    if (trackedVideoId) {
      sendTabClosedReset(details.tabId);
    }
    return;
  }

  let parsed;
  try {
    parsed = new URL(rawUrl);
  } catch {
    if (trackedVideoId) {
      sendTabClosedReset(details.tabId);
    }
    return;
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    if (trackedVideoId) {
      sendTabClosedReset(details.tabId);
    }
    return;
  }

  const hostname = parsed.hostname.toLowerCase();

  // Early prepare only on YouTube /watch?v= or /shorts/ (no /readyz pre-warm on feeds/results).
  if (hostname === "www.youtube.com" || hostname === "youtube.com") {
    const videoId = extractYouTubeVideoId(rawUrl);
    if (!videoId) {
      if (trackedVideoId) {
        sendTabClosedReset(details.tabId);
      }
      return;
    }

    if (trackedVideoId && trackedVideoId !== videoId) {
      sendTabClosedReset(details.tabId);
    }

    abortTabRequests(details.tabId);
    const sessionId = generateUuidV4();
    tabSessionIds.set(details.tabId, sessionId);
    tabVideoIds.set(details.tabId, videoId);

    getSettings().then((settings) => {
      if (!settings.protectionEnabled) return;
      backendFetch({
        path: "/api/v1/video/prepare",
        method: "POST",
        body: {
          session_id: sessionId,
          source: "youtube",
          video_id: videoId,
          start_sec: 0.0,
          audio_lang: null,
        },
        timeoutMs: TIMEOUT_MS.COLD_START,
        tabId: details.tabId,
        maxRetries: 0,
      }).catch(() => {
        // Content script will drive full prepare + Safe Curtain state machine.
      });
    });
    return;
  }

  if (trackedVideoId) {
    sendTabClosedReset(details.tabId);
  }

  // Fast < 1 ms Layer 4 visual host cache check before any network call.
  if (settingsHydrated && visualHostCacheHydrated) {
    if (protectionEnabledMemory && visualLayer4EnabledMemory && isHostInVisualCache(hostname)) {
      markTabBlocked(details.tabId);
      redirectTabToBlocked(details.tabId, hostname, "adult_visual").catch(() => {});
      return;
    }
  } else if (settingsReady || visualHostCacheReady) {
    (async () => {
      await Promise.all([settingsReady, visualHostCacheReady]);
      if (
        protectionEnabledMemory &&
        visualLayer4EnabledMemory &&
        isHostInVisualCache(hostname)
      ) {
        markTabBlocked(details.tabId);
        await redirectTabToBlocked(details.tabId, hostname, "adult_visual");
      }
    })().catch(() => {});
  }

  // PERF-3: skip offline long-tail parse and /api/v1/url/check for core safe hosts.
  if (isFastSafeHost(hostname)) return;

  // Layer 2: skip IP literals, .local, .internal, invalid RFC-1035 hostnames.
  if (isSkippableHostname(hostname)) return;

  checkHostnameAndRedirect(hostname, details.tabId).catch(() => {
    // Non-fatal in background URL check.
  });
});

if (chrome.webNavigation && chrome.webNavigation.onCreatedNavigationTarget) {
  chrome.webNavigation.onCreatedNavigationTarget.addListener((details) => {
    if (!isTabRecentlyBlocked(details.sourceTabId)) return;
    let host = "unknown";
    try {
      if (typeof details.url === "string" && details.url) {
        host = new URL(details.url).hostname.toLowerCase() || "unknown";
      }
    } catch {
      host = "unknown";
    }
    markTabBlocked(details.tabId);
    redirectTabToBlocked(details.tabId, host, "adult_popunder").catch(() => {});
  });
}

if (chrome.tabs && chrome.tabs.onActivated) {
  chrome.tabs.onActivated.addListener((activeInfo) => {
    const activatedId =
      activeInfo && typeof activeInfo.tabId === "number"
        ? activeInfo.tabId
        : undefined;
    cancelAllVisualScans(activatedId);
  });
}

/**
 * Singleton state for Phase C Tier B tab capture (`PC-W3`, `PC-W4`).
 * @type {{ tabId: number, sessionId: string, videoId: string, origin: string, drmDetected: boolean } | null}
 */
let activeTabCapture = null;
/** @type {number | null} */
let lastDrmDetectedTabId = null;

function getActiveTabCapture() {
  return activeTabCapture ? { ...activeTabCapture } : null;
}

function isEligibleForTabCapture(urlString) {
  if (typeof urlString !== "string" || !urlString) return false;
  let parsed;
  try {
    parsed = new URL(urlString);
  } catch {
    return false;
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
  const host = parsed.hostname.toLowerCase().replace(/\.+$/, "");
  if (
    host === "youtube.com" ||
    host.endsWith(".youtube.com") ||
    host === "youtu.be" ||
    host.endsWith(".youtu.be")
  ) {
    return false;
  }
  return isAllowedForumTextUrlBg(urlString);
}

async function ensureOffscreenDocument() {
  if (!chrome.offscreen || typeof chrome.offscreen.createDocument !== "function") {
    throw new Error("Offscreen API unavailable");
  }
  if (chrome.runtime && typeof chrome.runtime.getContexts === "function") {
    let contexts = [];
    try {
      contexts = await chrome.runtime.getContexts({
        contextTypes: ["OFFSCREEN_DOCUMENT"],
      });
    } catch {
      contexts = [];
    }
    if (Array.isArray(contexts) && contexts.length > 0) {
      if (typeof chrome.offscreen.closeDocument === "function") {
        try {
          await chrome.offscreen.closeDocument();
        } catch {
          // Ignore close errors if already closed or still closing.
        }
      } else {
        return;
      }
    }
  }
  await chrome.offscreen.createDocument({
    url: "offscreen.html",
    reasons: ["USER_MEDIA", "AUDIO_PLAYBACK"],
    justification: "Analyze non-YouTube video tab frames and audio for child safety",
  });
}

async function stopTabCapture() {
  const prev = activeTabCapture;
  activeTabCapture = null;
  try {
    if (chrome.runtime && typeof chrome.runtime.sendMessage === "function") {
      const p = chrome.runtime.sendMessage({
        type: "OFFSCREEN_STOP_CAPTURE",
        tabId: prev ? prev.tabId : null,
        sessionId: prev ? prev.sessionId : null,
      });
      if (p && typeof p.catch === "function") {
        await p.catch(() => {});
      }
    }
  } catch {
    // Best-effort stop signal.
  }
  if (chrome.offscreen && typeof chrome.offscreen.closeDocument === "function") {
    try {
      await chrome.offscreen.closeDocument();
    } catch {
      // Document may already be closed.
    }
  }
  return {
    ok: true,
    status: 200,
    data: { active: false, stoppedTabId: prev ? prev.tabId : null },
    error_code: null,
    detail: null,
    aborted: false,
    timed_out: false,
  };
}

async function handleStartTabCapture(message, sender) {
  if (
    !sender ||
    (chrome.runtime &&
      typeof chrome.runtime.id === "string" &&
      sender.id !== chrome.runtime.id) ||
    sender.tab
  ) {
    return {
      ok: false,
      status: 403,
      data: null,
      error_code: "INVALID_SENDER",
      detail: "START_TAB_CAPTURE must originate from extension UI",
      aborted: false,
      timed_out: false,
    };
  }

  const settings = await getSettings();
  if (!settings.protectionEnabled) {
    return {
      ok: false,
      status: 409,
      data: null,
      error_code: "PROTECTION_DISABLED",
      detail: "Bảo vệ chủ động đang tắt.",
      aborted: false,
      timed_out: false,
    };
  }

  let targetTab = null;
  if (message && typeof message.tabId === "number" && message.tabId >= 0) {
    try {
      targetTab = await chrome.tabs.get(message.tabId);
    } catch {
      targetTab = null;
    }
  } else if (chrome.tabs && typeof chrome.tabs.query === "function") {
    try {
      const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
      targetTab = Array.isArray(tabs) && tabs.length > 0 ? tabs[0] : null;
    } catch {
      targetTab = null;
    }
  }

  if (!targetTab || typeof targetTab.id !== "number" || typeof targetTab.url !== "string") {
    return {
      ok: false,
      status: 404,
      data: null,
      error_code: "TAB_NOT_FOUND",
      detail: "Không tìm thấy tab hợp lệ.",
      aborted: false,
      timed_out: false,
    };
  }

  if (!isEligibleForTabCapture(targetTab.url)) {
    let reason = "Trang này không được phép quét AV (nhạy cảm hoặc nội bộ).";
    try {
      const host = new URL(targetTab.url).hostname.toLowerCase();
      if (
        host === "youtube.com" ||
        host.endsWith(".youtube.com") ||
        host === "youtu.be" ||
        host.endsWith(".youtu.be")
      ) {
        reason = "YouTube đã có bảo vệ AVT + Beep riêng, không cần bật quét tabCapture.";
      }
    } catch {
      // Keep default reason.
    }
    return {
      ok: false,
      status: 403,
      data: null,
      error_code: "INELIGIBLE_TAB",
      detail: reason,
      aborted: false,
      timed_out: false,
    };
  }

  if (activeTabCapture) {
    await stopTabCapture();
  }

  if (!chrome.tabCapture || typeof chrome.tabCapture.getMediaStreamId !== "function") {
    return {
      ok: false,
      status: 501,
      data: null,
      error_code: "TAB_CAPTURE_UNAVAILABLE",
      detail: "Trình duyệt không hỗ trợ chrome.tabCapture.",
      aborted: false,
      timed_out: false,
    };
  }

  let streamId;
  try {
    streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: targetTab.id });
  } catch (err) {
    return {
      ok: false,
      status: 500,
      data: null,
      error_code: "STREAM_ID_FAILED",
      detail: err instanceof Error ? err.message : "Không lấy được streamId của tab.",
      aborted: false,
      timed_out: false,
    };
  }

  if (!streamId || typeof streamId !== "string") {
    return {
      ok: false,
      status: 500,
      data: null,
      error_code: "STREAM_ID_EMPTY",
      detail: "streamId rỗng.",
      aborted: false,
      timed_out: false,
    };
  }

  try {
    await ensureOffscreenDocument();
  } catch (err) {
    return {
      ok: false,
      status: 500,
      data: null,
      error_code: "OFFSCREEN_FAILED",
      detail: err instanceof Error ? err.message : "Không thể mở offscreen document.",
      aborted: false,
      timed_out: false,
    };
  }

  const sessionId = generateUuidV4();
  const videoId = "tab_" + sessionId.replace(/-/g, "").slice(0, 12);
  const origin = new URL(targetTab.url).origin;
  lastDrmDetectedTabId = null;

  activeTabCapture = {
    tabId: targetTab.id,
    sessionId,
    videoId,
    origin,
    drmDetected: false,
  };

  let startResp = null;
  try {
    const p = chrome.runtime.sendMessage({
      type: "OFFSCREEN_START_CAPTURE",
      streamId,
      tabId: targetTab.id,
      sessionId,
      videoId,
      backendUrl: settings.backendUrl,
      demoAccessCode: settings.demoAccessCode,
    });
    startResp = p && typeof p.then === "function" ? await p : p;
  } catch (err) {
    await stopTabCapture();
    return {
      ok: false,
      status: 500,
      data: null,
      error_code: "OFFSCREEN_START_FAILED",
      detail: err instanceof Error ? err.message : "Không thể bắt đầu offscreen capture.",
      aborted: false,
      timed_out: false,
    };
  }

  if (!startResp || startResp.ok !== true) {
    await stopTabCapture();
    return {
      ok: false,
      status: 500,
      data: null,
      error_code: "OFFSCREEN_START_FAILED",
      detail:
        (startResp && (startResp.error || startResp.detail)) ||
        "Offscreen từ chối bắt đầu capture.",
      aborted: false,
      timed_out: false,
    };
  }

  return {
    ok: true,
    status: 200,
    data: { active: true, tabId: targetTab.id, sessionId, videoId },
    error_code: null,
    detail: null,
    aborted: false,
    timed_out: false,
  };
}

async function handleOffscreenHeartbeat(message, sender) {
  if (
    !sender ||
    (chrome.runtime &&
      typeof chrome.runtime.id === "string" &&
      sender.id !== chrome.runtime.id) ||
    sender.tab
  ) {
    return { ok: false, status: 403, error_code: "INVALID_SENDER" };
  }
  if (
    !activeTabCapture ||
    !message ||
    message.tabId !== activeTabCapture.tabId ||
    message.sessionId !== activeTabCapture.sessionId
  ) {
    return { ok: false, status: 409, error_code: "SESSION_MISMATCH" };
  }

  let tab = null;
  try {
    tab = await chrome.tabs.get(activeTabCapture.tabId);
  } catch {
    tab = null;
  }

  if (!tab || typeof tab.url !== "string" || !isEligibleForTabCapture(tab.url)) {
    await stopTabCapture();
    return { ok: false, status: 409, error_code: "TAB_INELIGIBLE" };
  }

  try {
    const currentOrigin = new URL(tab.url).origin;
    if (currentOrigin !== activeTabCapture.origin) {
      await stopTabCapture();
      return { ok: false, status: 409, error_code: "ORIGIN_CHANGED" };
    }
  } catch {
    await stopTabCapture();
    return { ok: false, status: 409, error_code: "INVALID_URL" };
  }

  return { ok: true, status: 200, data: { active: true } };
}

async function handleTabCaptureHardBlock(message, sender) {
  if (
    !sender ||
    (chrome.runtime &&
      typeof chrome.runtime.id === "string" &&
      sender.id !== chrome.runtime.id) ||
    sender.tab ||
    !activeTabCapture ||
    !message ||
    message.tabId !== activeTabCapture.tabId ||
    message.sessionId !== activeTabCapture.sessionId
  ) {
    return {
      ok: false,
      status: 403,
      data: null,
      error_code: "INVALID_SENDER",
      detail: "TAB_CAPTURE_HARD_BLOCK rejected",
      aborted: false,
      timed_out: false,
    };
  }

  const targetTabId = activeTabCapture.tabId;
  let hostname = "";
  let tabUrl = "";
  try {
    const tab = await chrome.tabs.get(targetTabId);
    if (tab && typeof tab.url === "string") {
      tabUrl = tab.url;
      hostname = new URL(tab.url).hostname.toLowerCase();
    }
  } catch {
    try {
      hostname = new URL(activeTabCapture.origin).hostname.toLowerCase();
      tabUrl = activeTabCapture.origin;
    } catch {
      hostname = "";
    }
  }

  await muteTabByChildSafe(targetTabId, tabUrl);

  emitWebHudUpdate(targetTabId, {
    stream: "av_chunk",
    action: "HARD_BLOCK",
    host: hostname,
    latency_ms: message.latency_ms,
    cache_hit: Boolean(message.cache_hit),
    source_mode:
      typeof message.source_mode === "string" && message.source_mode
        ? message.source_mode
        : "tab_capture",
    probs: message.probs && typeof message.probs === "object" ? message.probs : undefined,
    detail:
      typeof message.triggeredLabel === "string" && message.triggeredLabel
        ? message.triggeredLabel
        : "adult_visual",
  });

  if (chrome.tabs && typeof chrome.tabs.sendMessage === "function") {
    try {
      await chrome.tabs.sendMessage(
        targetTabId,
        {
          type: "APPLY_PLAYER_CURTAIN",
          reason:
            typeof message.triggeredLabel === "string" && message.triggeredLabel
              ? message.triggeredLabel
              : "adult_visual",
          hostname,
        },
        { frameId: 0 }
      );
    } catch {
      // Content script may have unloaded.
    }
  }

  await stopTabCapture();

  return {
    ok: true,
    status: 200,
    data: { blocked: true, tabId: targetTabId },
    error_code: null,
    detail: null,
    aborted: false,
    timed_out: false,
  };
}

if (chrome.tabs && chrome.tabs.onUpdated) {
  chrome.tabs.onUpdated.addListener((tabId, changeInfo) => {
    if (!changeInfo) return;
    if (typeof changeInfo.audible === "boolean") {
      if (changeInfo.audible) {
        if (!tabAudibleSince.has(tabId)) {
          tabAudibleSince.set(tabId, Date.now());
        }
      } else {
        tabAudibleSince.delete(tabId);
      }
    }
    if (typeof changeInfo.url === "string") {
      if (lastDrmDetectedTabId === tabId) {
        lastDrmDetectedTabId = null;
      }
      if (activeTabCapture && activeTabCapture.tabId === tabId) {
        let shouldStopCapture = !isEligibleForTabCapture(changeInfo.url);
        if (!shouldStopCapture) {
          try {
            if (new URL(changeInfo.url).origin !== activeTabCapture.origin) {
              shouldStopCapture = true;
            }
          } catch {
            shouldStopCapture = true;
          }
        }
        if (shouldStopCapture) {
          stopTabCapture().catch(() => {});
        }
      }
      tabAudibleSince.delete(tabId);
      const handleUrlChangeUnmute = () => {
        const mutedUrl = mutedUrlByTab.get(tabId);
        const nextKey = normalizeUrlForHostBlockKey(changeInfo.url);
        const mutedKey = mutedUrl ? normalizeUrlForHostBlockKey(mutedUrl) : "";
        if (mutedByChildSafeTabs.has(tabId) && (!mutedKey || nextKey !== mutedKey)) {
          unmuteTabIfChildSafeMuted(tabId).catch(() => {});
        }
      };
      if (mutedStateHydrated) {
        handleUrlChangeUnmute();
      } else {
        (mutedStateReady || syncMutedUrlsFromSession())
          .then(handleUrlChangeUnmute)
          .catch(() => {});
      }
    }
    if (typeof changeInfo.url === "string" || changeInfo.status === "loading") {
      cancelVisualScan(tabId);
    }
  });
}

if (chrome.windows && chrome.windows.onFocusChanged) {
  chrome.windows.onFocusChanged.addListener((windowId) => {
    for (const [tabId, scanState] of activeVisualScans.entries()) {
      if (
        windowId === chrome.windows.WINDOW_ID_NONE ||
        scanState.windowId !== windowId
      ) {
        cancelScanState(tabId, scanState);
      }
    }
  });
}

chrome.tabs.onRemoved.addListener((tabId) => {
  if (lastDrmDetectedTabId === tabId) {
    lastDrmDetectedTabId = null;
  }
  if (activeTabCapture && activeTabCapture.tabId === tabId) {
    stopTabCapture().catch(() => {});
  }
  cancelVisualScan(tabId);
  visualScanStats.delete(tabId);
  playerWatchStats.delete(tabId);
  tabAudibleSince.delete(tabId);
  mutedByChildSafeTabs.delete(tabId);
  mutedUrlByTab.delete(tabId);
  persistMutedUrlsToSession().catch(() => {});
  sendTabClosedReset(tabId);
  abortTabRequests(tabId);
  tabSessionIds.delete(tabId);
  recentlyBlockedTabs.delete(tabId);
  lastWebHudByTabId.delete(tabId);
});

// Keep in-memory toggle flags & caches aligned across SW init; sync DNR only on lifecycle/changes.
settingsReady = getSettings()
  .then((settings) => {
    protectionEnabledMemory = settings.protectionEnabled;
    visualLayer4EnabledMemory = settings.visualLayer4Enabled;
    if (!demoHudStorageTouched) {
      demoHudEnabledMemory = settings.demoHudEnabled;
    }
    settingsHydrated = true;
  })
  .catch(() => {
    settingsHydrated = true;
  });
visualHostCacheReady = syncVisualHostCacheFromStorage({ syncDnr: false }).catch(() => {});
Promise.all([settingsReady, visualHostCacheReady])
  .then(() => syncVisualHostDynamicDnrRules())
  .catch(() => {});
visualSafeHostCacheReady = syncVisualSafeHostCacheFromStorage().catch(() => {});
mutedStateReady = syncMutedUrlsFromSession().catch(() => {});

if (chrome.runtime.onStartup) {
  chrome.runtime.onStartup.addListener(() => {
    getSettings()
      .then((settings) => syncDnrRuleset(settings.protectionEnabled))
      .catch(() => {});
  });
}

if (chrome.runtime.onInstalled) {
  chrome.runtime.onInstalled.addListener(() => {
    getSettings()
      .then((settings) => syncDnrRuleset(settings.protectionEnabled))
      .catch(() => {});
  });
}

if (chrome.storage && chrome.storage.onChanged) {
  chrome.storage.onChanged.addListener((changes, areaName) => {
    if (areaName !== "local") return;
    if (changes.protectionEnabled) {
      protectionEnabledMemory = changes.protectionEnabled.newValue !== false;
      syncDnrRuleset(protectionEnabledMemory).catch(() => {});
      syncVisualHostDynamicDnrRules().catch(() => {});
      if (!protectionEnabledMemory) {
        unmuteAllChildSafeMutedTabs().catch(() => {});
        if (activeTabCapture) {
          stopTabCapture().catch(() => {});
        }
      }
    }
    if (changes.visualLayer4Enabled) {
      visualLayer4EnabledMemory = changes.visualLayer4Enabled.newValue !== false;
      syncVisualHostDynamicDnrRules().catch(() => {});
      if (!visualLayer4EnabledMemory) {
        unmuteAllChildSafeMutedTabs().catch(() => {});
      }
    }
    if (changes.demoHudEnabled) {
      demoHudStorageTouched = true;
      demoHudEnabledMemory = Boolean(changes.demoHudEnabled.newValue);
      if (!demoHudEnabledMemory) {
        lastWebHudByTabId.clear();
      }
    }
    if (changes[VISUAL_HOST_CACHE_KEY]) {
      const newVal = changes[VISUAL_HOST_CACHE_KEY].newValue;
      if (!newVal || typeof newVal !== "object" || Object.keys(newVal).length === 0) {
        visualHostCacheMemory = Object.create(null);
        visualHostCacheHydrated = true;
        mediaUrlScoreCache.clear();
        syncVisualHostDynamicDnrRules().catch(() => {});
      } else {
        visualHostCacheReady = syncVisualHostCacheFromStorage().catch(() => {});
      }
    }
    if (changes[VISUAL_SAFE_HOST_CACHE_KEY]) {
      const newVal = changes[VISUAL_SAFE_HOST_CACHE_KEY].newValue;
      if (!newVal || typeof newVal !== "object" || Object.keys(newVal).length === 0) {
        visualSafeHostCacheMemory = Object.create(null);
        visualSafeHostCacheHydrated = true;
        mediaUrlScoreCache.clear();
      } else {
        visualSafeHostCacheReady = syncVisualSafeHostCacheFromStorage().catch(() => {});
      }
    }
  });
}

function isHostInSetBg(rawHostname, hostSet) {
  const hostname = String(rawHostname || "")
    .trim()
    .toLowerCase()
    .replace(/\.+$/, "");
  if (!hostname) return false;
  if (hostSet.has(hostname)) return true;
  for (const allowed of hostSet) {
    if (hostname.endsWith("." + allowed)) return true;
  }
  return false;
}

function isAllowedForumTextUrlBg(rawUrl) {
  if (typeof rawUrl !== "string" || !rawUrl) return false;
  let parsed;
  try {
    parsed = new URL(rawUrl);
  } catch {
    return false;
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
  const hostname = parsed.hostname.toLowerCase().replace(/\.+$/, "");
  if (isPrivateOrLocalHostBg(hostname)) return false;
  if (isHostInSetBg(hostname, PRIVATE_FORUM_HOST_DENYLIST_BG)) return false;
  if (hasSensitivePathSegmentBg(parsed.pathname, parsed.hash)) return false;
  if (isHostInSetBg(hostname, GENERAL_COMMUNITY_HOSTS_BG)) return true;
  return !isSensitiveUrlForCaptureBg(rawUrl);
}

/**
 * Handles INFER_TEXT_BATCH from forum_text_guard.js (Hybrid ViSoBERT/RoBERTa).
 * Strict sender checks, private-host denylist, <=16 items <=280 chars, 3-header allowlist.
 *
 * @param {any} message
 * @param {any} sender
 */
async function handleInferTextBatch(message, sender) {
  if (
    !sender ||
    (chrome.runtime &&
      typeof chrome.runtime.id === "string" &&
      sender.id !== chrome.runtime.id) ||
    !sender.tab ||
    typeof sender.tab.id !== "number" ||
    sender.tab.id < 0 ||
    sender.frameId !== 0
  ) {
    return {
      ok: false,
      status: 403,
      data: null,
      error_code: "INVALID_SENDER",
      detail: "INFER_TEXT_BATCH must originate from a top-level content frame",
      aborted: false,
      timed_out: false,
    };
  }

  const settings = await getSettings();
  if (!settings.protectionEnabled || !settings.forumTextGuardEnabled) {
    return {
      ok: true,
      status: 200,
      data: { skipped: true, reason: "disabled" },
      error_code: null,
      detail: null,
      aborted: false,
      timed_out: false,
    };
  }

  let initialTab;
  try {
    initialTab = await chrome.tabs.get(sender.tab.id);
  } catch {
    return {
      ok: false,
      status: 0,
      data: null,
      error_code: "TAB_UNAVAILABLE",
      detail: "Unable to read tab state",
      aborted: true,
      timed_out: false,
    };
  }

  const authoritativeUrl =
    initialTab && typeof initialTab.url === "string" ? initialTab.url : "";
  if (
    !authoritativeUrl ||
    typeof sender.tab.url !== "string" ||
    authoritativeUrl !== sender.tab.url
  ) {
    return {
      ok: false,
      status: 403,
      data: null,
      error_code: "URL_MISMATCH",
      detail: "Sender tab URL does not match authoritative tab URL",
      aborted: true,
      timed_out: false,
    };
  }

  if (!isAllowedForumTextUrlBg(authoritativeUrl)) {
    return {
      ok: false,
      status: 403,
      data: null,
      error_code: "SENSITIVE_URL_BLOCKED",
      detail: "Host or path is not eligible for forum text inference",
      aborted: false,
      timed_out: false,
    };
  }

  const rawTexts = message && Array.isArray(message.texts) ? message.texts : null;
  if (!rawTexts || rawTexts.length < 1 || rawTexts.length > TEXT_BATCH_MAX_ITEMS) {
    return {
      ok: false,
      status: 422,
      data: null,
      error_code: "INVALID_TEXT_BATCH",
      detail: "texts must contain 1..16 strings",
      aborted: false,
      timed_out: false,
    };
  }

  const cleanedTexts = [];
  for (let i = 0; i < rawTexts.length; i++) {
    if (typeof rawTexts[i] !== "string") {
      return {
        ok: false,
        status: 422,
        data: null,
        error_code: "INVALID_TEXT_BATCH",
        detail: "Each text item must be a string",
        aborted: false,
        timed_out: false,
      };
    }
    const trimmed = rawTexts[i].trim();
    if (!trimmed || trimmed.length > TEXT_BATCH_MAX_LEN) {
      return {
        ok: false,
        status: 422,
        data: null,
        error_code: "INVALID_TEXT_BATCH",
        detail: "Each text item must be 1..280 characters after trimming",
        aborted: false,
        timed_out: false,
      };
    }
    cleanedTexts.push(trimmed);
  }

  const lang =
    message.lang === "vi" || message.lang === "en" ? message.lang : "auto";
  const headers = { "Content-Type": "application/json" };
  if (settings.demoAccessCode) {
    headers["X-Demo-Code"] = settings.demoAccessCode;
  }

  const controller = trackController(sender.tab.id);
  let timedOut = false;
  const timeoutId = setTimeout(() => {
    timedOut = true;
    controller.abort("text_batch_timeout");
  }, TEXT_BATCH_TIMEOUT_MS);

  try {
    const res = await fetch(`${settings.backendUrl}/api/v1/infer/text-batch`, {
      method: "POST",
      headers,
      body: JSON.stringify({ texts: cleanedTexts, lang }),
      credentials: "omit",
      cache: "no-store",
      referrerPolicy: "no-referrer",
      signal: controller.signal,
    });
    let payload = null;
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }
    if (!res.ok) {
      return {
        ok: false,
        status: res.status,
        data: payload,
        error_code: `HTTP_${res.status}`,
        detail: "Text batch inference failed",
        aborted: false,
        timed_out: false,
      };
    }
    let maxTextProb = null;
    if (payload && Array.isArray(payload.probs)) {
      for (let i = 0; i < payload.probs.length; i++) {
        const p = payload.probs[i];
        if (typeof p === "number" && Number.isFinite(p)) {
          if (maxTextProb === null || p > maxTextProb) maxTextProb = p;
        }
      }
    }
    const textAction =
      payload && payload.skipped
        ? payload.reason === "cold_modal" || !payload.reason
          ? "SKIPPED_COLD"
          : "SKIPPED"
        : maxTextProb !== null && maxTextProb >= 0.5
          ? "BLUR"
          : "ALLOW";
    emitWebHudUpdate(sender.tab.id, {
      stream: "forum_text",
      action: textAction,
      host: safeHostnameFromUrl(authoritativeUrl),
      latency_ms: payload ? payload.latency_ms : undefined,
      cache_hit: false,
      source_mode: "text_batch",
      probs: maxTextProb !== null ? { max_text_prob: maxTextProb } : null,
      detail:
        payload && typeof payload.reason === "string" && payload.reason
          ? payload.reason
          : `${cleanedTexts.length} items`,
    });
    return {
      ok: true,
      status: res.status,
      data: payload,
      error_code: null,
      detail: null,
      aborted: false,
      timed_out: false,
    };
  } catch (err) {
    return {
      ok: false,
      status: 0,
      data: null,
      error_code: timedOut ? "CLIENT_TIMEOUT" : "NETWORK_ERROR",
      detail: err instanceof Error ? err.message : "Network error",
      aborted: false,
      timed_out: timedOut,
    };
  } finally {
    clearTimeout(timeoutId);
    untrackController(sender.tab.id, controller);
  }
}

/**
 * Handles ESCALATE_MEDIA_BATCH from media_feed_guard.js (Phase E2).
 * - Strict sender/URL/privacy checks (blocks email, chat, banking, LAN, /login).
 * - Session SHA-256 URL-hash cache (PE-W2, cap 1000, TTL 30 min).
 * - Fetches public images with PA-W1 pre/post-fetch LAN guard and credentials:"omit".
 * - Falls back to ONE captureVisibleTab() bbox crop on hotlink 403 failures (PE-W1).
 * - Zeroes all JPEG/batch buffers in finally.
 *
 * @param {any} message
 * @param {any} sender
 */
async function handleEscalateMediaBatch(message, sender) {
  if (
    !sender ||
    (chrome.runtime &&
      typeof chrome.runtime.id === "string" &&
      sender.id !== chrome.runtime.id) ||
    !sender.tab ||
    typeof sender.tab.id !== "number" ||
    sender.tab.id < 0 ||
    sender.frameId !== 0
  ) {
    return {
      ok: false,
      status: 403,
      data: null,
      error_code: "INVALID_SENDER",
      detail: "ESCALATE_MEDIA_BATCH must originate from a top-level content frame",
      aborted: false,
      timed_out: false,
    };
  }

  const settings = await getSettings();
  if (!settings.protectionEnabled || !settings.visualLayer4Enabled) {
    return {
      ok: true,
      status: 200,
      data: { skipped: true, reason: "disabled", results: [] },
      error_code: null,
      detail: null,
      aborted: false,
      timed_out: false,
    };
  }

  let initialTab;
  try {
    initialTab = await chrome.tabs.get(sender.tab.id);
  } catch {
    return {
      ok: false,
      status: 0,
      data: null,
      error_code: "TAB_UNAVAILABLE",
      detail: "Unable to read tab state",
      aborted: true,
      timed_out: false,
    };
  }

  const authoritativeUrl =
    initialTab && typeof initialTab.url === "string" ? initialTab.url : "";
  if (
    !authoritativeUrl ||
    typeof sender.tab.url !== "string" ||
    authoritativeUrl !== sender.tab.url
  ) {
    return {
      ok: false,
      status: 403,
      data: null,
      error_code: "URL_MISMATCH",
      detail: "Sender tab URL does not match authoritative tab URL",
      aborted: true,
      timed_out: false,
    };
  }

  if (!isAllowedForumTextUrlBg(authoritativeUrl)) {
    return {
      ok: false,
      status: 403,
      data: null,
      error_code: "SENSITIVE_URL_BLOCKED",
      detail: "Host or path is not eligible for media batch scanning",
      aborted: false,
      timed_out: false,
    };
  }

  const rawItems = message && Array.isArray(message.items) ? message.items : null;
  if (!rawItems || rawItems.length < 1 || rawItems.length > MEDIA_BATCH_MAX_ITEMS) {
    return {
      ok: false,
      status: 422,
      data: null,
      error_code: "INVALID_MEDIA_BATCH",
      detail: "items must contain 1..5 media objects",
      aborted: false,
      timed_out: false,
    };
  }

  const DATA_URL_JPEG_PREFIX = "data:image/jpeg;base64,";
  const MAX_ITEM_DATA_URL_LENGTH = 350000;
  const cachedResults = [];
  const uncachedItems = [];

  for (let i = 0; i < rawItems.length; i++) {
    const item = rawItems[i];
    if (!item || typeof item !== "object" || item.id === undefined || item.id === null) {
      continue;
    }
    const url = typeof item.url === "string" ? item.url.trim() : "";
    const hasValidUrl = Boolean(url && isAllowedPublicImageUrl(url));
    const rawDataUrl = typeof item.dataUrl === "string" ? item.dataUrl.trim() : "";
    const hasValidDataUrl = Boolean(
      rawDataUrl &&
        rawDataUrl.startsWith(DATA_URL_JPEG_PREFIX) &&
        rawDataUrl.length > DATA_URL_JPEG_PREFIX.length &&
        rawDataUrl.length <= MAX_ITEM_DATA_URL_LENGTH
    );
    const rect = item.rect && typeof item.rect === "object" ? item.rect : null;

    if (hasValidUrl) {
      const hash = await hashMediaUrl(url);
      const cachedProb = getMediaUrlCacheEntry(hash);
      if (cachedProb !== null) {
        cachedResults.push({ id: item.id, prob: cachedProb, cached: true });
      } else {
        uncachedItems.push({
          id: item.id,
          url,
          dataUrl: hasValidDataUrl ? rawDataUrl : null,
          hash,
          rect,
        });
      }
    } else if (hasValidDataUrl || rect) {
      // Posterless <video> dataUrl or cross-origin <iframe> rect fallback.
      // Never cache under null/empty URL keys.
      uncachedItems.push({
        id: item.id,
        url: null,
        dataUrl: hasValidDataUrl ? rawDataUrl : null,
        hash: null,
        rect,
      });
    } else {
      continue;
    }
  }

  if (uncachedItems.length === 0) {
    return {
      ok: true,
      status: 200,
      data: { skipped: false, results: cachedResults },
      error_code: null,
      detail: null,
      aborted: false,
      timed_out: false,
    };
  }

  const scanState = {
    abortToken: ++visualScanTokenSeq,
    expectedUrl: authoritativeUrl,
    windowId:
      initialTab && typeof initialTab.windowId === "number"
        ? initialTab.windowId
        : undefined,
    cancelled: false,
    abortController: trackController(sender.tab.id),
  };

  let mediaScanSet = activeMediaScans.get(sender.tab.id);
  if (!mediaScanSet) {
    mediaScanSet = new Set();
    activeMediaScans.set(sender.tab.id, mediaScanSet);
  }
  mediaScanSet.add(scanState);

  /** @type {Uint8Array[]} */
  let frames = [];
  /** @type {Array<{ id: any, hash: string | null }>} */
  const encodedMeta = [];
  /** @type {Array<{ id: any, url: string | null, dataUrl: string | null, hash: string | null, rect: any }>} */
  const missingForFallback = [];
  /** @type {Uint8Array | null} */
  let batchBytes = null;

  try {
    const fetchResults = await Promise.all(
      uncachedItems.map(async (item) => {
        if (item.dataUrl) {
          let bitmap = null;
          try {
            bitmap = await dataUrlToImageBitmap(item.dataUrl);
            if (bitmap && bitmap.width > 0 && bitmap.height > 0) {
              return await cropBitmapToJpegBytes(
                bitmap,
                0,
                0,
                bitmap.width,
                bitmap.height,
                VISUAL_JPEG_QUALITY
              );
            }
          } catch {
            // Fall through to URL or bbox fallback below.
          } finally {
            if (bitmap && typeof bitmap.close === "function") {
              bitmap.close();
            }
          }
        }
        if (item.url) {
          const encoded = await fetchAndEncodeImageUrls(
            [item.url],
            VISUAL_JPEG_QUALITY,
            scanState
          );
          return encoded.length > 0 ? encoded[0] : null;
        }
        return null;
      })
    );

    if (scanState.cancelled) {
      clearFrameBuffers(fetchResults);
      return {
        ok: false,
        status: 0,
        data: { results: cachedResults },
        error_code: "SCAN_CANCELLED",
        detail: "Media batch scan cancelled",
        aborted: true,
        timed_out: false,
      };
    }

    for (let i = 0; i < uncachedItems.length; i++) {
      const bytes = fetchResults[i];
      if (bytes instanceof Uint8Array && bytes.byteLength > 0) {
        frames.push(bytes);
        encodedMeta.push({ id: uncachedItems[i].id, hash: uncachedItems[i].hash });
      } else {
        missingForFallback.push(uncachedItems[i]);
      }
    }

    // PE-W1: Fallback to ONE captureVisibleTab() bbox crop for hotlink-403 items
    const vw =
      typeof message.viewportWidth === "number" ? message.viewportWidth : 0;
    const vh =
      typeof message.viewportHeight === "number" ? message.viewportHeight : 0;
    const cropCandidates = missingForFallback.filter(
      (it) => it.rect && normalizeClampedPlayerRect(it.rect, vw, vh) !== null
    );
    if (
      cropCandidates.length > 0 &&
      vw > 0 &&
      vh > 0 &&
      chrome.tabs &&
      typeof chrome.tabs.captureVisibleTab === "function"
    ) {
      let hasOriginPerm = true;
      if (
        chrome.permissions &&
        typeof chrome.permissions.contains === "function"
      ) {
        try {
          const parsedPage = new URL(authoritativeUrl);
          hasOriginPerm = await chrome.permissions.contains({
            origins: [`${parsedPage.origin}/*`],
          });
        } catch {
          hasOriginPerm = false;
        }
      }

      if (hasOriginPerm && !scanState.cancelled) {
        const fallbackIds = cropCandidates.map((c) => c.id);
        let unblurred = false;
        try {
          if (typeof chrome.tabs.sendMessage === "function") {
            try {
              await chrome.tabs.sendMessage(
                sender.tab.id,
                { type: "UNBLUR_MEDIA_FOR_FALLBACK", itemIds: fallbackIds },
                { frameId: 0 }
              );
              unblurred = true;
            } catch {
              // Content script may not handle fallback unblur in minimal mocks.
            }
          }
          if (unblurred) {
            const slept = await sleepForScan(FALLBACK_UNBLUR_YIELD_MS, scanState);
            if (!slept) {
              return {
                ok: false,
                status: 0,
                data: { results: cachedResults },
                error_code: "SCAN_CANCELLED",
                detail: "Media batch scan cancelled before capture",
                aborted: true,
                timed_out: false,
              };
            }
          }

          const tabOkBefore = await verifyActiveTabMatches(
            sender.tab.id,
            scanState.windowId,
            authoritativeUrl,
            scanState
          );
          if (tabOkBefore && !scanState.cancelled) {
            let dataUrl = null;
            try {
              dataUrl = await chrome.tabs.captureVisibleTab(scanState.windowId, {
                format: "jpeg",
                quality: VISUAL_CAPTURE_QUALITY,
              });
            } catch {
              dataUrl = null;
            }
            const tabOkAfter = dataUrl
              ? await verifyActiveTabMatches(
                  sender.tab.id,
                  scanState.windowId,
                  authoritativeUrl,
                  scanState
                )
              : false;
            if (dataUrl && tabOkAfter && !scanState.cancelled) {
              for (let i = 0; i < cropCandidates.length; i++) {
                const item = cropCandidates[i];
                try {
                  const cropped = await encodePlayerRectCrop(
                    dataUrl,
                    item.rect,
                    vw,
                    vh,
                    VISUAL_JPEG_QUALITY
                  );
                  if (cropped instanceof Uint8Array && cropped.byteLength > 0) {
                    frames.push(cropped);
                    encodedMeta.push({ id: item.id, hash: item.hash });
                  }
                } catch {
                  // Skip invalid crop box.
                }
              }
            }
            dataUrl = null;
          }
        } finally {
          if (unblurred && typeof chrome.tabs.sendMessage === "function") {
            try {
              await chrome.tabs.sendMessage(
                sender.tab.id,
                { type: "REBLUR_MEDIA_AFTER_FALLBACK", itemIds: fallbackIds },
                { frameId: 0 }
              );
            } catch {
              // Ignore teardown errors.
            }
          }
        }
      }
    }

    if (frames.length === 0) {
      return {
        ok: true,
        status: 200,
        data: { skipped: false, results: cachedResults },
        error_code: null,
        detail: null,
        aborted: false,
        timed_out: false,
      };
    }

    batchBytes = packVisualBinaryBatch(frames);

    // MAJOR-1: enforce <= 200 KB payload cap with fallback re-encode
    if (batchBytes.byteLength > VISUAL_MAX_PAYLOAD_BYTES) {
      batchBytes.fill(0);
      batchBytes = null;
      const previousFrames = frames;
      frames = [];
      try {
        frames = await reencodeFramesAtQuality(
          previousFrames,
          VISUAL_JPEG_FALLBACK_QUALITY
        );
      } finally {
        clearFrameBuffers(previousFrames);
      }
      if (frames.length === 0) {
        return {
          ok: true,
          status: 200,
          data: { skipped: true, reason: "no_frames", results: cachedResults },
          error_code: null,
          detail: null,
          aborted: false,
          timed_out: false,
        };
      }
      batchBytes = packVisualBinaryBatch(frames);
      if (batchBytes.byteLength > VISUAL_MAX_PAYLOAD_BYTES) {
        batchBytes.fill(0);
        batchBytes = null;
        return {
          ok: false,
          status: 413,
          data: { skipped: true, reason: "payload_too_large", results: cachedResults },
          error_code: "PAYLOAD_TOO_LARGE",
          detail: "Media batch payload exceeds 200 KB cap",
          aborted: false,
          timed_out: false,
        };
      }
    }

    const metaHeader = encodeVisualMetaHeader({
      mode: "static_tiles",
      score: clampVisualScore(message.score),
      wake_if_audible: Boolean(message.forumSuspicion),
    });
    const headers = {
      "Content-Type": "application/octet-stream",
      "X-ChildSafe-Meta": metaHeader,
    };
    if (settings.demoAccessCode) {
      headers["X-Demo-Code"] = settings.demoAccessCode;
    }

    const fetchController = new AbortController();
    let timedOut = false;
    const onScanAbort = () => fetchController.abort("scan_cancelled");
    scanState.abortController.signal.addEventListener("abort", onScanAbort, {
      once: true,
    });
    const timeoutId = setTimeout(() => {
      timedOut = true;
      fetchController.abort("media_batch_timeout");
    }, VISUAL_INFER_TIMEOUT_MS);

    let res = null;
    let payload = null;
    try {
      res = await fetch(`${settings.backendUrl}/api/v1/infer/visual-frame`, {
        method: "POST",
        headers,
        body: batchBytes,
        credentials: "omit",
        cache: "no-store",
        referrerPolicy: "no-referrer",
        signal: fetchController.signal,
      });
      try {
        payload = await res.json();
      } catch {
        payload = null;
      }
    } catch (err) {
      return {
        ok: false,
        status: 0,
        data: { results: cachedResults },
        error_code: scanState.cancelled
          ? "SCAN_CANCELLED"
          : timedOut
            ? "CLIENT_TIMEOUT"
            : "NETWORK_ERROR",
        detail: err instanceof Error ? err.message : "Network error",
        aborted: scanState.cancelled,
        timed_out: timedOut,
      };
    } finally {
      clearTimeout(timeoutId);
      scanState.abortController.signal.removeEventListener("abort", onScanAbort);
    }

    if (!res || !res.ok || !payload) {
      return {
        ok: false,
        status: res ? res.status : 0,
        data: { results: cachedResults },
        error_code: res ? `HTTP_${res.status}` : "NETWORK_ERROR",
        detail: "Media batch inference failed",
        aborted: false,
        timed_out: false,
      };
    }

    if (payload.skipped || payload.action === "SKIPPED_COLD") {
      emitWebHudUpdate(sender.tab.id, {
        stream: "media_batch",
        action: payload.action || "SKIPPED_COLD",
        host: safeHostnameFromUrl(authoritativeUrl),
        latency_ms: payload.latency_ms,
        cache_hit: Boolean(payload.cache_hit),
        source_mode: payload.source_mode || "media_batch",
        detail: payload.reason || "cold_modal",
      });
      return {
        ok: true,
        status: res.status,
        data: {
          skipped: true,
          action: payload.action || "SKIPPED_COLD",
          reason: payload.reason || "cold_modal",
          results: cachedResults,
        },
        error_code: null,
        detail: null,
        aborted: false,
        timed_out: false,
      };
    }

    const probs = Array.isArray(payload.tile_nsfw_probs)
      ? payload.tile_nsfw_probs
      : Array.isArray(payload.tile_scores)
        ? payload.tile_scores
        : [];
    const results = cachedResults.slice();
    let maxBatchProb = null;
    for (let i = 0; i < encodedMeta.length; i++) {
      const p = probs[i];
      if (typeof p === "number" && Number.isFinite(p)) {
        if (maxBatchProb === null || p > maxBatchProb) maxBatchProb = p;
        if (encodedMeta[i].hash) {
          setMediaUrlCacheEntry(encodedMeta[i].hash, p);
        }
        results.push({ id: encodedMeta[i].id, prob: p, cached: false });
      }
    }

    emitWebHudUpdate(sender.tab.id, {
      stream: "media_batch",
      action: payload.action || "ALLOW",
      host: safeHostnameFromUrl(authoritativeUrl),
      latency_ms: payload.latency_ms,
      cache_hit: Boolean(payload.cache_hit),
      source_mode: payload.source_mode || "media_batch",
      probs:
        maxBatchProb !== null
          ? { max_tile_nsfw: maxBatchProb }
          : payload.probs && typeof payload.probs === "object"
            ? payload.probs
            : undefined,
      detail: `${results.length} items`,
    });

    return {
      ok: true,
      status: res.status,
      data: {
        skipped: false,
        action: payload.action || "ALLOW",
        results,
      },
      error_code: null,
      detail: null,
      aborted: false,
      timed_out: false,
    };
  } finally {
    clearFrameBuffers(frames);
    if (batchBytes) {
      batchBytes.fill(0);
      batchBytes = null;
    }
    untrackController(sender.tab.id, scanState.abortController);
    const curSet = activeMediaScans.get(sender.tab.id);
    if (curSet) {
      curSet.delete(scanState);
      if (curSet.size === 0) activeMediaScans.delete(sender.tab.id);
    }
  }
}

/**
 * Handles GET_TAB_DIAGNOSTIC from popup UI.
 * Never exposes demoAccessCode or raw page/comment text.
 *
 * @param {any} message
 * @param {any} sender
 */
async function handleGetTabDiagnostic(message, sender) {
  if (!sender || sender.id !== chrome.runtime.id || sender.tab) {
    return {
      ok: false,
      status: 403,
      data: null,
      error_code: "INVALID_SENDER",
      detail: "GET_TAB_DIAGNOSTIC is restricted to extension UI",
      aborted: false,
      timed_out: false,
    };
  }

  const settings = await getSettings();
  let targetTab = null;

  if (typeof message.tabId === "number" && message.tabId >= 0) {
    try {
      targetTab = await chrome.tabs.get(message.tabId);
    } catch {
      targetTab = null;
    }
  } else if (chrome.tabs && typeof chrome.tabs.query === "function") {
    try {
      const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
      targetTab = Array.isArray(tabs) && tabs.length > 0 ? tabs[0] : null;
    } catch {
      targetTab = null;
    }
  }

  const tabId = targetTab && typeof targetTab.id === "number" ? targetTab.id : null;
  let hostname = "";
  if (targetTab && typeof targetTab.url === "string") {
    try {
      hostname = new URL(targetTab.url).hostname.toLowerCase();
    } catch {
      hostname = "";
    }
  }

  let guardDiag = null;
  let forumDiag = null;
  let mediaDiag = null;
  if (tabId !== null && chrome.tabs && typeof chrome.tabs.sendMessage === "function") {
    const [guardRes, forumRes, mediaRes] = await Promise.allSettled([
      chrome.tabs.sendMessage(
        tabId,
        { type: "GET_TAB_DIAGNOSTIC", target: "guard" },
        { frameId: 0 }
      ),
      chrome.tabs.sendMessage(
        tabId,
        { type: "GET_TAB_DIAGNOSTIC", target: "forum" },
        { frameId: 0 }
      ),
      chrome.tabs.sendMessage(
        tabId,
        { type: "GET_TAB_DIAGNOSTIC", target: "media" },
        { frameId: 0 }
      ),
    ]);
    if (
      guardRes.status === "fulfilled" &&
      guardRes.value &&
      guardRes.value.guard
    ) {
      guardDiag = guardRes.value.guard;
    }
    if (
      forumRes.status === "fulfilled" &&
      forumRes.value &&
      forumRes.value.forum
    ) {
      forumDiag = forumRes.value.forum;
    }
    if (
      mediaRes.status === "fulfilled" &&
      mediaRes.value &&
      mediaRes.value.media
    ) {
      mediaDiag = mediaRes.value.media;
    }
  }

  return {
    ok: true,
    status: 200,
    data: {
      tabId,
      hostname,
      sw: {
        protectionEnabled: settings.protectionEnabled,
        visualLayer4Enabled: settings.visualLayer4Enabled,
        forumTextGuardEnabled: settings.forumTextGuardEnabled,
        inVisualHostCache: hostname ? isHostInVisualCache(hostname) : false,
        inVisualSafeHostCache: hostname ? isHostInVisualSafeCache(hostname) : false,
        mutedByChildSafe: tabId !== null ? mutedByChildSafeTabs.has(tabId) : false,
        sensitiveUrlForCapture:
          targetTab && typeof targetTab.url === "string"
            ? isSensitiveUrlForCaptureBg(targetTab.url)
            : true,
        allowedForumTextUrl:
          targetTab && typeof targetTab.url === "string"
            ? isAllowedForumTextUrlBg(targetTab.url)
            : false,
      },
      guard: guardDiag,
      forum: forumDiag,
      media: mediaDiag,
    },
    error_code: null,
    detail: null,
    aborted: false,
    timed_out: false,
  };
}

/**
 * Selects timeout based on caller phase hint.
 * @param {string | undefined} phase
 * @param {number} fallbackMs
 * @returns {number}
 */
function resolveTimeoutMs(phase, fallbackMs) {
  if (phase === "waking_up") return TIMEOUT_MS.WAKING_UP;
  if (phase === "cold_start") return TIMEOUT_MS.COLD_START;
  if (phase === "steady_state") return TIMEOUT_MS.STEADY_STATE;
  return fallbackMs;
}

/**
 * Centralized message handler with strict SEC-5 sender.id and message allowlist checks.
 */
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  // SEC-5: reject messages from external extensions or web pages.
  if (!sender || sender.id !== chrome.runtime.id) {
    return false;
  }

  if (!message || typeof message !== "object" || !ALLOWED_MESSAGE_TYPES.has(message.type)) {
    sendResponse({
      ok: false,
      status: 0,
      data: null,
      error_code: "INVALID_MESSAGE",
      detail: "Unsupported message type",
      aborted: false,
      timed_out: false,
    });
    return false;
  }

  const tabId = sender.tab && typeof sender.tab.id === "number" ? sender.tab.id : message.tabId;

  if (message.type === "ABORT_TAB") {
    abortTabRequests(tabId);
    sendResponse({
      ok: true,
      status: 200,
      data: { aborted: true },
      error_code: null,
      detail: null,
      aborted: false,
      timed_out: false,
    });
    return false;
  }

  (async () => {
    switch (message.type) {
      case "GET_READY": {
        return backendFetch({
          path: "/readyz",
          method: "GET",
          timeoutMs: resolveTimeoutMs(message.phase, TIMEOUT_MS.READY),
          tabId,
          maxRetries: 0,
        });
      }

      case "PREPARE_VIDEO": {
        const p = message.payload || {};
        if (!YOUTUBE_VIDEO_ID_RE.test(p.video_id || "")) {
          return {
            ok: false,
            status: 422,
            data: null,
            error_code: "INVALID_VIDEO_ID",
            detail: "Invalid YouTube video_id",
            aborted: false,
            timed_out: false,
          };
        }
        return backendFetch({
          path: "/api/v1/video/prepare",
          method: "POST",
          body: {
            session_id: p.session_id,
            source: "youtube",
            video_id: p.video_id,
            start_sec: typeof p.start_sec === "number" ? p.start_sec : 0.0,
            audio_lang: typeof p.audio_lang === "string" ? p.audio_lang : null,
          },
          timeoutMs: resolveTimeoutMs(message.phase, TIMEOUT_MS.COLD_START),
          tabId,
          maxRetries: 1,
        });
      }

      case "INFER_AV": {
        const p = message.payload || {};
        if (!YOUTUBE_VIDEO_ID_RE.test(p.video_id || "")) {
          return {
            ok: false,
            status: 422,
            data: null,
            error_code: "INVALID_VIDEO_ID",
            detail: "Invalid YouTube video_id",
            aborted: false,
            timed_out: false,
          };
        }
        return backendFetch({
          path: "/api/v1/infer/av",
          method: "POST",
          body: {
            session_id: p.session_id,
            source: "youtube",
            video_id: p.video_id,
            timestamp_sec: p.timestamp_sec,
            window_sec: 2.0,
            priority: p.priority === "safe_start" ? "safe_start" : "normal",
            is_seek: Boolean(p.is_seek),
            is_ad: Boolean(p.is_ad),
            playback_rate: typeof p.playback_rate === "number" ? p.playback_rate : 1.0,
            audio_lang: typeof p.audio_lang === "string" ? p.audio_lang : null,
          },
          timeoutMs: resolveTimeoutMs(
            message.phase,
            p.priority === "safe_start" ? TIMEOUT_MS.COLD_START : TIMEOUT_MS.STEADY_STATE
          ),
          tabId,
          maxRetries: p.priority === "safe_start" ? 0 : 1,
        });
      }

      case "INFER_TRANSCRIPT": {
        const p = message.payload || {};
        if (!YOUTUBE_VIDEO_ID_RE.test(p.video_id || "")) {
          return {
            ok: false,
            status: 422,
            data: null,
            error_code: "INVALID_VIDEO_ID",
            detail: "Invalid YouTube video_id",
            aborted: false,
            timed_out: false,
          };
        }
        return backendFetch({
          path: "/api/v1/infer/transcript",
          method: "POST",
          body: {
            session_id: p.session_id,
            source: "youtube",
            video_id: p.video_id,
            chunk_start_sec: p.chunk_start_sec,
            chunk_end_sec: p.chunk_end_sec,
            overlap_sec: 2.0,
            is_ad: Boolean(p.is_ad),
            audio_lang: typeof p.audio_lang === "string" ? p.audio_lang : null,
          },
          timeoutMs: resolveTimeoutMs(message.phase, TIMEOUT_MS.COLD_START),
          tabId,
          maxRetries: 0,
        });
      }

      case "RESET_SESSION": {
        const p = message.payload || {};
        if (!YOUTUBE_VIDEO_ID_RE.test(p.video_id || "")) {
          return {
            ok: false,
            status: 422,
            data: null,
            error_code: "INVALID_VIDEO_ID",
            detail: "Invalid YouTube video_id",
            aborted: false,
            timed_out: false,
          };
        }
        if (
          p.reason === "tab_closed" &&
          typeof tabId === "number" &&
          tabVideoIds.get(tabId) === p.video_id
        ) {
          tabVideoIds.delete(tabId);
        }
        return backendFetch({
          path: "/api/v1/session/reset",
          method: "POST",
          body: {
            session_id: p.session_id,
            source: "youtube",
            video_id: p.video_id,
            reason: typeof p.reason === "string" ? p.reason : "seek",
          },
          timeoutMs: TIMEOUT_MS.STEADY_STATE,
          tabId,
          maxRetries: 0,
        });
      }

      case "GET_VIDEO_STATUS": {
        const videoId = message.video_id || "";
        if (!YOUTUBE_VIDEO_ID_RE.test(videoId)) {
          return {
            ok: false,
            status: 422,
            data: null,
            error_code: "INVALID_VIDEO_ID",
            detail: "Invalid YouTube video_id",
            aborted: false,
            timed_out: false,
          };
        }
        return backendFetch({
          path: `/api/v1/video/${encodeURIComponent(videoId)}/status`,
          method: "GET",
          timeoutMs: TIMEOUT_MS.STEADY_STATE,
          tabId,
          maxRetries: 0,
        });
      }

      case "GET_VIDEO_CAPTIONS": {
        const videoId = message.video_id || "";
        if (!YOUTUBE_VIDEO_ID_RE.test(videoId)) {
          return {
            ok: false,
            status: 422,
            data: { video_id: videoId, beep_spans: [] },
            error_code: "INVALID_VIDEO_ID",
            detail: "Invalid YouTube video_id",
            aborted: false,
            timed_out: false,
          };
        }
        const res = await backendFetch({
          path: `/api/v1/video/${encodeURIComponent(videoId)}/captions`,
          method: "GET",
          timeoutMs: TIMEOUT_MS.CAPTIONS,
          tabId,
          maxRetries: 0,
        });
        if (!res.ok || res.status !== 200 || !res.data) {
          return {
            ok: false,
            status: res.status,
            data: { video_id: videoId, beep_spans: [] },
            error_code: res.error_code,
            detail: res.detail,
            aborted: res.aborted,
            timed_out: res.timed_out,
          };
        }
        return {
          ok: true,
          status: 200,
          data: {
            video_id: videoId,
            beep_spans: Array.isArray(res.data.beep_spans)
              ? res.data.beep_spans
              : [],
          },
          error_code: null,
          detail: null,
          aborted: false,
          timed_out: false,
        };
      }

      case "BLOCK_ADULT_PAGE": {
        if (sender.frameId !== 0) {
          return {
            ok: false,
            status: 403,
            data: null,
            error_code: "INVALID_SENDER",
            detail: "BLOCK_ADULT_PAGE must originate from top frame",
            aborted: false,
            timed_out: false,
          };
        }
        const settings = await getSettings();
        const blockCategory =
          message.category === "adult_forum_comments"
            ? "adult_forum_comments"
            : message.category === "adult_visual"
              ? "adult_visual"
              : "adult_heuristic";
        if (
          !settings.protectionEnabled ||
          (blockCategory === "adult_forum_comments" && !settings.forumTextGuardEnabled) ||
          (blockCategory === "adult_visual" && !settings.visualLayer4Enabled)
        ) {
          return {
            ok: true,
            status: 200,
            data: { blocked: false },
            error_code: null,
            detail: null,
            aborted: false,
            timed_out: false,
          };
        }

        let domain =
          typeof message.domain === "string" && message.domain.trim()
            ? message.domain.trim().toLowerCase()
            : "";
        if (!domain && sender.tab && typeof sender.tab.url === "string") {
          try {
            domain = new URL(sender.tab.url).hostname.toLowerCase();
          } catch {
            domain = "";
          }
        }
        if (!domain) {
          domain = "unknown";
        }

        if (typeof tabId === "number" && tabId >= 0) {
          markTabBlocked(tabId);
          await redirectTabToBlocked(tabId, domain, blockCategory);
        }

        return {
          ok: true,
          status: 200,
          data: { blocked: true },
          error_code: null,
          detail: null,
          aborted: false,
          timed_out: false,
        };
      }

      case "ESCALATE_VISUAL_SCAN": {
        return handleEscalateVisualScan(
          message,
          sender,
          sender.tab && typeof sender.tab.id === "number" ? sender.tab.id : undefined
        );
      }

      case "MUTE_CURRENT_TAB": {
        if (
          !sender ||
          !sender.tab ||
          typeof sender.tab.id !== "number" ||
          sender.tab.id < 0 ||
          sender.frameId !== 0
        ) {
          return {
            ok: false,
            status: 403,
            data: null,
            error_code: "INVALID_SENDER",
            detail: "MUTE_CURRENT_TAB must originate from a top-level content frame",
            aborted: false,
            timed_out: false,
          };
        }
        const muteSettings = await getSettings();
        if (!muteSettings.protectionEnabled) {
          return {
            ok: true,
            status: 200,
            data: { muted: false, reason: "disabled" },
            error_code: null,
            detail: null,
            aborted: false,
            timed_out: false,
          };
        }
        await muteTabByChildSafe(sender.tab.id, sender.tab.url || "");
        return {
          ok: true,
          status: 200,
          data: { muted: true },
          error_code: null,
          detail: null,
          aborted: false,
          timed_out: false,
        };
      }

      case "INFER_TEXT_BATCH": {
        return handleInferTextBatch(message, sender);
      }

      case "ESCALATE_MEDIA_BATCH": {
        return handleEscalateMediaBatch(message, sender);
      }

      case "GET_TAB_DIAGNOSTIC": {
        return handleGetTabDiagnostic(message, sender);
      }

      case "START_TAB_CAPTURE": {
        return handleStartTabCapture(message, sender);
      }

      case "STOP_TAB_CAPTURE": {
        if (sender.tab) {
          return {
            ok: false,
            status: 403,
            data: null,
            error_code: "INVALID_SENDER",
            detail: "STOP_TAB_CAPTURE must originate from extension UI",
            aborted: false,
            timed_out: false,
          };
        }
        return stopTabCapture();
      }

      case "GET_TAB_CAPTURE_STATUS": {
        if (sender.tab) {
          return {
            ok: false,
            status: 403,
            data: null,
            error_code: "INVALID_SENDER",
            detail: "GET_TAB_CAPTURE_STATUS must originate from extension UI",
            aborted: false,
            timed_out: false,
          };
        }
        const isDrm =
          activeTabCapture
            ? Boolean(activeTabCapture.drmDetected)
            : typeof message.tabId === "number" && lastDrmDetectedTabId === message.tabId;
        return {
          ok: true,
          status: 200,
          data: activeTabCapture
            ? {
                active: true,
                tabId: activeTabCapture.tabId,
                sessionId: activeTabCapture.sessionId,
                videoId: activeTabCapture.videoId,
                origin: activeTabCapture.origin,
                drmDetected: isDrm,
              }
            : {
                active: false,
                tabId: null,
                sessionId: null,
                videoId: null,
                origin: null,
                drmDetected: isDrm,
              },
          error_code: null,
          detail: null,
          aborted: false,
          timed_out: false,
        };
      }

      case "OFFSCREEN_HEARTBEAT": {
        return handleOffscreenHeartbeat(message, sender);
      }

      case "TAB_CAPTURE_HARD_BLOCK": {
        return handleTabCaptureHardBlock(message, sender);
      }

      case "TAB_CAPTURE_HUD_TELEMETRY": {
        if (
          !sender ||
          (chrome.runtime &&
            typeof chrome.runtime.id === "string" &&
            sender.id !== chrome.runtime.id) ||
          sender.tab ||
          !activeTabCapture ||
          message.tabId !== activeTabCapture.tabId ||
          message.sessionId !== activeTabCapture.sessionId
        ) {
          return { ok: false, status: 403, error_code: "INVALID_SENDER" };
        }
        if (demoHudEnabledMemory) {
          emitWebHudUpdate(activeTabCapture.tabId, {
            stream: "av_chunk",
            action:
              typeof message.action === "string" && message.action
                ? message.action
                : "ALLOW",
            host: safeHostnameFromUrl(activeTabCapture.origin),
            latency_ms: message.latency_ms,
            cache_hit: Boolean(message.cache_hit),
            source_mode:
              typeof message.source_mode === "string" && message.source_mode
                ? message.source_mode
                : "tab_capture",
            probs:
              message.probs && typeof message.probs === "object"
                ? message.probs
                : undefined,
            detail:
              typeof message.detail === "string" && message.detail
                ? message.detail
                : undefined,
          });
        }
        return { ok: true, status: 200, data: { accepted: true } };
      }

      case "GET_WEB_HUD_LAST": {
        if (
          !sender ||
          !sender.tab ||
          !Number.isInteger(sender.tab.id) ||
          sender.tab.id < 0 ||
          sender.frameId !== 0
        ) {
          return { ok: false, status: 403, error_code: "INVALID_SENDER" };
        }
        return {
          ok: true,
          status: 200,
          data: demoHudEnabledMemory
            ? lastWebHudByTabId.get(sender.tab.id) || null
            : null,
        };
      }

      case "TAB_CAPTURE_DRM_DETECTED": {
        if (
          !sender ||
          (chrome.runtime &&
            typeof chrome.runtime.id === "string" &&
            sender.id !== chrome.runtime.id) ||
          sender.tab ||
          !activeTabCapture ||
          message.tabId !== activeTabCapture.tabId ||
          message.sessionId !== activeTabCapture.sessionId
        ) {
          return { ok: false, status: 403, error_code: "INVALID_SENDER" };
        }
        activeTabCapture.drmDetected = true;
        lastDrmDetectedTabId = activeTabCapture.tabId;
        await stopTabCapture();
        return {
          ok: true,
          status: 200,
          data: { stopped: true, drmDetected: true },
          error_code: null,
          detail: null,
          aborted: false,
          timed_out: false,
        };
      }

      default:
        return {
          ok: false,
          status: 0,
          data: null,
          error_code: "INVALID_MESSAGE",
          detail: "Unsupported message type",
          aborted: false,
          timed_out: false,
        };
    }
  })()
    .then((result) => sendResponse(result))
    .catch((err) =>
      sendResponse({
        ok: false,
        status: 0,
        data: null,
        error_code: "INTERNAL_ERROR",
        detail: err instanceof Error ? err.message : "Background handler error",
        aborted: false,
        timed_out: false,
      })
    );

  return true;
});

globalThis.__ChildSafeBackgroundTest = {
  VISUAL_HOST_CACHE_KEY,
  VISUAL_HOST_CACHE_TTL_MS,
  VISUAL_HOST_CACHE_MAX_ENTRIES,
  VISUAL_DNR_RULE_ID_START,
  VISUAL_DNR_RULE_ID_MAX,
  VISUAL_SAFE_HOST_CACHE_KEY,
  VISUAL_SAFE_HOST_CACHE_TTL_MS,
  VISUAL_SAFE_HOST_CACHE_MAX_ENTRIES,
  VISUAL_JPEG_QUALITY,
  VISUAL_JPEG_FALLBACK_QUALITY,
  VISUAL_SCAN_COOLDOWN_MS,
  MAX_VISUAL_SCANS_PER_PAGE,
  VISUAL_BURST_FRAMES,
  VISUAL_BURST_INTERVAL_MS,
  VISUAL_MAX_PAYLOAD_BYTES,
  encodeVisualMetaHeader,
  clampVisualScore,
  packVisualBinaryBatch,
  clearFrameBuffers,
  shouldPersistVisualBlock,
  persistVisualBlockedHost,
  syncVisualHostCacheFromStorage,
  isHostInVisualCache,
  persistVisualSafeHost,
  syncVisualSafeHostCacheFromStorage,
  isHostInVisualSafeCache,
  syncDnrRuleset,
  syncVisualHostDynamicDnrRules,
  MANAGED_RULESET_IDS,
  SAFESEARCH_RULESET_ID,
  fetchAndEncodeImageUrls,
  isFastSafeHost,
  isLocalHelperUrl,
  isLocalHelperBackendUrl,
  parseRetryAfterMs,
  backendFetch,
  checkHostnameAndRedirect,
  loadOfflineLongtailSet,
  isPrivateOrLocalHostBg,
  isSafeHostBg,
  hasSensitivePathSegmentBg,
  isSensitiveUrlForCaptureBg,
  normalizeClampedPlayerRect,
  encodePlayerRectCrop,
  handleEscalateVisualScan,
  handleInferTextBatch,
  handleEscalateMediaBatch,
  hashMediaUrl,
  mediaUrlScoreCache,
  handleGetTabDiagnostic,
  isAllowedForumTextUrlBg,
  isEligibleForTabCapture,
  handleStartTabCapture,
  stopTabCapture,
  handleOffscreenHeartbeat,
  handleTabCaptureHardBlock,
  getActiveTabCapture,
  cancelVisualScan,
  cancelAllVisualScans,
  activeVisualScans,
  activeMediaScans,
  visualScanStats,
  playerWatchStats,
  tabAudibleSince,
  mutedByChildSafeTabs,
  mutedUrlByTab,
  visualBlockedUrlsByHost,
  emitWebHudUpdate,
  lastWebHudByTabId,
  setDemoHudEnabledForTest: (v) => {
    demoHudEnabledMemory = Boolean(v);
    if (!demoHudEnabledMemory) lastWebHudByTabId.clear();
  },
  getDemoHudEnabledForTest: () => demoHudEnabledMemory,
};
