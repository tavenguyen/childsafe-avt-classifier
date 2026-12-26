/**
 * ChildSafe AVT Guard - Background Service Worker (MV3)
 *
 * Centralizes all outbound fetch() calls, enforces SEC-5 message sender
 * verification and backend URL allowlisting, runs Layer-2 hostname URL checks
 * on webNavigation.onCommitted, and dispatches early /video/prepare requests.
 */

const DEFAULT_BACKEND_URL =
  "https://tavenguyen--childsafe-avt-backend-childsafebackend-web.us-east.modal.run";
const URL_CACHE_TTL_MS = 10 * 60 * 1000; // 10 min
const URL_CACHE_PREFIX = "url_check:";
const STATIC_RULESET_ID = "childsafe_static_blocklist";
const OFFLINE_LONGTAIL_PATH = "rules/blocklist_longtail.txt";
const POPUNDER_BLOCK_TTL_MS = 5_000; // 5 s popunder correlation window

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
]);

/** @type {Map<number, Set<AbortController>>} */
const tabControllers = new Map();

/** @type {Map<number, string>} */
const tabSessionIds = new Map();

/** @type {Map<number, string>} */
const tabVideoIds = new Map();

/** @type {Map<number, number>} */
const recentlyBlockedTabs = new Map();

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
async function redirectTabToBlocked(tabId, hostname, category) {
  if (typeof tabId !== "number" || tabId < 0) return;
  const redirectUrl =
    chrome.runtime.getURL("blocked.html") +
    "?domain=" +
    encodeURIComponent(hostname || "unknown") +
    "&category=" +
    encodeURIComponent(category || "unsafe");
  try {
    await chrome.tabs.update(tabId, { url: redirectUrl });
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
 * @returns {Promise<{backendUrl: string, demoAccessCode: string, demoHudEnabled: boolean, beepMode: string, protectionEnabled: boolean}>}
 */
async function getSettings() {
  const stored = await chrome.storage.local.get({
    backendUrl: DEFAULT_BACKEND_URL,
    demoAccessCode: "",
    demoHudEnabled: false,
    beepMode: "beep",
    protectionEnabled: true,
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
  };
}

/**
 * Syncs the static declarativeNetRequest blocklist ruleset with protectionEnabled.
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
    await chrome.declarativeNetRequest.updateEnabledRulesets({
      enableRulesetIds: enabled ? [STATIC_RULESET_ID] : [],
      disableRulesetIds: enabled ? [] : [STATIC_RULESET_ID],
    });
  } catch {
    // Ignore errors when ruleset is unavailable or unchanged.
  }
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

        // Do not retry non-retryable client errors or structured domain errors.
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
            error_code: "NETWORK_ERROR",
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

/**
 * Checks a hostname via chrome.storage.session cache (TTL 10 min) or POST /api/v1/url/check.
 * Sends ONLY the hostname (never path or query).
 *
 * @param {string} hostname
 * @param {number} tabId
 */
async function checkHostnameAndRedirect(hostname, tabId) {
  const settings = await getSettings();
  if (!settings.protectionEnabled) return;

  // Offline Layer 2: check in-memory long-tail blocklist before any network call.
  const offlineSet = await loadOfflineLongtailSet();
  if (matchesOfflineLongtail(hostname, offlineSet)) {
    markTabBlocked(tabId);
    const offlineCacheKey = `${URL_CACHE_PREFIX}${hostname}`;
    try {
      await chrome.storage.session.set({
        [offlineCacheKey]: {
          blocked: true,
          category: "adult_offline",
          expiresAt: Date.now() + URL_CACHE_TTL_MS,
        },
      });
    } catch {
      // Ignore session storage quota errors.
    }
    await redirectTabToBlocked(tabId, hostname, "adult_offline");
    return;
  }

  const cacheKey = `${URL_CACHE_PREFIX}${hostname}`;
  let cached = null;
  try {
    const entry = await chrome.storage.session.get(cacheKey);
    const val = entry[cacheKey];
    if (val && typeof val.expiresAt === "number" && val.expiresAt > Date.now()) {
      cached = val;
    }
  } catch {
    cached = null;
  }

  let blocked = false;
  let category = null;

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

    if (!result.ok || !result.data) return;

    blocked = Boolean(result.data.blocked);
    category =
      typeof result.data.category === "string" ? result.data.category : null;

    try {
      await chrome.storage.session.set({
        [cacheKey]: {
          blocked,
          category,
          expiresAt: Date.now() + URL_CACHE_TTL_MS,
        },
      });
    } catch {
      // Ignore session storage quota errors.
    }
  }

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

chrome.tabs.onRemoved.addListener((tabId) => {
  sendTabClosedReset(tabId);
  abortTabRequests(tabId);
  tabSessionIds.delete(tabId);
  recentlyBlockedTabs.delete(tabId);
});

// Keep static DNR ruleset aligned with protectionEnabled across SW init and changes.
getSettings()
  .then((settings) => syncDnrRuleset(settings.protectionEnabled))
  .catch(() => {});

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
    if (areaName !== "local" || !changes.protectionEnabled) return;
    syncDnrRuleset(changes.protectionEnabled.newValue !== false).catch(() => {});
  });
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
        const settings = await getSettings();
        if (!settings.protectionEnabled) {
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
          await redirectTabToBlocked(tabId, domain, "adult_heuristic");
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
