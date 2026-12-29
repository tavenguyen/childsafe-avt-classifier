import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const GUARD_CORE_PATH = path.join(REPO_ROOT, "extension", "shared", "guard_core.js");
const PLAYER_CURTAIN_PATH = path.join(REPO_ROOT, "extension", "ui", "player_curtain.js");
const ADULT_GUARD_PATH = path.join(REPO_ROOT, "extension", "adult_dom_guard.js");
const BACKGROUND_PATH = path.join(REPO_ROOT, "extension", "background.js");

function loadContentBundle(options = {}) {
  const coreCode = fs.readFileSync(GUARD_CORE_PATH, "utf8");
  const curtainCode = fs.readFileSync(PLAYER_CURTAIN_PATH, "utf8");
  const guardCode = fs.readFileSync(ADULT_GUARD_PATH, "utf8");

  const context = {
    console,
    setTimeout,
    clearTimeout,
    URL,
    TextEncoder,
    Uint8Array,
    DataView,
    MutationObserver: undefined,
    ResizeObserver: undefined,
    globalThis: null,
    ...options.globals,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(coreCode, context, { filename: GUARD_CORE_PATH });
  vm.runInContext(curtainCode, context, { filename: PLAYER_CURTAIN_PATH });
  vm.runInContext(guardCode, context, { filename: ADULT_GUARD_PATH });
  return {
    core: context.ChildSafeGuardCore,
    curtain: context.ChildSafePlayerCurtain,
    guard: context.__ChildSafeAdultGuardTest,
  };
}

function makeMockEl(tagName, { textContent = "", attrs = {}, parent = null, children = [] } = {}) {
  const el = {
    tagName: tagName.toUpperCase(),
    textContent,
    parentElement: parent,
    parentNode: parent,
    children,
    style: {},
    listeners: new Map(),
    getAttribute(name) {
      return Object.prototype.hasOwnProperty.call(attrs, name) ? attrs[name] : null;
    },
    setAttribute(name, val) {
      attrs[name] = String(val);
    },
    appendChild(child) {
      child.parentElement = el;
      child.parentNode = el;
      el.children.push(child);
      return child;
    },
    remove() {
      if (el.parentNode && Array.isArray(el.parentNode.children)) {
        el.parentNode.children = el.parentNode.children.filter((c) => c !== el);
      }
      el.parentNode = null;
      el.parentElement = null;
    },
    addEventListener(type, fn) {
      const list = el.listeners.get(type) || [];
      list.push(fn);
      el.listeners.set(type, list);
    },
    removeEventListener(type, fn) {
      const list = el.listeners.get(type) || [];
      el.listeners.set(
        type,
        list.filter((f) => f !== fn)
      );
    },
    querySelectorAll() {
      return [];
    },
    closest(selector) {
      const tags = selector
        .split(",")
        .map((s) => s.trim().toLowerCase())
        .filter((s) => !s.startsWith("["));
      let cur = el;
      while (cur) {
        if (tags.includes(String(cur.tagName || "").toLowerCase())) {
          return cur;
        }
        cur = cur.parentElement;
      }
      return null;
    },
  };
  return el;
}

function createEpisodeDocMock({
  ldJsonScripts = [],
  metas = [],
  h1 = null,
  mainLinks = [],
  navLinks = [],
} = {}) {
  const navEl = makeMockEl("nav");
  navLinks.forEach((link) => {
    link.parentElement = navEl;
    link.parentNode = navEl;
    navEl.children.push(link);
  });

  const mainEl = makeMockEl("main");
  mainLinks.forEach((link) => {
    link.parentElement = mainEl;
    link.parentNode = mainEl;
    mainEl.children.push(link);
  });
  mainEl.querySelectorAll = (sel) => (sel === "a" ? mainLinks : []);

  return {
    getElementsByTagName(tag) {
      if (tag === "meta") return metas;
      return [];
    },
    querySelector(sel) {
      if (sel === "h1") return h1;
      return null;
    },
    querySelectorAll(sel) {
      if (sel === 'script[type="application/ld+json"]') return ldJsonScripts;
      if (sel === 'main, article, [role="main"]') return [mainEl];
      return [];
    },
  };
}

test("classifyEpisodeMetadata classifies JSON-LD explicit/borderline and ignores nav links (PB-W7, RB-1)", () => {
  const { guard } = loadContentBundle();

  // 1. JSON-LD genre: ["Hentai"] -> episode_explicit
  const explicitDoc = createEpisodeDocMock({
    ldJsonScripts: [
      makeMockEl("script", {
        textContent: JSON.stringify({
          "@context": "https://schema.org",
          "@type": "TVEpisode",
          name: "Ep 2",
          genre: ["Hentai", "Fantasy"],
        }),
      }),
    ],
  });
  assert.equal(
    guard.classifyEpisodeMetadata({ doc: explicitDoc }).tier,
    "episode_explicit"
  );

  // 2. JSON-LD genre: ["Ecchi", "Comedy"] -> episode_borderline
  const borderlineDoc = createEpisodeDocMock({
    ldJsonScripts: [
      makeMockEl("script", {
        textContent: JSON.stringify({
          "@context": "https://schema.org",
          "@type": "Movie",
          name: "Some Show",
          genre: ["Ecchi", "Comedy"],
        }),
      }),
    ],
  });
  assert.equal(
    guard.classifyEpisodeMetadata({ doc: borderlineDoc }).tier,
    "episode_borderline"
  );

  // 3. Clean anime with "Ecchi" ONLY in <nav> -> clean (no false trigger!)
  const cleanDoc = createEpisodeDocMock({
    ldJsonScripts: [
      makeMockEl("script", {
        textContent: JSON.stringify({
          "@context": "https://schema.org",
          "@type": "TVEpisode",
          name: "Doraemon",
          genre: ["Action", "Adventure", "Kids"],
        }),
      }),
    ],
    metas: [
      makeMockEl("meta", {
        attrs: { property: "og:title", content: "One Piece Tập 1000" },
      }),
    ],
    h1: makeMockEl("h1", { textContent: "One Piece" }),
    mainLinks: [
      makeMockEl("a", { textContent: "Action" }),
      makeMockEl("a", { textContent: "Adventure" }),
    ],
    navLinks: [makeMockEl("a", { textContent: "Ecchi" })],
  });
  assert.equal(guard.classifyEpisodeMetadata({ doc: cleanDoc }).tier, "clean");
});

test("computeAdaptivePollInterval follows default, suspicion, boost, and clean backoff rules", () => {
  const { guard } = loadContentBundle();

  assert.equal(guard.PLAYER_WATCH_INTERVAL_MS, 8000);
  assert.equal(guard.computeAdaptivePollInterval({}), 8000);
  assert.equal(
    guard.computeAdaptivePollInterval({ episodeSuspicion: true }),
    4000
  );
  assert.equal(
    guard.computeAdaptivePollInterval({ maxTileNsfw: 0.45 }),
    2500
  );
  assert.equal(
    guard.computeAdaptivePollInterval({ boostTicksRemaining: 2 }),
    2500
  );
  assert.equal(
    guard.computeAdaptivePollInterval({ cleanConsecutiveTicks: 5 }),
    15000
  );
});

test("player_curtain.js exits fullscreen, pauses/mutes video, uses closed shadow DOM, and hides cleanly (PB-W5, SEC-5)", () => {
  let exitFullscreenCalls = 0;
  let shadowMode = null;
  let resizeObserved = null;
  let resizeDisconnected = false;
  let pauseCalls = 0;

  const videoEl = {
    tagName: "VIDEO",
    muted: false,
    pause() {
      pauseCalls += 1;
    },
    getBoundingClientRect() {
      return { top: 40, left: 60, width: 640, height: 360 };
    },
  };

  const docRoot = makeMockEl("html");
  const mockDoc = {
    documentElement: docRoot,
    fullscreenElement: videoEl,
    exitFullscreen() {
      exitFullscreenCalls += 1;
      mockDoc.fullscreenElement = null;
      return Promise.resolve();
    },
    querySelectorAll(sel) {
      return sel === "video" ? [videoEl] : [];
    },
    createElement(tag) {
      const el = makeMockEl(tag);
      el.attachShadow = ({ mode }) => {
        shadowMode = mode;
        const sr = makeMockEl("shadow-root");
        return sr;
      };
      return el;
    },
    addEventListener() {},
    removeEventListener() {},
  };

  const mockWin = {
    location: { origin: "https://anime-clean.example", href: "https://anime-clean.example/ep-2" },
    addEventListener() {},
    removeEventListener() {},
  };

  class MockResizeObserver {
    constructor(cb) {
      this.cb = cb;
    }
    observe(target) {
      resizeObserved = target;
    }
    disconnect() {
      resizeDisconnected = true;
    }
  }

  const { curtain } = loadContentBundle({
    globals: {
      document: mockDoc,
      window: mockWin,
      ResizeObserver: MockResizeObserver,
    },
  });

  const shown = curtain.showPlayerCurtain(videoEl, {
    reason: "adult_visual",
    hostname: "anime-clean.example",
  });
  assert.equal(shown, true);
  assert.equal(curtain.isCurtainActive(), true);
  assert.equal(exitFullscreenCalls, 1);
  assert.equal(pauseCalls >= 1, true);
  assert.equal(videoEl.muted, true);
  assert.equal(shadowMode, "closed");
  assert.equal(resizeObserved, videoEl);
  assert.equal(docRoot.children.length, 1);

  curtain.hidePlayerCurtain();
  assert.equal(curtain.isCurtainActive(), false);
  assert.equal(resizeDisconnected, true);
  assert.equal(docRoot.children.length, 0);
});

function createBackgroundHarness(initialStorage = {}) {
  const storageData = {
    backendUrl: "http://127.0.0.1:8000",
    protectionEnabled: true,
    visualLayer4Enabled: true,
    visualHostCache: {},
    visualSafeHostCache: {},
    ...initialStorage,
  };

  const listeners = {
    onUpdated: [],
    onRemoved: [],
    onActivated: [],
    onFocusChanged: [],
    onCommitted: [],
    onCreatedNavigationTarget: [],
    onMessage: [],
    onStorageChanged: [],
  };

  const state = {
    tabs: new Map(),
    fetchCalls: [],
    redirects: [],
    tabUpdates: [],
    tabMessages: [],
    storageData,
    listeners,
    fetchResponseImpl: async () => ({
      ok: true,
      status: 200,
      json: async () => ({ action: "ALLOW", max_tile_nsfw: 0.1 }),
    }),
  };

  const makeEvent = (list) => ({
    addListener(fn) {
      list.push(fn);
    },
    removeListener(fn) {
      const idx = list.indexOf(fn);
      if (idx !== -1) list.splice(idx, 1);
    },
    emit(...args) {
      for (const fn of list) fn(...args);
    },
  });

  const chrome = {
    runtime: {
      id: "childsafe-test-ext",
      lastError: null,
      getURL: (p) => `chrome-extension://childsafe-test-ext/${p}`,
      onMessage: makeEvent(listeners.onMessage),
      onStartup: makeEvent([]),
      onInstalled: makeEvent([]),
    },
    storage: {
      local: {
        async get(defaults) {
          if (typeof defaults === "string") {
            return { [defaults]: storageData[defaults] };
          }
          if (defaults && typeof defaults === "object") {
            const out = {};
            for (const [k, v] of Object.entries(defaults)) {
              out[k] = Object.prototype.hasOwnProperty.call(storageData, k)
                ? storageData[k]
                : v;
            }
            return out;
          }
          return { ...storageData };
        },
        async set(obj) {
          Object.assign(storageData, obj);
        },
      },
      session: {
        async get() {
          return {};
        },
        async set() {},
      },
      onChanged: makeEvent(listeners.onStorageChanged),
    },
    declarativeNetRequest: {
      async getEnabledRulesets() {
        return ["childsafe_static_blocklist", "childsafe_safesearch"];
      },
      async updateEnabledRulesets() {},
    },
    webNavigation: {
      onCommitted: makeEvent(listeners.onCommitted),
      onCreatedNavigationTarget: makeEvent(listeners.onCreatedNavigationTarget),
    },
    windows: {
      WINDOW_ID_NONE: -1,
      onFocusChanged: makeEvent(listeners.onFocusChanged),
    },
    tabs: {
      onActivated: makeEvent(listeners.onActivated),
      onUpdated: makeEvent(listeners.onUpdated),
      onRemoved: makeEvent(listeners.onRemoved),
      async get(tabId) {
        return state.tabs.get(tabId) || null;
      },
      async update(tabId, patch) {
        state.tabUpdates.push({ tabId, patch });
        if (patch && typeof patch.url === "string" && patch.url.includes("blocked.html")) {
          state.redirects.push({ tabId, url: patch.url });
        }
        const t = state.tabs.get(tabId);
        if (t && patch) Object.assign(t, patch);
      },
      async sendMessage(tabId, msg) {
        state.tabMessages.push({ tabId, msg });
        return { ok: true };
      },
      async captureVisibleTab() {
        return "data:image/jpeg;base64,/9j/4AAQ";
      },
    },
  };

  class MockOffscreenCanvas {
    constructor(w, h) {
      this.width = w;
      this.height = h;
    }
    getContext() {
      return { drawImage() {} };
    }
    async convertToBlob() {
      const bytes = new Uint8Array([0xff, 0xd8, 0xff, 0xd9]);
      return { async arrayBuffer() { return bytes.buffer; } };
    }
  }

  const context = {
    console,
    chrome,
    URL,
    TextEncoder,
    TextDecoder,
    Uint8Array,
    DataView,
    Blob,
    AbortController,
    DOMException,
    OffscreenCanvas: MockOffscreenCanvas,
    btoa: (str) => Buffer.from(str, "binary").toString("base64"),
    setTimeout: (fn) => {
      const id = setTimeout(fn, 0);
      return id;
    },
    clearTimeout,
    createImageBitmap: async () => ({ width: 1280, height: 720, close() {} }),
    fetch: async (url, init) => {
      if (typeof url === "string" && url.startsWith("data:")) {
        return { ok: true, status: 200, async blob() { return new Blob([new Uint8Array([1])]); } };
      }
      state.fetchCalls.push({ url, init });
      return state.fetchResponseImpl(url, init);
    },
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(BACKGROUND_PATH, "utf8"), context, {
    filename: BACKGROUND_PATH,
  });

  return { bg: context.__ChildSafeBackgroundTest, state, chrome };
}

test("background player_watch skips idle iframe (PB-W1, RB-2)", async () => {
  const { bg, state } = createBackgroundHarness();
  const url = "https://anime-site.example/watch/ep-1";
  state.tabs.set(7, { id: 7, active: true, windowId: 1, url, audible: false });

  const res = await bg.handleEscalateVisualScan(
    {
      mode: "player_watch",
      score: 0,
      hasPlayingVideo: false,
      iframeInteracted: false,
      episodeSuspicion: false,
      playerRect: { x: 100, y: 100, width: 640, height: 360 },
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: 7, url }, frameId: 0 },
    7
  );

  assert.equal(res.data.action, "SKIPPED");
  assert.equal(res.data.reason, "idle_iframe");
  assert.equal(state.fetchCalls.length, 0);
});

test("background player_watch sends wake_if_audible=true when audible >= 5s (PB-W4)", async () => {
  const { bg, state } = createBackgroundHarness();
  const url = "https://unknown-movie.example/v/1234";
  state.tabs.set(8, { id: 8, active: true, windowId: 1, url, audible: true });
  bg.tabAudibleSince.set(8, Date.now() - 6000);

  await bg.handleEscalateVisualScan(
    {
      mode: "player_watch",
      score: 0,
      hasPlayingVideo: false,
      iframeInteracted: false,
      episodeSuspicion: false,
      playerRect: { x: 100, y: 100, width: 640, height: 360 },
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: 8, url }, frameId: 0 },
    8
  );

  assert.equal(state.fetchCalls.length, 1);
  const metaHeader = state.fetchCalls[0].init.headers["X-ChildSafe-Meta"];
  const decoded = JSON.parse(Buffer.from(metaHeader, "base64url").toString("utf8"));
  assert.equal(decoded.mode, "video_burst");
  assert.equal(decoded.wake_if_audible, true);
});

test("background player_watch HARD_BLOCK score===0 applies curtain + mutes without poisoning host cache, auto-unmutes on nav, and escalates on 2nd URL (PB-W2, RB-3)", async () => {
  const { bg, state } = createBackgroundHarness();
  const host = "clean-anime.example";
  const url1 = `https://${host}/watch/episode-1`;
  const url2 = `https://${host}/watch/episode-2`;

  state.fetchResponseImpl = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ action: "HARD_BLOCK", max_tile_nsfw: 0.94, tile_nsfw_probs: [0.94] }),
  });

  // 1st distinct URL: score===0 -> curtain + mute, NO visualHostCache write, NO redirect
  state.tabs.set(9, { id: 9, active: true, windowId: 1, url: url1, audible: true });
  const res1 = await bg.handleEscalateVisualScan(
    {
      mode: "player_watch",
      score: 0,
      hasPlayingVideo: true,
      iframeInteracted: false,
      episodeSuspicion: false,
      playerRect: { x: 50, y: 50, width: 640, height: 360 },
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: 9, url: url1 }, frameId: 0 },
    9
  );

  assert.equal(res1.data.action, "HARD_BLOCK");
  assert.equal(res1.data.redirected, false);
  assert.equal(res1.data.curtain_applied, true);
  assert.equal(bg.isHostInVisualCache(host), false);
  assert.equal(state.redirects.length, 0);
  assert.ok(state.tabUpdates.some((u) => u.tabId === 9 && u.patch.muted === true));
  assert.ok(
    state.tabMessages.some((m) => m.tabId === 9 && m.msg.type === "APPLY_PLAYER_CURTAIN")
  );

  // RB-3: Navigating away to a different URL auto-unmutes the tab
  state.listeners.onUpdated.forEach((fn) =>
    fn(9, { url: `https://${host}/home` })
  );
  await new Promise((r) => setTimeout(r, 10));
  assert.ok(state.tabUpdates.some((u) => u.tabId === 9 && u.patch.muted === false));

  // Clear cooldown for immediate 2nd URL test
  bg.playerWatchStats.delete(9);

  // 2nd distinct URL on same host -> escalates to visualHostCache 24h + redirectTabToBlocked
  state.tabs.set(9, { id: 9, active: true, windowId: 1, url: url2, audible: true });
  const res2 = await bg.handleEscalateVisualScan(
    {
      mode: "player_watch",
      score: 0,
      hasPlayingVideo: true,
      iframeInteracted: false,
      episodeSuspicion: false,
      playerRect: { x: 50, y: 50, width: 640, height: 360 },
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: 9, url: url2 }, frameId: 0 },
    9
  );

  assert.equal(res2.data.action, "HARD_BLOCK");
  assert.equal(res2.data.redirected, true);
  assert.equal(bg.isHostInVisualCache(host), true);
  assert.equal(state.redirects.length, 1);
});

test("NIT-8 regressions: malformed JSON-LD, showPlayerCurtain(null), MUTE_CURRENT_TAB sender checks, video_burst score===0, and #hash URL dedup", async () => {
  const { guard, curtain } = loadContentBundle();

  // 1. Malformed JSON-LD does not throw and returns "clean"
  const badJsonDoc = createEpisodeDocMock({
    ldJsonScripts: [
      makeMockEl("script", { textContent: "{bad json" }),
    ],
  });
  assert.equal(guard.classifyEpisodeMetadata({ doc: badJsonDoc }).tier, "clean");

  // 2. showPlayerCurtain(null) === false
  assert.equal(curtain.showPlayerCurtain(null), false);

  // 3. MUTE_CURRENT_TAB rejects frameId !== 0 and missing sender.tab
  const { bg, state } = createBackgroundHarness();
  const onMessage = state.listeners.onMessage[0];
  const sendMsg = (msg, sender) =>
    new Promise((resolve) => {
      onMessage(msg, sender, resolve);
    });

  const badFrameRes = await sendMsg(
    { type: "MUTE_CURRENT_TAB", reason: "episode_explicit" },
    { id: "childsafe-test-ext", tab: { id: 10, url: "https://a.example/ep-1" }, frameId: 1 }
  );
  assert.equal(badFrameRes.ok, false);
  assert.equal(badFrameRes.error_code, "INVALID_SENDER");

  const missingTabRes = await sendMsg(
    { type: "MUTE_CURRENT_TAB", reason: "episode_explicit" },
    { id: "childsafe-test-ext", frameId: 0 }
  );
  assert.equal(missingTabRes.ok, false);
  assert.equal(missingTabRes.error_code, "INVALID_SENDER");

  // 4. video_burst with score===0 applies curtain + mute instead of poisoning visualHostCache (MAJOR-1)
  const host = "movie-clean-burst.example";
  const ep1Hash1 = `https://${host}/ep-1#t=10`;
  const ep1Hash2 = `https://${host}/ep-1#t=20`;
  state.fetchResponseImpl = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ action: "HARD_BLOCK", max_tile_nsfw: 0.95, tile_nsfw_probs: [0.95] }),
  });
  state.tabs.set(11, { id: 11, active: true, windowId: 1, url: ep1Hash1, audible: true });
  const vbRes = await bg.handleEscalateVisualScan(
    {
      mode: "video_burst",
      score: 0,
      playerRect: { x: 20, y: 20, width: 640, height: 360 },
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: 11, url: ep1Hash1 }, frameId: 0 },
    11
  );
  assert.equal(vbRes.data.action, "HARD_BLOCK");
  assert.equal(vbRes.data.redirected, false);
  assert.equal(vbRes.data.curtain_applied, true);
  assert.equal(bg.isHostInVisualCache(host), false);
  assert.equal(state.redirects.length, 0);

  // 5. /ep-1#t=10 + /ep-1#t=20 counts as 1 URL (does NOT escalate to 24h block) (MINOR-2)
  bg.playerWatchStats.delete(11);
  state.tabs.set(11, { id: 11, active: true, windowId: 1, url: ep1Hash2, audible: true });
  const pwHashRes = await bg.handleEscalateVisualScan(
    {
      mode: "player_watch",
      score: 0,
      hasPlayingVideo: true,
      iframeInteracted: false,
      episodeSuspicion: false,
      playerRect: { x: 20, y: 20, width: 640, height: 360 },
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: 11, url: ep1Hash2 }, frameId: 0 },
    11
  );
  assert.equal(pwHashRes.data.action, "HARD_BLOCK");
  assert.equal(pwHashRes.data.redirected, false);
  assert.equal(pwHashRes.data.curtain_applied, true);
  assert.equal(bg.isHostInVisualCache(host), false);
  assert.equal(bg.visualBlockedUrlsByHost.get(host).size, 1);
  assert.equal(state.redirects.length, 0);
});

test("[FIX #2, #3a, #3b] player_curtain re-entry keeps iframe at about:blank, neutralizes srcdoc & nested wrapper iframe, and restores on hide", () => {
  const srcHistory = [];
  const makeIframe = (origSrc, origSrcdoc) => {
    const attrs = {};
    if (origSrc !== undefined) attrs.src = origSrc;
    if (origSrcdoc !== undefined) attrs.srcdoc = origSrcdoc;
    return {
      tagName: "IFRAME",
      isConnected: true,
      style: {},
      get src() {
        return attrs.src || "";
      },
      set src(v) {
        srcHistory.push(String(v));
        attrs.src = String(v);
      },
      getAttribute(k) {
        return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null;
      },
      setAttribute(k, v) {
        srcHistory.push(String(v));
        attrs[k] = String(v);
      },
      hasAttribute(k) {
        return Object.prototype.hasOwnProperty.call(attrs, k);
      },
      removeAttribute(k) {
        delete attrs[k];
      },
      getBoundingClientRect() {
        return { top: 0, left: 0, width: 640, height: 360 };
      },
    };
  };

  const origUrl = "https://player.example.com/embed/movie-1";
  const origSrcdoc = "<video autoplay src='secret.mp4'></video>";
  const iframe = makeIframe(origUrl, origSrcdoc);

  const wrapper = makeMockEl("div");
  wrapper.isConnected = true;
  wrapper.getBoundingClientRect = () => ({ top: 0, left: 0, width: 640, height: 360 });
  wrapper.querySelectorAll = (sel) => (sel === "iframe" ? [iframe] : []);

  const docRoot = makeMockEl("html");
  const mockDoc = {
    documentElement: docRoot,
    fullscreenElement: null,
    pictureInPictureElement: null,
    querySelectorAll(sel) {
      return sel === "iframe" ? [iframe] : [];
    },
    createElement(tag) {
      const el = makeMockEl(tag);
      el.attachShadow = () => makeMockEl("shadow-root");
      return el;
    },
    addEventListener() {},
    removeEventListener() {},
  };

  const { curtain } = loadContentBundle({
    globals: {
      document: mockDoc,
      window: {
        location: { origin: "https://site.example", href: "https://site.example/watch" },
        addEventListener() {},
        removeEventListener() {},
      },
    },
  });

  // First call with wrapper div neutralizes nested iframe src and removes srcdoc
  curtain.showPlayerCurtain(wrapper, { reason: "adult_visual" });
  assert.equal(iframe.getAttribute("src"), "about:blank");
  assert.equal(iframe.hasAttribute("srcdoc"), false);
  assert.equal(iframe.style.pointerEvents, "none");

  // Re-entry must NOT restore origUrl before silencing!
  srcHistory.length = 0;
  curtain.showPlayerCurtain(wrapper, { reason: "adult_visual" });
  assert.equal(iframe.getAttribute("src"), "about:blank");
  assert.equal(srcHistory.includes(origUrl), false);

  // hidePlayerCurtain() restores both src and srcdoc
  curtain.hidePlayerCurtain();
  assert.equal(iframe.getAttribute("src"), origUrl);
  assert.equal(iframe.getAttribute("srcdoc"), origSrcdoc);
  assert.equal(iframe.style.pointerEvents, "");
});

test("[FIX #3c, #8] player_curtain stays full-viewport when targetEl.isConnected===false, exits PiP, and pauses <audio> on pauseAll", () => {
  let exitPipCalls = 0;
  let audioPauseCalls = 0;
  let videoPauseCalls = 0;
  let createdOverlay = null;

  const videoEl = {
    tagName: "VIDEO",
    isConnected: false,
    muted: false,
    disablePictureInPicture: false,
    pause() {
      videoPauseCalls += 1;
    },
    getBoundingClientRect() {
      return { top: 0, left: 0, width: 0, height: 0 };
    },
  };

  const audioEl = {
    tagName: "AUDIO",
    isConnected: true,
    muted: false,
    pause() {
      audioPauseCalls += 1;
    },
  };

  const docRoot = makeMockEl("html");
  const mockDoc = {
    documentElement: docRoot,
    fullscreenElement: null,
    pictureInPictureElement: videoEl,
    exitPictureInPicture() {
      exitPipCalls += 1;
      mockDoc.pictureInPictureElement = null;
      return Promise.resolve();
    },
    querySelectorAll(sel) {
      if (sel === "video") return [videoEl];
      if (sel === "audio") return [audioEl];
      return [];
    },
    createElement(tag) {
      const el = makeMockEl(tag);
      el.attachShadow = () => makeMockEl("shadow-root");
      const origSetAttr = el.setAttribute.bind(el);
      el.setAttribute = (k, v) => {
        origSetAttr(k, v);
        if (k === "role" && v === "alertdialog") {
          createdOverlay = el;
        }
      };
      return el;
    },
    addEventListener() {},
    removeEventListener() {},
  };

  const { curtain } = loadContentBundle({
    globals: {
      document: mockDoc,
      window: {
        location: { origin: "https://site.example", href: "https://site.example/watch" },
        addEventListener() {},
        removeEventListener() {},
      },
    },
  });

  const shown = curtain.showPlayerCurtain(videoEl, {
    reason: "adult_visual",
    pauseAll: true,
  });
  assert.equal(shown, true);
  assert.equal(exitPipCalls, 1);
  assert.equal(videoEl.disablePictureInPicture, true);
  assert.equal(videoPauseCalls >= 1, true);
  assert.equal(audioPauseCalls, 1);
  assert.equal(audioEl.muted, true);

  assert.ok(createdOverlay);
  assert.equal(createdOverlay.style.display, "flex");
  assert.equal(createdOverlay.style.width, "100vw");
  assert.equal(createdOverlay.style.height, "100vh");
  assert.equal(createdOverlay.style.top, "0");
  assert.equal(createdOverlay.style.left, "0");
});
