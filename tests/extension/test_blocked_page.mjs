import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const BLOCKED_JS_PATH = path.join(REPO_ROOT, "extension", "blocked.js");
const BACKGROUND_JS_PATH = path.join(REPO_ROOT, "extension", "background.js");
const GUARD_CORE_PATH = path.join(REPO_ROOT, "extension", "shared", "guard_core.js");
const ADULT_GUARD_PATH = path.join(REPO_ROOT, "extension", "adult_dom_guard.js");

function loadBlockedPage(search = "", historyLength = 1) {
  const elements = {
    "blocked-domain": { textContent: "" },
    "blocked-category": { textContent: "" },
    "btn-back": {
      listeners: {},
      addEventListener(name, fn) {
        this.listeners[name] = fn;
      },
    },
    "btn-home": {
      textContent: "",
      listeners: {},
      addEventListener(name, fn) {
        this.listeners[name] = fn;
      },
    },
  };
  const historyCalls = [];
  const replaceCalls = [];
  const context = {
    URLSearchParams,
    window: {
      location: {
        search,
        replace(url) {
          replaceCalls.push(url);
        },
        assign(url) {
          replaceCalls.push(url);
        },
      },
      history: {
        length: historyLength,
        go(delta) {
          historyCalls.push(delta);
        },
        back() {
          historyCalls.push(-1);
        },
      },
    },
    document: {
      readyState: "complete",
      getElementById: (id) => elements[id] || null,
      addEventListener: () => {},
    },
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  const code = fs.readFileSync(BLOCKED_JS_PATH, "utf8");
  vm.runInContext(code, context, { filename: BLOCKED_JS_PATH });
  return {
    api: context.__ChildSafeBlockedPageTest,
    elements,
    historyCalls,
    replaceCalls,
  };
}

test("blocked.js uses YouTube home only for YouTube blocks and default SafeSearch otherwise", () => {
  const yt = loadBlockedPage("?domain=www.youtube.com&category=adult_visual", 3);
  assert.equal(yt.elements["btn-home"].textContent, "Quay về Trang chủ YouTube");
  yt.elements["btn-home"].listeners.click();
  assert.deepEqual(yt.replaceCalls, ["https://www.youtube.com/"]);

  const xam = loadBlockedPage("?domain=xamvn.help&category=adult_visual", 4);
  assert.equal(xam.elements["btn-home"].textContent, "Quay về Trang chủ Tìm kiếm");
  xam.elements["btn-home"].listeners.click();
  assert.deepEqual(xam.replaceCalls, ["https://www.google.com/?safe=active"]);

  assert.equal(xam.api.isYouTubeBlock("youtu.be", "unsafe"), true);
  assert.equal(xam.api.isYouTubeBlock("notyoutube.com", "adult_visual"), false);
  assert.equal(xam.api.isYouTubeBlock("example.com", "youtube_age_restricted"), true);
});

test("blocked.js Back button skips blocked entry via history.go(-2) or replaces to safe home", () => {
  const withHistory = loadBlockedPage("?domain=xamvn.help&category=adult_visual", 4);
  withHistory.elements["btn-back"].listeners.click();
  assert.deepEqual(withHistory.historyCalls, [-2]);

  const shallow = loadBlockedPage("?domain=xamvn.help&category=adult_visual", 2);
  shallow.elements["btn-back"].listeners.click();
  assert.deepEqual(shallow.historyCalls, []);
  assert.deepEqual(shallow.replaceCalls, ["https://www.google.com/?safe=active"]);
});

function loadBackgroundForDnr(initialStorage = {}, initialDynamicRules = []) {
  const storageData = {
    backendUrl: "http://127.0.0.1:8000",
    protectionEnabled: true,
    visualLayer4Enabled: true,
    visualHostCache: {},
    visualSafeHostCache: {},
    ...initialStorage,
  };
  let dynamicRules = initialDynamicRules.map((r) => ({ ...r }));
  const onStorageChanged = [];
  const updateDynamicRulesCalls = [];

  const makeEvent = (list = []) => ({
    addListener(fn) {
      list.push(fn);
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
      onMessage: makeEvent(),
      onStartup: makeEvent(),
      onInstalled: makeEvent(),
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
      onChanged: makeEvent(onStorageChanged),
    },
    declarativeNetRequest: {
      async getEnabledRulesets() {
        return ["childsafe_static_blocklist", "childsafe_safesearch"];
      },
      async updateEnabledRulesets() {},
      async getDynamicRules() {
        return dynamicRules.map((r) => ({ ...r }));
      },
      async updateDynamicRules({ removeRuleIds = [], addRules = [] } = {}) {
        updateDynamicRulesCalls.push({ removeRuleIds, addRules });
        const removeSet = new Set(removeRuleIds);
        dynamicRules = dynamicRules.filter((r) => !removeSet.has(r.id));
        dynamicRules.push(...addRules.map((r) => ({ ...r })));
      },
    },
    webNavigation: {
      onCommitted: makeEvent(),
      onCreatedNavigationTarget: makeEvent(),
    },
    tabs: {
      onActivated: makeEvent(),
      onUpdated: makeEvent(),
      onRemoved: makeEvent(),
      async get() {
        return null;
      },
      async update() {},
      async sendMessage() {
        return { ok: true };
      },
    },
    windows: {
      WINDOW_ID_NONE: -1,
      onFocusChanged: makeEvent(),
    },
  };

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
    fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  const code = fs.readFileSync(BACKGROUND_JS_PATH, "utf8");
  vm.runInContext(code, context, { filename: BACKGROUND_JS_PATH });

  return {
    bg: context.__ChildSafeBackgroundTest,
    storageData,
    getDynamicRules: () => dynamicRules,
    updateDynamicRulesCalls,
    emitStorageChanged: (changes, areaName = "local") => {
      for (const fn of onStorageChanged) fn(changes, areaName);
    },
  };
}

const flushMicrotasks = () => new Promise((resolve) => setTimeout(resolve, 10));

test("syncVisualHostDynamicDnrRules emits valid redirect rules only for unexpired valid hosts", async () => {
  const future = Date.now() + 60_000;
  const past = Date.now() - 1_000;
  const env = loadBackgroundForDnr(
    {
      protectionEnabled: true,
      visualLayer4Enabled: true,
      visualHostCache: {
        "xamvn.help": future,
        "expired.example": past,
        "bad host/path": future,
      },
    },
    [
      { id: 123, priority: 1, action: { type: "block" }, condition: { urlFilter: "||external.example^" } },
    ]
  );

  assert.equal(env.bg.VISUAL_DNR_RULE_ID_START, 50000);
  assert.equal(env.bg.VISUAL_DNR_RULE_ID_MAX, 50499);

  await env.bg.syncVisualHostCacheFromStorage();
  await env.bg.syncVisualHostDynamicDnrRules();

  const rules = env.getDynamicRules();
  const external = rules.filter((r) => r.id === 123);
  const managed = rules.filter(
    (r) => r.id >= env.bg.VISUAL_DNR_RULE_ID_START && r.id <= env.bg.VISUAL_DNR_RULE_ID_MAX
  );

  assert.equal(external.length, 1);
  assert.equal(managed.length, 1);
  assert.deepEqual(JSON.parse(JSON.stringify(managed[0])), {
    id: 50000,
    priority: 1,
    action: {
      type: "redirect",
      redirect: {
        extensionPath: "/blocked.html?domain=xamvn.help&category=adult_visual",
      },
    },
    condition: {
      urlFilter: "||xamvn.help^",
      resourceTypes: ["main_frame"],
    },
  });
});

test("syncVisualHostDynamicDnrRules clears only [50000, 50499] when disabled or cache cleared", async () => {
  const future = Date.now() + 60_000;
  const externalRule = {
    id: 123,
    priority: 1,
    action: { type: "block" },
    condition: { urlFilter: "||keep-me.example^" },
  };

  // 1) protectionEnabled === false removes managed IDs, keeps id: 123
  {
    const env = loadBackgroundForDnr(
      {
        protectionEnabled: true,
        visualLayer4Enabled: true,
        visualHostCache: { "xamvn.help": future },
      },
      [externalRule]
    );
    await env.bg.syncVisualHostCacheFromStorage();
    assert.equal(env.getDynamicRules().length, 2);

    env.emitStorageChanged({ protectionEnabled: { oldValue: true, newValue: false } });
    await flushMicrotasks();

    assert.deepEqual(env.getDynamicRules(), [externalRule]);
  }

  // 2) visualLayer4Enabled === false removes managed IDs, keeps id: 123
  {
    const env = loadBackgroundForDnr(
      {
        protectionEnabled: true,
        visualLayer4Enabled: true,
        visualHostCache: { "xamvn.help": future },
      },
      [externalRule]
    );
    await env.bg.syncVisualHostCacheFromStorage();
    assert.equal(env.getDynamicRules().length, 2);

    env.emitStorageChanged({ visualLayer4Enabled: { oldValue: true, newValue: false } });
    await flushMicrotasks();

    assert.deepEqual(env.getDynamicRules(), [externalRule]);
  }

  // 3) Clearing visualHostCache removes managed IDs, keeps id: 123
  {
    const env = loadBackgroundForDnr(
      {
        protectionEnabled: true,
        visualLayer4Enabled: true,
        visualHostCache: { "xamvn.help": future },
      },
      [externalRule]
    );
    await env.bg.syncVisualHostCacheFromStorage();
    assert.equal(env.getDynamicRules().length, 2);

    env.emitStorageChanged({ visualHostCache: { oldValue: { "xamvn.help": future }, newValue: undefined } });
    await flushMicrotasks();

    assert.deepEqual(env.getDynamicRules(), [externalRule]);
  }
});

test("re-running syncVisualHostDynamicDnrRules replaces only IDs in [50000, 50499]", async () => {
  const future = Date.now() + 60_000;
  const externalRule = {
    id: 123,
    priority: 1,
    action: { type: "block" },
    condition: { urlFilter: "||keep-me.example^" },
  };
  const staleManagedRule = {
    id: 50499,
    priority: 1,
    action: { type: "redirect", redirect: { extensionPath: "/blocked.html?domain=old.example&category=adult_visual" } },
    condition: { urlFilter: "||old.example^", resourceTypes: ["main_frame"] },
  };

  const env = loadBackgroundForDnr(
    {
      protectionEnabled: true,
      visualLayer4Enabled: true,
      visualHostCache: { "first.example": future },
    },
    [externalRule, staleManagedRule]
  );

  await env.bg.syncVisualHostCacheFromStorage();
  assert.deepEqual(
    env.getDynamicRules().map((r) => r.id).sort((a, b) => a - b),
    [123, 50000]
  );

  await env.bg.persistVisualBlockedHost("second.example");
  const rules = env.getDynamicRules();
  assert.deepEqual(
    rules.map((r) => r.id).sort((a, b) => a - b),
    [123, 50000, 50001]
  );
  assert.deepEqual(
    rules.filter((r) => r.id >= 50000).map((r) => r.condition.urlFilter).sort(),
    ["||first.example^", "||second.example^"]
  );
  assert.deepEqual(rules.find((r) => r.id === 123), externalRule);
});

test("syncVisualHostDynamicDnrRules serializes concurrent calls, handles throws, caps at 500, and skips unsafe hosts", async () => {
  const future = Date.now() + 60_000;
  const cache = {
    localhost: future,
    "127.0.0.1": future,
    "192.168.1.1": future,
    "foo.local": future,
    ".example.com": future,
    "a..b": future,
    "google.com": future,
  };
  for (let i = 0; i < 520; i++) {
    cache[`adult-${i}.example`] = future + i;
  }

  const env = loadBackgroundForDnr({
    protectionEnabled: true,
    visualLayer4Enabled: true,
    visualHostCache: cache,
  });

  await env.bg.syncVisualHostCacheFromStorage({ syncDnr: false });

  // Concurrent calls serialize cleanly without duplicate IDs
  await Promise.all([
    env.bg.syncVisualHostDynamicDnrRules(),
    env.bg.syncVisualHostDynamicDnrRules(),
    env.bg.syncVisualHostDynamicDnrRules(),
  ]);

  const rules = env.getDynamicRules();
  assert.equal(rules.length, 500);
  const ids = rules.map((r) => r.id);
  assert.equal(new Set(ids).size, 500);
  assert.equal(Math.min(...ids), 50000);
  assert.equal(Math.max(...ids), 50499);
  for (const badHost of [
    "localhost",
    "127.0.0.1",
    "192.168.1.1",
    "foo.local",
    ".example.com",
    "a..b",
    "google.com",
  ]) {
    assert.equal(
      rules.some((r) => r.condition.urlFilter === `||${badHost}^`),
      false,
      `Expected ${badHost} to be excluded from dynamic DNR rules`
    );
  }

  // Simulate transient DNR throw inside a fresh env and ensure subsequent sync succeeds
  const throwingEnv = loadBackgroundForDnr({
    protectionEnabled: true,
    visualLayer4Enabled: true,
    visualHostCache: { "retry.example": future },
  });
  let throwOnce = true;
  const origUpdate = throwingEnv.bg.syncVisualHostDynamicDnrRules;
  assert.equal(typeof origUpdate, "function");

  const code = fs.readFileSync(BACKGROUND_JS_PATH, "utf8");
  let storedDynamicRules = [];
  const makeEvent = () => ({ addListener() {} });
  const chromeWithThrow = {
    runtime: { id: "t", lastError: null, getURL: (p) => p, onMessage: makeEvent(), onStartup: makeEvent(), onInstalled: makeEvent() },
    storage: {
      local: {
        async get(d) {
          return {
            backendUrl: "http://127.0.0.1:8000",
            protectionEnabled: true,
            visualLayer4Enabled: true,
            visualHostCache: { "retry.example": future },
            visualSafeHostCache: {},
            ...(typeof d === "object" ? {} : {}),
          };
        },
        async set() {},
        async remove() {},
      },
      session: { async get() { return {}; }, async set() {} },
      onChanged: makeEvent(),
    },
    declarativeNetRequest: {
      async getEnabledRulesets() { return []; },
      async updateEnabledRulesets() {},
      async getDynamicRules() { return storedDynamicRules.map((r) => ({ ...r })); },
      async updateDynamicRules({ removeRuleIds = [], addRules = [] } = {}) {
        if (throwOnce) {
          throwOnce = false;
          throw new Error("Quota exceeded");
        }
        const rem = new Set(removeRuleIds);
        storedDynamicRules = storedDynamicRules.filter((r) => !rem.has(r.id));
        storedDynamicRules.push(...addRules.map((r) => ({ ...r })));
      },
    },
    webNavigation: { onCommitted: makeEvent(), onCreatedNavigationTarget: makeEvent() },
    tabs: { onActivated: makeEvent(), onUpdated: makeEvent(), onRemoved: makeEvent(), async get() { return null; }, async update() {}, async sendMessage() { return { ok: true }; } },
    windows: { WINDOW_ID_NONE: -1, onFocusChanged: makeEvent() },
  };
  const ctx = {
    chrome: chromeWithThrow,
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
    crypto: { randomUUID: () => "00000000-0000-4000-8000-000000000000" },
    fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
    globalThis: null,
  };
  ctx.globalThis = ctx;
  vm.createContext(ctx);
  vm.runInContext(code, ctx, { filename: BACKGROUND_JS_PATH });
  await ctx.__ChildSafeBackgroundTest.syncVisualHostCacheFromStorage({ syncDnr: false });
  await ctx.__ChildSafeBackgroundTest.syncVisualHostDynamicDnrRules(); // throws & caught
  await ctx.__ChildSafeBackgroundTest.syncVisualHostDynamicDnrRules(); // recovers cleanly
  assert.equal(storedDynamicRules.length, 1);
  assert.equal(storedDynamicRules[0].condition.urlFilter, "||retry.example^");
});

function loadAdultGuardForBfcache({ visualAction = "ALLOW", initialProtection = true } = {}) {
  let protectionEnabled = initialProtection;
  const styles = new Map();
  const docStyle = { visibility: "visible" };
  const sentMessages = [];
  const winListeners = new Map();

  const fakeHead = {
    appendChild(el) {
      el.parentNode = fakeHead;
      el.remove = () => styles.delete(el.id);
      styles.set(el.id, el);
    },
    removeChild(el) {
      styles.delete(el.id);
    },
  };

  const fakeDoc = {
    readyState: "complete",
    title: "Ordinary Page",
    visibilityState: "visible",
    head: fakeHead,
    documentElement: { style: docStyle },
    getElementById: (id) => styles.get(id) || null,
    createElement: () => ({ id: "", textContent: "", parentNode: null, remove() {} }),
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
    addEventListener: () => {},
  };

  const fakeWin = {
    location: {
      protocol: "https:",
      hostname: "unknown-site.example",
      pathname: "/watch",
      hash: "",
      href: "https://unknown-site.example/watch",
    },
    innerWidth: 1280,
    innerHeight: 720,
    addEventListener(name, fn) {
      winListeners.set(name, fn);
    },
    removeEventListener(name) {
      winListeners.delete(name);
    },
  };
  fakeWin.top = fakeWin;

  const context = {
    console,
    setTimeout,
    clearTimeout,
    URL,
    TextEncoder,
    Uint8Array,
    DataView,
    MutationObserver: undefined,
    window: fakeWin,
    document: fakeDoc,
    chrome: {
      runtime: {
        lastError: null,
        sendMessage(msg, cb) {
          sentMessages.push(msg);
          if (msg.type === "ESCALATE_VISUAL_SCAN" && typeof cb === "function") {
            cb({ ok: true, data: { action: visualAction } });
          } else if (typeof cb === "function") {
            cb({ ok: true, data: {} });
          }
        },
      },
      storage: {
        local: {
          get(_defaults, cb) {
            cb({
              protectionEnabled,
              visualLayer4Enabled: true,
              visualSafeHostCache: {},
            });
          },
        },
      },
    },
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(GUARD_CORE_PATH, "utf8"), context, { filename: GUARD_CORE_PATH });
  vm.runInContext(fs.readFileSync(ADULT_GUARD_PATH, "utf8"), context, { filename: ADULT_GUARD_PATH });

  return {
    styles,
    docStyle,
    sentMessages,
    setProtectionEnabled: (val) => {
      protectionEnabled = val;
    },
    firePageshow: (persisted = true) => {
      const handler = winListeners.get("pageshow");
      assert.equal(typeof handler, "function", "Expected pageshow listener to be registered");
      handler({ persisted });
    },
  };
}

test("adult_dom_guard pageshow bfcache leaves clean sites unblurred and re-blocks Layer-4 HARD_BLOCK only when enabled", () => {
  // 1) Clean site restored from bfcache must NOT stay blurred
  {
    const env = loadAdultGuardForBfcache({ visualAction: "ALLOW", initialProtection: true });
    assert.equal(env.styles.has("childsafe-prepaint-blur"), false);
    env.firePageshow(true);
    assert.equal(env.styles.has("childsafe-prepaint-blur"), false);
    assert.equal(env.docStyle.visibility, "visible");
    assert.equal(env.sentMessages.filter((m) => m.type === "BLOCK_ADULT_PAGE").length, 0);
  }

  // 2) Layer-4 HARD_BLOCK site re-blocks with adult_visual when enabled, unblocks when disabled
  {
    const env = loadAdultGuardForBfcache({ visualAction: "HARD_BLOCK", initialProtection: true });
    env.firePageshow(true);
    const blocks = env.sentMessages.filter((m) => m.type === "BLOCK_ADULT_PAGE");
    assert.equal(blocks.length, 1);
    assert.equal(blocks[0].category, "adult_visual");
    assert.equal(env.styles.has("childsafe-prepaint-blur"), true);
    assert.equal(env.docStyle.visibility, "hidden");

    // User turns protectionEnabled OFF, then bfcache restores page again
    env.setProtectionEnabled(false);
    env.firePageshow(true);
    assert.equal(env.sentMessages.filter((m) => m.type === "BLOCK_ADULT_PAGE").length, 1);
    assert.equal(env.styles.has("childsafe-prepaint-blur"), false);
    assert.equal(env.docStyle.visibility, "");
  }
});

test("adult_dom_guard PREPAINT_BLUR_CSS only blurs img and picture, not video or iframe", () => {
  const env = loadAdultGuardForBfcache({ visualAction: "ALLOW", initialProtection: true });
  const src = fs.readFileSync(ADULT_GUARD_PATH, "utf8");
  const match = src.match(/style\.textContent\s*=\s*"([^"]+)"/);
  assert.ok(match, "Expected prepaint blur style.textContent assignment");
  const selectorPart = match[1].split("{")[0];
  assert.match(selectorPart, /\bimg\b/);
  assert.match(selectorPart, /\bpicture\b/);
  assert.doesNotMatch(selectorPart, /\bvideo\b/);
  assert.doesNotMatch(selectorPart, /\biframe\b/);
  assert.equal(env.styles.has("childsafe-prepaint-blur"), false);
});
