/**
 * ChildSafe AVT Guard - YouTube Adapter
 *
 * Implements ChildSafeBaseAdapter for YouTube /watch?v= and /shorts/ URLs:
 * - Ad detection via .ad-showing on #movie_player / #shorts-player
 * - Seek debounce (120 ms) -> RESET_SESSION + Safe Curtain
 * - Look-ahead Scheduler (2.0 s AV windows; 8.0 s Transcript chunks, stride 6.0 s, overlap 2.0 s)
 * - In-flight deduplication Sets, video.duration bounds (Shorts-safe)
 * - TRANSCRIPT_WARMING_UP (503) background retry in 2 s without Safe Curtain
 * - SPA navigation (yt-navigate-finish) + MutationObserver fallback (up to 5 s)
 */
(() => {
  "use strict";

  const BaseAdapter = globalThis.ChildSafeBaseAdapter;

  const VIDEO_ID_RE = /^[A-Za-z0-9_-]{11}$/;
  const BCP47_HINT_RE = /^[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})?$/;

  const AV_WINDOW_SEC = 2.0;
  const AV_LOOKAHEAD_WINDOWS = 3; // 6.0 s ahead of currentTime
  const MAX_INFLIGHT_AV_WINDOWS = 2;
  const MAX_VERIFIED_SAFE_WINDOWS = 2_000;
  const TRANSCRIPT_CHUNK_SEC = 8.0;
  const TRANSCRIPT_STRIDE_SEC = 6.0;
  const TRANSCRIPT_OVERLAP_SEC = 2.0;

  const SEEK_DEBOUNCE_MS = 120;
  const SCHEDULER_INTERVAL_MS = 500;
  const TRANSCRIPT_WARMUP_RETRY_MS = 2_000;
  const TRANSCRIPT_RATE_LIMIT_MIN_MS = 3_000;
  const TRANSCRIPT_RATE_LIMIT_MAX_MS = 15_000;
  const TRANSCRIPT_SAFE_START_WAIT_MS = 2_500;
  const PLAYER_WAIT_TIMEOUT_MS = 5_000;
  const READY_CACHE_MS = 60_000;
  const READY_MAX_ATTEMPTS = 3;
  const BOUNDARY_PREFETCH_OFFSET_SEC = 1.2;
  const SEEKING_WATCHDOG_MS = 5_000;
  const INFLIGHT_AV_WATCHDOG_MS = 20_000;
  const INFLIGHT_TR_WATCHDOG_MS = 25_000;
  const BOOTSTRAP_RETRY_BACKOFF_MS = [3_000, 6_000, 12_000];
  const HELPER_OFFLINE_RETRY_DELAYS_MS = [1_000, 2_000];
  const TERMINAL_ERROR_CODES = new Set([
    "YOUTUBE_BOT_BLOCKED",
    "UNSUPPORTED_LIVESTREAM",
    "DEMO_ONLY_RESTRICTED",
    "VIDEO_UNAVAILABLE",
    "HELPER_OFFLINE",
    "UPSTREAM_UNREACHABLE",
  ]);

  const SAFE_CACHE_KEY = "localSafeSeenCache";
  const SAFE_CACHE_VERSION = "av_v3+tr_v7:causal_fusion_v3";
  const SAFE_CACHE_TTL_MS = 72 * 60 * 60 * 1000; // 72 giờ
  const SAFE_CACHE_MAX_ENTRIES = 200;

  class ChildSafeYouTubeAdapter extends BaseAdapter {
    constructor(callbacks = {}) {
      super(callbacks);

      /** @type {HTMLElement | null} */
      this.playerEl = null;
      /** @type {HTMLVideoElement | null} */
      this.videoEl = null;

      /** @type {number | null} */
      this.schedulerTimer = null;
      /** @type {number | null} */
      this.seekDebounceTimer = null;
      /** @type {number | null} */
      this.transcriptRetryTimer = null;
      /** @type {number | null} */
      this.transcriptSafeStartTimer = null;
      /** @type {MutationObserver | null} */
      this.playerObserver = null;
      /** @type {number | null} */
      this.playerWaitTimer = null;
      /** @type {number | null} */
      this.bootstrapRetryTimer = null;
      this.bootstrapRetryCount = 0;
      /** @type {number | null} */
      this.helperOfflineRetryTimer = null;
      /** @type {(() => void) | null} */
      this.helperOfflineRetryCancel = null;

      this.isHardBlocked = false;
      this.isSpecialNotice = false;
      this.isColdStart = true;
      this.isSeeking = false;
      this.seekingSinceMs = 0;
      this.pendingSeekReset = false;
      this.wasAdShowing = false;
      this.isLivestream = false;
      this.isLivestreamBypassed = false;
      this.usingLocalSafeCache = false;
      this.safeCachePromoted = false;
      this.captionsPreloadSettled = false;
      this.serverReady = false;
      this.lastReadyAt = 0;
      this.consecutiveAvErrors = 0;
      this.navigationGen = 0;
      this.seekGen = 0;
      this.inFlightTokenSeq = 0;

      /** @type {Set<number>} */
      this.inFlightWindows = new Set();
      /** @type {Map<number, { token: number, startedAt: number }>} */
      this.inFlightWindowMeta = new Map();
      /** @type {Set<number>} */
      this.completedWindows = new Set();
      /** @type {Set<number>} */
      this.verifiedSafeWindows = new Set();
      /** @type {Set<number>} */
      this.inFlightChunks = new Set();
      /** @type {Map<number, { token: number, startedAt: number }>} */
      this.inFlightChunkMeta = new Map();
      /** @type {Set<number>} */
      this.completedChunks = new Set();

      // Session-lifetime coverage tracking for Tier-1 Local SAFE_SEEN cache.
      /** @type {Set<number>} */
      this.completedAvWindows = new Set();
      /** @type {Set<number>} */
      this.realGpuAvWindows = new Set();
      /** @type {Set<number>} */
      this.completedTrChunks = new Set();
      this.sawHardBlock = false;
      this.sawBeepOrMute = false;
      this.maxProbSeen = 0;
      this.transcriptWarmingOrFailed = false;
      this.transcriptBackoffUntil = 0;
      this.transcriptRateLimitStrikes = 0;
      this.waitingForTranscriptChunkIdx = null;
      this.pendingSafeStartAction = null;

      this._onNavigateFinish = this._handleNavigateFinish.bind(this);
      this._onSeeking = this._handleSeeking.bind(this);
      this._onSeeked = this._handleSeeked.bind(this);
      this._onPlay = this._handlePlay.bind(this);
      this._onEnded = this._handleEnded.bind(this);
    }

    /**
     * Extracts a validated 11-char video_id from /watch?v= or /shorts/.
     * @param {string} rawUrl
     * @returns {string | null}
     */
    extractVideoId(rawUrl = globalThis.location ? globalThis.location.href : "") {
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

      return candidate && VIDEO_ID_RE.test(candidate) ? candidate : null;
    }

    /**
     * Checks whether a DOM element is connected and currently visible.
     * @param {HTMLElement | null} el
     * @returns {boolean}
     */
    _isVisible(el) {
      return Boolean(el && el.isConnected && (el.offsetWidth > 0 || el.offsetHeight > 0));
    }

    /**
     * Finds the route-appropriate visible player (#shorts-player on /shorts/,
     * #movie_player on /watch), falling back to visible alternate or either DOM node.
     * @returns {HTMLElement | null}
     */
    getPlayerElement() {
      const watchPlayer = document.getElementById("movie_player");
      const shortsPlayer = document.getElementById("shorts-player");
      const isShorts = Boolean(
        globalThis.location &&
          typeof globalThis.location.pathname === "string" &&
          globalThis.location.pathname.startsWith("/shorts/")
      );

      if (isShorts) {
        if (this._isVisible(shortsPlayer)) return shortsPlayer;
        if (this._isVisible(watchPlayer)) return watchPlayer;
        return shortsPlayer || watchPlayer || null;
      }

      if (this._isVisible(watchPlayer)) return watchPlayer;
      if (this._isVisible(shortsPlayer)) return shortsPlayer;
      return watchPlayer || shortsPlayer || null;
    }

    /**
     * Returns the active HTMLVideoElement inside the YouTube player.
     * @returns {HTMLVideoElement | null}
     */
    getVideoElement() {
      const isShorts = Boolean(
        globalThis.location &&
          typeof globalThis.location.pathname === "string" &&
          globalThis.location.pathname.startsWith("/shorts/")
      );
      if (isShorts) {
        const activeShortsVideo = document.querySelector("ytd-reel-video-renderer[is-active] video");
        if (activeShortsVideo) return activeShortsVideo;
      }
      const player = this.playerEl || this.getPlayerElement();
      if (player) {
        const video = player.querySelector("video");
        if (video) return video;
      }
      return document.querySelector("video.html5-main-video") || document.querySelector("video");
    }

    /**
     * Safely reads an optional BCP-47 audio language hint.
     * @returns {string | null}
     */
    getAudioLang() {
      const htmlLang = document.documentElement && document.documentElement.lang;
      if (typeof htmlLang === "string") {
        const primary = htmlLang.trim().split(/[-_]/)[0];
        if (BCP47_HINT_RE.test(htmlLang.trim())) return htmlLang.trim();
        if (BCP47_HINT_RE.test(primary)) return primary;
      }
      return null;
    }

    /**
     * Detects YouTube ad playback via .ad-showing class on player container.
     * @returns {boolean}
     */
    isAdShowing() {
      const player = this.playerEl || this.getPlayerElement();
      if (!player) return false;
      return (
        player.classList.contains("ad-showing") ||
        player.classList.contains("ad-interrupting")
      );
    }

    /**
     * Returns clamped playback rate in [0.25, 4.0].
     * @returns {number}
     */
    getPlaybackRate() {
      const v = this.videoEl || this.getVideoElement();
      const rate = v && Number.isFinite(v.playbackRate) ? v.playbackRate : 1.0;
      return Math.min(4.0, Math.max(0.25, rate));
    }

    /**
     * Sends a message to background.js via chrome.runtime.sendMessage.
     * @param {object} msg
     * @returns {Promise<any>}
     */
    _sendMessage(msg) {
      return new Promise((resolve) => {
        try {
          chrome.runtime.sendMessage(msg, (response) => {
            if (chrome.runtime.lastError) {
              resolve({
                ok: false,
                status: 0,
                data: null,
                error_code: "RUNTIME_ERROR",
                detail: chrome.runtime.lastError.message || "Extension runtime error",
                aborted: false,
                timed_out: false,
              });
              return;
            }
            resolve(
              response || {
                ok: false,
                status: 0,
                data: null,
                error_code: "EMPTY_RESPONSE",
                detail: "No response from background worker",
                aborted: false,
                timed_out: false,
              }
            );
          });
        } catch (err) {
          resolve({
            ok: false,
            status: 0,
            data: null,
            error_code: "RUNTIME_ERROR",
            detail: err instanceof Error ? err.message : "Failed to send message",
            aborted: false,
            timed_out: false,
          });
        }
      });
    }

    mount() {
      if (this.mounted) return;
      this.mounted = true;
      document.addEventListener("yt-navigate-finish", this._onNavigateFinish);
      this._bootstrapCurrentUrl();
    }

    unmount() {
      if (!this.mounted) return;
      this.mounted = false;
      document.removeEventListener("yt-navigate-finish", this._onNavigateFinish);
      this._detachVideoListeners();
      this._stopPlayerObserver();
      this._clearTimers();
      this.transcriptBackoffUntil = 0;
      this.transcriptRateLimitStrikes = 0;
      this.navigationGen += 1;
    }

    _clearTimers() {
      if (this.schedulerTimer !== null) {
        clearInterval(this.schedulerTimer);
        this.schedulerTimer = null;
      }
      if (this.seekDebounceTimer !== null) {
        clearTimeout(this.seekDebounceTimer);
        this.seekDebounceTimer = null;
      }
      if (this.transcriptRetryTimer !== null) {
        clearTimeout(this.transcriptRetryTimer);
        this.transcriptRetryTimer = null;
      }
      if (this.transcriptSafeStartTimer !== null) {
        clearTimeout(this.transcriptSafeStartTimer);
        this.transcriptSafeStartTimer = null;
      }
      if (this.playerWaitTimer !== null) {
        clearTimeout(this.playerWaitTimer);
        this.playerWaitTimer = null;
      }
      if (this.bootstrapRetryTimer !== null) {
        clearTimeout(this.bootstrapRetryTimer);
        this.bootstrapRetryTimer = null;
      }
      if (this.helperOfflineRetryTimer !== null) {
        clearTimeout(this.helperOfflineRetryTimer);
        this.helperOfflineRetryTimer = null;
      }
      if (typeof this.helperOfflineRetryCancel === "function") {
        const cancel = this.helperOfflineRetryCancel;
        this.helperOfflineRetryCancel = null;
        cancel();
      }
    }

    _stopPlayerObserver() {
      if (this.playerObserver) {
        this.playerObserver.disconnect();
        this.playerObserver = null;
      }
    }

    _detachVideoListeners() {
      if (this.videoEl) {
        this.videoEl.removeEventListener("seeking", this._onSeeking);
        this.videoEl.removeEventListener("seeked", this._onSeeked);
        this.videoEl.removeEventListener("play", this._onPlay);
        this.videoEl.removeEventListener("playing", this._onPlay);
        this.videoEl.removeEventListener("ended", this._onEnded);
        this.videoEl = null;
      }
    }

    _attachVideoListeners(videoEl) {
      if (this.videoEl === videoEl) return;
      this._detachVideoListeners();
      this.videoEl = videoEl;
      if (this.videoEl) {
        this.videoEl.addEventListener("seeking", this._onSeeking);
        this.videoEl.addEventListener("seeked", this._onSeeked);
        this.videoEl.addEventListener("play", this._onPlay);
        this.videoEl.addEventListener("playing", this._onPlay);
        this.videoEl.addEventListener("ended", this._onEnded);
      }
    }

    _resetTrackingState() {
      this.inFlightWindows.clear();
      this.inFlightWindowMeta.clear();
      this.completedWindows.clear();
      this.verifiedSafeWindows.clear();
      this.inFlightChunks.clear();
      this.inFlightChunkMeta.clear();
      this.completedChunks.clear();
      this.completedAvWindows.clear();
      this.realGpuAvWindows.clear();
      this.completedTrChunks.clear();
      this.sawHardBlock = false;
      this.sawBeepOrMute = false;
      this.maxProbSeen = 0;
      this.transcriptWarmingOrFailed = false;
      this.transcriptBackoffUntil = 0;
      this.transcriptRateLimitStrikes = 0;
      this.waitingForTranscriptChunkIdx = null;
      this.pendingSafeStartAction = null;
      this.isHardBlocked = false;
      this.isSpecialNotice = false;
      this.isColdStart = true;
      this.isSeeking = false;
      this.seekingSinceMs = 0;
      this.pendingSeekReset = false;
      this.wasAdShowing = false;
      this.isLivestream = false;
      this.isLivestreamBypassed = false;
      this.usingLocalSafeCache = false;
      this.safeCachePromoted = false;
      this.captionsPreloadSettled = false;
      this.consecutiveAvErrors = 0;
      this.bootstrapRetryCount = 0;
    }

    /**
     * Reads protectionEnabled from chrome.storage.local safely (defaults to true).
     * @returns {Promise<boolean>}
     */
    _isProtectionEnabled() {
      return new Promise((resolve) => {
        if (!globalThis.chrome || !chrome.storage || !chrome.storage.local) {
          resolve(true);
          return;
        }
        try {
          chrome.storage.local.get({ protectionEnabled: true }, (result) => {
            if (chrome.runtime && chrome.runtime.lastError) {
              resolve(true);
              return;
            }
            resolve(!result || result.protectionEnabled !== false);
          });
        } catch {
          resolve(true);
        }
      });
    }

    /**
     * Reads the Tier-1 Local SAFE_SEEN cache object from chrome.storage.local safely.
     * @returns {Promise<Record<string, {version: string, expiresAt: number, lastUsedAt: number}>>}
     */
    _readSafeCache() {
      return new Promise((resolve) => {
        if (!globalThis.chrome || !chrome.storage || !chrome.storage.local) {
          resolve({});
          return;
        }
        try {
          chrome.storage.local.get({ [SAFE_CACHE_KEY]: {} }, (result) => {
            if (chrome.runtime && chrome.runtime.lastError) {
              resolve({});
              return;
            }
            const raw = result && result[SAFE_CACHE_KEY];
            resolve(raw && typeof raw === "object" && !Array.isArray(raw) ? { ...raw } : {});
          });
        } catch {
          resolve({});
        }
      });
    }

    /**
     * Evicts expired/mismatched entries, enforces LRU max 200 entries, and persists safely.
     * @param {Record<string, any>} cacheMap
     * @returns {Promise<void>}
     */
    _writeSafeCache(cacheMap) {
      return new Promise((resolve) => {
        if (!globalThis.chrome || !chrome.storage || !chrome.storage.local) {
          resolve();
          return;
        }
        const now = Date.now();
        const validEntries = Object.entries(cacheMap || {}).filter(
          ([, entry]) =>
            entry &&
            typeof entry === "object" &&
            entry.version === SAFE_CACHE_VERSION &&
            typeof entry.expiresAt === "number" &&
            entry.expiresAt > now
        );

        validEntries.sort((a, b) => {
          const tA = typeof a[1].lastUsedAt === "number" ? a[1].lastUsedAt : 0;
          const tB = typeof b[1].lastUsedAt === "number" ? b[1].lastUsedAt : 0;
          return tB - tA; // newest first
        });

        const pruned = {};
        for (const [id, entry] of validEntries.slice(0, SAFE_CACHE_MAX_ENTRIES)) {
          pruned[id] = entry;
        }

        try {
          chrome.storage.local.set({ [SAFE_CACHE_KEY]: pruned }, () => {
            if (chrome.runtime && chrome.runtime.lastError) {
              // Ignore quota/storage errors safely.
            }
            resolve();
          });
        } catch {
          resolve();
        }
      });
    }

    /**
     * Checks Tier-1 Local SAFE_SEEN cache for videoId; refreshes lastUsedAt lazily on hit.
     * @param {string} videoId
     * @returns {Promise<boolean>}
     */
    async _lookupSafeCache(videoId) {
      if (!videoId) return false;
      const cache = await this._readSafeCache();
      const entry = cache[videoId];
      const now = Date.now();
      if (
        !entry ||
        typeof entry !== "object" ||
        entry.version !== SAFE_CACHE_VERSION ||
        typeof entry.expiresAt !== "number" ||
        entry.expiresAt <= now
      ) {
        return false;
      }

      entry.lastUsedAt = now;
      this._writeSafeCache(cache).catch(() => {});
      return true;
    }

    /**
     * Promotes the current video into Tier-1 Local SAFE_SEEN cache if all 6 strict criteria pass.
     * @param {HTMLVideoElement | null} video
     */
    _maybePromoteToSafeCache(video) {
      if (
        !this.videoId ||
        this.safeCachePromoted ||
        !this.captionsPreloadSettled ||
        this.usingLocalSafeCache ||
        this.isLivestream ||
        this.isLivestreamBypassed ||
        this.isHardBlocked
      ) {
        return;
      }

      const v = video || this.videoEl;
      if (!v) return;

      // Criterion 1: duration is finite, >= 4 seconds, not a livestream.
      const duration = v.duration;
      if (!Number.isFinite(duration) || duration < 4) {
        return;
      }

      const totalWindows = Math.max(1, Math.ceil(duration / AV_WINDOW_SEC));
      const totalChunks = Math.max(1, Math.ceil(duration / TRANSCRIPT_STRIDE_SEC));

      // Criterion 2: AV coverage >= 0.90, includes window 0 and last window (>= totalWindows - 2),
      //              and realGpuAvWindows / totalWindows >= 0.30.
      const avCoverage = this.completedAvWindows.size / totalWindows;
      const hasFirstWindow = this.completedAvWindows.has(0);
      const lastThreshold = Math.max(0, totalWindows - 2);
      let hasLastWindow = false;
      for (const idx of this.completedAvWindows) {
        if (idx >= lastThreshold) {
          hasLastWindow = true;
          break;
        }
      }
      const realGpuRatio = this.realGpuAvWindows.size / totalWindows;
      if (avCoverage < 0.9 || !hasFirstWindow || !hasLastWindow || realGpuRatio < 0.3) {
        return;
      }

      // Criterion 3: Transcript coverage >= 0.80.
      const trCoverage = this.completedTrChunks.size / totalChunks;
      if (trCoverage < 0.8) {
        return;
      }

      // Criterion 4: !sawHardBlock && !sawBeepOrMute.
      if (this.sawHardBlock || this.sawBeepOrMute) {
        return;
      }

      // Criterion 5: maxProbSeen < 0.30.
      if (this.maxProbSeen >= 0.3) {
        return;
      }

      // Criterion 6: Store with version, expiresAt, lastUsedAt.
      this.safeCachePromoted = true;
      const videoId = this.videoId;
      const now = Date.now();
      this._readSafeCache()
        .then((cache) => {
          cache[videoId] = {
            version: SAFE_CACHE_VERSION,
            expiresAt: now + SAFE_CACHE_TTL_MS,
            lastUsedAt: now,
          };
          return this._writeSafeCache(cache);
        })
        .catch(() => {});
    }

    /**
     * Notifies host callback when ad playback state transitions.
     * @param {boolean} isAd
     */
    _notifyAdState(isAd) {
      if (typeof this.callbacks.onAdStateChange === "function") {
        this.callbacks.onAdStateChange(Boolean(isAd));
      }
    }

    _handleNavigateFinish() {
      if (!this.mounted) return;
      this._bootstrapCurrentUrl();
    }

    async _bootstrapCurrentUrl() {
      const prevVideoId = this.videoId;
      const prevSessionId = this.sessionId;
      const nextVideoId = this.extractVideoId(globalThis.location.href);
      if (prevVideoId && prevVideoId !== nextVideoId) {
        void this._sendMessage({
          type: "RESET_SESSION",
          payload: {
            session_id: prevSessionId || BaseAdapter.generateSessionId(),
            video_id: prevVideoId,
            reason: "tab_closed",
          },
        });
      }

      this.navigationGen += 1;
      this.seekGen += 1;
      const gen = this.navigationGen;

      this._clearTimers();
      this._stopPlayerObserver();
      this._detachVideoListeners();
      this._resetTrackingState();

      // Abort prior tab requests on SPA navigation.
      await this._sendMessage({ type: "ABORT_TAB" });
      if (gen !== this.navigationGen || !this.mounted) return;

      this.videoId = nextVideoId;
      this.sessionId = BaseAdapter.generateSessionId();
      this.callbacks.onReset("navigation", nextVideoId);

      if (!nextVideoId) {
        this.callbacks.onSafeCurtain({ active: false, phase: "idle" });
        return;
      }

      const protectionEnabled = await this._isProtectionEnabled();
      if (gen !== this.navigationGen || !this.mounted) return;
      if (!protectionEnabled) {
        this.callbacks.onSafeCurtain({ active: false, phase: "idle" });
        return;
      }

      const cacheHit = await this._lookupSafeCache(nextVideoId);
      if (gen !== this.navigationGen || !this.mounted) return;
      if (cacheHit) {
        this.usingLocalSafeCache = true;
        this.isColdStart = false;
        this.callbacks.onSafeCurtain({ active: false, phase: "playing_safe" });
        this.callbacks.onHudUpdate({
          kind: "av",
          window_idx: 0,
          action: "ALLOW",
          domain: null,
          probs: null,
          cache_hit: true,
          source_mode: "local_safe_cache",
          latency_ms: 0,
          model_version: SAFE_CACHE_VERSION,
        });
        return;
      }

      // Immediately engage Safe Curtain (Fail-Closed).
      this.callbacks.onSafeCurtain({
        active: true,
        phase: "cold_start",
        message: "Đang kiểm tra độ an toàn video...",
      });

      const found = await this._waitForPlayer(gen);
      if (!found || gen !== this.navigationGen || !this.mounted) return;

      // Pre-roll ad detection: temporarily hide Safe Curtain so the ad can play
      // through without deadlocking while backend warmup/prepare runs in background.
      if (this.isAdShowing() && !this.isHardBlocked) {
        this.wasAdShowing = true;
        this._notifyAdState(true);
        this.callbacks.onSafeCurtain({ active: false, phase: "ad_playing" });
      }

      await this._ensureBackendReadyAndStart(gen);
    }

    _scheduleBootstrapRetry(gen) {
      if (
        gen !== this.navigationGen ||
        !this.mounted ||
        !this.videoId ||
        this.isHardBlocked ||
        this.isSpecialNotice
      ) {
        return;
      }
      if (this.bootstrapRetryCount >= BOOTSTRAP_RETRY_BACKOFF_MS.length) {
        return;
      }
      if (this.bootstrapRetryTimer !== null) return;
      const delayMs = BOOTSTRAP_RETRY_BACKOFF_MS[this.bootstrapRetryCount];
      this.bootstrapRetryCount += 1;
      this.bootstrapRetryTimer = setTimeout(() => {
        this.bootstrapRetryTimer = null;
        if (
          gen !== this.navigationGen ||
          !this.mounted ||
          !this.videoId ||
          this.isHardBlocked ||
          this.isSpecialNotice
        ) {
          return;
        }
        this._ensureBackendReadyAndStart(gen);
      }, delayMs);
    }

    async _ensureBackendReadyAndStart(gen) {
      if (
        gen !== this.navigationGen ||
        !this.mounted ||
        !this.videoId ||
        this.isHardBlocked ||
        this.isSpecialNotice
      ) {
        return;
      }

      // 1. Start PREPARE_VIDEO (local yt-dlp) immediately in parallel with GET_READY
      // so stream resolution overlaps with Modal cold start.
      const prepPromise = this._sendMessage({
        type: "PREPARE_VIDEO",
        phase: "cold_start",
        payload: {
          session_id: this.sessionId,
          video_id: this.videoId,
          start_sec: this.videoEl ? this.videoEl.currentTime || 0.0 : 0.0,
          audio_lang: this.getAudioLang(),
        },
      });
      void prepPromise.catch(() => {});

      // Auto-wake /readyz (MV3 3 x 15 s wake loop for Modal cold-start).
      if (!(this.serverReady && Date.now() - this.lastReadyAt < READY_CACHE_MS)) {
        let lastReadyRes = null;
        let readyOk = false;

        for (let attempt = 1; attempt <= READY_MAX_ATTEMPTS; attempt++) {
          if (attempt > 1 && !this.wasAdShowing) {
            this.callbacks.onSafeCurtain({
              active: true,
              phase: "waking_up",
              message: "Đang kiểm tra an toàn...",
            });
          }

          const readyRes = await this._sendMessage({
            type: "GET_READY",
            phase: "waking_up",
          });
          if (gen !== this.navigationGen || !this.mounted) return;

          if (readyRes.ok) {
            readyOk = true;
            break;
          }
          if (readyRes.aborted) {
            this._scheduleBootstrapRetry(gen);
            return;
          }
          lastReadyRes = readyRes;
          if (
            readyRes.error_code === "HELPER_OFFLINE" &&
            attempt <= HELPER_OFFLINE_RETRY_DELAYS_MS.length
          ) {
            const delayMs = HELPER_OFFLINE_RETRY_DELAYS_MS[attempt - 1];
            const cancelled = await new Promise((resolve) => {
              let settled = false;
              const finish = (wasCancelled) => {
                if (settled) return;
                settled = true;
                this.helperOfflineRetryTimer = null;
                this.helperOfflineRetryCancel = null;
                resolve(wasCancelled);
              };
              this.helperOfflineRetryCancel = () => finish(true);
              this.helperOfflineRetryTimer = setTimeout(() => finish(false), delayMs);
            });
            if (cancelled || gen !== this.navigationGen || !this.mounted) return;
          }
        }

        if (!readyOk) {
          this._handleBackendError(lastReadyRes, "waking_up");
          if (
            !this.isHardBlocked &&
            !this.isSpecialNotice &&
            !(lastReadyRes && TERMINAL_ERROR_CODES.has(lastReadyRes.error_code))
          ) {
            this._scheduleBootstrapRetry(gen);
          }
          return;
        }
        this.serverReady = true;
        this.lastReadyAt = Date.now();
      }

      // 2. Run GET_VIDEO_STATUS in parallel with the already-running PREPARE_VIDEO.
      if (!this.isAdShowing()) {
        this.callbacks.onSafeCurtain({
          active: true,
          phase: "cold_start",
          message: "Đang kiểm tra độ an toàn video...",
        });
      }

      const [statusRes, prepRes] = await Promise.all([
        this._sendMessage({
          type: "GET_VIDEO_STATUS",
          video_id: this.videoId,
          phase: "steady_state",
        }),
        prepPromise,
      ]);
      if (gen !== this.navigationGen || !this.mounted) return;

      if (statusRes.ok && statusRes.data && statusRes.data.verdict === "HARD_BLOCK") {
        this._triggerHardBlock(
          statusRes.data.triggered_label || "policy_violation",
          "video_status"
        );
        return;
      }

      if (!prepRes.ok) {
        this.lastReadyAt = 0;
        if (prepRes.aborted) {
          this._scheduleBootstrapRetry(gen);
          return;
        }
        this._handleBackendError(prepRes, "cold_start");
        if (
          !this.isHardBlocked &&
          !this.isSpecialNotice &&
          !TERMINAL_ERROR_CODES.has(prepRes.error_code)
        ) {
          this._scheduleBootstrapRetry(gen);
        }
        return;
      }

      if (prepRes.data && prepRes.data.verdict === "HARD_BLOCK") {
        this._triggerHardBlock(
          prepRes.data.reason || "platform_age_restricted",
          "prepare"
        );
        return;
      }

      // 4. Fire-and-forget instant captions preload (never blocks curtain or AV window 0).
      this._preloadVideoCaptions(gen, this.videoId);

      // 5. Start Look-ahead Scheduler & dispatch immediate safe_start window.
      this.bootstrapRetryCount = 0;
      this._tickScheduler(gen, true);
      if (this.schedulerTimer !== null) {
        clearInterval(this.schedulerTimer);
      }
      this.schedulerTimer = setInterval(() => {
        this._tickScheduler(gen, false);
      }, SCHEDULER_INTERVAL_MS);
    }

    /**
     * Waits up to 5 s for #movie_player or #shorts-player and its <video> element.
     * @param {number} gen
     * @returns {Promise<boolean>}
     */
    _waitForPlayer(gen) {
      const tryBind = () => {
        const player = this.getPlayerElement();
        const video = this.getVideoElement();
        if (player && video) {
          this.playerEl = player;
          this._attachVideoListeners(video);
          return true;
        }
        return false;
      };

      if (tryBind()) {
        return Promise.resolve(true);
      }

      return new Promise((resolve) => {
        let done = false;
        const finish = (ok) => {
          if (done) return;
          done = true;
          this._stopPlayerObserver();
          if (this.playerWaitTimer !== null) {
            clearTimeout(this.playerWaitTimer);
            this.playerWaitTimer = null;
          }
          resolve(ok);
        };

        this.playerObserver = new MutationObserver(() => {
          if (gen !== this.navigationGen || !this.mounted) {
            finish(false);
            return;
          }
          if (tryBind()) {
            finish(true);
          }
        });

        if (document.body) {
          this.playerObserver.observe(document.body, {
            childList: true,
            subtree: true,
          });
        }

        this.playerWaitTimer = setTimeout(() => {
          finish(tryBind());
        }, PLAYER_WAIT_TIMEOUT_MS);
      });
    }

    _tryFastSeek() {
      const video = this.videoEl || this.getVideoElement();
      if (!video || !Number.isFinite(video.currentTime)) return false;
      const targetWinIdx = Math.floor(Math.max(0, video.currentTime) / AV_WINDOW_SEC);
      if (!this.verifiedSafeWindows.has(targetWinIdx)) return false;

      if (this.seekDebounceTimer !== null) {
        clearTimeout(this.seekDebounceTimer);
        this.seekDebounceTimer = null;
      }
      if (this.transcriptSafeStartTimer !== null) {
        clearTimeout(this.transcriptSafeStartTimer);
        this.transcriptSafeStartTimer = null;
      }
      this.waitingForTranscriptChunkIdx = null;
      this.pendingSafeStartAction = null;
      this.isSeeking = false;
      this.seekingSinceMs = 0;
      this.callbacks.onSafeCurtain({ active: false, phase: "playing_safe" });
      if (!(targetWinIdx === 0 && video.currentTime < 1.0)) {
        this.pendingSeekReset = true;
      }
      this._tickScheduler(this.navigationGen, false);
      return true;
    }

    /**
     * Temporarily bypasses protection for the current unsupported livestream session only.
     * Navigating to another video calls _resetTrackingState() and re-enables protection.
     */
    bypassCurrentLivestream() {
      if (!this.isLivestream || !this.videoId || this.isHardBlocked) {
        return;
      }

      const bypassedVideoId = this.videoId;
      const bypassedSessionId = this.sessionId;

      this.isLivestreamBypassed = true;
      this.isSpecialNotice = false;
      this.isColdStart = false;
      this._clearTimers();

      void this._sendMessage({ type: "ABORT_TAB" });
      void this._sendMessage({
        type: "RESET_SESSION",
        payload: {
          session_id: bypassedSessionId || BaseAdapter.generateSessionId(),
          video_id: bypassedVideoId,
          reason: "tab_closed",
        },
      });

      this.callbacks.onSafeCurtain({ active: false, phase: "livestream_bypass" });
    }

    _handleSeeking() {
      if (
        !this.videoId ||
        this.isHardBlocked ||
        this.isSpecialNotice ||
        this.usingLocalSafeCache ||
        this.isLivestreamBypassed
      ) {
        return;
      }
      if (this.isAdShowing()) return;
      if (this._tryFastSeek()) return;
      this.isSeeking = true;
      this.seekingSinceMs = Date.now();
      this.seekGen += 1;
      this.callbacks.onSafeCurtain({
        active: true,
        phase: "cold_start",
        message: "Đang kiểm tra đoạn tua mới...",
      });
      this._scheduleSeekReset();
    }

    _handleSeeked() {
      if (
        !this.videoId ||
        this.isHardBlocked ||
        this.isSpecialNotice ||
        this.usingLocalSafeCache ||
        this.isLivestreamBypassed
      ) {
        return;
      }
      if (this.isAdShowing()) return;
      if (this._tryFastSeek()) return;
      this._scheduleSeekReset();
    }

    _handlePlay() {
      if (
        !this.videoId ||
        this.isHardBlocked ||
        this.isSpecialNotice ||
        this.usingLocalSafeCache ||
        this.isLivestreamBypassed
      ) {
        return;
      }
      if (this.serverReady) {
        const gen = this.navigationGen;
        this._tickScheduler(gen, this.isColdStart);
        if (this.schedulerTimer === null) {
          this.schedulerTimer = setInterval(() => {
            this._tickScheduler(gen, false);
          }, SCHEDULER_INTERVAL_MS);
        }
      }
    }

    _handleEnded() {
      this._maybePromoteToSafeCache(this.videoEl);
    }

    _scheduleSeekReset() {
      if (this.seekDebounceTimer !== null) {
        clearTimeout(this.seekDebounceTimer);
      }
      const gen = this.navigationGen;
      const reqSeekGen = this.seekGen;
      this.seekDebounceTimer = setTimeout(async () => {
        this.seekDebounceTimer = null;
        if (
          gen !== this.navigationGen ||
          reqSeekGen !== this.seekGen ||
          !this.mounted ||
          !this.videoId
        ) {
          return;
        }
        if (this.isHardBlocked || this.isSpecialNotice) return;

        await this._sendMessage({ type: "ABORT_TAB" });
        if (
          gen !== this.navigationGen ||
          reqSeekGen !== this.seekGen ||
          !this.mounted ||
          this.isHardBlocked ||
          this.isSpecialNotice
        ) {
          return;
        }

        this.callbacks.onReset("seek", this.videoId);
        void this._sendMessage({
          type: "RESET_SESSION",
          payload: {
            session_id: this.sessionId,
            video_id: this.videoId,
            reason: "seek",
          },
        });

        this.isSeeking = false;
        this.seekingSinceMs = 0;
        this.pendingSeekReset = true;
        // Clear in-flight state for the new position while preserving
        // already-verified safe windows and completedChunks.
        this.inFlightWindows.clear();
        this.inFlightWindowMeta.clear();
        this.inFlightChunks.clear();
        this.inFlightChunkMeta.clear();
        if (this.transcriptSafeStartTimer !== null) {
          clearTimeout(this.transcriptSafeStartTimer);
          this.transcriptSafeStartTimer = null;
        }
        this.waitingForTranscriptChunkIdx = null;
        this.pendingSafeStartAction = null;
        this.transcriptWarmingOrFailed = false;
        this.completedWindows = new Set(this.verifiedSafeWindows);
        this.isColdStart = true;

        this._tickScheduler(gen, true);
      }, SEEK_DEBOUNCE_MS);
    }

    _triggerHardBlock(reason, source) {
      this.sawHardBlock = true;
      this.isHardBlocked = true;
      this.verifiedSafeWindows.clear();
      this._clearTimers();
      this.callbacks.onAction({
        action: "HARD_BLOCK",
        reason: reason || "policy_violation",
        triggered_label: reason || null,
        source,
      });
    }

    async retryBootstrap() {
      if (!this.mounted || !this.videoId || this.isHardBlocked) {
        return;
      }
      this.isSpecialNotice = false;
      this.bootstrapRetryCount = 0;
      this.transcriptBackoffUntil = 0;
      this.transcriptRateLimitStrikes = 0;
      this.serverReady = false;
      this.lastReadyAt = 0;
      this._clearTimers();
      this.inFlightWindows.clear();
      this.inFlightWindowMeta.clear();
      this.inFlightChunks.clear();
      this.inFlightChunkMeta.clear();

      const gen = ++this.navigationGen;
      this.callbacks.onSafeCurtain({
        active: true,
        phase: "waking_up",
        message: "Đang kiểm tra an toàn...",
      });

      await this._sendMessage({ type: "ABORT_TAB" });
      if (gen !== this.navigationGen || !this.mounted || !this.videoId || this.isHardBlocked) {
        return;
      }

      this.isColdStart = true;
      const currentWinIdx =
        this.videoEl && Number.isFinite(this.videoEl.currentTime)
          ? Math.floor(Math.max(0, this.videoEl.currentTime) / AV_WINDOW_SEC)
          : 0;
      this.completedWindows.delete(currentWinIdx);

      await this._ensureBackendReadyAndStart(gen);
    }

    _handleBackendError(res, phase) {
      if (!res || res.aborted) return;

      const code = res.error_code;
      if (code === "HELPER_OFFLINE") {
        this.isSpecialNotice = true;
        this._clearTimers();
        this.callbacks.onSafeCurtain({
          active: true,
          phase: "notice",
          error_code: "HELPER_OFFLINE",
          message: "Không kết nối được dịch vụ nền tại cổng 8000.",
        });
        return;
      }
      if (code === "UPSTREAM_UNREACHABLE") {
        this.isSpecialNotice = true;
        this._clearTimers();
        this.callbacks.onSafeCurtain({
          active: true,
          phase: "notice",
          error_code: "UPSTREAM_UNREACHABLE",
          message: "Không kết nối được máy chủ kiểm tra (502).",
        });
        return;
      }
      if (code === "UNSUPPORTED_LIVESTREAM") {
        this.isLivestream = true;
      }
      if (
        code === "YOUTUBE_BOT_BLOCKED" ||
        code === "UNSUPPORTED_LIVESTREAM" ||
        code === "DEMO_ONLY_RESTRICTED" ||
        code === "VIDEO_UNAVAILABLE"
      ) {
        this.isSpecialNotice = true;
        this._clearTimers();
        this.callbacks.onSafeCurtain({
          active: true,
          phase: "notice",
          error_code: code,
          message: res.detail || code,
        });
        return;
      }

      // Fail-Closed Safe Curtain on timeout or backend errors.
      this.callbacks.onSafeCurtain({
        active: true,
        phase: phase || "steady_state",
        error_code: code || "BACKEND_ERROR",
        message: "Đang kết nối lại máy chủ an toàn...",
      });
    }

    /**
     * Look-ahead Scheduler: dispatches AV windows (2.0 s) and Transcript chunks
     * (8.0 s, stride 6.0 s, overlap 2.0 s) ahead of video.currentTime.
     */
    _tickScheduler(gen, forceSafeStart) {
      if (
        gen !== this.navigationGen ||
        !this.mounted ||
        !this.videoId ||
        this.isHardBlocked ||
        this.isSpecialNotice ||
        this.usingLocalSafeCache ||
        this.isLivestreamBypassed
      ) {
        return;
      }

      const now = Date.now();
      if (this.isSeeking && this.seekingSinceMs > 0 && now - this.seekingSinceMs > SEEKING_WATCHDOG_MS) {
        this.isSeeking = false;
        this.seekingSinceMs = 0;
      }
      if (this.isSeeking) {
        return;
      }

      for (const [winIdx, meta] of this.inFlightWindowMeta.entries()) {
        if (!meta || now - meta.startedAt > INFLIGHT_AV_WATCHDOG_MS) {
          this.inFlightWindows.delete(winIdx);
          this.inFlightWindowMeta.delete(winIdx);
        }
      }
      for (const [chunkIdx, meta] of this.inFlightChunkMeta.entries()) {
        if (!meta || now - meta.startedAt > INFLIGHT_TR_WATCHDOG_MS) {
          this.inFlightChunks.delete(chunkIdx);
          this.inFlightChunkMeta.delete(chunkIdx);
        }
      }

      let video = this.videoEl;
      if (!video || !video.isConnected) {
        this.playerEl = this.getPlayerElement();
        video = this.getVideoElement();
        if (!video) return;
        this._attachVideoListeners(video);
      }

      const currentTime = Number.isFinite(video.currentTime) ? Math.max(0, video.currentTime) : 0;
      const duration = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : Infinity;
      const playbackRate = this.getPlaybackRate();
      const audioLang = this.getAudioLang();

      // Ad state machine (pre-roll and mid-roll).
      if (this.isAdShowing()) {
        if (!this.wasAdShowing && !this.isHardBlocked) {
          this.wasAdShowing = true;
          this._notifyAdState(true);
          this.callbacks.onSafeCurtain({ active: false, phase: "ad_playing" });
        }
        return;
      }

      let effectiveForceSafeStart = forceSafeStart;
      if (this.wasAdShowing) {
        this.wasAdShowing = false;
        this._notifyAdState(false);
        const resumeWinIdx = Math.floor(currentTime / AV_WINDOW_SEC);
        if (!this.completedWindows.has(resumeWinIdx) && !this.isHardBlocked) {
          this.isColdStart = true;
          effectiveForceSafeStart = true;
          this.callbacks.onSafeCurtain({
            active: true,
            phase: "cold_start",
            message: "Đang kiểm tra video chính...",
          });
        }
      }

      // Pause/ended look-ahead stop (§7.3): once initial safe start (t=0 s) has finished,
      // stop scheduling new AV & Transcript requests while paused or ended.
      // Do NOT stop when document.hidden && !video.paused (background audio stays protected).
      if (!this.isColdStart && !effectiveForceSafeStart && (video.paused || video.ended)) {
        if (video.ended) {
          this._maybePromoteToSafeCache(video);
        }
        return;
      }

      // 1. AV Windows (2.0 s)
      const currentWinIdx = Math.floor(currentTime / AV_WINDOW_SEC);

      // End-of-video deadlock fix when cold-start/seek lands at or past duration.
      if (
        (this.isColdStart || effectiveForceSafeStart) &&
        Number.isFinite(duration) &&
        duration > 0 &&
        currentWinIdx * AV_WINDOW_SEC >= duration
      ) {
        const lastWinIdx = Math.max(0, Math.floor((duration - 0.1) / AV_WINDOW_SEC));
        if (video.ended || this.completedWindows.has(lastWinIdx)) {
          this._releaseSafeStartCurtain(gen);
        } else if (!this.inFlightWindows.has(lastWinIdx)) {
          this._dispatchAvWindow(
            gen,
            lastWinIdx,
            lastWinIdx * AV_WINDOW_SEC,
            playbackRate,
            audioLang,
            true
          );
        }
        return;
      }

      const maxWin = effectiveForceSafeStart ? 0 : AV_LOOKAHEAD_WINDOWS;

      for (let offset = 0; offset <= maxWin; offset++) {
        const winIdx = currentWinIdx + offset;
        const winStart = winIdx * AV_WINDOW_SEC;
        if (winStart >= duration) break;
        if (this.inFlightWindows.has(winIdx) || this.completedWindows.has(winIdx)) continue;

        const isSafeStart = offset === 0 && (this.isColdStart || effectiveForceSafeStart);
        if (!isSafeStart && this.inFlightWindows.size >= MAX_INFLIGHT_AV_WINDOWS) break;
        this._dispatchAvWindow(gen, winIdx, winStart, playbackRate, audioLang, isSafeStart);

        // Window-boundary leak fix: when safe_start lands late in a 2.0 s window,
        // prefetch winIdx + 1 in parallel so it is ready before playback crosses over.
        if (
          isSafeStart &&
          currentTime > 0 &&
          currentTime % AV_WINDOW_SEC >= BOUNDARY_PREFETCH_OFFSET_SEC
        ) {
          const nextWinIdx = winIdx + 1;
          const nextWinStart = nextWinIdx * AV_WINDOW_SEC;
          if (
            nextWinStart < duration &&
            !this.inFlightWindows.has(nextWinIdx) &&
            !this.completedWindows.has(nextWinIdx)
          ) {
            this._dispatchAvWindow(gen, nextWinIdx, nextWinStart, playbackRate, audioLang, false);
          }
        }
      }

      // 2. Transcript Chunks (8.0 s, stride 6.0 s, overlap 2.0 s)
      // During safe_start / cold_start, dispatch ONLY chunk 0 (or current chunk on seek)
      // in parallel with AV window 0 so Transcript is ready fast without competing for bandwidth.
      const currentChunkIdx = Math.floor(currentTime / TRANSCRIPT_STRIDE_SEC);
      const isSafeStartPhase = this.isColdStart || effectiveForceSafeStart;
      const maxTrOffset = isSafeStartPhase
        ? 0
        : currentTime < 6.0 && !this.sawBeepOrMute
          ? 1
          : 2;

      if (now >= this.transcriptBackoffUntil) {
        const probeOnly = this.transcriptRateLimitStrikes > 0;
        if (!probeOnly || this.inFlightChunks.size === 0) {
          for (let offset = 0; offset <= maxTrOffset; offset++) {
            const chunkIdx = currentChunkIdx + offset;
            if (isSafeStartPhase && chunkIdx !== 0 && !effectiveForceSafeStart) continue;
            const chunkStart = chunkIdx * TRANSCRIPT_STRIDE_SEC;
            if (chunkStart >= duration) break;
            const chunkEnd = Math.min(chunkStart + TRANSCRIPT_CHUNK_SEC, duration);
            if (chunkEnd <= chunkStart) break;
            if (this.inFlightChunks.has(chunkIdx) || this.completedChunks.has(chunkIdx)) continue;

            this._dispatchTranscriptChunk(gen, chunkIdx, chunkStart, chunkEnd, audioLang);
            if (probeOnly) break;
          }
        }
      }
    }

    _releaseSafeStartCurtain(gen, actionPayload = null) {
      if (this.transcriptSafeStartTimer !== null) {
        clearTimeout(this.transcriptSafeStartTimer);
        this.transcriptSafeStartTimer = null;
      }
      const payload = actionPayload || this.pendingSafeStartAction;
      this.waitingForTranscriptChunkIdx = null;
      this.pendingSafeStartAction = null;
      if (gen !== this.navigationGen || !this.mounted || this.isHardBlocked) {
        return;
      }
      this.isColdStart = false;
      this.callbacks.onSafeCurtain({ active: false, phase: "playing_safe" });
      if (payload) {
        this.callbacks.onAction(payload);
      }
    }

    async _dispatchAvWindow(gen, winIdx, timestampSec, playbackRate, audioLang, isSafeStart) {
      const reqSeekGen = this.seekGen;
      const isSeek = Boolean(isSafeStart && this.pendingSeekReset);
      if (isSeek) {
        this.pendingSeekReset = false;
      }
      const token = ++this.inFlightTokenSeq;
      this.inFlightWindows.add(winIdx);
      this.inFlightWindowMeta.set(winIdx, { token, startedAt: Date.now() });

      const res = await this._sendMessage({
        type: "INFER_AV",
        phase: isSafeStart ? "cold_start" : "steady_state",
        payload: {
          session_id: this.sessionId,
          video_id: this.videoId,
          timestamp_sec: timestampSec,
          window_sec: AV_WINDOW_SEC,
          priority: isSafeStart ? "safe_start" : "normal",
          is_seek: isSeek,
          is_ad: this.isAdShowing(),
          playback_rate: playbackRate,
          audio_lang: audioLang,
        },
      });

      const meta = this.inFlightWindowMeta.get(winIdx);
      if (meta && meta.token === token) {
        this.inFlightWindows.delete(winIdx);
        this.inFlightWindowMeta.delete(winIdx);
      }
      if (
        gen !== this.navigationGen ||
        !this.mounted ||
        this.isHardBlocked ||
        this.isSeeking ||
        reqSeekGen !== this.seekGen
      ) {
        return;
      }

      if (!res.ok) {
        if (!res.aborted) {
          const code = res.error_code;
          if (TERMINAL_ERROR_CODES.has(code)) {
            this._handleBackendError(res, isSafeStart ? "cold_start" : "steady_state");
            return;
          }

          this.consecutiveAvErrors += 1;
          const currentWinIdx =
            this.videoEl && Number.isFinite(this.videoEl.currentTime)
              ? Math.floor(Math.max(0, this.videoEl.currentTime) / AV_WINDOW_SEC)
              : 0;
          if (isSafeStart || winIdx <= currentWinIdx || this.consecutiveAvErrors >= 3) {
            this._handleBackendError(res, isSafeStart ? "cold_start" : "steady_state");
          }
        }
        return;
      }

      this.consecutiveAvErrors = 0;
      const data = res.data || {};
      const action = data.action || "ALLOW";
      if (action !== "HARD_BLOCK") {
        this.completedWindows.add(winIdx);
        if (action === "ALLOW") {
          if (
            this.verifiedSafeWindows.size >= MAX_VERIFIED_SAFE_WINDOWS &&
            !this.verifiedSafeWindows.has(winIdx)
          ) {
            const oldest = this.verifiedSafeWindows.values().next().value;
            this.verifiedSafeWindows.delete(oldest);
          }
          this.verifiedSafeWindows.add(winIdx);
        }
      }
      this.completedAvWindows.add(winIdx);
      const sourceMode = data.source_mode || "live";
      if (sourceMode !== "static_scene_skip" && !data.static_scene_skip) {
        this.realGpuAvWindows.add(winIdx);
      }
      if (data.probs && typeof data.probs === "object") {
        for (const label of ["violence", "disturbing", "nsfw"]) {
          const prob = Number(data.probs[label]);
          if (Number.isFinite(prob) && prob > this.maxProbSeen) {
            this.maxProbSeen = prob;
          }
        }
      }
      if (data.action === "HARD_BLOCK") {
        this.sawHardBlock = true;
      } else if (
        data.action === "BEEP" ||
        data.action === "MUTE" ||
        data.action === "SILENT_MUTE"
      ) {
        this.sawBeepOrMute = true;
      }

      this.callbacks.onHudUpdate({
        kind: "av",
        window_idx: data.window_idx ?? winIdx,
        action: data.action || "ALLOW",
        domain: data.domain || null,
        probs: data.probs || null,
        cache_hit: Boolean(data.cache_hit),
        source_mode: sourceMode,
        latency_ms: data.latency_ms ?? null,
        model_version: data.model_version || null,
      });

      if (data.action === "HARD_BLOCK") {
        this._triggerHardBlock(data.triggered_label || data.reason || "policy_violation", "infer_av");
        return;
      }

      const wasColdStart = this.isColdStart;
      const actionPayload = {
        action: data.action || "ALLOW",
        reason: data.reason || null,
        triggered_label: data.triggered_label || null,
        window_idx: data.window_idx ?? winIdx,
        probs: data.probs || null,
      };
      const waitingChunkIdx = Math.floor(timestampSec / TRANSCRIPT_STRIDE_SEC);
      const shouldWaitForTranscript =
        wasColdStart &&
        action === "ALLOW" &&
        this.inFlightChunks.has(waitingChunkIdx) &&
        !this.completedTrChunks.has(waitingChunkIdx) &&
        !this.transcriptWarmingOrFailed;

      if (shouldWaitForTranscript) {
        this.isColdStart = false;
        this.waitingForTranscriptChunkIdx = waitingChunkIdx;
        this.pendingSafeStartAction = actionPayload;
        if (this.transcriptSafeStartTimer !== null) {
          clearTimeout(this.transcriptSafeStartTimer);
        }
        this.transcriptSafeStartTimer = setTimeout(() => {
          this._releaseSafeStartCurtain(gen);
        }, TRANSCRIPT_SAFE_START_WAIT_MS);
      } else if (this.waitingForTranscriptChunkIdx !== null && !wasColdStart) {
        this.callbacks.onAction(actionPayload);
      } else {
        this._releaseSafeStartCurtain(gen, actionPayload);
      }
      this._maybePromoteToSafeCache(this.videoEl);
    }

    async _dispatchTranscriptChunk(gen, chunkIdx, chunkStart, chunkEnd, audioLang) {
      if (Date.now() < this.transcriptBackoffUntil) {
        return;
      }
      const reqSeekGen = this.seekGen;
      const token = ++this.inFlightTokenSeq;
      this.inFlightChunks.add(chunkIdx);
      this.inFlightChunkMeta.set(chunkIdx, { token, startedAt: Date.now() });

      const res = await this._sendMessage({
        type: "INFER_TRANSCRIPT",
        phase: "cold_start",
        payload: {
          session_id: this.sessionId,
          video_id: this.videoId,
          chunk_start_sec: chunkStart,
          chunk_end_sec: chunkEnd,
          overlap_sec: TRANSCRIPT_OVERLAP_SEC,
          is_ad: this.isAdShowing(),
          audio_lang: audioLang,
        },
      });

      const meta = this.inFlightChunkMeta.get(chunkIdx);
      if (meta && meta.token === token) {
        this.inFlightChunks.delete(chunkIdx);
        this.inFlightChunkMeta.delete(chunkIdx);
      }
      if (
        gen !== this.navigationGen ||
        !this.mounted ||
        this.isHardBlocked ||
        this.isSeeking ||
        reqSeekGen !== this.seekGen
      ) {
        return;
      }

      if (!res.ok) {
        if (res.aborted) return;

        this.transcriptWarmingOrFailed = true;
        if (this.waitingForTranscriptChunkIdx === chunkIdx) {
          this._releaseSafeStartCurtain(gen);
        }

        // 429 / RATE_LIMITED: cool down transcript branch only (never drops chunk, never blocks AV).
        if (
          res.status === 429 ||
          res.error_code === "RATE_LIMITED" ||
          res.error_code === "HTTP_429"
        ) {
          const strike = this.transcriptRateLimitStrikes;
          this.transcriptRateLimitStrikes = Math.min(strike + 1, 4);
          const escalatedMs = Math.min(
            TRANSCRIPT_RATE_LIMIT_MAX_MS,
            TRANSCRIPT_RATE_LIMIT_MIN_MS * Math.pow(2, strike)
          );
          const headerMs =
            typeof res.retry_after_ms === "number" && Number.isFinite(res.retry_after_ms)
              ? res.retry_after_ms
              : 0;
          const backoffMs = Math.min(
            TRANSCRIPT_RATE_LIMIT_MAX_MS,
            Math.max(TRANSCRIPT_RATE_LIMIT_MIN_MS, headerMs, escalatedMs)
          );
          this.transcriptBackoffUntil = Date.now() + backoffMs;
          return;
        }

        // TRANSCRIPT_WARMING_UP (503): retry in 2 s WITHOUT triggering Safe Curtain.
        if (res.error_code === "TRANSCRIPT_WARMING_UP") {
          if (this.transcriptRetryTimer === null) {
            this.transcriptRetryTimer = setTimeout(() => {
              this.transcriptRetryTimer = null;
              if (gen !== this.navigationGen || !this.mounted || this.isHardBlocked) return;
              this._dispatchTranscriptChunk(gen, chunkIdx, chunkStart, chunkEnd, audioLang);
            }, TRANSCRIPT_WARMUP_RETRY_MS);
          }
          return;
        }
        // Non-fatal for transcript branch; AV branch owns Safe Curtain.
        return;
      }

      this.transcriptBackoffUntil = 0;
      this.transcriptRateLimitStrikes = 0;
      this.completedChunks.add(chunkIdx);
      this.completedTrChunks.add(chunkIdx);
      const data = res.data || {};
      if (data.action === "HARD_BLOCK") {
        this.sawHardBlock = true;
      } else if (
        data.action === "BEEP" ||
        data.action === "MUTE" ||
        data.action === "SILENT_MUTE" ||
        (Array.isArray(data.beep_spans) && data.beep_spans.length > 0)
      ) {
        this.sawBeepOrMute = true;
      }

      this.callbacks.onHudUpdate({
        kind: "transcript",
        action: data.action || "ALLOW",
        language: data.language || null,
        toxic_prob: data.toxic_prob ?? null,
        latency_ms: data.latency_ms ?? null,
      });

      if (Array.isArray(data.beep_spans) && data.beep_spans.length > 0) {
        this.callbacks.onBeepSpans(data.beep_spans, {
          chunk_start_sec: data.chunk_start_sec ?? chunkStart,
          chunk_end_sec: data.chunk_end_sec ?? chunkEnd,
          language: data.language || null,
          toxic_prob: data.toxic_prob ?? null,
        });
      }
      if (this.waitingForTranscriptChunkIdx === chunkIdx) {
        this._releaseSafeStartCurtain(gen);
      }
      this._maybePromoteToSafeCache(this.videoEl);
    }

    /**
     * Fire-and-forget preload of pre-censored YouTube caption beep spans.
     * Never throws or blocks Safe Curtain / playback.
     * @param {number} gen
     * @param {string} videoId
     */
    async _preloadVideoCaptions(gen, videoId) {
      try {
        const res = await this._sendMessage({
          type: "GET_VIDEO_CAPTIONS",
          video_id: videoId,
        });
        if (
          gen !== this.navigationGen ||
          !this.mounted ||
          this.isHardBlocked ||
          this.videoId !== videoId
        ) {
          return;
        }
        if (
          res &&
          res.ok &&
          res.data &&
          Array.isArray(res.data.beep_spans) &&
          res.data.beep_spans.length > 0
        ) {
          this.sawBeepOrMute = true;
          this.callbacks.onBeepSpans(res.data.beep_spans, {
            source: "yt_captions",
          });
        }
      } catch {
        // Fail-open silently; real-time Whisper transcript path still protects audio.
      } finally {
        if (gen === this.navigationGen) {
          this.captionsPreloadSettled = true;
          this._maybePromoteToSafeCache(this.videoEl);
        }
      }
    }
  }

  globalThis.ChildSafeYouTubeAdapter = ChildSafeYouTubeAdapter;
})();
