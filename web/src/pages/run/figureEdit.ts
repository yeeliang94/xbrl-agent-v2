import { api, type Statement, type StatementColumn, type StatementRow } from "../../api";
import { cellPlace } from "./runModel";

/** Whether a figure can be typed over where it stands in the grid: a line (not a heading or a total the
 * server works out), a field a person may write, and a source page already known. A figure with no page yet
 * is edited in the review panel, which asks for the page. */
export function editableInPlace(row: StatementRow, column: StatementColumn, busy: boolean): boolean {
  // A cell showing one printed line's part of a field that adds up several is not typed over: the field's
  // total is changed in the side panel, where it is shown.
  return !busy && row.kind === "line" && (row.cells[column.key]?.writable ?? true) && row.page !== null
    && row.cells[column.key]?.part == null;
}

/** Saves a person's figure through the same call the review panel uses. A figure with no stored record yet
 * takes the line's page and printed name as its source. Returns false when nothing changed. */
export async function saveFigure(runId: number, statement: Statement, row: StatementRow, column: StatementColumn, value: number | null): Promise<boolean> {
  const cell = row.cells[column.key];
  if (value === (cell?.value ?? null)) return false;
  const place = cellPlace(statement, row, column);
  const source = cell?.figure_id ? {} : { page: row.page ?? undefined, printed_label: row.printed_label ?? row.label };
  await api.editFigure(runId, { concept_uuid: place.concept_uuid, period: place.period, entity_scope: place.entity_scope, value, ...source });
  return true;
}
