import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Statement } from "../../api";
import { entityHeads } from "./FigureTable";
import { RunState } from "./RunState";
import { StatementGrid } from "./StatementGrid";
import { event, runDetail, sofp } from "./fixtures";

const group: Statement = {
  ...sofp,
  columns: [
    { key: "Group:CY", label: "Group, this year", entity_scope: "Group", period: "CY", matrix_col: null },
    { key: "Group:PY", label: "Group, last year", entity_scope: "Group", period: "PY", matrix_col: null },
    ...sofp.columns.map((c) => ({ ...c, label: `Company, ${c.label.toLowerCase()}` })),
  ],
};

const grid = (statement: Statement, over: Partial<Parameters<typeof StatementGrid>[0]> = {}) =>
  render(
    <StatementGrid statement={statement} order="report" filter="all" onOrder={() => {}} onFilter={() => {}} comments={[]} changed={new Set()} selection={null} onSelect={() => {}} onClear={() => {}} busy={false} {...over} />,
  );

describe("Statement table", () => {
  it("puts the Group's and the Company's years under one heading each", () => {
    expect(entityHeads(group.columns)).toEqual([{ entity: "Group", span: 2 }, { entity: "Company", span: 2 }]);
    expect(entityHeads(sofp.columns)).toBeNull();
    grid(group);
    expect(screen.getByRole("columnheader", { name: "Group" })).toHaveAttribute("colspan", "2");
    expect(screen.getByRole("columnheader", { name: "Company, last year" })).toHaveTextContent("Last year");
  });

  it("sets the figure columns' widths on the table's columns, so the Group and Company heading row cannot even them out", () => {
    const { container } = grid(group);
    const cols = [...container.querySelectorAll("colgroup col")] as HTMLElement[];
    expect(cols).toHaveLength(5);
    expect(cols[0].style.width).toBe("");
    expect(cols.slice(1).map((c) => c.style.width)).toEqual(["9%", "9%", "9%", "9%"]);
  });

  it("shows a printed line with no figure of its own as text, and the arrow keys pass over it", () => {
    const [first, ...rest] = sofp.rows.filter((r) => r.kind !== "heading");
    const cell = { ...Object.values(first.cells)[0], figure_id: null, value: 52416903, part: null };
    const printed = { ...first, concept_uuid: null as unknown as string, printed_only: true, status: null, label: "Trade and other receivables", cells: Object.fromEntries(sofp.columns.map((c) => [c.key, cell])) };
    grid({ ...sofp, rows: [first, printed, ...rest] });
    const row = screen.getByRole("rowheader", { name: "Trade and other receivables" }).closest("tr") as HTMLElement;
    expect(within(row).getAllByText("52,416,903")).toHaveLength(sofp.columns.length);
    expect(within(row).queryByRole("button")).toBeNull();
    const above = (row.previousElementSibling as HTMLElement).querySelectorAll<HTMLButtonElement>("td button")[0];
    above.focus();
    fireEvent.keyDown(above, { key: "ArrowDown" });
    expect((row.nextElementSibling as HTMLElement).contains(document.activeElement)).toBe(true);
  });

  it("names the statement's table and makes each line's name its row's header", () => {
    grid(sofp);
    expect(screen.getByRole("table", { name: "Financial position" })).toBeInTheDocument();
    expect(screen.getByRole("rowheader", { name: /Total equity and liabilities/ })).toBeInTheDocument();
  });

  it("marks an unsure figure with a corner mark, not a word beside its name, and keeps the other statuses", () => {
    grid(sofp);
    const row = screen.getByText("Other receivables, deposits and prepayments").closest("tr") as HTMLElement;
    expect(within(row).queryByText("Unsure")).toBeNull();
    expect(row.querySelector("td.v.un")).not.toBeNull();
    // The doubt is in a hint card the browser opens on hover or keyboard focus, not in a title box.
    const figure = within(row).getByRole("button", { name: "Other receivables, deposits and prepayments, This year" });
    expect(figure).not.toHaveAttribute("title");
    const card = document.getElementById(figure.getAttribute("interestfor")!);
    expect(card).toHaveAttribute("popover", "hint");
    expect(card).toHaveTextContent(/^Unsure/);
    const total = screen.getByText("Total equity and liabilities").closest("tr") as HTMLElement;
    expect(within(total).getByText("Does not tally")).toBeInTheDocument();
  });

  it("offers one dropdown for which lines show, and says when the agent is on the statement", () => {
    grid(sofp, { order: "template", busy: true, working: true });
    expect(screen.getByRole("combobox", { name: "Show" })).toHaveValue("filled");
    expect(screen.getByText("The figures agent is working on this statement")).toBeInTheDocument();
  });
});

describe("RunState", () => {
  const stage = (name: string, status: string) => ({ name, status, started_at: "2026-11-22T09:00:00Z", finished_at: status === "done" ? "2026-11-22T09:20:00Z" : null, error: null });

  it("says the run is extracting, as the runs list does, while the notes agent still works after the figures are in", () => {
    // The server keeps the run "extracting" while the notes agent works after the figures are in.
    const run = runDetail({ status: "extracting", stages: [stage("extract", "done"), stage("notes", "working")] });
    render(<RunState run={run} events={[event(1, "Placing.", { source: "notes", agent: "Placing the notes", kind: "session" })]} asking={false} />);
    expect(screen.getByText("Extracting")).toBeInTheDocument();
    expect(screen.getByText(/1 agent working/)).toBeInTheDocument();
  });

  it("shows only how long its agents ran once every stage is done and the run is in review", () => {
    render(<RunState run={runDetail({ status: "in_review", stages: [stage("extract", "done"), stage("notes", "done")] })} events={[]} asking={false} />);
    expect(screen.queryByText("In review")).toBeNull();
    expect(screen.getByText("20:00")).toBeInTheDocument();
    expect(screen.getByText(/Run time/)).toBeInTheDocument();
  });

  it("says which agent failed when the run is in review but the notes agent failed", () => {
    render(<RunState run={runDetail({ status: "in_review", stages: [stage("extract", "done"), stage("notes", "failed")] })} events={[]} asking={false} />);
    expect(screen.getByText("Failed")).toBeInTheDocument();
    expect(screen.getByText("The notes agent failed")).toBeInTheDocument();
    expect(screen.queryByText("In review")).toBeNull();
  });

  it("says the run waits for a person when an agent asked", () => {
    render(<RunState run={runDetail({ status: "needs_answer" })} events={[]} asking />);
    expect(screen.getByText("Review required")).toBeInTheDocument();
  });

  it("highlights a selected template total that the report prints as a plain line (Codex review)", () => {
    const statement: Statement = { ...sofp, rows: sofp.rows.map((r) => (r.concept_uuid === "cash" ? { ...r, kind: "total" as const } : r)) };
    grid(statement, { selection: { kind: "cell", statement: "SOFP", concept_uuid: "cash", period: "CY", entity_scope: "Company", figure_id: 7 } });
    expect(screen.getByRole("button", { name: "Cash and bank balances, This year" })).toHaveAttribute("aria-pressed", "true");
  });

  it("draws the final total's double rule in As printed only, not in Template view (owner, 7 December 2026)", () => {
    const { container, unmount } = grid(sofp);
    expect(container.querySelectorAll("tr.final")).toHaveLength(1);
    unmount();
    const template = grid({ ...sofp, order: "template" }, { order: "template" });
    expect(template.container.querySelectorAll("tr.final")).toHaveLength(0);
  });
});
