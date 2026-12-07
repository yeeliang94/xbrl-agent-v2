import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import "./Toast.css";

type Popover = HTMLDivElement & { showPopover?: () => void; hidePopover?: () => void };

/** What a toast says, and how to take the action back when it can be (docs/design.md, "Feedback after an
 * action"). */
export interface ToastMessage {
  text: string;
  undo?: () => Promise<unknown> | unknown;
}

/** The toast's time on screen, in milliseconds (docs/design.md: six seconds). */
export const TOAST_TIME = 6000;

/** A quiet confirmation, e.g. "Figure updated." with Undo, in the top layer so nothing covers it (Modern Web
 * Guidance, toast notifications). It waits until an open dialog has closed, stays while the pointer or the
 * keyboard is on it, and is said once to screen readers. No message shows nothing. */
export function Toast({ message, onDone, after = TOAST_TIME }: { message: ToastMessage | null; onDone: (message: ToastMessage) => void; after?: number }) {
  const box = useRef<Popover>(null);
  const [shown, setShown] = useState<ToastMessage | null>(null);
  const [undoing, setUndoing] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const done = useRef(onDone);
  done.current = onDone;
  const showing = useRef(shown);
  showing.current = shown;

  // A message that comes while a dialog is open waits for it to close.
  useEffect(() => {
    setUndoing(false);
    if (!message) {
      setShown(null);
      return;
    }
    const modal = () => document.querySelector("dialog:modal, dialog[open]") !== null;
    if (!modal()) {
      setShown(message);
      return;
    }
    const closed = () => !modal() && setShown(message);
    document.addEventListener("close", closed, true);
    return () => document.removeEventListener("close", closed, true);
  }, [message]);

  const start = () => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => showing.current && done.current(showing.current), after);
  };
  const hold = () => window.clearTimeout(timer.current);
  useEffect(() => {
    const el = box.current;
    if (!shown || !el) return;
    el.showPopover?.();
    document.ariaNotify?.(shown.text);
    start();
    return () => {
      window.clearTimeout(timer.current);
      if (el.matches?.(":popover-open")) el.hidePopover?.();
    };
    // `start` reads only refs and `after`.
  }, [shown, after]);

  async function undo() {
    if (!shown?.undo || undoing) return;
    const undone = shown;
    setUndoing(true);
    hold();
    try {
      await undone.undo!();
    } finally {
      // This toast goes. Undo may have said what happened in a toast of its own, which stays: only the
      // message that is still this one is cleared.
      done.current(undone);
    }
  }

  return (
    <div
      ref={box}
      className="toast"
      data-open={shown ? "" : undefined}
      onPointerEnter={hold}
      onPointerLeave={() => shown && !box.current?.contains(document.activeElement) && start()}
      onFocus={hold}
      onBlur={(event) => shown && !box.current?.contains(event.relatedTarget as Node | null) && start()}
      {...{ popover: "manual" }}
    >
      {shown?.text}
      {shown?.undo && (
        <button type="button" className="toast-undo" aria-disabled={undoing || undefined} onClick={() => void undo()}>
          Undo
        </button>
      )}
    </div>
  );
}

type Show = (message: ToastMessage) => void;
const ToastContext = createContext<Show>(() => {});

/** One toast for the whole app: a new message replaces the one on screen. */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [message, setMessage] = useState<ToastMessage | null>(null);
  // Clears a message only while it is still the one on screen, so a newer one is never wiped.
  const clear = useCallback((done: ToastMessage) => setMessage((now) => (now === done ? null : now)), []);
  return (
    <ToastContext.Provider value={setMessage}>
      {children}
      <Toast message={message} onDone={clear} />
    </ToastContext.Provider>
  );
}

/** Shows a toast: `show({ text: "Figure updated.", undo })`. */
export function useToast(): Show {
  return useContext(ToastContext);
}
