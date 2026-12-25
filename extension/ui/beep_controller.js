/**
 * ChildSafe AVT - Soft Intervention Beep Controller (Phase 3)
 *
 * Implements:
 * - ±0.15 s span padding and merging when gap < 0.25 s (prioritizing "beep" over "silent_mute").
 * - U3: requestAnimationFrame loop (~16.6 ms), NOT ontimeupdate (250 ms).
 * - U4: Web Audio API 1000 Hz sine wave, GainNode peak 0.15, 15 ms fade-in/out;
 *       graceful fallback to Silent Mute if AudioContext is blocked by autoplay policy.
 * - U5: stopImmediate() hooked to pause/seeking/ended/SPA navigation.
 * - Preserves userWasMuted and hides .ytp-caption-window-container during active spans.
 */
(() => {
  "use strict";

  const PAD_SEC = 0.15;
  const MERGE_GAP_SEC = 0.25;
  const BEEP_FREQ_HZ = 1000;
  const BEEP_PEAK_GAIN = 0.15;
  const FADE_SEC = 0.015;
  const CAPTION_SELECTOR = ".ytp-caption-window-container";
  const CAPTION_HIDDEN_ATTR = "data-childsafe-caption-hidden";

  function normalizeMode(rawMode) {
    return rawMode === "silent_mute" ? "silent_mute" : "beep";
  }

  /**
   * Pads each span by ±0.15 s and merges overlapping/close spans (gap < 0.25 s).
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
        start_sec: Math.max(0, start - PAD_SEC),
        end_sec: end + PAD_SEC,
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
      this._adPaused = false;
      this._isActive = false;
      this._activeMode = null;
      this._userWasMuted = null;
      this._captionsHidden = false;
      this._savedCaptionVisibility = "";

      this._audioCtx = null;
      this._osc = null;
      this._gainNode = null;
      this._stopTimer = null;

      this._onTick = this._tick.bind(this);
      this._onStartLoop = this._startLoop.bind(this);
      this._onStopImmediate = this.stopImmediate.bind(this);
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
      this._video.addEventListener("ended", this._onStopImmediate);

      if (!this._video.paused && this._spans.length > 0) {
        this._startLoop();
      }
      return true;
    }

    detach() {
      this.stopImmediate();
      if (this._video) {
        this._video.removeEventListener("play", this._onStartLoop);
        this._video.removeEventListener("playing", this._onStartLoop);
        this._video.removeEventListener("pause", this._onStopImmediate);
        this._video.removeEventListener("seeking", this._onStopImmediate);
        this._video.removeEventListener("ended", this._onStopImmediate);
        this._video = null;
      }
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
      if (this._spans.length === 0) {
        this.stopImmediate();
      } else if (this._video && !this._video.paused) {
        this._startLoop();
      }
    }

    addSpans(newSpans) {
      if (!Array.isArray(newSpans) || newSpans.length === 0) return;
      this._rawSpans = this._rawSpans.concat(newSpans);
      this._spans = padAndMergeSpans(this._rawSpans);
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
      if (ctx.state === "suspended") {
        ctx.resume().catch(() => {
          // Autoplay policy blocked resume; fall back silently to mute-only.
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
      if (this._rafId !== null) return;
      if (!this._video || this._video.paused || this._spans.length === 0) return;
      this._rafId = window.requestAnimationFrame(this._onTick);
    }

    _stopLoop() {
      if (this._rafId !== null) {
        window.cancelAnimationFrame(this._rafId);
        this._rafId = null;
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
      this._rafId = null;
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
        const effectiveMode =
          this._globalMode === "silent_mute" ? "silent_mute" : activeSpan.mode;
        this._enterIntervention(effectiveMode);
      } else if (this._isActive) {
        this._exitIntervention();
      }

      this._rafId = window.requestAnimationFrame(this._onTick);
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
          this._startTone();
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

    _startTone() {
      if (this._stopTimer !== null) {
        window.clearTimeout(this._stopTimer);
        this._stopTimer = null;
      }
      if (this._osc) return;

      const ctx = this._ensureAudioContext();
      if (!ctx) return;

      if (ctx.state === "suspended") {
        // U4: Attempt resume; if still suspended due to autoplay policy, stay Silent Mute.
        ctx.resume().catch(() => {});
        if (ctx.state === "suspended") return;
      }

      try {
        const now = ctx.currentTime;
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();

        osc.type = "sine";
        osc.frequency.setValueAtTime(BEEP_FREQ_HZ, now);

        gain.gain.setValueAtTime(0.0, now);
        gain.gain.linearRampToValueAtTime(BEEP_PEAK_GAIN, now + FADE_SEC);

        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now);

        this._osc = osc;
        this._gainNode = gain;
      } catch (_) {
        this._osc = null;
        this._gainNode = null;
      }
    }

    _stopTone(immediate) {
      if (this._stopTimer !== null) {
        window.clearTimeout(this._stopTimer);
        this._stopTimer = null;
      }
      if (!this._osc) return;

      const osc = this._osc;
      const gain = this._gainNode;
      const ctx = this._audioCtx;
      this._osc = null;
      this._gainNode = null;

      if (!ctx || !gain || immediate) {
        try {
          if (gain && ctx) {
            gain.gain.cancelScheduledValues(ctx.currentTime);
            gain.gain.setValueAtTime(0.0, ctx.currentTime);
          }
          osc.stop();
          osc.disconnect();
          if (gain) gain.disconnect();
        } catch (_) {
          // Oscillator already stopped
        }
        return;
      }

      try {
        const now = ctx.currentTime;
        gain.gain.cancelScheduledValues(now);
        gain.gain.setValueAtTime(gain.gain.value, now);
        gain.gain.linearRampToValueAtTime(0.0, now + FADE_SEC);
        this._stopTimer = window.setTimeout(() => {
          this._stopTimer = null;
          try {
            osc.stop();
            osc.disconnect();
            gain.disconnect();
          } catch (_) {
            // Oscillator already stopped
          }
        }, Math.ceil(FADE_SEC * 1000) + 10);
      } catch (_) {
        try {
          osc.stop();
          osc.disconnect();
        } catch (__) {
          // ignore
        }
      }
    }
  }

  globalThis.ChildSafeBeepController = new BeepController();
})();
