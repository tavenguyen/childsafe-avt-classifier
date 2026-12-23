/**
 * ChildSafe AVT - Blocked Page Controller (SEC-5)
 *
 * Strictly renders URL parameters via textContent only (no innerHTML).
 */
(() => {
  "use strict";

  const HOME_URL = "https://www.youtube.com/";

  function init() {
    const params = new URLSearchParams(window.location.search);
    const domain = params.get("domain");
    const category = params.get("category");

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

    if (backBtn) {
      backBtn.addEventListener("click", () => {
        if (window.history.length > 1) {
          window.history.back();
        } else {
          window.location.assign(HOME_URL);
        }
      });
    }

    if (homeBtn) {
      homeBtn.addEventListener("click", () => {
        window.location.assign(HOME_URL);
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
