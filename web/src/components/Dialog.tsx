import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import "./Dialog.css";

export interface DialogProps {
  open: boolean;
  title: string;
  onClose: () => void;
  children?: ReactNode;
  /** Buttons, right-aligned at the bottom. */
  actions?: ReactNode;
  /** Wider, for a page picture. */
  wide?: boolean;
  /** Shown at the right of the title, e.g. a status. */
  titleAside?: ReactNode;
  /** False keeps a stray click outside from discarding unsaved text or a once-only secret. */
  dismissOnOutsideClick?: boolean;
}

/** How long the closing fade takes (--exit in tokens.css): the dialog leaves the page after it. */
const EXIT_MS = 100;

/** One dialog for the whole app: the browser's own, opened with showModal() (Modern Web Guidance, dialog).
 * The browser closes off the page behind it (no scrolling, clicking or reading it), keeps focus inside,
 * starts on the first button or field, gives focus back to what opened it, and closes it on Escape or a
 * click outside. It sits in the top layer, so nothing covers it and a dropdown inside it opens above it. */
export function Dialog({ open, title, onClose, children, actions, wide = false, titleAside, dismissOnOutsideClick = true }: DialogProps) {
  const box = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  // Stays drawn for the closing fade after `open` turns false.
  const [shown, setShown] = useState(open);
  if (open && !shown) setShown(true);
  const isOpen = useRef(open);
  isOpen.current = open;
  const close = useRef(onClose);
  close.current = onClose;

  useLayoutEffect(() => {
    const dialog = box.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    else if (!open && dialog.open) dialog.close();
  }, [open, shown]);

  useEffect(() => {
    if (open || !shown) return;
    const timer = window.setTimeout(() => setShown(false), EXIT_MS);
    return () => window.clearTimeout(timer);
  }, [open, shown]);

  // Escape or a click outside closes it in the browser: the owner is told, once.
  useEffect(() => {
    const dialog = box.current;
    if (!dialog) return;
    const closed = () => isOpen.current && close.current();
    dialog.addEventListener("close", closed);
    return () => dialog.removeEventListener("close", closed);
  }, [shown]);

  if (!shown) return null;
  return (
    <dialog ref={box} className={wide ? "dlg wide" : "dlg"} aria-labelledby={titleId} {...{ closedby: dismissOnOutsideClick ? "any" : "closerequest" }}>
      {titleAside ? (
        <div className="line dlg-title">
          <h2 id={titleId}>{title}</h2>
          {titleAside}
        </div>
      ) : (
        <h2 id={titleId}>{title}</h2>
      )}
      {children}
      {actions && <div className="dlg-actions">{actions}</div>}
    </dialog>
  );
}
