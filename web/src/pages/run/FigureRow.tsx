import { memo, useEffect, useId, useRef, useState, type MutableRefObject } from "react";
import type { StatementRow } from "../../api";
import { Hint, hintFor } from "../../components/Hint";
import { Status, type StatusKind } from "../../components/Status";
import { parseAmount } from "./runModel";

export const WRITE_AS = "Write the amount as a number, such as 1,234 or (1,234).";

/** Typing over a figure where it stands, as in a spreadsheet: Enter saves and moves down, Tab saves,
 * Escape puts the figure back. A refusal stays on the field in one sentence. */
function CellEditor({ start, typed, label, onSave, onCancel }: { start: string; typed: boolean; label: string; onSave: (text: string, then: "down" | "stay") => Promise<string | null>; onCancel: () => void }) {
  const [text, setText] = useState(start);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const note = useRef<HTMLDivElement>(null);
  const done = useRef(false);
  const errorId = useId();
  useEffect(() => {
    input.current?.focus();
    // Enter or F2 keeps the figure to change; a typed first key replaces it.
    if (!typed) input.current?.select();
  }, [start, typed]);
  useEffect(() => {
    const el = note.current as (HTMLDivElement & { showPopover?: (o?: { source?: HTMLElement }) => void; hidePopover?: () => void }) | null;
    if (!el?.showPopover) return;
    if (error) el.showPopover({ source: input.current ?? undefined });
    else if (el.matches?.(":popover-open")) el.hidePopover?.();
  }, [error]);
  async function save(then: "down" | "stay") {
    if (done.current || saving) return;
    setSaving(true);
    const refused = await onSave(text, then);
    setSaving(false);
    if (refused) setError(refused);
    else done.current = true;
  }
  return (
    <>
      <input
        ref={input}
        className="cell-in"
        aria-label={label}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
        inputMode="decimal"
        value={text}
        readOnly={saving}
        onChange={(e) => {
          setText(e.target.value);
          setError("");
        }}
        onKeyDown={(e) => {
          e.stopPropagation(); // the arrow keys move the caret, not the selection
          if (e.key === "Enter") {
            e.preventDefault();
            void save("down");
          } else if (e.key === "Escape") {
            e.preventDefault();
            done.current = true;
            onCancel();
          } else if (e.key === "Tab") void save("stay");
        }}
        // Leaving the field saves it; an unreadable amount stays visible beside its error (Escape cancels).
        onBlur={() => {
          if (done.current) return;
          if (parseAmount(text) === undefined) {
            setError(WRITE_AS);
          } else void save("stay");
        }}
      />
      <div ref={note} id={errorId} className="hint-card cell-error" role="alert" {...{ popover: "manual" }}>
        {error}
      </div>
    </>
  );
}


/** One figure cell as the table works it out: plain values, so a row can tell when it must redraw. */
export interface CellView {
  key: string;
  /** The column's name, for the figure's spoken name. */
  label: string;
  className: string;
  on: boolean;
  text: string;
  hint: { title: string; text: string } | null;
}

/** What a row does when used. Held in one ref the table keeps current, so a row never redraws for it. */
export interface RowActions {
  onLine?: (row: StatementRow) => void;
  onCell: (row: StatementRow, key: string) => void;
  /** Saves the edit with this number: its own line, whatever the list shows by the time it saves. */
  save: (edit: number, key: string, text: string, then: "down" | "stay") => Promise<string | null>;
  cancel: (index: number, key: string) => void;
}

export interface FigureRowProps {
  row: StatementRow;
  index: number;
  label: string;
  status: { kind: StatusKind; word: string } | null;
  rowClass: string;
  labClass: string;
  cells: CellView[];
  editing: { id: number; key: string; start: string; typed: boolean } | null;
  hintPrefix: string;
  hasLine: boolean;
  actions: MutableRefObject<RowActions>;
}

/** Everything a row draws from, as one string: equal strings draw the same row. */
const signature = (p: FigureRowProps) =>
  JSON.stringify([p.index, p.label, p.status, p.rowClass, p.labClass, p.cells, p.editing, p.hintPrefix, p.hasLine]);

/** A finding on the line carries a corner mark at rest; the person's own edits and changes do not. */
const FOUND = new Set(["Does not tally", "Differs from report", "Lines empty", "Unsure"]);

/** The hint behind a mark closes once its figure is chosen: the side panel then says the same thing. */
function closeHint(id: string) {
  const hint = document.getElementById(id);
  if (hint?.matches?.(":popover-open")) hint.hidePopover();
}

/** A figure's digits end on the column's figure edge: a negative's closing bracket hangs in a fixed slot
 * after it, and a positive keeps the slot empty, as in a printed report (docs/design.md, Figures). */
function hang(text: string) {
  return text.endsWith(")") ? (
    <>
      {text.slice(0, -1)}
      <span className="hang">)</span>
    </>
  ) : (
    <>
      {text}
      {text && <span className="hang" />}
    </>
  );
}

/** One line of the grid. It redraws only when its own figures, marks, status or selection change, so
 * choosing a figure or a poll from the server redraws two rows, not the whole statement. */
export const FigureRow = memo(
  function FigureRow({ row, index, label, status, rowClass, labClass, cells, editing, hintPrefix, hasLine, actions }: FigureRowProps) {
    // A row's status sits at the right end of the name's cell, level with the name.
    const text = (
      <div className="lab-in">
        <span className="lab-name">{label}</span>
        {status && (
          <span className={FOUND.has(status.word) ? "row-status found" : "row-status"}>
            <Status kind={status.kind}>{status.word}</Status>
          </span>
        )}
      </div>
    );
    return (
      <tr className={rowClass || undefined}>
        <th scope="row" className={labClass}>
          {hasLine && !row.printed_only ? (
            <button type="button" className="lab-btn" onClick={() => actions.current.onLine?.(row)}>
              {text}
            </button>
          ) : (
            <div className="lab-btn lab-text">{text}</div>
          )}
        </th>
        {cells.map((cell) => {
          const hintId = `${hintPrefix}-${index}-${cell.key}`;
          const typing = editing?.key === cell.key;
          if (row.printed_only)
            return (
              <td key={cell.key} className={cell.className}>
                <div className="cell-btn cell-text">
                  <span>{hang(cell.text)}</span>
                </div>
              </td>
            );
          return (
            <td key={cell.key} className={cell.className} data-at={`${index}|${cell.key}`}>
              {typing && (
                <CellEditor
                  key={editing.id}
                  start={editing.start}
                  typed={editing.typed}
                  label={`${label}, ${cell.label}`}
                  onSave={(value, then) => actions.current.save(editing.id, cell.key, value, then)}
                  onCancel={() => actions.current.cancel(index, cell.key)}
                />
              )}
              <button type="button" className="cell-btn" hidden={typing} aria-label={`${label}, ${cell.label}`} aria-pressed={cell.on} onClick={() => { closeHint(hintId); actions.current.onCell(row, cell.key); }} {...(cell.hint ? hintFor(hintId) : {})}>
                <span>{hang(cell.text)}</span>
              </button>
              {cell.hint && (
                <Hint id={hintId} kind="card">
                  <b>{cell.hint.title}</b>
                  <span>{cell.hint.text}</span>
                </Hint>
              )}
            </td>
          );
        })}
      </tr>
    );
  },
  (a, b) => a.row === b.row && a.actions === b.actions && signature(a) === signature(b),
);
