import type { Comment, NeedsYouItem, Statement, StatementRow } from "../../api";
import { queueOf } from "./ReviewQueue";
import type { SheetsNav } from "./RunNav";

/** A statement's sheets, as the sidebar names them: the face sheet, then its breakdown. */
export const sheetLabel = (index: number) => (index === 0 ? "Main sheet" : "Sub-sheet");

/** The statement has a sub-sheet: the sidebar lists its sheets and the grid shows one at a time. */
export const hasSheets = (statement: Statement | null) => (statement?.sheets?.length ?? 0) > 1;

/** The first sheet a field is on, the face sheet before its sub-sheet; -1 when it is on none. */
export function sheetOf(statement: Statement, concept: string | null | undefined): number {
  return (statement.sheets ?? []).findIndex((s) => concept != null && s.concepts.includes(concept));
}

/** Template order on one sheet: the rows on that sheet only. As printed, and a statement with one sheet,
 * show every row. */
export function sheetRows(statement: Statement, sheet: number): StatementRow[] {
  const name = statement.sheets?.[sheet]?.name;
  if (statement.order !== "template" || !hasSheets(statement) || !name) return statement.rows;
  return statement.rows.filter((r) => r.sheet === name);
}

/** The other sheet a field shows on, for a link there: a face line that shows a sub-sheet total, or that
 * total. Null for a field on one sheet. */
export function otherSheet(statement: Statement, concept: string, sheet: number): number | null {
  if (!hasSheets(statement)) return null;
  const at = statement.sheets!.findIndex((s, i) => i !== sheet && s.concepts.includes(concept));
  return at < 0 ? null : at;
}

/** How many items for review sit on each sheet, by the field each one names. A field on both sheets counts
 * on the face; an item with no field counts there too. */
export function sheetCounts(statement: Statement, concepts: (string | null | undefined)[]): number[] {
  const counts = (statement.sheets ?? []).map(() => 0);
  for (const concept of concepts) {
    const at = sheetOf(statement, concept);
    counts[at < 0 ? 0 : at] += 1;
  }
  return counts;
}

/** The sidebar's sheets for the open statement, each with what is for review on it: its items and open
 * comments, by the field each names. An alike group counts each of its lines, as the statement's own count
 * does, so the sheets add up to it. Null for a statement with one sheet. */
export function sheetsNavOf(statement: Statement, items: NeedsYouItem[], comments: Comment[], open: number, onSheet: (sheet: number) => void): SheetsNav | null {
  if (!hasSheets(statement)) return null;
  const code = statement.statement;
  const fields = [
    ...queueOf(items).filter((i) => i.statement === code).map((i) => i.concept_uuid),
    ...comments.filter((c) => c.target.statement === code).map((c) => ("concept_uuid" in c.target ? c.target.concept_uuid : null)),
  ];
  return { statement: code, open, onSheet, sheets: sheetCounts(statement, fields).map((count, i) => ({ label: sheetLabel(i), count })) };
}
