import { describe, expect, it } from "vitest";
import type { Statement, StatementRow } from "../../api";
import { cellPlaces, findCell } from "./runModel";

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
    // A blank cell on the second line (no figure of its own) still opens the second line (Codex review).
    expect(findCell(st, { ...selection, figure_id: null })?.row.label).toBe("Depreciation of right-of-use assets");
    // Without a line (opened from a list), the figure's first line.
    expect(findCell(st, { ...selection, line: undefined })?.row.label).toBe("Depreciation of plant");
  });

  it("marks a cell for a comment on a field merged into its row", () => {
    const merged = row("Cash and bank balances", 8720, [{ concept_uuid: "bank", field_label: "Balances with banks" }]);
    const st = statement([merged]);
    expect(cellPlaces(st, merged, st.columns[0]).map((p) => p.concept_uuid)).toEqual(["dep", "bank"]);
  });

  it("marks a merged equity figure's cell through its own column's field", () => {
    const merged = { ...row("Profit and total comprehensive income", 0), concept_uuid: null,
      other_fields: [{ concept_uuid: null, field_label: "Total comprehensive income", places: { "Company:CY": "tci" } }] } as unknown as StatementRow;
    const st = statement([merged]);
    expect(cellPlaces(st, merged, st.columns[0]).map((p) => p.concept_uuid)).toEqual(["dep", "tci"]);
  });
});
