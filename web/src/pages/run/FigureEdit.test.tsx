import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { StatementColumn, StatementRow } from "../../api";
import { StatementGrid } from "./StatementGrid";
import { sofp } from "./fixtures";

type Edit = (row: StatementRow, column: StatementColumn, value: number | null) => Promise<string | null>;

function grid(onEdit: Edit, busy = false) {
  const onSelect = vi.fn();
  render(<StatementGrid statement={sofp} order="report" filter="all" onOrder={() => {}} onFilter={() => {}} comments={[]} changed={new Set()} selection={null} onSelect={onSelect} onClear={() => {}} busy={busy} onEdit={onEdit} />);
  return { onSelect, figure: (line: string, period: string) => screen.getByRole("button", { name: `${line}, ${period}` }) };
}
const flush = () => act(() => new Promise((r) => requestAnimationFrame(() => r(null))));

describe("Typing over a figure in the grid", () => {
  it("starts from the key pressed, saves on Enter and moves down the column", async () => {
    const onEdit = vi.fn<Edit>(async () => null);
    const { onSelect, figure } = grid(onEdit);
    fireEvent.keyDown(figure("Cash and bank balances", "This year"), { key: "5" });
    const field = screen.getByRole("textbox", { name: "Cash and bank balances, This year" });
    expect(field).toHaveValue("5");
    fireEvent.change(field, { target: { value: "(1,950,000)" } });
    fireEvent.keyDown(field, { key: "Enter" });
    await waitFor(() => expect(onEdit).toHaveBeenCalledTimes(1));
    const [row, column, value] = onEdit.mock.calls[0];
    expect([row.label, column.label, value]).toEqual(["Cash and bank balances", "This year", -1950000]);
    await flush();
    expect(screen.queryByRole("textbox")).toBeNull();
    // The next line down in the same column is chosen, ready for the next figure.
    expect(onSelect.mock.calls[onSelect.mock.calls.length - 1]?.[0]).toMatchObject({ kind: "cell", concept_uuid: "opay", period: "CY" });
  });

  it("puts the figure back on Escape without saving", async () => {
    const onEdit = vi.fn<Edit>(async () => null);
    const { figure } = grid(onEdit);
    fireEvent.keyDown(figure("Cash and bank balances", "This year"), { key: "Enter" });
    const field = screen.getByRole("textbox", { name: "Cash and bank balances, This year" });
    expect(field).toHaveValue("1,264,900");
    fireEvent.keyDown(field, { key: "Escape" });
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(onEdit).not.toHaveBeenCalled();
  });

  it("keeps the field open with one plain sentence when the figure cannot be read or is refused", async () => {
    const onEdit = vi.fn<Edit>(async () => "This figure is a total the template works out. Change its lines instead.");
    const { figure } = grid(onEdit);
    fireEvent.keyDown(figure("Cash and bank balances", "This year"), { key: "F2" });
    const field = screen.getByRole("textbox", { name: "Cash and bank balances, This year" });
    fireEvent.change(field, { target: { value: "twelve" } });
    fireEvent.keyDown(field, { key: "Enter" });
    await waitFor(() => expect(field).toHaveAttribute("aria-invalid", "true"));
    expect(document.getElementById(field.getAttribute("aria-describedby")!)).toHaveTextContent("Write the amount as a number, such as 1,234 or (1,234).");
    expect(onEdit).not.toHaveBeenCalled();
    fireEvent.change(field, { target: { value: "12" } });
    fireEvent.keyDown(field, { key: "Enter" });
    await waitFor(() => expect(document.getElementById(field.getAttribute("aria-describedby")!)).toHaveTextContent("Change its lines instead."));
  });

  it("offers no typing while an agent works, and the arrow keys still move", () => {
    const onEdit = vi.fn<Edit>(async () => null);
    const { onSelect, figure } = grid(onEdit, true);
    fireEvent.keyDown(figure("Cash and bank balances", "This year"), { key: "7" });
    expect(screen.queryByRole("textbox")).toBeNull();
    fireEvent.keyDown(figure("Cash and bank balances", "This year"), { key: "ArrowDown" });
    expect(onSelect).toHaveBeenCalled();
    expect(within(document.body).queryByRole("textbox")).toBeNull();
  });
});
