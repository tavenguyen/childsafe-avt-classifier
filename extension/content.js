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

  const SPECIAL_NOTICE_MESSAGES = Object.freeze({
    YOUTUBE_BOT_BLOCKED:
      "YouTube đang chặn IP máy chủ đám mây. Vui lòng thử video mẫu trong Demo Pack hoặc chuyển sang Colab Tunnel trong Popup.",
    UNSUPPORTED_LIVESTREAM:
      "Video trực tiếp (Livestream) chưa được hỗ trợ bảo vệ thời gian thực.",
    DEMO_ONLY_RESTRICTED:
      "Máy chủ đang bật chế độ DEMO_ONLY_MODE. Chỉ các video trong Demo Pack được phép phát.",
  });

  const overlay =
    typeof globalThis.ChildSafeShadowOverlay === "function"
      ? new globalThis.ChildSafeShadowOverlay()
      : null;

  const beepController =
    typeof globalThis.ChildSafeBeepController === "function"
      ? new globalThis.ChildSafeBeepController()
      : null;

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
      } catch {
        // Keep content script resilient across UI module variants.
      }
    }
  }

  function applySettings(settings) {
    protectionEnabled = settings.protectionEnabled !== false;
    safeCall(overlay, "setDemoHudEnabled", Boolean(settings.demoHudEnabled));
    safeCall(
      beepController,
      "setMode",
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
    const videoEl = adapter.getVideoElement();
    if (playerEl) safeCall(overlay, "mount", playerEl, videoEl);

    if (!state || !state.active) {
      safeCall(overlay, "hideSafeCurtain");
      safeCall(overlay, "hide");
      return;
    }

    if (state.phase === "notice") {
      const code = state.error_code || "";
      const message =
        SPECIAL_NOTICE_MESSAGES[code] ||
        state.message ||
        "Không thể phân tích video này lúc này.";
      safeCall(beepController, "stopImmediate");
      safeCall(overlay, "showSafeCurtain", {
        phase: "notice",
        error_code: code,
        message,
      });
      return;
    }

    // Fail-Closed Safe Curtain (waking_up 35 s, cold_start 8 s, steady_state 3 s).
    safeCall(overlay, "showSafeCurtain", {
      phase: state.phase || "steady_state",
      error_code: state.error_code || null,
      message: state.message || "Đang kiểm tra độ an toàn video...",
    });
  }

  function handleAction(event) {
    if (!protectionEnabled || !event) return;

    const playerEl = adapter.getPlayerElement();
    const videoEl = adapter.getVideoElement();
    if (playerEl) safeCall(overlay, "mount", playerEl, videoEl);

    if (event.action === "HARD_BLOCK") {
      safeCall(beepController, "stopImmediate");
      const reasonKey = event.triggered_label || event.reason || "";
      const message =
        HARD_BLOCK_MESSAGES[reasonKey] ||
        "Video này đã bị khóa do không phù hợp với trẻ em.";
      safeCall(overlay, "showHardBlock", {
        reason: reasonKey || "policy_violation",
        message,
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

    safeCall(overlay, "hideSafeCurtain");
  }

  function handleBeepSpans(spans, meta) {
    if (!protectionEnabled) return;
    const videoEl = adapter.getVideoElement();
    if (videoEl) safeCall(beepController, "attach", videoEl);
    safeCall(beepController, "addSpans", spans, meta);
  }

  function handleHudUpdate(hudData) {
    if (!protectionEnabled) return;
    safeCall(overlay, "updateHud", hudData);
  }

  function handleReset(reason) {
    safeCall(beepController, "stopImmediate");
    if (reason === "navigation") {
      safeCall(beepController, "clearSpans");
      safeCall(overlay, "reset");
    }
  }

  const adapter = new globalThis.ChildSafeYouTubeAdapter({
    onAction: handleAction,
    onBeepSpans: handleBeepSpans,
    onSafeCurtain: handleSafeCurtain,
    onHudUpdate: handleHudUpdate,
    onReset: handleReset,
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
      safeCall(overlay, "setDemoHudEnabled", Boolean(changes.demoHudEnabled.newValue));
    }

    if (changes.beepMode) {
      const nextMode = changes.beepMode.newValue === "silent_mute" ? "silent_mute" : "beep";
      safeCall(beepController, "setMode", nextMode);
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
