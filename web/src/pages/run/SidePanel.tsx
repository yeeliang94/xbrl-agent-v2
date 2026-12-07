import { useLayoutEffect, useRef, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { Tabs, tabId } from "../../components/Tabs";

export type Tab = "needs" | "source" | "comments" | "activity";

const TABS: { tab: Tab; label: string }[] = [
  { tab: "needs", label: "For review" },
  { tab: "source", label: "Source" },
  { tab: "comments", label: "Comments" },
  { tab: "activity", label: "Activity" },
];

/** A short cross-fade for a change the person makes, none for people who ask for less motion. */
export function swap(update: () => void) {
  const start = (document as Document & { startViewTransition?: (cb: () => void) => unknown }).startViewTransition;
  if (!start || window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return update();
  start.call(document, () => flushSync(update));
}

/** The side panel: four tabs and the open one's body. Each tab keeps its own scroll position, so going
 * back to For review finds the list where it was, and Source never opens scrolled down to Activity's place. */
export function SidePanel({ tab, counts, onTab, children }: { tab: Tab; counts: Partial<Record<Tab, number>>; onTab: (tab: Tab) => void; children: ReactNode }) {
  const body = useRef<HTMLDivElement>(null);
  const scrolls = useRef(new Map<Tab, number>());
  const shown = useRef(tab);
  useLayoutEffect(() => {
    if (shown.current === tab || !body.current) return;
    scrolls.current.set(shown.current, body.current.scrollTop);
    shown.current = tab;
    body.current.scrollTop = scrolls.current.get(tab) ?? 0;
  }, [tab]);
  return (
    <aside className="panel side">
      <Tabs
        className="side-tabs"
        label="Side panel"
        panelId="side-body"
        options={TABS.map((t) => ({ value: t.tab, label: t.label, count: counts[t.tab] ?? 0, attention: t.tab === "needs" }))}
        value={tab}
        onChange={(next) => swap(() => onTab(next))}
      />
      <div className="sb" id="side-body" role="tabpanel" aria-labelledby={tabId("side-body", tab)} ref={body}>
        {children}
      </div>
    </aside>
  );
}
