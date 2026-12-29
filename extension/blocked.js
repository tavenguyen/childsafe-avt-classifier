/**
 * ChildSafe AVT - Blocked Page Controller (SEC-5)
 *
 * Strictly renders URL parameters via textContent only (no innerHTML).
 */
(() => {
  "use strict";

  const YOUTUBE_HOME_URL = "https://www.youtube.com/";
  const DEFAULT_SEARCH_HOME_URL = "https://www.google.com/?safe=active";

  function isYouTubeBlock(domain, category) {
    const cleanDomain = String(domain || "").trim().toLowerCase().replace(/\.+$/, "");
    const cleanCategory = String(category || "").trim().toLowerCase();
    if (cleanCategory.startsWith("youtube_")) return true;
    return (
      cleanDomain === "youtube.com" ||
      cleanDomain.endsWith(".youtube.com") ||
      cleanDomain === "youtu.be"
    );
  }

  function resolveHomeTarget(domain, category) {
    if (isYouTubeBlock(domain, category)) {
      return {
        url: YOUTUBE_HOME_URL,
        label: "Quay về Trang chủ YouTube",
      };
    }
    return {
      url: DEFAULT_SEARCH_HOME_URL,
      label: "Quay về Trang chủ Tìm kiếm",
    };
  }

  function init() {
    const params = new URLSearchParams(window.location.search);
    const domain = params.get("domain");
    const category = params.get("category");
    const homeTarget = resolveHomeTarget(domain, category);

    const domainEl = document.getElementById("blocked-domain");
    const categoryEl = document.getElementById("blocked-category");
    const backBtn = document.getElementById("btn-back");
    const homeBtn = document.getElementById("btn-home");

    if (domainEl) {
      domainEl.textContent = domain && domain.trim() ? domain.trim() : "Không xác định";
    }
    if (categoryEl) {
      categoryEl.textContent =
        category && category.trim() ? category.trim() : "Nội dung không phù hợp";
    }
    if (homeBtn) {
      homeBtn.textContent = homeTarget.label;
    }

    if (backBtn) {
      backBtn.addEventListener("click", () => {
        // Step back 2 entries to skip over the blocked page in browser history
        // and avoid bfcache flashing sensitive content.
        if (window.history.length > 2) {
          window.history.go(-2);
          if (typeof setTimeout === "function") {
            setTimeout(() => {
              if (
                window.location &&
                typeof window.location.pathname === "string" &&
                window.location.pathname.endsWith("/blocked.html")
              ) {
                window.location.replace(homeTarget.url);
              }
            }, 250);
          }
        } else {
          window.location.replace(homeTarget.url);
        }
      });
    }

    if (homeBtn) {
      homeBtn.addEventListener("click", () => {
        window.location.replace(homeTarget.url);
      });
    }
  }

  globalThis.__ChildSafeBlockedPageTest = {
    YOUTUBE_HOME_URL,
    DEFAULT_SEARCH_HOME_URL,
    isYouTubeBlock,
    resolveHomeTarget,
  };

  if (typeof document !== "undefined") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", init);
    } else {
      init();
    }
  }
})();
