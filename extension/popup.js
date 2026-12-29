/**
 * ChildSafe AVT - Popup Controller (Phase 3)
 *
 * Implements:
 * - SEC-5: validateBackendUrl(raw) allowing only https://*.modal.run,
 *          https://*.trycloudflare.com, http://localhost:<port>, http://127.0.0.1:<port>.
 * - chrome.storage.local persistence.
 * - GET_READY wake-up trigger via background.js.
 * - Zero innerHTML with dynamic data (textContent only).
 */
(() => {
  "use strict";

  const STORAGE_KEYS = {
    backendUrl: "backendUrl",
    demoAccessCode: "demoAccessCode",
    demoHudEnabled: "demoHudEnabled",
    beepMode: "beepMode",
    protectionEnabled: "protectionEnabled",
    visualLayer4Enabled: "visualLayer4Enabled",
    forumTextGuardEnabled: "forumTextGuardEnabled"
  };

  const SAFE_CACHE_KEY = "localSafeSeenCache";
  const VISUAL_HOST_CACHE_KEY = "visualHostCache";
  const VISUAL_SAFE_HOST_CACHE_KEY = "visualSafeHostCache";

  /**
   * Validates the configured backend URL per SEC-5.
   * Returns { valid: boolean, normalized?: string, error?: string }.
   */
  function validateBackendUrl(raw) {
    if (typeof raw !== "string") {
      return { valid: false, error: "URL không hợp lệ." };
    }

    const trimmed = raw.trim();
    if (!trimmed) {
      return { valid: false, error: "Vui lòng nhập URL Backend." };
    }

    if (trimmed.includes("\\") || /%2e/i.test(trimmed) || trimmed.includes("..")) {
      return { valid: false, error: "URL không được chứa ký tự điều hướng đường dẫn." };
    }

    let parsed;
    try {
      parsed = new URL(trimmed);
    } catch (_) {
      return { valid: false, error: "Định dạng URL không hợp lệ." };
    }

    if (parsed.username || parsed.password) {
      return { valid: false, error: "URL không được chứa thông tin đăng nhập." };
    }

    if (parsed.pathname && parsed.pathname !== "/" && parsed.pathname.includes("..")) {
      return { valid: false, error: "Đường dẫn URL không hợp lệ." };
    }

    const protocol = parsed.protocol;
    const hostname = parsed.hostname.toLowerCase();

    const isModal = protocol === "https:" && /^[a-z0-9-]+(\.[a-z0-9-]+)*\.modal\.run$/.test(hostname);
    const isCloudflare =
      protocol === "https:" && /^[a-z0-9-]+(\.[a-z0-9-]+)*\.trycloudflare\.com$/.test(hostname);
    const isLocalhost =
      protocol === "http:" &&
      (hostname === "localhost" || hostname === "127.0.0.1") &&
      parsed.port !== "";

    if (!isModal && !isCloudflare && !isLocalhost) {
      return {
        valid: false,
        error:
          "Chỉ cho phép https://*.modal.run, https://*.trycloudflare.com, http://localhost:<port>, hoặc http://127.0.0.1:<port>."
      };
    }

    return { valid: true, normalized: parsed.origin };
  }

  globalThis.validateBackendUrl = validateBackendUrl;

  function setStatusIndicator(dotEl, state) {
    if (!dotEl) return;
    dotEl.classList.remove("ready", "warming", "error");
    if (state === "ready" || state === "warming" || state === "error") {
      dotEl.classList.add(state);
    }
  }

  function formatReadyStatus(response) {
    if (!response) {
      return { dot: "error", text: "Trạng thái: Không nhận được phản hồi từ background." };
    }

    const data = response.data || response;
    const status = response.status || (response.ok ? 200 : 0);

    if (response.error) {
      return { dot: "error", text: `Lỗi kết nối: ${String(response.error)}` };
    }

    const avState =
      data.av_ready !== undefined
        ? data.av_ready
          ? "sẵn sàng"
          : "chưa sẵn sàng"
        : data.av && typeof data.av === "object"
          ? data.av.ready
            ? "sẵn sàng"
            : "chưa sẵn sàng"
          : "—";

    const txState =
      data.transcript_ready !== undefined
        ? data.transcript_ready
          ? "sẵn sàng"
          : "chưa sẵn sàng"
        : data.transcript && typeof data.transcript === "object"
          ? data.transcript.ready
            ? "sẵn sàng"
            : "chưa sẵn sàng"
          : "—";

    if (status === 429) {
      return {
        dot: "warming",
        text: "Máy chủ đang giới hạn tạm thời (429). Chờ vài giây rồi thử lại."
      };
    }

    if (status === 503 || data.status === "warming_up") {
      return {
        dot: "warming",
        text: `Đang khởi động (503) | AV: ${avState} | Transcript: ${txState}`
      };
    }

    if (response.ok || status === 200 || data.ready === true || data.status === "ok") {
      return {
        dot: "ready",
        text: `Sẵn sàng | AV: ${avState} | Transcript: ${txState}`
      };
    }

    return {
      dot: "error",
      text: `Chưa sẵn sàng (${status || "lỗi"}) | AV: ${avState} | Transcript: ${txState}`
    };
  }

  function sendReadyRequest(backendUrl) {
    return new Promise((resolve) => {
      if (!globalThis.chrome || !chrome.runtime || !chrome.runtime.sendMessage) {
        resolve({ ok: false, error: "Chrome runtime không khả dụng." });
        return;
      }

      try {
        chrome.runtime.sendMessage(
          { type: "GET_READY", backendUrl, phase: "waking_up" },
          (resp) => {
            if (chrome.runtime.lastError) {
              resolve({ ok: false, error: chrome.runtime.lastError.message });
              return;
            }
            resolve(resp);
          }
        );
      } catch (err) {
        resolve({ ok: false, error: err && err.message ? err.message : String(err) });
      }
    });
  }

  function loadSettings() {
    return new Promise((resolve) => {
      if (!globalThis.chrome || !chrome.storage || !chrome.storage.local) {
        resolve({});
        return;
      }
      chrome.storage.local.get(Object.values(STORAGE_KEYS), (result) => {
        resolve(result || {});
      });
    });
  }

  function saveSettings(values) {
    return new Promise((resolve) => {
      if (!globalThis.chrome || !chrome.storage || !chrome.storage.local) {
        resolve();
        return;
      }
      chrome.storage.local.set(values, () => resolve());
    });
  }

  function clearSafeCache() {
    return new Promise((resolve) => {
      if (!globalThis.chrome || !chrome.storage || !chrome.storage.local) {
        resolve(false);
        return;
      }
      try {
        chrome.storage.local.remove(
          [SAFE_CACHE_KEY, VISUAL_HOST_CACHE_KEY, VISUAL_SAFE_HOST_CACHE_KEY],
          () => {
          if (chrome.runtime && chrome.runtime.lastError) {
            resolve(false);
            return;
          }
          resolve(true);
        });
      } catch (_) {
        resolve(false);
      }
    });
  }

  const TEST_BEEP_DURATION_S = 0.45;
  const TEST_BEEP_FADE_S = 0.015;
  const TEST_BEEP_SAMPLE_GAIN = 0.55;
  const TEST_BEEP_FALLBACK_GAIN = 0.30;
  const TEST_BEEP_FALLBACK_FREQ = 1000;

  async function playTestBeep() {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) {
      throw new Error("AudioContext unavailable");
    }

    const ctx = new AudioCtx();
    let mode = "sample";
    try {
      if (ctx.state === "suspended") {
        await ctx.resume();
      }

      const gain = ctx.createGain();
      gain.connect(ctx.destination);

      let source = null;
      let peakGain = TEST_BEEP_SAMPLE_GAIN;

      try {
        const assetUrl =
          typeof chrome !== "undefined" && chrome.runtime && typeof chrome.runtime.getURL === "function"
            ? chrome.runtime.getURL("assets/censor_beep.ogg")
            : null;
        if (!assetUrl) {
          throw new Error("chrome.runtime.getURL unavailable");
        }
        const resp = await fetch(assetUrl);
        if (!resp.ok) {
          throw new Error(`HTTP ${resp.status}`);
        }
        const arrayBuf = await resp.arrayBuffer();
        const audioBuf = await ctx.decodeAudioData(arrayBuf);
        const bufSrc = ctx.createBufferSource();
        bufSrc.buffer = audioBuf;
        bufSrc.loop = audioBuf.duration < TEST_BEEP_DURATION_S;
        source = bufSrc;
      } catch (_) {
        mode = "fallback";
        peakGain = TEST_BEEP_FALLBACK_GAIN;
        const osc = ctx.createOscillator();
        osc.type = "sine";
        osc.frequency.setValueAtTime(TEST_BEEP_FALLBACK_FREQ, ctx.currentTime);
        source = osc;
      }

      const startAt = ctx.currentTime;
      const endAt = startAt + TEST_BEEP_DURATION_S;
      gain.gain.setValueAtTime(0, startAt);
      gain.gain.linearRampToValueAtTime(peakGain, startAt + TEST_BEEP_FADE_S);
      gain.gain.setValueAtTime(peakGain, endAt - TEST_BEEP_FADE_S);
      gain.gain.linearRampToValueAtTime(0, endAt);

      source.connect(gain);
      source.start(startAt);
      source.stop(endAt);

      await new Promise((resolve) => {
        setTimeout(resolve, Math.round(TEST_BEEP_DURATION_S * 1000) + 40);
      });

      return mode;
    } finally {
      try {
        await ctx.close();
      } catch (_) {
        // Ignore close errors.
      }
    }
  }

  async function init() {
    const urlInput = document.getElementById("backend-url");
    const urlError = document.getElementById("url-error");
    const accessCodeInput = document.getElementById("access-code");
    const saveBtn = document.getElementById("btn-save");
    const wakeBtn = document.getElementById("btn-wake");
    const feedback = document.getElementById("save-feedback");
    const statusDot = document.getElementById("status-dot");
    const statusLine = document.getElementById("server-status");
    const protectionToggle = document.getElementById("toggle-protection");
    const visualL4Toggle = document.getElementById("visual-l4-toggle");
    const forumTextToggle = document.getElementById("forum-text-toggle");
    const demoHudToggle = document.getElementById("toggle-demo-hud");
    const beepModeSelect = document.getElementById("beep-mode");
    const testBeepBtn = document.getElementById("test-beep-btn");
    const testBeepStatus = document.getElementById("test-beep-status");
    const clearCacheBtn = document.getElementById("btn-clear-safe-cache");
    const cacheFeedback = document.getElementById("cache-feedback");
    const tabCaptureBtn = document.getElementById("btn-tab-capture");
    const tabCaptureStatus = document.getElementById("tab-capture-status");
    const diagnoseBtn = document.getElementById("btn-diagnose-tab");
    const copyDiagBtn = document.getElementById("btn-copy-diag");
    const diagOutput = document.getElementById("diag-output");

    const stored = await loadSettings();
    if (urlInput && typeof stored.backendUrl === "string") {
      urlInput.value = stored.backendUrl;
    }
    if (accessCodeInput && typeof stored.demoAccessCode === "string") {
      accessCodeInput.value = stored.demoAccessCode;
    }
    if (protectionToggle) {
      protectionToggle.checked = stored.protectionEnabled !== false;
    }
    if (visualL4Toggle) {
      visualL4Toggle.checked = stored.visualLayer4Enabled !== false;
    }
    if (forumTextToggle) {
      forumTextToggle.checked = stored.forumTextGuardEnabled !== false;
    }
    if (demoHudToggle) {
      demoHudToggle.checked = Boolean(stored.demoHudEnabled);
    }
    if (beepModeSelect) {
      beepModeSelect.value = stored.beepMode === "silent_mute" ? "silent_mute" : "beep";
    }

    if (saveBtn) {
      saveBtn.addEventListener("click", async () => {
        if (feedback) feedback.textContent = "";
        if (urlError) urlError.textContent = "";

        const check = validateBackendUrl(urlInput ? urlInput.value : "");
        if (!check.valid) {
          if (urlError) urlError.textContent = check.error;
          return;
        }

        if (urlInput) urlInput.value = check.normalized;
        await saveSettings({
          [STORAGE_KEYS.backendUrl]: check.normalized,
          [STORAGE_KEYS.demoAccessCode]: accessCodeInput ? accessCodeInput.value.trim() : "",
          [STORAGE_KEYS.protectionEnabled]: protectionToggle ? Boolean(protectionToggle.checked) : true,
          [STORAGE_KEYS.visualLayer4Enabled]: visualL4Toggle ? Boolean(visualL4Toggle.checked) : true,
          [STORAGE_KEYS.forumTextGuardEnabled]: forumTextToggle ? Boolean(forumTextToggle.checked) : true,
          [STORAGE_KEYS.demoHudEnabled]: demoHudToggle ? Boolean(demoHudToggle.checked) : false,
          [STORAGE_KEYS.beepMode]:
            beepModeSelect && beepModeSelect.value === "silent_mute" ? "silent_mute" : "beep"
        });

        if (feedback) feedback.textContent = "Đã lưu cài đặt.";
      });
    }

    if (wakeBtn) {
      wakeBtn.addEventListener("click", async () => {
        if (urlError) urlError.textContent = "";
        if (statusLine) {
          statusLine.textContent = "Đang đánh thức server (có thể mất 20–30 s)...";
        }
        setStatusIndicator(statusDot, "warming");

        const check = validateBackendUrl(urlInput ? urlInput.value : "");
        if (!check.valid) {
          if (urlError) urlError.textContent = check.error;
          if (statusLine) statusLine.textContent = "Trạng thái: URL Backend không hợp lệ.";
          setStatusIndicator(statusDot, "error");
          return;
        }

        let resp = null;
        for (let attempt = 1; attempt <= 3; attempt++) {
          if (statusLine && attempt > 1) {
            statusLine.textContent = `Đang đánh thức server (${attempt}/3)...`;
          }
          resp = await sendReadyRequest(check.normalized);
          const status = resp && resp.status;
          if (status === 429) {
            setStatusIndicator(statusDot, "warming");
            if (statusLine) {
              statusLine.textContent =
                "Máy chủ đang giới hạn tạm thời (429). Chờ vài giây rồi thử lại.";
            }
            return;
          }
          if (
            (resp && resp.ok) ||
            status === 401 ||
            status === 403 ||
            status === 404
          ) {
            break;
          }
        }
        const formatted = formatReadyStatus(resp);
        setStatusIndicator(statusDot, formatted.dot);
        if (statusLine) statusLine.textContent = formatted.text;
      });
    }

    if (protectionToggle) {
      protectionToggle.addEventListener("change", async () => {
        await saveSettings({
          [STORAGE_KEYS.protectionEnabled]: Boolean(protectionToggle.checked)
        });
      });
    }

    if (visualL4Toggle) {
      visualL4Toggle.addEventListener("change", async () => {
        await saveSettings({
          [STORAGE_KEYS.visualLayer4Enabled]: Boolean(visualL4Toggle.checked)
        });
      });
    }

    if (forumTextToggle) {
      forumTextToggle.addEventListener("change", async () => {
        await saveSettings({
          [STORAGE_KEYS.forumTextGuardEnabled]: Boolean(forumTextToggle.checked)
        });
      });
    }

    if (demoHudToggle) {
      demoHudToggle.addEventListener("change", async () => {
        await saveSettings({ [STORAGE_KEYS.demoHudEnabled]: Boolean(demoHudToggle.checked) });
      });
    }

    if (clearCacheBtn) {
      clearCacheBtn.addEventListener("click", async () => {
        if (cacheFeedback) cacheFeedback.textContent = "";
        const ok = await clearSafeCache();
        if (cacheFeedback) {
          cacheFeedback.textContent = ok
            ? "Đã xóa cache an toàn & web chặn."
            : "Không thể xóa cache an toàn & web chặn.";
        }
      });
    }

    if (tabCaptureBtn) {
      let currentTabId = null;
      let isActiveOnCurrentTab = false;

      const sendRuntimeMsg = (msg) =>
        new Promise((resolve) => {
          if (!globalThis.chrome || !chrome.runtime || !chrome.runtime.sendMessage) {
            resolve({ ok: false, detail: "Chrome runtime không khả dụng." });
            return;
          }
          try {
            chrome.runtime.sendMessage(msg, (resp) => {
              if (chrome.runtime && chrome.runtime.lastError) {
                resolve({ ok: false, detail: chrome.runtime.lastError.message });
                return;
              }
              resolve(resp || { ok: false, detail: "Không nhận được phản hồi." });
            });
          } catch (err) {
            resolve({ ok: false, detail: err && err.message ? err.message : String(err) });
          }
        });

      const refreshTabCaptureUi = async () => {
        if (globalThis.chrome && chrome.tabs && typeof chrome.tabs.query === "function") {
          try {
            const tabs = await new Promise((resolve) => {
              chrome.tabs.query({ active: true, currentWindow: true }, (res) => resolve(res || []));
            });
            const activeTab = Array.isArray(tabs) && tabs.length > 0 ? tabs[0] : null;
            currentTabId = activeTab && typeof activeTab.id === "number" ? activeTab.id : null;
          } catch (_) {
            currentTabId = null;
          }
        }
        const statusResp = await sendRuntimeMsg({
          type: "GET_TAB_CAPTURE_STATUS",
          tabId: currentTabId
        });
        const data = statusResp && statusResp.data ? statusResp.data : {};
        isActiveOnCurrentTab = Boolean(
          data.active && currentTabId !== null && data.tabId === currentTabId
        );
        tabCaptureBtn.textContent = isActiveOnCurrentTab
          ? "Dừng quét AV tab này"
          : "Bật quét AV toàn diện (Beta)";
        if (tabCaptureStatus) {
          if (isActiveOnCurrentTab) {
            tabCaptureStatus.textContent = "Đang quét AV toàn diện trên tab này.";
          } else if (data.drmDetected) {
            tabCaptureStatus.textContent =
              "Trang này dùng DRM (bảo vệ bản quyền), không thể quét bằng tabCapture.";
          } else {
            tabCaptureStatus.textContent = "";
          }
        }
      };

      refreshTabCaptureUi().catch(() => {});

      tabCaptureBtn.addEventListener("click", async () => {
        if (tabCaptureBtn.disabled) return;
        tabCaptureBtn.disabled = true;
        try {
          if (isActiveOnCurrentTab) {
            const resp = await sendRuntimeMsg({ type: "STOP_TAB_CAPTURE" });
            if (resp && resp.ok) {
              isActiveOnCurrentTab = false;
              tabCaptureBtn.textContent = "Bật quét AV toàn diện (Beta)";
              if (tabCaptureStatus) tabCaptureStatus.textContent = "Đã dừng quét AV tab này.";
            } else if (tabCaptureStatus) {
              tabCaptureStatus.textContent =
                (resp && resp.detail) || "Không thể dừng quét AV.";
            }
          } else {
            const resp = await sendRuntimeMsg({
              type: "START_TAB_CAPTURE",
              tabId: currentTabId
            });
            if (resp && resp.ok) {
              isActiveOnCurrentTab = true;
              tabCaptureBtn.textContent = "Dừng quét AV tab này";
              if (tabCaptureStatus) {
                tabCaptureStatus.textContent = "Đang quét AV toàn diện trên tab này.";
              }
            } else {
              isActiveOnCurrentTab = false;
              tabCaptureBtn.textContent = "Bật quét AV toàn diện (Beta)";
              if (tabCaptureStatus) {
                tabCaptureStatus.textContent =
                  (resp && resp.detail) ||
                  "Không thể bật quét AV (trang YouTube, Gmail, ngân hàng, nội bộ hoặc DRM).";
              }
            }
          }
        } finally {
          tabCaptureBtn.disabled = false;
        }
      });
    }

    let lastDiagJson = "";
    if (diagnoseBtn && diagOutput) {
      diagnoseBtn.addEventListener("click", () => {
        if (!globalThis.chrome || !chrome.runtime || !chrome.runtime.sendMessage) {
          diagOutput.style.display = "block";
          diagOutput.textContent = "Chrome runtime không khả dụng.";
          return;
        }
        diagnoseBtn.disabled = true;
        diagOutput.style.display = "block";
        diagOutput.textContent = "Đang thu thập chẩn đoán...";
        try {
          chrome.runtime.sendMessage({ type: "GET_TAB_DIAGNOSTIC" }, (resp) => {
            diagnoseBtn.disabled = false;
            if (chrome.runtime && chrome.runtime.lastError) {
              diagOutput.textContent = `Lỗi: ${chrome.runtime.lastError.message}`;
              return;
            }
            const payload = resp && resp.data ? resp.data : resp;
            lastDiagJson = JSON.stringify(payload || {}, null, 2);
            diagOutput.textContent = lastDiagJson;
            if (copyDiagBtn) copyDiagBtn.style.display = "inline-block";
          });
        } catch (err) {
          diagnoseBtn.disabled = false;
          diagOutput.textContent = `Lỗi: ${err && err.message ? err.message : String(err)}`;
        }
      });
    }

    if (copyDiagBtn) {
      copyDiagBtn.addEventListener("click", async () => {
        if (!lastDiagJson) return;
        try {
          if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
            await navigator.clipboard.writeText(lastDiagJson);
            if (cacheFeedback) cacheFeedback.textContent = "Đã copy JSON chẩn đoán.";
          }
        } catch (_) {
          if (cacheFeedback) cacheFeedback.textContent = "Không thể copy JSON.";
        }
      });
    }

    if (beepModeSelect) {
      beepModeSelect.addEventListener("change", async () => {
        const mode = beepModeSelect.value === "silent_mute" ? "silent_mute" : "beep";
        await saveSettings({ [STORAGE_KEYS.beepMode]: mode });
      });
    }

    if (testBeepBtn) {
      testBeepBtn.addEventListener("click", async () => {
        if (testBeepBtn.disabled) return;
        testBeepBtn.disabled = true;
        if (testBeepStatus) testBeepStatus.textContent = "";
        try {
          const mode = await playTestBeep();
          if (testBeepStatus) {
            testBeepStatus.textContent =
              mode === "sample"
                ? "Đã phát thử (censor_beep.ogg)"
                : "Đã phát thử (1000 Hz fallback)";
          }
        } catch (_) {
          if (testBeepStatus) {
            testBeepStatus.textContent =
              "Không thể phát thử âm thanh (kiểm tra quyền loa/trình duyệt)";
          }
        } finally {
          testBeepBtn.disabled = false;
        }
      });
    }
  }

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", init);
    } else {
      init();
    }
  }
})();
