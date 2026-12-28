import { api, errorMessage, type Statement, type StatementColumn, type StatementRow } from "../../api";
import type { ToastMessage } from "../../components/Toast";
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
 * takes the line's page and printed name as its source. Returns null when nothing changed, else what Undo
 * needs: the figure and its change. */
export async function saveFigure(runId: number, statement: Statement, row: StatementRow, column: StatementColumn, value: number | null): Promise<SavedFigure | null> {
  const cell = row.cells[column.key];
  if (value === (cell?.value ?? null)) return null;
  const place = cellPlace(statement, row, column);
  const source = cell?.figure_id ? {} : { page: row.page ?? undefined, printed_label: row.printed_label ?? row.label };
  const revision = cell?.revision ?? 0;
  const saved = await api.editFigure(runId, { concept_uuid: place.concept_uuid, period: place.period, entity_scope: place.entity_scope, value, ...source, revision });
  return savedOf(saved);
}

/** What Undo needs from the server's answer to an edit; no history means no Undo. */
export function savedOf(answer: { figure?: { id: number }; history_id?: number | null } | undefined): SavedFigure {
  return { figureId: answer?.figure?.id ?? 0, historyId: answer?.figure ? answer.history_id ?? null : null };
}

export interface SavedFigure {
  figureId: number;
  /** The change Undo puts back; null when the server gave none. */
  historyId: number | null;
}

/** The toast after a person changes a figure: "Figure updated." with Undo, which puts the figure back exactly
 * as it was (docs/design.md, "Undo for small things"). A failed Undo says why in the next toast. */
export function updatedToast(runId: number, saved: SavedFigure, refresh: () => Promise<unknown>, show: (m: ToastMessage) => void): ToastMessage {
  const { figureId, historyId } = saved;
  if (historyId === null) return { text: "Figure updated." };
  return {
    text: "Figure updated.",
    undo: async () => {
      try {
        await api.undoFigure(runId, figureId, historyId);
        await refresh();
        show({ text: "Figure put back." });
      } catch (failure) {
        show({ text: errorMessage(failure) });
      }
    },
  };
}
