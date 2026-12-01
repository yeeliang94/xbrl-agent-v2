import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Statement } from "../../api";
import { figureText } from "./FigureTable";
import { StatementGrid } from "./StatementGrid";
import { sofp } from "./fixtures";

describe("Figure values in the grid", () => {
  it("shows a nil figure as 0, a missing one as a dash, and keeps brackets", () => {
    expect(figureText(0)).toBe("0");
    expect(figureText(null)).toBe("-");
    expect(figureText(-1234)).toBe("(1,234)");
  });

  it("draws a nil last year as 0 and a missing one as a dash", () => {
    const cash = sofp.rows.find((r) => r.concept_uuid === "cash")!;
    const nil: Statement = {
      ...sofp,
      rows: sofp.rows.map((r) => (r === cash ? { ...r, cells: { ...r.cells, "Company:PY": { ...r.cells["Company:PY"], value: 0 } } } : r)),
    };
    render(<StatementGrid statement={nil} order="report" filter="all" onOrder={() => {}} onFilter={() => {}} comments={[]} changed={new Set()} selection={null} onSelect={() => {}} onClear={() => {}} busy={false} />);
    const row = screen.getByText("Cash and bank balances").closest("tr") as HTMLElement;
    expect(within(row).getByRole("button", { name: "Cash and bank balances, Last year" })).toHaveTextContent(/^0$/);
    expect(within(row).getByRole("button", { name: "Cash and bank balances, This year" })).toHaveTextContent("1,264,900");
    const gone: Statement = { ...nil, rows: nil.rows.map((r) => (r.concept_uuid === "cash" ? { ...r, cells: { ...r.cells, "Company:PY": { ...r.cells["Company:PY"], value: null } } } : r)) };
    render(<StatementGrid statement={gone} order="report" filter="all" onOrder={() => {}} onFilter={() => {}} comments={[]} changed={new Set()} selection={null} onSelect={() => {}} onClear={() => {}} busy={false} />);
    expect(screen.getAllByRole("button", { name: "Cash and bank balances, Last year" })[1]).toHaveTextContent(/^-$/);
  });
});

describe("shownAmount", () => {
  it("shows a printed line's own amount where its field adds up several lines", async () => {
    const { shownAmount } = await import("./FigureTable");
    const cell = (value: number | null, part?: number | null) => ({ value, part }) as unknown as import("../../api").Cell;
    expect(shownAmount(cell(3826, 2300))).toBe(2300);
    expect(shownAmount(cell(3826, null))).toBe(3826);
    expect(shownAmount(cell(null))).toBeNull();
  });
});
