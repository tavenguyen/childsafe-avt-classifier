import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const SHADOW_OVERLAY_PATH = path.join(REPO_ROOT, "extension", "ui", "shadow_overlay.js");
const PLAYER_CURTAIN_PATH = path.join(REPO_ROOT, "extension", "ui", "player_curtain.js");
const SVG_NS = "http://www.w3.org/2000/svg";

function createClassList() {
  const classes = new Set();
  return {
    add(...names) {
      for (const n of names) if (n) classes.add(n);
    },
    remove(...names) {
      for (const n of names) classes.delete(n);
    },
    toggle(name, force) {
      if (force === undefined) {
        if (classes.has(name)) {
          classes.delete(name);
          return false;
        }
        classes.add(name);
        return true;
      }
      if (force) classes.add(name);
      else classes.delete(name);
      return Boolean(force);
    },
    contains(name) {
      return classes.has(name);
    },
    toString() {
      return [...classes].join(" ");
    },
  };
}

function createMockNode(tagName, namespaceURI = null) {
  const attrs = new Map();
  const children = [];
  const classList = createClassList();
  const styleMap = new Map();
  const style = {
    setProperty(k, v) {
      styleMap.set(k, String(v));
      style[k] = String(v);
    },
    getPropertyValue(k) {
      return styleMap.get(k) || "";
    },
  };
  let text = "";

  const node = {
    tagName: namespaceURI === SVG_NS ? tagName : String(tagName).toUpperCase(),
    namespaceURI,
    children,
    classList,
    style,
    parentNode: null,
    parentElement: null,
    shadowRoot: null,
    isConnected: true,
    offsetWidth: 640,
    offsetHeight: 360,
    get firstChild() {
      return children[0] || null;
    },
    get className() {
      return attrs.get("class") ?? classList.toString();
    },
    set className(val) {
      const s = String(val || "");
      attrs.set("class", s);
      for (const c of s.split(/\s+/)) {
        if (c) classList.add(c);
      }
    },
    get textContent() {
      return text;
    },
    set textContent(val) {
      text = String(val ?? "");
    },
    setAttribute(k, v) {
      const val = String(v);
      attrs.set(k, val);
      if (k === "class") {
        // reset classList to match attribute
        for (const old of classList.toString().split(/\s+/)) {
          if (old) classList.remove(old);
        }
        for (const part of val.split(/\s+/)) {
          if (part) classList.add(part);
        }
      }
    },
    getAttribute(k) {
      return attrs.has(k) ? attrs.get(k) : null;
    },
    hasAttribute(k) {
      return attrs.has(k);
    },
    removeAttribute(k) {
      attrs.delete(k);
    },
    appendChild(child) {
      if (!child) return child;
      child.parentNode = node;
      child.parentElement = node;
      children.push(child);
      return child;
    },
    insertBefore(newNode, refNode) {
      if (!refNode) return node.appendChild(newNode);
      const idx = children.indexOf(refNode);
      if (idx === -1) return node.appendChild(newNode);
      newNode.parentNode = node;
      newNode.parentElement = node;
      children.splice(idx, 0, newNode);
      return newNode;
    },
    removeChild(child) {
      const idx = children.indexOf(child);
      if (idx !== -1) {
        children.splice(idx, 1);
        child.parentNode = null;
        child.parentElement = null;
      }
      return child;
    },
    remove() {
      if (node.parentNode) {
        node.parentNode.removeChild(node);
      }
    },
    attachShadow() {
      const shadow = createMockNode("#shadow-root");
      node.shadowRoot = shadow;
      return shadow;
    },
    addEventListener() {},
    removeEventListener() {},
    getBoundingClientRect() {
      return { top: 0, left: 0, width: 640, height: 360 };
    },
    querySelectorAll() {
      return [];
    },
    querySelector() {
      return null;
    },
    contains(other) {
      if (other === node) return true;
      for (const c of children) {
        if (c.contains && c.contains(other)) return true;
      }
      return false;
    },
  };
  return node;
}

function findAll(root, predicate, out = []) {
  if (!root) return out;
  if (predicate(root)) out.push(root);
  if (Array.isArray(root.children)) {
    for (const c of root.children) {
      findAll(c, predicate, out);
    }
  }
  if (root.shadowRoot) {
    findAll(root.shadowRoot, predicate, out);
  }
  return out;
}

function createFakeTimers() {
  let nextId = 1;
  const intervals = new Map();
  const clearedIds = [];
  return {
    intervals,
    clearedIds,
    setInterval(fn, ms) {
      const id = nextId++;
      intervals.set(id, { fn, ms });
      return id;
    },
    clearInterval(id) {
      clearedIds.push(id);
      intervals.delete(id);
    },
    tick() {
      // Snapshot active callbacks so self-clearing works cleanly
      for (const [id, entry] of [...intervals.entries()]) {
        if (intervals.has(id)) {
          entry.fn();
        }
      }
    },
    activeCount() {
      return intervals.size;
    },
  };
}

function loadShadowOverlay() {
  const timers = createFakeTimers();
  const createdSvgCalls = [];
  const playerContainer = createMockNode("div");
  playerContainer.setAttribute("id", "movie_player");

  const body = createMockNode("body");
  body.appendChild(playerContainer);

  const documentElement = createMockNode("html");
  documentElement.appendChild(body);

  const doc = {
    body,
    documentElement,
    createElement(tag) {
      return createMockNode(tag);
    },
    createElementNS(ns, tag) {
      createdSvgCalls.push({ ns, tag });
      return createMockNode(tag, ns);
    },
    querySelector(sel) {
      if (sel === "#movie_player") return playerContainer;
      return null;
    },
    querySelectorAll() {
      return [];
    },
    addEventListener() {},
    removeEventListener() {},
  };

  const win = {
    document: doc,
    location: { pathname: "/watch", href: "https://www.youtube.com/watch?v=test", origin: "https://www.youtube.com", assign() {} },
    history: { length: 1, back() {} },
    getComputedStyle() {
      return { position: "relative", display: "block", visibility: "visible", opacity: "1", zIndex: "2147483640" };
    },
    addEventListener() {},
    removeEventListener() {},
  };

  class MockMutationObserver {
    observe() {}
    disconnect() {}
  }

  const context = {
    console,
    document: doc,
    window: win,
    location: win.location,
    MutationObserver: MockMutationObserver,
    setInterval: timers.setInterval,
    clearInterval: timers.clearInterval,
    setTimeout,
    clearTimeout,
    globalThis: null,
  };
  context.globalThis = context;

  const code = fs.readFileSync(SHADOW_OVERLAY_PATH, "utf8");
  vm.createContext(context);
  vm.runInContext(code, context, { filename: SHADOW_OVERLAY_PATH });

  return {
    overlay: context.ChildSafeShadowOverlay,
    timers,
    createdSvgCalls,
    playerContainer,
  };
}

function loadPlayerCurtain() {
  const timers = createFakeTimers();
  const createdSvgCalls = [];
  const body = createMockNode("body");
  const documentElement = createMockNode("html");
  documentElement.appendChild(body);

  const doc = {
    body,
    documentElement,
    createElement(tag) {
      return createMockNode(tag);
    },
    createElementNS(ns, tag) {
      createdSvgCalls.push({ ns, tag });
      return createMockNode(tag, ns);
    },
    querySelectorAll() {
      return [];
    },
    addEventListener() {},
    removeEventListener() {},
  };

  const win = {
    location: { origin: "https://example.com", href: "https://example.com/watch" },
    addEventListener() {},
    removeEventListener() {},
  };

  const context = {
    console,
    document: doc,
    window: win,
    setInterval: timers.setInterval,
    clearInterval: timers.clearInterval,
    setTimeout,
    clearTimeout,
    globalThis: null,
  };
  context.globalThis = context;

  const code = fs.readFileSync(PLAYER_CURTAIN_PATH, "utf8");
  vm.createContext(context);
  vm.runInContext(code, context, { filename: PLAYER_CURTAIN_PATH });

  return {
    curtain: context.ChildSafePlayerCurtain,
    timers,
    createdSvgCalls,
    documentElement,
  };
}

test("security: zero innerHTML, outerHTML, or insertAdjacentHTML in both curtains", () => {
  const forbidden = /\b(innerHTML|outerHTML|insertAdjacentHTML)\b/;
  for (const filePath of [SHADOW_OVERLAY_PATH, PLAYER_CURTAIN_PATH]) {
    const src = fs.readFileSync(filePath, "utf8");
    const codeLines = src
      .split(/\r?\n/)
      .filter((line) => !/^\s*(\/\/|\*|\/\*)/.test(line));
    const offending = codeLines.filter((line) => forbidden.test(line));
    assert.deepEqual(
      offending,
      [],
      `${path.basename(filePath)} must not use innerHTML/outerHTML/insertAdjacentHTML`
    );
  }
});

test("shadow_overlay.js: SVG progress ring counts down 12s -> 1s -> 'Sắp sẵn sàng...' without negative ticks", () => {
  const { overlay, timers, createdSvgCalls, playerContainer } = loadShadowOverlay();

  overlay.showSafeCurtain({ key: "waking", estimatedWaitSec: 12 });

  const svgs = findAll(playerContainer, (n) => n.namespaceURI === SVG_NS && n.tagName === "svg");
  const circles = findAll(playerContainer, (n) => n.namespaceURI === SVG_NS && n.tagName === "circle");
  assert.equal(svgs.length, 1);
  assert.equal(circles.length, 2);
  assert.ok(createdSvgCalls.some((c) => c.ns === SVG_NS && c.tag === "svg"));
  assert.ok(createdSvgCalls.some((c) => c.ns === SVG_NS && c.tag === "circle"));

  const styleEl = findAll(playerContainer, (n) => n.tagName === "STYLE")[0];
  assert.ok(styleEl && styleEl.textContent.includes("prefers-reduced-motion: reduce"));
  assert.ok(!styleEl.textContent.includes("cs-pulse"), "shadow_overlay.js CSS must not contain cs-pulse");
  const reducedBlock = styleEl.textContent.slice(styleEl.textContent.indexOf("prefers-reduced-motion: reduce"));
  assert.ok(
    reducedBlock.includes("cs-spin var(--cs-spin-duration"),
    "shadow_overlay.js reduced-motion block must keep cs-spin with --cs-spin-duration"
  );

  const labelEl = findAll(playerContainer, (n) => n.classList?.contains("cs-ring-label"))[0];
  const subEl = findAll(playerContainer, (n) => n.classList?.contains("cs-subtitle"))[0];
  const arcEl = circles[1];

  assert.equal(labelEl.textContent, "12s");
  assert.equal(subEl.textContent, "");
  assert.equal(subEl.classList.contains("cs-hidden"), true);
  assert.equal(svgs[0].classList.contains("cs-ring-spinning"), false);
  assert.equal(timers.activeCount(), 1);

  const offsets = [Number(arcEl.getAttribute("stroke-dashoffset"))];

  for (let sec = 11; sec >= 1; sec--) {
    timers.tick();
    // Repeated waking_up retries must NOT reset the running countdown back to 12s.
    if (sec === 9) {
      overlay.showSafeCurtain({ key: "waking", estimatedWaitSec: 12 });
    }
    assert.equal(labelEl.textContent, `${sec}s`);
    assert.equal(subEl.textContent, "");
    assert.equal(subEl.classList.contains("cs-hidden"), true);
    offsets.push(Number(arcEl.getAttribute("stroke-dashoffset")));
  }

  // Offset should monotonically decrease toward 0 as progress advances
  for (let i = 1; i < offsets.length; i++) {
    assert.ok(offsets[i] < offsets[i - 1], `expected offset ${offsets[i]} < ${offsets[i - 1]}`);
  }

  // Tick to 0 -> overtime state
  timers.tick();
  assert.equal(labelEl.textContent, "...");
  assert.equal(subEl.textContent, "Sắp sẵn sàng...");
  assert.equal(svgs[0].classList.contains("cs-ring-spinning"), true);
  assert.equal(timers.activeCount(), 0);

  // Extra ticks never produce negative numbers
  timers.tick();
  timers.tick();
  assert.equal(labelEl.textContent, "...");
  assert.equal(subEl.textContent, "Sắp sẵn sàng...");
  assert.ok(!labelEl.textContent.includes("-"));
});

test("shadow_overlay.js: hide(), showNotice(), showHardBlock(), and destroy() clear countdown timer", () => {
  const { overlay, timers, playerContainer } = loadShadowOverlay();

  overlay.showSafeCurtain({ estimatedWaitSec: 12 });
  assert.equal(timers.activeCount(), 1);
  overlay.hide();
  assert.equal(timers.activeCount(), 0);
  const labelEl = findAll(playerContainer, (n) => n.classList?.contains("cs-ring-label"))[0];
  assert.equal(labelEl.textContent, "");

  overlay.showSafeCurtain({ estimatedWaitSec: 10 });
  assert.equal(timers.activeCount(), 1);
  overlay.showNotice({ key: "reconnecting" });
  assert.equal(timers.activeCount(), 0);

  overlay.showSafeCurtain({ estimatedWaitSec: 10 });
  assert.equal(timers.activeCount(), 1);
  overlay.showHardBlock({ reason: "NSFW" });
  assert.equal(timers.activeCount(), 0);

  overlay.startCurtainCountdown(8);
  assert.equal(timers.activeCount(), 1);
  overlay.destroy();
  assert.equal(timers.activeCount(), 0);
});

test("shadow_overlay.js: showSafeCurtain() without estimatedWaitSec keeps default spinning ring", () => {
  const { overlay, timers, playerContainer } = loadShadowOverlay();

  overlay.showSafeCurtain("checking");

  const svgs = findAll(playerContainer, (n) => n.namespaceURI === SVG_NS && n.tagName === "svg");
  const labelEl = findAll(playerContainer, (n) => n.classList?.contains("cs-ring-label"))[0];
  const subEl = findAll(playerContainer, (n) => n.classList?.contains("cs-subtitle"))[0];

  assert.equal(svgs.length, 1);
  assert.equal(svgs[0].classList.contains("cs-ring-spinning"), true);
  assert.equal(labelEl.textContent, "");
  assert.equal(subEl.textContent, "Hệ thống đang phân tích nội dung video trước khi phát.");
  assert.equal(timers.activeCount(), 0);
});

test("player_curtain.js: SVG progress ring counts down 12s -> 1s -> 'Sắp sẵn sàng...' and cleans up on hide", () => {
  const { curtain, timers, createdSvgCalls, documentElement } = loadPlayerCurtain();
  const targetVideo = createMockNode("video");

  const ok = curtain.showPlayerCurtain(targetVideo, {
    message: "Đang kiểm tra video...",
    estimatedWaitSec: 12,
  });
  assert.equal(ok, true);

  const svgs = findAll(documentElement, (n) => n.namespaceURI === SVG_NS && n.tagName === "svg");
  const circles = findAll(documentElement, (n) => n.namespaceURI === SVG_NS && n.tagName === "circle");
  assert.equal(svgs.length, 1);
  assert.equal(circles.length, 2);
  assert.ok(createdSvgCalls.some((c) => c.ns === SVG_NS && c.tag === "svg"));
  assert.ok(createdSvgCalls.some((c) => c.ns === SVG_NS && c.tag === "circle"));

  const styleEl = findAll(documentElement, (n) => n.tagName === "STYLE")[0];
  assert.ok(styleEl && styleEl.textContent.includes("prefers-reduced-motion: reduce"));
  assert.ok(!styleEl.textContent.includes("cs-pc-pulse"), "player_curtain.js CSS must not contain cs-pc-pulse");
  const reducedBlock = styleEl.textContent.slice(styleEl.textContent.indexOf("prefers-reduced-motion: reduce"));
  assert.ok(
    reducedBlock.includes("cs-pc-spin var(--cs-pc-spin-duration"),
    "player_curtain.js reduced-motion block must keep cs-pc-spin with --cs-pc-spin-duration"
  );

  const ringWrap = findAll(documentElement, (n) => n.getAttribute?.("data-childsafe-ring") === "1")[0];
  const labelEl = findAll(ringWrap, (n) => n.tagName === "SPAN")[0];
  const subEl = findAll(documentElement, (n) => n.tagName === "P")[0];

  assert.equal(labelEl.textContent, "12s");
  assert.equal(subEl.textContent, "Đang kiểm tra an toàn");
  assert.equal(timers.activeCount(), 1);

  for (let sec = 11; sec >= 1; sec--) {
    timers.tick();
    assert.equal(labelEl.textContent, `${sec}s`);
    assert.equal(subEl.textContent, "Đang kiểm tra an toàn");
  }

  // Tick to 0 -> overtime state
  timers.tick();
  assert.equal(labelEl.textContent, "...");
  assert.equal(subEl.textContent, "Sắp sẵn sàng...");
  assert.ok(String(svgs[0].getAttribute("class")).includes("cs-pc-ring-spinning"));
  assert.equal(timers.activeCount(), 0);

  // Extra ticks never produce negative numbers
  timers.tick();
  assert.equal(labelEl.textContent, "...");
  assert.equal(subEl.textContent, "Sắp sẵn sàng...");

  // Re-show starts fresh timer and hidePlayerCurtain clears it
  curtain.showPlayerCurtain(targetVideo, { estimatedWaitSec: 5 });
  assert.equal(timers.activeCount(), 1);
  curtain.hidePlayerCurtain();
  assert.equal(timers.activeCount(), 0);
});

test("player_curtain.js: showPlayerCurtain() without estimatedWaitSec preserves legacy behavior", () => {
  const { curtain, timers, documentElement } = loadPlayerCurtain();
  const targetVideo = createMockNode("video");

  const ok = curtain.showPlayerCurtain(targetVideo, {
    message: "Nội dung đã bị chặn",
  });
  assert.equal(ok, true);
  assert.equal(timers.activeCount(), 0);

  const subEl = findAll(documentElement, (n) => n.tagName === "P")[0];
  assert.equal(subEl.textContent, "Nội dung đã bị chặn");
  const svgs = findAll(documentElement, (n) => n.namespaceURI === SVG_NS && n.tagName === "svg");
  assert.equal(svgs.length, 0);

  curtain.hidePlayerCurtain();
});

test("dynamic spin duration: latency, countdown progress, overtime, and reconnecting", () => {
  const { overlay } = loadShadowOverlay();
  const { curtain } = loadPlayerCurtain();

  for (const [label, fn] of [
    ["shadow_overlay", (o) => overlay.computeSpinDurationSec(o)],
    ["player_curtain", (o) => curtain.computeSpinDurationSec(o)],
  ]) {
    assert.equal(fn({}), 0.9, `${label}: default should be 0.9`);
    assert.equal(fn({ latencyMs: 100 }), 0.6, `${label}: low latency clamps to 0.6`);
    assert.equal(fn({ latencyMs: 150 }), 0.6, `${label}: 150ms -> 0.6`);
    assert.equal(fn({ latencyMs: 825 }), 1.2, `${label}: midpoint 825ms -> 1.2`);
    assert.equal(fn({ latencyMs: 1500 }), 1.8, `${label}: 1500ms -> 1.8`);
    assert.equal(fn({ latencyMs: 1600 }), 1.8, `${label}: high latency clamps to 1.8`);
    assert.equal(fn({ latencyMs: 99999 }), 1.8, `${label}: extreme latency clamps to 1.8`);
    assert.equal(fn({ remainingSec: 12, totalSec: 12 }), 1.6, `${label}: start of countdown -> 1.6`);
    assert.equal(fn({ remainingSec: 6, totalSec: 12 }), 1.15, `${label}: half countdown -> 1.15`);
    assert.equal(fn({ remainingSec: 0, totalSec: 12 }), 0.7, `${label}: end of countdown -> 0.7`);
    assert.equal(fn({ overtime: true, latencyMs: 100 }), 1.8, `${label}: overtime -> 1.8`);
    assert.equal(fn({ phase: "reconnecting", latencyMs: 100 }), 1.8, `${label}: reconnecting -> 1.8`);
    assert.equal(fn(), 0.9, `${label}: omitted opts -> 0.9`);
    assert.equal(fn(null), 0.9, `${label}: null opts -> 0.9`);
    assert.equal(fn({ latencyMs: NaN }), 0.9, `${label}: NaN latency -> 0.9`);
    assert.equal(fn({ latencyMs: Infinity }), 0.9, `${label}: Infinity latency -> 0.9`);
    assert.equal(fn({ latencyMs: -Infinity }), 0.9, `${label}: -Infinity latency -> 0.9`);
    assert.equal(fn({ latencyMs: -10 }), 0.9, `${label}: negative latency -> 0.9`);
    assert.equal(fn({ totalSec: -5, remainingSec: 2 }), 0.9, `${label}: negative totalSec -> 0.9`);
    assert.equal(fn({ totalSec: "12", remainingSec: 6 }), 0.9, `${label}: string totalSec -> 0.9`);
    assert.equal(fn({ totalSec: 12, remainingSec: NaN }), 0.9, `${label}: NaN remainingSec -> 0.9`);
    assert.equal(fn({ totalSec: 12, remainingSec: Infinity }), 0.9, `${label}: Infinity remainingSec -> 0.9`);
    assert.equal(fn({ totalSec: 12, remainingSec: -Infinity }), 0.9, `${label}: -Infinity remainingSec -> 0.9`);
    assert.equal(fn({ totalSec: 12, remainingSec: -2 }), 0.7, `${label}: negative remainingSec clamps progress to 1 -> 0.7`);
    assert.equal(fn({ totalSec: Infinity, remainingSec: 5 }), 0.9, `${label}: Infinity totalSec -> 0.9`);
  }
});

test("shadow_overlay.js: updates --cs-spin-duration on countdown ticks and updateDemoHud latency_ms", () => {
  const { overlay, timers, playerContainer } = loadShadowOverlay();

  // Waking up countdown: starts at 1.60s and speeds up as remainingSec decreases
  overlay.showSafeCurtain({ key: "waking", phase: "waking_up", estimatedWaitSec: 12 });
  const svg = findAll(playerContainer, (n) => n.namespaceURI === SVG_NS && n.tagName === "svg")[0];
  assert.equal(svg.style.getPropertyValue("--cs-spin-duration"), "1.60s");

  timers.tick(); // 11s
  timers.tick(); // 10s
  const midDur = Number.parseFloat(svg.style.getPropertyValue("--cs-spin-duration"));
  assert.ok(midDur < 1.6 && midDur > 0.7, `expected speeding up duration, got ${midDur}`);

  for (let i = 0; i < 9; i++) timers.tick(); // 1s
  const nearEndDur = Number.parseFloat(svg.style.getPropertyValue("--cs-spin-duration"));
  assert.ok(nearEndDur < midDur && nearEndDur >= 0.7, `expected faster near end, got ${nearEndDur}`);

  timers.tick(); // 0s -> overtime
  assert.equal(svg.style.getPropertyValue("--cs-spin-duration"), "1.80s");

  // Reconnecting phase -> 1.80s
  overlay.showSafeCurtain({ key: "reconnecting", phase: "reconnecting" });
  assert.equal(svg.style.getPropertyValue("--cs-spin-duration"), "1.80s");

  // Checking phase + live HUD latency_ms updates
  overlay.showSafeCurtain({ key: "checking", phase: "steady_state" });
  assert.equal(svg.style.getPropertyValue("--cs-spin-duration"), "0.90s");

  overlay.updateDemoHud({ latency_ms: 100 });
  assert.equal(svg.style.getPropertyValue("--cs-spin-duration"), "0.60s");

  // Invalid HUD payloads must not overwrite valid duration
  overlay.updateDemoHud(null);
  assert.equal(svg.style.getPropertyValue("--cs-spin-duration"), "0.60s");
  for (const bad of [null, NaN, -10, Infinity]) {
    overlay.updateDemoHud({ latency_ms: bad });
    assert.equal(svg.style.getPropertyValue("--cs-spin-duration"), "0.60s");
  }

  overlay.updateDemoHud({ latency_ms: 1600 });
  assert.equal(svg.style.getPropertyValue("--cs-spin-duration"), "1.80s");

  // Transition checking (with stale latency_ms) -> waking_up (no latencyMs) clears stale latency and uses countdown
  overlay.updateDemoHud({ latency_ms: 100 });
  assert.equal(svg.style.getPropertyValue("--cs-spin-duration"), "0.60s");
  overlay.showSafeCurtain({ key: "waking", phase: "waking_up", estimatedWaitSec: 12 });
  assert.equal(svg.style.getPropertyValue("--cs-spin-duration"), "1.60s");

  // hide() and destroy() reset spin state cleanly
  overlay.hide();
  assert.equal(overlay._curtainPhase, null);
  assert.equal(overlay._curtainLatencyMs, null);
  assert.equal(overlay._lastSpinDurationSec, null);

  overlay.showSafeCurtain({ key: "checking", latencyMs: 100 });
  assert.equal(svg.style.getPropertyValue("--cs-spin-duration"), "0.60s");
  overlay.destroy();
  assert.equal(overlay._curtainPhase, null);
  assert.equal(overlay._curtainLatencyMs, null);
  assert.equal(overlay._lastSpinDurationSec, null);
});

test("player_curtain.js: updates --cs-pc-spin-duration during countdown and respects latencyMs/phase", () => {
  const { curtain, timers, documentElement } = loadPlayerCurtain();
  const targetVideo = createMockNode("video");

  curtain.showPlayerCurtain(targetVideo, { estimatedWaitSec: 10 });
  const svg = findAll(documentElement, (n) => n.namespaceURI === SVG_NS && n.tagName === "svg")[0];
  assert.equal(svg.style.getPropertyValue("--cs-pc-spin-duration"), "1.60s");

  for (let i = 0; i < 5; i++) timers.tick();
  assert.equal(svg.style.getPropertyValue("--cs-pc-spin-duration"), "1.15s");

  for (let i = 0; i < 5; i++) timers.tick();
  assert.equal(svg.style.getPropertyValue("--cs-pc-spin-duration"), "1.80s");

  curtain.showPlayerCurtain(targetVideo, { estimatedWaitSec: 10, latencyMs: 100 });
  const svg2 = findAll(documentElement, (n) => n.namespaceURI === SVG_NS && n.tagName === "svg")[0];
  assert.equal(svg2.style.getPropertyValue("--cs-pc-spin-duration"), "0.60s");

  curtain.showPlayerCurtain(targetVideo, { estimatedWaitSec: 10, phase: "reconnecting", latencyMs: 100 });
  const svg3 = findAll(documentElement, (n) => n.namespaceURI === SVG_NS && n.tagName === "svg")[0];
  assert.equal(svg3.style.getPropertyValue("--cs-pc-spin-duration"), "1.80s");

  curtain.hidePlayerCurtain();
});
