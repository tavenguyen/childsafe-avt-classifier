import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";

const REPO_ROOT = path.resolve(import.meta.dirname, "../..");
const BASE_ADAPTER_JS = fs.readFileSync(
  path.join(REPO_ROOT, "extension/adapters/base_adapter.js"),
  "utf8"
);
const YT_ADAPTER_JS = fs.readFileSync(
  path.join(REPO_ROOT, "extension/adapters/youtube_adapter.js"),
  "utf8"
);

function loadYouTubeAdapter() {
  const sandbox = {
    URL,
    Date,
    Math,
    Set,
    Map,
    Promise,
    JSON,
    console,
    crypto: globalThis.crypto,
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    location: {
      href: "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
      pathname: "/watch",
    },
    document: {
      documentElement: { lang: "en" },
      body: {},
      addEventListener() {},
      removeEventListener() {},
      getElementById() {
        return null;
      },
      querySelector() {
        return null;
      },
    },
    chrome: {
      runtime: {
        lastError: null,
        sendMessage() {},
      },
      storage: {
        local: {
          get(defaults, cb) {
            cb({ ...defaults });
          },
          set(_obj, cb) {
            if (cb) cb();
          },
        },
      },
    },
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(BASE_ADAPTER_JS, sandbox);
  vm.runInContext(YT_ADAPTER_JS, sandbox);
  return sandbox.ChildSafeYouTubeAdapter;
}

test("PREPARE_VIDEO is dispatched concurrently before GET_READY resolves", async () => {
  const YouTubeAdapter = loadYouTubeAdapter();
  const events = [];
  let resolveReady;
  const readyPromise = new Promise((resolve) => {
    resolveReady = resolve;
  });

  const adapter = new YouTubeAdapter({
    onReset() {},
    onSafeCurtain() {},
    onHudUpdate() {},
  });
  adapter.mounted = true;
  adapter.videoId = "dQw4w9WgXcQ";
  adapter.sessionId = "00000000-0000-4000-8000-000000000001";
  adapter.videoEl = { currentTime: 0, duration: 120, playbackRate: 1 };
  adapter.playerEl = { classList: { contains: () => false } };
  adapter._tickScheduler = () => {};
  adapter._preloadVideoCaptions = () => {};

  adapter._sendMessage = (msg) => {
    events.push(msg.type);
    if (msg.type === "GET_READY") {
      return readyPromise;
    }
    if (msg.type === "PREPARE_VIDEO") {
      return Promise.resolve({ ok: true, status: 200, data: { status: "warming", verdict: "UNKNOWN" } });
    }
    if (msg.type === "GET_VIDEO_STATUS") {
      return Promise.resolve({ ok: true, status: 200, data: { verdict: "UNKNOWN" } });
    }
    return Promise.resolve({ ok: true, status: 200, data: {} });
  };

  const runPromise = adapter._ensureBackendReadyAndStart(adapter.navigationGen);

  // Yield a microtask: both PREPARE_VIDEO and GET_READY must already be in flight.
  await Promise.resolve();
  assert.ok(events.includes("PREPARE_VIDEO"), "PREPARE_VIDEO must start before GET_READY resolves");
  assert.ok(events.includes("GET_READY"), "GET_READY must be dispatched");
  assert.ok(!events.includes("GET_VIDEO_STATUS"), "GET_VIDEO_STATUS waits for GET_READY");

  resolveReady({ ok: true, status: 200, data: { status: "ready", av_ready: true } });
  await runPromise;

  assert.ok(events.includes("GET_VIDEO_STATUS"), "GET_VIDEO_STATUS runs after GET_READY");
  adapter._clearTimers();
});
