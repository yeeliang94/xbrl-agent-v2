import { flushSync } from "react-dom";

/** A short cross-fade for a change the person makes (a tab, a page, a row that leaves), none for people who
 * ask for less motion. What stays the same on screen does not move (docs/design.md, What moves). */
export function swap(update: () => void) {
  const start = (document as Document & { startViewTransition?: (cb: () => void) => ViewTransition }).startViewTransition;
  if (!start || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return update();
  const fade = start.call(document, () => flushSync(update));
  // A second change that arrives mid-fade skips the first fade; the change itself still happens.
  fade.ready.catch(() => {});
  fade.finished.catch(() => {});
}

/** A row that is added or removed opens or closes its space, and its neighbours slide to their new places
 * (docs/design.md, What moves). The move belongs to the list alone (an element-scoped view transition,
 * Modern Web Guidance, scoped component transitions): the rest of the page keeps drawing and stays usable,
 * the list's own edges clip the rows, and a dialog above it stays above. `update` only sets state; anything
 * read from the server is read before this is called. */
export function slideRows(list: Element | null, update: () => void) {
  const start = (list as (Element & { startViewTransition?: (cb: () => void) => ViewTransition }) | null)?.startViewTransition;
  if (!list || !start || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return update();
  const move = start.call(list, () => flushSync(update));
  // A second change that arrives mid-slide skips the first slide; the change itself still happens.
  move.ready.catch(() => {});
  move.finished.catch(() => {});
}
