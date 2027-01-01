import "@testing-library/jest-dom/vitest";

// Newer Node versions have their own localStorage, which hides jsdom's and is
// unusable without a storage file. Tests must always get the browser-like one.
const dom = (globalThis as unknown as { jsdom?: { window: Window } }).jsdom;
if (dom) {
  for (const key of ["localStorage", "sessionStorage"] as const) {
    Object.defineProperty(globalThis, key, {
      value: dom.window[key],
      configurable: true,
      writable: true,
    });
  }
}

// A hint (popover="hint") is closed until the person shows interest in its button, and a closed popover is
// neither drawn nor read out. jsdom does not know popovers, so queries skip them as the browser would.
import { configure } from "@testing-library/dom";
// A popover the app has opened carries data-open (the toast), so its text can be read.
configure({ defaultIgnore: "script, style, [popover]:not([data-open]), [popover]:not([data-open]) *" });
// jsdom hides every popover but cannot open one, so an opened one is shown here as the browser would.
document.head.append(Object.assign(document.createElement("style"), { textContent: "[popover][data-open] { display: block !important; }" }));

// jsdom has no dialog methods. This stands in for what the browser does with showModal(): open, start on
// the first field or button, close on Escape (a close request, with its cancel event) and give focus back
// to what had it. The page behind being closed off is the browser's own work and is not imitated here.
type TestDialog = HTMLDialogElement & { opener?: Element | null };
if (typeof HTMLDialogElement !== "undefined" && !HTMLDialogElement.prototype.showModal) {
  const FOCUSABLE = 'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
  HTMLDialogElement.prototype.showModal = function (this: TestDialog) {
    this.opener = document.activeElement;
    this.setAttribute("open", "");
    (this.querySelector<HTMLElement>("[autofocus]") ?? this.querySelector<HTMLElement>(FOCUSABLE))?.focus();
  };
  HTMLDialogElement.prototype.close = function (this: TestDialog, value?: string) {
    if (!this.hasAttribute("open")) return;
    this.removeAttribute("open");
    if (value !== undefined) this.returnValue = value;
    this.dispatchEvent(new Event("close"));
    (this.opener as HTMLElement | null)?.focus?.();
  };
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || event.defaultPrevented) return;
    const top = [...document.querySelectorAll<HTMLDialogElement>("dialog[open]")].pop();
    if (!top) return;
    const cancel = new Event("cancel", { cancelable: true });
    top.dispatchEvent(cancel);
    if (!cancel.defaultPrevented) top.close();
  });
}

// jsdom draws nothing, so nothing is ever resized: a watcher that never fires is what the browser would do.
if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
}
