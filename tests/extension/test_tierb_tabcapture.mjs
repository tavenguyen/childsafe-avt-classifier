import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const OFFSCREEN_HTML_PATH = path.join(REPO_ROOT, "extension", "offscreen.html");
const OFFSCREEN_JS_PATH = path.join(REPO_ROOT, "extension", "offscreen.js");

function decodeBase64UrlJson(token) {
  const padded = token + "=".repeat((4 - (token.length % 4)) % 4);
  const base64 = padded.replace(/-/g, "+").replace(/_/g, "/");
  return JSON.parse(Buffer.from(base64, "base64").toString("utf8"));
}

function loadOffscreen(options = {}) {
  const code = fs.readFileSync(OFFSCREEN_JS_PATH, "utf8");
  const intervals = [];
  const timeouts = [];
  let nextTimerId = 1;
  let messageListener = null;

  const mockSetInterval = (fn, ms) => {
    const id = nextTimerId++;
    intervals.push({ id, fn, ms, cleared: false });
    return id;
  };
  const mockClearInterval = (id) => {
    const entry = intervals.find((item) => item.id === id);
    if (entry) entry.cleared = true;
  };
  const mockSetTimeout = (fn, ms) => {
    const id = nextTimerId++;
    timeouts.push({ id, fn, ms, cleared: false });
    return id;
  };
  const mockClearTimeout = (id) => {
    const entry = timeouts.find((item) => item.id === id);
    if (entry) entry.cleared = true;
  };

  const chromeMock = {
    runtime: {
      id: "childsafe-ext-id",
      onMessage: {
        addListener(fn) {
          messageListener = fn;
        },
      },
      sendMessage: options.sendMessage || (async () => ({ ok: true })),
    },
  };

  const context = {
    console,
    TextEncoder,
    Uint8Array,
    ArrayBuffer,
    Blob,
    btoa: (str) => Buffer.from(str, "binary").toString("base64"),
    setInterval: mockSetInterval,
    clearInterval: mockClearInterval,
    setTimeout: mockSetTimeout,
    clearTimeout: mockClearTimeout,
    chrome: chromeMock,
    navigator: options.navigator || {
      mediaDevices: {
        getUserMedia: async () => {
          throw new Error("getUserMedia mock not configured");
        },
      },
    },
    AudioContext: options.AudioContext,
    MediaRecorder: options.MediaRecorder,
    fetch: options.fetch || (async () => ({ ok: true, json: async () => ({ action: "ALLOW" }) })),
    window: options.window || { close() {} },
    document: options.document,
    OffscreenCanvas: options.OffscreenCanvas,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(code, context, { filename: OFFSCREEN_JS_PATH });

  return {
    api: context.__ChildSafeOffscreenTest,
    intervals,
    timeouts,
    getMessageListener: () => messageListener,
  };
}

function createFakeStream() {
  const tracks = [
    { kind: "audio", stopped: false, stop() { this.stopped = true; } },
    { kind: "video", stopped: false, stop() { this.stopped = true; } },
  ];
  return {
    tracks,
    getTracks() {
      return tracks;
    },
  };
}

function createFakeAudioContextClass() {
  const instances = [];
  class FakeAudioContext {
    constructor() {
      this.state = "running";
      this.closed = false;
      this.destination = { type: "destination" };
      this.connections = [];
      this.gainNode = null;
      this.sourceNode = null;
      instances.push(this);
    }
    async resume() {
      this.state = "running";
    }
    createMediaStreamSource(stream) {
      const node = {
        type: "source",
        stream,
        disconnected: false,
        connect: (target) => {
          this.connections.push(["source", target]);
          return target;
        },
        disconnect: () => {
          node.disconnected = true;
        },
      };
      this.sourceNode = node;
      return node;
    }
    createGain() {
      const node = {
        type: "gain",
        gain: { value: 1.0 },
        disconnected: false,
        connect: (target) => {
          this.connections.push(["gain", target]);
          return target;
        },
        disconnect: () => {
          node.disconnected = true;
        },
      };
      this.gainNode = node;
      return node;
    }
    async close() {
      this.closed = true;
      this.state = "closed";
    }
  }
  return { FakeAudioContext, instances };
}

function createFakeMediaRecorderClass() {
  const instances = [];
  class FakeMediaRecorder {
    static isTypeSupported(mime) {
      return mime === "video/webm;codecs=vp8,opus";
    }
    constructor(stream, opts) {
      this.stream = stream;
      this.opts = opts;
      this.state = "inactive";
      this.startArgs = null;
      this.ondataavailable = null;
      this.onstop = null;
      this.onerror = null;
      instances.push(this);
    }
    start(...args) {
      this.state = "recording";
      this.startArgs = args;
    }
    stop() {
      this.state = "inactive";
      if (this.onstop) this.onstop();
    }
  }
  return { FakeMediaRecorder, instances };
}

test("offscreen.html has zero inline scripts and loads offscreen.js", () => {
  const html = fs.readFileSync(OFFSCREEN_HTML_PATH, "utf8");
  const scriptMatches = [...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)];
  assert.equal(scriptMatches.length, 1);
  assert.match(scriptMatches[0][1], /src=["']offscreen\.js["']/i);
  assert.equal(scriptMatches[0][2].trim(), "");
  assert.doesNotMatch(html, /https?:\/\//i);
});

test("buildAvInferMeta and encodeAvMetaHeader match exact AVInferRequest schema", () => {
  const { api } = loadOffscreen();
  const sessionId = "550e8400-e29b-41d4-a716-446655440000";
  const meta = api.buildAvInferMeta({
    sessionId,
    videoId: "site_video_42",
    chunkIndex: 3,
    windowSec: 2.0,
  });

  const expectedKeys = [
    "audio_lang",
    "is_ad",
    "is_seek",
    "playback_rate",
    "priority",
    "session_id",
    "source",
    "timestamp_sec",
    "video_id",
    "window_sec",
  ];
  assert.deepEqual(Object.keys(meta).sort(), expectedKeys);
  assert.equal(meta.session_id, sessionId);
  assert.equal(meta.source, "tab_capture");
  assert.equal(meta.video_id, "site_video_42");
  assert.equal(meta.timestamp_sec, 6.0);
  assert.equal(meta.window_sec, 2.0);
  assert.equal(meta.priority, "normal");
  assert.equal(meta.is_seek, false);
  assert.equal(meta.is_ad, false);
  assert.equal(meta.playback_rate, 1.0);
  assert.equal(meta.audio_lang, null);

  const encoded = api.encodeAvMetaHeader(meta);
  assert.match(encoded, /^[A-Za-z0-9_-]+$/);
  assert.deepEqual(decodeBase64UrlJson(encoded), { ...meta });
});

test("hasEbmlMagic validates EBML header on independent chunks (PC-W5)", () => {
  const { api } = loadOffscreen();
  const chunk1 = new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 0x01, 0x02]);
  const chunk2 = new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 0x9f, 0x00]);
  const badFragment = new Uint8Array([0x1f, 0x43, 0xb6, 0x75, 0x01, 0x02]);
  const tooShort = new Uint8Array([0x1a, 0x45, 0xdf]);

  assert.equal(api.hasEbmlMagic(chunk1), true);
  assert.equal(api.hasEbmlMagic(chunk2), true);
  assert.equal(api.hasEbmlMagic(badFragment), false);
  assert.equal(api.hasEbmlMagic(tooShort), false);
});

test("isBlackFrame detects DRM black frame and passes normal frames (RC-1)", () => {
  const { api } = loadOffscreen();
  const size = 32 * 32;
  const blackRgba = new Uint8Array(size * 4);
  for (let i = 0; i < size; i += 1) {
    blackRgba[i * 4] = 2;
    blackRgba[i * 4 + 1] = 2;
    blackRgba[i * 4 + 2] = 2;
    blackRgba[i * 4 + 3] = 255;
  }
  assert.equal(api.isBlackFrame(blackRgba), true);

  const brightRgba = new Uint8Array(size * 4);
  for (let i = 0; i < size; i += 1) {
    brightRgba[i * 4] = i % 256;
    brightRgba[i * 4 + 1] = 120;
    brightRgba[i * 4 + 2] = 200;
    brightRgba[i * 4 + 3] = 255;
  }
  assert.equal(api.isBlackFrame(brightRgba), false);
});

test("startCapture connects AudioContext passthrough and uses independent recorder (PC-W1, PC-W5)", async () => {
  const stream = createFakeStream();
  let capturedConstraints = null;
  const { FakeAudioContext, instances: audioInstances } = createFakeAudioContextClass();
  const { FakeMediaRecorder, instances: recorderInstances } = createFakeMediaRecorderClass();

  const { api, intervals } = loadOffscreen({
    navigator: {
      mediaDevices: {
        getUserMedia: async (constraints) => {
          capturedConstraints = constraints;
          return stream;
        },
      },
    },
    AudioContext: FakeAudioContext,
    MediaRecorder: FakeMediaRecorder,
  });

  await api.startCapture({
    streamId: "stream-abc",
    tabId: 7,
    sessionId: "550e8400-e29b-41d4-a716-446655440000",
    videoId: "vid_1",
    backendUrl: "https://example.invalid",
  });

  assert.equal(capturedConstraints.video.mandatory.maxWidth, 384);
  assert.equal(capturedConstraints.video.mandatory.maxHeight, 216);
  assert.equal(capturedConstraints.video.mandatory.maxFrameRate, 8);
  assert.equal(capturedConstraints.audio.mandatory.chromeMediaSource, "tab");

  assert.equal(audioInstances.length, 1);
  const ctx = audioInstances[0];
  assert.equal(ctx.connections.length, 2);
  assert.deepEqual(ctx.connections[0], ["source", ctx.gainNode]);
  assert.deepEqual(ctx.connections[1], ["gain", ctx.destination]);
  assert.equal(ctx.gainNode.gain.value, 1.0);

  assert.equal(recorderInstances.length, 1);
  assert.deepEqual(recorderInstances[0].startArgs, []);
  assert.equal(intervals.length, 1);
  assert.equal(intervals[0].ms, 5000);
});

test("stopCapture stops all tracks, closes AudioContext, and clears heartbeat timer (PC-W4)", async () => {
  const stream = createFakeStream();
  const { FakeAudioContext, instances: audioInstances } = createFakeAudioContextClass();
  const { FakeMediaRecorder } = createFakeMediaRecorderClass();

  const { api, intervals } = loadOffscreen({
    navigator: { mediaDevices: { getUserMedia: async () => stream } },
    AudioContext: FakeAudioContext,
    MediaRecorder: FakeMediaRecorder,
  });

  await api.startCapture({
    streamId: "stream-stop",
    tabId: 12,
    sessionId: "550e8400-e29b-41d4-a716-446655440000",
    videoId: "vid_2",
    backendUrl: "https://example.invalid",
  });

  assert.equal(api.getState().active, true);

  await api.stopCapture();

  assert.equal(api.getState().active, false);
  assert.equal(stream.tracks.every((t) => t.stopped), true);
  assert.equal(audioInstances[0].closed, true);
  assert.equal(intervals[0].cleared, true);
});

test("two consecutive missed heartbeats trigger automatic teardown and window.close (PC-W4)", async () => {
  const stream = createFakeStream();
  const { FakeAudioContext, instances: audioInstances } = createFakeAudioContextClass();
  const { FakeMediaRecorder } = createFakeMediaRecorderClass();
  let windowClosed = false;

  const { api, intervals } = loadOffscreen({
    navigator: { mediaDevices: { getUserMedia: async () => stream } },
    AudioContext: FakeAudioContext,
    MediaRecorder: FakeMediaRecorder,
    sendMessage: async () => ({ ok: false }),
    window: { close() { windowClosed = true; } },
  });

  await api.startCapture({
    streamId: "stream-hb",
    tabId: 9,
    sessionId: "550e8400-e29b-41d4-a716-446655440000",
    videoId: "vid_3",
    backendUrl: "https://example.invalid",
  });

  assert.equal(intervals.length, 1);
  // First missed heartbeat: still active.
  intervals[0].fn();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(api.getState().active, true);
  assert.equal(windowClosed, false);

  // Second consecutive missed heartbeat: automatic teardown.
  intervals[0].fn();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(api.getState().active, false);
  assert.equal(stream.tracks.every((t) => t.stopped), true);
  assert.equal(audioInstances[0].closed, true);
  assert.equal(windowClosed, true);
});

test("heartbeat returning empty object {} without ok:true counts as missed (MAJOR-3)", async () => {
  const stream = createFakeStream();
  const { FakeAudioContext, instances: audioInstances } = createFakeAudioContextClass();
  const { FakeMediaRecorder } = createFakeMediaRecorderClass();
  let windowClosed = false;

  const { api, intervals } = loadOffscreen({
    navigator: { mediaDevices: { getUserMedia: async () => stream } },
    AudioContext: FakeAudioContext,
    MediaRecorder: FakeMediaRecorder,
    sendMessage: async () => ({}),
    window: { close() { windowClosed = true; } },
  });

  await api.startCapture({
    streamId: "stream-hb-empty",
    tabId: 10,
    sessionId: "550e8400-e29b-41d4-a716-446655440000",
    videoId: "vid_empty_hb",
    backendUrl: "https://example.invalid",
  });

  intervals[0].fn();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(api.getState().active, true);
  assert.equal(windowClosed, false);

  intervals[0].fn();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(api.getState().active, false);
  assert.equal(audioInstances[0].closed, true);
  assert.equal(windowClosed, true);
});

test("HARD_BLOCK mutes gainNode, awaits TAB_CAPTURE_HARD_BLOCK before stopping tracks and window.close (MAJOR-1, FIX #6)", async () => {
  const events = [];
  const stream = {
    tracks: [
      { kind: "audio", stopped: false, stop() { this.stopped = true; events.push("track.stop:audio"); } },
      { kind: "video", stopped: false, stop() { this.stopped = true; events.push("track.stop:video"); } },
    ],
    getTracks() {
      return this.tracks;
    },
  };
  const { FakeAudioContext, instances: audioInstances } = createFakeAudioContextClass();
  const { FakeMediaRecorder, instances: recorderInstances } = createFakeMediaRecorderClass();
  let resolveSend;
  const sendPromise = new Promise((resolve) => {
    resolveSend = resolve;
  });

  const { api } = loadOffscreen({
    navigator: { mediaDevices: { getUserMedia: async () => stream } },
    AudioContext: FakeAudioContext,
    MediaRecorder: FakeMediaRecorder,
    sendMessage: async (msg) => {
      events.push(`send:${msg.type}`);
      if (msg.type === "TAB_CAPTURE_HARD_BLOCK") {
        await sendPromise;
        events.push("send:resolved");
      }
      return { ok: true };
    },
    fetch: async () => ({
      ok: true,
      json: async () => ({
        action: "HARD_BLOCK",
        triggered_label: "violence",
        probs: { violence: 0.95, disturbing: 0.1, nsfw: 0.05 },
      }),
    }),
    window: {
      close() {
        events.push("window.close");
      },
    },
  });

  await api.startCapture({
    streamId: "stream-block",
    tabId: 15,
    sessionId: "550e8400-e29b-41d4-a716-446655440000",
    videoId: "vid_block",
    backendUrl: "https://example.invalid",
  });

  const ebmlChunk = new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 0x01, 0x02, 0x03, 0x04]);
  const rec = recorderInstances[0];
  rec.ondataavailable({ data: new Blob([ebmlChunk], { type: "video/webm" }) });
  rec.stop();

  for (let i = 0; i < 6; i += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }

  assert.equal(audioInstances[0].gainNode.gain.value, 0);
  assert.equal(events.includes("send:TAB_CAPTURE_HARD_BLOCK"), true);
  assert.equal(events.includes("track.stop:audio"), false);
  assert.equal(events.includes("window.close"), false);

  resolveSend({ ok: true });
  for (let i = 0; i < 6; i += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }

  assert.equal(api.getState().active, false);
  const sendIdx = events.indexOf("send:resolved");
  const stopIdx = events.indexOf("track.stop:audio");
  const closeIdx = events.indexOf("window.close");
  assert.ok(sendIdx >= 0 && stopIdx > sendIdx && closeIdx > stopIdx);
});

test("two consecutive black frames trigger TAB_CAPTURE_DRM_DETECTED and stop capture (RC-1, MAJOR-1)", async () => {
  const stream = createFakeStream();
  const { FakeAudioContext, instances: audioInstances } = createFakeAudioContextClass();
  const { FakeMediaRecorder, instances: recorderInstances } = createFakeMediaRecorderClass();
  const events = [];
  let fetchCalls = 0;

  const blackRgba = new Uint8Array(32 * 32 * 4);
  for (let i = 0; i < 32 * 32; i += 1) {
    blackRgba[i * 4] = 1;
    blackRgba[i * 4 + 1] = 1;
    blackRgba[i * 4 + 2] = 1;
    blackRgba[i * 4 + 3] = 255;
  }

  class FakeOffscreenCanvas {
    getContext() {
      return {
        drawImage() {},
        getImageData() {
          return { data: blackRgba };
        },
      };
    }
  }

  const fakeVideoEl = {
    readyState: 2,
    muted: true,
    playsInline: true,
    srcObject: null,
    async play() {},
    pause() {},
  };

  const { api, timeouts } = loadOffscreen({
    navigator: { mediaDevices: { getUserMedia: async () => stream } },
    AudioContext: FakeAudioContext,
    MediaRecorder: FakeMediaRecorder,
    OffscreenCanvas: FakeOffscreenCanvas,
    document: { createElement: () => fakeVideoEl },
    sendMessage: async (msg) => {
      events.push(`send:${msg.type}`);
      return { ok: true };
    },
    fetch: async () => {
      fetchCalls += 1;
      return { ok: true, json: async () => ({ action: "ALLOW" }) };
    },
    window: {
      close() {
        events.push("window.close");
      },
    },
  });

  await api.startCapture({
    streamId: "stream-drm",
    tabId: 18,
    sessionId: "550e8400-e29b-41d4-a716-446655440000",
    videoId: "vid_drm",
    backendUrl: "https://example.invalid",
  });

  const ebmlChunk = new Uint8Array([0x1a, 0x45, 0xdf, 0xa3, 0x01, 0x02, 0x03, 0x04]);

  // First black frame: allowed to upload, increments counter.
  const rec1 = recorderInstances[0];
  rec1.ondataavailable({ data: new Blob([ebmlChunk], { type: "video/webm" }) });
  // Trigger next cycle (simulating 2000ms timer firing).
  const cycleTimer = timeouts.find((t) => t.ms === 2000);
  cycleTimer.fn();

  for (let i = 0; i < 8; i += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }
  assert.equal(fetchCalls, 1);
  assert.equal(api.getState().active, true);
  assert.equal(api.getState().drmStopped, false);

  // Second consecutive black frame: stops capture, sends TAB_CAPTURE_DRM_DETECTED, then closes window.
  const rec2 = recorderInstances[1];
  rec2.ondataavailable({ data: new Blob([ebmlChunk], { type: "video/webm" }) });
  rec2.stop();

  for (let i = 0; i < 8; i += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }

  assert.equal(fetchCalls, 1);
  assert.equal(api.getState().active, false);
  assert.equal(api.getState().drmStopped, true);
  assert.equal(audioInstances[0].closed, true);
  assert.equal(stream.tracks.every((t) => t.stopped), true);
  const drmIdx = events.indexOf("send:TAB_CAPTURE_DRM_DETECTED");
  const closeIdx = events.indexOf("window.close");
  assert.ok(drmIdx >= 0 && closeIdx > drmIdx);
});

test("OFFSCREEN_STOP_CAPTURE responds without calling window.close (MAJOR-1)", async () => {
  const stream = createFakeStream();
  const { FakeAudioContext } = createFakeAudioContextClass();
  const { FakeMediaRecorder } = createFakeMediaRecorderClass();
  let windowClosed = false;

  const { api, getMessageListener } = loadOffscreen({
    navigator: { mediaDevices: { getUserMedia: async () => stream } },
    AudioContext: FakeAudioContext,
    MediaRecorder: FakeMediaRecorder,
    window: { close() { windowClosed = true; } },
  });

  await api.startCapture({
    streamId: "stream-msg-stop",
    tabId: 21,
    sessionId: "550e8400-e29b-41d4-a716-446655440000",
    videoId: "vid_msg_stop",
    backendUrl: "https://example.invalid",
  });

  const listener = getMessageListener();
  const response = await new Promise((resolve) => {
    const keepAlive = listener(
      { type: "OFFSCREEN_STOP_CAPTURE" },
      { id: "childsafe-ext-id" },
      resolve
    );
    assert.equal(keepAlive, true);
  });

  assert.equal(response.ok, true);
  assert.equal(response.state.active, false);
  assert.equal(windowClosed, false);
});
