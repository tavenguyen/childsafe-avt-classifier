/**
 * ChildSafe AVT Guard - Content Script Entrypoint (YouTube)
 *
 * Wires ChildSafeYouTubeAdapter, ChildSafeShadowOverlay, and ChildSafeBeepController.
 * Handles chrome.storage.onChanged live toggles (demoHudEnabled, beepMode, protectionEnabled)
 * and enforces Safe Curtain / Hard Block / special backend error states.
 */
(() => {
  "use strict";

  const HARD_BLOCK_MESSAGES = Object.freeze({
    platform_age_restricted: "Video này bị giới hạn độ tuổi bởi nền tảng YouTube.",
    violence: "Phát hiện nội dung bạo lực không phù hợp với trẻ em.",
    disturbing: "Phát hiện nội dung gây khó chịu hoặc rùng rợn.",
    nsfw: "Phát hiện nội dung nhạy cảm (18+).",
  });

  const SPECIAL_NOTICE_MAP = Object.freeze({
    YOUTUBE_BOT_BLOCKED: {
      key: "bot_blocked",
      title: "Chặn tải video YouTube",
      subtitle:
        "YouTube đang chặn IP máy chủ đám mây nên chưa thể tải video để kiểm duyệt. Vui lòng thử video mẫu hoặc chuyển sang Colab Tunnel.",
    },
    UNSUPPORTED_LIVESTREAM: {
      key: "livestream",
      title: "Không hỗ trợ Livestream",
      subtitle: "Video phát trực tiếp chưa thể kiểm tra trước toàn bộ nội dung.",
    },
    DEMO_ONLY_RESTRICTED: {
      key: "demo_only",
      title: "Chặn tải video YouTube",
      subtitle:
        "Chế độ Demo chỉ phân tích các video đã có sẵn trên máy chủ đám mây.",
    },
    VIDEO_UNAVAILABLE: {
      key: "video_unavailable",
      title: "Không thể phát video này",
      subtitle:
        "Video bị hạn chế, đã xóa hoặc không có định dạng phù hợp để kiểm tra an toàn.",
    },
    HELPER_OFFLINE: {
      key: "helper_offline",
      title: "Không kết nối được dịch vụ nền",
      subtitle: "Không kết nối được dịch vụ nền tại cổng 8000.",
    },
    UPSTREAM_UNREACHABLE: {
      key: "upstream_unreachable",
      title: "Không kết nối được máy chủ kiểm tra",
      subtitle: "Không kết nối được máy chủ kiểm tra (502).",
    },
  });

  const overlay =
    typeof globalThis.ChildSafeShadowOverlay === "function"
      ? new globalThis.ChildSafeShadowOverlay()
      : globalThis.ChildSafeShadowOverlay || null;

  const beepController =
    typeof globalThis.ChildSafeBeepController === "function"
      ? new globalThis.ChildSafeBeepController()
      : globalThis.ChildSafeBeepController || null;

  let protectionEnabled = true;

  /**
   * Safely invokes a method on an optional UI controller.
   * @param {any} target
   * @param {string} method
   * @param  {...any} args
   */
  function safeCall(target, method, ...args) {
    if (target && typeof target[method] === "function") {
      try {
        target[method](...args);
      } catch (err) {
        console.warn("[ChildSafe] UI call failed:", method, err);
      }
    } else if (target) {
      console.warn("[ChildSafe] Missing method:", method);
    }
  }

  function applySettings(settings) {
    protectionEnabled = settings.protectionEnabled !== false;
    safeCall(overlay, "setDemoHudEnabled", Boolean(settings.demoHudEnabled));
    safeCall(
      beepController,
      "setGlobalMode",
      settings.beepMode === "silent_mute" ? "silent_mute" : "beep"
    );

    if (!protectionEnabled) {
      safeCall(beepController, "stopImmediate");
      safeCall(overlay, "hide");
    }
  }

  function handleSafeCurtain(state) {
    if (!protectionEnabled) return;

    const playerEl = adapter.getPlayerElement();
    if (playerEl) safeCall(overlay, "attach", playerEl);

    if (!state || !state.active) {
      if (!overlay || overlay.getState().mode !== "hard_block") {
        safeCall(overlay, "hide");
      }
      return;
    }

    // Restore true video.muted before ShadowOverlay captures _savedUserMuted.
    safeCall(beepController, "stopImmediate");

    if (state.phase === "notice") {
      const code = state.error_code || "";
      const mapped = Object.prototype.hasOwnProperty.call(SPECIAL_NOTICE_MAP, code)
        ? SPECIAL_NOTICE_MAP[code]
        : null;
      const title = mapped ? mapped.title : "Thông báo kiểm duyệt";
      const subtitle = mapped
        ? mapped.subtitle
        : state.message || "Không thể phân tích video này lúc này.";
      const allowBypass = code === "UNSUPPORTED_LIVESTREAM";
      const isRetryableNotice =
        code === "HELPER_OFFLINE" || code === "UPSTREAM_UNREACHABLE";
      if (overlay && typeof overlay.showNotice === "function") {
        safeCall(overlay, "showNotice", {
          key: mapped ? mapped.key : undefined,
          title,
          subtitle,
          code,
          allowBypass: isRetryableNotice ? false : allowBypass,
          bypassLabel: "Xem livestream (tắt tạm phiên này)",
          onBypass:
            !isRetryableNotice && allowBypass
              ? () => {
                  safeCall(beepController, "stopImmediate");
                  safeCall(adapter, "bypassCurrentLivestream");
                }
              : null,
          retryLabel: isRetryableNotice ? "Thử lại" : undefined,
          onRetry: isRetryableNotice
            ? () => {
                safeCall(adapter, "retryBootstrap");
              }
            : null,
        });
      } else {
        safeCall(overlay, "showSafeCurtain", title, subtitle);
      }
      return;
    }

    // Fail-Closed Safe Curtain (waking_up 35 s, cold_start 8 s, steady_state 3 s).
    const key = state.phase === "waking_up" ? "waking" : "checking";
    const latencyMs =
      typeof state.latency_ms === "number" &&
      Number.isFinite(state.latency_ms) &&
      state.latency_ms >= 0
        ? state.latency_ms
        : undefined;
    if (state.phase === "waking_up") {
      const payload = {
        key,
        phase: state.phase,
        subtitle: state.message || undefined,
        estimatedWaitSec: 20,
      };
      if (latencyMs !== undefined) payload.latencyMs = latencyMs;
      safeCall(overlay, "showSafeCurtain", payload);
    } else if (state.phase || latencyMs !== undefined) {
      const payload = {
        key,
        phase: state.phase || undefined,
        subtitle: state.message || undefined,
      };
      if (latencyMs !== undefined) payload.latencyMs = latencyMs;
      safeCall(overlay, "showSafeCurtain", payload);
    } else {
      safeCall(overlay, "showSafeCurtain", key, state.message || undefined);
    }
  }

  function handleAction(event) {
    if (!protectionEnabled || !event) return;

    const playerEl = adapter.getPlayerElement();
    const videoEl = adapter.getVideoElement();
    if (playerEl) safeCall(overlay, "attach", playerEl);

    if (event.action === "HARD_BLOCK") {
      safeCall(beepController, "stopImmediate");
      const reasonKey = event.triggered_label || event.reason || "";
      const subtitle =
        HARD_BLOCK_MESSAGES[reasonKey] ||
        "Video này đã bị khóa do không phù hợp với trẻ em.";
      safeCall(overlay, "showHardBlock", {
        title: "Video đã bị chặn để bảo vệ trẻ em",
        subtitle,
        reason: reasonKey || "policy_violation",
      });
      if (videoEl) {
        try {
          videoEl.pause();
          videoEl.muted = true;
        } catch {
          // Ignore playback restriction errors.
        }
      }
      return;
    }

    if (!overlay || overlay.getState().mode !== "hard_block") {
      safeCall(overlay, "hide");
    }
  }

  function handleBeepSpans(spans, meta) {
    if (!protectionEnabled) return;
    const videoEl = adapter.getVideoElement();
    if (videoEl) safeCall(beepController, "attach", videoEl);
    safeCall(beepController, "addSpans", spans, meta);
  }

  function handleHudUpdate(hudData) {
    if (!protectionEnabled) return;
    const playerEl = adapter.getPlayerElement();
    if (playerEl) safeCall(overlay, "attach", playerEl);
    safeCall(overlay, "updateDemoHud", hudData);
  }

  function handleReset(reason) {
    safeCall(beepController, "stopImmediate");
    if (reason === "navigation") {
      safeCall(beepController, "clearSpans");
      safeCall(overlay, "clear");
    }
  }

  const adapter = new globalThis.ChildSafeYouTubeAdapter({
    onAction: handleAction,
    onBeepSpans: handleBeepSpans,
    onSafeCurtain: handleSafeCurtain,
    onHudUpdate: handleHudUpdate,
    onReset: handleReset,
    onAdStateChange: (isAd) => safeCall(beepController, "setAdPaused", Boolean(isAd)),
  });

  chrome.storage.local
    .get({
      demoHudEnabled: false,
      beepMode: "beep",
      protectionEnabled: true,
    })
    .then((settings) => {
      applySettings(settings);
      if (protectionEnabled) {
        adapter.mount();
      }
    })
    .catch(() => {
      adapter.mount();
    });

  chrome.storage.onChanged.addListener((changes, areaName) => {
    if (areaName !== "local") return;

    if (changes.demoHudEnabled) {
      const playerEl = adapter.getPlayerElement();
      if (playerEl) safeCall(overlay, "attach", playerEl);
      safeCall(overlay, "setDemoHudEnabled", Boolean(changes.demoHudEnabled.newValue));
    }

    if (changes.beepMode) {
      const nextMode = changes.beepMode.newValue === "silent_mute" ? "silent_mute" : "beep";
      safeCall(beepController, "setGlobalMode", nextMode);
    }

    if (changes.protectionEnabled) {
      protectionEnabled = changes.protectionEnabled.newValue !== false;
      if (protectionEnabled) {
        adapter.mount();
      } else {
        adapter.unmount();
        safeCall(beepController, "stopImmediate");
        safeCall(overlay, "hide");
      }
    }
  });
})();
