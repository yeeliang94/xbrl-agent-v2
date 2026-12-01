import { describe, expect, it } from "vitest";
import type { Cell, StatementColumn, StatementRow } from "../../api";
import { editableInPlace } from "./figureEdit";

const column = { key: "Company:CY", label: "This year", entity_scope: "Company", period: "CY", matrix_col: null } as StatementColumn;
const row = (cell: Partial<Cell>) => ({ kind: "line", page: 11, cells: { "Company:CY": { writable: true, value: 3826, ...cell } } }) as unknown as StatementRow;

describe("editableInPlace", () => {
  it("types over a line's figure, but not one printed line's share of a combined figure", () => {
    expect(editableInPlace(row({ part: null }), column, false)).toBe(true);
    expect(editableInPlace(row({ part: 2300 }), column, false)).toBe(false);
  });
});
