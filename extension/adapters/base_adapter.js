/**
 * ChildSafe AVT Guard - Base Video Adapter Interface
 *
 * Defines the minimal contract separating video lifecycle management
 * from platform-specific DOM details (e.g., YouTubeAdapter).
 */
(() => {
  "use strict";

  class ChildSafeBaseAdapter {
    /**
     * @param {Object} [callbacks]
     * @param {(event: object) => void} [callbacks.onAction]
     * @param {(spans: Array<object>, meta: object) => void} [callbacks.onBeepSpans]
     * @param {(state: object) => void} [callbacks.onSafeCurtain]
     * @param {(hudData: object) => void} [callbacks.onHudUpdate]
     * @param {(reason: string, videoId: string | null) => void} [callbacks.onReset]
     */
    constructor(callbacks = {}) {
      this.callbacks = {
        onAction: typeof callbacks.onAction === "function" ? callbacks.onAction : () => {},
        onBeepSpans:
          typeof callbacks.onBeepSpans === "function" ? callbacks.onBeepSpans : () => {},
        onSafeCurtain:
          typeof callbacks.onSafeCurtain === "function" ? callbacks.onSafeCurtain : () => {},
        onHudUpdate:
          typeof callbacks.onHudUpdate === "function" ? callbacks.onHudUpdate : () => {},
        onReset: typeof callbacks.onReset === "function" ? callbacks.onReset : () => {},
      };
      this.sessionId = ChildSafeBaseAdapter.generateSessionId();
      this.videoId = null;
      this.mounted = false;
    }

    /**
     * Generates a fresh ephemeral UUIDv4 session identifier.
     * @returns {string}
     */
    static generateSessionId() {
      if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
        return crypto.randomUUID();
      }
      const bytes = new Uint8Array(16);
      crypto.getRandomValues(bytes);
      bytes[6] = (bytes[6] & 0x0f) | 0x40;
      bytes[8] = (bytes[8] & 0x3f) | 0x80;
      const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
      return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
    }

    /**
     * Extracts a platform-specific video ID from a URL string.
     * @param {string} _url
     * @returns {string | null}
     */
    extractVideoId(_url) {
      throw new Error("extractVideoId() must be implemented by subclass");
    }

    /**
     * Returns the active HTMLVideoElement, or null if not yet mounted.
     * @returns {HTMLVideoElement | null}
     */
    getVideoElement() {
      throw new Error("getVideoElement() must be implemented by subclass");
    }

    /**
     * Returns an optional BCP-47 audio language hint, or null.
     * @returns {string | null}
     */
    getAudioLang() {
      return null;
    }

    /**
     * Returns true if an advertisement is currently playing.
     * @returns {boolean}
     */
    isAdShowing() {
      return false;
    }

    /**
     * Starts observing navigation and scheduling inference requests.
     */
    mount() {
      throw new Error("mount() must be implemented by subclass");
    }

    /**
     * Cleans up listeners, timers, and observers.
     */
    unmount() {
      throw new Error("unmount() must be implemented by subclass");
    }
  }

  globalThis.ChildSafeBaseAdapter = ChildSafeBaseAdapter;
})();
