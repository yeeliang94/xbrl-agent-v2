// A very small hash router. Hash addresses work however the server serves
// web/dist, so the server needs no fallback route.
import { useEffect, useState } from "react";
import { swap } from "./swap";

export type Route =
  | { name: "runs" }
  | { name: "new-run" }
  | { name: "setup"; runId: number }
  /** `view` is what the run screen shows: a statement, a note ("notes/12"), a report or a page such as "checks". */
  | { name: "run"; runId: number; view?: string }
  /** `tab` is the Settings section on screen, such as "users". */
  | { name: "settings"; tab?: string };

export function routeFromHash(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/");
  if (parts[0] === "settings") return parts[1] ? { name: "settings", tab: parts[1] } : { name: "settings" };
  if (parts[0] === "runs" && parts[1] === "new") return { name: "new-run" };
  if (parts[0] === "runs" && /^\d+$/.test(parts[1] ?? "") && parts[2] === "setup") {
    return { name: "setup", runId: Number(parts[1]) };
  }
  if (parts[0] === "runs" && /^\d+$/.test(parts[1] ?? "")) {
    const view = parts.slice(2).join("/");
    return view ? { name: "run", runId: Number(parts[1]), view } : { name: "run", runId: Number(parts[1]) };
  }
  return { name: "runs" };
}

export function hrefFor(route: Route): string {
  switch (route.name) {
    case "new-run":
      return "#/runs/new";
    case "setup":
      return `#/runs/${route.runId}/setup`;
    case "run":
      return route.view ? `#/runs/${route.runId}/${route.view}` : `#/runs/${route.runId}`;
    case "settings":
      return route.tab ? `#/settings/${route.tab}` : "#/settings";
    default:
      return `#/${route.name}`;
  }
}

export function navigate(route: Route): void {
  window.location.hash = hrefFor(route);
}

/** Sent by a screen that changed what it shows and then wrote the address to match. */
export class AddressWritten extends HashChangeEvent {
  constructor() {
    super("hashchange");
  }
}

export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(() => routeFromHash(window.location.hash));
  useEffect(() => {
    // A page change cross-fades; the sidebar and header, being the same before and after, do not move.
    const read = () => setRoute(routeFromHash(window.location.hash));
    // A screen that already changed and only writes its address is not faded a second time.
    const update = (event: Event) => (event instanceof AddressWritten ? read() : swap(read));
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return route;
}

/** Names the browser tab after the screen, most specific first, then the app: "Users - Settings - XBRL Agent".
 * Back, a bookmark and a row of tabs then say what each one shows (docs/design.md, Behaviour). */
export function usePageTitle(...parts: (string | null | undefined)[]): void {
  const title = [...parts, "XBRL Agent"].filter(Boolean).join(" - ");
  useEffect(() => {
    document.title = title;
  }, [title]);
  useEffect(() => () => void (document.title = "XBRL Agent"), []);
}
