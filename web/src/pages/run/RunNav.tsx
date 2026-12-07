import { useContext } from "react";
import { createPortal } from "react-dom";
import type { ReportCode, StatementCode } from "../../api";
import { NavSlot } from "../../components/AppShell";
import { Count } from "../../components/Count";
import { Spinner } from "../../components/Spinner";
import { statementName, type Layouts } from "../setup/setupModel";
import { NavButton } from "./NavButton";
import type { NoteGroup, NoteItem } from "./noteList";

export type Section = StatementCode | "checks" | "guidance" | "compare" | "notes" | "placement" | ReportCode;

export interface ReportLink {
  report: ReportCode;
  name: string;
}

export interface NotesNav {
  groups: NoteGroup[];
  /** The open template, and the note or missing field open in it. */
  template: string | null;
  open: { kind: NoteItem["kind"]; id: number } | null;
  /** The notes agent is placing notes: the Notes heading shows a spinner. */
  working: boolean;
  onTemplate: (group: NoteGroup) => void;
  onItem: (item: NoteItem) => void;
  /** The placement map: open, and how many notes need a look there. */
  map: { on: boolean; count: number; onOpen: () => void };
}

/** The open statement's sheets, when it has more than one: each one's name and count, and the one open. */
export interface SheetsNav {
  statement: StatementCode;
  sheets: { label: string; count: number }[];
  open: number;
  onSheet: (sheet: number) => void;
}

export interface RunNavProps {
  statements: StatementCode[];
  /** Each statement's layout, so a retained earnings statement is named as one. */
  layouts?: Layouts;
  section: Section | null;
  counts: Partial<Record<Section, number>>;
  /** The statements the figures agent is filling now: one agent fills them all at once, so each spins. */
  working: Section[];
  onSection: (section: Section) => void;
  notes?: NotesNav;
  /** The three reports, once the run has them; `reportsWorking` while the reports agent fills them. */
  reports?: ReportLink[];
  reportsWorking?: boolean;
  sheets?: SheetsNav | null;
}

/** Notes by template. An open template with more than one note lists its notes, split parts and missing fields under it. */
function NotesLinks({ notes }: { notes: NotesNav }) {
  return (
    <>
      <div className="nav-group">
        <span>Notes</span>
        {notes.working && <Spinner />}
      </div>
      <button type="button" className={notes.map.on ? "nav-link on" : "nav-link"} aria-current={notes.map.on ? "page" : undefined} onClick={notes.map.onOpen}>
        <span>Placement map</span>
        {!notes.working && <Count value={notes.map.count} attention />}
      </button>
      {notes.groups.map((g) => {
        const open = notes.template === g.templateId;
        const multi = g.items.length > 1;
        const on = open && !multi;
        return (
          <div key={g.templateId || "not-placed"} className="nav-tree">
            <NavButton className={on ? "nav-link on" : "nav-link"} name={g.name} aria-current={on ? "page" : undefined} aria-expanded={multi ? open : undefined} onClick={() => notes.onTemplate(g)}>
              <span>{g.name}</span>
              {notes.working || (open && multi) ? null : <Count value={g.count} attention />}
            </NavButton>
            {open &&
              multi &&
              g.items.map((item) => {
                const here = notes.open?.kind === item.kind && notes.open.id === item.id;
                return (
                  <NavButton key={`${item.kind}-${item.id}`} className={here ? "nav-link sub on" : "nav-link sub"} name={item.name} aria-current={here ? "page" : undefined} onClick={() => notes.onItem(item)}>
                    {item.kind === "note" && item.split ? (
                      <>
                        <span className="visually-hidden">{item.name}</span>
                        <span className="nav-split" aria-hidden="true">
                          <span>{item.split.title}</span>
                          <span>{`, part ${item.split.part}`}</span>
                        </span>
                      </>
                    ) : (
                      <span>{item.name}</span>
                    )}
                    {!notes.working && <Count value={item.count} attention />}
                  </NavButton>
                );
              })}
          </div>
        );
      })}
    </>
  );
}

/** An open statement with a sub-sheet: its name, with its sheets under it, as an open notes template lists
 * its notes. The sheet open is the one marked; one agent fills both, so each spins while it works. */
function StatementSheets({ label, sheets, spin, onSection }: { label: string; sheets: SheetsNav; spin: boolean; onSection: () => void }) {
  return (
    <div className="nav-tree">
      <NavButton className="nav-link" name={label} aria-expanded onClick={onSection}>
        <span>{label}</span>
      </NavButton>
      {sheets.sheets.map((s, i) => {
        const on = sheets.open === i;
        return (
          <NavButton key={s.label} className={on ? "nav-link sub on" : "nav-link sub"} name={s.label} aria-current={on ? "page" : undefined} onClick={() => sheets.onSheet(i)}>
            <span>{s.label}</span>
            {spin ? <Spinner /> : <Count value={s.count} />}
          </NavButton>
        );
      })}
    </div>
  );
}

/** The run's statements, Checks and Guidance, in the black sidebar under Runs and Settings. */
export function RunNav({ statements, layouts, section, counts, working, onSection, notes, reports = [], reportsWorking = false, sheets = null }: RunNavProps) {
  const slot = useContext(NavSlot);
  if (!slot) return null;
  const link = (key: Section, label: string, spin = working.includes(key)) => (
    <NavButton key={key} className={section === key ? "nav-link on" : "nav-link"} name={label} aria-current={section === key ? "page" : undefined} onClick={() => onSection(key)}>
      <span>{label}</span>
      {spin ? <Spinner /> : <Count value={counts[key] ?? 0} attention />}
    </NavButton>
  );
  return createPortal(
    <>
      <div className="nav-group">Statements</div>
      {statements.map((code) =>
        sheets?.statement === code && section === code ? (
          <StatementSheets key={code} label={statementName(code, layouts?.[code])} sheets={sheets} spin={working.includes(code)} onSection={() => onSection(code)} />
        ) : (
          link(code, statementName(code, layouts?.[code]))
        ),
      )}
      {link("checks", "Checks")}
      {link("guidance", "Guidance")}
      {link("compare", "Compare")}
      {reports.length > 0 && (
        <div className="nav-group">
          <span>Reports</span>
          {reportsWorking && <Spinner />}
        </div>
      )}
      {reports.map((r) => link(r.report, r.name, false))}
      {notes && notes.groups.length > 0 && <NotesLinks notes={notes} />}
    </>,
    slot,
  );
}
