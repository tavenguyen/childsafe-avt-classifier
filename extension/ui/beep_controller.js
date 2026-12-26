/**
 * ChildSafe AVT - Soft Intervention Beep Controller (Phase 3)
 *
 * Implements:
 * - Asymmetric -0.30 s / +0.15 s onset-priority span padding and merging when gap < 0.25 s (prioritizing "beep" over "silent_mute").
 * - U3: requestAnimationFrame loop (~16.6 ms), NOT ontimeupdate (250 ms).
 * - U4: Web Audio API custom censor beep sample (`assets/censor_beep.ogg`) with
 *       1000 Hz sine OscillatorNode fallback, GainNode 15 ms fade-in/out;
 *       graceful fallback to Silent Mute if AudioContext is blocked by autoplay policy.
 * - U5: stopImmediate() hooked to pause/seeking/ended/SPA navigation.
 * - Preserves userWasMuted and hides .ytp-caption-window-container during active spans.
 */
(() => {
  "use strict";

  const PRE_PAD_SEC = 0.30;
  const POST_PAD_SEC = 0.15;
  const MERGE_GAP_SEC = 0.25;
  const BG_TICK_INTERVAL_MS = 80;
  const BEEP_ASSET_PATH = "assets/censor_beep.ogg";
  const BEEP_SAMPLE_GAIN = 0.55;
  const BEEP_FREQ_HZ = 1000;
  const BEEP_PEAK_GAIN = 0.30;
  const FADE_SEC = 0.015;
  const CAPTION_SELECTOR = ".ytp-caption-window-container";
  const CAPTION_HIDDEN_ATTR = "data-childsafe-caption-hidden";

  function normalizeMode(rawMode) {
    return rawMode === "silent_mute" ? "silent_mute" : "beep";
  }

  /**
   * Pads each span asymmetrically (-0.30 s pre-pad / +0.15 s post-pad) and merges overlapping/close spans (gap < 0.25 s).
   * When merging, "beep" takes priority over "silent_mute".
   *
   * @param {Array<{start_sec: number, end_sec: number, mode?: string}>} rawSpans
   * @returns {Array<{start_sec: number, end_sec: number, mode: "beep" | "silent_mute"}>}
   */
  function padAndMergeSpans(rawSpans) {
    if (!Array.isArray(rawSpans) || rawSpans.length === 0) return [];

    const padded = [];
    for (const item of rawSpans) {
      if (!item || typeof item !== "object") continue;
      const start = Number(item.start_sec);
      const end = Number(item.end_sec);
      if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) continue;

      padded.push({
        start_sec: Math.max(0, start - PRE_PAD_SEC),
        end_sec: end + POST_PAD_SEC,
        mode: normalizeMode(item.mode)
      });
    }

    if (padded.length === 0) return [];

    padded.sort((a, b) => a.start_sec - b.start_sec || a.end_sec - b.end_sec);

    const merged = [padded[0]];
    for (let i = 1; i < padded.length; i += 1) {
      const next = padded[i];
      const prev = merged[merged.length - 1];
      if (next.start_sec - prev.end_sec < MERGE_GAP_SEC) {
        prev.end_sec = Math.max(prev.end_sec, next.end_sec);
        if (prev.mode !== "beep" && next.mode === "beep") {
          prev.mode = "beep";
        }
      } else {
        merged.push(next);
      }
    }

    return merged;
  }

  class BeepController {
    constructor() {
      this._video = null;
      this._rawSpans = [];
      this._spans = [];
      this._globalMode = "beep"; // "beep" | "silent_mute"

      this._rafId = null;
      this._bgTimerId = null;
      this._adPaused = false;
      this._isActive = false;
      this._activeMode = null;
      this._userWasMuted = null;
      this._captionsHidden = false;
      this._savedCaptionVisibility = "";

      this._audioCtx = null;
      this._beepBuffer = null;
      this._bufferPromise = null;
      this._bufferLoadFailed = false;
      this._resumePending = false;
      this._loggedSuspended = false;
      this._gestureListenersAttached = false;
      this._visibilityListenerAttached = false;
      this._sourceNode = null;
      this._gainNode = null;
      this._stopTimer = null;
      this._fadingOut = null;

      this._onTick = this._tick.bind(this);
      this._onStartLoop = this._startLoop.bind(this);
      this._onSeeked = this._handleSeeked.bind(this);
      this._onStopImmediate = this.stopImmediate.bind(this);
      this._onUserGesture = this._handleUserGesture.bind(this);
      this._onVisibilityChange = this._handleVisibilityChange.bind(this);
    }

    /**
     * Pure helper exposed for verification/debugging.
     */
    mergeSpans(rawSpans) {
      return padAndMergeSpans(rawSpans);
    }

    attach(video) {
      const target = video || document.querySelector("video");
      if (!target) return false;

      if (this._video === target) return true;
      this.detach();

      this._video = target;
      this._video.addEventListener("play", this._onStartLoop);
      this._video.addEventListener("playing", this._onStartLoop);
      this._video.addEventListener("pause", this._onStopImmediate);
      this._video.addEventListener("seeking", this._onStopImmediate);
      this._video.addEventListener("seeked", this._onSeeked);
      this._video.addEventListener("ended", this._onStopImmediate);

      this._attachGestureListeners();
      this._attachVisibilityListener();
      this._preloadBeepBuffer();

      if (!this._video.paused && this._spans.length > 0) {
        this._startLoop();
      }
      return true;
    }

    detach() {
      this.stopImmediate();
      this._detachGestureListeners();
      this._detachVisibilityListener();
      if (this._video) {
        this._video.removeEventListener("play", this._onStartLoop);
        this._video.removeEventListener("playing", this._onStartLoop);
        this._video.removeEventListener("pause", this._onStopImmediate);
        this._video.removeEventListener("seeking", this._onStopImmediate);
        this._video.removeEventListener("seeked", this._onSeeked);
        this._video.removeEventListener("ended", this._onStopImmediate);
        this._video = null;
      }
    }

    _attachGestureListeners() {
      if (this._gestureListenersAttached) return;
      if (this._audioCtx && this._audioCtx.state === "running") return;
      window.addEventListener("pointerdown", this._onUserGesture, { capture: true, passive: true });
      window.addEventListener("keydown", this._onUserGesture, { capture: true, passive: true });
      this._gestureListenersAttached = true;
    }

    _detachGestureListeners() {
      if (!this._gestureListenersAttached) return;
      window.removeEventListener("pointerdown", this._onUserGesture, { capture: true });
      window.removeEventListener("keydown", this._onUserGesture, { capture: true });
      this._gestureListenersAttached = false;
    }

    _handleUserGesture() {
      this.resumeAudioContext();
      if (this._audioCtx && this._audioCtx.state === "running") {
        this._detachGestureListeners();
      }
    }

    _attachVisibilityListener() {
      if (this._visibilityListenerAttached || typeof document === "undefined") return;
      document.addEventListener("visibilitychange", this._onVisibilityChange);
      this._visibilityListenerAttached = true;
    }

    _detachVisibilityListener() {
      if (!this._visibilityListenerAttached || typeof document === "undefined") return;
      document.removeEventListener("visibilitychange", this._onVisibilityChange);
      this._visibilityListenerAttached = false;
    }

    _handleVisibilityChange() {
      if (!this._video || this._video.paused || this._spans.length === 0 || this._adPaused) {
        return;
      }
      this._stopLoop();
      this._startLoop();
    }

    _handleSeeked() {
      if (!this._video || this._video.paused || this._video.ended || this._adPaused || this._spans.length === 0) {
        return;
      }
      this._stopLoop();
      this._attachGestureListeners();
      this._tick();
    }

    setGlobalMode(mode) {
      this._globalMode = normalizeMode(mode);
      if (this._isActive && this._globalMode === "silent_mute") {
        this._stopTone(true);
        this._activeMode = "silent_mute";
      }
    }

    setSpans(rawSpans) {
      this._rawSpans = Array.isArray(rawSpans) ? rawSpans.slice() : [];
      this._spans = padAndMergeSpans(this._rawSpans);
      this._preloadBeepBuffer();
      if (this._spans.length === 0) {
        this.stopImmediate();
      } else {
        console.info(
          "[ChildSafe Beep] spans queued:",
          this._spans.length,
          "globalMode:",
          this._globalMode,
          "audioCtx:",
          this._audioCtx ? this._audioCtx.state : "none"
        );
        if (this._video && !this._video.paused) {
          this._startLoop();
        }
      }
    }

    addSpans(newSpans) {
      if (!Array.isArray(newSpans) || newSpans.length === 0) return;
      this._rawSpans = this._rawSpans.concat(newSpans);
      this._spans = padAndMergeSpans(this._rawSpans);
      this._preloadBeepBuffer();
      if (this._spans.length > 0) {
        console.info(
          "[ChildSafe Beep] spans queued:",
          this._spans.length,
          "globalMode:",
          this._globalMode,
          "audioCtx:",
          this._audioCtx ? this._audioCtx.state : "none"
        );
      }
      if (this._video && !this._video.paused) {
        this._startLoop();
      }
    }

    setAdPaused(paused) {
      this._adPaused = Boolean(paused);
      if (this._adPaused) {
        this.stopImmediate();
      } else if (this._video && !this._video.paused && this._spans.length > 0) {
        this._startLoop();
      }
    }

    clearSpans() {
      this._rawSpans = [];
      this._spans = [];
      this._adPaused = false;
      this.stopImmediate();
    }

    getSpans() {
      return this._spans.slice();
    }

    resumeAudioContext() {
      const ctx = this._ensureAudioContext();
      if (!ctx) return;
      if (ctx.state === "running") {
        this._loggedSuspended = false;
        this._detachGestureListeners();
        return;
      }
      if (ctx.state === "suspended" && !this._resumePending) {
        this._resumePending = true;
        ctx.resume()
          .then(() => {
            this._resumePending = false;
            if (ctx.state === "running") {
              this._loggedSuspended = false;
              this._detachGestureListeners();
              if (
                this._isActive &&
                this._activeMode === "beep" &&
                !this._sourceNode &&
                !this._userWasMuted
              ) {
                this._startTone();
              }
            }
          })
          .catch(() => {
            this._resumePending = false;
          });
      }
    }

    /**
     * U5: Emergency stop called on pause, seeking, ended, or SPA navigation.
     * Immediately stops oscillator and restores original muted state + captions.
     */
    stopImmediate() {
      this._stopLoop();
      this._stopTone(true);
      this._restoreVideoMute();
      this._restoreCaptions();
      this._isActive = false;
      this._activeMode = null;
    }

    _startLoop() {
      if (this._adPaused) return;
      if (this._rafId !== null || this._bgTimerId !== null) return;
      if (!this._video || this._video.paused || this._spans.length === 0) return;
      this._attachGestureListeners();
      if (typeof document !== "undefined" && document.hidden) {
        this._bgTimerId = window.setInterval(this._onTick, BG_TICK_INTERVAL_MS);
      } else {
        this._rafId = window.requestAnimationFrame(this._onTick);
      }
    }

    _stopLoop() {
      if (this._rafId !== null) {
        window.cancelAnimationFrame(this._rafId);
        this._rafId = null;
      }
      if (this._bgTimerId !== null) {
        window.clearInterval(this._bgTimerId);
        this._bgTimerId = null;
      }
    }

    _findActiveSpan(currentTime) {
      // Binary/linear scan; spans are sorted and usually small.
      for (let i = 0; i < this._spans.length; i += 1) {
        const span = this._spans[i];
        if (currentTime >= span.start_sec && currentTime <= span.end_sec) {
          return span;
        }
        if (span.start_sec > currentTime) {
          break;
        }
      }
      return null;
    }

    _tick() {
      const fromBgTimer = this._bgTimerId !== null;
      if (!fromBgTimer) {
        this._rafId = null;
      }
      if (this._adPaused) {
        this.stopImmediate();
        return;
      }
      if (!this._video || this._video.paused || this._video.ended || this._spans.length === 0) {
        this.stopImmediate();
        return;
      }

      const activeSpan = this._findActiveSpan(this._video.currentTime);
      if (activeSpan) {
        const effectiveMode = this._globalMode === "silent_mute" ? "silent_mute" : "beep";
        this._enterIntervention(effectiveMode);
      } else if (this._isActive) {
        this._exitIntervention();
      }

      if (!fromBgTimer) {
        if (typeof document !== "undefined" && document.hidden) {
          this._bgTimerId = window.setInterval(this._onTick, BG_TICK_INTERVAL_MS);
        } else {
          this._rafId = window.requestAnimationFrame(this._onTick);
        }
      }
    }

    _enterIntervention(mode) {
      if (!this._isActive) {
        this._isActive = true;
        this._captureAndMuteVideo();
        this._hideCaptions();
      }

      if (this._activeMode !== mode) {
        this._activeMode = mode;
        if (mode === "beep") {
          if (!this._userWasMuted) {
            this._startTone();
          }
        } else {
          this._stopTone(false);
        }
      }
    }

    _exitIntervention() {
      this._stopTone(false);
      this._restoreVideoMute();
      this._restoreCaptions();
      this._isActive = false;
      this._activeMode = null;
    }

    _captureAndMuteVideo() {
      if (!this._video) return;
      if (this._userWasMuted === null) {
        this._userWasMuted = Boolean(this._video.muted);
      }
      if (!this._video.muted) {
        this._video.muted = true;
      }
    }

    _restoreVideoMute() {
      if (!this._video) {
        this._userWasMuted = null;
        return;
      }
      if (this._userWasMuted !== null) {
        this._video.muted = this._userWasMuted;
        this._userWasMuted = null;
      }
    }

    _hideCaptions() {
      const el = document.querySelector(CAPTION_SELECTOR);
      if (!el) return;
      if (!this._captionsHidden) {
        this._savedCaptionVisibility = el.style.visibility || "";
        this._captionsHidden = true;
      }
      el.style.visibility = "hidden";
      el.setAttribute(CAPTION_HIDDEN_ATTR, "1");
    }

    _restoreCaptions() {
      const el = document.querySelector(CAPTION_SELECTOR);
      if (el && el.hasAttribute(CAPTION_HIDDEN_ATTR)) {
        el.style.visibility = this._savedCaptionVisibility;
        el.removeAttribute(CAPTION_HIDDEN_ATTR);
      }
      this._captionsHidden = false;
      this._savedCaptionVisibility = "";
    }

    _ensureAudioContext() {
      if (this._audioCtx) return this._audioCtx;
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return null;
      try {
        this._audioCtx = new AudioCtx();
      } catch (_) {
        return null;
      }
      return this._audioCtx;
    }

    _preloadBeepBuffer() {
      if (this._beepBuffer || this._bufferLoadFailed) return;
      if (this._bufferPromise) return this._bufferPromise;

      let url;
      try {
        url = chrome.runtime.getURL(BEEP_ASSET_PATH);
      } catch (_) {
        this._bufferLoadFailed = true;
        return;
      }

      const ctx = this._ensureAudioContext();
      if (!ctx) {
        this._bufferLoadFailed = true;
        return;
      }

      this._bufferPromise = fetch(url)
        .then((res) => {
          if (!res.ok) throw new Error(`HTTP ${res.status}`);
          return res.arrayBuffer();
        })
        .then((buf) => ctx.decodeAudioData(buf))
        .then((decoded) => {
          this._beepBuffer = decoded;
        })
        .catch(() => {
          this._bufferLoadFailed = true;
        })
        .finally(() => {
          this._bufferPromise = null;
        });

      return this._bufferPromise;
    }

    _cleanupNode(sourceNode, gainNode, ctx) {
      try {
        if (gainNode && ctx) {
          gainNode.gain.cancelScheduledValues(ctx.currentTime);
          gainNode.gain.setValueAtTime(0.0, ctx.currentTime);
        }
        sourceNode.stop();
      } catch (_) {
        // Node already stopped
      }
      try {
        sourceNode.disconnect();
      } catch (_) {
        // ignore
      }
      try {
        if (gainNode) gainNode.disconnect();
      } catch (_) {
        // ignore
      }
    }

    _flushFadingOut() {
      if (this._stopTimer !== null) {
        window.clearTimeout(this._stopTimer);
        this._stopTimer = null;
      }
      if (this._fadingOut) {
        const { sourceNode, gain, ctx } = this._fadingOut;
        this._fadingOut = null;
        this._cleanupNode(sourceNode, gain, ctx);
      }
    }

    _startTone() {
      this._flushFadingOut();
      if (this._sourceNode) return;

      const ctx = this._ensureAudioContext();
      if (!ctx) return;

      if (ctx.state === "suspended") {
        if (!this._loggedSuspended) {
          this._loggedSuspended = true;
          console.info("[ChildSafe Beep] AudioContext suspended; waiting for user gesture to resume.");
        }
        // U4: Attempt async resume once; start tone only if AudioContext actually reaches "running".
        this.resumeAudioContext();
        return;
      }

      if (ctx.state === "running") {
        this._loggedSuspended = false;
      }

      const volumeScale =
        this._video && Number.isFinite(this._video.volume)
          ? Math.min(1.0, Math.max(0.30, this._video.volume))
          : 1.0;

      try {
        const now = ctx.currentTime;
        const gain = ctx.createGain();
        let sourceNode;
        let targetGain;

        if (this._beepBuffer) {
          const src = ctx.createBufferSource();
          src.buffer = this._beepBuffer;
          src.loop = true;
          sourceNode = src;
          targetGain = BEEP_SAMPLE_GAIN * volumeScale;
        } else {
          const osc = ctx.createOscillator();
          osc.type = "sine";
          osc.frequency.setValueAtTime(BEEP_FREQ_HZ, now);
          sourceNode = osc;
          targetGain = BEEP_PEAK_GAIN * volumeScale;
        }

        gain.gain.setValueAtTime(0.0, now);
        gain.gain.linearRampToValueAtTime(targetGain, now + FADE_SEC);

        sourceNode.connect(gain);
        gain.connect(ctx.destination);
        sourceNode.start(now);

        this._sourceNode = sourceNode;
        this._gainNode = gain;
      } catch (_) {
        this._sourceNode = null;
        this._gainNode = null;
      }
    }

    _stopTone(immediate) {
      this._flushFadingOut();
      if (!this._sourceNode) return;

      const sourceNode = this._sourceNode;
      const gain = this._gainNode;
      const ctx = this._audioCtx;
      this._sourceNode = null;
      this._gainNode = null;

      if (!ctx || !gain || immediate) {
        this._cleanupNode(sourceNode, gain, ctx);
        return;
      }

      try {
        const now = ctx.currentTime;
        gain.gain.cancelScheduledValues(now);
        gain.gain.setValueAtTime(gain.gain.value, now);
        gain.gain.linearRampToValueAtTime(0.0, now + FADE_SEC);
        this._fadingOut = { sourceNode, gain, ctx };
        this._stopTimer = window.setTimeout(() => {
          this._stopTimer = null;
          this._fadingOut = null;
          this._cleanupNode(sourceNode, gain, ctx);
        }, Math.ceil(FADE_SEC * 1000) + 10);
      } catch (_) {
        this._cleanupNode(sourceNode, gain, ctx);
      }
    }
  }

  globalThis.ChildSafeBeepController = new BeepController();
})();
