import { useEffect, useRef, useState } from "react";
import "./Toast.css";

type Popover = HTMLDivElement & { showPopover?: () => void; hidePopover?: () => void };

/** A short confirmation, e.g. "Run deleted", in the top layer so nothing covers it (Modern Web Guidance,
 * toast notifications). It waits until an open dialog has closed, stays while the pointer rests on it,
 * and is said once to screen readers. Empty text shows nothing. */
export function Toast({ text, onDone, after = 4000 }: { text: string; onDone: () => void; after?: number }) {
  const box = useRef<Popover>(null);
  const [shown, setShown] = useState("");
  const timer = useRef<number | undefined>(undefined);
  const done = useRef(onDone);
  done.current = onDone;

  // A message that comes while a dialog is open waits for it to close.
  useEffect(() => {
    if (!text) {
      setShown("");
      return;
    }
    const modal = () => document.querySelector("dialog:modal, dialog[open]") !== null;
    if (!modal()) {
      setShown(text);
      return;
    }
    const closed = () => !modal() && setShown(text);
    document.addEventListener("close", closed, true);
    return () => document.removeEventListener("close", closed, true);
  }, [text]);

  const start = () => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => done.current(), after);
  };
  useEffect(() => {
    const el = box.current;
    if (!shown || !el) return;
    el.showPopover?.();
    document.ariaNotify?.(shown);
    start();
    return () => {
      window.clearTimeout(timer.current);
      if (el.matches?.(":popover-open")) el.hidePopover?.();
    };
    // `start` reads only refs and `after`.
  }, [shown, after]);

  return (
    <div
      ref={box}
      className="toast"
      data-open={shown ? "" : undefined}
      onPointerEnter={() => window.clearTimeout(timer.current)}
      onPointerLeave={() => shown && start()}
      {...{ popover: "manual" }}
    >
      {shown}
    </div>
  );
}
