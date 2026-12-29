import { useEffect, useRef, useState } from "react";
import type { Comment, Statement, StatementColumn, StatementRow } from "../../api";
import { focusQuietly } from "../../components/Hint";
import { Icon, IconButton } from "../../components/IconButton";
import { Segmented } from "../../components/Segmented";
import { Select } from "../../components/Select";
import { Spinner } from "../../components/Spinner";
import { Status } from "../../components/Status";
import {
  cellPlace,
  cellPlaces,
  commentMarks,
  findCell,
  gridRows,
  hasValue,
  isUnsure,
  lineEntity,
  rowStatus,
  ruled,
  sameCell,
  type Selection,
} from "./runModel";
import { statementName } from "../setup/setupModel";
import { FigureTable } from "./FigureTable";
import { editableInPlace } from "./figureEdit";
import { sheetRows } from "./sheets";

export type Order = "report" | "template";
export type Filter = "all" | "attention";

const ORDERS = [
  { value: "report" as const, label: "As printed" },
  { value: "template" as const, label: "Template" },
];
/** One dropdown for which lines show. The template's empty fields are hidden unless asked. */
type Show = "filled" | "all" | "attention";
const SHOW_TEMPLATE = [
  { value: "filled", label: "Filled fields" },
  { value: "all", label: "All fields" },
  { value: "attention", label: "For review" },
];
const SHOW_REPORT = [
  { value: "all", label: "All lines" },
  { value: "attention", label: "For review" },
];



export interface StatementGridProps {
  statement: Statement | null;
  order: Order;
  filter: Filter;
  onOrder: (order: Order) => void;
  onFilter: (filter: Filter) => void;
  comments: Comment[];
  changed: Set<string>;
  selection: Selection;
  /** The selection was opened from a list: the grid marks it briefly, and with `focus` gives it the
   * keyboard once for that opening. */
  arrival?: { id: number; focus: boolean } | null;
  onSelect: (selection: Selection) => void;
  /** Escape in the grid. */
  onClear: () => void;
  busy: boolean;
  /** The figures agent is filling this statement now. */
  working?: boolean;
  /** Opens the question before this statement is filled again. Without it there is no Redo button. */
  onRedo?: () => void;
  /** The agent is filling this statement again. */
  redoing?: boolean;
  /** The figures kept through the redo, by id: their lines say so while it runs. */
  kept?: Set<number>;
  /** Saves a figure typed over in the grid; resolves to the server's sentence when refused. */
  onEdit?: (row: StatementRow, column: StatementColumn, value: number | null) => Promise<string | null>;
  /** The statement's sheet on screen, from the face sheet (0). A sub-sheet shows its own rows in template
   * order, under its own title, with no As printed. */
  sheet?: number;
}

/** The statement as a grid. Template order hides the empty fields unless asked. */
export function StatementGrid({ statement, order, filter, onOrder, onFilter, comments, changed, selection, arrival = null, onSelect, onClear, busy, working = false, onRedo, redoing = false, kept, onEdit, sheet = 0 }: StatementGridProps) {
  const sub = sheet > 0;
  const name = !statement ? "" : sub ? statement.sheets?.[sheet]?.title ?? statementName(statement.statement, statement.variant) : statementName(statement.statement, statement.variant);
  const body = useRef<HTMLDivElement>(null);
  const [empties, setEmpties] = useState(false);
  const show: Show = filter === "attention" ? "attention" : order === "template" && !empties ? "filled" : "all";
  function pick(next: Show) {
    onFilter(next === "attention" ? "attention" : "all");
    if (next !== "attention") setEmpties(next === "all");
  }

  // A figure opened from a list is brought into view, and takes the keyboard once per opening, in the
  // order it was opened in: a later refresh must not pull the keyboard back from, say, the comment box.
  const focused = useRef(0);
  useEffect(() => {
    const target = body.current?.querySelector(".v.sel, tr.rsel");
    target?.scrollIntoView?.({ block: "nearest" });
    const button = target?.querySelector<HTMLButtonElement>("button");
    if (arrival?.focus && button && statement?.order === order && focused.current !== arrival.id) {
      focused.current = arrival.id;
      focusQuietly(button, { preventScroll: true });
    }
  }, [selection, statement, order, arrival]);
  const head = (
    <div className="wh">
      <h2>{name}</h2>
      {redoing && <Status kind="working">Redoing</Status>}
      <span className="spacer" />
      {onRedo && !redoing && (
        <IconButton label="Redo statement" disabled={busy} onClick={onRedo}>
          <Icon name="redo" />
        </IconButton>
      )}
      {!sub && <Segmented label="Order" options={ORDERS} value={order} onChange={onOrder} />}
      <Select aria-label="Show" options={order === "template" ? SHOW_TEMPLATE : SHOW_REPORT} value={show} onChange={(v) => pick(v as Show)} />
    </div>
  );
  const note = working && (
    <div className="grid-note">
      <Spinner small />
      <span>The figures agent is working on this statement</span>
    </div>
  );
  // A sub-sheet waits for the template order: the As printed rows still on screen are not its rows.
  if (!statement || (sub && statement.order !== "template")) return head;

  const marks = commentMarks(comments, statement.statement);
  const attention = (row: StatementRow) =>
    rowStatus(statement, row, changed) !== null ||
    marks.line(row.concept_uuid, lineEntity(statement, row)) ||
    statement.columns.some((c) => cellPlaces(statement, row, c).some(marks.cell)) ||
    (row.other_fields ?? []).some((f) => f.concept_uuid && marks.line(f.concept_uuid, lineEntity(statement, row)));
  // An empty field still shows when it needs you or is the one selected.
  const selected = (row: StatementRow) =>
    (selection?.kind === "line" && selection.concept_uuid === row.concept_uuid) ||
    statement.columns.some((c) => sameCell(selection, cellPlace(statement, row, c)));
  const drawn = gridRows(sheetRows(statement, sheet), order, empties, (row) => attention(row) || selected(row));
  // The statement's final total is its last ruled total among all its lines, whatever the filter hides. Only As
  // printed draws it: Template view runs on into sub-sheets, so it keeps just the single rules (owner, 7 Dec 2026).
  const last = order !== "report" ? null : gridRows(sheetRows(statement, sheet), order, true).reduce<StatementRow | null>((at, row) => (row.kind === "total" && ruled(row, order) ? row : at), null);
  const rows = filter === "all" ? drawn : drawn.filter((r) => r.kind !== "heading" && attention(r));
  // The one cell drawn as selected: the clicked printed line's, else the figure's first. Found among the rows
  // drawn, which can be copies (a template total printed as a plain line), so the highlight finds its row.
  const picked = findCell({ ...statement, rows }, selection);
  const empty = filter === "attention" ? "Nothing to review." : working ? "Figures appear here as the agent saves them." : busy ? "Not started yet." : "No figures.";

  return (
    <>
      {head}
      <div className="wb" ref={body} role="region" aria-label={name} tabIndex={0}>
        {rows.length > 0 && note}
        {rows.length === 0 ? (
          <div className="empty">{empty}</div>
        ) : (
          <FigureTable
            arrived={arrival !== null}
            onClear={onClear}
            columns={statement.columns}
            rows={rows}
            first={order === "report" ? "Line in report" : "Template field"}
            caption={name}
            labels={(row) => row.label}
            ruled={(row) => ruled(row, order)}
            final={(row) => last !== null && row.kind === "total" && row.concept_uuid === last.concept_uuid && row.page === last.page && row.print_order === last.print_order}
            isOn={(row, column) => picked?.row === row && picked.column.key === column.key}
            cellMarked={(row, column) => cellPlaces(statement, row, column).some(marks.cell)}
            cellUnsure={(row, column) => isUnsure(row, column.key)}
            cellHint={(row, column) => {
              const comment = cellPlaces(statement, row, column).map(marks.cellComment).find(Boolean) ?? null;
              if (comment) return { title: comment.author_kind === "agent" ? "Agent comment" : comment.author_name || "Comment", text: comment.text };
              const reason = row.cells[column.key]?.reason || row.reason;
              return reason ? { title: "Unsure", text: reason } : null;
            }}
            lineMarked={(row) => marks.line(row.concept_uuid, lineEntity(statement, row))}
            lineSelected={(row) => selection?.kind === "line" && selection.concept_uuid === row.concept_uuid && selection.entity_scope === lineEntity(statement, row)}
            status={(row) =>
              redoing && kept && Object.values(row.cells).some((c) => c.figure_id !== null && kept.has(c.figure_id))
                ? { kind: "neutral", word: "Kept" }
                : rowStatus(statement, row, changed, hasValue(row))
            }
            faint={(row) => order === "template" && !hasValue(row)}
            onLine={(row) => onSelect({ kind: "line", statement: statement.statement, concept_uuid: row.concept_uuid, entity_scope: lineEntity(statement, row) })}
            // As printed can show one figure on several printed lines: the selection keeps the line clicked.
            onCell={(row, column) => onSelect({ kind: "cell", ...cellPlace(statement, row, column), ...(order === "report" ? { line: row.label } : {}) })}
            editable={(row, column) => editableInPlace(row, column, busy)}
            onEdit={onEdit}
          />
        )}
      </div>
    </>
  );
}
