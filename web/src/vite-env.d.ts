/// <reference types="vite/client" />

// Chrome and Edge announce a short sentence to screen readers without a live region (Modern Web Guidance,
// accessible announcements). Not yet in TypeScript's DOM types.
interface Document {
  ariaNotify?(message: string, options?: { priority?: "normal" | "high" }): void;
}
