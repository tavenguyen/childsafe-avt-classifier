(() => {
  "use strict";

  const CHUNK_DURATION_MS = 2000;
  const HEARTBEAT_INTERVAL_MS = 5000;
  const MAX_MISSED_HEARTBEATS = 2;
  const MAX_CHUNK_BYTES = 1.5 * 1024 * 1024;
  const REQUEST_TIMEOUT_MS = 8000;
  const VIDEO_BITS_PER_SECOND = 350000;
  const AUDIO_BITS_PER_SECOND = 48000;
  const DRM_SAMPLE_SIZE = 32;
  const DRM_CONSECUTIVE_LIMIT = 2;
  const DRM_LUMA_THRESHOLD = 12;
  const DRM_BLACK_RATIO_THRESHOLD = 0.98;
  const DRM_VARIANCE_THRESHOLD = 4;

  const state = {
    active: false,
    tabId: null,
    sessionId: null,
    videoId: null,
    backendUrl: null,
    demoAccessCode: null,
    chunkIndex: 0,
    chunksSent: 0,
    drmStopped: false,
    lastAction: null,
    consecutiveBlackFrames: 0,
    missedHeartbeats: 0,
    stream: null,
    audioCtx: null,
    gainNode: null,
    sourceNode: null,
    videoEl: null,
    sampleCanvas: null,
    sampleCtx: null,
    trackEndedCleanups: [],
    activeRecorder: null,
    chunkTimer: null,
    heartbeatTimer: null,
    heartbeatInFlight: false,
    startToken: 0,
  };

  function hasEbmlMagic(input) {
    const u8 = input instanceof Uint8Array
      ? input
      : ArrayBuffer.isView(input)
        ? new Uint8Array(input.buffer, input.byteOffset, input.byteLength)
        : input instanceof ArrayBuffer
          ? new Uint8Array(input)
          : null;
    if (!u8 || u8.byteLength < 4) {
      return false;
    }
    return u8[0] === 0x1a && u8[1] === 0x45 && u8[2] === 0xdf && u8[3] === 0xa3;
  }

  function computeLumaVariance(rgbaPixels) {
    if (!rgbaPixels || rgbaPixels.length < 4) {
      return { mean: 0, variance: 0, darkRatio: 1, count: 0 };
    }
    const pixelCount = Math.floor(rgbaPixels.length / 4);
    let sum = 0;
    let sumSq = 0;
    let darkCount = 0;
    for (let i = 0; i < pixelCount; i += 1) {
      const offset = i * 4;
      const r = rgbaPixels[offset];
      const g = rgbaPixels[offset + 1];
      const b = rgbaPixels[offset + 2];
      const luma = 0.299 * r + 0.587 * g + 0.114 * b;
      sum += luma;
      sumSq += luma * luma;
      if (luma < DRM_LUMA_THRESHOLD) {
        darkCount += 1;
      }
    }
    const mean = sum / pixelCount;
    const rawVariance = sumSq / pixelCount - mean * mean;
    return {
      mean,
      variance: rawVariance > 0 ? rawVariance : 0,
      darkRatio: darkCount / pixelCount,
      count: pixelCount,
    };
  }

  function isBlackFrame(rgbaPixels) {
    const stats = computeLumaVariance(rgbaPixels);
    if (stats.count === 0) {
      return false;
    }
    return (
      stats.darkRatio >= DRM_BLACK_RATIO_THRESHOLD &&
      stats.variance < DRM_VARIANCE_THRESHOLD
    );
  }

  function buildAvInferMeta({
    sessionId,
    videoId,
    chunkIndex = 0,
    windowSec = 2.0,
  }) {
    const safeIndex = Number.isFinite(chunkIndex) && chunkIndex >= 0
      ? Math.floor(chunkIndex)
      : 0;
    const safeWindowSec = windowSec === 2.0 ? 2.0 : 2.0;
    return {
      session_id: String(sessionId),
      source: "tab_capture",
      video_id: String(videoId || "tab_capture").slice(0, 64),
      timestamp_sec: safeIndex * safeWindowSec,
      window_sec: safeWindowSec,
      priority: "normal",
      is_seek: false,
      is_ad: false,
      playback_rate: 1.0,
      audio_lang: null,
    };
  }

  function base64UrlEncodeUtf8(text) {
    const encoder = new TextEncoder();
    const bytes = encoder.encode(String(text));
    let binary = "";
    for (let i = 0; i < bytes.length; i += 1) {
      binary += String.fromCharCode(bytes[i]);
    }
    const base64 = btoa(binary);
    return base64.replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
  }

  function encodeAvMetaHeader(meta) {
    return base64UrlEncodeUtf8(JSON.stringify(meta));
  }

  function normalizeBackendUrl(rawUrl) {
    if (!rawUrl || typeof rawUrl !== "string") {
      return "";
    }
    return rawUrl.trim().replace(/\/+$/g, "");
  }

  function pickRecorderMimeType() {
    const MR = globalThis.MediaRecorder;
    if (!MR || typeof MR.isTypeSupported !== "function") {
      return "video/webm;codecs=vp8,opus";
    }
    if (MR.isTypeSupported("video/webm;codecs=vp8,opus")) {
      return "video/webm;codecs=vp8,opus";
    }
    return "video/webm";
  }

  function closeOffscreenWindow() {
    if (globalThis.window && typeof globalThis.window.close === "function") {
      try {
        globalThis.window.close();
      } catch (_err) {
        // Ignore close errors.
      }
    }
  }

  function sendRuntimeMessage(payload) {
    const runtime = globalThis.chrome && globalThis.chrome.runtime;
    if (!runtime || typeof runtime.sendMessage !== "function") {
      return Promise.reject(new Error("chrome.runtime.sendMessage unavailable"));
    }
    try {
      const result = runtime.sendMessage(payload);
      if (result && typeof result.then === "function") {
        return result.then((response) => {
          if (runtime.lastError) {
            throw new Error(runtime.lastError.message || "chrome.runtime.lastError");
          }
          return response;
        });
      }
      if (runtime.lastError) {
        return Promise.reject(new Error(runtime.lastError.message || "chrome.runtime.lastError"));
      }
      return Promise.resolve(result);
    } catch (err) {
      return Promise.reject(err);
    }
  }

  function getState() {
    return {
      active: state.active,
      tabId: state.tabId,
      chunksSent: state.chunksSent,
      drmStopped: state.drmStopped,
      lastAction: state.lastAction,
    };
  }

  function clearTimers() {
    if (state.chunkTimer !== null) {
      clearTimeout(state.chunkTimer);
      state.chunkTimer = null;
    }
    if (state.heartbeatTimer !== null) {
      clearInterval(state.heartbeatTimer);
      state.heartbeatTimer = null;
    }
  }

  function sampleBlackFrameFromVideo() {
    const videoEl = state.videoEl;
    if (!videoEl || videoEl.readyState < 2) {
      return false;
    }
    if (!state.sampleCanvas || !state.sampleCtx) {
      if (typeof globalThis.OffscreenCanvas === "function") {
        state.sampleCanvas = new globalThis.OffscreenCanvas(
          DRM_SAMPLE_SIZE,
          DRM_SAMPLE_SIZE
        );
        state.sampleCtx = state.sampleCanvas.getContext("2d", {
          willReadFrequently: true,
        });
      }
    }
    if (!state.sampleCtx) {
      return false;
    }
    try {
      state.sampleCtx.drawImage(videoEl, 0, 0, DRM_SAMPLE_SIZE, DRM_SAMPLE_SIZE);
      const imageData = state.sampleCtx.getImageData(
        0,
        0,
        DRM_SAMPLE_SIZE,
        DRM_SAMPLE_SIZE
      );
      return isBlackFrame(imageData.data);
    } catch (_err) {
      return false;
    }
  }

  async function checkDrmGuard() {
    if (!sampleBlackFrameFromVideo()) {
      state.consecutiveBlackFrames = 0;
      return false;
    }
    state.consecutiveBlackFrames += 1;
    if (state.consecutiveBlackFrames >= DRM_CONSECUTIVE_LIMIT) {
      const tabId = state.tabId;
      const sessionId = state.sessionId;
      state.drmStopped = true;
      state.lastAction = "DRM_DETECTED";
      await stopCapture({ muteFirst: true, closeWindow: false });
      await sendRuntimeMessage({
        type: "TAB_CAPTURE_DRM_DETECTED",
        tabId,
        sessionId,
      }).catch(() => {});
      closeOffscreenWindow();
      return true;
    }
    return false;
  }

  async function uploadAvChunk(chunkBytes, chunkIndex, token) {
    if (!state.active || token !== state.startToken) {
      return;
    }
    if (!state.backendUrl) {
      return;
    }
    if (chunkBytes.byteLength === 0 || chunkBytes.byteLength > MAX_CHUNK_BYTES) {
      return;
    }
    if (!hasEbmlMagic(chunkBytes)) {
      return;
    }
    if (await checkDrmGuard()) {
      return;
    }

    const meta = buildAvInferMeta({
      sessionId: state.sessionId,
      videoId: state.videoId,
      chunkIndex,
      windowSec: 2.0,
    });
    const headers = {
      "Content-Type": "application/octet-stream",
      "X-ChildSafe-Meta": encodeAvMetaHeader(meta),
    };
    if (state.demoAccessCode) {
      headers["X-Demo-Code"] = state.demoAccessCode;
    }

    const controller = typeof globalThis.AbortController === "function"
      ? new globalThis.AbortController()
      : null;
    const timeoutId = controller
      ? setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)
      : null;

    try {
      const response = await fetch(`${state.backendUrl}/api/v1/infer/av-chunk`, {
        method: "POST",
        headers,
        body: chunkBytes,
        credentials: "omit",
        cache: "no-store",
        referrerPolicy: "no-referrer",
        signal: controller ? controller.signal : undefined,
      });
      if (!response || !response.ok) {
        return;
      }
      state.chunksSent += 1;
      const data = await response.json().catch(() => null);
      if (!data || !state.active || token !== state.startToken) {
        return;
      }
      if (typeof data.action === "string") {
        state.lastAction = data.action;
      }
      if (data.action === "HARD_BLOCK") {
        if (state.gainNode && state.gainNode.gain) {
          state.gainNode.gain.value = 0;
        }
        const tabId = state.tabId;
        const sessionId = state.sessionId;
        await sendRuntimeMessage({
          type: "TAB_CAPTURE_HARD_BLOCK",
          tabId,
          sessionId,
          triggeredLabel: data.triggered_label || null,
          probs: data.probs || null,
          latency_ms: data.latency_ms,
          cache_hit: Boolean(data.cache_hit),
          source_mode: data.source_mode || "tab_capture",
        }).catch(() => {});
        await stopCapture({ muteFirst: true, closeWindow: false });
        closeOffscreenWindow();
      } else {
        sendRuntimeMessage({
          type: "TAB_CAPTURE_HUD_TELEMETRY",
          tabId: state.tabId,
          sessionId: state.sessionId,
          action: typeof data.action === "string" ? data.action : "ALLOW",
          latency_ms: data.latency_ms,
          cache_hit: Boolean(data.cache_hit),
          source_mode: data.source_mode || "tab_capture",
          probs: data.probs && typeof data.probs === "object" ? data.probs : null,
          detail: data.reason || data.triggered_label || null,
        }).catch(() => {});
      }
    } catch (_err) {
      // Ignore transient network errors or timeouts for a single chunk.
    } finally {
      if (timeoutId !== null) {
        clearTimeout(timeoutId);
      }
    }
  }

  function startChunkCycle(token) {
    if (!state.active || token !== state.startToken || !state.stream) {
      return;
    }
    const MR = globalThis.MediaRecorder;
    if (!MR) {
      return;
    }

    const currentIndex = state.chunkIndex;
    state.chunkIndex += 1;

    const mimeType = pickRecorderMimeType();
    let recorder;
    try {
      try {
        recorder = new MR(state.stream, {
          mimeType,
          videoBitsPerSecond: VIDEO_BITS_PER_SECOND,
          audioBitsPerSecond: AUDIO_BITS_PER_SECOND,
        });
      } catch (_err) {
        recorder = new MR(state.stream, {
          videoBitsPerSecond: VIDEO_BITS_PER_SECOND,
          audioBitsPerSecond: AUDIO_BITS_PER_SECOND,
        });
      }
    } catch (_err) {
      state.activeRecorder = null;
      void stopCapture({ closeWindow: true });
      return;
    }

    state.activeRecorder = recorder;
    const blobs = [];

    recorder.ondataavailable = (event) => {
      if (event && event.data && event.data.size > 0) {
        blobs.push(event.data);
      }
    };

    recorder.onerror = () => {
      if (state.activeRecorder === recorder) {
        state.activeRecorder = null;
      }
    };

    recorder.onstop = () => {
      if (state.activeRecorder === recorder) {
        state.activeRecorder = null;
      }
      if (!state.active || token !== state.startToken || blobs.length === 0) {
        return;
      }
      const combined = new Blob(blobs, { type: mimeType || "video/webm" });
      if (combined.size === 0 || combined.size > MAX_CHUNK_BYTES) {
        return;
      }
      combined.arrayBuffer()
        .then((buf) => uploadAvChunk(new Uint8Array(buf), currentIndex, token))
        .catch(() => {});
    };

    // Independent recorder per chunk (PC-W5): never call start(timeslice).
    try {
      recorder.start();
    } catch (_err) {
      if (state.activeRecorder === recorder) {
        state.activeRecorder = null;
      }
      void stopCapture({ closeWindow: true });
      return;
    }

    state.chunkTimer = setTimeout(() => {
      state.chunkTimer = null;
      if (recorder.state !== "inactive") {
        try {
          recorder.stop();
        } catch (_err) {
          // Recorder already stopped.
        }
      }
      if (state.active && token === state.startToken) {
        startChunkCycle(token);
      }
    }, CHUNK_DURATION_MS);
  }

  async function runHeartbeatTick(token) {
    if (!state.active || token !== state.startToken || state.heartbeatInFlight) {
      return;
    }
    state.heartbeatInFlight = true;
    try {
      const response = await sendRuntimeMessage({
        type: "OFFSCREEN_HEARTBEAT",
        tabId: state.tabId,
        sessionId: state.sessionId,
      });
      if (!state.active || token !== state.startToken) {
        return;
      }
      if (!response || response.ok !== true) {
        state.missedHeartbeats += 1;
      } else {
        state.missedHeartbeats = 0;
      }
    } catch (_err) {
      if (state.active && token === state.startToken) {
        state.missedHeartbeats += 1;
      }
    } finally {
      state.heartbeatInFlight = false;
    }

    if (
      state.active &&
      token === state.startToken &&
      state.missedHeartbeats >= MAX_MISSED_HEARTBEATS
    ) {
      await stopCapture({ closeWindow: true });
    }
  }

  function startHeartbeat(token) {
    if (state.heartbeatTimer !== null) {
      clearInterval(state.heartbeatTimer);
    }
    state.heartbeatTimer = setInterval(() => {
      void runHeartbeatTick(token);
    }, HEARTBEAT_INTERVAL_MS);
  }

  async function stopCapture(options = {}) {
    const { muteFirst = false, closeWindow = false } = options;
    state.startToken += 1;
    state.active = false;
    clearTimers();

    if (muteFirst && state.gainNode && state.gainNode.gain) {
      state.gainNode.gain.value = 0;
    }

    if (state.activeRecorder) {
      const recorder = state.activeRecorder;
      state.activeRecorder = null;
      if (recorder.state !== "inactive") {
        try {
          recorder.stop();
        } catch (_err) {
          // Ignore recorder stop errors during teardown.
        }
      }
    }

    if (state.videoEl) {
      try {
        if (typeof state.videoEl.pause === "function") {
          state.videoEl.pause();
        }
        state.videoEl.srcObject = null;
      } catch (_err) {
        // Ignore cleanup errors.
      }
      state.videoEl = null;
    }

    state.sampleCanvas = null;
    state.sampleCtx = null;

    if (state.sourceNode && typeof state.sourceNode.disconnect === "function") {
      try {
        state.sourceNode.disconnect();
      } catch (_err) {
        // Ignore disconnect errors.
      }
    }
    state.sourceNode = null;

    if (state.gainNode && typeof state.gainNode.disconnect === "function") {
      try {
        state.gainNode.disconnect();
      } catch (_err) {
        // Ignore disconnect errors.
      }
    }
    state.gainNode = null;

    if (state.trackEndedCleanups.length > 0) {
      const cleanups = state.trackEndedCleanups;
      state.trackEndedCleanups = [];
      for (const cleanup of cleanups) {
        try {
          cleanup();
        } catch (_err) {
          // Ignore track listener cleanup errors.
        }
      }
    }

    if (state.stream) {
      try {
        const tracks = typeof state.stream.getTracks === "function"
          ? state.stream.getTracks()
          : [];
        for (const track of tracks) {
          if (track && typeof track.stop === "function") {
            track.stop();
          }
        }
      } catch (_err) {
        // Ignore track stop errors.
      }
      state.stream = null;
    }

    if (state.audioCtx) {
      const ctx = state.audioCtx;
      state.audioCtx = null;
      if (typeof ctx.close === "function") {
        try {
          await ctx.close();
        } catch (_err) {
          // Ignore audio context close errors.
        }
      }
    }

    state.tabId = null;
    state.sessionId = null;
    state.videoId = null;
    state.backendUrl = null;
    state.demoAccessCode = null;
    state.chunkIndex = 0;
    state.consecutiveBlackFrames = 0;
    state.missedHeartbeats = 0;
    state.heartbeatInFlight = false;

    if (closeWindow) {
      closeOffscreenWindow();
    }

    return getState();
  }

  async function cleanupStaleStart({ stream, audioCtx, videoEl, sourceNode, gainNode }) {
    if (videoEl) {
      try {
        if (typeof videoEl.pause === "function") {
          videoEl.pause();
        }
        videoEl.srcObject = null;
      } catch (_err) {
        // Ignore cleanup errors.
      }
      if (state.videoEl === videoEl) {
        state.videoEl = null;
      }
    }
    if (sourceNode && typeof sourceNode.disconnect === "function") {
      try {
        sourceNode.disconnect();
      } catch (_err) {
        // Ignore disconnect errors.
      }
      if (state.sourceNode === sourceNode) {
        state.sourceNode = null;
      }
    }
    if (gainNode && typeof gainNode.disconnect === "function") {
      try {
        gainNode.disconnect();
      } catch (_err) {
        // Ignore disconnect errors.
      }
      if (state.gainNode === gainNode) {
        state.gainNode = null;
      }
    }
    if (stream) {
      try {
        const tracks = typeof stream.getTracks === "function" ? stream.getTracks() : [];
        for (const track of tracks) {
          if (track && typeof track.stop === "function") {
            track.stop();
          }
        }
      } catch (_err) {
        // Ignore track stop errors.
      }
      if (state.stream === stream) {
        state.stream = null;
      }
    }
    if (audioCtx) {
      if (state.audioCtx === audioCtx) {
        state.audioCtx = null;
      }
      if (typeof audioCtx.close === "function") {
        try {
          await audioCtx.close();
        } catch (_err) {
          // Ignore audio context close errors.
        }
      }
    }
  }

  async function startCapture(message) {
    if (!message || !message.streamId) {
      throw new Error("streamId is required to start tab capture");
    }

    await stopCapture({ closeWindow: false });

    const token = state.startToken + 1;
    state.startToken = token;
    state.tabId = message.tabId ?? null;
    state.sessionId = message.sessionId || null;
    state.videoId = message.videoId || "tab_capture";
    state.backendUrl = normalizeBackendUrl(message.backendUrl);
    state.demoAccessCode = message.demoAccessCode || null;
    state.chunkIndex = 0;
    state.chunksSent = 0;
    state.drmStopped = false;
    state.lastAction = null;
    state.consecutiveBlackFrames = 0;
    state.missedHeartbeats = 0;

    const stream = await globalThis.navigator.mediaDevices.getUserMedia({
      audio: {
        mandatory: {
          chromeMediaSource: "tab",
          chromeMediaSourceId: message.streamId,
        },
      },
      video: {
        mandatory: {
          chromeMediaSource: "tab",
          chromeMediaSourceId: message.streamId,
          maxWidth: 384,
          maxHeight: 216,
          maxFrameRate: 8,
        },
      },
    });

    if (token !== state.startToken) {
      await cleanupStaleStart({ stream });
      return getState();
    }

    state.stream = stream;
    let audioCtx = null;
    let sourceNode = null;
    let gainNode = null;
    let videoEl = null;

    // Audio passthrough graph (PC-W1 / P3-W3): never mute user's speakers.
    const AudioCtx = globalThis.AudioContext || globalThis.webkitAudioContext;
    if (AudioCtx) {
      audioCtx = new AudioCtx();
      state.audioCtx = audioCtx;
      if (audioCtx.state === "suspended" && typeof audioCtx.resume === "function") {
        await audioCtx.resume().catch(() => {});
      }
      if (token !== state.startToken) {
        await cleanupStaleStart({ stream, audioCtx });
        return getState();
      }
      sourceNode = audioCtx.createMediaStreamSource(stream);
      gainNode = audioCtx.createGain();
      gainNode.gain.value = 1.0;
      sourceNode.connect(gainNode);
      gainNode.connect(audioCtx.destination);
      state.sourceNode = sourceNode;
      state.gainNode = gainNode;
    }

    // Hidden video element for DRM black-frame sampling (RC-1).
    if (globalThis.document && typeof globalThis.document.createElement === "function") {
      try {
        videoEl = globalThis.document.createElement("video");
        videoEl.muted = true;
        videoEl.playsInline = true;
        videoEl.srcObject = stream;
        if (typeof videoEl.play === "function") {
          await videoEl.play().catch(() => {});
        }
        if (token !== state.startToken) {
          await cleanupStaleStart({ stream, audioCtx, videoEl, sourceNode, gainNode });
          return getState();
        }
        state.videoEl = videoEl;
      } catch (_err) {
        state.videoEl = null;
      }
    }

    if (token !== state.startToken) {
      await cleanupStaleStart({ stream, audioCtx, videoEl, sourceNode, gainNode });
      return getState();
    }

    const tracks = typeof stream.getTracks === "function" ? stream.getTracks() : [];
    for (const track of tracks) {
      if (!track) continue;
      const onEnded = () => {
        if (state.active && token === state.startToken) {
          void stopCapture({ closeWindow: true });
        }
      };
      if (typeof track.addEventListener === "function") {
        track.addEventListener("ended", onEnded);
        state.trackEndedCleanups.push(() => {
          if (typeof track.removeEventListener === "function") {
            track.removeEventListener("ended", onEnded);
          }
        });
      } else {
        track.onended = onEnded;
        state.trackEndedCleanups.push(() => {
          if (track.onended === onEnded) {
            track.onended = null;
          }
        });
      }
    }

    state.active = true;
    startHeartbeat(token);
    startChunkCycle(token);
    return getState();
  }

  function handleRuntimeMessage(message, sender, sendResponse) {
    const runtimeId = globalThis.chrome && globalThis.chrome.runtime
      ? globalThis.chrome.runtime.id
      : null;
    if (!sender || !runtimeId || sender.id !== runtimeId || sender.tab) {
      return false;
    }
    if (!message || typeof message.type !== "string") {
      return false;
    }

    if (message.type === "OFFSCREEN_GET_STATE") {
      sendResponse(getState());
      return false;
    }

    if (message.type === "OFFSCREEN_STOP_CAPTURE") {
      stopCapture({ closeWindow: false })
        .then((res) => sendResponse({ ok: true, state: res }))
        .catch((err) => sendResponse({ ok: false, error: String(err && err.message || err) }));
      return true;
    }

    if (message.type === "OFFSCREEN_START_CAPTURE") {
      startCapture(message)
        .then((res) => sendResponse({ ok: true, state: res }))
        .catch((err) => sendResponse({ ok: false, error: String(err && err.message || err) }));
      return true;
    }

    return false;
  }

  if (
    globalThis.chrome &&
    globalThis.chrome.runtime &&
    globalThis.chrome.runtime.onMessage &&
    typeof globalThis.chrome.runtime.onMessage.addListener === "function"
  ) {
    globalThis.chrome.runtime.onMessage.addListener(handleRuntimeMessage);
  }

  globalThis.__ChildSafeOffscreenTest = {
    encodeAvMetaHeader,
    hasEbmlMagic,
    computeLumaVariance,
    isBlackFrame,
    buildAvInferMeta,
    startCapture,
    stopCapture,
    getState,
  };
})();
