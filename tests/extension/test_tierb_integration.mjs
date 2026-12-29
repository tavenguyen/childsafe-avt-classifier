import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const MANIFEST_PATH = path.join(REPO_ROOT, "extension", "manifest.json");
const BACKGROUND_PATH = path.join(REPO_ROOT, "extension", "background.js");

function makeEventEmitter() {
  const listeners = [];
  return {
    addListener(fn) {
      listeners.push(fn);
    },
    emit(...args) {
      for (const fn of listeners) fn(...args);
    },
  };
}

function createBackgroundHarness({
  tabs = {},
  activeTabId = 1,
  protectionEnabled = true,
  initialContexts = [],
  onSendMessage = null,
} = {}) {
  const sentRuntimeMessages = [];
  const sentTabMessages = [];
  const tabUpdates = [];
  const offscreenCalls = [];
  const tabCaptureCalls = [];
  let contexts = [...initialContexts];

  const onMessage = makeEventEmitter();
  const onUpdated = makeEventEmitter();
  const onRemoved = makeEventEmitter();
  const onActivated = makeEventEmitter();
  const onFocusChanged = makeEventEmitter();
  const onStorageChanged = makeEventEmitter();
  const onStartup = makeEventEmitter();
  const onInstalled = makeEventEmitter();
  const onCommitted = makeEventEmitter();

  const localStore = {
    backendUrl: "https://example--childsafe.modal.run",
    demoAccessCode: "demo123",
    demoHudEnabled: false,
    beepMode: "beep",
    protectionEnabled,
    visualLayer4Enabled: true,
    forumTextGuardEnabled: true,
  };
  const sessionStore = {};

  const chrome = {
    runtime: {
      id: "childsafe-ext-id",
      lastError: null,
      getURL: (p) => `chrome-extension://childsafe-ext-id/${p}`,
      getContexts: async ({ contextTypes } = {}) => {
        if (contextTypes && !contextTypes.includes("OFFSCREEN_DOCUMENT")) return [];
        return [...contexts];
      },
      sendMessage: async (msg) => {
        sentRuntimeMessages.push(msg);
        if (typeof onSendMessage === "function") {
          return onSendMessage(msg);
        }
        return { ok: true };
      },
      onMessage,
      onStartup,
      onInstalled,
    },
    storage: {
      local: {
        get: async (defaults) => ({ ...defaults, ...localStore }),
        set: async (vals) => Object.assign(localStore, vals),
        remove: async (keys) => {
          for (const k of keys) delete localStore[k];
        },
      },
      session: {
        get: async (defaults) => ({ ...defaults, ...sessionStore }),
        set: async (vals) => Object.assign(sessionStore, vals),
      },
      onChanged: onStorageChanged,
    },
    tabs: {
      get: async (tabId) => {
        if (!tabs[tabId]) throw new Error(`No tab ${tabId}`);
        return { ...tabs[tabId] };
      },
      query: async () => (tabs[activeTabId] ? [{ ...tabs[activeTabId] }] : []),
      update: async (tabId, props) => {
        tabUpdates.push({ tabId, props });
        if (tabs[tabId]) Object.assign(tabs[tabId], props);
        return tabs[tabId];
      },
      sendMessage: async (tabId, msg, opts) => {
        sentTabMessages.push({ tabId, msg, opts });
        return { ok: true };
      },
      onUpdated,
      onRemoved,
      onActivated,
    },
    windows: {
      WINDOW_ID_NONE: -1,
      onFocusChanged,
    },
    webNavigation: {
      onCommitted,
    },
    declarativeNetRequest: {
      updateEnabledRulesets: async () => {},
      updateDynamicRules: async () => {},
      getDynamicRules: async () => [],
    },
    offscreen: {
      createDocument: async (opts) => {
        offscreenCalls.push({ action: "create", opts });
        contexts = [{ contextType: "OFFSCREEN_DOCUMENT", documentUrl: opts.url }];
      },
      closeDocument: async () => {
        offscreenCalls.push({ action: "close" });
        contexts = [];
      },
    },
    tabCapture: {
      getMediaStreamId: async ({ targetTabId }) => {
        tabCaptureCalls.push({ targetTabId });
        return `stream-id-${targetTabId}`;
      },
    },
  };

  const context = {
    console,
    setTimeout,
    clearTimeout,
    URL,
    TextEncoder,
    Uint8Array,
    DataView,
    crypto: globalThis.crypto,
    fetch: async () => ({ ok: false, status: 404, text: async () => "" }),
    chrome,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(BACKGROUND_PATH, "utf8"), context, {
    filename: BACKGROUND_PATH,
  });

  return {
    bg: context.__ChildSafeBackgroundTest,
    chrome,
    tabs,
    sentRuntimeMessages,
    sentTabMessages,
    tabUpdates,
    offscreenCalls,
    tabCaptureCalls,
    onUpdated,
    onRemoved,
    onStorageChanged,
    onMessage,
  };
}

test("manifest.json includes tabCapture and offscreen permissions", () => {
  const raw = fs.readFileSync(MANIFEST_PATH, "utf8");
  const manifest = JSON.parse(raw);
  assert.ok(Array.isArray(manifest.permissions));
  assert.ok(manifest.permissions.includes("tabCapture"));
  assert.ok(manifest.permissions.includes("offscreen"));
  assert.ok(manifest.permissions.includes("declarativeNetRequest"));
  assert.ok(manifest.permissions.includes("webNavigation"));
  assert.ok(manifest.permissions.includes("storage"));
  assert.ok(manifest.permissions.includes("tabs"));
});

test("isEligibleForTabCapture filters YouTube, sensitive hosts, LAN IPs, login paths, and chrome://", () => {
  const { bg } = createBackgroundHarness();
  assert.equal(bg.isEligibleForTabCapture("https://vimeo.com/123456"), true);
  assert.equal(bg.isEligibleForTabCapture("https://animevietsub.zone/phim/x"), true);

  assert.equal(bg.isEligibleForTabCapture("https://www.youtube.com/watch?v=abc"), false);
  assert.equal(bg.isEligibleForTabCapture("https://m.youtube.com/watch?v=abc"), false);
  assert.equal(bg.isEligibleForTabCapture("https://youtu.be/abc"), false);
  assert.equal(bg.isEligibleForTabCapture("https://mail.google.com/"), false);
  assert.equal(bg.isEligibleForTabCapture("https://192.168.1.1/"), false);
  assert.equal(bg.isEligibleForTabCapture("https://example.com/login"), false);
  assert.equal(bg.isEligibleForTabCapture("chrome://settings"), false);
});

test("handleStartTabCapture rejects content-script sender and enforces singleton", async () => {
  const harness = createBackgroundHarness({
    tabs: {
      1: { id: 1, url: "https://vimeo.com/123456" },
      2: { id: 2, url: "https://animevietsub.zone/phim/x" },
    },
    activeTabId: 1,
  });

  const uiSender = { id: "childsafe-ext-id" };
  const contentSender = { id: "childsafe-ext-id", tab: { id: 1 } };

  const rejected = await harness.bg.handleStartTabCapture({ tabId: 1 }, contentSender);
  assert.equal(rejected.ok, false);
  assert.equal(rejected.status, 403);
  assert.equal(harness.tabCaptureCalls.length, 0);

  const first = await harness.bg.handleStartTabCapture({ tabId: 1 }, uiSender);
  assert.equal(first.ok, true);
  assert.equal(first.data.active, true);
  assert.equal(first.data.tabId, 1);

  const startMsg1 = harness.sentRuntimeMessages.find((m) => m.type === "OFFSCREEN_START_CAPTURE");
  assert.ok(startMsg1);
  assert.equal(startMsg1.streamId, "stream-id-1");
  assert.equal(startMsg1.tabId, 1);
  assert.equal(startMsg1.sessionId, first.data.sessionId);
  assert.match(startMsg1.videoId, /^tab_[0-9a-f]{12}$/);
  assert.equal(startMsg1.backendUrl, "https://example--childsafe.modal.run");
  assert.equal(startMsg1.demoAccessCode, "demo123");

  // Starting on tab 2 must stop tab 1 first (singleton PC-W3).
  const second = await harness.bg.handleStartTabCapture({ tabId: 2 }, uiSender);
  assert.equal(second.ok, true);
  assert.equal(second.data.tabId, 2);

  const stopMessages = harness.sentRuntimeMessages.filter((m) => m.type === "OFFSCREEN_STOP_CAPTURE");
  assert.equal(stopMessages.length, 1);
  assert.equal(stopMessages[0].tabId, 1);

  const closeCalls = harness.offscreenCalls.filter((c) => c.action === "close");
  assert.ok(closeCalls.length >= 1);
  assert.equal(harness.bg.getActiveTabCapture().tabId, 2);
});

test("OFFSCREEN_HEARTBEAT stops capture when tab navigates to sensitive URL", async () => {
  const harness = createBackgroundHarness({
    tabs: {
      10: { id: 10, url: "https://vimeo.com/999" },
    },
    activeTabId: 10,
  });

  const uiSender = { id: "childsafe-ext-id" };
  const started = await harness.bg.handleStartTabCapture({ tabId: 10 }, uiSender);
  assert.equal(started.ok, true);

  const okBeat = await harness.bg.handleOffscreenHeartbeat(
    { tabId: 10, sessionId: started.data.sessionId },
    uiSender
  );
  assert.equal(okBeat.ok, true);

  harness.tabs[10].url = "https://mail.google.com/mail/u/0/#inbox";
  const badBeat = await harness.bg.handleOffscreenHeartbeat(
    { tabId: 10, sessionId: started.data.sessionId },
    uiSender
  );
  assert.equal(badBeat.ok, false);
  assert.equal(harness.bg.getActiveTabCapture(), null);
});

test("TAB_CAPTURE_HARD_BLOCK mutes tab, sends APPLY_PLAYER_CURTAIN, and stops capture", async () => {
  const harness = createBackgroundHarness({
    tabs: {
      7: { id: 7, url: "https://vimeo.com/777" },
    },
    activeTabId: 7,
  });

  const uiSender = { id: "childsafe-ext-id" };
  const started = await harness.bg.handleStartTabCapture({ tabId: 7 }, uiSender);
  assert.equal(started.ok, true);

  const blocked = await harness.bg.handleTabCaptureHardBlock(
    {
      tabId: 7,
      sessionId: started.data.sessionId,
      triggeredLabel: "nsfw_explicit",
    },
    uiSender
  );
  assert.equal(blocked.ok, true);
  assert.equal(harness.tabUpdates.length, 1);
  assert.equal(harness.tabUpdates[0].tabId, 7);
  assert.equal(harness.tabUpdates[0].props.muted, true);
  assert.equal(harness.bg.mutedUrlByTab.get(7), "https://vimeo.com/777");

  assert.equal(harness.sentTabMessages.length, 1);
  assert.equal(harness.sentTabMessages[0].tabId, 7);
  assert.equal(harness.sentTabMessages[0].msg.type, "APPLY_PLAYER_CURTAIN");
  assert.equal(harness.sentTabMessages[0].msg.reason, "nsfw_explicit");
  assert.equal(harness.sentTabMessages[0].msg.hostname, "vimeo.com");
  assert.equal(harness.sentTabMessages[0].opts.frameId, 0);
  assert.equal(harness.bg.getActiveTabCapture(), null);
});

test("tabs.onRemoved and tabs.onUpdated (origin change) stop active capture", async () => {
  const harness = createBackgroundHarness({
    tabs: {
      3: { id: 3, url: "https://vimeo.com/111" },
      4: { id: 4, url: "https://animevietsub.zone/phim/a" },
    },
    activeTabId: 3,
  });

  const uiSender = { id: "childsafe-ext-id" };

  // onRemoved
  const s1 = await harness.bg.handleStartTabCapture({ tabId: 3 }, uiSender);
  assert.equal(s1.ok, true);
  harness.onRemoved.emit(3);
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(harness.bg.getActiveTabCapture(), null);

  // onUpdated with origin change
  const s2 = await harness.bg.handleStartTabCapture({ tabId: 4 }, uiSender);
  assert.equal(s2.ok, true);
  harness.onUpdated.emit(4, { url: "https://other-site.example/page" });
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(harness.bg.getActiveTabCapture(), null);
});

test("handleStartTabCapture rolls back activeTabCapture when OFFSCREEN_START_CAPTURE fails", async () => {
  const harness = createBackgroundHarness({
    tabs: {
      11: { id: 11, url: "https://vimeo.com/1111" },
    },
    activeTabId: 11,
    onSendMessage: async (msg) => {
      if (msg.type === "OFFSCREEN_START_CAPTURE") {
        return { ok: false, error: "getUserMedia denied" };
      }
      return { ok: true };
    },
  });

  const res = await harness.bg.handleStartTabCapture({ tabId: 11 }, { id: "childsafe-ext-id" });
  assert.equal(res.ok, false);
  assert.equal(res.error_code, "OFFSCREEN_START_FAILED");
  assert.equal(harness.bg.getActiveTabCapture(), null);
  assert.ok(harness.sentRuntimeMessages.some((m) => m.type === "OFFSCREEN_STOP_CAPTURE"));
  assert.ok(harness.offscreenCalls.some((c) => c.action === "close"));
});

test("storage.onChanged stops active capture when protectionEnabled becomes false", async () => {
  const harness = createBackgroundHarness({
    tabs: {
      12: { id: 12, url: "https://vimeo.com/2222" },
    },
    activeTabId: 12,
  });

  const started = await harness.bg.handleStartTabCapture({ tabId: 12 }, { id: "childsafe-ext-id" });
  assert.equal(started.ok, true);
  assert.equal(harness.bg.getActiveTabCapture().tabId, 12);

  harness.onStorageChanged.emit({ protectionEnabled: { oldValue: true, newValue: false } }, "local");
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(harness.bg.getActiveTabCapture(), null);
});

test("GET_TAB_CAPTURE_STATUS rejects content-script sender (sender.tab)", async () => {
  const harness = createBackgroundHarness({
    tabs: {
      13: { id: 13, url: "https://vimeo.com/3333" },
    },
    activeTabId: 13,
  });

  const resp = await new Promise((resolve) => {
    harness.onMessage.emit(
      { type: "GET_TAB_CAPTURE_STATUS", tabId: 13 },
      { id: "childsafe-ext-id", tab: { id: 13 } },
      resolve
    );
  });
  assert.equal(resp.ok, false);
  assert.equal(resp.status, 403);
  assert.equal(resp.error_code, "INVALID_SENDER");
});

test("tabs.onUpdated does not unmute curtained tab on #hash change, but unmutes on path/origin change (FIX #7)", async () => {
  const harness = createBackgroundHarness({
    tabs: {
      20: { id: 20, url: "https://vimeo.com/2000#t=0" },
    },
    activeTabId: 20,
  });

  const uiSender = { id: "childsafe-ext-id" };
  const started = await harness.bg.handleStartTabCapture({ tabId: 20 }, uiSender);
  assert.equal(started.ok, true);

  const blocked = await harness.bg.handleTabCaptureHardBlock(
    {
      tabId: 20,
      sessionId: started.data.sessionId,
      triggeredLabel: "nsfw_explicit",
    },
    uiSender
  );
  assert.equal(blocked.ok, true);
  assert.equal(harness.bg.mutedUrlByTab.get(20), "https://vimeo.com/2000");

  // Hash-only navigation must keep tab muted.
  harness.onUpdated.emit(20, { url: "https://vimeo.com/2000#t=10" });
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(harness.tabUpdates.filter((u) => u.props.muted === false).length, 0);
  assert.equal(harness.bg.mutedUrlByTab.get(20), "https://vimeo.com/2000");

  // Path change must unmute tab.
  harness.onUpdated.emit(20, { url: "https://vimeo.com/2001" });
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(harness.tabUpdates.filter((u) => u.props.muted === false).length, 1);
  assert.equal(harness.bg.mutedUrlByTab.has(20), false);
});
