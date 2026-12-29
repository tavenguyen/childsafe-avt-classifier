import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const GUARD_CORE_PATH = path.join(REPO_ROOT, "extension", "shared", "guard_core.js");
const ADULT_GUARD_PATH = path.join(REPO_ROOT, "extension", "adult_dom_guard.js");
const BACKGROUND_PATH = path.join(REPO_ROOT, "extension", "background.js");

function loadAdultGuard(options = {}) {
  const coreCode = fs.readFileSync(GUARD_CORE_PATH, "utf8");
  const code = fs.readFileSync(ADULT_GUARD_PATH, "utf8");
  const context = {
    console,
    setTimeout,
    clearTimeout,
    URL,
    TextEncoder,
    Uint8Array,
    DataView,
    MutationObserver: undefined,
    globalThis: null,
    ...options.globals,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(coreCode, context, { filename: GUARD_CORE_PATH });
  vm.runInContext(code, context, { filename: ADULT_GUARD_PATH });
  return context.__ChildSafeAdultGuardTest;
}

function createChromeMock(initialStorage = {}) {
  const storageData = {
    backendUrl: "http://127.0.0.1:8000",
    protectionEnabled: true,
    visualLayer4Enabled: true,
    visualHostCache: {},
    visualSafeHostCache: {},
    ...initialStorage,
  };

  const listeners = {
    onActivated: [],
    onUpdated: [],
    onRemoved: [],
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
    tabMessages: [],
    drawImageCalls: [],
    captureCalls: 0,
    storageData,
    listeners,
    onCaptureHook: null,
    enabledRulesets: ["childsafe_static_blocklist", "childsafe_safesearch"],
    updateEnabledRulesetsCalls: 0,
    longtailFetchCalls: 0,
    mockJpegSize: 8,
    bitmapWidth: 1280,
    bitmapHeight: 720,
    fetchResponseImpl: async () => ({
      ok: true,
      status: 200,
      json: async () => ({ action: "ALLOW" }),
    }),
  };

  const makeEvent = (list) => ({
    addListener(fn) {
      list.push(fn);
    },
    emit(...args) {
      for (const fn of list) {
        fn(...args);
      }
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
        async remove(keys) {
          const arr = Array.isArray(keys) ? keys : [keys];
          for (const k of arr) delete storageData[k];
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
    permissions: {
      async contains() {
        return true;
      },
    },
    declarativeNetRequest: {
      async getEnabledRulesets() {
        return [...state.enabledRulesets];
      },
      async updateEnabledRulesets(opts) {
        state.updateEnabledRulesetsCalls += 1;
        const enable = Array.isArray(opts && opts.enableRulesetIds) ? opts.enableRulesetIds : [];
        const disable = Array.isArray(opts && opts.disableRulesetIds) ? opts.disableRulesetIds : [];
        const next = new Set(state.enabledRulesets);
        for (const id of disable) next.delete(id);
        for (const id of enable) next.add(id);
        state.enabledRulesets = [...next];
      },
    },
    webNavigation: {
      onCommitted: makeEvent(listeners.onCommitted),
      onCreatedNavigationTarget: makeEvent(listeners.onCreatedNavigationTarget),
    },
    tabs: {
      onActivated: makeEvent(listeners.onActivated),
      onUpdated: makeEvent(listeners.onUpdated),
      onRemoved: makeEvent(listeners.onRemoved),
      async get(tabId) {
        return state.tabs.get(tabId) || null;
      },
      async update(tabId, props) {
        state.redirects.push({ tabId, url: props.url });
      },
      async sendMessage(tabId, msg) {
        state.tabMessages.push({ tabId, msg });
        return { ok: true };
      },
      async captureVisibleTab(windowId, options) {
        state.captureCalls += 1;
        if (typeof state.onCaptureHook === "function") {
          await state.onCaptureHook(state.captureCalls, windowId, options);
        }
        return `data:image/jpeg;base64,fakeframe${state.captureCalls}`;
      },
    },
    windows: {
      WINDOW_ID_NONE: -1,
      onFocusChanged: makeEvent(listeners.onFocusChanged),
    },
  };

  return { chrome, state };
}

function loadBackgroundWithMock(initialStorage = {}) {
  const code = fs.readFileSync(BACKGROUND_PATH, "utf8");
  const { chrome, state } = createChromeMock(initialStorage);

  const mockFetch = async (url, init) => {
    if (typeof url === "string" && url.startsWith("data:")) {
      return {
        ok: true,
        status: 200,
        blob: async () => ({ size: 16 }),
      };
    }
    if (typeof url === "string" && url.includes("blocklist_longtail.txt")) {
      state.longtailFetchCalls += 1;
      return {
        ok: true,
        status: 200,
        text: async () => "blocked-longtail.example\n",
      };
    }
    state.fetchCalls.push({ url, init });
    return state.fetchResponseImpl(url, init);
  };

  class MockOffscreenCanvas {
    constructor(width, height) {
      this.width = width;
      this.height = height;
    }
    getContext() {
      return {
        drawImage: (...args) => {
          state.drawImageCalls.push(args);
        },
      };
    }
    async convertToBlob() {
      const size = Math.max(8, state.mockJpegSize);
      const jpegBytes = new Uint8Array(size);
      jpegBytes[0] = 0xff;
      jpegBytes[1] = 0xd8;
      jpegBytes[2] = 0xff;
      jpegBytes[3] = 0xe0;
      jpegBytes[size - 2] = 0xff;
      jpegBytes[size - 1] = 0xd9;
      return {
        size: jpegBytes.byteLength,
        arrayBuffer: async () => jpegBytes.buffer.slice(0),
      };
    }
  }

  const context = {
    chrome,
    console,
    setTimeout,
    clearTimeout,
    URL,
    TextEncoder,
    Uint8Array,
    DataView,
    AbortController,
    Buffer,
    btoa: (str) => Buffer.from(str, "binary").toString("base64"),
    crypto: {
      randomUUID: () => "00000000-0000-4000-8000-000000000000",
    },
    fetch: mockFetch,
    OffscreenCanvas: MockOffscreenCanvas,
    createImageBitmap: async () => ({
      width: state.bitmapWidth,
      height: state.bitmapHeight,
      close() {},
    }),
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(code, context, { filename: BACKGROUND_PATH });

  return { bg: context.__ChildSafeBackgroundTest, state, chrome };
}

test("isSensitivePageForCapture enforces 4-layer Never-Capture privacy gate and edge cases (P2-W4)", () => {
  const guard = loadAdultGuard();
  const visibleCleanDoc = {
    visibilityState: "visible",
    querySelector: () => null,
  };

  // Layer 1: protocol, empty, localhost, RFC1918, CGNAT, 0/8, link-local, internal TLDs, single-label, IPv6
  for (const host of [
    "",
    "localhost",
    "127.0.0.1",
    "127.1",
    "0x7f000001",
    "0.0.0.0",
    "10.0.0.5",
    "100.64.0.1",
    "172.16.0.1",
    "192.168.1.1",
    "169.254.1.10",
    "intranet",
    "nas.local",
    "corp.internal",
    "router.lan",
    "box.home.arpa",
    "[::1]",
    "[::ffff:127.0.0.1]",
    "[fe80::1]",
    "[fc00::1]",
  ]) {
    assert.equal(
      guard.isSensitivePageForCapture(host, "/watch", { doc: visibleCleanDoc }),
      true,
      `Expected private/local host blocked: ${host}`
    );
  }

  // Non-private public IPs near boundaries MUST NOT be flagged as private
  assert.equal(guard.isPrivateOrLocalHost("172.32.0.1"), false);
  assert.equal(guard.isPrivateOrLocalHost("100.63.0.1"), false);
  // Subdomain spoof must NOT match google.com allowlist
  assert.equal(guard.isSafeHost("notgoogle.com"), false);
  assert.equal(
    guard.isSensitivePageForCapture("notgoogle.com", "/watch", { doc: visibleCleanDoc }),
    false
  );

  // Protocol check
  assert.equal(
    guard.isSensitivePageForCapture("random-site.xyz", "/watch", {
      protocol: "chrome:",
      doc: visibleCleanDoc,
    }),
    true
  );

  // Layer 2: allowlist + .edu/.gov
  for (const host of ["google.com", "vietcombank.com.vn", "portal.hust.edu.vn", "dichvucong.gov"]) {
    assert.equal(
      guard.isSensitivePageForCapture(host, "/", { doc: visibleCleanDoc }),
      true,
      `Expected allowlisted host blocked: ${host}`
    );
  }

  // Layer 3: sensitive path & hash segments (with decoding)
  for (const sensitivePath of [
    "/login",
    "/sign-in",
    "/checkout",
    "/admin",
    "/oauth/callback",
    "/billing/card",
    "/2fa",
    "/wp-login.php",
    "/#/checkout",
    "/%6cogin",
  ]) {
    assert.equal(
      guard.isSensitivePageForCapture("random-video-mirror.xyz", sensitivePath, {
        doc: visibleCleanDoc,
      }),
      true,
      `Expected sensitive path/hash blocked: ${sensitivePath}`
    );
  }
  assert.equal(
    guard.isSensitivePageForCapture("random-video-mirror.xyz", "/", {
      hash: "#/payment/confirm",
      doc: visibleCleanDoc,
    }),
    true
  );

  // Segment-boundary negative test: /articles/auth-guide is NOT /auth
  assert.equal(
    guard.isSensitivePageForCapture("random-video-mirror.xyz", "/articles/auth-guide", {
      doc: visibleCleanDoc,
    }),
    false
  );

  // Layer 4: live DOM visibilityState & independent PII selector checks
  assert.equal(
    guard.isSensitivePageForCapture("random-video-mirror.xyz", "/watch", {
      doc: { visibilityState: "hidden", querySelector: () => null },
    }),
    true
  );
  for (const expectedToken of [
    'type="password"',
    'autocomplete^="cc-"',
    'autocomplete="one-time-code"',
    'autocomplete="current-password"',
    'autocomplete="new-password"',
  ]) {
    let seenSelector = "";
    const hit = guard.isSensitivePageForCapture("random-video-mirror.xyz", "/watch", {
      doc: {
        visibilityState: "visible",
        querySelector: (sel) => {
          seenSelector = sel;
          return sel.includes(expectedToken) ? { tagName: "INPUT" } : null;
        },
      },
    });
    assert.equal(hit, true, `Expected DOM query to match ${expectedToken}`);
    assert.ok(seenSelector.includes(expectedToken), `Selector missing ${expectedToken}`);
  }

  // Ordinary unknown domain allowed
  assert.equal(
    guard.isSensitivePageForCapture("random-video-mirror.xyz", "/watch", {
      doc: visibleCleanDoc,
    }),
    false
  );
});

test("adult_dom_guard never blurs DOM before sending ESCALATE_VISUAL_SCAN (P2-W3)", () => {
  const sentMessages = [];
  const docStyle = { visibility: "visible", filter: "" };
  const fakeDoc = {
    title: "Normal Video",
    visibilityState: "visible",
    documentElement: { style: docStyle },
    getElementsByTagName: () => [],
    querySelector: () => null,
    querySelectorAll: (sel) => {
      if (sel === "video, iframe") {
        return [
          {
            getBoundingClientRect: () => ({
              left: 10,
              top: 10,
              right: 650,
              bottom: 370,
              width: 640,
              height: 360,
            }),
          },
        ];
      }
      return [];
    },
  };
  const fakeWin = {
    location: { protocol: "https:", hostname: "random-video-mirror.xyz", pathname: "/watch", hash: "" },
    innerWidth: 1280,
    innerHeight: 720,
  };
  fakeWin.top = fakeWin;

  let visibilityAtSend = null;
  let filterAtSend = null;
  loadAdultGuard({
    globals: {
      window: fakeWin,
      document: fakeDoc,
      chrome: {
        runtime: {
          lastError: null,
          sendMessage: (msg, cb) => {
            visibilityAtSend = docStyle.visibility;
            filterAtSend = docStyle.filter;
            sentMessages.push(msg);
            if (typeof cb === "function") cb({ ok: true, data: { action: "ALLOW" } });
          },
        },
        storage: {
          local: {
            get: (_defaults, cb) => cb({ protectionEnabled: true, visualLayer4Enabled: true }),
          },
        },
      },
    },
  });

  const escMsg = sentMessages.find((m) => m.type === "ESCALATE_VISUAL_SCAN");
  assert.ok(escMsg, "Expected ESCALATE_VISUAL_SCAN to be dispatched");
  assert.equal(visibilityAtSend, "visible");
  assert.equal(filterAtSend, "");
});

test("encodeVisualMetaHeader clamps score to integer [0, 10] and packVisualBinaryBatch matches P1 format", () => {
  const { bg } = loadBackgroundWithMock();

  const decodeMeta = (header) =>
    JSON.parse(Buffer.from(header, "base64url").toString("utf8"));

  assert.deepEqual(decodeMeta(bg.encodeVisualMetaHeader({ mode: "static_tiles", score: -3 })), {
    mode: "static_tiles",
    score: 0,
  });
  assert.deepEqual(decodeMeta(bg.encodeVisualMetaHeader({ mode: "video_burst", score: 1.7 })), {
    mode: "video_burst",
    score: 1,
  });
  assert.deepEqual(decodeMeta(bg.encodeVisualMetaHeader({ mode: "static_tiles", score: 99 })), {
    mode: "static_tiles",
    score: 10,
  });

  const frameA = new Uint8Array([0xff, 0xd8, 0x01, 0x02, 0xff, 0xd9]);
  const frameB = new Uint8Array([0xff, 0xd8, 0xaa, 0xff, 0xd9]);
  const packed = bg.packVisualBinaryBatch([frameA, frameB]);
  const view = new DataView(packed.buffer, packed.byteOffset, packed.byteLength);

  assert.equal(packed.byteLength, 1 + (4 + frameA.byteLength) + (4 + frameB.byteLength));
  assert.equal(packed[0], 2);
  assert.equal(view.getUint32(1, false), frameA.byteLength);
  assert.deepEqual(packed.slice(5, 5 + frameA.byteLength), frameA);
  assert.equal(view.getUint32(5 + frameA.byteLength, false), frameB.byteLength);

  // Direct zeroing check
  const arr = [frameA, frameB];
  bg.clearFrameBuffers(arr);
  assert.equal(arr.length, 0);
  assert.ok(frameA.every((b) => b === 0));
  assert.ok(frameB.every((b) => b === 0));
});

test("defense-in-depth Never-Capture Gate in background.js blocks sensitive/spoofed senders (BLOCKER-3)", async () => {
  const { bg, state } = loadBackgroundWithMock();

  const cases = [
    { name: "mail.google.com", url: "https://mail.google.com/mail/u/0/#inbox", tabUrl: "https://mail.google.com/mail/u/0/#inbox" },
    { name: "192.168.1.1", url: "http://192.168.1.1/status", tabUrl: "http://192.168.1.1/status" },
    { name: "/login", url: "https://unknown-site.xyz/login", tabUrl: "https://unknown-site.xyz/login" },
    { name: "/#/checkout", url: "https://unknown-site.xyz/#/checkout", tabUrl: "https://unknown-site.xyz/#/checkout" },
    { name: "chrome://settings", url: "chrome://settings", tabUrl: "chrome://settings" },
    { name: "url mismatch", url: "https://unknown-site.xyz/a", tabUrl: "https://unknown-site.xyz/b" },
    { name: "non-top frame", url: "https://unknown-site.xyz/watch", tabUrl: "https://unknown-site.xyz/watch", frameId: 2 },
  ];

  for (let i = 0; i < cases.length; i++) {
    const c = cases[i];
    const tabId = 200 + i;
    state.tabs.set(tabId, { id: tabId, active: true, windowId: 1, url: c.url });
    const res = await bg.handleEscalateVisualScan(
      {
        type: "ESCALATE_VISUAL_SCAN",
        hostname: "google.com", // spoofed hostname must be ignored
        mode: "static_tiles",
        score: 2,
        playerRect: null,
        viewportWidth: 1280,
        viewportHeight: 720,
      },
      { tab: { id: tabId, url: c.tabUrl }, frameId: c.frameId ?? 0 },
      tabId
    );
    assert.equal(state.captureCalls, 0, `Unexpected capture for ${c.name}`);
    assert.equal(state.fetchCalls.length, 0, `Unexpected fetch for ${c.name}`);
    assert.notEqual(res.data && res.data.action, "HARD_BLOCK");
  }

  // Spoofed message.hostname = "google.com" on real unknown URL still scans & blocks under real hostname.
  const tabReal = 300;
  const realUrl = "https://evil-mirror.example/watch";
  state.tabs.set(tabReal, { id: tabReal, active: true, windowId: 1, url: realUrl });
  state.fetchResponseImpl = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ action: "HARD_BLOCK", tile_nsfw_probs: [0.95, 0.91] }),
  });

  await bg.handleEscalateVisualScan(
    {
      type: "ESCALATE_VISUAL_SCAN",
      hostname: "google.com",
      mode: "static_tiles",
      score: 1,
      playerRect: null,
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: tabReal, url: realUrl }, frameId: 0 },
    tabReal
  );

  assert.equal(bg.isHostInVisualCache("google.com"), false);
  assert.equal(bg.isHostInVisualCache("evil-mirror.example"), true);
});

test("anti-tab-switch cancels video_burst mid-capture & mid-fetch with zero leaks (P2-W1, BLOCKER-4)", async () => {
  // 1) Cancel mid-capture via tabs.onActivated
  {
    const { bg, state } = loadBackgroundWithMock();
    const tabId = 42;
    const windowId = 7;
    const url = "https://random-video-mirror.xyz/watch";
    state.tabs.set(tabId, { id: tabId, active: true, windowId, url });
    state.onCaptureHook = async (callIndex) => {
      if (callIndex === 1) {
        state.tabs.set(tabId, { id: tabId, active: false, windowId, url });
        for (const fn of state.listeners.onActivated) {
          fn({ tabId: 99, windowId });
        }
      }
    };

    const result = await bg.handleEscalateVisualScan(
      {
        type: "ESCALATE_VISUAL_SCAN",
        mode: "video_burst",
        score: 1,
        playerRect: { x: 100, y: 80, width: 640, height: 360 },
        viewportWidth: 1280,
        viewportHeight: 720,
      },
      { tab: { id: tabId, url }, frameId: 0 },
      tabId
    );

    assert.equal(result.aborted, true);
    assert.equal(result.error_code, "SCAN_CANCELLED");
    assert.equal(state.fetchCalls.length, 0);
    assert.equal(bg.activeVisualScans.size, 0);
  }

  // 2) Cancel mid-fetch via tabs.onUpdated -> aborts AbortSignal & skips redirect
  {
    const { bg, state } = loadBackgroundWithMock();
    const tabId = 55;
    const url = "https://mid-fetch.example/watch";
    state.tabs.set(tabId, { id: tabId, active: true, windowId: 1, url });

    let capturedSignal = null;
    state.fetchResponseImpl = async (_u, init) => {
      capturedSignal = init.signal;
      state.listeners.onUpdated.forEach((fn) => fn(tabId, { status: "loading" }));
      return {
        ok: true,
        status: 200,
        json: async () => ({ action: "HARD_BLOCK", tile_nsfw_probs: [0.95, 0.9] }),
      };
    };

    await bg.handleEscalateVisualScan(
      {
        type: "ESCALATE_VISUAL_SCAN",
        mode: "static_tiles",
        score: 1,
        playerRect: null,
        viewportWidth: 1280,
        viewportHeight: 720,
      },
      { tab: { id: tabId, url }, frameId: 0 },
      tabId
    );

    assert.equal(capturedSignal.aborted, true);
    assert.equal(state.redirects.length, 0);
  }

  // 3) Cancel on tabs.onRemoved & windows.onFocusChanged(WINDOW_ID_NONE)
  {
    const { bg, state } = loadBackgroundWithMock();
    const ac1 = new AbortController();
    const ac2 = new AbortController();
    bg.activeVisualScans.set(1, { abortToken: 1, expectedUrl: "https://a.example", windowId: 1, cancelled: false, abortController: ac1 });
    bg.activeVisualScans.set(2, { abortToken: 2, expectedUrl: "https://b.example", windowId: 2, cancelled: false, abortController: ac2 });

    state.listeners.onRemoved.forEach((fn) => fn(1));
    assert.equal(ac1.signal.aborted, true);
    assert.equal(bg.activeVisualScans.has(1), false);

    state.listeners.onFocusChanged.forEach((fn) => fn(-1));
    assert.equal(ac2.signal.aborted, true);
    assert.equal(bg.activeVisualScans.size, 0);
  }
});

test("DPI 125% crop math, invalid rect rejection, negative clamp, and post-fallback >200KB guard (P2-W2, MAJOR-4)", async () => {
  const { bg, state } = loadBackgroundWithMock();
  state.bitmapWidth = 1600;
  state.bitmapHeight = 900;

  // Negative x/y clamps width/height inside viewport before scaling by 1.25
  const clamped = bg.normalizeClampedPlayerRect(
    { x: -20, y: -10, width: 660, height: 370 },
    1280,
    720
  );
  assert.deepEqual({ ...clamped }, { x: 0, y: 0, width: 640, height: 360 });

  await bg.encodePlayerRectCrop(
    "data:image/jpeg;base64,fake",
    { x: 100, y: 80, width: 640, height: 360 },
    1280,
    720,
    0.72
  );
  assert.equal(state.drawImageCalls.length, 1);
  const [, sx, sy, sw, sh, dx, dy, dw, dh] = state.drawImageCalls[0];
  assert.deepEqual([sx, sy, sw, sh], [125, 100, 800, 450]);
  assert.deepEqual([dx, dy, dw, dh], [0, 0, 224, 224]);

  // NaN / Infinity / viewportWidth=0 rejected
  assert.equal(bg.normalizeClampedPlayerRect({ x: NaN, y: 0, width: 400, height: 300 }, 1280, 720), null);
  assert.equal(bg.normalizeClampedPlayerRect({ x: 0, y: 0, width: Infinity, height: 300 }, 1280, 720), null);
  assert.equal(bg.normalizeClampedPlayerRect({ x: 0, y: 0, width: 400, height: 300 }, 0, 720), null);

  // Post-fallback > 200 KB rejected with PAYLOAD_TOO_LARGE and 0 fetch calls
  state.mockJpegSize = 60 * 1024; // 5 tiles * 60 KB = 300 KB > 200 KB
  const tabId = 77;
  const url = "https://huge-frame.example/";
  state.tabs.set(tabId, { id: tabId, active: true, windowId: 1, url });

  const res = await bg.handleEscalateVisualScan(
    {
      type: "ESCALATE_VISUAL_SCAN",
      mode: "static_tiles",
      score: 1,
      playerRect: null,
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: tabId, url }, frameId: 0 },
    tabId
  );

  assert.equal(res.error_code, "PAYLOAD_TOO_LARGE");
  assert.equal(state.fetchCalls.length, 0);
});

test("visualHostCache poisoning guard, cold-start hydration, eviction, onCommitted & SEC-6 headers (BLOCKER-1, P2-W5, MAJOR-2)", async () => {
  // Cold-start existing entry must be preserved when persisting a new host
  const futureExpiry = Date.now() + 60_000;
  const { bg, state } = loadBackgroundWithMock({
    visualHostCache: { "preexisting-bad.example": futureExpiry },
  });

  // Real backend schema: tile_nsfw_probs
  assert.equal(
    bg.shouldPersistVisualBlock({ score: 0, mode: "static_tiles", tileScores: [0.91, 0.2] }),
    false
  );
  assert.equal(
    bg.shouldPersistVisualBlock({ score: 0, mode: "static_tiles", tileScores: [0.89, 0.9] }),
    true
  );

  await bg.persistVisualBlockedHost("new-bad.example");
  assert.equal(bg.isHostInVisualCache("preexisting-bad.example"), true);
  assert.equal(bg.isHostInVisualCache("new-bad.example"), true);

  // Eviction keeps <= 500 entries
  for (let i = 0; i < 510; i++) {
    state.storageData.visualHostCache[`bulk-${i}.example`] = Date.now() + 100_000 + i;
  }
  await bg.syncVisualHostCacheFromStorage();
  await bg.persistVisualBlockedHost("newest.example");
  assert.ok(Object.keys(state.storageData.visualHostCache).length <= 500);

  // SEC-6 headers check & single tile score=0 does NOT persist domain
  const tabA = 10;
  const hostA = "beach-blog.example";
  const urlA = `https://${hostA}/post`;
  state.tabs.set(tabA, { id: tabA, active: true, windowId: 1, url: urlA });
  state.fetchResponseImpl = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ action: "HARD_BLOCK", tile_nsfw_probs: [0.92, 0.1, 0.05] }),
  });

  await bg.handleEscalateVisualScan(
    {
      type: "ESCALATE_VISUAL_SCAN",
      mode: "static_tiles",
      score: 0,
      playerRect: null,
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: tabA, url: urlA }, frameId: 0 },
    tabA
  );

  assert.equal(state.fetchCalls.length, 1);
  const { init } = state.fetchCalls[0];
  assert.equal(init.credentials, "omit");
  assert.equal(init.cache, "no-store");
  assert.equal(init.referrerPolicy, "no-referrer");
  assert.deepEqual(Object.keys(init.headers).sort(), ["Content-Type", "X-ChildSafe-Meta"]);
  assert.equal(bg.isHostInVisualCache(hostA), false);
  assert.equal(state.redirects.length, 1);

  // webNavigation.onCommitted ignores frameId !== 0 and respects storage.onChanged clearing cache
  state.listeners.onCommitted.forEach((fn) =>
    fn({ frameId: 1, tabId: 88, url: "https://newest.example/" })
  );
  assert.equal(state.redirects.length, 1);

  state.listeners.onStorageChanged.forEach((fn) =>
    fn({ visualHostCache: { newValue: undefined } }, "local")
  );
  assert.equal(bg.isHostInVisualCache("newest.example"), false);

  // static_tiles followed immediately by video_burst is NOT blocked by per-mode cooldown
  const tabC = 12;
  const urlC = "https://upgrade-mode.example/watch";
  state.tabs.set(tabC, { id: tabC, active: true, windowId: 1, url: urlC });
  state.fetchResponseImpl = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ action: "ALLOW" }),
  });

  const staticRes = await bg.handleEscalateVisualScan(
    {
      type: "ESCALATE_VISUAL_SCAN",
      mode: "static_tiles",
      score: 1,
      playerRect: { x: 0, y: 0, width: 640, height: 360 },
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: tabC, url: urlC }, frameId: 0 },
    tabC
  );
  assert.equal(staticRes.ok, true);

  const burstRes = await bg.handleEscalateVisualScan(
    {
      type: "ESCALATE_VISUAL_SCAN",
      mode: "video_burst",
      score: 1,
      playerRect: { x: 0, y: 0, width: 640, height: 360 },
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: tabC, url: urlC }, frameId: 0 },
    tabC
  );
  assert.equal(burstRes.ok, true);
  assert.notEqual(burstRes.data && burstRes.data.reason, "cooldown");
});

test("webNavigation.onCommitted skips cached redirect when protectionEnabled or visualLayer4Enabled is false", async () => {
  const futureExpiry = Date.now() + 60_000;

  // Case 1: protectionEnabled = false at cold start (tests settingsReady hydration before redirect)
  {
    const { state } = loadBackgroundWithMock({
      protectionEnabled: false,
      visualLayer4Enabled: true,
      visualHostCache: { "cached-adult.example": futureExpiry },
    });
    state.listeners.onCommitted.forEach((fn) =>
      fn({ frameId: 0, tabId: 101, url: "https://cached-adult.example/page" })
    );
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.equal(state.redirects.length, 0);
  }

  // Case 2: visualLayer4Enabled = false at cold start
  {
    const { state } = loadBackgroundWithMock({
      protectionEnabled: true,
      visualLayer4Enabled: false,
      visualHostCache: { "cached-adult.example": futureExpiry },
    });
    state.listeners.onCommitted.forEach((fn) =>
      fn({ frameId: 0, tabId: 102, url: "https://cached-adult.example/page" })
    );
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.equal(state.redirects.length, 0);
  }

  // Case 3: both enabled -> redirects
  {
    const { state } = loadBackgroundWithMock({
      protectionEnabled: true,
      visualLayer4Enabled: true,
      visualHostCache: { "cached-adult.example": futureExpiry },
    });
    await new Promise((resolve) => setTimeout(resolve, 20));
    state.listeners.onCommitted.forEach((fn) =>
      fn({ frameId: 0, tabId: 103, url: "https://cached-adult.example/page" })
    );
    assert.equal(state.redirects.length, 1);
    assert.ok(state.redirects[0].url.includes("cached-adult.example"));
  }
});

test("ESCALATE_VISUAL_SCAN rejects missing (undefined) sender.frameId", async () => {
  const { bg, state } = loadBackgroundWithMock();
  const tabId = 404;
  const url = "https://unknown-frame.example/watch";
  state.tabs.set(tabId, { id: tabId, active: true, windowId: 1, url });

  const res = await bg.handleEscalateVisualScan(
    {
      type: "ESCALATE_VISUAL_SCAN",
      mode: "static_tiles",
      score: 1,
      playerRect: null,
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: tabId, url } },
    tabId
  );

  assert.equal(res.ok, false);
  assert.equal(res.status, 403);
  assert.equal(res.error_code, "INVALID_SENDER");
  assert.equal(state.captureCalls, 0);
});

test("manifest.json grants <all_urls> for captureVisibleTab while keeping adult_dom_guard http(s)-only top frame", () => {
  const manifestPath = path.join(REPO_ROOT, "extension", "manifest.json");
  const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
  assert.ok(
    Array.isArray(manifest.host_permissions) && manifest.host_permissions.includes("<all_urls>"),
    "MV3 chrome.tabs.captureVisibleTab requires <all_urls> or activeTab in manifest"
  );
  const adultScript = manifest.content_scripts.find(
    (entry) => Array.isArray(entry.js) && entry.js.includes("adult_dom_guard.js")
  );
  assert.ok(adultScript);
  assert.deepEqual(adultScript.matches, ["http://*/*", "https://*/*"]);
  assert.equal(adultScript.all_frames, false);
});

test("PERF-2: syncDnrRuleset is idempotent and manages both blocklist and SafeSearch rulesets", async () => {
  const { bg, state } = loadBackgroundWithMock();
  // SW wake-up must NOT call updateEnabledRulesets
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(state.updateEnabledRulesetsCalls, 0);

  // Desired state matches already-enabled rulesets -> 0 calls
  await bg.syncDnrRuleset(true);
  assert.equal(state.updateEnabledRulesetsCalls, 0);

  // Transition to disabled -> 1 call disables both
  await bg.syncDnrRuleset(false);
  assert.equal(state.updateEnabledRulesetsCalls, 1);
  assert.deepEqual(state.enabledRulesets, []);

  // Desired state matches already-disabled rulesets -> still 1 call
  await bg.syncDnrRuleset(false);
  assert.equal(state.updateEnabledRulesetsCalls, 1);

  // Transition back to enabled -> 2 calls enables both
  await bg.syncDnrRuleset(true);
  assert.equal(state.updateEnabledRulesetsCalls, 2);
  assert.deepEqual(
    [...state.enabledRulesets].sort(),
    ["childsafe_safesearch", "childsafe_static_blocklist"]
  );

  // Partial state (only one ruleset enabled) -> 1 repair call restores missing ruleset
  state.enabledRulesets = ["childsafe_static_blocklist"];
  await bg.syncDnrRuleset(true);
  assert.equal(state.updateEnabledRulesetsCalls, 3);
  assert.deepEqual(
    [...state.enabledRulesets].sort(),
    ["childsafe_safesearch", "childsafe_static_blocklist"]
  );
});

test("PERF-3: webNavigation.onCommitted skips longtail parse and /api/v1/url/check for core safe hosts", async () => {
  const { state } = loadBackgroundWithMock({ backendUrl: "http://127.0.0.1:8000" });
  await new Promise((resolve) => setTimeout(resolve, 20));

  for (const host of ["google.com", "github.com", "vnexpress.net"]) {
    state.listeners.onCommitted.forEach((fn) =>
      fn({ frameId: 0, tabId: 500, url: `https://${host}/path` })
    );
  }
  await new Promise((resolve) => setTimeout(resolve, 30));

  assert.equal(state.longtailFetchCalls, 0, "Safe hosts must not trigger blocklist_longtail.txt load");
  assert.equal(
    state.fetchCalls.filter((c) => String(c.url).includes("/api/v1/url/check")).length,
    0,
    "Safe hosts must not trigger POST /api/v1/url/check"
  );
});

test("PERF-3: checkHostnameAndRedirect skips blocklist_longtail.txt when using Local Helper", async () => {
  const { bg, state } = loadBackgroundWithMock({ backendUrl: "http://127.0.0.1:8000" });
  state.fetchResponseImpl = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ blocked: false, category: null }),
  });

  await bg.checkHostnameAndRedirect("unknown-random-site.example", 601);
  assert.equal(state.longtailFetchCalls, 0, "Local Helper mode must not parse blocklist_longtail.txt");
  assert.equal(
    state.fetchCalls.filter((c) => String(c.url).includes("/api/v1/url/check")).length,
    1
  );

  // Repeat check hits in-memory Map cache -> still 1 fetch
  await bg.checkHostnameAndRedirect("unknown-random-site.example", 602);
  assert.equal(
    state.fetchCalls.filter((c) => String(c.url).includes("/api/v1/url/check")).length,
    1
  );
});

test("PERF-4: detectGreyZoneSignals exits early after 6 large images on a 200-img DOM", () => {
  const guard = loadAdultGuard();
  let rectCalls = 0;
  const imgs = Array.from({ length: 200 }, () => ({
    complete: true,
    naturalWidth: 400,
    getBoundingClientRect: () => {
      rectCalls += 1;
      return { left: 0, top: 0, right: 320, bottom: 240, width: 320, height: 240 };
    },
  }));
  const mockDoc = {
    querySelectorAll: (sel) => (sel === "img" ? imgs : []),
  };
  const mockWin = { innerWidth: 1280, innerHeight: 720 };

  const res = guard.detectGreyZoneSignals(0, { doc: mockDoc, win: mockWin });
  assert.equal(res.shouldEscalate, true);
  assert.equal(res.largeImgCount, 6);
  assert.ok(rectCalls <= 6, `Expected <= 6 getBoundingClientRect calls, got ${rectCalls}`);
});

test("PERF-1: visualSafeHostCache skips capture/fetch on static_tiles and popup clears it", async () => {
  const { bg, state } = loadBackgroundWithMock();
  assert.equal(bg.VISUAL_JPEG_QUALITY, 0.65);

  // Persist only when ALLOW + score === 0 + maxTileNsfw < 0.35
  const tabId = 701;
  const host = "clean-blog.example";
  const url = `https://${host}/page-1`;
  state.tabs.set(tabId, { id: tabId, active: true, windowId: 1, url });
  state.fetchResponseImpl = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ action: "ALLOW", max_tile_nsfw: 0.12 }),
  });

  const firstRes = await bg.handleEscalateVisualScan(
    {
      type: "ESCALATE_VISUAL_SCAN",
      mode: "static_tiles",
      score: 0,
      playerRect: null,
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: tabId, url }, frameId: 0 },
    tabId
  );
  assert.equal(firstRes.ok, true);
  assert.equal(bg.isHostInVisualSafeCache(host), true);

  // Unknown max_tile_nsfw / tile_nsfw_probs must NOT cache safe
  const tabUnknown = 702;
  const unknownHost = "unknown-score.example";
  const unknownUrl = `https://${unknownHost}/page`;
  state.tabs.set(tabUnknown, { id: tabUnknown, active: true, windowId: 1, url: unknownUrl });
  state.fetchResponseImpl = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ action: "ALLOW" }),
  });
  await bg.handleEscalateVisualScan(
    {
      type: "ESCALATE_VISUAL_SCAN",
      mode: "static_tiles",
      score: 0,
      playerRect: null,
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: tabUnknown, url: unknownUrl }, frameId: 0 },
    tabUnknown
  );
  assert.equal(bg.isHostInVisualSafeCache(unknownHost), false);

  // Reset counters and verify second page on cached safe host does 0 captures & 0 fetches
  state.captureCalls = 0;
  state.fetchCalls.length = 0;
  const tab2 = 703;
  const url2 = `https://${host}/page-2`;
  state.tabs.set(tab2, { id: tab2, active: true, windowId: 1, url: url2 });
  const cachedRes = await bg.handleEscalateVisualScan(
    {
      type: "ESCALATE_VISUAL_SCAN",
      mode: "static_tiles",
      score: 0,
      playerRect: null,
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: tab2, url: url2 }, frameId: 0 },
    tab2
  );
  assert.equal(cachedRes.ok, true);
  assert.equal(cachedRes.data.action, "SKIPPED");
  assert.equal(cachedRes.data.reason, "safe_cache_hit");
  assert.equal(state.captureCalls, 0);
  assert.equal(state.fetchCalls.length, 0);

  // storage.onChanged clearing visualSafeHostCache invalidates memory cache
  state.listeners.onStorageChanged.forEach((fn) =>
    fn({ [bg.VISUAL_SAFE_HOST_CACHE_KEY]: { newValue: undefined } }, "local")
  );
  assert.equal(bg.isHostInVisualSafeCache(host), false);

  // Popup clearSafeCache removes visualSafeHostCache
  const popupCode = fs.readFileSync(path.join(REPO_ROOT, "extension", "popup.js"), "utf8");
  assert.ok(popupCode.includes("VISUAL_SAFE_HOST_CACHE_KEY"));
  assert.ok(popupCode.includes('"visualSafeHostCache"'));
  let removedKeys = null;
  const popupCtx = {
    console,
    URL,
    setTimeout,
    clearTimeout,
    globalThis: null,
    chrome: {
      runtime: { lastError: null },
      storage: {
        local: {
          get: (_k, cb) => cb({}),
          set: (_v, cb) => cb && cb(),
          remove: (keys, cb) => {
            removedKeys = keys;
            if (cb) cb();
          },
        },
      },
    },
    document: {
      readyState: "complete",
      addEventListener: () => {},
      getElementById: (id) =>
        id === "btn-clear-safe-cache"
          ? {
              addEventListener: (_evt, handler) => {
                popupCtx.__clearHandler = handler;
              },
            }
          : id === "cache-feedback"
            ? { textContent: "" }
            : null,
    },
  };
  popupCtx.globalThis = popupCtx;
  vm.createContext(popupCtx);
  vm.runInContext(popupCode, popupCtx);
  await new Promise((resolve) => setTimeout(resolve, 10));
  await popupCtx.__clearHandler();
  assert.ok(Array.isArray(removedKeys) && removedKeys.includes("visualSafeHostCache"));
});

test("Audit fixes: cross-cache eviction, video_burst on safe host, DNR probe failure fallthrough, and host guards", async () => {
  const { bg, state, chrome } = loadBackgroundWithMock();

  // (a) persistVisualBlockedHost evicts the domain from visualSafeHostCache
  const host = "flip-to-bad.example";
  await bg.persistVisualSafeHost(host);
  assert.equal(bg.isHostInVisualSafeCache(host), true);
  assert.ok(state.storageData.visualSafeHostCache[host] > Date.now());

  await bg.persistVisualBlockedHost(host);
  assert.equal(bg.isHostInVisualCache(host), true);
  assert.equal(bg.isHostInVisualSafeCache(host), false);
  assert.equal(state.storageData.visualSafeHostCache[host], undefined);

  // (b) video_burst still runs on a host cached in visualSafeHostCache
  const safeVideoHost = "cached-safe-video.example";
  await bg.persistVisualSafeHost(safeVideoHost);
  assert.equal(bg.isHostInVisualSafeCache(safeVideoHost), true);
  const tabId = 801;
  const videoUrl = `https://${safeVideoHost}/watch`;
  state.tabs.set(tabId, { id: tabId, active: true, windowId: 1, url: videoUrl });
  state.fetchResponseImpl = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ action: "ALLOW", max_tile_nsfw: 0.05 }),
  });
  state.captureCalls = 0;
  state.fetchCalls.length = 0;
  const burstRes = await bg.handleEscalateVisualScan(
    {
      type: "ESCALATE_VISUAL_SCAN",
      mode: "video_burst",
      score: 0,
      playerRect: { x: 0, y: 0, width: 640, height: 360 },
      viewportWidth: 1280,
      viewportHeight: 720,
    },
    { tab: { id: tabId, url: videoUrl }, frameId: 0 },
    tabId
  );
  assert.equal(burstRes.ok, true);
  assert.ok(state.captureCalls >= 1, "video_burst must still capture on safe-cached host");
  assert.equal(state.fetchCalls.length, 1, "video_burst must still infer on safe-cached host");

  // (c) syncDnrRuleset falls through to updateEnabledRulesets when getEnabledRulesets() rejects
  const origGetEnabled = chrome.declarativeNetRequest.getEnabledRulesets;
  chrome.declarativeNetRequest.getEnabledRulesets = async () => {
    throw new Error("DNR API unavailable");
  };
  const callsBefore = state.updateEnabledRulesetsCalls;
  await bg.syncDnrRuleset(true);
  assert.equal(state.updateEnabledRulesetsCalls, callsBefore + 1);
  chrome.declarativeNetRequest.getEnabledRulesets = origGetEnabled;

  // (d) Host spoofing guards
  assert.equal(bg.isLocalHelperBackendUrl("http://127.0.0.1.evil.com:8000"), false);
  assert.equal(bg.isFastSafeHost("notgoogle.com"), false);
});

test("PA-W1: fetchAndEncodeImageUrls blocks private/local hosts before fetch and after redirect", async () => {
  const { bg, state } = loadBackgroundWithMock();
  state.fetchResponseImpl = async (url) => {
    if (String(url).includes("redirect-to-lan.example")) {
      return {
        ok: true,
        status: 200,
        url: "http://10.0.0.1/internal.jpg",
        headers: { get: () => "1024" },
        blob: async () => ({ size: 1024 }),
      };
    }
    if (String(url).includes("public-cdn.example")) {
      return {
        ok: true,
        status: 200,
        url: "https://public-cdn.example/photo.jpg",
        headers: { get: () => "2048" },
        blob: async () => ({ size: 2048 }),
      };
    }
    return { ok: false, status: 404 };
  };

  const frames = await bg.fetchAndEncodeImageUrls(
    [
      "http://192.168.1.1/cam.jpg",
      "http://127.0.0.1/secret.png",
      "https://redirect-to-lan.example/pic.jpg",
      "https://public-cdn.example/photo.jpg",
    ],
    0.65,
    { cancelled: false, abortController: new AbortController() }
  );

  // Private URLs must NEVER even reach fetch()
  const fetchedUrls = state.fetchCalls.map((c) => String(c.url));
  assert.equal(fetchedUrls.some((u) => u.includes("192.168.1.1")), false);
  assert.equal(fetchedUrls.some((u) => u.includes("127.0.0.1")), false);
  assert.equal(fetchedUrls.includes("https://redirect-to-lan.example/pic.jpg"), true);
  assert.equal(fetchedUrls.includes("https://public-cdn.example/photo.jpg"), true);

  // Redirect to 10.0.0.1 must be dropped; only public-cdn.example frame survives
  assert.equal(frames.length, 1);
  assert.ok(frames[0] instanceof Uint8Array && frames[0].byteLength > 0);
});

test("BLOCKER-1: fetchAndEncodeImageUrls stream-reads <= 2 MB cap and cancels/aborts oversized streams", async () => {
  const { bg, state } = loadBackgroundWithMock();
  let readerCancelled = false;
  let bodyCancelled = false;
  let capturedSignal = null;

  state.fetchResponseImpl = async (_url, init) => {
    capturedSignal = init.signal;
    let reads = 0;
    return {
      ok: true,
      status: 200,
      url: "https://huge-stream.example/photo.jpg",
      headers: { get: () => null }, // no content-length header
      body: {
        cancel: async () => {
          bodyCancelled = true;
        },
        getReader: () => ({
          read: async () => {
            reads += 1;
            if (reads <= 3) {
              // 3 * 1 MB = 3 MB > 2 MB cap
              return { done: false, value: new Uint8Array(1024 * 1024) };
            }
            return { done: true, value: undefined };
          },
          cancel: async () => {
            readerCancelled = true;
          },
          releaseLock: () => {},
        }),
      },
    };
  };

  const frames = await bg.fetchAndEncodeImageUrls(
    ["https://huge-stream.example/photo.jpg"],
    0.65,
    { cancelled: false, abortController: new AbortController() }
  );

  assert.equal(frames.length, 0);
  assert.equal(readerCancelled, true, "Expected reader.cancel() on oversized stream");
  assert.equal(bodyCancelled, true, "Expected res.body.cancel() on oversized stream");
  assert.equal(capturedSignal && capturedSignal.aborted, true, "Expected AbortController.abort()");
});

test("BLOCKER-2: UNBLUR_FOR_FALLBACK fires before captureVisibleTab even when imageUrls is empty", async () => {
  const { bg, state } = loadBackgroundWithMock();
  const tabId = 905;
  const url = "https://canvas-only.example/view";
  state.tabs.set(tabId, { id: tabId, active: true, windowId: 1, url });
  state.fetchResponseImpl = async () => ({
    ok: true,
    status: 200,
    json: async () => ({ action: "ALLOW", max_tile_nsfw: 0.05 }),
  });

  const res = await bg.handleEscalateVisualScan(
    {
      type: "ESCALATE_VISUAL_SCAN",
      mode: "static_tiles",
      score: 1,
      playerRect: null,
      viewportWidth: 1280,
      viewportHeight: 720,
      imageUrls: [],
    },
    { tab: { id: tabId, url }, frameId: 0 },
    tabId
  );

  assert.equal(res.ok, true);
  assert.equal(state.captureCalls, 1);
  assert.ok(
    state.tabMessages.some((m) => m.tabId === tabId && m.msg && m.msg.type === "UNBLUR_FOR_FALLBACK"),
    "Expected UNBLUR_FOR_FALLBACK message even when imageUrls is empty"
  );
});

test("Phase A2: comic 18+ hostnames hit scoreT2Hostname >= 4 while clean/numeric sites stay < 4", () => {
  const guard = loadAdultGuard();
  for (const host of [
    "truyen18.org",
    "manhwa18.cc",
    "comic-18.xyz",
    "truyennguoilon.com",
    "anh18.org",
    "truyendam.net",
  ]) {
    assert.ok(
      guard.scoreT2Hostname(host) >= 4,
      `Expected ${host} to score >= 4, got ${guard.scoreT2Hostname(host)}`
    );
  }
  for (const cleanHost of [
    "truyenfull.vn",
    "mangaupdates.com",
    "phim1800.com",
    "clip180.com",
    "anime690.com",
    "anh180.com",
    "truyendammy.com",
    "truyendamme.com",
  ]) {
    assert.ok(
      guard.scoreT2Hostname(cleanHost) < 4,
      `Expected ${cleanHost} to score < 4, got ${guard.scoreT2Hostname(cleanHost)}`
    );
  }
});
