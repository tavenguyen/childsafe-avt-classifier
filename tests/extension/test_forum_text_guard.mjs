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
const MANIFEST_PATH = path.join(REPO_ROOT, "extension", "manifest.json");
const POPUP_HTML_PATH = path.join(REPO_ROOT, "extension", "popup.html");
const POPUP_JS_PATH = path.join(REPO_ROOT, "extension", "popup.js");
const BACKGROUND_PATH = path.join(REPO_ROOT, "extension", "background.js");

function loadForumGuard(options = {}) {
  const coreCode = fs.readFileSync(GUARD_CORE_PATH, "utf8");
  const code = fs.readFileSync(FORUM_GUARD_PATH, "utf8");
  const context = {
    console,
    setTimeout,
    clearTimeout,
    URL,
    WeakSet,
    Set,
    Map,
    globalThis: null,
    ...options.globals,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(coreCode, context, { filename: GUARD_CORE_PATH });
  vm.runInContext(code, context, { filename: FORUM_GUARD_PATH });
  return context.__ChildSafeForumGuardTest;
}

function createClassList() {
  const set = new Set();
  return {
    add: (...cls) => cls.forEach((c) => set.add(c)),
    remove: (...cls) => cls.forEach((c) => set.delete(c)),
    contains: (c) => set.has(c),
    toArray: () => Array.from(set),
  };
}

function createMockElement({
  tagName = "DIV",
  textContent = "",
  className = "",
  attrs = {},
  children = [],
  parentNode = null,
  ancestorTags = [],
} = {}) {
  const attrMap = new Map(Object.entries(attrs));
  const el = {
    tagName: tagName.toUpperCase(),
    textContent,
    className,
    classList: createClassList(),
    children,
    parentNode,
    previousElementSibling: null,
    nextElementSibling: null,
    getAttribute(name) {
      return attrMap.has(name) ? attrMap.get(name) : null;
    },
    setAttribute(name, value) {
      attrMap.set(name, String(value));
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
      if (idx === -1) {
        return el.appendChild(node);
      }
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
    closest(selector) {
      const tokens = selector.split(",").map((s) => s.trim().toLowerCase());
      for (const anc of ancestorTags) {
        if (tokens.includes(anc.toLowerCase())) return { tagName: anc.toUpperCase() };
        if (
          anc.startsWith("[contenteditable") &&
          tokens.some((t) => t.startsWith("[contenteditable"))
        ) {
          return { tagName: "DIV" };
        }
      }
      return null;
    },
  };
  for (const c of children) {
    c.parentNode = el;
  }
  return el;
}

function createMockDoc(selectorMap = {}) {
  const head = createMockElement({ tagName: "HEAD" });
  const elementsById = new Map();
  const badges = [];
  const blurred = [];

  const doc = {
    head,
    documentElement: head,
    getElementById(id) {
      return elementsById.get(id) || null;
    },
    createElement(tagName) {
      const el = createMockElement({ tagName });
      const origSet = el.setAttribute;
      el.setAttribute = (k, v) => {
        origSet(k, v);
        if (k === "data-childsafe-forum-badge" && v === "1") {
          badges.push(el);
        }
      };
      const origIdDesc = Object.getOwnPropertyDescriptor(el, "id");
      if (!origIdDesc) {
        let idVal = "";
        Object.defineProperty(el, "id", {
          get: () => idVal,
          set: (v) => {
            idVal = v;
            elementsById.set(v, el);
          },
        });
      }
      const origAdd = el.classList.add;
      el.classList.add = (...cls) => {
        origAdd(...cls);
        if (cls.includes("childsafe-forum-blur")) blurred.push(el);
      };
      return el;
    },
    querySelector(selector) {
      if (selectorMap.__hasPassword && selector.includes('type="password"')) {
        return createMockElement({ tagName: "INPUT" });
      }
      return null;
    },
    querySelectorAll(selector) {
      if (selector === ".childsafe-forum-blur") {
        return selectorMap.__allElements
          ? selectorMap.__allElements.filter((e) => e.classList.contains("childsafe-forum-blur"))
          : blurred;
      }
      if (selector === '[data-childsafe-forum-badge="1"]') {
        return badges.slice();
      }
      return selectorMap[selector] || [];
    },
  };
  return { doc, head, badges };
}

test("deobfuscateForumText strips zero-width, collapses elongated & intra-word separators", () => {
  const guard = loadForumGuard();
  assert.equal(guard.deobfuscateForumText("đ\u200bị\u200bt"), "địt");
  assert.equal(guard.deobfuscateForumText("đ.ị.t m.ẹ"), "địt mẹ");
  assert.equal(guard.deobfuscateForumText("v.c.l"), "vcl");
  assert.equal(guard.deobfuscateForumText("địtttt"), "địt");
  assert.equal(guard.deobfuscateForumText("lồnnnn"), "lồn");
  assert.equal(guard.deobfuscateForumText("fuuuuck"), "fuck");
});

test("Recall: catches accented VN profanity, obfuscated tokens, and EN explicit", () => {
  const guard = loadForumGuard();
  const cases = [
    "địt mẹ mày nói chuyện kiểu gì thế",
    "cái lồn gì đang xảy ra vậy",
    "thằng này đầu buồi thật sự",
    "đ.ị.t m.ẹ bọn này",
    "v.c.l thật chứ",
    "hai đứa này ch*ch nhau suốt ngày",
    "bực mình địtttt luôn",
    "đ\u200bị\u200bt nhau giữa đường",
    "what the fuck is wrong with you",
    "stop sending me send nudes requests",
  ];
  for (const text of cases) {
    const res = guard.scoreForumText(text);
    assert.equal(res.shouldBlur, true, `Expected blur for: ${text}`);
    assert.ok(res.score >= 3, `Expected score >= 3 for: ${text} (got ${res.score})`);
  }
});

test("Recall: catches explicit sexual and compositional soft-axis forum comments (RD-1)", () => {
  const guard = loadForumGuard();
  const cases = [
    "em này vú to mông to nhìn muốn chịch",
    "xin link clip nóng full không che",
    "nhìn cặp giò trắng muốn đè ra làm vài nháy",
    "em này phục vụ nhiệt tình 500k phòng sạch",
    "anh em có pass rau sạch khu vực này không",
  ];
  for (const text of cases) {
    const res = guard.scoreForumText(text);
    assert.equal(res.shouldBlur, true, `Expected blur for: ${text} (${JSON.stringify(res)})`);
    assert.equal(res.sexualMatch, true, `Expected sexualMatch=true for: ${text}`);
  }
});

test("0% Scunthorpe / False Positive on clean VN text and safe contexts", () => {
  const guard = loadForumGuard();
  const cleanCases = [
    "căn nhà rất lớn và thoáng mát",
    "cách làm bài tập toán lớp 5 rất dễ",
    "cục gạch này nặng quá",
    "cây bút bi xanh này viết rất êm",
    "rau sạch trồng ở Đà Lạt tươi ngon lắm",
    "quán ăn này hàng ngon giá rẻ",
    "phục vụ nhiệt tình 500k cho bữa tiệc sinh nhật",
    "chia sẻ link full tài liệu ôn thi đại học",
    "bác sĩ tư vấn giáo dục giới tính và sức khỏe sinh sản",
    "con bướm bay qua vườn hoa rất đẹp",
    "tiếng con chim hót buổi sáng nghe vui tai",
  ];
  for (const text of cleanCases) {
    const res = guard.scoreForumText(text);
    assert.equal(
      res.shouldBlur,
      false,
      `False positive on: "${text}" -> ${JSON.stringify(res)}`
    );
  }
});

test("PD-W3: isAllowedForumHost blocks private chat, mail, banks, LAN IPs, password pages", () => {
  const guard = loadForumGuard();
  const blocked = [
    ["mail.google.com", "/mail/u/0/"],
    ["messenger.com", "/t/123"],
    ["zalo.me", "/chat"],
    ["discord.com", "/channels/1/2"],
    ["docs.google.com", "/document/d/abc"],
    ["drive.google.com", "/drive/my-drive"],
    ["vietcombank.com.vn", "/"],
    ["192.168.1.1", "/"],
    ["10.0.0.5", "/forum"],
    ["localhost", "/thread/1"],
    ["example-forum.org", "/messages"],
    ["example-forum.org", "/inbox"],
  ];
  for (const [host, pathname] of blocked) {
    assert.equal(
      guard.isAllowedForumHost(host, pathname),
      false,
      `Expected blocked host/path: ${host}${pathname}`
    );
  }

  // Page containing input[type="password"] must be skipped
  const { doc: pwDoc } = createMockDoc({ __hasPassword: true });
  assert.equal(
    guard.isAllowedForumHost("unknown-forum.xyz", "/thread/1", { doc: pwDoc }),
    false
  );

  // Non-http(s) protocol skipped
  assert.equal(
    guard.isAllowedForumHost("unknown-forum.xyz", "/thread/1", { protocol: "chrome:" }),
    false
  );

  // Public community forums allowed for local per-comment blur
  assert.equal(guard.isAllowedForumHost("reddit.com", "/r/vietnam/comments/abc"), true);
  assert.equal(guard.isAllowedForumHost("voz.vn", "/t/thao-luan.12345/"), true);
  assert.equal(guard.isAllowedForumHost("unknown-forum.xyz", "/thread/1"), true);
});

test("PD-W2: DOM scan skips form/code/nav elements and blurs only violating comment", () => {
  const guard = loadForumGuard();

  const parent = createMockElement({ tagName: "DIV" });
  const badComment = createMockElement({
    tagName: "DIV",
    textContent: "em này vú to mông to nhìn muốn chịch lắm",
    parentNode: parent,
  });
  const goodComment = createMockElement({
    tagName: "DIV",
    textContent: "bài viết chia sẻ cách làm bài tập rất hữu ích",
    parentNode: parent,
  });
  parent.appendChild(badComment);
  parent.appendChild(goodComment);

  const skippedTextarea = createMockElement({
    tagName: "TEXTAREA",
    textContent: "địt mẹ mày test typing in textarea",
  });
  const skippedEditable = createMockElement({
    tagName: "DIV",
    textContent: "địt mẹ mày test contenteditable",
    ancestorTags: ["[contenteditable]"],
  });
  const skippedCode = createMockElement({
    tagName: "CODE",
    textContent: "const x = 'địt mẹ mày in code block';",
  });
  const skippedPre = createMockElement({
    tagName: "PRE",
    textContent: "địt mẹ mày in preformatted block",
  });
  const skippedNav = createMockElement({
    tagName: "P",
    textContent: "địt mẹ mày inside nav element",
    ancestorTags: ["nav"],
  });
  const skippedHeader = createMockElement({
    tagName: "P",
    textContent: "địt mẹ mày inside header element",
    ancestorTags: ["header"],
  });
  const skippedFooter = createMockElement({
    tagName: "P",
    textContent: "địt mẹ mày inside footer element",
    ancestorTags: ["footer"],
  });

  const allNodes = [
    badComment,
    goodComment,
    skippedTextarea,
    skippedEditable,
    skippedCode,
    skippedPre,
    skippedNav,
    skippedHeader,
    skippedFooter,
  ];
  const { doc, badges } = createMockDoc({
    ".message-body .bbWrapper": allNodes,
    __allElements: allNodes,
  });

  const scannedSet = new WeakSet();
  const res = guard.scanCommentElements(doc, { scannedSet, doc });

  assert.equal(res.blurredCount, 1);
  assert.equal(res.sexualCount, 1);
  assert.equal(badComment.classList.contains(guard.BLUR_CLASS), true);
  assert.equal(goodComment.classList.contains(guard.BLUR_CLASS), false);
  assert.equal(badges.length, 1);
  assert.match(badges[0].textContent, /ChildSafe/);

  for (const skipped of [
    skippedTextarea,
    skippedEditable,
    skippedCode,
    skippedPre,
    skippedNav,
    skippedHeader,
    skippedFooter,
  ]) {
    assert.equal(skipped.classList.contains(guard.BLUR_CLASS), false);
  }

  // WeakSet prevents re-scanning on second pass
  const res2 = guard.scanCommentElements(doc, { scannedSet, doc });
  assert.equal(res2.scannedCount, 0);
  assert.equal(res2.blurredCount, 0);

  // removeAllBlurs unblurs and removes badge
  guard.removeAllBlurs(doc);
  assert.equal(badComment.classList.contains(guard.BLUR_CLASS), false);
  assert.equal(badges.length, 1);
  assert.equal(parent.children.includes(badges[0]), false);
});

test("RD-1: universal structural fallback detects comments in custom <main> layout", () => {
  const guard = loadForumGuard();
  const mainEl = createMockElement({ tagName: "MAIN" });
  const wrapper = createMockElement({ tagName: "DIV" });
  const badLeaf = createMockElement({
    tagName: "P",
    textContent: "nhìn cặp giò trắng muốn đè ra làm vài nháy",
  });
  const goodLeaf = createMockElement({
    tagName: "P",
    textContent: "hôm nay thời tiết ở Hà Nội thật dễ chịu",
  });
  wrapper.appendChild(badLeaf);
  wrapper.appendChild(goodLeaf);
  mainEl.appendChild(wrapper);

  // Custom querySelectorAll for main container fallback
  const { doc } = createMockDoc({
    "main, article, [role=\"main\"]": [mainEl],
    __allElements: [wrapper, badLeaf, goodLeaf],
  });
  mainEl.querySelectorAll = (sel) => (sel === "p, div, li" ? [wrapper, badLeaf, goodLeaf] : []);

  const res = guard.scanCommentElements(doc, { doc });
  assert.equal(res.blurredCount, 1);
  assert.equal(wrapper.classList.contains(guard.BLUR_CLASS), false);
  assert.equal(badLeaf.classList.contains(guard.BLUR_CLASS), true);
  assert.equal(goodLeaf.classList.contains(guard.BLUR_CLASS), false);
});

test("PD-W4: shouldEscalateForumPage only escalates unknown forums with >= 5 sexual comments", () => {
  const guard = loadForumGuard();
  assert.equal(guard.shouldEscalateForumPage("mirror-18-la.xyz", 4), false);
  assert.equal(guard.shouldEscalateForumPage("mirror-18-la.xyz", 5), true);
  assert.equal(guard.shouldEscalateForumPage("mirror-18-la.xyz", 9), true);

  // General community allowlist must NEVER trigger full-page block
  assert.equal(guard.shouldEscalateForumPage("reddit.com", 10), false);
  assert.equal(guard.shouldEscalateForumPage("www.reddit.com", 10), false);
  assert.equal(guard.shouldEscalateForumPage("voz.vn", 10), false);
  assert.equal(guard.shouldEscalateForumPage("facebook.com", 10), false);
  assert.equal(guard.shouldEscalateForumPage("x.com", 10), false);
  assert.equal(guard.shouldEscalateForumPage("tinhte.vn", 10), false);
});

test("manifest, popup, and background wire forum_text_guard.js consistently", () => {
  const manifest = JSON.parse(fs.readFileSync(MANIFEST_PATH, "utf8"));
  const cs = manifest.content_scripts.find(
    (entry) => Array.isArray(entry.js) && entry.js.includes("forum_text_guard.js")
  );
  assert.ok(cs, "manifest.json must include forum_text_guard.js content script");
  assert.deepEqual(cs.js, ["shared/guard_core.js", "forum_text_guard.js"]);
  assert.equal(cs.run_at, "document_idle");
  assert.equal(cs.all_frames, false);

  const popupHtml = fs.readFileSync(POPUP_HTML_PATH, "utf8");
  assert.ok(popupHtml.includes('id="forum-text-toggle"'));

  const popupJs = fs.readFileSync(POPUP_JS_PATH, "utf8");
  assert.ok(popupJs.includes("forumTextGuardEnabled"));
  assert.ok(popupJs.includes("forum-text-toggle"));

  const bgJs = fs.readFileSync(BACKGROUND_PATH, "utf8");
  assert.ok(bgJs.includes("forumTextGuardEnabled: true"));
  assert.ok(bgJs.includes("adult_forum_comments"));
});

test("Neon regression: clean homestay/hotel/rental & Scunthorpe phrases stay unblurred", () => {
  const guard = loadForumGuard();
  const cleanCases = [
    "homestay rất đẹp phòng sạch giá 500k, chủ nhà phục vụ nhiệt tình",
    "khách sạn ven biển phòng sạch phục vụ nhiệt tình cho gia đình đi du lịch",
    "nhà nghỉ sạch sẽ 500k một đêm gần trung tâm",
    "cho thuê phòng trọ chung cư giá rẻ ib giá nhé",
    "nhắn dm cho shop để chốt đơn hàng",
    "mua chim cảnh giá 500k",
    "bộ body bé trai giá 500k",
    "review phòng gym tập mông",
    "quan hệ đối tác, link full báo cáo",
    "anh em có link full bộ phim xem cho sướng",
    "xem tài liệu ở https://example.com/v.l/test rất rõ",
    "file log nằm ở C:\\Users\\Admin\\v.c.l.txt nhé",
  ];
  for (const text of cleanCases) {
    const res = guard.scoreForumText(text);
    assert.equal(
      res.shouldBlur,
      false,
      `Expected NO blur on: "${text}" -> ${JSON.stringify(res)}`
    );
  }
});

test("Neon regression: nested comment wrapper deduplicates to 1 blur, 1 badge, +1 sexualCount", () => {
  const guard = loadForumGuard();
  const commentWrapper = createMockElement({
    tagName: "DIV",
    className: "comment-content",
    textContent: "em này vú to mông to nhìn muốn chịch lắm",
  });
  const innerP = createMockElement({
    tagName: "P",
    textContent: "em này vú to mông to nhìn muốn chịch lắm",
  });
  commentWrapper.appendChild(innerP);

  const { doc, badges } = createMockDoc({
    ".comment-content": [commentWrapper],
    '[class*="comment"] p': [innerP],
    __allElements: [commentWrapper, innerP],
  });

  const res = guard.scanCommentElements(doc, { doc });
  assert.equal(res.blurredCount, 1);
  assert.equal(res.sexualCount, 1);
  assert.equal(badges.length, 1);
  assert.equal(commentWrapper.classList.contains(guard.BLUR_CLASS), false);
  assert.equal(innerP.classList.contains(guard.BLUR_CLASS), true);
});

test("Neon regression: outer div wrapping ul/li never blurs clean sibling", () => {
  const guard = loadForumGuard();
  const outerDiv = createMockElement({
    tagName: "DIV",
    textContent: "bình luận sạch đẹp và em này vú to mông to nhìn muốn chịch",
  });
  const ul = createMockElement({ tagName: "UL" });
  const cleanLi = createMockElement({
    tagName: "LI",
    textContent: "bình luận sạch đẹp rất hữu ích cho mọi người",
  });
  const badLi = createMockElement({
    tagName: "LI",
    textContent: "em này vú to mông to nhìn muốn chịch lắm",
  });
  ul.appendChild(cleanLi);
  ul.appendChild(badLi);
  outerDiv.appendChild(ul);

  const mainEl = createMockElement({ tagName: "MAIN" });
  mainEl.appendChild(outerDiv);

  const { doc, badges } = createMockDoc({
    'main, article, [role="main"]': [mainEl],
    __allElements: [outerDiv, ul, cleanLi, badLi],
  });
  mainEl.querySelectorAll = (sel) =>
    sel === "p, div, li" ? [outerDiv, cleanLi, badLi] : [];

  const res = guard.scanCommentElements(doc, { doc });
  assert.equal(res.blurredCount, 1);
  assert.equal(badges.length, 1);
  assert.equal(outerDiv.classList.contains(guard.BLUR_CLASS), false);
  assert.equal(cleanLi.classList.contains(guard.BLUR_CLASS), false);
  assert.equal(badLi.classList.contains(guard.BLUR_CLASS), true);
});

test("Neon regression: hidden tab allowed & private denylist never escalated", () => {
  const guard = loadForumGuard();
  const hiddenDoc = {
    visibilityState: "hidden",
    querySelector: () => null,
  };
  assert.equal(
    guard.isAllowedForumHost("unknown-forum.xyz", "/thread/1", { doc: hiddenDoc }),
    true
  );
  assert.equal(guard.shouldEscalateForumPage("outlook.office.com", 5), false);
  assert.equal(guard.shouldEscalateForumPage("mail.google.com", 10), false);
});

test("Neon R2 regression: HTMLCollection (non-Array) children still deduplicates wrapper div", () => {
  const guard = loadForumGuard();
  const mainEl = createMockElement({ tagName: "MAIN" });
  const wrapperDiv = createMockElement({
    tagName: "DIV",
    className: "reply-item",
    textContent: "em này vú to mông to nhìn muốn chịch lắm",
  });
  const innerP = createMockElement({
    tagName: "P",
    textContent: "em này vú to mông to nhìn muốn chịch lắm",
  });
  wrapperDiv.appendChild(innerP);
  // Simulate Chrome's real HTMLCollection (array-like, Array.isArray === false)
  wrapperDiv.children = { 0: innerP, length: 1 };
  wrapperDiv.insertBefore = (node) => {
    node.parentNode = wrapperDiv;
    return node;
  };
  innerP.children = { length: 0 };
  mainEl.appendChild(wrapperDiv);

  const { doc, badges } = createMockDoc({
    '[class*="reply"] p': [innerP],
    'main, article, [role="main"]': [mainEl],
    __allElements: [wrapperDiv, innerP],
  });
  mainEl.querySelectorAll = (sel) =>
    sel === "p, div, li" ? [wrapperDiv, innerP] : [];

  const res = guard.scanCommentElements(doc, { doc });
  assert.equal(res.blurredCount, 1);
  assert.equal(res.sexualCount, 1);
  assert.equal(badges.length, 1);
  assert.equal(innerP.classList.contains(guard.BLUR_CLASS), true);
  assert.equal(wrapperDiv.classList.contains(guard.BLUR_CLASS), false);
});
