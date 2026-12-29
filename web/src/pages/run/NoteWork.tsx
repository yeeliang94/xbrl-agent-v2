import { useEffect, useMemo, useRef, useState } from "react";
import { api, errorMessage, type Comment, type Note, type NoteFigures, type StatementRow } from "../../api";
import { Button } from "../../components/Button";
import { Icon } from "../../components/IconButton";
import { Segmented } from "../../components/Segmented";
import { Select } from "../../components/Select";
import { Status } from "../../components/Status";
import { FigureTable } from "./FigureTable";
import { fieldOptions, gapName, noteFlags, noteParts, NOT_PLACED } from "./noteList";
import { applyLook, lookNow, partCovers, toolsFor, type LookAction, type NoteSelection } from "./noteModel";
import { NotePaper, NoteSkeleton } from "./NotePaper";
import { NoteToolbar } from "./NoteToolbar";
import { hasValue, isLive, isUnsure } from "./runModel";
import type { NoteData } from "./useNoteData";
import "./NoteWork.css";

export type NoteView = { kind: "note"; id: number } | { kind: "missing"; id: number } | { kind: "template"; templateId: string; name: string };

export interface NoteWorkProps {
  runId: number;
  data: NoteData;
  view: NoteView;
  sel: NoteSelection;
  onSelect: (sel: NoteSelection) => void;
  /** An agent works on the run: nothing can change. */
  busy: boolean;
  /** The notes agent is placing notes: notes show as a skeleton. */
  working: boolean;
  comments: Comment[];
  onOpenNote: (id: number) => void;
}

const COPIED_MS = 2000;

/** A note split into more parts than this picks its part from a dropdown, so the header keeps its room. */
const MAX_PART_BUTTONS = 3;

const NOT_COPIED = "The browser did not allow copying, so nothing was copied. Try again.";

/** The older way to copy: a copy event that carries both forms of the text. */
function copyByEvent(html: string, plain: string): boolean {
  const fill = (e: ClipboardEvent) => {
    e.clipboardData?.setData("text/html", html);
    e.clipboardData?.setData("text/plain", plain);
    e.preventDefault();
  };
  document.addEventListener("copy", fill);
  try {
    return document.execCommand("copy");
  } finally {
    document.removeEventListener("copy", fill);
  }
}

const STALE = "The field changed since it was drawn. It is drawn again now: check it, then copy.";

/**
 * Copies the field's prepared text as mTool gets it: HTML for the note editor, and plain text.
 * Only the revision on screen is copied; a newer one is drawn first, so nothing unseen is copied.
 */
async function copyPrepared(runId: number, noteId: number, shown: string | null, onStale: () => Promise<void>) {
  const prepared = await api.preparedNote(runId, noteId);
  if (prepared.revision !== shown) {
    await onStale();
    throw new Error(STALE);
  }
  const plain = new DOMParser().parseFromString(prepared.html, "text/html").body.textContent ?? "";
  try {
    if (typeof ClipboardItem === "undefined" || !navigator.clipboard?.write) throw new Error("No clipboard");
    await navigator.clipboard.write([new ClipboardItem({ "text/html": new Blob([prepared.html], { type: "text/html" }), "text/plain": new Blob([plain], { type: "text/plain" }) })]);
  } catch {
    if (!copyByEvent(prepared.html, plain)) throw new Error(NOT_COPIED);
  }
}

/** A note figure's name: its printed words, unless another row prints the same words (a share count and
 * its amount from one line), when the field's own name tells them apart (live run, 1 December 2026). */
export function noteFigureLabel(rows: StatementRow[], row: StatementRow): string {
  const printed = row.printed_label;
  if (!printed) return row.label;
  return rows.some((r) => r !== row && r.printed_label === printed) ? row.label : printed;
}

const figureUnsure = (row: StatementRow) => row.certainty === "unsure" || Object.values(row.cells).some((c) => c.certainty === "unsure");

function NoteFiguresTable({ figures, sel, comments, onSelect }: { figures: NoteFigures; sel: NoteSelection; comments: Comment[]; onSelect: NoteWorkProps["onSelect"] }) {
  const marked = new Set(comments.filter((c) => isLive(c) && c.target.kind === "figure").map((c) => c.target.figure_id));
  return (
    <div className="figs">
      <h3>Figures</h3>
      <FigureTable
        columns={figures.columns}
        rows={figures.rows}
        first="Line in note"
        labels={(row) => noteFigureLabel(figures.rows, row)}
        isOn={(row, column) => sel?.kind === "figure" && sel.row === figures.rows.indexOf(row) && sel.column === column.key}
        cellMarked={(row, column) => marked.has(row.cells[column.key]?.figure_id ?? -1)}
        cellUnsure={(row, column) => isUnsure(row, column.key)}
        // An unsure figure carries the orange corner mark; a line with no figure to mark carries it on its name.
        status={(row) => (figureUnsure(row) && !hasValue(row) ? { kind: "attention", word: "Unsure" } : null)}
        onCell={(row, column) => onSelect({ kind: "figure", row: figures.rows.indexOf(row), column: column.key })}
      />
    </div>
  );
}

function CopyButton({ runId, note, shown, onStale, disabled, why }: { runId: number; note: Note; shown: string | null; onStale: () => Promise<void>; disabled: boolean; why: string }) {
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout>>();
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => setCopied(false), [note.id]);
  async function copy() {
    setError("");
    try {
      await copyPrepared(runId, note.id, shown, onStale);
      setCopied(true);
      document.ariaNotify?.("Copied for mTool");
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), COPIED_MS);
    } catch (failure) {
      setError(failure instanceof Error && [NOT_COPIED, STALE].includes(failure.message) ? failure.message : errorMessage(failure));
    }
  }
  return (
    <>
      {error && (
        <span className="error" role="alert">
          {error}
        </span>
      )}
      <Button icon={<Icon name={copied ? "done" : "copy"} />} disabled={disabled} why={why} onClick={copy}>
        <span className="btn-steady-wrap">
          <span className="btn-steady-size" aria-hidden="true">Copy for mTool</span>
          <span>{copied ? "Copied" : "Copy for mTool"}</span>
        </span>
      </Button>
    </>
  );
}

/** The open note: its labels, field and Copy; the format toolbar; the note on the A4 page; figures for a numeric note. */
export function NoteWork({ runId, data, view, sel, onSelect, busy, working, comments, onOpenNote }: NoteWorkProps) {
  const { note } = data;
  const shown = view.kind === "note" && note?.id === view.id ? note : null;

  // Where the person's own comments sit on the note, worked out once per note and set of comments, so the
  // page re-reads its cells only when the note, the selection or the comments change, not on every poll.
  const shownId = shown?.id ?? null;
  const shownBlocks = shown?.blocks;
  const commentsKey = comments.map((c) => `${c.id}:${c.status}`).join(",");
  const marked = useMemo(() => {
    const marks = comments.filter((c) => isLive(c) && c.author_kind === "person" && c.target.kind === "note" && c.target.note_id === shownId && c.target.note_part);
    return (block: number, row?: number, column?: number) => !!shownBlocks && marks.some((c) => partCovers(c.target.note_part!, shownBlocks, block, row, column));
    // `comments` is read through its key: a poll that brings the same comments keeps the same function.
  }, [commentsKey, shownId, shownBlocks]);

  // Cmd or Ctrl+Z takes back the person's own last look change, outside a text field. Cmd or Ctrl+B, I and U
  // set bold, italic and underline on what is selected, while the note or its toolbar has the keyboard.
  const undoRef = useRef(() => {});
  const styleRef = useRef<(k: "bold" | "italic" | "underline") => void>(() => {});
  undoRef.current = () => {
    if (!busy && data.canUndo) void data.undo();
  };
  useEffect(() => {
    if (view.kind !== "note") return;
    function onKey(e: KeyboardEvent) {
      const field = /^(TEXTAREA|INPUT|SELECT)$/.test((e.target as HTMLElement | null)?.tagName ?? "");
      if (!(e.metaKey || e.ctrlKey) || e.shiftKey || e.altKey || field) return;
      const key = e.key.toLowerCase();
      if (key === "z") {
        e.preventDefault();
        undoRef.current();
        return;
      }
      const style = ({ b: "bold", i: "italic", u: "underline" } as const)[key as "b" | "i" | "u"];
      if (style && (e.target as Element | null)?.closest?.(".work")) {
        e.preventDefault();
        styleRef.current(style);
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [view.kind]);

  if (view.kind === "missing") {
    const report = data.reports.find((r) => r.id === view.id);
    const gap = report?.kind === "source_gap";
    const settled = gap ? "Confirmed" : "Left empty";
    return (
      <>
        <div className="wh">
          <h2>{gap ? gapName(report) : report?.field_label ?? "Missing field"}</h2>
          {!working && report && (report.status === "settled" ? <Status kind="neutral">{settled}</Status> : <Status kind="neutral">{gap ? "Not placed" : "Missing"}</Status>)}
        </div>
        {/* Nothing to draw: one sentence in the panel, not an empty page. */}
        {working ? (
          <div className="stage">
            <div className="a4 short">
              <NoteSkeleton lines={[60]} />
            </div>
          </div>
        ) : (
          <div className="wb">
            <div className="empty">{gap ? "No field holds this text." : "No note in the report fills this field."}</div>
          </div>
        )}
      </>
    );
  }

  if (view.kind === "template" || !shown) {
    const title = view.kind === "template" ? view.name : data.notes.find((n) => n.id === view.id)?.title ?? "";
    return (
      <>
        <div className="wh">
          <h2>{title}</h2>
        </div>
        {working || view.kind === "note" ? (
          <div className="stage">
            <div className="a4">{working ? <NoteSkeleton /> : <NoteSkeleton label="Loading the note" />}</div>
          </div>
        ) : (
          <div className="wb">
            <div className="empty">The agents found no notes for this sheet.</div>
          </div>
        )}
      </>
    );
  }

  const flags = noteFlags(shown, data.reports);
  const parts = noteParts(data.notes, shown);
  const table = sel?.kind === "table" ? sel : null;
  const look = (action: LookAction) => {
    void data.changeLook((blocks) => applyLook(blocks, sel, action));
  };
  styleRef.current = (k) => {
    const tools = toolsFor(shown.blocks, sel);
    if (!busy && !working && (k === "bold" ? tools.bold : tools.text)) look({ k });
  };
  const choose = (value: string) => {
    if (value.includes(":") || value === (shown.field?.node_uuid ?? NOT_PLACED)) return;
    void data.moveTo(shown.id, value || null);
  };

  return (
    <>
      <div className="wh note-head">
        <h2 title={shown.title}>{shown.title}</h2>
        {!working && (
          <>
            {flags.tooLong && <Status kind="failure">Too long for mTool</Status>}
            {flags.check && <Status kind="neutral">Check formatting</Status>}
            {flags.placement && <Status kind="neutral">Check note</Status>}
            {flags.gaps.length > 0 && <Status kind="neutral">Gap in source</Status>}
            {flags.notPlaced && <Status kind="neutral">Not placed</Status>}
            {!flags.tooLong && flags.tier && <Status kind="neutral">{flags.tier}</Status>}
          </>
        )}
        <div className="wh-tools">
          {parts.length > 1 && parts.length <= MAX_PART_BUTTONS && (
            <Segmented
              label="Part"
              options={parts.map((p) => ({ value: String(p.id), label: `Part ${p.part}` }))}
              value={String(shown.id)}
              onChange={(id) => onOpenNote(Number(id))}
            />
          )}
          {parts.length > MAX_PART_BUTTONS && (
            <Select
              className="part-select"
              aria-label="Part"
              options={parts.map((p) => ({ value: String(p.id), label: `Part ${p.part} of ${parts.length}` }))}
              value={String(shown.id)}
              onChange={(id) => onOpenNote(Number(id))}
            />
          )}
          <Select className="field-select" aria-label="Field" disabled={busy || working} options={fieldOptions(data.fields, shown.field)} value={shown.field?.node_uuid ?? NOT_PLACED} onChange={choose} />
          {(flags.check || flags.placement || flags.gaps.length > 0) && !busy && !working && <Button onClick={() => void data.confirm()}>Confirm</Button>}
          <CopyButton runId={runId} note={shown} shown={data.review?.note_id === shown.id ? data.review.revision : null} onStale={data.refreshReview} disabled={working || flags.tooLong || flags.notPlaced} why={working ? "Wait until the agents finish." : flags.notPlaced ? "Place the note in a field first." : "This note is too long for one mTool field."} />
        </div>
      </div>
      <NoteToolbar
        now={lookNow(shown.blocks, sel)}
        tools={toolsFor(shown.blocks, sel)}
        scope={table?.scope ?? null}
        canUndo={data.canUndo}
        // A change shows at once and saves behind it: the buttons are not switched off while it saves, so the
        // keyboard stays where it was (Modern Web Guidance, toolbar).
        disabled={busy || working}
        onScope={(scope) => table && onSelect({ ...table, scope })}
        onLook={look}
        onUndo={() => void data.undo()}
      />
      {data.error && (
        <p className="work-note-error error" role="alert">
          {data.error}
        </p>
      )}
      <div className="stage">
        <div className={shown.figures && !working ? "a4 short" : "a4"}>
          {working ? <NoteSkeleton /> : <NotePaper note={shown} review={data.review?.note_id === shown.id ? data.review : null} sel={sel} gaps={flags.gaps} marked={marked} onSelect={onSelect} />}
        </div>
        {shown.figures && !working && <NoteFiguresTable figures={shown.figures} sel={sel} comments={comments} onSelect={onSelect} />}
      </div>
    </>
  );
}
