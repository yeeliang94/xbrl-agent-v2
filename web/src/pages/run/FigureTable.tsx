import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import type { Cell, StatementColumn, StatementRow } from "../../api";
import type { StatusKind } from "../../components/Status";
import { FigureRow, WRITE_AS, type CellView, type RowActions } from "./FigureRow";
import { formatAmount, parseAmount } from "./runModel";

export interface FigureTableProps {
  columns: StatementColumn[];
  rows: StatementRow[];
  /** The first column's heading, such as "Line in report". */
  first: string;
  /** The table's name for screen readers, such as the statement's name. Not drawn. */
  caption?: string;
  labels: (row: StatementRow) => string;
  /** A total drawn with a rule above its figures. */
  ruled?: (row: StatementRow) => boolean;
  /** The statement's final total, drawn with a double rule under its figures even when lines follow it. */
  final?: (row: StatementRow) => boolean;
  isOn: (row: StatementRow, column: StatementColumn) => boolean;
  cellMarked: (row: StatementRow, column: StatementColumn) => boolean;
  /** A figure the agent was unsure of: a grey mark in its corner, no word. */
  cellUnsure?: (row: StatementRow, column: StatementColumn) => boolean;
  /** What lies behind a marked figure (the agent's doubt, a comment), shown on hover or keyboard focus
   * without choosing the figure. */
  cellHint?: (row: StatementRow, column: StatementColumn) => { title: string; text: string } | null;
  lineMarked?: (row: StatementRow) => boolean;
  lineSelected?: (row: StatementRow) => boolean;
  status: (row: StatementRow) => { kind: StatusKind; word: string } | null;
  /** A row drawn faint: a template field with no value. */
  faint?: (row: StatementRow) => boolean;
  /** Without it, a line's label is not a button. */
  onLine?: (row: StatementRow) => void;
  onCell: (row: StatementRow, column: StatementColumn) => void;
  /** The selection was opened from a list: it is marked briefly. */
  arrived?: boolean;
  /** Escape clears the selection. */
  onClear?: () => void;
  /** Figures a person may type over in the grid. */
  editable?: (row: StatementRow, column: StatementColumn) => boolean;
  /** Saves a typed figure; resolves to the server's sentence when it is refused, or null once saved. */
  onEdit?: (row: StatementRow, column: StatementColumn, value: number | null) => Promise<string | null>;
}

/** Returned by `onEdit` when a save conflicted with a newer edit and the grid refreshed: closes the editor
 * and keeps focus on the same cell so the person sees the latest figure. */
export const EDIT_CONFLICT = "__edit_conflict__";

/** The arrow keys move from a focused figure or line to its neighbour and open it, skipping headings. */
function move(event: KeyboardEvent<HTMLTableSectionElement>, onClear?: () => void) {
  const cell = (event.target as HTMLElement).closest("td, th");
  const row = cell?.parentElement as HTMLTableRowElement | null;
  if (!cell || !row) return;
  // Escape clears the selection but keeps the keyboard where it is, so the arrows carry on from there.
  if (event.key === "Escape" && onClear) {
    event.preventDefault();
    onClear();
    return;
  }
  let target: Element | null | undefined = null;
  if (event.key === "ArrowLeft") target = cell.previousElementSibling;
  else if (event.key === "ArrowRight") target = cell.nextElementSibling;
  else if (event.key === "ArrowUp" || event.key === "ArrowDown") {
    let next = (event.key === "ArrowUp" ? row.previousElementSibling : row.nextElementSibling) as HTMLTableRowElement | null;
    // Headings and printed lines with no figure of their own hold nothing to choose.
    while (next && !next.querySelector("button")) next = (event.key === "ArrowUp" ? next.previousElementSibling : next.nextElementSibling) as HTMLTableRowElement | null;
    target = next?.cells[(cell as HTMLTableCellElement).cellIndex];
  } else return;
  const button = target?.querySelector<HTMLButtonElement>("button");
  if (!button) return;
  event.preventDefault();
  button.focus();
  button.click();
}

/** Above this many figure columns (or on the equity grid) the table scrolls sideways and the line names stay pinned on the left. */
const WIDE = 4;

const PERIODS: Record<string, string> = { CY: "This year", PY: "Last year" };

/** A figure as the grid shows it. A missing figure shows as a dash, never zero; a nil figure shows as 0
 * (docs/design.md, "Figures"; owner, 30 November 2026). */
export function figureText(value: number | null | undefined): string {
  return formatAmount(value) || "-";
}

/** The amount a grid cell shows: the printed line's own amount where its field adds up several lines. */
export const shownAmount = (cell: Cell | undefined) => (cell?.part != null ? cell.part : cell?.value);

/** The columns under one heading per entity, when the figures are the Group's and the Company's by year:
 * [{ entity: "Group", span: 2 }, …]. Null for any other set of columns. */
export function entityHeads(columns: StatementColumn[]): { entity: string; span: number }[] | null {
  if (columns.some((c) => !c.entity_scope || !c.period || c.matrix_col)) return null;
  const heads: { entity: string; span: number }[] = [];
  for (const c of columns) {
    const last = heads[heads.length - 1];
    if (last && last.entity === c.entity_scope) last.span += 1;
    else heads.push({ entity: c.entity_scope!, span: 1 });
  }
  return heads.length > 1 ? heads : null;
}

/** The figures grid (prototypes/run-screen-prototype.html): a line across the table above each section,
 * thin lines between rows and between figure columns, a darker one where the Group's columns meet the
 * Company's, and totals in medium weight. The figure columns share the panel's width, so they reach its
 * right edge. Each line's name is its row's header, so a screen reader says it with every figure. */
export function FigureTable({ columns, rows, first, caption, labels, ruled, final, isOn, cellMarked, cellUnsure, cellHint, lineMarked, lineSelected, status, faint, onLine, onCell, arrived = false, onClear, editable, onEdit }: FigureTableProps) {
  const ids = useId();
  const body = useRef<HTMLTableSectionElement>(null);
  // The figure being typed over: its line (the row itself, never its place in the list, which changes when
  // the order or the lines shown change), its column, the text it starts from, and a number of its own, so a
  // save that comes back late closes only its own edit, never a newer one.
  const [editing, setEditing] = useState<{ id: number; row: StatementRow; key: string; start: string; typed: boolean } | null>(null);
  const edits = useRef(0);
  // Every edit by its number, so a save always knows its own line, even one that arrives after a newer edit.
  const byId = useRef(new Map<number, NonNullable<typeof editing>>());
  const current = useRef(editing);
  current.current = editing;
  const latestRows = useRef(rows);
  latestRows.current = rows;
  const lineOf = (row: StatementRow) => `${row.concept_uuid}|${row.label}`;
  const buttonAt = (index: number, key: string) => body.current?.querySelector<HTMLButtonElement>(`td[data-at="${index}|${key}"] .cell-btn`) ?? null;

  function keyDown(event: KeyboardEvent<HTMLTableSectionElement>) {
    const at = (event.target as HTMLElement).closest<HTMLElement>("td[data-at]")?.dataset.at;
    const typed = event.key.length === 1 && /[0-9(.-]/.test(event.key) && !event.ctrlKey && !event.metaKey && !event.altKey;
    if (at && onEdit && (event.key === "Enter" || event.key === "F2" || typed)) {
      const [i, key] = at.split("|");
      const row = rows[Number(i)];
      const column = columns.find((c) => c.key === key);
      if (row && column && editable?.(row, column)) {
        event.preventDefault();
        if (!isOn(row, column)) onCell(row, column);
        const next = { id: ++edits.current, row, key, start: typed ? event.key : formatAmount(row.cells[key]?.value), typed };
        byId.current.set(next.id, next);
        setEditing(next);
        return;
      }
    }
    move(event, onClear);
  }

  // What a row does when used, kept current here; the rows hold the ref, so they never redraw for it.
  const actions = useRef<RowActions>({ onCell: () => {}, save: async () => null, cancel: () => {} });
  actions.current = {
    onLine,
    onCell: (row, key) => {
      const column = columns.find((c) => c.key === key);
      if (column) onCell(row, column);
    },
    save: (id, key, text, then) => save(id, columns.find((c) => c.key === key)!, text, then),
    cancel: (index, key) => {
      setEditing(null);
      requestAnimationFrame(() => buttonAt(index, key)?.focus());
    },
  };

  // A line that leaves the list while it is being typed over (another Show) takes its edit with it.
  useEffect(() => {
    if (editing && !rows.some((r) => lineOf(r) === lineOf(editing.row))) setEditing(null);
  }, [rows, editing]);

  async function save(id: number, column: StatementColumn, text: string, then: "down" | "stay"): Promise<string | null> {
    const edit = byId.current.get(id);
    if (!edit) return null;
    const value = parseAmount(text);
    if (value === undefined) return WRITE_AS;
    // The figure saved is the line the edit started on, whatever the list shows by now.
    const refused = await onEdit!(edit.row, column, value);
    if (refused === EDIT_CONFLICT) {
      if (current.current?.id !== edit.id) return null;
      setEditing(null);
      const index = latestRows.current.findIndex((r) => lineOf(r) === lineOf(edit.row));
      requestAnimationFrame(() => {
        if (current.current === null && index >= 0) buttonAt(index, column.key)?.focus();
      });
      return null;
    }
    if (refused) return refused;
    // A newer edit started while this one saved: it is left alone, and so is the keyboard.
    if (current.current?.id !== edit.id) return null;
    setEditing(null);
    // Enter moves down the column to the next line with a figure, as a spreadsheet does, from where the line
    // stands in the list now.
    const now = latestRows.current;
    const index = now.findIndex((r) => lineOf(r) === lineOf(edit.row));
    let next = index + 1;
    while (then === "down" && index >= 0 && next < now.length && (now[next].kind === "heading" || now[next].printed_only)) next += 1;
    const target = then === "down" && index >= 0 && next < now.length ? buttonAt(next, column.key) : null;
    requestAnimationFrame(() => {
      if (current.current !== null) return;
      if (target) {
        target.focus();
        target.click();
      } else if (index >= 0) buttonAt(index, column.key)?.focus();
    });
    return null;
  }
  // The equity grid always scrolls sideways: its component names need the room a figure column gets there.
  const wide = columns.length > WIDE || columns.some((c) => c.matrix_col);
  const span = columns.length + 1;
  // Widths are set once, on the table's columns, so a Group and Company heading row above the period row
  // cannot even them out. Few columns: each takes a share of the panel but never less than a figure's
  // minimum (RunPage.css), and the line names take the rest. Many columns: a fixed width each, scrolling
  // sideways. The table never gets narrower than the line names' minimum plus each figure's own minimum.
  const number = wide ? "var(--grid-num-narrow-w)" : `${Math.round(36 / columns.length)}%`;
  const each = wide ? "var(--grid-num-narrow-w)" : "var(--grid-num-w)";
  const floor = `calc(var(--grid-label-min-w) + ${columns.length} * ${each})`;
  const heads = entityHeads(columns);
  // The first column of each entity gets the darker line on its left.
  const starts = new Set(heads ? columns.filter((c, i) => i === 0 || columns[i - 1].entity_scope !== c.entity_scope).map((c) => c.key) : columns.slice(0, 1).map((c) => c.key));
  return (
    <table className={["grid", wide ? "wide" : "", arrived ? "arrived" : ""].filter(Boolean).join(" ")} style={{ minWidth: floor }}>
      {caption && <caption className="visually-hidden">{caption}</caption>}
      <colgroup>
        <col className="lab-col" />
        {columns.map((c) => (
          <col key={c.key} style={{ width: number }} />
        ))}
      </colgroup>
      <thead>
        {heads && (
          <tr className="eh">
            <td className="lab" />
            {heads.map((h) => (
              <th key={h.entity} scope="colgroup" colSpan={h.span} className="split">
                {h.entity}
              </th>
            ))}
          </tr>
        )}
        <tr className={heads ? "ph" : undefined}>
          <th scope="col" className="lab">{first}</th>
          {columns.map((c) => (
            <th key={c.key} scope="col" className={starts.has(c.key) ? "n split" : "n"} aria-label={c.label}>
              {heads ? PERIODS[c.period!] : c.label}
            </th>
          ))}
        </tr>
      </thead>
      <tbody ref={body} onKeyDown={keyDown}>
        {rows.map((row, index) => {
          const key = `${row.concept_uuid}|${row.label}|${index}`;
          if (row.kind === "heading") {
            return (
              <tr key={key} className={index === 0 ? "hd first" : "hd"}>
                <td colSpan={span}>
                  <span className="hd-in">{row.label}</span>
                </td>
              </tr>
            );
          }
          const label = labels(row);
          const cells: CellView[] = columns.map((column) => {
            const on = isOn(row, column);
            const marked = cellMarked(row, column);
            const unsure = !marked && !!cellUnsure?.(row, column) && row.cells[column.key]?.value != null;
            return {
              key: column.key,
              label: column.label,
              className: ["v", starts.has(column.key) ? "split" : "", on ? "sel" : "", marked ? "mk" : "", unsure ? "un" : ""].filter(Boolean).join(" "),
              on,
              text: figureText(shownAmount(row.cells[column.key])),
              hint: marked || unsure ? cellHint?.(row, column) ?? null : null,
            };
          });
          return (
            <FigureRow
              key={key}
              row={row}
              index={index}
              label={label}
              status={status(row)}
              rowClass={[row.kind === "total" ? "tot" : "", ruled?.(row) ? "rule" : "", final?.(row) ? "final" : "", lineSelected?.(row) ? "rsel" : "", faint?.(row) ? "emp" : ""].filter(Boolean).join(" ")}
              labClass={lineMarked?.(row) ? "lab mk" : "lab"}
              cells={cells}
              editing={editing && lineOf(editing.row) === lineOf(row) ? { id: editing.id, key: editing.key, start: editing.start, typed: editing.typed } : null}
              hintPrefix={ids}
              hasLine={onLine !== undefined}
              actions={actions}
            />
          );
        })}
      </tbody>
    </table>
  );
}
