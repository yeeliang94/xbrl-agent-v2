import { describe, expect, it } from "vitest";
import type { Statement, StatementRow } from "../../api";
import { cellPlaces, findCell, isSelectedCell } from "./runModel";

const column = { key: "Company:CY", label: "This year", entity_scope: "Company", period: "CY", matrix_col: null };
const row = (label: string, part: number, other: { concept_uuid: string; field_label: string }[] = []) =>
  ({ kind: "line", label, concept_uuid: "dep", other_fields: other,
     cells: { "Company:CY": { figure_id: 7, concept_uuid: "dep", value: 3826, part } } }) as unknown as StatementRow;
const statement = (rows: StatementRow[]) => ({ statement: "SOCF", columns: [column], rows }) as unknown as Statement;

describe("As printed selections", () => {
  it("opens the printed line that was clicked when one figure is shown on two lines", () => {
    const st = statement([row("Depreciation of plant", 2300), row("Depreciation of right-of-use assets", 1526)]);
    const selection = { kind: "cell" as const, statement: "SOCF" as const, concept_uuid: "dep", period: "CY" as const,
      entity_scope: "Company" as const, figure_id: 7, line: "Depreciation of right-of-use assets" };
    expect(findCell(st, selection)?.row.label).toBe("Depreciation of right-of-use assets");
    expect(st.rows.map((r) => isSelectedCell(st, selection, r, st.columns[0]))).toEqual([false, true]);
  });

  it("marks a cell for a comment on a field merged into its row", () => {
    const merged = row("Cash and bank balances", 8720, [{ concept_uuid: "bank", field_label: "Balances with banks" }]);
    const st = statement([merged]);
    expect(cellPlaces(st, merged, st.columns[0]).map((p) => p.concept_uuid)).toEqual(["dep", "bank"]);
  });
});
