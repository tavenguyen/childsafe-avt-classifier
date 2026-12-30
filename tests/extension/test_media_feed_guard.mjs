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
const PLAYER_CURTAIN_PATH = path.join(REPO_ROOT, "extension", "ui", "player_curtain.js");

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

test("[VID-BUG-1/2] tryCaptureVideoFrameDataUrl returns JPEG dataUrl when readyState>=2 and null on SecurityError", () => {
  const coreCode = fs.readFileSync(GUARD_CORE_PATH, "utf8");
  const mediaCode = fs.readFileSync(MEDIA_GUARD_PATH, "utf8");

  let shouldThrowSecurity = false;
  const mockCanvas = {
    width: 0,
    height: 0,
    getContext: () => ({ drawImage: () => {} }),
    toDataURL: (mime) => {
      if (shouldThrowSecurity) {
        const err = new Error("Tainted canvases may not be exported.");
        err.name = "SecurityError";
        throw err;
      }
      return `data:${mime};base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBD`;
    },
  };

  const context = {
    console,
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    URL,
    WeakSet,
    WeakMap,
    Set,
    Map,
    document: {
      createElement: (tag) => (tag === "canvas" ? mockCanvas : {}),
    },
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(coreCode, context, { filename: GUARD_CORE_PATH });
  vm.runInContext(mediaCode, context, { filename: MEDIA_GUARD_PATH });
  const mg = context.__ChildSafeMediaFeedGuardTest;

  const notReadyVideo = { readyState: 1, videoWidth: 640, videoHeight: 360 };
  assert.equal(mg.tryCaptureVideoFrameDataUrl(notReadyVideo), null);

  const readyVideo = { readyState: 2, videoWidth: 640, videoHeight: 360 };
  const dataUrl = mg.tryCaptureVideoFrameDataUrl(readyVideo);
  assert.ok(typeof dataUrl === "string" && dataUrl.startsWith("data:image/jpeg;base64,"));
  assert.equal(mockCanvas.width, 224);
  assert.equal(mockCanvas.height, 224);

  shouldThrowSecurity = true;
  assert.equal(mg.tryCaptureVideoFrameDataUrl(readyVideo), null);
});

test("[VID-BUG-4] two NSFW videos stay blurred independently without pausing clean sibling video", () => {
  const mg = loadMediaGuard();
  const doc = makeMockDoc();

  const makeVideo = (id) => {
    const parent = {
      inserted: [],
      insertBefore(node, ref) {
        this.inserted.push(node);
        ref.previousElementSibling = node;
      },
    };
    let pauseCalls = 0;
    const el = makeMockElement({
      tagName: "VIDEO",
      src: `https://cdn.example.com/${id}.mp4`,
      width: 400,
      height: 240,
      parentNode: parent,
    });
    el.muted = false;
    el.paused = false;
    el.pause = () => {
      pauseCalls += 1;
      el.paused = true;
    };
    el.getPauseCalls = () => pauseCalls;
    return el;
  };

  const vid1 = makeVideo("v1");
  const vid2 = makeVideo("v2");
  const cleanVid = makeVideo("v3");
  const blockedVideoEls = new Set();

  const r1 = mg.applyNsfwVideoBlur(vid1, { doc, reason: "adult_visual", hostname: "xamvn.help", blockedVideoEls });
  const r2 = mg.applyNsfwVideoBlur(vid2, { doc, reason: "adult_visual", hostname: "xamvn.help", blockedVideoEls });

  assert.equal(r1.newlyBlocked, true);
  assert.equal(r2.newlyBlocked, true);
  assert.equal(blockedVideoEls.size, 2);
  assert.equal(vid1.classList.contains(mg.NSFW_BLUR_CLASS), true);
  assert.equal(vid2.classList.contains(mg.NSFW_BLUR_CLASS), true);
  assert.equal(vid1.getPauseCalls(), 1);
  assert.equal(vid1.muted, true);
  assert.equal(vid2.getPauseCalls(), 1);
  assert.equal(vid2.muted, true);
  assert.equal(vid1.parentNode.inserted[0].textContent, mg.VIDEO_BADGE_TEXT);
  assert.equal(vid2.parentNode.inserted[0].textContent, mg.VIDEO_BADGE_TEXT);

  // Clean sibling video must remain untouched
  assert.equal(cleanVid.classList.contains(mg.NSFW_BLUR_CLASS), false);
  assert.equal(cleanVid.getPauseCalls(), 0);
  assert.equal(cleanVid.muted, false);
});

test("[VID-BUG-3/5] autoplay guard pauses blurred video and window.blur watches cross-origin iframe", () => {
  const coreCode = fs.readFileSync(GUARD_CORE_PATH, "utf8");
  const mediaCode = fs.readFileSync(MEDIA_GUARD_PATH, "utf8");

  const windowListeners = new Map();
  const sentMessages = [];
  const doc = makeMockDoc();

  const makeInteractiveEl = (tagName, extra = {}) => {
    const listeners = new Map();
    const parent = {
      inserted: [],
      insertBefore(node, ref) {
        this.inserted.push(node);
        ref.previousElementSibling = node;
      },
    };
    const el = makeMockElement({ tagName, width: 420, height: 260, parentNode: parent, ...extra });
    el.addEventListener = (type, fn) => {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    };
    el.dispatch = (type) => {
      const fns = listeners.get(type) || [];
      for (const fn of fns) fn();
    };
    return el;
  };

  let pauseCalls = 0;
  const videoEl = makeInteractiveEl("VIDEO", { src: "https://cdn.example.com/loop.mp4" });
  videoEl.muted = false;
  videoEl.paused = false;
  videoEl.pause = () => {
    pauseCalls += 1;
    videoEl.paused = true;
  };

  const iframeEl = makeInteractiveEl("IFRAME", { src: "https://embed.example.com/player/1" });

  doc.activeElement = null;
  doc.body = {};
  doc.hidden = false;
  doc.querySelector = (sel) => (sel.includes("message-body") ? {} : null);
  doc.querySelectorAll = (sel) => {
    if (sel === "video, iframe") return [videoEl, iframeEl];
    return [];
  };

  const win = {
    location: {
      href: "https://xamvn.help/threads/video-test.10/",
      hostname: "xamvn.help",
      pathname: "/threads/video-test.10/",
      protocol: "https:",
      hash: "",
    },
    innerWidth: 1280,
    innerHeight: 800,
    addEventListener: (type, fn) => {
      if (!windowListeners.has(type)) windowListeners.set(type, []);
      windowListeners.get(type).push(fn);
    },
    removeEventListener: (type, fn) => {
      const list = windowListeners.get(type);
      if (!list) return;
      const idx = list.indexOf(fn);
      if (idx !== -1) list.splice(idx, 1);
    },
  };
  win.top = win;
  win.self = win;

  const chrome = {
    runtime: {
      id: "ext-test-id",
      lastError: null,
      onMessage: { addListener: () => {} },
      sendMessage: (msg, cb) => {
        sentMessages.push(msg);
        if (typeof cb === "function") cb({ ok: true, data: { action: "ALLOW" } });
      },
    },
    storage: {
      local: {
        get: (_defaults, cb) => cb({ protectionEnabled: true, visualLayer4Enabled: true }),
      },
      onChanged: { addListener: () => {} },
    },
  };

  const context = {
    console,
    setTimeout: () => 1,
    clearTimeout: () => {},
    setInterval: () => 2,
    clearInterval: () => {},
    URL,
    WeakSet,
    WeakMap,
    Set,
    Map,
    window: win,
    document: doc,
    chrome,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(coreCode, context, { filename: GUARD_CORE_PATH });
  vm.runInContext(mediaCode, context, { filename: MEDIA_GUARD_PATH });

  const mg = context.__ChildSafeMediaFeedGuardTest;
  assert.equal(mg.VIDEO_WATCH_INTERVAL_MS, 8000);

  // Autoplay enforcement: blurred NSFW video immediately pauses & mutes on play
  mg.applyNsfwVideoBlur(videoEl, { doc, reason: "adult_visual", hostname: "xamvn.help" });
  const pausesBeforeReplay = pauseCalls;
  videoEl.muted = false;
  videoEl.paused = false;
  videoEl.dispatch("play");
  assert.equal(pauseCalls, pausesBeforeReplay + 1);
  assert.equal(videoEl.muted, true);

  // Cross-origin iframe interaction via window.blur + document.activeElement
  doc.activeElement = iframeEl;
  const blurListeners = windowListeners.get("blur") || [];
  assert.equal(blurListeners.length, 1);
  for (const fn of blurListeners) fn();

  const iframeWatchMsg = sentMessages.find(
    (m) => m && m.type === "ESCALATE_VISUAL_SCAN" && m.mode === "player_watch" && m.iframeInteracted === true
  );
  assert.ok(iframeWatchMsg, "expected window.blur on active iframe to trigger ESCALATE_VISUAL_SCAN");
});

test("[VID-BUG-1/2] handleEscalateMediaBatch accepts valid JPEG dataUrl, rejects invalid/oversized, skips caching null URL, zeroes buffers", async () => {
  const forumUrl = "https://xamvn.help/threads/posterless.77/";
  const tabsMap = new Map([
    [70, { id: 70, windowId: 1, active: true, url: forumUrl }],
  ]);

  let lastBatchBytes = null;
  const validJpegDataUrl = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBD";
  const invalidPngDataUrl = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUg==";
  const oversizedJpegDataUrl = "data:image/jpeg;base64," + "A".repeat(350001);

  const { bg } = loadBackgroundHarness({
    tabsMap,
    fetchImpl: async (url, init) => {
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
        lastBatchBytes = init.body;
        return {
          ok: true,
          status: 200,
          url,
          headers: { get: () => null },
          json: async () => ({ action: "ALLOW", tile_nsfw_probs: [0.91] }),
        };
      }
      throw new Error(`Unexpected external fetch: ${url}`);
    },
  });

  const res = await bg.handleEscalateMediaBatch(
    {
      items: [
        { id: "vid_ok", url: null, dataUrl: validJpegDataUrl, rect: { x: 10, y: 10, width: 320, height: 200 } },
        { id: "vid_png", url: null, dataUrl: invalidPngDataUrl, rect: null },
        { id: "vid_big", url: null, dataUrl: oversizedJpegDataUrl, rect: null },
      ],
      viewportWidth: 1200,
      viewportHeight: 800,
      forumSuspicion: true,
      score: 1,
    },
    { id: "ext-test-id", frameId: 0, tab: { id: 70, url: forumUrl } }
  );

  assert.equal(res.ok, true);
  assert.equal(res.data.results.length, 1);
  assert.equal(res.data.results[0].id, "vid_ok");
  assert.equal(res.data.results[0].prob, 0.91);
  // Must NOT pollute mediaUrlScoreCache for null-URL items
  assert.equal(bg.mediaUrlScoreCache.size, 0);
  // Buffer must be zeroed in finally
  assert.ok(lastBatchBytes instanceof Uint8Array);
  assert.equal(lastBatchBytes.every((b) => b === 0), true);
});

test("[VID-BUG-4] player_curtain showPlayerCurtain(video1) pauses only video1 and leaves sibling video2 playing", () => {
  const code = fs.readFileSync(PLAYER_CURTAIN_PATH, "utf8");

  const makeVid = () => {
    let pauses = 0;
    return {
      tagName: "VIDEO",
      muted: false,
      paused: false,
      pause() {
        pauses += 1;
        this.paused = true;
      },
      getPauses: () => pauses,
      getBoundingClientRect: () => ({ top: 0, left: 0, width: 400, height: 240 }),
    };
  };

  const video1 = makeVid();
  const video2 = makeVid();

  const makeNode = () => {
    const node = {
      style: {},
      textContent: "",
      setAttribute: () => {},
      appendChild: () => {},
      addEventListener: () => {},
      remove: () => {},
      attachShadow: () => node,
    };
    return node;
  };

  const doc = {
    fullscreenElement: null,
    documentElement: { appendChild: () => {} },
    body: { appendChild: () => {} },
    createElement: () => makeNode(),
    querySelectorAll: (sel) => (sel === "video" ? [video1, video2] : []),
    addEventListener: () => {},
    removeEventListener: () => {},
  };

  const context = {
    console,
    document: doc,
    window: {
      location: { origin: "https://xamvn.help", href: "https://xamvn.help/threads/1/" },
      addEventListener: () => {},
      removeEventListener: () => {},
    },
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(code, context, { filename: PLAYER_CURTAIN_PATH });

  const ok = context.ChildSafePlayerCurtain.showPlayerCurtain(video1, { reason: "adult_visual" });
  assert.equal(ok, true);
  assert.equal(video1.getPauses(), 1);
  assert.equal(video1.muted, true);
  assert.equal(video2.getPauses(), 0);
  assert.equal(video2.muted, false);
});

test("[NEON-MAJOR] stopAll cleans up loadeddata/play/pause/ended and window.blur listeners with no stacking on toggle", () => {
  const coreCode = fs.readFileSync(GUARD_CORE_PATH, "utf8");
  const mediaCode = fs.readFileSync(MEDIA_GUARD_PATH, "utf8");

  const storageListeners = [];
  const windowListeners = new Map();
  let storageEnabled = true;

  const makeTrackedEl = (tagName, extra = {}) => {
    const listeners = new Map();
    const el = makeMockElement({ tagName, width: 420, height: 260, ...extra });
    el.addEventListener = (type, fn) => {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type).add(fn);
    };
    el.removeEventListener = (type, fn) => {
      const set = listeners.get(type);
      if (set) set.delete(fn);
    };
    el.listenerCount = (type) => (listeners.get(type) ? listeners.get(type).size : 0);
    return el;
  };

  // readyState: 0 -> registers loadeddata + play + pause + ended
  const videoEl = makeTrackedEl("VIDEO", { src: "https://cdn.example.com/toggle.mp4" });
  videoEl.readyState = 0;
  videoEl.videoWidth = 0;
  videoEl.paused = false;
  videoEl.ended = false;
  videoEl.pause = () => {
    videoEl.paused = true;
  };

  const iframeEl = makeTrackedEl("IFRAME", { src: "https://embed.example.com/player/2" });

  const doc = makeMockDoc();
  doc.activeElement = null;
  doc.body = {};
  doc.hidden = false;
  doc.querySelector = (sel) => (sel.includes("message-body") ? {} : null);
  doc.querySelectorAll = (sel) => {
    if (sel === "video, iframe") return [videoEl, iframeEl];
    return [];
  };

  const win = {
    location: {
      href: "https://xamvn.help/threads/toggle.88/",
      hostname: "xamvn.help",
      pathname: "/threads/toggle.88/",
      protocol: "https:",
      hash: "",
    },
    innerWidth: 1280,
    innerHeight: 800,
    addEventListener: (type, fn) => {
      if (!windowListeners.has(type)) windowListeners.set(type, new Set());
      windowListeners.get(type).add(fn);
    },
    removeEventListener: (type, fn) => {
      const set = windowListeners.get(type);
      if (set) set.delete(fn);
    },
  };
  win.top = win;
  win.self = win;

  const chrome = {
    runtime: {
      id: "ext-test-id",
      lastError: null,
      onMessage: { addListener: () => {} },
      sendMessage: (_msg, cb) => {
        if (typeof cb === "function") cb({ ok: true, data: { action: "ALLOW" } });
      },
    },
    storage: {
      local: {
        get: (_defaults, cb) => cb({ protectionEnabled: storageEnabled, visualLayer4Enabled: true }),
      },
      onChanged: { addListener: (fn) => storageListeners.push(fn) },
    },
  };

  let intervalCalls = 0;
  const context = {
    console,
    setTimeout: () => 1,
    clearTimeout: () => {},
    setInterval: () => {
      intervalCalls += 1;
      return intervalCalls;
    },
    clearInterval: () => {},
    URL,
    WeakSet,
    WeakMap,
    Set,
    Map,
    window: win,
    document: doc,
    chrome,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(coreCode, context, { filename: GUARD_CORE_PATH });
  vm.runInContext(mediaCode, context, { filename: MEDIA_GUARD_PATH });

  // Initially active: listeners attached and autoplaying video starts periodic interval
  assert.equal(videoEl.listenerCount("loadeddata"), 1);
  assert.equal(videoEl.listenerCount("play"), 1);
  assert.equal(videoEl.listenerCount("pause"), 1);
  assert.equal(videoEl.listenerCount("ended"), 1);
  assert.equal(windowListeners.get("blur").size, 1);
  assert.equal(intervalCalls, 1);

  // Toggle OFF -> stopAll() removes every listener
  storageEnabled = false;
  for (const fn of storageListeners) fn({ protectionEnabled: { newValue: false } }, "local");
  assert.equal(videoEl.listenerCount("loadeddata"), 0);
  assert.equal(videoEl.listenerCount("play"), 0);
  assert.equal(videoEl.listenerCount("pause"), 0);
  assert.equal(videoEl.listenerCount("ended"), 0);
  assert.equal(windowListeners.get("blur").size, 0);

  // Toggle ON -> exactly 1 of each listener (no stacking!)
  storageEnabled = true;
  for (const fn of storageListeners) fn({ protectionEnabled: { newValue: true } }, "local");
  assert.equal(videoEl.listenerCount("loadeddata"), 1);
  assert.equal(videoEl.listenerCount("play"), 1);
  assert.equal(videoEl.listenerCount("pause"), 1);
  assert.equal(videoEl.listenerCount("ended"), 1);
  assert.equal(windowListeners.get("blur").size, 1);
});

test("[FIX #1] media_feed_guard applyNsfwVideoBlur(iframe) neutralizes src/srcdoc to about:blank and restores on removeAllMediaBlurs", () => {
  const mg = loadMediaGuard();
  const doc = makeMockDoc();
  const attrs = {
    src: "https://embed.example.com/nsfw-player",
    srcdoc: "<video autoplay src='bad.mp4'></video>",
  };
  const parent = {
    inserted: [],
    insertBefore(node, ref) {
      this.inserted.push(node);
      ref.previousElementSibling = node;
    },
  };
  const iframeEl = {
    tagName: "IFRAME",
    classList: makeClassList([]),
    style: {},
    parentNode: parent,
    previousElementSibling: null,
    get src() {
      return attrs.src || "";
    },
    set src(val) {
      attrs.src = String(val);
    },
    getAttribute(k) {
      return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null;
    },
    setAttribute(k, v) {
      attrs[k] = String(v);
    },
    hasAttribute(k) {
      return Object.prototype.hasOwnProperty.call(attrs, k);
    },
    removeAttribute(k) {
      delete attrs[k];
    },
  };

  doc.querySelectorAll = (sel) => {
    if (sel === `.${mg.NSFW_BLUR_CLASS}`) return [iframeEl];
    return [];
  };

  mg.applyNsfwVideoBlur(iframeEl, { doc, reason: "adult_visual", hostname: "xamvn.help" });
  assert.equal(iframeEl.classList.contains(mg.NSFW_BLUR_CLASS), true);
  assert.equal(attrs.src, "about:blank");
  assert.equal(iframeEl.hasAttribute("srcdoc"), false);
  assert.equal(iframeEl.style.pointerEvents, "none");

  mg.removeAllMediaBlurs(doc);
  assert.equal(iframeEl.classList.contains(mg.NSFW_BLUR_CLASS), false);
  assert.equal(attrs.src, "https://embed.example.com/nsfw-player");
  assert.equal(attrs.srcdoc, "<video autoplay src='bad.mp4'></video>");
  assert.equal(iframeEl.style.pointerEvents, "");
});

test("[FIX #8] media_feed_guard enforces pause/mute on playing and volumechange for blurred video", () => {
  const coreCode = fs.readFileSync(GUARD_CORE_PATH, "utf8");
  const mediaCode = fs.readFileSync(MEDIA_GUARD_PATH, "utf8");
  const doc = makeMockDoc();

  const listeners = new Map();
  let pauseCalls = 0;
  const videoEl = makeMockElement({
    tagName: "VIDEO",
    src: "https://cdn.example.com/sneaky.mp4",
    width: 420,
    height: 260,
    parentNode: {
      inserted: [],
      insertBefore(node, ref) {
        this.inserted.push(node);
        ref.previousElementSibling = node;
      },
    },
  });
  videoEl.muted = false;
  videoEl.paused = false;
  videoEl.disablePictureInPicture = false;
  videoEl.pause = () => {
    pauseCalls += 1;
    videoEl.paused = true;
  };
  videoEl.addEventListener = (type, fn) => {
    if (!listeners.has(type)) listeners.set(type, []);
    listeners.get(type).push(fn);
  };
  videoEl.removeEventListener = (type, fn) => {
    const list = listeners.get(type);
    if (!list) return;
    const idx = list.indexOf(fn);
    if (idx !== -1) list.splice(idx, 1);
  };
  videoEl.dispatch = (type) => {
    for (const fn of listeners.get(type) || []) fn();
  };

  doc.activeElement = null;
  doc.body = {};
  doc.hidden = false;
  doc.querySelector = (sel) => (sel.includes("message-body") ? {} : null);
  doc.querySelectorAll = (sel) => (sel === "video, iframe" ? [videoEl] : []);

  const win = {
    location: {
      href: "https://xamvn.help/threads/leak.12/",
      hostname: "xamvn.help",
      pathname: "/threads/leak.12/",
      protocol: "https:",
      hash: "",
    },
    innerWidth: 1280,
    innerHeight: 800,
    addEventListener: () => {},
    removeEventListener: () => {},
  };
  win.top = win;
  win.self = win;

  const chrome = {
    runtime: {
      id: "ext-test-id",
      lastError: null,
      onMessage: { addListener: () => {} },
      sendMessage: (_msg, cb) => {
        if (typeof cb === "function") cb({ ok: true, data: { action: "ALLOW" } });
      },
    },
    storage: {
      local: {
        get: (_defaults, cb) => cb({ protectionEnabled: true, visualLayer4Enabled: true }),
      },
      onChanged: { addListener: () => {} },
    },
  };

  const context = {
    console,
    setTimeout: () => 1,
    clearTimeout: () => {},
    setInterval: () => 2,
    clearInterval: () => {},
    URL,
    WeakSet,
    WeakMap,
    Set,
    Map,
    window: win,
    document: doc,
    chrome,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(coreCode, context, { filename: GUARD_CORE_PATH });
  vm.runInContext(mediaCode, context, { filename: MEDIA_GUARD_PATH });

  const mg = context.__ChildSafeMediaFeedGuardTest;
  mg.applyNsfwVideoBlur(videoEl, { doc, reason: "adult_visual", hostname: "xamvn.help" });
  assert.equal(videoEl.disablePictureInPicture, true);
  assert.equal(pauseCalls, 1);
  assert.equal(videoEl.muted, true);

  // Simulate site JS resuming playback via playing event
  videoEl.paused = false;
  videoEl.muted = false;
  videoEl.dispatch("playing");
  assert.equal(pauseCalls, 2);
  assert.equal(videoEl.muted, true);

  // Simulate site JS unmuting via volumechange event
  videoEl.paused = false;
  videoEl.muted = false;
  videoEl.dispatch("volumechange");
  assert.equal(pauseCalls, 3);
  assert.equal(videoEl.muted, true);
});

test("[REGRESSION] isUgcMediaFeedPage skips anime/movie poster pages with >=3 poster cards", () => {
  const mg = loadMediaGuard();

  let capturedSelector = "";
  const makeArticleDoc = (cls) => ({
    querySelector: () => null,
    querySelectorAll: (sel) => {
      capturedSelector = sel;
      return Array.from({ length: 6 }, () => ({
        tagName: "ARTICLE",
        className: cls,
      }));
    },
  });

  // Separate media-card <article> cases -> false
  for (const cls of ["TPostMv", "poster", "movie-poster", "MovieCard", "TPostMv poster"]) {
    assert.equal(
      mg.isUgcMediaFeedPage(makeArticleDoc(cls), "https://animevietsub.zone/phim/example-a123/tap-01.html"),
      false,
      `expected false for <article class="${cls}">`
    );
  }
  assert.equal(capturedSelector.includes('[class*="post"]'), false);

  // Positive controls: realistic forum post / comment / review thread class names -> true
  for (const cls of [
    "post-body firstpost",
    "post-body has-thumbnail",
    "post-content original-poster",
    "forum-post category-anime",
    "article-card movie-review-thread",
  ]) {
    assert.equal(
      mg.isUgcMediaFeedPage(makeArticleDoc(cls), "https://forum.example.com/view/123"),
      true,
      `expected true for <article class="${cls}">`
    );
  }

  // Explicit data-testid="comment" or "post" on <article> even with poster-like class -> true
  const testIdDoc = {
    querySelector: () => null,
    querySelectorAll: () =>
      Array.from({ length: 3 }, () => ({
        tagName: "ARTICLE",
        className: "poster",
        getAttribute: (name) => (name === "data-testid" ? "comment" : null),
      })),
  };
  assert.equal(mg.isUgcMediaFeedPage(testIdDoc, "https://site.example.com/watch/1"), true);

  // Mixed DOM: 6 poster cards + 3 comments -> true
  const mixedDoc = {
    querySelector: () => null,
    querySelectorAll: () => [
      ...Array.from({ length: 6 }, () => ({ tagName: "ARTICLE", className: "TPostMv poster" })),
      ...Array.from({ length: 3 }, () => ({ tagName: "DIV", className: "comment-body" })),
    ],
  };
  assert.equal(mg.isUgcMediaFeedPage(mixedDoc, "https://site.example.com/watch/1"), true);
});

test("[REGRESSION] attachVideoGuard shares single VIDEO_PENDING_FAILSAFE_MS budget for posterless video", () => {
  const coreCode = fs.readFileSync(GUARD_CORE_PATH, "utf8");
  const mediaCode = fs.readFileSync(MEDIA_GUARD_PATH, "utf8");

  let fakeNow = 10_000;
  let nextTimerId = 1;
  const scheduled = [];
  const cleared = new Set();

  const videoEl = makeMockElement({
    tagName: "VIDEO",
    src: "https://cdn.example.com/posterless.mp4",
    width: 640,
    height: 360,
  });
  videoEl.readyState = 0;
  videoEl.videoWidth = 0;
  videoEl.paused = true;
  videoEl.ended = false;
  const videoListeners = new Map();
  videoEl.addEventListener = (type, fn) => {
    videoListeners.set(type, fn);
  };
  videoEl.removeEventListener = (type, fn) => {
    if (videoListeners.get(type) === fn) videoListeners.delete(type);
  };

  const doc = makeMockDoc();
  doc.activeElement = null;
  doc.body = {};
  doc.hidden = false;
  doc.querySelector = (sel) => (sel.includes("message-body") ? {} : null);
  doc.querySelectorAll = (sel) => (sel === "video, iframe" ? [videoEl] : []);

  const win = {
    location: {
      href: "https://xamvn.help/threads/video-budget.7/",
      hostname: "xamvn.help",
      pathname: "/threads/video-budget.7/",
      protocol: "https:",
      hash: "",
    },
    innerWidth: 1280,
    innerHeight: 800,
    addEventListener: () => {},
    removeEventListener: () => {},
  };
  win.top = win;
  win.self = win;

  const chrome = {
    runtime: {
      id: "ext-test-id",
      lastError: null,
      onMessage: { addListener: () => {} },
      sendMessage: () => {},
    },
    storage: {
      local: {
        get: (_defaults, cb) => cb({ protectionEnabled: true, visualLayer4Enabled: true }),
      },
      onChanged: { addListener: () => {} },
    },
  };

  const FakeDate = class extends Date {
    static now() {
      return fakeNow;
    }
  };

  const context = {
    console,
    Date: FakeDate,
    performance: { now: () => fakeNow },
    setTimeout: (fn, ms) => {
      const id = nextTimerId++;
      scheduled.push({ id, fn, ms, at: fakeNow });
      return id;
    },
    clearTimeout: (id) => cleared.add(id),
    setInterval: () => 1,
    clearInterval: () => {},
    URL,
    WeakSet,
    WeakMap,
    Set,
    Map,
    window: win,
    document: doc,
    chrome,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(coreCode, context, { filename: GUARD_CORE_PATH });
  vm.runInContext(mediaCode, context, { filename: MEDIA_GUARD_PATH });

  const mg = context.__ChildSafeMediaFeedGuardTest;
  // Initial pending blur uses full VIDEO_PENDING_FAILSAFE_MS (2500 ms)
  assert.equal(videoEl.classList.contains(mg.PENDING_BLUR_CLASS), true);
  assert.equal(scheduled[0].ms, mg.VIDEO_PENDING_FAILSAFE_MS);
  // Fallback timer is 800 ms
  assert.equal(scheduled[1].ms, 800);

  // Fire fallback timer at +800 ms -> initial 2500 ms timer cleared, remaining budget is 1700 ms
  fakeNow += 800;
  scheduled[1].fn();
  assert.equal(cleared.has(scheduled[0].id), true);
  const reblurTimer = scheduled.find((t, idx) => idx >= 2 && t.ms === mg.VIDEO_PENDING_FAILSAFE_MS - 800);
  assert.ok(reblurTimer, "expected re-blur timer with remaining budget");
  assert.equal(videoEl.classList.contains(mg.PENDING_BLUR_CLASS), true);
  // When that remaining timer fires, blur is removed
  reblurTimer.fn();
  assert.equal(videoEl.classList.contains(mg.PENDING_BLUR_CLASS), false);
});

test("[REGRESSION] attachVideoGuard does not re-blur when VIDEO_PENDING_FAILSAFE_MS budget is exhausted", () => {
  const coreCode = fs.readFileSync(GUARD_CORE_PATH, "utf8");
  const mediaCode = fs.readFileSync(MEDIA_GUARD_PATH, "utf8");

  let fakeNow = 20_000;
  let nextTimerId = 1;
  const scheduled = [];
  const cleared = new Set();
  const sentMessages = [];
  let onMessageListener = null;

  const videoEl = makeMockElement({
    tagName: "VIDEO",
    src: "https://cdn.example.com/slow.mp4",
    width: 640,
    height: 360,
  });
  videoEl.readyState = 0;
  videoEl.videoWidth = 0;
  videoEl.paused = true;
  videoEl.ended = false;
  videoEl.addEventListener = () => {};
  videoEl.removeEventListener = () => {};

  const doc = makeMockDoc();
  doc.activeElement = null;
  doc.body = {};
  doc.hidden = false;
  doc.querySelector = (sel) => (sel.includes("message-body") ? {} : null);
  doc.querySelectorAll = (sel) => (sel === "video, iframe" ? [videoEl] : []);

  const win = {
    location: {
      href: "https://xamvn.help/threads/video-exhausted.8/",
      hostname: "xamvn.help",
      pathname: "/threads/video-exhausted.8/",
      protocol: "https:",
      hash: "",
    },
    innerWidth: 1280,
    innerHeight: 800,
    addEventListener: () => {},
    removeEventListener: () => {},
  };
  win.top = win;
  win.self = win;

  const chrome = {
    runtime: {
      id: "ext-test-id",
      lastError: null,
      onMessage: {
        addListener: (fn) => {
          onMessageListener = fn;
        },
      },
      sendMessage: (msg) => {
        sentMessages.push(msg);
      },
    },
    storage: {
      local: {
        get: (_defaults, cb) => cb({ protectionEnabled: true, visualLayer4Enabled: true }),
      },
      onChanged: { addListener: () => {} },
    },
  };

  const FakeDate = class extends Date {
    static now() {
      return fakeNow;
    }
  };

  const context = {
    console,
    Date: FakeDate,
    performance: { now: () => fakeNow },
    setTimeout: (fn, ms) => {
      const id = nextTimerId++;
      scheduled.push({ id, fn, ms, at: fakeNow });
      return id;
    },
    clearTimeout: (id) => cleared.add(id),
    setInterval: () => 1,
    clearInterval: () => {},
    URL,
    WeakSet,
    WeakMap,
    Set,
    Map,
    window: win,
    document: doc,
    chrome,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(coreCode, context, { filename: GUARD_CORE_PATH });
  vm.runInContext(mediaCode, context, { filename: MEDIA_GUARD_PATH });

  const mg = context.__ChildSafeMediaFeedGuardTest;
  // Advance past VIDEO_PENDING_FAILSAFE_MS before fallback fires
  fakeNow += mg.VIDEO_PENDING_FAILSAFE_MS + 100;
  const timerCountBefore = scheduled.length;
  scheduled[1].fn();
  assert.equal(cleared.has(scheduled[0].id), true);
  assert.equal(videoEl.classList.contains(mg.PENDING_BLUR_CLASS), false);

  // Only the immediate scheduleFlush timer (ms === 0) should be added — no new pending failsafe timer
  const addedTimers = scheduled.slice(timerCountBefore);
  assert.equal(addedTimers.length, 1);
  assert.equal(addedTimers[0].ms, 0);

  // Video is still enqueued and sent for scanning
  addedTimers[0].fn();
  const batchMsg = sentMessages.find((m) => m && m.type === "ESCALATE_MEDIA_BATCH");
  assert.ok(batchMsg, "expected exhausted-budget video to still be enqueued for ESCALATE_MEDIA_BATCH");
  assert.equal(batchMsg.items.length, 1);

  // REBLUR_MEDIA_AFTER_FALLBACK must NOT re-blur an item without an active pending timer
  assert.equal(typeof onMessageListener, "function");
  onMessageListener(
    { type: "REBLUR_MEDIA_AFTER_FALLBACK", itemIds: [batchMsg.items[0].id] },
    { id: "ext-test-id" },
    () => {}
  );
  assert.equal(videoEl.classList.contains(mg.PENDING_BLUR_CLASS), false);
});

test("isAllowedMediaFeedUrl excludes youtube.com subdomains while allowing reddit.com", () => {
  const mg = loadMediaGuard();
  const opts = { protocol: "https:", hash: "", doc: null, win: null };

  assert.equal(mg.isAllowedMediaFeedUrl("www.youtube.com", "/watch", opts), false);
  assert.equal(mg.isAllowedMediaFeedUrl("m.youtube.com", "/watch", opts), false);
  assert.equal(mg.isAllowedMediaFeedUrl("youtube.com", "/watch", opts), false);
  assert.equal(mg.isAllowedMediaFeedUrl("WWW.YOUTUBE.COM.", "/watch", opts), false);
  assert.equal(mg.isAllowedMediaFeedUrl("YouTube.com.", "/watch", opts), false);
  assert.equal(mg.isAllowedMediaFeedUrl("notyoutube.com", "/feed", opts), true);
  assert.equal(mg.isAllowedMediaFeedUrl("youtube.com.example.com", "/feed", opts), true);
  assert.equal(mg.isAllowedMediaFeedUrl("reddit.com", "/r/pics", opts), true);
  assert.equal(mg.isAllowedMediaFeedUrl("www.reddit.com", "/r/pics", opts), true);
  assert.equal(mg.isAllowedMediaFeedUrl("facebook.com", "/feed", opts), true);
  assert.equal(mg.isAllowedMediaFeedUrl("x.com", "/home", opts), true);
});
