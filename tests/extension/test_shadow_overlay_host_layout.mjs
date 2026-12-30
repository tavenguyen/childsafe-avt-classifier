import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, "..", "..");
const SHADOW_OVERLAY_PATH = path.join(REPO_ROOT, "extension", "ui", "shadow_overlay.js");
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

function createStyle() {
  const props = new Map();
  const priorities = new Map();
  return {
    setProperty(k, v, priority = "") {
      props.set(k, String(v));
      priorities.set(k, priority);
      this[k] = String(v);
    },
    removeProperty(k) {
      props.delete(k);
      priorities.delete(k);
      delete this[k];
    },
    getPropertyValue(k) {
      return props.get(k) || "";
    },
    getPropertyPriority(k) {
      return priorities.get(k) || "";
    },
  };
}

function createMockNode(tagName, namespaceURI = null) {
  const attrs = new Map();
  const children = [];
  const classList = createClassList();
  const style = createStyle();
  let text = "";

  const node = {
    tagName: namespaceURI === SVG_NS ? tagName : String(tagName).toUpperCase(),
    namespaceURI,
    children,
    classList,
    style,
    hidden: false,
    parentNode: null,
    parentElement: null,
    shadowRoot: null,
    isConnected: true,
    offsetWidth: 1280,
    offsetHeight: 720,
    _rect: { width: 1280, height: 720, top: 0, left: 0, right: 1280, bottom: 720 },
    get firstChild() {
      return children[0] || null;
    },
    get className() {
      return attrs.get("class") ?? classList.toString();
    },
    set className(val) {
      const s = String(val || "");
      attrs.set("class", s);
      for (const old of classList.toString().split(/\s+/)) {
        if (old) classList.remove(old);
      }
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
        node.className = val;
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
      child.isConnected = true;
      children.push(child);
      return child;
    },
    removeChild(child) {
      const idx = children.indexOf(child);
      if (idx >= 0) {
        children.splice(idx, 1);
        child.parentNode = null;
        child.parentElement = null;
        child.isConnected = false;
      }
      return child;
    },
    addEventListener() {},
    removeEventListener() {},
    querySelector() {
      return null;
    },
    querySelectorAll() {
      return [];
    },
    getBoundingClientRect() {
      return node._rect;
    },
    attachShadow() {
      const shadow = createMockNode("#shadow-root");
      node.shadowRoot = shadow;
      return shadow;
    },
  };
  return node;
}

function loadOverlayHarness() {
  const code = fs.readFileSync(SHADOW_OVERLAY_PATH, "utf8");
  const container = createMockNode("div");
  const body = createMockNode("body");
  const video = createMockNode("video");
  video.paused = false;
  video.muted = false;
  video.currentTime = 5;
  video.ended = false;
  video.pause = () => {
    video.paused = true;
  };
  video.play = () => {
    video.paused = false;
    return Promise.resolve();
  };
  container.querySelector = (sel) => (sel === "video" ? video : null);

  let computedStyleOverride = null;
  const document = {
    body,
    pictureInPictureElement: null,
    createElement: (tag) => createMockNode(tag),
    createElementNS: (ns, tag) => createMockNode(tag, ns),
    querySelector: (sel) => {
      if (sel === "#movie_player") return container;
      if (sel === "video") return video;
      return null;
    },
    querySelectorAll: (sel) => (sel === "video, audio" ? [video] : []),
    addEventListener() {},
    removeEventListener() {},
  };

  const window = {
    history: { length: 2, back() {} },
    location: { assign() {} },
    getComputedStyle(el) {
      if (computedStyleOverride) return computedStyleOverride(el);
      if (el === container) return { position: "relative" };
      const s = el.style;
      return {
        display: s.getPropertyValue("display") || "block",
        visibility: s.getPropertyValue("visibility") || "visible",
        opacity: s.getPropertyValue("opacity") || "1",
        zIndex: s.getPropertyValue("z-index") || "2147483640",
      };
    },
    addEventListener() {},
    removeEventListener() {},
  };

  const observedRecords = [];
  class MockMutationObserver {
    constructor(cb) {
      this._cb = cb;
    }
    observe(target, opts) {
      observedRecords.push({ target, opts });
    }
    disconnect() {}
  }

  const context = {
    console,
    document,
    window,
    location: { pathname: "/watch", href: "https://www.youtube.com/watch?v=test" },
    MutationObserver: MockMutationObserver,
    setInterval,
    clearInterval,
    setTimeout,
    clearTimeout,
    globalThis: null,
  };
  context.globalThis = context;
  vm.createContext(context);
  vm.runInContext(code, context, { filename: SHADOW_OVERLAY_PATH });

  return {
    overlay: context.ChildSafeShadowOverlay,
    container,
    video,
    observedRecords,
    setComputedStyleOverride(fn) {
      computedStyleOverride = fn;
    },
  };
}

test("idle + HUD off hides overlay host with display: none and skips mutation healing", () => {
  const { overlay, setComputedStyleOverride } = loadOverlayHarness();

  overlay.attach();
  const host = overlay._host;
  assert.equal(host.style.getPropertyValue("display"), "none");
  assert.equal(host.style.getPropertyPriority("display"), "important");
  assert.equal(host.getAttribute("data-cs-layout"), "hidden");

  // Tamper check: idle + HUD off must NOT heal or re-show host
  setComputedStyleOverride(() => ({
    display: "none",
    visibility: "hidden",
    opacity: "0",
    zIndex: "0",
  }));
  overlay._handleMutations();
  assert.equal(host.style.getPropertyValue("display"), "none");
  assert.equal(host.getAttribute("data-cs-layout"), "hidden");
});

test("idle + HUD on shrinks host to top-right corner without covering video", () => {
  const { overlay } = loadOverlayHarness();

  overlay.setDemoHudEnabled(true);
  overlay.updateDemoHud({
    kind: "av",
    domain: "safe",
    latency_ms: 120,
    cache_hit: false,
    source_mode: "live",
  });

  const host = overlay._host;
  assert.equal(host.getAttribute("data-cs-layout"), "compact");
  assert.equal(host.style.getPropertyValue("display"), "block");
  assert.equal(host.style.getPropertyValue("inset"), "auto");
  assert.equal(host.style.getPropertyValue("top"), "12px");
  assert.equal(host.style.getPropertyValue("right"), "12px");
  assert.equal(host.style.getPropertyValue("bottom"), "auto");
  assert.equal(host.style.getPropertyValue("left"), "auto");
  assert.equal(host.style.getPropertyValue("width"), "auto");
  assert.equal(host.style.getPropertyValue("height"), "auto");
  assert.equal(host.style.getPropertyValue("position"), "absolute");
  assert.equal(host.style.getPropertyValue("z-index"), "2147483640");
  assert.equal(host.style.getPropertyValue("pointer-events"), "none");
  assert.equal(overlay._hudEl.classList.contains("cs-hud-compact"), true);

  // Small host rect when idle + HUD on must NOT trigger tamper healing
  host._rect = { width: 0, height: 0, top: 12, left: 1268, right: 1268, bottom: 12 };
  overlay._handleMutations();
  assert.equal(host.getAttribute("data-cs-layout"), "compact");
  assert.equal(host.style.getPropertyValue("width"), "auto");
  assert.equal(host.style.getPropertyValue("height"), "auto");
});

test("safe_curtain and hard_block use full-player host and self-heal on tamper", () => {
  const { overlay, setComputedStyleOverride } = loadOverlayHarness();

  // Start in compact HUD mode, then escalate to safe_curtain
  overlay.setDemoHudEnabled(true);
  assert.equal(overlay._host.getAttribute("data-cs-layout"), "compact");

  overlay.showSafeCurtain("checking");
  const host = overlay._host;
  assert.equal(host.getAttribute("data-cs-layout"), "full");
  assert.equal(host.style.getPropertyValue("display"), "block");
  assert.equal(host.style.getPropertyValue("inset"), "0");
  assert.equal(host.style.getPropertyValue("width"), "100%");
  assert.equal(host.style.getPropertyValue("height"), "100%");
  assert.equal(host.style.getPropertyValue("top"), "");
  assert.equal(host.style.getPropertyValue("right"), "");
  assert.equal(host.style.getPropertyValue("bottom"), "");
  assert.equal(host.style.getPropertyValue("left"), "");
  assert.equal(overlay._hudEl.classList.contains("cs-hud-compact"), false);

  // Simulate DevTools shrink/hide tamper while blocking -> must self-heal
  host._rect = { width: 10, height: 10, top: 0, left: 0, right: 10, bottom: 10 };
  setComputedStyleOverride(() => ({
    display: "none",
    visibility: "hidden",
    opacity: "0",
    zIndex: "1",
  }));
  overlay._handleMutations();
  assert.equal(host.getAttribute("data-cs-layout"), "full");
  assert.equal(host.style.getPropertyValue("display"), "block");
  assert.equal(host.style.getPropertyValue("inset"), "0");
  assert.equal(host.style.getPropertyValue("width"), "100%");
  assert.equal(host.style.getPropertyValue("height"), "100%");

  // Hard block remains full-player
  setComputedStyleOverride(null);
  overlay.showHardBlock({ reason: "violence" });
  assert.equal(host.getAttribute("data-cs-layout"), "full");
  assert.equal(host.style.getPropertyValue("display"), "block");
  assert.equal(host.style.getPropertyValue("width"), "100%");
  assert.equal(host.style.getPropertyValue("height"), "100%");

  // Returning to idle with HUD off hides the host again
  overlay.setDemoHudEnabled(false);
  overlay.hide(false);
  assert.equal(host.getAttribute("data-cs-layout"), "hidden");
  assert.equal(host.style.getPropertyValue("display"), "none");
});

test("hostAttrObserver watches data-cs-layout and self-heals data-cs-layout tampering while blocking", () => {
  const { overlay, observedRecords } = loadOverlayHarness();

  overlay.showHardBlock({ reason: "violence" });
  const host = overlay._host;
  const hostObs = observedRecords.find((r) => r.target === host);
  assert.ok(hostObs, "expected MutationObserver attached to host");
  assert.ok(
    Array.isArray(hostObs.opts.attributeFilter) &&
      hostObs.opts.attributeFilter.includes("data-cs-layout"),
    "expected attributeFilter to include data-cs-layout"
  );

  // Tamper data-cs-layout="hidden" while hard_block -> must heal back to "full"
  host.setAttribute("data-cs-layout", "hidden");
  overlay._handleMutations();
  assert.equal(host.getAttribute("data-cs-layout"), "full");
  assert.equal(host.style.getPropertyValue("display"), "block");

  // Tamper data-cs-layout="compact" with 240x120 rect while safe_curtain -> must heal back to "full"
  overlay.showSafeCurtain("checking");
  host.setAttribute("data-cs-layout", "compact");
  host._rect = { width: 240, height: 120, top: 12, left: 1028, right: 1268, bottom: 132 };
  overlay._handleMutations();
  assert.equal(host.getAttribute("data-cs-layout"), "full");
  assert.equal(host.style.getPropertyValue("width"), "100%");
  assert.equal(host.style.getPropertyValue("height"), "100%");
});

test("state transitions: hidden -> compact, hidden -> full (curtain/notice/block), full -> compact", () => {
  const { overlay } = loadOverlayHarness();

  // hidden -> compact
  overlay.attach();
  const host = overlay._host;
  assert.equal(host.getAttribute("data-cs-layout"), "hidden");
  assert.equal(host.style.getPropertyValue("display"), "none");

  overlay.setDemoHudEnabled(true);
  assert.equal(host.getAttribute("data-cs-layout"), "compact");
  assert.equal(host.style.getPropertyValue("display"), "block");
  assert.equal(host.style.getPropertyValue("top"), "12px");
  assert.equal(host.style.getPropertyValue("right"), "12px");

  // Back to hidden, then hidden -> full via showSafeCurtain
  overlay.setDemoHudEnabled(false);
  assert.equal(host.getAttribute("data-cs-layout"), "hidden");
  overlay.showSafeCurtain("checking");
  assert.equal(host.getAttribute("data-cs-layout"), "full");

  // hidden -> full via showNotice
  overlay.hide(false);
  assert.equal(host.getAttribute("data-cs-layout"), "hidden");
  overlay.showNotice({ key: "bot_blocked" });
  assert.equal(host.getAttribute("data-cs-layout"), "full");

  // hidden -> full via showHardBlock
  overlay.hide(false);
  assert.equal(host.getAttribute("data-cs-layout"), "hidden");
  overlay.showHardBlock({ reason: "adult" });
  assert.equal(host.getAttribute("data-cs-layout"), "full");

  // full -> compact via hide() when HUD enabled
  overlay.setDemoHudEnabled(true);
  assert.equal(host.getAttribute("data-cs-layout"), "full");
  overlay.hide(false);
  assert.equal(host.getAttribute("data-cs-layout"), "compact");
  assert.equal(host.style.getPropertyValue("display"), "block");
  assert.equal(host.style.getPropertyValue("width"), "auto");
  assert.equal(host.style.getPropertyValue("height"), "auto");
  assert.equal(overlay._hudEl.classList.contains("cs-hud-compact"), true);
});
