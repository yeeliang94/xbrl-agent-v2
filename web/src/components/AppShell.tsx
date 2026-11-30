import { createContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { User } from "../api";
import { Splitter, tokenPx, usePanelWidth } from "./Splitter";
import { ReportIssueDialog } from "./ReportIssueDialog";
import "./AppShell.css";

export interface NavItem {
  href: string;
  label: string;
  active: boolean;
}

export interface AppShellProps {
  user: User;
  nav: NavItem[];
  onLogout: () => void;
  /** The run on screen, which a reported issue carries. */
  runId?: number | null;
  /** The app's version, shown under the person once known. */
  version?: string | null;
  children: ReactNode;
}

function initials(user: User): string {
  const source = user.name.trim() || user.email;
  const parts = source.split(/\s+/).filter(Boolean);
  const letters = parts.length > 1 ? parts[0][0] + parts[parts.length - 1][0] : source.slice(0, 2);
  return letters.toUpperCase();
}

/** A place in the sidebar under the main links, where a screen may add its own
 * links (the run screen lists its statements there). Null outside the shell. */
export const NavSlot = createContext<HTMLElement | null>(null);

/** Marks the screen's links with `scrolls` when they do not all fit, for a scroll bar that stays drawn, and
 * with `more` while some sit below the fold, for a line under them. */
function useMoreBelow(slot: HTMLElement | null) {
  useEffect(() => {
    if (!slot) return;
    const update = () => {
      slot.classList.toggle("scrolls", slot.scrollHeight > slot.clientHeight + 1);
      slot.classList.toggle("more", slot.scrollTop + slot.clientHeight < slot.scrollHeight - 1);
    };
    update();
    slot.addEventListener("scroll", update, { passive: true });
    window.addEventListener("resize", update);
    const changed = new MutationObserver(update);
    changed.observe(slot, { childList: true, subtree: true });
    return () => {
      slot.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
      changed.disconnect();
    };
  }, [slot]);
}

/** The white sidebar and the main column. */
export function AppShell({ user, nav, onLogout, runId = null, version = null, children }: AppShellProps) {
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const app = useRef<HTMLDivElement>(null);
  const [sizes] = useState(() => ({ min: tokenPx("--sidebar-min-w", 184), max: tokenPx("--sidebar-max-w", 360), initial: tokenPx("--sidebar-w", 232) }));
  const [width, setWidth] = usePanelWidth("sidebar", sizes.initial, sizes.min);
  const [reporting, setReporting] = useState(false);
  useMoreBelow(slot);
  return (
    <div className="app" ref={app} style={{ ["--sidebar-w" as string]: `${width}px` }}>
      <nav className="nav" aria-label="Main">
        <div className="brand">XBRL Agent</div>
        {nav.map((item) => (
          <a key={item.href} href={item.href} className={item.active ? "on" : undefined} aria-current={item.active ? "page" : undefined}>
            <span>{item.label}</span>
          </a>
        ))}
        <div className="nav-slot" ref={setSlot} />
        <span className="nav-spacer" />
        <button type="button" className="nav-link" onClick={() => setReporting(true)}>
          <span>Report an issue</span>
        </button>
        <div className="who">
          <span className="avatar" aria-hidden="true">
            {initials(user)}
          </span>
          <span className="who-name">{user.name || user.email}</span>
          <button type="button" className="who-out" onClick={onLogout}>
            Log out
          </button>
        </div>
        {version && <div className="version">Version {version}</div>}
      </nav>
      <Splitter
        label="Sidebar width"
        width={width}
        min={sizes.min}
        max={() => sizes.max}
        panel="start"
        onChange={setWidth}
        onPreview={(w) => app.current?.style.setProperty("--sidebar-w", `${w}px`)}
        at="var(--sidebar-w)"
      />
      <main className="main">
        <NavSlot.Provider value={slot}>{children}</NavSlot.Provider>
      </main>
      {reporting && <ReportIssueDialog runId={runId} onClose={() => setReporting(false)} />}
    </div>
  );
}
