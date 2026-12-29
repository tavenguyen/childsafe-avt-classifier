import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const GUARD_CORE_PATH = path.join(REPO_ROOT, "extension", "shared", "guard_core.js");
const MEDIA_GUARD_PATH = path.join(REPO_ROOT, "extension", "media_feed_guard.js");
const FORUM_GUARD_PATH = path.join(REPO_ROOT, "extension", "forum_text_guard.js");
const BACKGROUND_PATH = path.join(REPO_ROOT, "extension", "background.js");

function makeClassList(initial = []) {
  const set = new Set(initial);
  return {
    add: (c) => set.add(c),
    remove: (c) => set.delete(c),
    contains: (c) => set.has(c),
    toString: () => Array.from(set).join(" "),
  };
}

function makeMockElement({
  tagName = "IMG",
  className = "",
  src = "",
  width = 300,
  height = 200,
  parentNode = null,
  closestMap = {},
  attrs = {},
} = {}) {
  const classes = className ? className.split(/\s+/).filter(Boolean) : [];
  const el = {
    tagName,
    className,
    classList: makeClassList(classes),
    src,
    currentSrc: src,
    width,
    height,
    naturalWidth: width,
    naturalHeight: height,
    parentNode,
    parentElement: parentNode,
    previousElementSibling: null,
    textContent: "",
    getBoundingClientRect: () => ({ left: 10, top: 10, width, height, right: 10 + width, bottom: 10 + height }),
    getAttribute: (k) => (Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null),
    setAttribute: (k, v) => {
      attrs[k] = String(v);
    },
    closest: (sel) => {
      for (const [key, val] of Object.entries(closestMap)) {
        if (sel.includes(key) && val) return val;
      }
      return null;
    },
  };
  return el;
}

function makeMockDoc() {
  const inserted = [];
  const byId = new Map();
  const doc = {
    head: { appendChild: (n) => { if (n.id) byId.set(n.id, n); } },
    documentElement: { appendChild: () => {} },
    getElementById: (id) => byId.get(id) || null,
    createElement: (tag) => {
      const attrs = {};
      return {
        tagName: tag.toUpperCase(),
        id: "",
        className: "",
        textContent: "",
        setAttribute: (k, v) => {
          attrs[k] = String(v);
        },
        getAttribute: (k) => (Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null),
      };
    },
    querySelectorAll: () => [],
    _inserted: inserted,
  };
  return doc;
}

function loadMediaGuard() {
  const coreCode = fs.readFileSync(GUARD_CORE_PATH, "utf8");
  const mediaCode = fs.readFileSync(MEDIA_GUARD_PATH, "utf8");
  const context = {
    console,
    setTimeout,
    clearTimeout,
    URL,
    WeakSet,
    Set,
    Map,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(coreCode, context, { filename: GUARD_CORE_PATH });
  vm.runInContext(mediaCode, context, { filename: MEDIA_GUARD_PATH });
  return context.__ChildSafeMediaFeedGuardTest;
}

function loadForumGuard() {
  const coreCode = fs.readFileSync(GUARD_CORE_PATH, "utf8");
  const forumCode = fs.readFileSync(FORUM_GUARD_PATH, "utf8");
  const context = {
    console,
    setTimeout,
    clearTimeout,
    URL,
    WeakSet,
    Set,
    Map,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(coreCode, context, { filename: GUARD_CORE_PATH });
  vm.runInContext(forumCode, context, { filename: FORUM_GUARD_PATH });
  return context.__ChildSafeForumGuardTest;
}

function loadBackgroundHarness({
  storageData = {},
  tabsMap = new Map(),
  fetchImpl = null,
  captureVisibleTabImpl = null,
  createImageBitmapImpl = null,
  offscreenCanvasImpl = null,
  permissionsContainsImpl = null,
} = {}) {
  const code = fs.readFileSync(BACKGROUND_PATH, "utf8");
  const localStore = {
    protectionEnabled: true,
    visualLayer4Enabled: true,
    forumTextGuardEnabled: true,
    backendUrl: "https://demo-app.modal.run",
    demoAccessCode: "",
    ...storageData,
  };

  const fetchCalls = [];
  const storageOnChangedListeners = [];
  const runtimeMessageListeners = [];
  const sendMessageCalls = [];
  const tabsUpdateCalls = [];
  const tabGetCalls = [];
  const eventTimeline = [];
  const defaultFetch = async (url, init) => {
    fetchCalls.push({ url, init });
    return {
      ok: true,
      status: 200,
      url,
      headers: { get: () => null },
      blob: async () => new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xd9])], { type: "image/jpeg" }),
      json: async () => ({ action: "ALLOW", tile_nsfw_probs: [0.05] }),
      text: async () => "",
    };
  };

  let captureCalls = 0;
  const chrome = {
    runtime: {
      id: "ext-test-id",
      lastError: null,
      getURL: (p) => `chrome-extension://ext-test-id/${p}`,
      onMessage: { addListener: (fn) => runtimeMessageListeners.push(fn) },
      onStartup: { addListener: () => {} },
      onInstalled: { addListener: () => {} },
    },
    permissions: permissionsContainsImpl
      ? { contains: permissionsContainsImpl }
      : { contains: async () => true },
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
      onChanged: { addListener: (fn) => storageOnChangedListeners.push(fn) },
    },
    tabs: {
      get: async (tabId) => {
        tabGetCalls.push(tabId);
        eventTimeline.push(`tabs.get:${tabId}`);
        const tab = tabsMap.get(tabId);
        if (!tab) throw new Error("Tab not found");
        return tab;
      },
      query: async () => Array.from(tabsMap.values()),
      update: async (tabId, patch) => {
        tabsUpdateCalls.push({ tabId, patch });
      },
      captureVisibleTab: async (...args) => {
        captureCalls += 1;
        eventTimeline.push("captureVisibleTab");
        if (typeof captureVisibleTabImpl === "function") {
          return captureVisibleTabImpl(...args);
        }
        return "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBD";
      },
      sendMessage: async (tabId, msg, opts) => {
        sendMessageCalls.push({ tabId, msg, opts });
        eventTimeline.push(`sendMessage:${msg && msg.type}`);
        return null;
      },
      onRemoved: { addListener: () => {} },
      onUpdated: { addListener: () => {} },
      onActivated: { addListener: () => {} },
    },
    windows: {
      onFocusChanged: { addListener: () => {} },
    },
    webNavigation: {
      onCommitted: { addListener: () => {} },
      onBeforeNavigate: { addListener: () => {} },
      onCreatedNavigationTarget: { addListener: () => {} },
    },
    declarativeNetRequest: {
      updateEnabledRulesets: async () => {},
    },
  };

  const defaultCreateImageBitmap = async () => ({
    width: 1200,
    height: 800,
    close: () => {},
  });

  const DefaultOffscreenCanvas = function (w, h) {
    this.width = w;
    this.height = h;
    this.getContext = () => ({ drawImage: () => {} });
    this.convertToBlob = async () =>
      new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 0x00, 0x10, 0xff, 0xd9])], {
        type: "image/jpeg",
      });
  };

  const context = {
    console,
    setTimeout,
    clearTimeout,
    URL,
    AbortController,
    Blob,
    Uint8Array,
    DataView,
    ArrayBuffer,
    TextEncoder,
    TextDecoder,
    Set,
    Map,
    WeakSet,
    btoa,
    atob,
    crypto: globalThis.crypto,
    fetch: fetchImpl
      ? async (url, init) => {
          fetchCalls.push({ url, init });
          return fetchImpl(url, init);
        }
      : defaultFetch,
    createImageBitmap: createImageBitmapImpl || defaultCreateImageBitmap,
    OffscreenCanvas: offscreenCanvasImpl || DefaultOffscreenCanvas,
    chrome,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(code, context, { filename: BACKGROUND_PATH });
  return {
    bg: context.__ChildSafeBackgroundTest,
    localStore,
    fetchCalls,
    storageOnChangedListeners,
    runtimeMessageListeners,
    sendMessageCalls,
    tabsUpdateCalls,
    tabGetCalls,
    eventTimeline,
    getCaptureCalls: () => captureCalls,
  };
}

test("isUgcMediaFeedPage detects XenForo, Reddit, multi-post feeds and skips static blogs", () => {
  const mg = loadMediaGuard();

  const xenforoDoc = {
    querySelector: (sel) => (sel.includes("message-body") ? {} : null),
    querySelectorAll: () => [],
  };
  assert.equal(mg.isUgcMediaFeedPage(xenforoDoc, "https://xamvn.help/threads/test.123/"), true);

  const redditDoc = { querySelector: () => null, querySelectorAll: () => [] };
  assert.equal(mg.isUgcMediaFeedPage(redditDoc, "https://www.reddit.com/r/pics/comments/abc/"), true);

  const multiPostDoc = {
    querySelector: () => null,
    querySelectorAll: () => [{}, {}, {}],
  };
  assert.equal(mg.isUgcMediaFeedPage(multiPostDoc, "https://some-forum.example/page"), true);

  const staticBlogDoc = {
    querySelector: () => null,
    querySelectorAll: () => [{}],
  };
  assert.equal(mg.isUgcMediaFeedPage(staticBlogDoc, "https://example.com/changelog"), false);
});

test("isEligibleMediaImage accepts >=150x100 post images and rejects avatars/emoji/landmarks", () => {
  const mg = loadMediaGuard();

  const postImg = makeMockElement({
    tagName: "IMG",
    src: "https://cdn.example.com/photo.jpg",
    width: 320,
    height: 240,
  });
  assert.equal(mg.isEligibleMediaImage(postImg), true);

  const smallAvatar = makeMockElement({
    tagName: "IMG",
    src: "https://cdn.example.com/avatar.jpg",
    width: 48,
    height: 48,
  });
  assert.equal(mg.isEligibleMediaImage(smallAvatar), false);

  const emojiImg = makeMockElement({
    tagName: "IMG",
    className: "smilie emoji",
    src: "https://cdn.example.com/emoji.png",
    width: 200,
    height: 200,
  });
  assert.equal(mg.isEligibleMediaImage(emojiImg), false);

  const headerImg = makeMockElement({
    tagName: "IMG",
    src: "https://cdn.example.com/banner.jpg",
    width: 600,
    height: 200,
    closestMap: { header: {} },
  });
  assert.equal(mg.isEligibleMediaImage(headerImg), false);

  const navImg = makeMockElement({
    tagName: "IMG",
    src: "https://cdn.example.com/logo.jpg",
    width: 200,
    height: 150,
    closestMap: { nav: {} },
  });
  assert.equal(mg.isEligibleMediaImage(navImg), false);

  const footerImg = makeMockElement({
    tagName: "IMG",
    src: "https://cdn.example.com/footer.jpg",
    width: 200,
    height: 150,
    closestMap: { footer: {} },
  });
  assert.equal(mg.isEligibleMediaImage(footerImg), false);
});

test("applyMediaBatchVerdicts blurs only NSFW tiles and escalates at >=3 only on non-community hosts", () => {
  const mg = loadMediaGuard();
  const doc = makeMockDoc();

  const makeItems = () =>
    [0, 1, 2, 3, 4].map((i) => {
      const parent = {
        inserted: [],
        insertBefore(node, ref) {
          this.inserted.push(node);
          ref.previousElementSibling = node;
        },
      };
      const el = makeMockElement({
        tagName: "IMG",
        src: `https://cdn.example.com/img_${i}.jpg`,
        width: 300,
        height: 200,
        parentNode: parent,
      });
      el.classList.add(mg.PENDING_BLUR_CLASS);
      return { id: `m_${i}`, el, url: el.src };
    });

  const items = makeItems();
  const results = [
    { id: "m_0", prob: 0.05 },
    { id: "m_1", prob: 0.94 },
    { id: "m_2", prob: 0.12 },
    { id: "m_3", prob: 0.91 },
    { id: "m_4", prob: 0.03 },
  ];
  const blockedUrlSet = new Set();
  const escalatedMsgs = [];

  const v1 = mg.applyMediaBatchVerdicts(items, results, {
    doc,
    hostname: "xamvn.help",
    forumSuspicion: false,
    score: 0,
    blockedUrlSet,
    onEscalate: (m) => escalatedMsgs.push(m),
  });

  assert.equal(v1.newlyBlocked, 2);
  assert.equal(v1.unblurred, 3);
  assert.equal(v1.escalated, false);
  assert.equal(items[0].el.classList.contains(mg.PENDING_BLUR_CLASS), false);
  assert.equal(items[0].el.classList.contains(mg.NSFW_BLUR_CLASS), false);
  assert.equal(items[1].el.classList.contains(mg.NSFW_BLUR_CLASS), true);
  assert.equal(items[2].el.classList.contains(mg.NSFW_BLUR_CLASS), false);
  assert.equal(items[3].el.classList.contains(mg.NSFW_BLUR_CLASS), true);
  assert.equal(items[4].el.classList.contains(mg.NSFW_BLUR_CLASS), false);

  // Badge uses textContent (no innerHTML)
  assert.equal(items[1].el.parentNode.inserted.length, 1);
  assert.equal(items[1].el.parentNode.inserted[0].textContent, mg.BADGE_TEXT);

  // 3rd NSFW image escalates unknown forum xamvn.help
  const thirdParent = { insertBefore() {} };
  const thirdEl = makeMockElement({
    tagName: "IMG",
    src: "https://cdn.example.com/img_5.jpg",
    parentNode: thirdParent,
  });
  const v2 = mg.applyMediaBatchVerdicts(
    [{ id: "m_5", el: thirdEl, url: thirdEl.src }],
    [{ id: "m_5", prob: 0.96 }],
    {
      doc,
      hostname: "xamvn.help",
      forumSuspicion: true,
      score: 2,
      blockedUrlSet,
      onEscalate: (m) => escalatedMsgs.push(m),
    }
  );
  assert.equal(v2.totalBlocked, 3);
  assert.equal(v2.escalated, true);
  assert.equal(escalatedMsgs.length, 1);
  assert.equal(escalatedMsgs[0].type, "BLOCK_ADULT_PAGE");
  assert.equal(escalatedMsgs[0].domain, "xamvn.help");
  assert.equal(escalatedMsgs[0].category, "adult_visual");

  // Same 3 NSFW images on reddit.com must NOT escalate full-page block
  const redditEscalated = [];
  const redditBlocked = new Set(["u1", "u2"]);
  const rEl = makeMockElement({
    tagName: "IMG",
    src: "https://i.redd.it/nsfw3.jpg",
    parentNode: { insertBefore() {} },
  });
  const vReddit = mg.applyMediaBatchVerdicts(
    [{ id: "r_3", el: rEl, url: rEl.src }],
    [{ id: "r_3", prob: 0.95 }],
    {
      doc,
      hostname: "reddit.com",
      forumSuspicion: true,
      score: 2,
      blockedUrlSet: redditBlocked,
      onEscalate: (m) => redditEscalated.push(m),
    }
  );
  assert.equal(vReddit.totalBlocked, 3);
  assert.equal(vReddit.escalated, false);
  assert.equal(redditEscalated.length, 0);
});

test("handleEscalateMediaBatch caches scores by URL hash (0 fetch on 2nd scroll) and enforces privacy", async () => {
  const forumUrl = "https://xamvn.help/threads/sample.42/";
  const tabsMap = new Map([
    [10, { id: 10, windowId: 1, active: true, url: forumUrl }],
    [11, { id: 11, windowId: 1, active: true, url: "https://mail.google.com/mail/u/0/" }],
    [12, { id: 12, windowId: 1, active: true, url: "http://192.168.1.1/admin" }],
  ]);

  let lastBatchBytes = null;
  const { bg, fetchCalls } = loadBackgroundHarness({
    tabsMap,
    fetchImpl: async (url, init) => {
      if (String(url).includes("/api/v1/infer/visual-frame")) {
        lastBatchBytes = init.body;
        return {
          ok: true,
          status: 200,
          url,
          headers: { get: () => null },
          json: async () => ({ action: "ALLOW", tile_nsfw_probs: [0.92] }),
        };
      }
      return {
        ok: true,
        status: 200,
        url,
        headers: { get: () => "image/jpeg" },
        blob: async () => new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xd9])], { type: "image/jpeg" }),
      };
    },
  });

  // 1st scroll: fetches image + posts to backend
  const res1 = await bg.handleEscalateMediaBatch(
    {
      items: [{ id: "img1", url: "https://cdn.example.com/pic1.jpg", rect: { x: 0, y: 0, width: 300, height: 200 } }],
      viewportWidth: 1200,
      viewportHeight: 800,
      forumSuspicion: true,
      score: 2,
    },
    { id: "ext-test-id", frameId: 0, tab: { id: 10, url: forumUrl } }
  );
  assert.equal(res1.ok, true);
  assert.equal(res1.data.results.length, 1);
  assert.equal(res1.data.results[0].prob, 0.92);
  assert.equal(res1.data.results[0].cached, false);
  assert.equal(fetchCalls.length, 2); // 1 image fetch + 1 backend POST

  // Buffer zeroed in finally
  assert.ok(lastBatchBytes instanceof Uint8Array);
  assert.equal(lastBatchBytes.every((b) => b === 0), true);

  // 2nd scroll: 0 fetch calls!
  const fetchCountBefore = fetchCalls.length;
  const res2 = await bg.handleEscalateMediaBatch(
    {
      items: [{ id: "img1_again", url: "https://cdn.example.com/pic1.jpg", rect: { x: 0, y: 0, width: 300, height: 200 } }],
      viewportWidth: 1200,
      viewportHeight: 800,
    },
    { id: "ext-test-id", frameId: 0, tab: { id: 10, url: forumUrl } }
  );
  assert.equal(res2.ok, true);
  assert.equal(res2.data.results[0].prob, 0.92);
  assert.equal(res2.data.results[0].cached, true);
  assert.equal(fetchCalls.length, fetchCountBefore);

  // Blocked hosts: mail.google.com, 192.168.1.1, URL mismatch
  const resGmail = await bg.handleEscalateMediaBatch(
    { items: [{ id: "g1", url: "https://cdn.example.com/p.jpg" }] },
    { id: "ext-test-id", frameId: 0, tab: { id: 11, url: "https://mail.google.com/mail/u/0/" } }
  );
  assert.equal(resGmail.ok, false);
  assert.equal(resGmail.error_code, "SENSITIVE_URL_BLOCKED");

  const resLan = await bg.handleEscalateMediaBatch(
    { items: [{ id: "l1", url: "https://cdn.example.com/p.jpg" }] },
    { id: "ext-test-id", frameId: 0, tab: { id: 12, url: "http://192.168.1.1/admin" } }
  );
  assert.equal(resLan.ok, false);
  assert.equal(resLan.error_code, "SENSITIVE_URL_BLOCKED");

  const resMismatch = await bg.handleEscalateMediaBatch(
    { items: [{ id: "m1", url: "https://cdn.example.com/p.jpg" }] },
    { id: "ext-test-id", frameId: 0, tab: { id: 10, url: "https://spoofed.example/" } }
  );
  assert.equal(resMismatch.ok, false);
  assert.equal(resMismatch.error_code, "URL_MISMATCH");
});

test("handleEscalateMediaBatch falls back to captureVisibleTab bbox crop on 403 hotlink (PE-W1)", async () => {
  const forumUrl = "https://xamvn.help/threads/hotlink.99/";
  const tabsMap = new Map([
    [20, { id: 20, windowId: 1, active: true, url: forumUrl }],
  ]);

  const { bg, getCaptureCalls } = loadBackgroundHarness({
    tabsMap,
    fetchImpl: async (url) => {
      if (String(url).startsWith("data:")) {
        return {
          ok: true,
          status: 200,
          url,
          headers: { get: () => "image/jpeg" },
          blob: async () => new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xd9])], { type: "image/jpeg" }),
        };
      }
      if (String(url).includes("/api/v1/infer/visual-frame")) {
        return {
          ok: true,
          status: 200,
          url,
          headers: { get: () => null },
          json: async () => ({ action: "ALLOW", tile_nsfw_probs: [0.89] }),
        };
      }
      // Simulate XenForo /attachments/ hotlink 403
      return {
        ok: false,
        status: 403,
        url,
        headers: { get: () => null },
      };
    },
  });

  const res = await bg.handleEscalateMediaBatch(
    {
      items: [
        {
          id: "att1",
          url: "https://xamvn.help/attachments/secret-img.123/",
          rect: { x: 100, y: 120, width: 320, height: 240 },
        },
      ],
      viewportWidth: 1200,
      viewportHeight: 800,
      forumSuspicion: true,
      score: 1,
    },
    { id: "ext-test-id", frameId: 0, tab: { id: 20, url: forumUrl } }
  );

  assert.equal(res.ok, true);
  assert.equal(getCaptureCalls(), 1);
  assert.equal(res.data.results.length, 1);
  assert.equal(res.data.results[0].id, "att1");
  assert.equal(res.data.results[0].prob, 0.89);
});

test("handleEscalateVisualScan skips visualSafeHostCache 24h when isUgcFeed is true", async () => {
  const forumUrl = "https://unknown-forum.example/threads/hello.1/";
  const tabsMap = new Map([
    [30, { id: 30, windowId: 1, active: true, url: forumUrl }],
  ]);

  const { bg } = loadBackgroundHarness({
    tabsMap,
    fetchImpl: async (url) => {
      if (String(url).includes("/api/v1/infer/visual-frame")) {
        return {
          ok: true,
          status: 200,
          url,
          headers: { get: () => null },
          json: async () => ({
            action: "ALLOW",
            max_tile_nsfw: 0.05,
            tile_nsfw_probs: [0.05],
          }),
        };
      }
      return {
        ok: true,
        status: 200,
        url,
        headers: { get: () => "image/jpeg" },
        blob: async () => new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xd9])], { type: "image/jpeg" }),
      };
    },
  });

  const res = await bg.handleEscalateVisualScan(
    {
      mode: "static_tiles",
      score: 0,
      isUgcFeed: true,
      imageUrls: ["https://cdn.example.com/clean.jpg"],
      viewportWidth: 1200,
      viewportHeight: 800,
    },
    { id: "ext-test-id", frameId: 0, tab: { id: 30, url: forumUrl } },
    30
  );

  assert.equal(res.ok, true);
  assert.equal(bg.isHostInVisualSafeCache("unknown-forum.example"), false);
});

test("PE-W6 soft-axis forum slang preserves >=2 axes requirement and 0% FP on clean single term", () => {
  const forum = loadForumGuard();

  // Single soft term must NOT blur alone
  const clean = forum.scoreForumText("Bài báo phân tích hiện tượng lộ clip trên mạng xã hội");
  assert.equal(clean.shouldBlur, false);

  // Two distinct soft axes DO blur
  const combo = forum.scoreForumText("Anh em ai có kèo fwb hay share ảnh vòng 1 không");
  assert.equal(combo.shouldBlur, true);
  assert.equal(combo.sexualMatch, true);
});

test("[BLOCKER-1 & BLOCKER-2] 403 hotlink fallback unblurs before capture, reblurs after, and verifies tab post-capture", async () => {
  const forumUrl = "https://xamvn.help/threads/hotlink-order.1/";
  const tabsMap = new Map([
    [40, { id: 40, windowId: 1, active: true, url: forumUrl }],
  ]);

  const { bg, eventTimeline, getCaptureCalls } = loadBackgroundHarness({
    tabsMap,
    fetchImpl: async (url) => {
      if (String(url).startsWith("data:")) {
        return {
          ok: true,
          status: 200,
          url,
          headers: { get: () => "image/jpeg" },
          blob: async () => new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xd9])], { type: "image/jpeg" }),
        };
      }
      if (String(url).includes("/api/v1/infer/visual-frame")) {
        return {
          ok: true,
          status: 200,
          url,
          headers: { get: () => null },
          json: async () => ({ action: "ALLOW", tile_nsfw_probs: [0.9] }),
        };
      }
      return { ok: false, status: 403, url, headers: { get: () => null } };
    },
  });

  const res = await bg.handleEscalateMediaBatch(
    {
      items: [{ id: "att_order", url: "https://xamvn.help/attachments/1/", rect: { x: 20, y: 20, width: 300, height: 200 } }],
      viewportWidth: 1200,
      viewportHeight: 800,
      forumSuspicion: true,
      score: 1,
    },
    { id: "ext-test-id", frameId: 0, tab: { id: 40, url: forumUrl } }
  );

  assert.equal(res.ok, true);
  assert.equal(getCaptureCalls(), 1);
  const unblurIdx = eventTimeline.indexOf("sendMessage:UNBLUR_MEDIA_FOR_FALLBACK");
  const captureIdx = eventTimeline.indexOf("captureVisibleTab");
  const reblurIdx = eventTimeline.indexOf("sendMessage:REBLUR_MEDIA_AFTER_FALLBACK");
  const postVerifyIdx = eventTimeline.indexOf("tabs.get:40", captureIdx + 1);
  assert.ok(unblurIdx !== -1 && unblurIdx < captureIdx, `expected unblur before capture: ${eventTimeline}`);
  assert.ok(postVerifyIdx !== -1 && postVerifyIdx > captureIdx, `expected tabs.get after capture: ${eventTimeline}`);
  assert.ok(reblurIdx !== -1 && reblurIdx > captureIdx, `expected reblur after capture: ${eventTimeline}`);
});

test("[MAJOR-5] mediaUrlScoreCache clears when VISUAL_HOST_CACHE_KEY is removed via storage.onChanged", async () => {
  const { bg, storageOnChangedListeners } = loadBackgroundHarness();
  const hash = await bg.hashMediaUrl("https://cdn.example.com/cached.jpg");
  bg.mediaUrlScoreCache.set(hash, { prob: 0.91, expiresAt: Date.now() + 60_000 });
  assert.equal(bg.mediaUrlScoreCache.size, 1);

  for (const listener of storageOnChangedListeners) {
    listener({ [bg.VISUAL_HOST_CACHE_KEY]: { newValue: {} } }, "local");
  }
  assert.equal(bg.mediaUrlScoreCache.size, 0);
});

test("[MAJOR-3] isolated guard_core pub/sub delivers forum suspicion without window.dispatchEvent", () => {
  const coreCode = fs.readFileSync(GUARD_CORE_PATH, "utf8");
  let windowDispatched = false;
  const context = {
    console,
    URL,
    Set,
    Map,
    window: {
      dispatchEvent: () => {
        windowDispatched = true;
      },
    },
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(coreCode, context, { filename: GUARD_CORE_PATH });

  const core = context.ChildSafeGuardCore;
  const received = [];
  const unsub = core.onForumSuspicion((detail) => received.push(detail));
  core.emitForumSuspicion({ sexualCount: 2, blurredCount: 3 });
  unsub();
  core.emitForumSuspicion({ sexualCount: 4, blurredCount: 5 });

  assert.equal(windowDispatched, false);
  assert.deepEqual(JSON.parse(JSON.stringify(received)), [{ sexualCount: 2, blurredCount: 3 }]);
});

test("[MAJOR-5] SKIPPED_COLD preserves cached NSFW results in handleEscalateMediaBatch", async () => {
  const forumUrl = "https://xamvn.help/threads/cold.2/";
  const tabsMap = new Map([
    [50, { id: 50, windowId: 1, active: true, url: forumUrl }],
  ]);

  const { bg } = loadBackgroundHarness({
    tabsMap,
    fetchImpl: async (url) => {
      if (String(url).includes("/api/v1/infer/visual-frame")) {
        return {
          ok: true,
          status: 200,
          url,
          headers: { get: () => null },
          json: async () => ({ action: "SKIPPED_COLD", reason: "cold_modal" }),
        };
      }
      return {
        ok: true,
        status: 200,
        url,
        headers: { get: () => "image/jpeg" },
        blob: async () => new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xd9])], { type: "image/jpeg" }),
      };
    },
  });

  const cachedUrl = "https://cdn.example.com/cached_nsfw.jpg";
  const cachedHash = await bg.hashMediaUrl(cachedUrl);
  bg.mediaUrlScoreCache.set(cachedHash, { prob: 0.93, expiresAt: Date.now() + 60_000 });

  const res = await bg.handleEscalateMediaBatch(
    {
      items: [
        { id: "c1", url: cachedUrl },
        { id: "u1", url: "https://cdn.example.com/uncached.jpg" },
      ],
      viewportWidth: 1200,
      viewportHeight: 800,
    },
    { id: "ext-test-id", frameId: 0, tab: { id: 50, url: forumUrl } }
  );

  assert.equal(res.ok, true);
  assert.equal(res.data.skipped, true);
  assert.equal(res.data.action, "SKIPPED_COLD");
  assert.equal(res.data.results.length, 1);
  assert.equal(res.data.results[0].id, "c1");
  assert.equal(res.data.results[0].prob, 0.93);
  assert.equal(res.data.results[0].cached, true);
});

test("[MAJOR-4] BLOCK_ADULT_PAGE preserves adult_visual category and respects visualLayer4Enabled: false", async () => {
  const { runtimeMessageListeners, tabsUpdateCalls } = loadBackgroundHarness({
    storageData: { protectionEnabled: true, visualLayer4Enabled: false },
  });
  const listener = runtimeMessageListeners[0];
  const respDisabled = await new Promise((resolve) => {
    listener(
      { type: "BLOCK_ADULT_PAGE", domain: "xamvn.help", category: "adult_visual", score: 3 },
      { id: "ext-test-id", frameId: 0, tab: { id: 60, url: "https://xamvn.help/threads/1/" } },
      resolve
    );
  });
  assert.equal(respDisabled.data.blocked, false);
  assert.equal(tabsUpdateCalls.length, 0);

  const hEnabled = loadBackgroundHarness({
    storageData: { protectionEnabled: true, visualLayer4Enabled: true },
  });
  const respEnabled = await new Promise((resolve) => {
    hEnabled.runtimeMessageListeners[0](
      { type: "BLOCK_ADULT_PAGE", domain: "xamvn.help", category: "adult_visual", score: 3 },
      { id: "ext-test-id", frameId: 0, tab: { id: 61, url: "https://xamvn.help/threads/1/" } },
      resolve
    );
  });
  assert.equal(respEnabled.data.blocked, true);
  assert.equal(hEnabled.tabsUpdateCalls.length, 1);
  assert.ok(hEnabled.tabsUpdateCalls[0].patch.url.includes("category=adult_visual"));
});
