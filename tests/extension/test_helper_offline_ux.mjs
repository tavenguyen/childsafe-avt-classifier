import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const INSTALL_HELPER_PATH = path.join(REPO_ROOT, "scripts", "install_helper.ps1");
const POPUP_JS_PATH = path.join(REPO_ROOT, "extension", "popup.js");
const BACKGROUND_JS_PATH = path.join(REPO_ROOT, "extension", "background.js");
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

function loadBackgroundHarness({ storageData = {}, fetchImpl = null } = {}) {
  const code = fs.readFileSync(BACKGROUND_JS_PATH, "utf8");
  const localStore = {
    protectionEnabled: true,
    visualLayer4Enabled: true,
    forumTextGuardEnabled: true,
    backendUrl: "http://127.0.0.1:8000",
    demoAccessCode: "",
    ...storageData,
  };

  const tabUpdates = [];
  const fetchCalls = [];
  const defaultFetch = async (url, init) => {
    fetchCalls.push({ url, init });
    return {
      ok: true,
      status: 200,
      json: async () => ({ blocked: false }),
      text: async () => "",
    };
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
        set: async (patch) => {
          Object.assign(localStore, patch);
        },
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
      update: async (tabId, props) => {
        tabUpdates.push({ tabId, props });
      },
      sendMessage: async () => null,
      onRemoved: { addListener: () => {} },
      onUpdated: { addListener: () => {} },
      onActivated: { addListener: () => {} },
    },
    windows: {
      onFocusChanged: { addListener: () => {} },
    },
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
    URL,
    TextEncoder,
    AbortController,
    Set,
    Map,
    WeakSet,
    setTimeout,
    clearTimeout,
    fetch: fetchImpl || defaultFetch,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(code, context, { filename: BACKGROUND_JS_PATH });
  return {
    bg: context.__ChildSafeBackgroundTest,
    fetchCalls,
    tabUpdates,
  };
}

function createClassList() {
  const classes = new Set();
  return {
    add(...names) {
      for (const n of names) if (n) classes.add(n);
    },
    remove(...names) {
      for (const n of names) classes.delete(n);
    },
    toggle(name, force) {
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
    contains(name) {
      return classes.has(name);
    },
    toString() {
      return [...classes].join(" ");
    },
  };
}

function createMockNode(tagName, namespaceURI = null) {
  const attrs = new Map();
  const children = [];
  const listeners = new Map();
  const classList = createClassList();
  const styleMap = new Map();
  const style = {
    setProperty(k, v) {
      styleMap.set(k, String(v));
      style[k] = String(v);
    },
    getPropertyValue(k) {
      return styleMap.get(k) || "";
    },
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
      const s = String(val || "");
      attrs.set("class", s);
      for (const old of classList.toString().split(/\s+/)) {
        if (old) classList.remove(old);
      }
      for (const c of s.split(/\s+/)) {
        if (c) classList.add(c);
      }
    },
    get textContent() {
      return text;
    },
    set textContent(val) {
      text = String(val ?? "");
    },
    setAttribute(k, v) {
      const val = String(v);
      attrs.set(k, val);
      if (k === "class") {
        node.className = val;
      }
    },
    getAttribute(k) {
      return attrs.has(k) ? attrs.get(k) : null;
    },
    hasAttribute(k) {
      return attrs.has(k);
    },
    removeAttribute(k) {
      attrs.delete(k);
    },
    appendChild(child) {
      if (!child) return child;
      child.parentNode = node;
      child.parentElement = node;
      children.push(child);
      return child;
    },
    removeChild(child) {
      const idx = children.indexOf(child);
      if (idx >= 0) children.splice(idx, 1);
      if (child) {
        child.parentNode = null;
        child.parentElement = null;
      }
      return child;
    },
    attachShadow() {
      const sr = createMockNode("#shadow-root");
      node.shadowRoot = sr;
      return sr;
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    removeEventListener(type, fn) {
      const list = listeners.get(type);
      if (!list) return;
      const idx = list.indexOf(fn);
      if (idx >= 0) list.splice(idx, 1);
    },
    dispatchEvent(evt) {
      const list = listeners.get(evt.type) || [];
      for (const fn of [...list]) {
        fn({
          preventDefault() {},
          stopPropagation() {},
          stopImmediatePropagation() {},
          target: node,
          ...evt,
        });
      }
    },
    click() {
      node.dispatchEvent({ type: "click" });
    },
    getBoundingClientRect() {
      return { width: 640, height: 360, top: 0, left: 0, right: 640, bottom: 360 };
    },
    querySelector() {
      return null;
    },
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
    querySelector(sel) {
      if (sel === "#movie_player") return container;
      return null;
    },
    querySelectorAll() {
      return [];
    },
    addEventListener() {},
    removeEventListener() {},
  };

  class MockMutationObserver {
    observe() {}
    disconnect() {}
  }

  const sandbox = {
    Math,
    Number,
    String,
    Boolean,
    Object,
    Array,
    Set,
    Map,
    Date,
    console,
    setInterval,
    clearInterval,
    setTimeout,
    clearTimeout,
    location: { pathname: "/watch", href: "https://www.youtube.com/watch?v=dQw4w9WgXcQ" },
    history: { length: 1, back() {} },
    document,
    MutationObserver: MockMutationObserver,
    window: {
      history: { length: 1, back() {} },
      location: { assign() {} },
      getComputedStyle: () => ({
        position: "relative",
        display: "block",
        visibility: "visible",
        opacity: "1",
        zIndex: "2147483640",
      }),
      addEventListener() {},
      removeEventListener() {},
    },
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(source, sandbox);
  return { overlay: sandbox.ChildSafeShadowOverlay, container };
}

function createManualTimers() {
  let nextId = 1;
  /** @type {Map<number, { fn: () => void, ms: number }>} */
  const pending = new Map();
  const recordedDelays = [];
  const clearedIds = [];
  return {
    recordedDelays,
    clearedIds,
    pending,
    setTimeout(fn, ms) {
      const id = nextId++;
      recordedDelays.push(ms);
      pending.set(id, { fn, ms });
      return id;
    },
    clearTimeout(id) {
      clearedIds.push(id);
      pending.delete(id);
    },
    setInterval() {
      return nextId++;
    },
    clearInterval() {},
    flushNext() {
      const entry = pending.entries().next().value;
      if (!entry) return false;
      const [id, { fn }] = entry;
      pending.delete(id);
      fn();
      return true;
    },
  };
}

function loadYouTubeAdapter(fakeTimers) {
  const baseSrc = fs.readFileSync(BASE_ADAPTER_PATH, "utf8");
  const ytSrc = fs.readFileSync(YT_ADAPTER_PATH, "utf8");
  const sandbox = {
    URL,
    Date,
    Math,
    Set,
    Map,
    Promise,
    JSON,
    console,
    crypto: globalThis.crypto,
    setTimeout: fakeTimers ? fakeTimers.setTimeout : setTimeout,
    clearTimeout: fakeTimers ? fakeTimers.clearTimeout : clearTimeout,
    setInterval: fakeTimers ? fakeTimers.setInterval : setInterval,
    clearInterval: fakeTimers ? fakeTimers.clearInterval : clearInterval,
    location: {
      href: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
      pathname: "/watch",
    },
    document: {
      documentElement: { lang: "vi" },
      body: {},
      addEventListener() {},
      removeEventListener() {},
      getElementById() {
        return null;
      },
      querySelector() {
        return null;
      },
    },
    chrome: {
      runtime: { lastError: null, sendMessage() {} },
      storage: {
        local: {
          get(defaults, cb) {
            cb({ ...defaults });
          },
          set(_obj, cb) {
            if (cb) cb();
          },
        },
      },
    },
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(baseSrc, sandbox);
  vm.runInContext(ytSrc, sandbox);
  return sandbox.ChildSafeYouTubeAdapter;
}

test("install_helper.ps1 configures RestartCount 10, RestartInterval 1m, and StartWhenAvailable", () => {
  const content = fs.readFileSync(INSTALL_HELPER_PATH, "utf8");
  assert.match(content, /-RestartCount\s+10\b/, "Expected -RestartCount 10 in install_helper.ps1");
  assert.match(
    content,
    /-RestartInterval\s+\(New-TimeSpan\s+-Minutes\s+1\)/,
    "Expected -RestartInterval (New-TimeSpan -Minutes 1) in install_helper.ps1"
  );
  assert.match(content, /-StartWhenAvailable\b/, "Expected -StartWhenAvailable in install_helper.ps1");
});

test("background.js isLocalHelperUrl via __ChildSafeBackgroundTest handles valid and edge URLs", () => {
  const { bg } = loadBackgroundHarness();
  const { isLocalHelperUrl } = bg;
  assert.equal(isLocalHelperUrl("http://127.0.0.1:8000/readyz"), true);
  assert.equal(isLocalHelperUrl("http://localhost:8000/healthz"), true);
  assert.equal(isLocalHelperUrl("http://127.0.0.1:8765/api/v1/infer/av"), true);
  assert.equal(isLocalHelperUrl("http://localhost.:8000/readyz"), false);
  assert.equal(isLocalHelperUrl("http://[::1]:8000/readyz"), false);
  assert.equal(isLocalHelperUrl("https://127.0.0.1:8000/readyz"), false);
  assert.equal(isLocalHelperUrl("http://127.0.0.1:80/readyz"), false);
  assert.equal(isLocalHelperUrl("https://example.modal.run/readyz"), false);
  assert.equal(isLocalHelperUrl("https://abc.trycloudflare.com/readyz"), false);
  assert.equal(isLocalHelperUrl("http://127.0.0.1/readyz"), false);
  assert.equal(isLocalHelperUrl(""), false);
  assert.equal(isLocalHelperUrl(null), false);
  assert.equal(isLocalHelperUrl("not-a-url"), false);
});

test("checkHostnameAndRedirect falls back to tryOfflineLongtailBlock on HELPER_OFFLINE", async () => {
  const { bg, fetchCalls, tabUpdates } = loadBackgroundHarness({
    storageData: { backendUrl: "http://127.0.0.1:8000" },
    fetchImpl: async (url, init) => {
      fetchCalls.push({ url, init });
      if (String(url).includes("blocklist_longtail.txt")) {
        return {
          ok: true,
          status: 200,
          text: async () => "blocked-offline-example.com\n",
        };
      }
      throw new TypeError("Failed to fetch");
    },
  });

  await bg.checkHostnameAndRedirect("blocked-offline-example.com", 42);

  assert.ok(
    fetchCalls.some((c) => String(c.url).includes("/api/v1/url/check")),
    "Must attempt /api/v1/url/check on local helper"
  );
  assert.ok(
    fetchCalls.some((c) => String(c.url).includes("blocklist_longtail.txt")),
    "Must fall back to blocklist_longtail.txt when local helper returns HELPER_OFFLINE"
  );
  assert.equal(tabUpdates.length, 1, "Must redirect tab to blocked.html via offline longtail");
  assert.ok(
    String(tabUpdates[0].props.url).includes("blocked.html"),
    "Redirect target must be blocked.html"
  );
  assert.ok(
    String(tabUpdates[0].props.url).includes("blocked-offline-example.com"),
    "Redirect must include blocked hostname"
  );
});

test("popup.js formatReadyStatus maps HELPER_OFFLINE to Vietnamese error message", () => {
  const formatReadyStatus = loadPopupFormatReadyStatus();
  const res = formatReadyStatus({ ok: false, error_code: "HELPER_OFFLINE", error: "Failed to fetch" });
  assert.equal(res.dot, "error");
  assert.equal(res.text, "Không kết nối được dịch vụ nền tại cổng 8000.");
});

test("shadow_overlay.js showNotice manages retry button and cleans up on curtain/block/hide/destroy", () => {
  const { overlay, container } = loadShadowOverlay();
  let retryCalls = 0;

  overlay.showSafeCurtain({ key: "waking", estimatedWaitSec: 20 });
  assert.equal(overlay._countdownActive, true);

  overlay.showNotice({
    error_code: "HELPER_OFFLINE",
    title: "Không kết nối được dịch vụ nền",
    subtitle: "Không kết nối được dịch vụ nền tại cổng 8000.",
    allowBypass: false,
    retryLabel: "Thử lại",
    onRetry: () => {
      retryCalls += 1;
    },
  });

  assert.equal(overlay._countdownActive, false, "Countdown must stop when notice is shown");
  assert.equal(overlay._countdownTimer, null, "Countdown timer must be cleared");

  const { retryBtn, bypassBtn } = overlay._els;
  assert.ok(retryBtn, "retryBtn must exist");
  assert.equal(retryBtn.textContent, "Thử lại");
  assert.equal(retryBtn.classList.contains("cs-hidden"), false, "retryBtn must be visible");
  assert.equal(bypassBtn.classList.contains("cs-hidden"), true, "bypassBtn must stay hidden");

  retryBtn.click();
  assert.equal(retryCalls, 1, "Clicking retryBtn must invoke onRetry");
  assert.equal(overlay.getState().mode, "notice", "Clicking retryBtn must not bypass/hide overlay");

  // Transition to showSafeCurtain clears onRetry and hides retryBtn
  overlay.showSafeCurtain({ key: "waking" });
  assert.equal(overlay._noticePayload.onRetry, null);
  assert.equal(retryBtn.classList.contains("cs-hidden"), true);

  // Show notice again, then transition to showHardBlock
  overlay.showNotice({
    error_code: "HELPER_OFFLINE",
    onRetry: () => {
      retryCalls += 1;
    },
  });
  assert.equal(retryBtn.classList.contains("cs-hidden"), false);
  overlay.showHardBlock({ reason: "violence" });
  assert.equal(overlay._noticePayload.onRetry, null);
  assert.equal(retryBtn.classList.contains("cs-hidden"), true);

  // Show notice again, then hide()
  overlay.showNotice({
    error_code: "HELPER_OFFLINE",
    onRetry: () => {
      retryCalls += 1;
    },
  });
  overlay.hide();
  assert.equal(overlay._noticePayload.onRetry, null);
  assert.equal(retryBtn.classList.contains("cs-hidden"), true);
  assert.equal(container.children.length, 1);

  // Show notice again, then destroy()
  overlay.showNotice({
    error_code: "HELPER_OFFLINE",
    onRetry: () => {
      retryCalls += 1;
    },
  });
  overlay.destroy();
  assert.equal(overlay._noticePayload.onRetry, null);
  assert.equal(Object.keys(overlay._els).length, 0);
});

test("youtube_adapter.js retries HELPER_OFFLINE twice (1s, 2s) before showing notice", async () => {
  const timers = createManualTimers();
  const YouTubeAdapter = loadYouTubeAdapter(timers);
  const curtainEvents = [];
  let readyCalls = 0;

  const adapter = new YouTubeAdapter({
    onReset() {},
    onSafeCurtain(state) {
      curtainEvents.push(state);
    },
    onHudUpdate() {},
  });
  adapter.mounted = true;
  adapter.videoId = "dQw4w9WgXcQ";
  adapter.sessionId = "00000000-0000-4000-8000-000000000001";
  adapter.videoEl = { currentTime: 0, duration: 120, playbackRate: 1, removeEventListener() {} };
  adapter.playerEl = { classList: { contains: () => false } };
  adapter._tickScheduler = () => {};
  adapter._preloadVideoCaptions = () => {};

  adapter._sendMessage = async (msg) => {
    if (msg.type === "GET_READY") {
      readyCalls += 1;
      return {
        ok: false,
        status: 0,
        data: null,
        error_code: "HELPER_OFFLINE",
        detail: "Failed to fetch",
        aborted: false,
        timed_out: false,
      };
    }
    return { ok: false, status: 0, data: null, error_code: "HELPER_OFFLINE", aborted: false };
  };

  const runPromise = adapter._ensureBackendReadyAndStart(adapter.navigationGen);
  // Let attempt 1 resolve and schedule 1000ms timer
  await new Promise((r) => setImmediate(r));
  assert.equal(readyCalls, 1);
  assert.deepEqual(timers.recordedDelays, [1000]);
  assert.equal(timers.flushNext(), true);

  // Let attempt 2 resolve and schedule 2000ms timer
  await new Promise((r) => setImmediate(r));
  assert.equal(readyCalls, 2);
  assert.deepEqual(timers.recordedDelays, [1000, 2000]);
  assert.equal(timers.flushNext(), true);

  await runPromise;

  assert.equal(readyCalls, 3, "Must attempt 1 initial + 2 retries");
  assert.deepEqual(timers.recordedDelays, [1000, 2000], "Retry delays must be 1000 ms then 2000 ms");
  assert.equal(adapter.isSpecialNotice, true);
  assert.equal(
    curtainEvents.some((e) => typeof e.message === "string" && e.message.includes("GPU")),
    false,
    "Must not expose GPU jargon in HELPER_OFFLINE retry messages"
  );

  const lastCurtain = curtainEvents[curtainEvents.length - 1];
  assert.equal(lastCurtain.active, true);
  assert.equal(lastCurtain.phase, "notice");
  assert.equal(lastCurtain.error_code, "HELPER_OFFLINE");
  assert.equal(lastCurtain.message, "Không kết nối được dịch vụ nền tại cổng 8000.");
});

test("youtube_adapter.js recovers smoothly if HELPER_OFFLINE resolves on attempt 2", async () => {
  const timers = createManualTimers();
  const YouTubeAdapter = loadYouTubeAdapter(timers);
  const curtainEvents = [];
  let readyCalls = 0;
  let schedulerStarted = false;

  const adapter = new YouTubeAdapter({
    onReset() {},
    onSafeCurtain(state) {
      curtainEvents.push(state);
    },
    onHudUpdate() {},
  });
  adapter.mounted = true;
  adapter.videoId = "dQw4w9WgXcQ";
  adapter.sessionId = "00000000-0000-4000-8000-000000000001";
  adapter.videoEl = { currentTime: 0, duration: 120, playbackRate: 1, removeEventListener() {} };
  adapter.playerEl = { classList: { contains: () => false } };
  adapter._tickScheduler = () => {
    schedulerStarted = true;
  };
  adapter._preloadVideoCaptions = () => {};

  adapter._sendMessage = async (msg) => {
    if (msg.type === "GET_READY") {
      readyCalls += 1;
      if (readyCalls === 1) {
        return {
          ok: false,
          status: 0,
          data: null,
          error_code: "HELPER_OFFLINE",
          detail: "Failed to fetch",
          aborted: false,
          timed_out: false,
        };
      }
      return { ok: true, status: 200, data: { ready: true, av_ready: true } };
    }
    if (msg.type === "PREPARE_VIDEO") {
      return { ok: true, status: 200, data: { status: "warming", verdict: "UNKNOWN" } };
    }
    if (msg.type === "GET_VIDEO_STATUS") {
      return { ok: true, status: 200, data: { verdict: "UNKNOWN" } };
    }
    return { ok: true, status: 200, data: {} };
  };

  const runPromise = adapter._ensureBackendReadyAndStart(adapter.navigationGen);
  await new Promise((r) => setImmediate(r));
  assert.equal(readyCalls, 1);
  assert.equal(timers.flushNext(), true);
  await runPromise;

  assert.equal(readyCalls, 2);
  assert.deepEqual(timers.recordedDelays, [1000]);
  assert.equal(adapter.isSpecialNotice, false);
  assert.equal(schedulerStarted, true);
  assert.ok(
    !curtainEvents.some((e) => e.phase === "notice"),
    "Must not emit HELPER_OFFLINE notice when attempt 2 recovers"
  );
});

test("youtube_adapter.js cancels pending HELPER_OFFLINE retry timer on unmount()", async () => {
  const timers = createManualTimers();
  const YouTubeAdapter = loadYouTubeAdapter(timers);
  let readyCalls = 0;

  const adapter = new YouTubeAdapter({
    onReset() {},
    onSafeCurtain() {},
    onHudUpdate() {},
  });
  adapter.mounted = true;
  adapter.videoId = "dQw4w9WgXcQ";
  adapter.sessionId = "00000000-0000-4000-8000-000000000001";
  adapter.videoEl = { currentTime: 0, duration: 120, playbackRate: 1, removeEventListener() {} };
  adapter.playerEl = { classList: { contains: () => false } };
  adapter._tickScheduler = () => {};
  adapter._preloadVideoCaptions = () => {};

  adapter._sendMessage = async (msg) => {
    if (msg.type === "GET_READY") {
      readyCalls += 1;
      return { ok: false, status: 0, data: null, error_code: "HELPER_OFFLINE", aborted: false };
    }
    return { ok: false, status: 0, data: null, error_code: "HELPER_OFFLINE", aborted: false };
  };

  const runPromise = adapter._ensureBackendReadyAndStart(adapter.navigationGen);
  await new Promise((r) => setImmediate(r));

  assert.equal(readyCalls, 1);
  assert.equal(timers.pending.size, 1, "1s retry timer must be pending");
  assert.ok(adapter.helperOfflineRetryTimer !== null);

  adapter.unmount();
  await runPromise;

  assert.equal(timers.pending.size, 0, "Pending retry timer must be cleared on unmount()");
  assert.equal(adapter.helperOfflineRetryTimer, null);
  assert.equal(adapter.helperOfflineRetryCancel, null);
  assert.equal(readyCalls, 1, "Must not fire attempt 2 after unmount()");
});

test("youtube_adapter.js retryBootstrap aborts, resets state, guards blocked/unmounted, and recovers mid-playback", async () => {
  const timers = createManualTimers();
  const YouTubeAdapter = loadYouTubeAdapter(timers);
  const sentTypes = [];
  const curtainEvents = [];
  let schedulerForceSafeStart = null;

  const adapter = new YouTubeAdapter({
    onReset() {},
    onSafeCurtain(state) {
      curtainEvents.push(state);
    },
    onHudUpdate() {},
  });
  adapter.mounted = true;
  adapter.videoId = "dQw4w9WgXcQ";
  adapter.sessionId = "00000000-0000-4000-8000-000000000001";
  adapter.videoEl = { currentTime: 4.5, duration: 120, playbackRate: 1 };
  adapter.playerEl = { classList: { contains: () => false } };
  adapter.serverReady = true;
  adapter.lastReadyAt = Date.now();
  adapter.isSpecialNotice = true;
  adapter.completedWindows.add(2); // winIdx for 4.5s (not in verifiedSafeWindows)
  adapter.inFlightWindows.add(2);
  adapter.inFlightChunks.add(0);
  adapter._tickScheduler = (_gen, forceSafeStart) => {
    schedulerForceSafeStart = forceSafeStart;
  };
  adapter._preloadVideoCaptions = () => {};

  adapter._sendMessage = async (msg) => {
    sentTypes.push(msg.type);
    if (msg.type === "ABORT_TAB") return { ok: true, status: 200, data: {} };
    if (msg.type === "GET_READY") return { ok: true, status: 200, data: { ready: true } };
    if (msg.type === "PREPARE_VIDEO") return { ok: true, status: 200, data: { verdict: "UNKNOWN" } };
    if (msg.type === "GET_VIDEO_STATUS") return { ok: true, status: 200, data: { verdict: "UNKNOWN" } };
    return { ok: true, status: 200, data: {} };
  };

  // Guard: isHardBlocked
  adapter.isHardBlocked = true;
  await adapter.retryBootstrap();
  assert.equal(sentTypes.length, 0, "retryBootstrap must no-op when isHardBlocked");

  // Guard: !mounted
  adapter.isHardBlocked = false;
  adapter.mounted = false;
  await adapter.retryBootstrap();
  assert.equal(sentTypes.length, 0, "retryBootstrap must no-op when unmounted");

  // Normal mid-playback recovery
  adapter.mounted = true;
  await adapter.retryBootstrap();

  assert.equal(sentTypes[0], "ABORT_TAB", "retryBootstrap must send ABORT_TAB first");
  assert.ok(sentTypes.includes("GET_READY"), "retryBootstrap must re-check GET_READY after resetting serverReady");
  assert.equal(adapter.isSpecialNotice, false);
  assert.equal(adapter.completedWindows.has(2), false, "Unverified current window must be cleared to avoid deadlock");
  assert.equal(schedulerForceSafeStart, true, "Must force safe_start window after retryBootstrap");
  assert.equal(curtainEvents[0].phase, "waking_up");
  assert.equal(curtainEvents[0].message, "Đang kiểm tra an toàn...");
});
