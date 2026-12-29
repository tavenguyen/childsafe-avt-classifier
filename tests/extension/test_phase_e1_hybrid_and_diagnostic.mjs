import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const GUARD_CORE_PATH = path.join(REPO_ROOT, "extension", "shared", "guard_core.js");
const FORUM_GUARD_PATH = path.join(REPO_ROOT, "extension", "forum_text_guard.js");
const BACKGROUND_PATH = path.join(REPO_ROOT, "extension", "background.js");

function loadCore() {
  const code = fs.readFileSync(GUARD_CORE_PATH, "utf8");
  const context = {
    console,
    URL,
    Set,
    Map,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(code, context, { filename: GUARD_CORE_PATH });
  return context.ChildSafeGuardCore;
}

function loadForumGuard(extraGlobals = {}) {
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
    ...extraGlobals,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(coreCode, context, { filename: GUARD_CORE_PATH });
  vm.runInContext(forumCode, context, { filename: FORUM_GUARD_PATH });
  return {
    core: context.ChildSafeGuardCore,
    forum: context.__ChildSafeForumGuardTest,
  };
}

function loadBackgroundHarness({
  storageData = {},
  tabsMap = new Map(),
  fetchImpl = null,
  tabDiagResponse = null,
  sendMessageImpl = null,
} = {}) {
  const code = fs.readFileSync(BACKGROUND_PATH, "utf8");
  const localStore = {
    protectionEnabled: true,
    visualLayer4Enabled: true,
    forumTextGuardEnabled: true,
    backendUrl: "https://demo-app.modal.run",
    demoAccessCode: "SECRET_DEMO_CODE_XYZ",
    ...storageData,
  };

  const fetchCalls = [];
  const defaultFetch = async (url, init) => {
    fetchCalls.push({ url, init });
    return {
      ok: true,
      status: 200,
      json: async () => ({ scores: [0.1, 0.88] }),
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
      get: async (tabId) => {
        const tab = tabsMap.get(tabId);
        if (!tab) throw new Error("Tab not found");
        return tab;
      },
      query: async () => Array.from(tabsMap.values()),
      update: async () => {},
      sendMessage: async (tabId, msg, opts) => {
        if (typeof sendMessageImpl === "function") {
          return sendMessageImpl(tabId, msg, opts);
        }
        if (tabDiagResponse && msg && msg.type === "GET_TAB_DIAGNOSTIC") {
          if (msg.target === "guard") return { guard: tabDiagResponse.guard || null };
          if (msg.target === "forum") return { forum: tabDiagResponse.forum || null };
        }
        return tabDiagResponse;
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
  vm.runInContext(code, context, { filename: BACKGROUND_PATH });
  return {
    bg: context.__ChildSafeBackgroundTest,
    fetchCalls,
  };
}

function createClassList() {
  const set = new Set();
  return {
    add: (...cls) => cls.forEach((c) => set.add(c)),
    remove: (...cls) => cls.forEach((c) => set.delete(c)),
    contains: (c) => set.has(c),
  };
}

function createMockElement({
  tagName = "DIV",
  textContent = "",
  attrs = {},
  style = {},
} = {}) {
  const attrMap = new Map(Object.entries(attrs));
  const el = {
    tagName: tagName.toUpperCase(),
    textContent,
    className: "",
    style: { ...style },
    classList: createClassList(),
    children: [],
    parentNode: null,
    previousElementSibling: null,
    nextElementSibling: null,
    getAttribute(name) {
      return attrMap.has(name) ? attrMap.get(name) : null;
    },
    setAttribute(name, value) {
      attrMap.set(name, String(value));
    },
    removeAttribute(name) {
      attrMap.delete(name);
    },
    appendChild(child) {
      child.parentNode = el;
      const prev = el.children[el.children.length - 1] || null;
      if (prev) prev.nextElementSibling = child;
      child.previousElementSibling = prev;
      el.children.push(child);
      return child;
    },
    insertBefore(node, refNode) {
      node.parentNode = el;
      const idx = el.children.indexOf(refNode);
      if (idx === -1) return el.appendChild(node);
      const prev = idx > 0 ? el.children[idx - 1] : null;
      if (prev) prev.nextElementSibling = node;
      node.previousElementSibling = prev;
      node.nextElementSibling = refNode;
      refNode.previousElementSibling = node;
      el.children.splice(idx, 0, node);
      return node;
    },
    removeChild(node) {
      const idx = el.children.indexOf(node);
      if (idx !== -1) {
        const prev = idx > 0 ? el.children[idx - 1] : null;
        const next = idx + 1 < el.children.length ? el.children[idx + 1] : null;
        if (prev) prev.nextElementSibling = next;
        if (next) next.previousElementSibling = prev;
        el.children.splice(idx, 1);
      }
      return node;
    },
    closest() {
      return null;
    },
    querySelectorAll() {
      return [];
    },
  };
  return el;
}

test("GUARD-W1: hidden password inputs do not block capture or forum guard; visible inputs block 100%", () => {
  const { core, forum } = loadForumGuard();

  const hiddenDisplayNone = {
    offsetWidth: 0,
    offsetHeight: 0,
    getBoundingClientRect: () => ({ width: 0, height: 0 }),
    getAttribute: () => null,
    closest: () => null,
    _computed: { display: "none", visibility: "visible", opacity: "1" },
  };
  const hiddenAria = {
    offsetWidth: 200,
    offsetHeight: 36,
    getBoundingClientRect: () => ({ width: 200, height: 36 }),
    getAttribute: (name) => (name === "aria-hidden" ? "true" : null),
    closest: () => null,
    _computed: { display: "block", visibility: "visible", opacity: "1" },
  };
  const hiddenZeroRect = {
    offsetWidth: 100,
    offsetHeight: 20,
    getBoundingClientRect: () => ({ width: 0, height: 0 }),
    getAttribute: () => null,
    closest: () => null,
    _computed: { display: "block", visibility: "visible", opacity: "1" },
  };
  const visibleInput = {
    offsetWidth: 200,
    offsetHeight: 36,
    getBoundingClientRect: () => ({ width: 200, height: 36 }),
    getAttribute: () => null,
    closest: () => null,
    _computed: { display: "block", visibility: "visible", opacity: "1" },
  };

  const mockWin = {
    getComputedStyle: (el) => el._computed || { display: "block", visibility: "visible", opacity: "1" },
  };

  const hiddenDoc = {
    visibilityState: "visible",
    querySelectorAll: () => [hiddenDisplayNone, hiddenAria, hiddenZeroRect],
  };

  const visCheckHidden = core.findVisibleSensitiveInputs(hiddenDoc, mockWin);
  assert.deepEqual(
    { ...visCheckHidden },
    {
      hasVisible: false,
      visibleCount: 0,
      hiddenCount: 3,
    }
  );
  assert.equal(
    core.isSensitivePageForCapture("xamvn.help", "/threads/test.1/", {
      doc: hiddenDoc,
      win: mockWin,
    }),
    false
  );
  const diagHidden = core.diagnosePrivacyGate("xamvn.help", "/threads/test.1/", {
    doc: hiddenDoc,
    win: mockWin,
  });
  assert.equal(diagHidden.passed, true);
  assert.equal(diagHidden.reason, "ok");
  assert.equal(diagHidden.hiddenSensitiveInputsIgnored, 3);
  assert.equal(diagHidden.visibleSensitiveInputs, 0);

  const visibleDoc = {
    visibilityState: "visible",
    querySelectorAll: () => [hiddenDisplayNone, visibleInput],
  };
  const diagVisible = core.diagnosePrivacyGate("xamvn.help", "/threads/test.1/", {
    doc: visibleDoc,
    win: mockWin,
  });
  assert.equal(diagVisible.passed, false);
  assert.equal(diagVisible.reason, "visible_sensitive_input");
  assert.equal(diagVisible.hiddenSensitiveInputsIgnored, 1);
  assert.equal(diagVisible.visibleSensitiveInputs, 1);
  assert.equal(
    core.isSensitivePageForCapture("xamvn.help", "/threads/test.1/", {
      doc: visibleDoc,
      win: mockWin,
    }),
    true
  );

  // Also verify forum guard allow check respects GUARD-W1 via window.getComputedStyle
  const { forum: forumWithWin } = loadForumGuard({ window: mockWin });
  assert.equal(
    forumWithWin.isAllowedForumHost("xamvn.help", "/threads/test.1/", {
      doc: hiddenDoc,
    }),
    true
  );
  assert.equal(
    forumWithWin.isAllowedForumHost("xamvn.help", "/threads/test.1/", {
      doc: visibleDoc,
    }),
    false
  );

  // Minimal stub without layout/style APIs fails closed (returns true)
  assert.equal(core.isElementVisibleForPrivacy({}, null), true);
  assert.ok(forum);
});

test("PE-W7: non-forum app changelog is not scanned by <main> fallback; XenForo forum is detected", () => {
  const { forum } = loadForumGuard();

  const mainEl = createMockElement({ tagName: "MAIN" });
  const changelogLine = createMockElement({
    tagName: "P",
    textContent: "Cập nhật 28 Sound Meme tiếng Việt cực bựa vcl trong game Ma Sói",
  });
  mainEl.appendChild(changelogLine);
  mainEl.querySelectorAll = (sel) => (sel === "p, div, li" ? [changelogLine] : []);

  const appDoc = {
    head: createMockElement({ tagName: "HEAD" }),
    documentElement: createMockElement({ tagName: "HTML" }),
    getElementById: () => null,
    createElement: (tag) => createMockElement({ tagName: tag }),
    querySelector: () => null,
    querySelectorAll: (sel) =>
      sel === 'main, article, [role="main"]' ? [mainEl] : [],
  };

  assert.equal(
    forum.isForumDiscussionContext(
      appDoc,
      "https://werewolf-moderator-9nj8.onrender.com/"
    ),
    false
  );
  const appScan = forum.scanCommentElements(appDoc, {
    doc: appDoc,
    url: "https://werewolf-moderator-9nj8.onrender.com/",
  });
  assert.equal(appScan.blurredCount, 0);
  assert.equal(changelogLine.classList.contains(forum.BLUR_CLASS), false);

  // URL marker (/threads/) triggers forum context
  assert.equal(
    forum.isForumDiscussionContext(appDoc, "https://xamvn.help/threads/abc.123/"),
    true
  );

  // XenForo DOM marker (html[data-app="public"]) triggers forum context even on /
  const xenforoDoc = {
    querySelector: (sel) => (sel === 'html[data-app="public"]' ? {} : null),
    querySelectorAll: () => [],
  };
  assert.equal(
    forum.isForumDiscussionContext(xenforoDoc, "https://xamvn.help/"),
    true
  );

  // >= 3 repeated article/post blocks trigger forum context
  const feedDoc = {
    querySelector: () => null,
    querySelectorAll: (sel) =>
      sel.includes("article") ? [{}, {}, {}] : [],
  };
  assert.equal(
    forum.isForumDiscussionContext(feedDoc, "https://example-forum.org/"),
    true
  );
});

test("PE-W8: flex-safe badge sets nowrap & flexWrap and removeAllBlurs restores parent state", () => {
  const createdStyles = [];
  const rowParent = createMockElement({
    tagName: "DIV",
    style: { display: "flex", flexWrap: "nowrap" },
  });
  const commentEl = createMockElement({
    tagName: "P",
    textContent: "bình luận này chứa từ địt mẹ rất phản cảm",
  });
  rowParent.appendChild(commentEl);

  const mockWin = {
    getComputedStyle: (el) =>
      el === rowParent
        ? { display: "flex", flexWrap: el.style.flexWrap || "nowrap" }
        : { display: "block" },
  };

  const doc = {
    defaultView: mockWin,
    head: createMockElement({ tagName: "HEAD" }),
    documentElement: createMockElement({ tagName: "HTML" }),
    getElementById: (id) => createdStyles.find((s) => s.id === id) || null,
    createElement: (tag) => {
      const node = createMockElement({ tagName: tag });
      if (tag === "style") createdStyles.push(node);
      return node;
    },
    querySelector: () => null,
    querySelectorAll: (sel) => {
      if (sel === ".message-body .bbWrapper") return [commentEl];
      if (sel === ".childsafe-forum-blur") {
        return commentEl.classList.contains("childsafe-forum-blur")
          ? [commentEl]
          : [];
      }
      if (sel === '[data-childsafe-forum-badge="1"]') {
        return rowParent.children.filter(
          (c) => c.getAttribute("data-childsafe-forum-badge") === "1"
        );
      }
      if (sel === "[data-childsafe-orig-flex-wrap]") {
        return rowParent.getAttribute("data-childsafe-orig-flex-wrap") !== null
          ? [rowParent]
          : [];
      }
      return [];
    },
  };

  const { forum } = loadForumGuard({ window: mockWin });
  const res = forum.scanCommentElements(doc, {
    doc,
    url: "https://xamvn.help/threads/1/",
  });
  assert.equal(res.blurredCount, 1);
  assert.equal(commentEl.classList.contains(forum.BLUR_CLASS), true);

  const badge = rowParent.children.find(
    (c) => c.getAttribute(forum.BADGE_ATTR) === "1"
  );
  assert.ok(badge, "badge must be inserted");
  assert.equal(badge.style.whiteSpace, "nowrap");
  assert.equal(badge.style.flex, "0 0 auto");
  assert.equal(rowParent.style.flexWrap, "wrap");
  assert.equal(rowParent.getAttribute(forum.ORIG_FLEX_WRAP_ATTR), "nowrap");

  assert.ok(createdStyles[0].textContent.includes("white-space: nowrap"));
  assert.ok(createdStyles[0].textContent.includes("width: max-content"));

  forum.removeAllBlurs(doc);
  assert.equal(commentEl.classList.contains(forum.BLUR_CLASS), false);
  assert.equal(
    rowParent.children.some((c) => c.getAttribute(forum.BADGE_ATTR) === "1"),
    false
  );
  assert.equal(rowParent.style.flexWrap, "nowrap");
  assert.equal(rowParent.getAttribute(forum.ORIG_FLEX_WRAP_ATTR), null);
});

test("scrubPiiFromComment strips URLs, emails, @mentions, phones, and long numbers", () => {
  const { forum } = loadForumGuard();
  const raw =
    'Liên hệ "@nguyen_van_a" [@other_user] qua user.name@example.com hoặc https://evil.test/a?b=1 www.foo.bar gọi 0912-345-678 mã 123456789 nhé!';
  const scrubbed = forum.scrubPiiFromComment(raw);

  assert.equal(scrubbed.includes("@nguyen_van_a"), false);
  assert.equal(scrubbed.includes("@other_user"), false);
  assert.equal(scrubbed.includes("example.com"), false);
  assert.equal(scrubbed.includes("https://"), false);
  assert.equal(scrubbed.includes("www.foo.bar"), false);
  assert.equal(scrubbed.includes("0912"), false);
  assert.equal(scrubbed.includes("123456789"), false);
  assert.ok(scrubbed.length <= 280);
  assert.ok(scrubbed.includes("Liên hệ"));
});

test("background handleInferTextBatch enforces private-host blocks, URL-mismatch TOCTOU, public forums, credentials omit, and 3-header allowlist", async () => {
  const tabsMap = new Map([
    [1, { id: 1, url: "https://mail.google.com/mail/u/0/#inbox", active: true }],
    [2, { id: 2, url: "http://192.168.1.1/status", active: true }],
    [3, { id: 3, url: "https://www.facebook.com/messages/t/123", active: true }],
    [4, { id: 4, url: "https://www.reddit.com/r/vietnam/comments/abc/", active: true }],
    [5, { id: 5, url: "https://xamvn.help/threads/test.1/", active: true }],
  ]);

  const { bg, fetchCalls } = loadBackgroundHarness({ tabsMap });

  // Blocked private hosts
  for (const tabId of [1, 2, 3]) {
    const tab = tabsMap.get(tabId);
    const res = await bg.handleInferTextBatch(
      { type: "INFER_TEXT_BATCH", texts: ["hello world test comment"], lang: "auto" },
      { id: "ext-test-id", frameId: 0, tab: { id: tabId, url: tab.url } }
    );
    assert.equal(res.ok, false);
    assert.equal(res.error_code, "SENSITIVE_URL_BLOCKED");
  }

  // SPA TOCTOU URL mismatch (sender.tab.url !== initialTab.url)
  const mismatchRes = await bg.handleInferTextBatch(
    { type: "INFER_TEXT_BATCH", texts: ["hello world test comment"], lang: "auto" },
    { id: "ext-test-id", frameId: 0, tab: { id: 5, url: "https://evil.example/other" } }
  );
  assert.equal(mismatchRes.ok, false);
  assert.equal(mismatchRes.status, 403);
  assert.equal(mismatchRes.error_code, "URL_MISMATCH");

  assert.equal(fetchCalls.length, 0);

  // Allowed public forum hosts (reddit.com/r/vietnam & xamvn.help/threads/1)
  for (const tabId of [4, 5]) {
    const tab = tabsMap.get(tabId);
    const res = await bg.handleInferTextBatch(
      {
        type: "INFER_TEXT_BATCH",
        texts: ["Bình luận kiểm tra trên diễn đàn công khai"],
        lang: "auto",
      },
      { id: "ext-test-id", frameId: 0, tab: { id: tabId, url: tab.url } }
    );
    assert.equal(res.ok, true);
    assert.equal(res.status, 200);
  }

  assert.equal(fetchCalls.length, 2);
  for (const call of fetchCalls) {
    assert.equal(call.url, "https://demo-app.modal.run/api/v1/infer/text-batch");
    assert.equal(call.init.method, "POST");
    assert.equal(call.init.credentials, "omit");
    assert.equal(call.init.cache, "no-store");
    assert.equal(call.init.referrerPolicy, "no-referrer");
    const headerKeys = Object.keys(call.init.headers).sort();
    assert.deepEqual(headerKeys, ["Content-Type", "X-Demo-Code"]);
  }
});

test("background handleGetTabDiagnostic merges dual-target guard & forum responses without leaking demoAccessCode", async () => {
  const tabsMap = new Map([
    [10, { id: 10, url: "https://xamvn.help/threads/1/", active: true }],
  ]);
  const calls = [];

  const { bg } = loadBackgroundHarness({
    tabsMap,
    storageData: { demoAccessCode: "TOP_SECRET_DEMO_CODE_999" },
    sendMessageImpl: async (tabId, msg, opts) => {
      calls.push({ tabId, target: msg.target, frameId: opts && opts.frameId });
      if (msg.target === "guard") {
        return {
          guard: {
            privacyGate: { passed: true, reason: "ok", hiddenSensitiveInputsIgnored: 2, visibleSensitiveInputs: 0 },
            domScore: { t1: 0, t2: 0, t3: 0, t4: 0, t5: 0, t6: 0, total: 0 },
            isVisualSafeCached: false,
            lastVisualScan: null,
            episodeTier: "clean",
            curtainActive: false,
          },
        };
      }
      if (msg.target === "forum") {
        return {
          forum: {
            allowed: true,
            reason: "ok",
            forumContext: true,
            candidates: 12,
            blurredCount: 2,
            sexualCount: 1,
            escalated: false,
            aiCalls: 1,
            aiSkippedCold: 0,
          },
        };
      }
      return null;
    },
  });

  // Content script sender rejected
  const denied = await bg.handleGetTabDiagnostic(
    { type: "GET_TAB_DIAGNOSTIC" },
    { id: "ext-test-id", tab: { id: 10 } }
  );
  assert.equal(denied.ok, false);
  assert.equal(denied.status, 403);

  // Popup sender allowed -> queries BOTH guard and forum on frameId 0
  const res = await bg.handleGetTabDiagnostic(
    { type: "GET_TAB_DIAGNOSTIC", tabId: 10 },
    { id: "ext-test-id" }
  );
  assert.equal(res.ok, true);
  const serialized = JSON.stringify(res);
  assert.equal(serialized.includes("TOP_SECRET_DEMO_CODE_999"), false);
  assert.equal(serialized.includes("demoAccessCode"), false);
  assert.equal(res.data.hostname, "xamvn.help");
  assert.equal(res.data.sw.allowedForumTextUrl, true);
  assert.equal(res.data.guard.privacyGate.hiddenSensitiveInputsIgnored, 2);
  assert.equal(res.data.forum.blurredCount, 2);
  assert.deepEqual(
    calls.map((c) => `${c.target}@${c.frameId}`).sort(),
    ["forum@0", "guard@0", "media@0"]
  );
});

test("refineWithHybridAi handles cold_modal, softOnly unblur + sexualCount decrement + flex restore, >=0.72 blur, and toggle-off mid-flight", () => {
  const pendingCallbacks = [];
  const chromeMock = {
    runtime: {
      id: "ext-test-id",
      lastError: null,
      sendMessage: (_msg, cb) => {
        pendingCallbacks.push(cb);
      },
    },
  };

  const createdStyles = [];
  const rowParent = createMockElement({
    tagName: "DIV",
    style: { display: "flex", flexWrap: "nowrap" },
  });
  const softEl = createMockElement({
    tagName: "P",
    textContent: "em này phục vụ nhiệt tình phòng sạch thoáng mát lắm",
  });
  const cleanImplicitEl = createMockElement({
    tagName: "P",
    textContent: "bình luận ẩn ý gạ gẫm rất khó chịu với người đọc",
  });
  rowParent.appendChild(softEl);
  rowParent.appendChild(cleanImplicitEl);

  const mockWin = {
    getComputedStyle: (el) =>
      el === rowParent
        ? { display: "flex", flexWrap: el.style.flexWrap || "nowrap" }
        : { display: "block" },
  };

  const doc = {
    defaultView: mockWin,
    head: createMockElement({ tagName: "HEAD" }),
    documentElement: createMockElement({ tagName: "HTML" }),
    getElementById: (id) => createdStyles.find((s) => s.id === id) || null,
    createElement: (tag) => {
      const node = createMockElement({ tagName: tag });
      if (tag === "style") createdStyles.push(node);
      return node;
    },
    querySelector: () => null,
    querySelectorAll: (sel) => {
      if (sel === ".message-body .bbWrapper") return [softEl, cleanImplicitEl];
      return [];
    },
  };

  const { forum } = loadForumGuard({ window: mockWin, chrome: chromeMock });
  const scanRes = forum.scanCommentElements(doc, {
    doc,
    url: "https://xamvn.help/threads/1/",
  });
  assert.equal(scanRes.blurredCount, 1);
  assert.equal(scanRes.sexualCount, 1);
  // softOnly must come before clean comments (MINOR-6)
  assert.equal(scanRes.aiCandidates[0].softOnly, true);
  assert.equal(scanRes.aiCandidates[0].sexualMatch, true);
  assert.equal(scanRes.aiCandidates[1].softOnly, false);

  // 1) cold_modal -> keeps local Tier D1 state and increments aiSkippedCold
  const diag = { blurredCount: 1, sexualCount: 1, aiCalls: 0, aiSkippedCold: 0 };
  let totalSexual = 1;
  let valid = true;
  forum.refineWithHybridAi(
    scanRes.aiCandidates,
    doc,
    diag,
    () => valid,
    () => {
      totalSexual = Math.max(0, totalSexual - 1);
      diag.sexualCount = totalSexual;
    }
  );
  pendingCallbacks.shift()({ ok: true, data: { skipped: true, reason: "cold_modal" } });
  assert.equal(diag.aiSkippedCold, 1);
  assert.equal(softEl.classList.contains(forum.BLUR_CLASS), true);
  assert.equal(cleanImplicitEl.classList.contains(forum.BLUR_CLASS), false);

  // 2) Toggle OFF mid-flight -> response ignored
  forum.refineWithHybridAi(
    scanRes.aiCandidates,
    doc,
    diag,
    () => valid,
    () => {
      totalSexual = Math.max(0, totalSexual - 1);
      diag.sexualCount = totalSexual;
    }
  );
  valid = false;
  pendingCallbacks.shift()({ ok: true, data: { scores: [0.05, 0.95] } });
  assert.equal(softEl.classList.contains(forum.BLUR_CLASS), true);
  assert.equal(cleanImplicitEl.classList.contains(forum.BLUR_CLASS), false);

  // 3) Valid response -> softOnly (< 0.40) unblurred + sexualCount decremented + flex parent restored; clean (>= 0.72) blurred
  valid = true;
  forum.refineWithHybridAi(
    scanRes.aiCandidates,
    doc,
    diag,
    () => valid,
    () => {
      totalSexual = Math.max(0, totalSexual - 1);
      diag.sexualCount = totalSexual;
    }
  );
  pendingCallbacks.shift()({ ok: true, data: { scores: [0.12, 0.89] } });
  assert.equal(softEl.classList.contains(forum.BLUR_CLASS), false);
  assert.equal(totalSexual, 0);
  assert.equal(diag.sexualCount, 0);
  assert.equal(cleanImplicitEl.classList.contains(forum.BLUR_CLASS), true);
  assert.equal(rowParent.getAttribute(forum.ORIG_FLEX_WRAP_ATTR), "nowrap");

  // Unblurring the last remaining badge restores parent flexWrap
  forum.aiScoreCache.clear();
  rowParent.children = rowParent.children.filter(
    (c) => c !== cleanImplicitEl && c.getAttribute(forum.BADGE_ATTR) !== "1"
  );
  softEl.classList.add(forum.BLUR_CLASS);
  rowParent.appendChild(
    Object.assign(createMockElement({ tagName: "DIV", attrs: { [forum.BADGE_ATTR]: "1" } }), {
      nextElementSibling: softEl,
    })
  );
  softEl.previousElementSibling = rowParent.children[rowParent.children.length - 1];
  forum.refineWithHybridAi(
    [scanRes.aiCandidates[0]],
    doc,
    diag,
    () => true,
    () => {}
  );
  pendingCallbacks.shift()({ ok: true, data: { scores: [0.08] } });
  assert.equal(softEl.classList.contains(forum.BLUR_CLASS), false);
  assert.equal(rowParent.style.flexWrap, "nowrap");
  assert.equal(rowParent.getAttribute(forum.ORIG_FLEX_WRAP_ATTR), null);
});
