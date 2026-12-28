import { useEffect, useRef, useState } from "react";
import type { Check, FigurePlace, NoteDifference, RunDetail, RunStatus, Statement, StatementCode } from "../../api";
import { hrefFor, AddressWritten } from "../../router";
import { checkStatement } from "./ChecksView";
import type { OpenOptions } from "./NeedsYouTab";
import type { noteGroups } from "./noteList";
import type { NoteSelection } from "./noteModel";
import type { NoteView } from "./NoteWork";
import { isReport } from "./reportModel";
import type { Section } from "./RunNav";
import { findCell, isBusy, selectionFor, type Selection } from "./runModel";
import { readView, viewOf } from "./runView";
import { hasSheets, sheetOf, sheetRows } from "./sheets";
import type { Tab } from "./SidePanel";
import type { Filter, Order } from "./StatementGrid";

/** Sections that are not a statement. */
export const OTHER_SECTIONS = new Set<Section>(["checks", "guidance", "compare", "notes", "placement"]);
export const isStatement = (s: Section | null): s is StatementCode => s !== null && !isReport(s) && !OTHER_SECTIONS.has(s);

/** What the opening functions read from the loaded run when they are used. */
interface Loaded {
  statements: StatementCode[];
  statement: Statement | null;
  busy: boolean;
  groups: ReturnType<typeof noteGroups>;
}

/** What is open on the run screen (section, statement order, figure, note, side panel tab) and the ways it
 * is opened: from the sidebar, a list, a check, the grid or the address. The page tells it what the run has
 * loaded through `loaded`, which the opening functions read when they are used. */
export function useRunScreen() {
  // Why the figure opened from Needs you or Checks waits for a person; shown in the Source tab.
  const [why, setWhy] = useState<string | null>(null);
  // The figure was opened from a list, not clicked: the grid marks it briefly so the eye finds it, and
  // gives it the keyboard once, unless the person is moving through Needs you. Each opening has its own id.
  const [arrival, setArrival] = useState<{ id: number; focus: boolean } | null>(null);
  // Counts every opening and is never reset, so no two openings share an id.
  const arrivals = useRef(0);
  const [section, setSection] = useState<Section | null>(null);
  const [order, setOrder] = useState<Order>("report");
  // The statement's sheet on screen, counted from the face sheet (0). A sub-sheet is shown in template
  // order; the person's order on the main sheet is kept for when they come back to it.
  const [sheet, setSheet] = useState(0);
  const shownOrder: Order = sheet > 0 ? "template" : order;
  const [filter, setFilter] = useState<Filter>("all");
  const [selection, setSelection] = useState<Selection>(null);
  const [tab, setTab] = useState<Tab | null>(null);
  const userPickedTab = useRef(false);
  const pickTab = (next: Tab) => {
    userPickedTab.current = true;
    setTab(next);
  };
  // The agent comment opened from For review, shown first on the Comments tab.
  const [firstComment, setFirstComment] = useState<number | null>(null);
  const [noteView, setNoteView] = useState<NoteView | null>(null);
  const [noteSel, setNoteSel] = useState<NoteSelection>(null);
  const [reportField, setReportField] = useState<string | null>(null);
  const [mapNote, setMapNote] = useState<number | null>(null);
  const [reportText, setReportText] = useState(false);
  const [compareNote, setCompareNote] = useState<NoteDifference | null>(null);
  const loaded = useRef<Loaded>({ statements: [], statement: null, busy: false, groups: [] });
  // The item last opened from a list, so the review queue knows which of two items on one note is meant.
  const [opened, setOpened] = useState<FigurePlace | null>(null);

  function openSection(next: Section, nextSheet = 0) {
    setSection(next);
    setSheet(nextSheet);
    setSelection(null);
    setWhy(null);
    setArrival(null);
    setReportField(null);
    setReportText(false);
    setCompareNote(null);
    if (!loaded.current.busy && next !== "guidance" && next !== "compare") setTab(next === "checks" ? "needs" : "source");
  }

  /** Another sheet of the open statement. `keep` carries the selected figure over (the same field shows on
   * both sheets) and brings it into view. */
  function openSheet(next: number, keep = false) {
    setSheet(next);
    setWhy(null);
    if (!keep) {
      setSelection(null);
      setArrival(null);
      return;
    }
    arrivals.current += 1;
    setArrival({ id: arrivals.current, focus: false });
    setTab("source");
  }

  /** The sheet a figure opened from a list is on, when the open sheet does not show it. The opening keeps
   * its own way of taking the keyboard, and the side panel stays where the opening put it (For review, while
   * the person steps through it). */
  function placeOnSheet(next: number, focus: boolean) {
    setSheet(next);
    arrivals.current += 1;
    setArrival({ id: arrivals.current, focus });
  }

  function showNote(view: NoteView) {
    setSection("notes");
    setNoteView(view);
    setNoteSel(null);
    if (!loaded.current.busy) setTab("source");
  }

  function openMap() {
    setSection("placement");
    if (!loaded.current.busy) setTab("source");
  }

  function pickOnMap(noteId: number) {
    setMapNote(noteId);
    setTab("source");
  }

  function selectNote(next: NoteSelection) {
    setNoteSel(next);
    setTab("source");
  }

  function select(next: Selection) {
    setWhy(null);
    setArrival(null);
    setSelection(next);
    // A figure picked shows its source, even while an agent works: the person asked to see it (owner,
    // 1 December 2026). Activity comes back on its own when a stage or round starts.
    setTab("source");
  }

  /** A note template's first entry, or its overview when it has none. */
  function openTemplate(g: Loaded["groups"][number]) {
    const first = g.items[0];
    showNote(first ? { kind: first.kind, id: first.id } : { kind: "template", templateId: g.templateId, name: g.name });
  }

  /** Opens a figure from a list. A failed check's line is a template total, which only the template order
   * shows, so it opens there with the check's explanation; everything else opens where the report prints it.
   * `stay` keeps the side panel on Needs you, for moving through that list with the keyboard. */
  function open(place: FigurePlace, { failure, stay = false, comment }: OpenOptions = {}) {
    setOpened(place);
    setWhy(failure ?? null);
    reach(place, failure, stay);
    setFirstComment(comment ?? null);
    if (stay) setTab("needs");
    else if (comment !== undefined) setTab("comments");
  }

  /** Escape in the grid: nothing selected, and the side panel back on what needs the person. */
  function clear() {
    setSelection(null);
    setWhy(null);
    setArrival(null);
    setTab("needs");
  }

  function reach(place: FigurePlace, failure?: string, stay = false) {
    const { statements, statement, groups } = loaded.current;
    if (place.note_id) return showNote({ kind: "note", id: place.note_id });
    if (place.report_id) return showNote({ kind: "missing", id: place.report_id });
    // An Unsure report field opens on its report, with the field picked.
    if (isReport(place.statement ?? null)) {
      setSection(place.statement as Section);
      setReportField(place.field_id ?? null);
      setReportText(false);
      setSelection(null);
      setTab("source");
      return;
    }
    // A comment on the notes as a whole opens the notes list at its first entry.
    if (place.statement === "NOTES") {
      if (groups[0]) openTemplate(groups[0]);
      return;
    }
    const fallback = statements[0] ?? "SOFP";
    const target = selectionFor(place, fallback);
    const where = (place.statement ?? fallback) as StatementCode;
    const into = statements.includes(where) ? where : fallback;
    // Moving through Needs you keeps the order on screen while the line is in it, so the grid does not
    // flip between orders and reload at every step.
    const shown = stay && statement?.statement === into && sheetRows(statement, sheet).some((r) => r.concept_uuid === place.concept_uuid);
    setSection(into);
    if (!shown) {
      setOrder(failure !== undefined ? "template" : "report");
      setSheet(0);
    }
    setFilter("all");
    setSelection(target);
    arrivals.current += 1;
    setArrival({ id: arrivals.current, focus: !stay });
    setTab("source");
  }

  function openCheck(check: Check) {
    const fallback = loaded.current.statements[0] ?? "SOFP";
    open({ statement: checkStatement(check, fallback), concept_uuid: check.target_concept_uuid, period: check.period, entity_scope: check.entity_scope }, { failure: check.message });
  }

  return {
    loaded,
    opened,
    why, arrival, section, setSection, order, setOrder, sheet, shownOrder, openSheet, filter, setFilter, selection, tab, setTab, pickTab, userPickedTab, firstComment,
    noteView, noteSel, reportField, setReportField, mapNote, reportText, setReportText, compareNote, setCompareNote,
    openSection, placeOnSheet, showNote, openMap, pickOnMap, selectNote, select, open, clear, openCheck, openTemplate,
  };
}

export type RunScreen = ReturnType<typeof useRunScreen>;

/** What follows the loaded run on its own: the first statement, the order a line opened from a list needs,
 * the side panel tab when a stage starts or ends, and the address and tab name, both ways. */
export function useRunScreenSync(screen: RunScreen, { runId, run, statements, statement, view }: { runId: number; run: RunDetail | null; statements: StatementCode[]; statement: Statement | null; view: string | null }) {
  const { arrival, selection, shownOrder: order, sheet, section, noteView, setOrder, setSection, setTab, userPickedTab, showNote, openSection, placeOnSheet } = screen;

  // A line opened from a list that the report does not print (a template total, a split line) is not among
  // the As printed rows: the template order shows it, so the person lands on it either way. A field kept on
  // the sub-sheet only opens there. A person's own switch back afterwards is left alone.
  const placed = useRef(0);
  useEffect(() => {
    if (!arrival || placed.current === arrival.id || selection?.kind !== "cell") return;
    if (!statement || statement.statement !== selection.statement || statement.order !== order) return;
    if (order === "report") {
      // Not printed: the template order shows it, and this runs again once it loads to find its sheet.
      if (findCell(statement, selection)) placed.current = arrival.id;
      else setOrder("template");
      return;
    }
    if (!hasSheets(statement) || findCell({ ...statement, rows: sheetRows(statement, sheet) }, selection)) {
      placed.current = arrival.id;
      return;
    }
    const where = sheetOf(statement, selection.concept_uuid);
    placed.current = arrival.id;
    if (where >= 0 && where !== sheet) placeOnSheet(where, arrival.focus);
  }, [arrival, selection, statement, order, sheet]);

  // Open the first statement, unless the address names what to open.
  useEffect(() => {
    if (section === null && statements.length && !view) setSection(statements[0]);
  }, [section, statements, view]);

  // The address names what is on screen, so Back, Forward and a reload come back to it. An address the run
  // cannot show opens the first statement.
  useEffect(() => {
    if (!view || !statements.length || view === viewOf(section, noteView, sheet)) return;
    const wanted = readView(view);
    if (wanted && "note" in wanted) return showNote(wanted.note);
    const known = wanted && (statements.includes(wanted.section as StatementCode) || OTHER_SECTIONS.has(wanted.section as Section) || isReport(wanted.section as Section));
    if (known) openSection(wanted.section as Section, "sheet" in wanted ? wanted.sheet : 0);
    else if (section === null) setSection(statements[0]);
    // Only a new address is followed; the screen's own changes write the address below.
  }, [view, statements.length]);
  useEffect(() => {
    const now = viewOf(section, noteView, sheet);
    if (!now || now === view) return;
    const href = hrefFor({ name: "run", runId, view: now });
    // The first view of a run replaces the plain run address; every later one is a step Back returns to.
    if (view) window.history.pushState(null, "", href);
    else window.history.replaceState(null, "", href);
    // pushState does not say the address changed: the router is told, so it keeps step.
    window.dispatchEvent(new AddressWritten());
  }, [section, noteView, sheet, runId]);


  // Initial default tab follows the run's state. Starting work always opens Activity (owner, 1 Dec 2026);
  // finishing work never hijacks a tab the person explicitly picked from the tab bar.
  const before = useRef<RunStatus | null>(null);
  useEffect(() => {
    if (!run) return;
    const was = before.current;
    before.current = run.status;
    if (was === null) setTab((t) => t ?? (isBusy(run) ? "activity" : "needs"));
    else if (was === run.status) return;
    else if (isBusy(run)) {
      userPickedTab.current = false;
      setTab("activity");
    } else if (userPickedTab.current) return;
    else if (was === "correcting") setTab("comments");
    else if (was === "ready" || was === "extracting") setTab("needs");
  }, [run]);
}
