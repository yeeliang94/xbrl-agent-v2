import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { StatementColumn, StatementRow } from "../../api";
import { EDIT_CONFLICT } from "./FigureTable";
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

describe("Typing over figures while saves are on their way", () => {
  it("never lets a late save close a newer edit or pull the keyboard back", async () => {
    let finish!: (v: string | null) => void;
    const onEdit = vi.fn<Edit>(() => new Promise((r) => (finish = r)));
    const { figure } = grid(onEdit);
    fireEvent.keyDown(figure("Cash and bank balances", "This year"), { key: "5" });
    fireEvent.keyDown(screen.getByRole("textbox", { name: "Cash and bank balances, This year" }), { key: "Enter" });
    // While the first save is on its way, the person starts on another figure.
    fireEvent.keyDown(figure("Other payables and accruals", "Last year"), { key: "7" });
    const second = screen.getByRole("textbox", { name: "Other payables and accruals, Last year" });
    await act(async () => finish(null));
    await flush();
    expect(screen.getByRole("textbox", { name: "Other payables and accruals, Last year" })).toBe(second);
    expect(second).toHaveValue("7");
  });

  it("saves the line the edit started on, even when the list changes under it", async () => {
    const onEdit = vi.fn<Edit>(async () => null);
    const props = { order: "report" as const, filter: "all" as const, onOrder: () => {}, onFilter: () => {}, comments: [], changed: new Set<string>(), selection: null, onSelect: () => {}, onClear: () => {}, busy: false, onEdit };
    const { rerender } = render(<StatementGrid statement={sofp} {...props} />);
    fireEvent.keyDown(screen.getByRole("button", { name: "Cash and bank balances, This year" }), { key: "9" });
    // The lines are drawn in another order while the field is open: the edit stays on its own line.
    const reordered = { ...sofp, rows: [sofp.rows[0], sofp.rows[2], sofp.rows[3], sofp.rows[1], sofp.rows[4]] };
    rerender(<StatementGrid statement={reordered} {...props} />);
    const field = screen.getByRole("textbox", { name: "Cash and bank balances, This year" });
    fireEvent.keyDown(field, { key: "Enter" });
    await waitFor(() => expect(onEdit).toHaveBeenCalledTimes(1));
    expect(onEdit.mock.calls[0][0].label).toBe("Cash and bank balances");
  });

  it("closes the editor and stays on the same cell after an edit conflict", async () => {
    const onEdit = vi.fn<Edit>(async () => EDIT_CONFLICT);
    const { onSelect, figure } = grid(onEdit);
    fireEvent.keyDown(figure("Cash and bank balances", "This year"), { key: "Enter" });
    const field = screen.getByRole("textbox", { name: "Cash and bank balances, This year" });
    fireEvent.change(field, { target: { value: "999" } });
    fireEvent.keyDown(field, { key: "Enter" });
    await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
    await flush();
    expect(document.activeElement).toBe(figure("Cash and bank balances", "This year"));
    expect(onSelect).toHaveBeenCalledTimes(1);
  });
});
