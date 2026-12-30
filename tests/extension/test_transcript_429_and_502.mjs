import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const POPUP_JS_PATH = path.join(REPO_ROOT, "extension", "popup.js");
const BACKGROUND_JS_PATH = path.join(REPO_ROOT, "extension", "background.js");
const CONTENT_JS_PATH = path.join(REPO_ROOT, "extension", "content.js");
const SHADOW_OVERLAY_PATH = path.join(REPO_ROOT, "extension", "ui", "shadow_overlay.js");
const BASE_ADAPTER_PATH = path.join(REPO_ROOT, "extension", "adapters", "base_adapter.js");
const YT_ADAPTER_PATH = path.join(REPO_ROOT, "extension", "adapters", "youtube_adapter.js");
const SVG_NS = "http://www.w3.org/2000/svg";

function loadPopupFormatReadyStatus() {
  const source = fs.readFileSync(POPUP_JS_PATH, "utf8");
  const match = source.match(/function formatReadyStatus\(response\) \{[\s\S]*?\n  \}/);
  assert.ok(match, "formatReadyStatus must exist in extension/popup.js");
  const sandbox = {};
  vm.createContext(sandbox);
  vm.runInContext(`${match[0]}\nglobalThis.formatReadyStatus = formatReadyStatus;`, sandbox);
  return sandbox.formatReadyStatus;
}

function loadBackgroundHarness({ fetchImpl }) {
  const code = fs.readFileSync(BACKGROUND_JS_PATH, "utf8");
  const localStore = {
    protectionEnabled: true,
    visualLayer4Enabled: true,
    forumTextGuardEnabled: true,
    backendUrl: "http://127.0.0.1:8000",
    demoAccessCode: "",
  };
  const chrome = {
    runtime: {
      id: "ext-test-id",
      lastError: null,
      getURL: (p) => `chrome-extension://ext-test-id/${p}`,
      onMessage: { addListener: () => {} },
      onStartup: { addListener: () => {} },
      onInstalled: { addListener: () => {} },
    },
    storage: {
      local: {
        get: async (defaults) => ({ ...defaults, ...localStore }),
        set: async (patch) => Object.assign(localStore, patch),
      },
      session: {
        get: async (defaults) => ({ ...defaults }),
        set: async () => {},
      },
      onChanged: { addListener: () => {} },
    },
    tabs: {
      get: async () => null,
      query: async () => [],
      update: async () => {},
      sendMessage: async () => null,
      onRemoved: { addListener: () => {} },
      onUpdated: { addListener: () => {} },
      onActivated: { addListener: () => {} },
    },
    windows: { onFocusChanged: { addListener: () => {} } },
    webNavigation: {
      onCommitted: { addListener: () => {} },
      onCreatedNavigationTarget: { addListener: () => {} },
    },
    declarativeNetRequest: {
      getEnabledRulesets: async () => [],
      updateEnabledRulesets: async () => {},
    },
  };

  const context = {
    console,
    chrome,
    crypto: globalThis.crypto,
    URL,
    TextEncoder,
    AbortController,
    Set,
    Map,
    WeakSet,
    setTimeout,
    clearTimeout,
    fetch: fetchImpl,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(code, context, { filename: BACKGROUND_JS_PATH });
  return context.__ChildSafeBackgroundTest;
}

function createYouTubeAdapterHarness({ sendMessageImpl, initialTime = 0, duration = 120 }) {
  const baseCode = fs.readFileSync(BASE_ADAPTER_PATH, "utf8");
  const ytCode = fs.readFileSync(YT_ADAPTER_PATH, "utf8");
  const safeCurtainEvents = [];
  const hudEvents = [];
  const actionEvents = [];

  let fakeNow = 1_000_000;
  const FakeDate = class extends Date {
    static now() {
      return fakeNow;
    }
  };

  const fakeVideo = {
    currentTime: initialTime,
    duration,
    paused: false,
    ended: false,
    playbackRate: 1,
    isConnected: true,
    addEventListener() {},
    removeEventListener() {},
  };
  const fakePlayer = {
    classList: { contains: () => false },
    querySelector: (sel) => (sel === "video" ? fakeVideo : null),
  };

  const chrome = {
    runtime: {
      lastError: null,
      sendMessage: (msg, cb) => {
        Promise.resolve(sendMessageImpl(msg)).then((res) => cb(res));
      },
    },
    storage: {
      local: {
        get: (_defaults, cb) => cb({ protectionEnabled: true }),
        set: (_patch, cb) => cb && cb(),
      },
    },
  };

  const context = {
    console,
    chrome,
    crypto: globalThis.crypto,
    URL,
    Date: FakeDate,
    Set,
    Map,
    Math,
    Number,
    Array,
    Object,
    Boolean,
    String,
    RegExp,
    Promise,
    location: { href: "https://www.youtube.com/watch?v=dQw4w9WgXcQ" },
    document: {
      addEventListener() {},
      removeEventListener() {},
      querySelector: (sel) =>
        sel === "#movie_player" ? fakePlayer : sel === "video" ? fakeVideo : null,
      querySelectorAll: () => [],
    },
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(baseCode, context, { filename: BASE_ADAPTER_PATH });
  vm.runInContext(ytCode, context, { filename: YT_ADAPTER_PATH });

  const adapter = new context.ChildSafeYouTubeAdapter({
    onSafeCurtain: (s) => safeCurtainEvents.push(s),
    onHudUpdate: (h) => hudEvents.push(h),
    onAction: (a) => actionEvents.push(a),
    onBeepSpans: () => {},
  });
  adapter.mounted = true;
  adapter.videoId = "dQw4w9WgXcQ";
  adapter.sessionId = "test-session";
  adapter.playerEl = fakePlayer;
  adapter.videoEl = fakeVideo;
  adapter.isColdStart = false;

  return {
    adapter,
    safeCurtainEvents,
    hudEvents,
    actionEvents,
    getNow: () => fakeNow,
    advanceNow: (ms) => {
      fakeNow += ms;
    },
  };
}

function createMockNode(tagName, namespaceURI = null) {
  const attrs = new Map();
  const children = [];
  const listeners = new Map();
  const classes = new Set();
  const classList = {
    add: (...names) => names.forEach((n) => n && classes.add(n)),
    remove: (...names) => names.forEach((n) => classes.delete(n)),
    toggle: (name, force) => {
      if (force === undefined) {
        if (classes.has(name)) {
          classes.delete(name);
          return false;
        }
        classes.add(name);
        return true;
      }
      if (force) classes.add(name);
      else classes.delete(name);
      return Boolean(force);
    },
    contains: (name) => classes.has(name),
    toString: () => [...classes].join(" "),
  };
  const styleMap = new Map();
  const style = {
    setProperty: (k, v) => {
      styleMap.set(k, String(v));
      style[k] = String(v);
    },
    getPropertyValue: (k) => styleMap.get(k) || "",
  };
  let text = "";
  const node = {
    tagName: namespaceURI === SVG_NS ? tagName : String(tagName).toUpperCase(),
    namespaceURI,
    children,
    classList,
    style,
    parentNode: null,
    parentElement: null,
    shadowRoot: null,
    isConnected: true,
    offsetWidth: 640,
    offsetHeight: 360,
    type: "",
    get firstChild() {
      return children[0] || null;
    },
    get className() {
      return attrs.get("class") ?? classList.toString();
    },
    set className(val) {
      attrs.set("class", String(val || ""));
      classes.clear();
      for (const c of String(val || "").split(/\s+/)) if (c) classes.add(c);
    },
    get textContent() {
      return text;
    },
    set textContent(val) {
      text = String(val ?? "");
    },
    setAttribute: (k, v) => {
      attrs.set(k, String(v));
      if (k === "class") node.className = v;
    },
    getAttribute: (k) => (attrs.has(k) ? attrs.get(k) : null),
    hasAttribute: (k) => attrs.has(k),
    removeAttribute: (k) => attrs.delete(k),
    appendChild: (child) => {
      if (!child) return child;
      child.parentNode = node;
      child.parentElement = node;
      children.push(child);
      return child;
    },
    removeChild: (child) => {
      const idx = children.indexOf(child);
      if (idx >= 0) children.splice(idx, 1);
      if (child) {
        child.parentNode = null;
        child.parentElement = null;
      }
      return child;
    },
    attachShadow: () => {
      const sr = createMockNode("#shadow-root");
      node.shadowRoot = sr;
      return sr;
    },
    addEventListener: (type, fn) => {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    removeEventListener: (type, fn) => {
      const list = listeners.get(type);
      if (!list) return;
      const idx = list.indexOf(fn);
      if (idx >= 0) list.splice(idx, 1);
    },
    dispatchEvent: (evt) => {
      for (const fn of [...(listeners.get(evt.type) || [])]) {
        fn({
          preventDefault() {},
          stopPropagation() {},
          stopImmediatePropagation() {},
          target: node,
          ...evt,
        });
      }
    },
    click: () => node.dispatchEvent({ type: "click" }),
    getBoundingClientRect: () => ({ width: 640, height: 360, top: 0, left: 0, right: 640, bottom: 360 }),
    querySelector: () => null,
  };
  return node;
}

function loadShadowOverlay() {
  const source = fs.readFileSync(SHADOW_OVERLAY_PATH, "utf8");
  const container = createMockNode("div");
  container.id = "movie_player";
  const body = createMockNode("body");
  const document = {
    body,
    pictureInPictureElement: null,
    createElement: (tag) => createMockNode(tag, null),
    createElementNS: (ns, tag) => createMockNode(tag, ns),
    querySelector: (sel) => (sel === "#movie_player" ? container : null),
    querySelectorAll: () => [],
    addEventListener() {},
    removeEventListener() {},
  };
  class MockMutationObserver {
    observe() {}
    disconnect() {}
  }
  const sandbox = {
    document,
    window: {
      getComputedStyle: () => ({ position: "relative" }),
      addEventListener() {},
      removeEventListener() {},
    },
    location: { pathname: "/watch", href: "https://www.youtube.com/watch?v=dQw4w9WgXcQ" },
    MutationObserver: MockMutationObserver,
    chrome: { runtime: { getURL: (p) => `chrome-extension://test/${p}` } },
    setInterval,
    clearInterval,
    setTimeout,
    clearTimeout,
    console,
    globalThis: null,
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(source, sandbox, { filename: SHADOW_OVERLAY_PATH });
  return { overlay: sandbox.ChildSafeShadowOverlay, container };
}

test("background backendFetch parses Retry-After edge cases on 429 and does not retry", async () => {
  let calls = 0;
  let retryAfterHeader = "7";
  const bg = loadBackgroundHarness({
    fetchImpl: async () => {
      calls += 1;
      return {
        ok: false,
        status: 429,
        headers: {
          get: (name) => (name.toLowerCase() === "retry-after" ? retryAfterHeader : null),
        },
        json: async () => ({ error_code: "RATE_LIMITED", detail: "Too many requests" }),
      };
    },
  });

  // Numeric & clamping edge cases (including negative numbers that V8 Date.parse could misparse)
  assert.equal(bg.parseRetryAfterMs("-5"), null);
  assert.equal(bg.parseRetryAfterMs("-1"), null);
  assert.equal(bg.parseRetryAfterMs(null), null);
  assert.equal(bg.parseRetryAfterMs(undefined), null);
  assert.equal(bg.parseRetryAfterMs(""), null);
  assert.equal(bg.parseRetryAfterMs("NaN"), null);
  assert.equal(bg.parseRetryAfterMs("invalid"), null);
  assert.equal(bg.parseRetryAfterMs("0"), 1000);
  assert.equal(bg.parseRetryAfterMs("5"), 5000);
  assert.equal(bg.parseRetryAfterMs("120"), 60000);

  // HTTP-date past and future
  const pastDate = new Date(Date.now() - 30_000).toUTCString();
  const futureDate = new Date(Date.now() + 12_000).toUTCString();
  assert.equal(bg.parseRetryAfterMs(pastDate), 1000);
  const futureMs = bg.parseRetryAfterMs(futureDate);
  assert.ok(futureMs >= 10_000 && futureMs <= 14_000, `Expected ~12s, got ${futureMs}`);

  // 429 with valid Retry-After
  const resWithHeader = await bg.backendFetch({
    path: "/api/v1/infer/transcript",
    method: "POST",
    body: { video_id: "dQw4w9WgXcQ" },
    maxRetries: 2,
  });
  assert.equal(calls, 1, "429 must not retry inside backendFetch");
  assert.equal(resWithHeader.status, 429);
  assert.equal(resWithHeader.error_code, "RATE_LIMITED");
  assert.equal(resWithHeader.retry_after_ms, 7000);

  // 429 with missing Retry-After
  retryAfterHeader = null;
  const resMissingHeader = await bg.backendFetch({
    path: "/api/v1/infer/transcript",
    method: "POST",
    body: { video_id: "dQw4w9WgXcQ" },
    maxRetries: 2,
  });
  assert.equal(calls, 2, "429 without Retry-After must still not retry inside backendFetch");
  assert.equal(resMissingHeader.status, 429);
  assert.equal(resMissingHeader.retry_after_ms, null);
});

test("youtube_adapter escalates 429 backoff (capped 15s), probes 1 chunk post-cooldown, keeps AV alive, and resets cleanly", async () => {
  const sent = [];
  let trAttempts = 0;
  let should429 = true;
  let retryAfterMs = 3000;

  const h = createYouTubeAdapterHarness({
    sendMessageImpl: async (msg) => {
      sent.push({ type: msg.type, chunkStart: msg.payload?.chunk_start_sec });
      if (msg.type === "INFER_AV") {
        return { ok: true, status: 200, data: { action: "ALLOW", probs: {} } };
      }
      if (msg.type === "INFER_TRANSCRIPT") {
        trAttempts += 1;
        if (should429) {
          return {
            ok: false,
            status: 429,
            error_code: "RATE_LIMITED",
            retry_after_ms: retryAfterMs,
          };
        }
        return { ok: true, status: 200, data: { action: "ALLOW", beep_spans: [] } };
      }
      return { ok: true, status: 200, data: {} };
    },
  });

  const gen = h.adapter.navigationGen;

  // Strike 1: 3000ms
  await h.adapter._dispatchTranscriptChunk(gen, 0, 0, 8, "vi");
  assert.equal(h.adapter.transcriptRateLimitStrikes, 1);
  assert.equal(h.adapter.transcriptBackoffUntil - h.getNow(), 3000);
  assert.equal(h.adapter.completedChunks.has(0), false, "429 chunk must remain retryable");

  // During cooldown, _tickScheduler skips transcript calls but still dispatches AV windows.
  const avBefore = sent.filter((s) => s.type === "INFER_AV").length;
  h.adapter._tickScheduler(gen, false);
  await new Promise((r) => setTimeout(r, 20));
  assert.ok(sent.filter((s) => s.type === "INFER_AV").length > avBefore);
  assert.equal(trAttempts, 1, "Transcript burst must be suppressed during cooldown");

  // Post-cooldown with strikes > 0: _tickScheduler dispatches AT MOST 1 probe transcript chunk.
  h.advanceNow(3_500);
  const trBeforeProbe = trAttempts;
  h.adapter._tickScheduler(gen, false);
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(trAttempts - trBeforeProbe, 1, "Post-cooldown must send only 1 probe chunk");
  assert.equal(h.adapter.transcriptRateLimitStrikes, 2);
  assert.equal(h.adapter.transcriptBackoffUntil - h.getNow(), 6000);

  // Strike 3 & 4 verify cap at 15_000 ms
  h.advanceNow(6_500);
  await h.adapter._dispatchTranscriptChunk(gen, 0, 0, 8, "vi");
  assert.equal(h.adapter.transcriptBackoffUntil - h.getNow(), 12000);
  h.advanceNow(12_500);
  retryAfterMs = 60_000;
  await h.adapter._dispatchTranscriptChunk(gen, 0, 0, 8, "vi");
  assert.equal(h.adapter.transcriptBackoffUntil - h.getNow(), 15000);

  // Successful 200 resets backoff & strikes
  should429 = false;
  h.advanceNow(15_500);
  await h.adapter._dispatchTranscriptChunk(gen, 0, 0, 8, "vi");
  assert.equal(h.adapter.transcriptBackoffUntil, 0);
  assert.equal(h.adapter.transcriptRateLimitStrikes, 0);
  assert.equal(h.adapter.completedChunks.has(0), true);

  // Verify _resetTrackingState (navigation), retryBootstrap, and unmount reset backoff
  h.adapter.transcriptBackoffUntil = h.getNow() + 9000;
  h.adapter.transcriptRateLimitStrikes = 3;
  h.adapter._resetTrackingState();
  assert.equal(h.adapter.transcriptBackoffUntil, 0);
  assert.equal(h.adapter.transcriptRateLimitStrikes, 0);

  h.adapter.transcriptBackoffUntil = h.getNow() + 9000;
  h.adapter.transcriptRateLimitStrikes = 2;
  await h.adapter.retryBootstrap();
  assert.equal(h.adapter.transcriptBackoffUntil, 0);
  assert.equal(h.adapter.transcriptRateLimitStrikes, 0);

  h.adapter.transcriptBackoffUntil = h.getNow() + 9000;
  h.adapter.transcriptRateLimitStrikes = 2;
  h.adapter.unmount();
  assert.equal(h.adapter.transcriptBackoffUntil, 0);
  assert.equal(h.adapter.transcriptRateLimitStrikes, 0);
});

test("UPSTREAM_UNREACHABLE (502) stops waking countdown, wires non-bypassable retry notice, and formats popup", () => {
  const { overlay, container } = loadShadowOverlay();
  overlay.attach(container);
  overlay.showSafeCurtain({ key: "waking", estimatedWaitSec: 20 });
  assert.equal(overlay._countdownActive, true, "Waking countdown should start active");

  const h = createYouTubeAdapterHarness({ sendMessageImpl: async () => ({ ok: true, data: {} }) });
  h.adapter.schedulerTimer = setInterval(() => {}, 10000);
  let retryCalls = 0;
  h.adapter.retryBootstrap = () => {
    retryCalls += 1;
  };

  h.adapter._handleBackendError(
    { ok: false, status: 502, error_code: "UPSTREAM_UNREACHABLE", detail: "Backend is unreachable" },
    "waking_up"
  );

  assert.equal(h.adapter.isSpecialNotice, true);
  assert.equal(h.adapter.schedulerTimer, null, "Timers must be cleared on UPSTREAM_UNREACHABLE");
  const noticeEvt = { ...h.safeCurtainEvents[0] };
  assert.deepEqual(noticeEvt, {
    active: true,
    phase: "notice",
    error_code: "UPSTREAM_UNREACHABLE",
    message: "Không kết nối được máy chủ kiểm tra (502).",
  });

  // Exercise real ShadowOverlay transition from waking countdown -> UPSTREAM_UNREACHABLE notice
  overlay.showNotice({
    key: "upstream_unreachable",
    title: "Không kết nối được máy chủ kiểm tra",
    subtitle: noticeEvt.message,
    code: noticeEvt.error_code,
    allowBypass: false,
    retryLabel: "Thử lại",
    onRetry: () => h.adapter.retryBootstrap(),
  });
  assert.equal(overlay._countdownActive, false, "Notice must stop waking-up countdown");
  assert.equal(
    overlay._els.bypassBtn.classList.contains("cs-hidden"),
    true,
    "Bypass must stay disabled on 502"
  );
  assert.equal(overlay._els.retryBtn.textContent, "Thử lại");
  overlay._els.retryBtn.click();
  assert.equal(retryCalls, 1, "Retry click must invoke retryBootstrap()");
  overlay.destroy();

  const contentSrc = fs.readFileSync(CONTENT_JS_PATH, "utf8");
  assert.match(contentSrc, /UPSTREAM_UNREACHABLE:/);
  assert.match(contentSrc, /code === "HELPER_OFFLINE" \|\| code === "UPSTREAM_UNREACHABLE"/);

  const formatReadyStatus = loadPopupFormatReadyStatus();
  assert.deepEqual(
    { ...formatReadyStatus({ ok: false, status: 502, error_code: "UPSTREAM_UNREACHABLE" }) },
    { dot: "error", text: "Không kết nối được máy chủ kiểm tra (502)." }
  );
  assert.deepEqual(
    { ...formatReadyStatus({ ok: false, status: 502 }) },
    { dot: "error", text: "Không kết nối được máy chủ kiểm tra (502)." }
  );
});
