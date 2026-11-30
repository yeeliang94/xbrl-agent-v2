import type { ReactNode } from "react";
import { Tabs } from "../../components/Tabs";

export type Tab = "needs" | "source" | "comments" | "activity";

const TABS: { tab: Tab; label: string }[] = [
  { tab: "needs", label: "For review" },
  { tab: "source", label: "Source" },
  { tab: "comments", label: "Comments" },
  { tab: "activity", label: "Activity" },
];

/** The side panel: four tabs and the open one's body. */
export function SidePanel({ tab, counts, onTab, children }: { tab: Tab; counts: Partial<Record<Tab, number>>; onTab: (tab: Tab) => void; children: ReactNode }) {
  return (
    <aside className="panel side">
      <Tabs
        className="side-tabs"
        label="Side panel"
        panelId="side-body"
        options={TABS.map((t) => ({ value: t.tab, label: t.label, count: counts[t.tab] ?? 0 }))}
        value={tab}
        onChange={onTab}
      />
      <div className="sb" id="side-body" role="tabpanel" aria-labelledby={`tab-${tab}`}>
        {children}
      </div>
    </aside>
  );
}
