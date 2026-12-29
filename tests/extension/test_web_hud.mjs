import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const POPUP_HTML_PATH = path.join(REPO_ROOT, "extension", "popup.html");
const MANIFEST_PATH = path.join(REPO_ROOT, "extension", "manifest.json");
const WEB_HUD_PATH = path.join(REPO_ROOT, "extension", "ui", "web_hud.js");
const BACKGROUND_PATH = path.join(REPO_ROOT, "extension", "background.js");

const EXT_ID = "childsafe-test-ext-id";

function createMockNode(tagName, shadowCalls) {
  const attrs = new Map();
  const listeners = new Map();
  const node = {
    tagName: String(tagName).toUpperCase(),
    id: "",
    className: "",
    type: "",
    textContent: "",
    style: {},
    parentNode: null,
    children: [],
    shadowRootMock: null,
    get isConnected() {
      let cur = this;
      while (cur.parentNode) cur = cur.parentNode;
      return cur.__isRoot === true;
    },
    get firstChild() {
      return this.children.length > 0 ? this.children[0] : null;
    },
    appendChild(child) {
      if (child.parentNode && typeof child.parentNode.removeChild === "function") {
        child.parentNode.removeChild(child);
      }
      child.parentNode = this;
      this.children.push(child);
      return child;
    },
    removeChild(child) {
      const idx = this.children.indexOf(child);
      if (idx !== -1) {
        this.children.splice(idx, 1);
        child.parentNode = null;
      }
      return child;
    },
    setAttribute(k, v) {
      attrs.set(k, String(v));
    },
    getAttribute(k) {
      return attrs.has(k) ? attrs.get(k) : null;
    },
    addEventListener(event, fn) {
      const arr = listeners.get(event) || [];
      arr.push(fn);
      listeners.set(event, arr);
    },
    click() {
      const arr = listeners.get("click") || [];
      for (const fn of arr) fn({ type: "click", target: this });
    },
    attachShadow(opts) {
      if (shadowCalls) shadowCalls.push(opts);
      const root = createMockNode("#shadow-root", shadowCalls);
      root.__isRoot = true;
      this.shadowRootMock = root;
      return root;
    },
  };
  return node;
}

function collectText(node) {
  if (!node) return "";
  let out = node.textContent || "";
  for (const child of node.children || []) {
    out += " " + collectText(child);
  }
  return out;
}

function findByClass(node, cls) {
  if (!node) return null;
  if (typeof node.className === "string" && node.className.split(/\s+/).includes(cls)) {
    return node;
  }
  for (const child of node.children || []) {
    const found = findByClass(child, cls);
    if (found) return found;
  }
  return null;
}

function findAllByClass(node, cls) {
  const out = [];
  if (!node) return out;
  if (typeof node.className === "string" && node.className.split(/\s+/).includes(cls)) {
    out.push(node);
  }
  for (const child of node.children || []) {
    out.push(...findAllByClass(child, cls));
  }
  return out;
}

function findByTag(node, tagName) {
  const results = [];
  if (!node) return results;
  if (node.tagName === tagName.toUpperCase()) results.push(node);
  for (const child of node.children || []) {
    results.push(...findByTag(child, tagName));
  }
  return results;
}

function loadWebHud({
  hostname = "example.com",
  initialEnabled = false,
  lastTelemetry = null,
} = {}) {
  const code = fs.readFileSync(WEB_HUD_PATH, "utf8");
  const shadowCalls = [];
  const sentRuntimeMessages = [];
  const docEl = createMockNode("HTML", shadowCalls);
  docEl.__isRoot = true;
  const body = createMockNode("BODY", shadowCalls);
  docEl.appendChild(body);

  const storageListeners = [];
  const messageListeners = [];

  const mockDoc = {
    documentElement: docEl,
    body,
    createElement: (tag) => createMockNode(tag, shadowCalls),
    getElementById: (id) => {
      const scan = (n) => {
        if (n.id === id) return n;
        for (const c of n.children || []) {
          const hit = scan(c);
          if (hit) return hit;
        }
        return null;
      };
      return scan(docEl);
    },
  };

  const mockChrome = {
    storage: {
      local: {
        get: (keys, cb) => {
          cb({ demoHudEnabled: initialEnabled });
        },
      },
      onChanged: {
        addListener: (fn) => storageListeners.push(fn),
      },
    },
    runtime: {
      id: EXT_ID,
      lastError: null,
      sendMessage: (msg, cb) => {
        sentRuntimeMessages.push(msg);
        if (typeof cb === "function") {
          if (msg && msg.type === "GET_WEB_HUD_LAST") {
            cb({ ok: true, data: lastTelemetry });
          } else {
            cb({ ok: true });
          }
        }
      },
      onMessage: {
        addListener: (fn) => messageListeners.push(fn),
      },
    },
  };

  const sandbox = {
    console,
    location: { hostname, href: `https://${hostname}/` },
    document: mockDoc,
    chrome: mockChrome,
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(code, sandbox, { filename: "ui/web_hud.js" });

  return {
    hooks: sandbox.__ChildSafeWebHudTest,
    shadowCalls,
    sentRuntimeMessages,
    emitStorageChange: (changes, area = "local") => {
      for (const fn of storageListeners) fn(changes, area);
    },
    emitMessage: (msg, sender = { id: EXT_ID }) => {
      for (const fn of messageListeners) fn(msg, sender, () => {});
    },
  };
}

function loadBackgroundHarness({ initialDemoHud = false, rejectSend = false } = {}) {
  const code = fs.readFileSync(BACKGROUND_PATH, "utf8");
  const sentMessages = [];
  const storageListeners = [];
  const messageListeners = [];

  const mockChrome = {
    runtime: {
      id: EXT_ID,
      onStartup: { addListener: () => {} },
      onInstalled: { addListener: () => {} },
      onMessage: { addListener: (fn) => messageListeners.push(fn) },
    },
    storage: {
      local: {
        get: async (defaults) => ({ ...defaults, demoHudEnabled: initialDemoHud }),
        set: async () => {},
        remove: async () => {},
      },
      session: {
        get: async () => ({}),
        set: async () => {},
        remove: async () => {},
      },
      onChanged: {
        addListener: (fn) => storageListeners.push(fn),
      },
    },
    tabs: {
      onRemoved: { addListener: () => {} },
      onUpdated: { addListener: () => {} },
      onActivated: { addListener: () => {} },
      sendMessage: (tabId, message, options) => {
        sentMessages.push({ tabId, message, options });
        return rejectSend
          ? Promise.reject(new Error("Receiving end does not exist"))
          : Promise.resolve();
      },
    },
    webNavigation: {
      onCommitted: { addListener: () => {} },
      onBeforeNavigate: { addListener: () => {} },
      onCreatedNavigationTarget: { addListener: () => {} },
    },
    declarativeNetRequest: {
      updateEnabledRulesets: async () => {},
      getEnabledRulesets: async () => [],
      updateDynamicRules: async () => {},
      getDynamicRules: async () => [],
    },
  };

  const sandbox = {
    console,
    URL,
    TextEncoder,
    Uint8Array,
    ArrayBuffer,
    Map,
    Set,
    Date,
    Math,
    Promise,
    setTimeout,
    clearTimeout,
    chrome: mockChrome,
    fetch: async () => ({ ok: false, status: 503, json: async () => null }),
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(code, sandbox, { filename: "extension/background.js" });

  return {
    bg: sandbox.__ChildSafeBackgroundTest,
    sentMessages,
    emitStorageChange: (changes, area = "local") => {
      for (const fn of storageListeners) fn(changes, area);
    },
    sendRuntimeMessage: (msg, sender) =>
      new Promise((resolve) => {
        for (const fn of messageListeners) {
          fn(msg, sender, (resp) => resolve(resp));
        }
      }),
  };
}

test("popup.html contains unchecked #toggle-demo-hud toggle", () => {
  const html = fs.readFileSync(POPUP_HTML_PATH, "utf8");
  const match = html.match(/<input[^>]*id="toggle-demo-hud"[^>]*>/i);
  assert.ok(match, "Expected #toggle-demo-hud input in popup.html");
  assert.ok(!/\bchecked\b/i.test(match[0]), "#toggle-demo-hud must be unchecked by default");
  assert.match(html, /for="toggle-demo-hud"[^>]*>Hiện bảng thông số \(HUD\)</);
});

test("manifest.json registers ui/web_hud.js with all_frames: false", () => {
  const manifest = JSON.parse(fs.readFileSync(MANIFEST_PATH, "utf8"));
  const entry = (manifest.content_scripts || []).find(
    (cs) => Array.isArray(cs.js) && cs.js.includes("ui/web_hud.js")
  );
  assert.ok(entry, "Expected ui/web_hud.js content script entry");
  assert.equal(entry.run_at, "document_idle");
  assert.equal(entry.all_frames, false);
  assert.deepEqual(entry.matches, ["http://*/*", "https://*/*"]);
});

test("web_hud.js never uses innerHTML", () => {
  const code = fs.readFileSync(WEB_HUD_PATH, "utf8");
  assert.ok(!/\.innerHTML\b/.test(code), "web_hud.js must not use innerHTML");
  assert.ok(!/\.outerHTML\b/.test(code), "web_hud.js must not use outerHTML");
  assert.ok(!/insertAdjacentHTML\b/.test(code), "web_hud.js must not use insertAdjacentHTML");
});

test("web_hud.js stays unmounted when OFF, uses closed Shadow DOM, and toggles via storage.onChanged", () => {
  const { hooks, shadowCalls, emitStorageChange } = loadWebHud({
    hostname: "news.example.com",
    initialEnabled: false,
  });

  assert.equal(hooks.isVisible(), false);
  assert.equal(hooks.getHost(), null);
  assert.equal(shadowCalls.length, 0);

  emitStorageChange({ demoHudEnabled: { oldValue: false, newValue: true } }, "local");
  assert.equal(hooks.isVisible(), true);
  assert.equal(shadowCalls.length, 1);
  assert.equal(shadowCalls[0].mode, "closed");
  const root = hooks.getShadowRoot();
  assert.ok(root, "Expected Shadow DOM root to be created");
  assert.match(collectText(root), /Chờ dữ liệu kiểm tra\.\.\./);

  emitStorageChange({ demoHudEnabled: { oldValue: true, newValue: false } }, "local");
  assert.equal(hooks.isVisible(), false);
  assert.equal(hooks.getHost(), null);
});

test("web_hud.js skips youtube.com, www.youtube.com, and trailing-dot FQDNs", () => {
  for (const host of ["youtube.com", "www.youtube.com", "m.youtube.com", "www.youtube.com."]) {
    const { hooks, emitStorageChange, emitMessage } = loadWebHud({
      hostname: host,
      initialEnabled: true,
    });
    assert.equal(hooks.isVisible(), false, `Must skip ${host}`);
    emitStorageChange({ demoHudEnabled: { newValue: true } }, "local");
    emitMessage({
      type: "CHILDSAFE_WEB_HUD_UPDATE",
      payload: { stream: "visual_frame", action: "ALLOW", host },
    });
    assert.equal(hooks.isVisible(), false, `Must stay unmounted on ${host}`);
  }
});

test("web_hud.js rejects spoofed senders (wrong id or sender.tab present)", () => {
  const { hooks, emitMessage } = loadWebHud({
    hostname: "forum.example.com",
    initialEnabled: true,
  });

  emitMessage(
    {
      type: "CHILDSAFE_WEB_HUD_UPDATE",
      payload: { stream: "spoof_id", action: "HARD_BLOCK", host: "evil.test" },
    },
    { id: "wrong-extension-id" }
  );
  assert.equal(hooks.getLastPayload(), null);

  emitMessage(
    {
      type: "CHILDSAFE_WEB_HUD_UPDATE",
      payload: { stream: "spoof_tab", action: "HARD_BLOCK", host: "evil.test" },
    },
    { id: EXT_ID, tab: { id: 99 } }
  );
  assert.equal(hooks.getLastPayload(), null);
});

test("web_hud.js renders telemetry, prevents XSS, and close button holds until re-toggled", () => {
  const { hooks, emitMessage, emitStorageChange } = loadWebHud({
    hostname: "forum.example.com",
    initialEnabled: true,
  });

  const xssPayload = `<img src=x onerror=alert(1)>`;
  emitMessage({
    type: "CHILDSAFE_WEB_HUD_UPDATE",
    payload: {
      stream: "visual_frame",
      action: "HARD_BLOCK",
      host: xssPayload,
      latency_ms: 42.6,
      cache_hit: true,
      source_mode: "static_tiles",
      probs: { nsfw: 0.91234, violence: 0.1 },
      detail: `reason=${xssPayload}`,
    },
  });

  assert.equal(hooks.isVisible(), true);
  const root = hooks.getShadowRoot();
  const txt = collectText(root);

  assert.match(txt, /visual_frame/);
  assert.match(txt, /HARD_BLOCK/);
  assert.ok(txt.includes(xssPayload), "Expected raw XSS string to appear as plain text");
  assert.match(txt, /43 ms/);
  assert.match(txt, /true/);
  assert.match(txt, /static_tiles/);
  assert.match(txt, /0\.912/);
  assert.match(txt, /0\.100/);
  assert.equal(findByTag(root, "IMG").length, 0);

  const dot = findByClass(root, "cs-hud-dot");
  assert.ok(dot && dot.className.includes("cs-dot-red"));

  // Close button hides temporarily and stays hidden on subsequent messages
  const closeBtn = findByClass(root, "cs-hud-close");
  assert.ok(closeBtn, "Expected close button");
  closeBtn.click();
  assert.equal(hooks.isVisible(), false);

  emitMessage({
    type: "CHILDSAFE_WEB_HUD_UPDATE",
    payload: { stream: "forum_text", action: "BLUR", host: "forum.example.com" },
  });
  assert.equal(hooks.isVisible(), false);

  // Toggling OFF -> ON re-mounts with the latest payload
  emitStorageChange({ demoHudEnabled: { oldValue: true, newValue: false } }, "local");
  emitStorageChange({ demoHudEnabled: { oldValue: false, newValue: true } }, "local");
  assert.equal(hooks.isVisible(), true);
  assert.match(collectText(hooks.getShadowRoot()), /forum_text/);
});

test("web_hud.js rejects array probs, filters dangerous keys, caps at 8 rows, handles null-proto", () => {
  const { hooks, emitMessage } = loadWebHud({
    hostname: "safe.example.com",
    initialEnabled: true,
  });

  // Array probs must not render .cs-hud-probs
  emitMessage({
    type: "CHILDSAFE_WEB_HUD_UPDATE",
    payload: { stream: "forum_text", action: "ALLOW", host: "safe.example.com", probs: [0.1, 0.9] },
  });
  assert.equal(findByClass(hooks.getShadowRoot(), "cs-hud-probs"), null);

  // Null-prototype object with dangerous keys and > 8 valid keys
  const nullProto = Object.create(null);
  nullProto.nestedObj = Object.create(null);
  Object.defineProperty(nullProto, "__proto__", { value: 1, enumerable: true });
  Object.defineProperty(nullProto, "constructor", { value: 2, enumerable: true });
  Object.defineProperty(nullProto, "prototype", { value: 3, enumerable: true });
  for (let i = 0; i < 10; i++) {
    nullProto[`score_${i}`] = i / 10;
  }

  emitMessage({
    type: "CHILDSAFE_WEB_HUD_UPDATE",
    payload: {
      stream: "av_chunk",
      action: "SKIPPED_COLD",
      host: Object.create(null),
      probs: nullProto,
    },
  });

  const root = hooks.getShadowRoot();
  const probsBox = findByClass(root, "cs-hud-probs");
  assert.ok(probsBox, "Expected .cs-hud-probs container");
  const rows = findAllByClass(probsBox, "cs-hud-row");
  assert.equal(rows.length, 8, "Expected probs rows capped at 8");
  const probsText = collectText(probsBox);
  assert.ok(!probsText.includes("__proto__"));
  assert.ok(!probsText.includes("constructor"));
  assert.ok(!probsText.includes("prototype"));
});

test("web_hud.js pulls buffered telemetry via GET_WEB_HUD_LAST on mount", () => {
  const { hooks, sentRuntimeMessages } = loadWebHud({
    hostname: "example.com",
    initialEnabled: true,
    lastTelemetry: { stream: "url_check", action: "ALLOW", host: "example.com", cache_hit: true },
  });

  assert.ok(sentRuntimeMessages.some((m) => m && m.type === "GET_WEB_HUD_LAST"));
  assert.equal(hooks.isVisible(), true);
  assert.match(collectText(hooks.getShadowRoot()), /url_check/);
});

test("background.js emitWebHudUpdate guards tabId, passes frameId:0, swallows rejects, and buffers GET_WEB_HUD_LAST", async () => {
  const { bg, sentMessages, emitStorageChange, sendRuntimeMessage } = loadBackgroundHarness({
    initialDemoHud: false,
    rejectSend: true,
  });

  assert.ok(bg && typeof bg.emitWebHudUpdate === "function");
  assert.equal(bg.getDemoHudEnabledForTest(), false);

  bg.emitWebHudUpdate(7, { stream: "url_check", action: "ALLOW", host: "example.com" });
  assert.equal(sentMessages.length, 0);

  emitStorageChange({ demoHudEnabled: { oldValue: false, newValue: true } }, "local");
  assert.equal(bg.getDemoHudEnabledForTest(), true);

  // Invalid tabIds must be ignored
  bg.emitWebHudUpdate(-1, { stream: "url_check", action: "ALLOW", host: "example.com" });
  bg.emitWebHudUpdate(NaN, { stream: "url_check", action: "ALLOW", host: "example.com" });
  bg.emitWebHudUpdate(Infinity, { stream: "url_check", action: "ALLOW", host: "example.com" });
  assert.equal(sentMessages.length, 0);

  // Valid tabId sends with { frameId: 0 } and swallows rejected promise
  bg.emitWebHudUpdate(7, { stream: "url_check", action: "ALLOW", host: "example.com" });
  assert.equal(sentMessages.length, 1);
  assert.equal(sentMessages[0].tabId, 7);
  assert.equal(sentMessages[0].options.frameId, 0);
  assert.equal(sentMessages[0].message.type, "CHILDSAFE_WEB_HUD_UPDATE");

  // GET_WEB_HUD_LAST returns buffered payload when enabled and rejects invalid senders
  const badResp = await sendRuntimeMessage(
    { type: "GET_WEB_HUD_LAST" },
    { id: EXT_ID, tab: { id: 7 }, frameId: 1 }
  );
  assert.equal(badResp.ok, false);

  const okResp = await sendRuntimeMessage(
    { type: "GET_WEB_HUD_LAST" },
    { id: EXT_ID, tab: { id: 7 }, frameId: 0 }
  );
  assert.equal(okResp.ok, true);
  assert.equal(okResp.data.stream, "url_check");

  // Toggling OFF clears buffer immediately and stops sending
  emitStorageChange({ demoHudEnabled: { oldValue: true, newValue: false } }, "local");
  assert.equal(bg.lastWebHudByTabId.size, 0);
  bg.emitWebHudUpdate(7, { stream: "forum_text", action: "BLUR", host: "example.com" });
  assert.equal(sentMessages.length, 1);

  const offResp = await sendRuntimeMessage(
    { type: "GET_WEB_HUD_LAST" },
    { id: EXT_ID, tab: { id: 7 }, frameId: 0 }
  );
  assert.equal(offResp.ok, true);
  assert.equal(offResp.data, null);
});
