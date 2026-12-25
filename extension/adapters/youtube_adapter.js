/**
 * ChildSafe AVT Guard - YouTube Adapter
 *
 * Implements ChildSafeBaseAdapter for YouTube /watch?v= and /shorts/ URLs:
 * - Ad detection via .ad-showing on #movie_player / #shorts-player
 * - Seek debounce (350 ms) -> RESET_SESSION + Safe Curtain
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
  const TRANSCRIPT_CHUNK_SEC = 8.0;
  const TRANSCRIPT_STRIDE_SEC = 6.0;
  const TRANSCRIPT_OVERLAP_SEC = 2.0;

  const SEEK_DEBOUNCE_MS = 350;
  const SCHEDULER_INTERVAL_MS = 500;
  const TRANSCRIPT_WARMUP_RETRY_MS = 2_000;
  const PLAYER_WAIT_TIMEOUT_MS = 5_000;
  const READY_CACHE_MS = 60_000;
  const READY_MAX_ATTEMPTS = 3;
  const BOUNDARY_PREFETCH_OFFSET_SEC = 1.2;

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
      /** @type {MutationObserver | null} */
      this.playerObserver = null;
      /** @type {number | null} */
      this.playerWaitTimer = null;

      this.isHardBlocked = false;
      this.isSpecialNotice = false;
      this.isColdStart = true;
      this.isSeeking = false;
      this.wasAdShowing = false;
      this.serverReady = false;
      this.lastReadyAt = 0;
      this.consecutiveAvErrors = 0;
      this.navigationGen = 0;
      this.seekGen = 0;

      /** @type {Set<number>} */
      this.inFlightWindows = new Set();
      /** @type {Set<number>} */
      this.completedWindows = new Set();
      /** @type {Set<number>} */
      this.inFlightChunks = new Set();
      /** @type {Set<number>} */
      this.completedChunks = new Set();

      this._onNavigateFinish = this._handleNavigateFinish.bind(this);
      this._onSeeking = this._handleSeeking.bind(this);
      this._onSeeked = this._handleSeeked.bind(this);
      this._onPlay = this._handlePlay.bind(this);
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
      if (this.playerWaitTimer !== null) {
        clearTimeout(this.playerWaitTimer);
        this.playerWaitTimer = null;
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
      }
    }

    _resetTrackingState() {
      this.inFlightWindows.clear();
      this.completedWindows.clear();
      this.inFlightChunks.clear();
      this.completedChunks.clear();
      this.isHardBlocked = false;
      this.isSpecialNotice = false;
      this.isColdStart = true;
      this.isSeeking = false;
      this.wasAdShowing = false;
      this.consecutiveAvErrors = 0;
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
      const nextVideoId = this.extractVideoId(globalThis.location.href);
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

      // 1. Auto-wake /readyz (MV3 3 x 15 s wake loop for Modal cold-start).
      if (!(this.serverReady && Date.now() - this.lastReadyAt < READY_CACHE_MS)) {
        let lastReadyRes = null;
        let readyOk = false;

        for (let attempt = 1; attempt <= READY_MAX_ATTEMPTS; attempt++) {
          if (attempt > 1 && !this.wasAdShowing) {
            this.callbacks.onSafeCurtain({
              active: true,
              phase: "waking_up",
              message: "Đang tự động đánh thức máy chủ GPU...",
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
          if (readyRes.aborted) return;
          lastReadyRes = readyRes;
        }

        if (!readyOk) {
          this._handleBackendError(lastReadyRes, "waking_up");
          return;
        }
        this.serverReady = true;
        this.lastReadyAt = Date.now();
      }

      // 2. Run GET_VIDEO_STATUS and PREPARE_VIDEO in parallel.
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
        this._sendMessage({
          type: "PREPARE_VIDEO",
          phase: "cold_start",
          payload: {
            session_id: this.sessionId,
            video_id: this.videoId,
            start_sec: this.videoEl ? this.videoEl.currentTime || 0.0 : 0.0,
            audio_lang: this.getAudioLang(),
          },
        }),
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
        this._handleBackendError(prepRes, "cold_start");
        return;
      }

      if (prepRes.data && prepRes.data.verdict === "HARD_BLOCK") {
        this._triggerHardBlock(
          prepRes.data.reason || "platform_age_restricted",
          "prepare"
        );
        return;
      }

      // 4. Start Look-ahead Scheduler & dispatch immediate safe_start window.
      this._tickScheduler(gen, true);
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

    _handleSeeking() {
      if (!this.videoId || this.isHardBlocked || this.isSpecialNotice) return;
      if (this.isAdShowing()) return;
      this.isSeeking = true;
      this.seekGen += 1;
      this.callbacks.onSafeCurtain({
        active: true,
        phase: "cold_start",
        message: "Đang kiểm tra đoạn tua mới...",
      });
      this._scheduleSeekReset();
    }

    _handleSeeked() {
      if (!this.videoId || this.isHardBlocked || this.isSpecialNotice) return;
      if (this.isAdShowing()) return;
      this._scheduleSeekReset();
    }

    _handlePlay() {
      if (!this.videoId || this.isHardBlocked || this.isSpecialNotice) return;
      if (this.schedulerTimer === null && this.serverReady) {
        const gen = this.navigationGen;
        this._tickScheduler(gen, this.isColdStart);
        this.schedulerTimer = setInterval(() => {
          this._tickScheduler(gen, false);
        }, SCHEDULER_INTERVAL_MS);
      }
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
        await this._sendMessage({
          type: "RESET_SESSION",
          payload: {
            session_id: this.sessionId,
            video_id: this.videoId,
            reason: "seek",
          },
        });
        if (
          gen !== this.navigationGen ||
          reqSeekGen !== this.seekGen ||
          !this.mounted ||
          this.isHardBlocked ||
          this.isSpecialNotice
        ) {
          return;
        }

        this.isSeeking = false;
        // Clear AV window and in-flight transcript state for the new position,
        // preserving completedChunks so Whisper isn't re-run unnecessarily.
        this.inFlightWindows.clear();
        this.completedWindows.clear();
        this.inFlightChunks.clear();
        this.isColdStart = true;

        this._tickScheduler(gen, true);
      }, SEEK_DEBOUNCE_MS);
    }

    _triggerHardBlock(reason, source) {
      this.isHardBlocked = true;
      this._clearTimers();
      this.callbacks.onAction({
        action: "HARD_BLOCK",
        reason: reason || "policy_violation",
        triggered_label: reason || null,
        source,
      });
    }

    _handleBackendError(res, phase) {
      if (!res || res.aborted) return;

      const code = res.error_code;
      if (
        code === "YOUTUBE_BOT_BLOCKED" ||
        code === "UNSUPPORTED_LIVESTREAM" ||
        code === "DEMO_ONLY_RESTRICTED"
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
        this.isSeeking
      ) {
        return;
      }

      const video = this.videoEl || this.getVideoElement();
      if (!video) return;
      this._attachVideoListeners(video);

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
          this.isColdStart = false;
          this.callbacks.onSafeCurtain({ active: false, phase: "playing_safe" });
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
      // Defer Transcript until t=0 s safe_start completes so Safe Curtain lifts fast.
      if (!this.isColdStart && !effectiveForceSafeStart) {
        const currentChunkIdx = Math.floor(currentTime / TRANSCRIPT_STRIDE_SEC);
        for (let offset = 0; offset <= 1; offset++) {
          const chunkIdx = currentChunkIdx + offset;
          const chunkStart = chunkIdx * TRANSCRIPT_STRIDE_SEC;
          if (chunkStart >= duration) break;
          const chunkEnd = Math.min(chunkStart + TRANSCRIPT_CHUNK_SEC, duration);
          if (chunkEnd <= chunkStart) break;
          if (this.inFlightChunks.has(chunkIdx) || this.completedChunks.has(chunkIdx)) continue;

          this._dispatchTranscriptChunk(gen, chunkIdx, chunkStart, chunkEnd, audioLang);
        }
      }
    }

    async _dispatchAvWindow(gen, winIdx, timestampSec, playbackRate, audioLang, isSafeStart) {
      const reqSeekGen = this.seekGen;
      this.inFlightWindows.add(winIdx);

      const res = await this._sendMessage({
        type: "INFER_AV",
        phase: isSafeStart ? "cold_start" : "steady_state",
        payload: {
          session_id: this.sessionId,
          video_id: this.videoId,
          timestamp_sec: timestampSec,
          window_sec: AV_WINDOW_SEC,
          priority: isSafeStart ? "safe_start" : "normal",
          is_seek: Boolean(isSafeStart && timestampSec > 0),
          is_ad: this.isAdShowing(),
          playback_rate: playbackRate,
          audio_lang: audioLang,
        },
      });

      if (reqSeekGen === this.seekGen) {
        this.inFlightWindows.delete(winIdx);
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
          if (
            code === "YOUTUBE_BOT_BLOCKED" ||
            code === "UNSUPPORTED_LIVESTREAM" ||
            code === "DEMO_ONLY_RESTRICTED"
          ) {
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
      this.completedWindows.add(winIdx);
      const data = res.data || {};

      this.callbacks.onHudUpdate({
        kind: "av",
        window_idx: data.window_idx ?? winIdx,
        action: data.action || "ALLOW",
        domain: data.domain || null,
        probs: data.probs || null,
        cache_hit: Boolean(data.cache_hit),
        source_mode: data.source_mode || "live",
        latency_ms: data.latency_ms ?? null,
        model_version: data.model_version || null,
      });

      if (data.action === "HARD_BLOCK") {
        this._triggerHardBlock(data.triggered_label || data.reason || "policy_violation", "infer_av");
        return;
      }

      this.isColdStart = false;
      this.callbacks.onSafeCurtain({ active: false, phase: "playing_safe" });
      this.callbacks.onAction({
        action: data.action || "ALLOW",
        reason: data.reason || null,
        triggered_label: data.triggered_label || null,
        window_idx: data.window_idx ?? winIdx,
        probs: data.probs || null,
      });
    }

    async _dispatchTranscriptChunk(gen, chunkIdx, chunkStart, chunkEnd, audioLang) {
      const reqSeekGen = this.seekGen;
      this.inFlightChunks.add(chunkIdx);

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

      if (reqSeekGen === this.seekGen) {
        this.inFlightChunks.delete(chunkIdx);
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

      this.completedChunks.add(chunkIdx);
      const data = res.data || {};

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
    }
  }

  globalThis.ChildSafeYouTubeAdapter = ChildSafeYouTubeAdapter;
})();
