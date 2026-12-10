import { useSyncExternalStore } from "react";

/** What the page header says about the person's own saves: "Saving" while any is on its way, then "Saved"
 * with the time of the last one that went through (docs/design.md, Feedback after an action). A save that
 * fails, or that had nothing to send, leaves the last "Saved" as it was: its own place says what went wrong. */
let pending = 0;
let last = "";
// A screen that closes forgets its saves, also one still on its way.
let screen = 0;
const listeners = new Set<() => void>();
const tell = () => listeners.forEach((l) => l());
const read = () => (pending > 0 ? "Saving" : last);

/** Follows one save. `work` resolves to something falsy when there was nothing to save. */
export async function saving<T>(work: () => Promise<T>): Promise<T> {
  pending += 1;
  const from = screen;
  tell();
  try {
    const done = await work();
    if (done && from === screen) last = `Saved ${new Date().toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`;
    return done;
  } finally {
    // A save from a screen since closed was already forgotten.
    if (from === screen) pending -= 1;
    tell();
  }
}

export function useSaving(): string {
  return useSyncExternalStore((l) => (listeners.add(l), () => void listeners.delete(l)), read);
}

/** A screen that opens starts with nothing said. */
export function forgetSaved() {
  screen += 1;
  pending = 0;
  last = "";
  tell();
}
