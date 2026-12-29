import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const REPO_ROOT = path.resolve(import.meta.dirname, "..", "..");
const GUARD_CORE_PATH = path.join(REPO_ROOT, "extension", "shared", "guard_core.js");
const SAFESEARCH_RULES_PATH = path.join(REPO_ROOT, "extension", "rules", "safesearch_rules.json");
const SEARCH_GUARD_PATH = path.join(REPO_ROOT, "extension", "search_image_guard.js");
const BLOCKLIST_PATH = path.join(REPO_ROOT, "extension", "rules", "blocklist_static.json");

const COMIC18_SEEDS = [
  "truyen18.org",
  "truyensex.org",
  "manhwa18.cc",
  "manhwa18.net",
  "sayhentai.tv",
  "hentaicube.xyz",
  "lxmanga.cc",
];

function loadSearchGuard({ withCore = true } = {}) {
  const code = fs.readFileSync(SEARCH_GUARD_PATH, "utf8");
  const sandbox = {
    URL,
    RegExp,
    Set,
    Array,
    Object,
    String,
    console,
    globalThis: {},
  };
  sandbox.globalThis = sandbox;
  if (withCore) {
    const coreCode = fs.readFileSync(GUARD_CORE_PATH, "utf8");
    vm.runInNewContext(coreCode, sandbox, { filename: "guard_core.js" });
  }
  vm.runInNewContext(code, sandbox, { filename: "search_image_guard.js" });
  return sandbox.__ChildSafeSearchImageGuardTest;
}

function applyDnrRules(rules, urlStr) {
  const matching = rules
    .filter((r) => {
      const flags = r.condition.isUrlFilterCaseSensitive === false ? "i" : "";
      const re = new RegExp(r.condition.regexFilter, flags);
      return re.test(urlStr);
    })
    .sort((a, b) => b.priority - a.priority);

  if (matching.length === 0) return { matched: false, url: urlStr, action: "none" };
  const winner = matching[0];
  if (winner.action.type === "allow") {
    return { matched: true, url: urlStr, action: "allow", ruleId: winner.id };
  }
  if (winner.action.type === "redirect") {
    const parsed = new URL(urlStr);
    const params = winner.action.redirect?.transform?.queryTransform?.addOrReplaceParams || [];
    for (const p of params) {
      parsed.searchParams.set(p.key, p.value);
    }
    return { matched: true, url: parsed.toString(), action: "redirect", ruleId: winner.id };
  }
  return { matched: true, url: urlStr, action: winner.action.type, ruleId: winner.id };
}

test("safesearch_rules.json is valid JSON, unique integer IDs, and 100% RE2 compliant", () => {
  const raw = fs.readFileSync(SAFESEARCH_RULES_PATH, "utf8");
  const rules = JSON.parse(raw);
  assert.ok(Array.isArray(rules), "rules must be an array");
  assert.ok(rules.length >= 10, "expected 2-priority pairs for all 5 search engines");

  const ids = new Set();
  for (const rule of rules) {
    assert.ok(Number.isInteger(rule.id) && rule.id > 0, `invalid rule id: ${rule.id}`);
    assert.ok(!ids.has(rule.id), `duplicate rule id: ${rule.id}`);
    ids.add(rule.id);

    assert.ok(
      rule.condition && typeof rule.condition.regexFilter === "string",
      `rule ${rule.id} missing regexFilter`
    );
    const rf = rule.condition.regexFilter;
    assert.equal(rf.includes("(?!"), false, `RE2 forbids negative lookahead in rule ${rule.id}`);
    assert.equal(rf.includes("(?="), false, `RE2 forbids positive lookahead in rule ${rule.id}`);
    assert.equal(rf.includes("(?<!"), false, `RE2 forbids negative lookbehind in rule ${rule.id}`);
    assert.equal(rf.includes("(?<="), false, `RE2 forbids positive lookbehind in rule ${rule.id}`);
    assert.deepEqual(rule.condition.resourceTypes, ["main_frame"]);
  }
});

test("safesearch_rules.json prevents redirect loops and ignores Gmail/Accounts/Docs", () => {
  const rules = JSON.parse(fs.readFileSync(SAFESEARCH_RULES_PATH, "utf8"));

  const cases = [
    ["https://www.google.com/search?q=test", "redirect", "safe", "active"],
    ["https://www.google.com/search?q=test&safe=active", "allow", "safe", "active"],
    ["https://www.google.com/search?safe=active&q=test", "allow", "safe", "active"],
    ["https://www.google.com/search?q=test&safe=off", "redirect", "safe", "active"],
    ["https://www.google.com/search?q=test&udm=2", "redirect", "safe", "active"],
    ["https://www.google.com.vn/search?q=test", "redirect", "safe", "active"],
    ["https://www.bing.com/search?q=test", "redirect", "adlt", "strict"],
    ["https://www.bing.com/images/search?q=test&adlt=strict", "allow", "adlt", "strict"],
    ["https://duckduckgo.com/?q=test", "redirect", "kp", "1"],
    ["https://duckduckgo.com/?q=test&kp=1", "allow", "kp", "1"],
    ["https://search.brave.com/images?q=test", "redirect", "safesearch", "strict"],
    ["https://search.brave.com/search?q=test&safesearch=strict", "allow", "safesearch", "strict"],
    ["https://coccoc.com/search?query=test", "redirect", "safe", "1"],
    ["https://coccoc.com/search?query=test&safe=1", "allow", "safe", "1"],
  ];

  for (const [url, expectedAction, paramKey, paramVal] of cases) {
    const first = applyDnrRules(rules, url);
    assert.equal(first.action, expectedAction, `unexpected action for ${url}`);
    const parsedFirst = new URL(first.url);
    assert.equal(parsedFirst.searchParams.get(paramKey), paramVal, `param mismatch for ${url}`);

    if (first.action === "redirect") {
      // Second hop MUST be allowed (0% redirect loop)
      const second = applyDnrRules(rules, first.url);
      assert.equal(second.action, "allow", `redirect loop detected for ${url} -> ${first.url}`);
    }
  }

  const ignored = [
    "https://mail.google.com/mail/u/0/#inbox",
    "https://accounts.google.com/ServiceLogin",
    "https://docs.google.com/document/d/abc/edit",
  ];
  for (const url of ignored) {
    const res = applyDnrRules(rules, url);
    assert.equal(res.matched, false, `must not match ${url}`);
  }
});

test("search_image_guard.js classifies sensitive queries and safe context correctly", () => {
  const guard = loadSearchGuard();
  assert.ok(guard, "expected __ChildSafeSearchImageGuardTest export");

  const blockedQueries = [
    "sex",
    "hentai",
    "truyen 18",
    "truyen-18",
    "truyen_18",
    "anh nong",
    "anh-nong",
    "anh  nong",
    "ảnh nóng",
    "khoa than",
    "khoa-than",
    "khỏa thân",
    "phim sex",
  ];
  for (const q of blockedQueries) {
    assert.equal(guard.isSensitiveSearchQuery(q), true, `expected blocked query: ${q}`);
  }

  const allowedQueries = [
    "giao duc gioi tinh",
    "giao-duc-gioi-tinh",
    "giao  duc gioi tinh",
    "giáo dục giới tính",
    "ao thun unisex",
    "truyen co tich",
    "truyện cổ tích",
    "review phim kinh di",
    "lap trinh python",
  ];
  for (const q of allowedQueries) {
    assert.equal(guard.isSensitiveSearchQuery(q), false, `expected allowed query: ${q}`);
  }
});

test("search_image_guard.js detects image search URLs across engines", () => {
  const guard = loadSearchGuard();

  assert.equal(guard.isImageSearchUrl("https://www.google.com/search?q=cat&tbm=isch"), true);
  assert.equal(guard.isImageSearchUrl("https://www.google.com/search?q=cat&udm=2"), true);
  assert.equal(guard.isImageSearchUrl("https://www.bing.com/images/search?q=cat"), true);
  assert.equal(guard.isImageSearchUrl("https://duckduckgo.com/?q=cat&iax=images&ia=images"), true);
  assert.equal(guard.isImageSearchUrl("https://search.brave.com/images?q=cat"), true);

  assert.equal(guard.isImageSearchUrl("https://www.google.com/search?q=cat"), false);
  assert.equal(guard.extractSearchQuery("https://www.google.com/search?q=python+tutorial"), "python tutorial");
  assert.equal(guard.extractSearchQuery("https://coccoc.com/search?query=hoc+toan"), "hoc toan");
});

test("search_image_guard.js flags suspicious result cards and allows clean cards", () => {
  const guard = loadSearchGuard();

  assert.equal(guard.isSuspiciousResultCard("https://truyen18.org/chap-1", "chap 1"), true);
  assert.equal(guard.isSuspiciousResultCard("https://www.pornhub.com/view_video", "video"), true);
  assert.equal(guard.isSuspiciousResultCard("https://comic-18.xyz/chapter/1", "chapter 1"), true);
  assert.equal(
    guard.isSuspiciousResultCard(
      "https://www.google.com/imgres?imgrefurl=https%3A%2F%2Ftruyen18.org%2Fchap-1&imgurl=https%3A%2F%2Fcdn.example.com%2F1.jpg",
      "preview"
    ),
    true
  );
  assert.equal(
    guard.isSuspiciousResultCard(
      "https://www.bing.com/images/search?view=detailV2&mediaurl=https%3A%2F%2Ftruyen18.org%2Fimg.jpg",
      "bing preview"
    ),
    true
  );
  assert.equal(guard.isSuspiciousResultCard("https://example.com/pic", "anh nong 18+"), true);
  assert.equal(guard.isSuspiciousResultCard("https://custom-mirror.xyz/p", "safe", new Set(["custom-mirror.xyz"])), true);

  assert.equal(guard.isSuspiciousResultCard("https://wikipedia.org/wiki/Cat", "Cute cat photo"), false);
  assert.equal(guard.isSuspiciousResultCard("https://vnexpress.net/bai-viet", "Giao duc gioi tinh cho hoc sinh"), false);
});

test("blocklist_static.json contains all 7 comic-18+ seed domains with unique IDs <= 29,500", () => {
  const rules = JSON.parse(fs.readFileSync(BLOCKLIST_PATH, "utf8"));
  assert.ok(Array.isArray(rules), "blocklist_static.json must be an array");
  assert.ok(rules.length <= 29_500, `rule count ${rules.length} exceeds 29,500 cap`);

  const ids = new Set();
  const filters = new Set();
  for (const rule of rules) {
    assert.ok(Number.isInteger(rule.id) && rule.id > 0, `invalid rule id: ${rule.id}`);
    assert.ok(!ids.has(rule.id), `duplicate rule id: ${rule.id}`);
    ids.add(rule.id);
    if (rule.condition && rule.condition.urlFilter) {
      filters.add(rule.condition.urlFilter);
    }
  }

  for (const seed of COMIC18_SEEDS) {
    assert.ok(filters.has(`||${seed}^`), `missing comic-18+ seed domain in blocklist_static.json: ${seed}`);
  }
});
