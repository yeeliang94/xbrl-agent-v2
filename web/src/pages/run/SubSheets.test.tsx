import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Cell, NeedsYou, Statement, StatementRow } from "../../api";
import { NavSlot } from "../../components/AppShell";
import { admin, mockFetch } from "../../test-utils";
import { runDetail, sofp } from "./fixtures";
import { RunPage } from "./RunPage";
import { sheetsNavOf } from "./sheets";

afterEach(() => vi.unstubAllGlobals());

const FACE = "SOFP-CuNonCu";
const SUB = "SOFP-Sub-CuNonCu";
const cell = (concept_uuid: string, figure_id: number | null, value: number | null, over: Partial<Cell> = {}): Cell => ({
  figure_id, concept_uuid, value, printed: value, stated: null, certainty: "sure", reason: "", edited: false,
  origin: figure_id ? "agent" : null, writable: true, agent_writable: true, lines_sum: null, ...over,
});
// One figure per field: the face line and the sub-sheet total it shows are the same figure.
const IDS = ["ppe", "re", "land", "veh"];
const row = (sheet: string, label: string, concept_uuid: string, cy: number | null, over: Partial<StatementRow> = {}): StatementRow => ({
  kind: "line", label, field_label: label, printed_label: label, concept_uuid, sheet, row: 1, page: 7, print_order: 1, status: null,
  certainty: "sure", reason: "", edited: false, cells: { "Company:CY": cell(concept_uuid, cy ? IDS.indexOf(concept_uuid) + 1 : null, cy), "Company:PY": cell(concept_uuid, null, null) }, ...over,
});

// The face shows property, plant and equipment as the sub-sheet's total; retained earnings is typed on the face.
const sheets = [
  { name: FACE, title: "Statement of financial position", concepts: ["ppe", "re"] },
  { name: SUB, title: "Sub-classification of assets, liabilities and equity", concepts: ["ppe", "land", "veh"] },
];
const template: Statement = {
  ...sofp, order: "template", sheets,
  rows: [
    row(FACE, "Property, plant and equipment", "ppe", 4812300, { kind: "total" }),
    row(FACE, "Retained earnings", "re", 4618350),
    row(SUB, "Freehold land", "land", 1200000),
    row(SUB, "Motor vehicles", "veh", 286400, { status: "unsure", certainty: "unsure", reason: "Two cars may be leased." }),
    row(SUB, "Total property, plant and equipment", "ppe", 4812300, { kind: "total" }),
  ],
};
const printed: Statement = { ...sofp, sheets, rows: [row(FACE, "Property, plant and equipment", "ppe", 4812300), row(FACE, "Retained earnings", "re", 4618350)] };
const needs: NeedsYou = {
  items: [
    { kind: "unsure", title: "Retained earnings, this year", message: "Check the dividend.", statement: "SOFP", concept_uuid: "re", period: "CY", entity_scope: "Company", figure_id: 2 },
    { kind: "unsure", title: "Motor vehicles, this year", message: "Two cars may be leased.", statement: "SOFP", concept_uuid: "veh", period: "CY", entity_scope: "Company", figure_id: 4 },
  ],
  passed: 10,
};

function setUp(over: { template?: Statement } = {}) {
  const fetch = mockFetch({
    "GET /api/runs/1": { body: { run: runDetail({ status: "in_review" }) } },
    "GET /api/runs/1/statements/SOFP": { body: printed },
    "GET /api/runs/1/statements/SOFP?order=template": { body: over.template ?? template },
    "GET /api/runs/1/checks": { body: { checks: [] } },
    "GET /api/runs/1/needs-you": { body: needs },
    "GET /api/runs/1/comments": { body: { comments: [] } },
    "GET /api/runs/1/rounds": { body: { rounds: [], accept_all: { round_id: null, comment_ids: [] } } },
    "GET /api/runs/1/events": { body: { events: [], last_id: 0, has_more: false } },
    "GET /api/runs/1/question": { body: { question: null } },
    "GET /api/runs/1/questions": { body: { questions: [] } },
    "GET /api/runs/1/notes": { body: { notes: [] } },
    "GET /api/runs/1/notes/fields": { body: { fields: [] } },
    "GET /api/runs/1/notes/reports": { body: { reports: [] } },
  });
  const slot = document.createElement("nav");
  document.body.appendChild(slot);
  render(
    <NavSlot.Provider value={slot}>
      <RunPage runId={1} user={admin} />
    </NavSlot.Provider>,
  );
  return { fetch, slot };
}

describe("A statement's sub-sheet", () => {
  it("is listed under its open statement, each sheet with what is for review on it", async () => {
    const { slot } = setUp();
    const main = await within(slot).findByRole("button", { name: /^Main sheet/ });
    expect(main).toHaveAttribute("aria-current", "page");
    expect(main).toHaveTextContent("1");
    expect(within(slot).getByRole("button", { name: /^Sub-sheet/ })).toHaveTextContent("1");
    expect(within(slot).getByRole("button", { name: /^Financial position/ })).toHaveAttribute("aria-expanded", "true");
    slot.remove();
  });

  it("shows its own rows in template order under its own title, with no As printed", async () => {
    const { fetch, slot } = setUp();
    fireEvent.click(await within(slot).findByRole("button", { name: /^Sub-sheet/ }));
    expect(await screen.findByRole("heading", { name: "Sub-classification of assets, liabilities and equity" })).toBeInTheDocument();
    expect(fetch.mock.calls.some(([u]) => String(u) === "/api/runs/1/statements/SOFP?order=template")).toBe(true);
    expect(screen.getByRole("button", { name: "Freehold land" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retained earnings" })).not.toBeInTheDocument();
    expect(screen.queryByRole("radio", { name: "As printed" })).not.toBeInTheDocument();
    expect(window.location.hash).toBe("#/runs/1/SOFP/2");
    // Back on the main sheet, the template order shows the face's own rows only.
    fireEvent.click(within(slot).getByRole("button", { name: /^Main sheet/ }));
    fireEvent.click(await screen.findByRole("radio", { name: "Template" }));
    expect(await screen.findByRole("button", { name: "Retained earnings" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Freehold land" })).not.toBeInTheDocument();
    slot.remove();
  });

  it("links a face line to the sub-sheet total it shows, keeping the figure selected", async () => {
    const { slot } = setUp();
    fireEvent.click(await screen.findByRole("button", { name: "Property, plant and equipment, This year" }));
    fireEvent.click(await screen.findByRole("button", { name: "Sub-sheet" }));
    expect(await screen.findByRole("button", { name: "Total property, plant and equipment, This year" })).toHaveAttribute("aria-pressed", "true");
    expect(within(slot).getByRole("button", { name: /^Sub-sheet/ })).toHaveAttribute("aria-current", "page");
    // A line typed on the face only has no other sheet.
    fireEvent.click(within(slot).getByRole("button", { name: /^Main sheet/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Retained earnings, This year" }));
    expect(screen.queryByText("Also on")).not.toBeInTheDocument();
    slot.remove();
  });

  it("opens an item for review that is on the sub-sheet only on the sub-sheet", async () => {
    const { slot } = setUp();
    fireEvent.click(await screen.findByText("Motor vehicles, this year"));
    await waitFor(() => expect(within(slot).getByRole("button", { name: /^Sub-sheet/ })).toHaveAttribute("aria-current", "page"));
    expect(await screen.findByRole("button", { name: "Motor vehicles, This year" })).toHaveAttribute("aria-pressed", "true");
    slot.remove();
  });

  it("says when mTool will show 0 for a total whose lines are empty, and why", async () => {
    const empty = (r: StatementRow): StatementRow => ({ ...r, status: "no_lines", cells: { ...r.cells, "Company:CY": { ...r.cells["Company:CY"], no_lines: true } } });
    const flagged = { ...template, rows: template.rows.map((r) => (r.concept_uuid === "ppe" ? empty(r) : r)) };
    const { slot } = setUp({ template: flagged });
    fireEvent.click(await within(slot).findByRole("button", { name: /^Sub-sheet/ }));
    const total = await screen.findByRole("button", { name: "Total property, plant and equipment, This year" });
    expect(total.closest("tr")).toHaveTextContent("Lines empty");
    fireEvent.click(total);
    expect(await screen.findByText(/so mTool will show 0/)).toBeInTheDocument();
    slot.remove();
  });

  it("keeps For review open while the arrow keys step onto an item on the other sheet, and back", async () => {
    const { slot } = setUp();
    await screen.findByRole("button", { name: "Retained earnings, This year" });
    const first = (await screen.findByText("Retained earnings, this year")).closest("button")!;
    first.focus();
    fireEvent.keyDown(first, { key: "ArrowDown" });
    expect(await screen.findByRole("button", { name: "Motor vehicles, This year" })).toHaveAttribute("aria-pressed", "true");
    expect(within(slot).getByRole("button", { name: /^Sub-sheet/ })).toHaveAttribute("aria-current", "page");
    const tabFor = screen.getByRole("tab", { name: /^For review/ });
    expect(tabFor).toHaveAttribute("aria-selected", "true");
    const second = screen.getByText("Motor vehicles, this year").closest("button")!;
    expect(second).toHaveFocus();
    fireEvent.keyDown(second, { key: "ArrowUp" });
    expect(await screen.findByRole("button", { name: "Retained earnings, This year" })).toHaveAttribute("aria-pressed", "true");
    expect(within(slot).getByRole("button", { name: /^Main sheet/ })).toHaveAttribute("aria-current", "page");
    expect(tabFor).toHaveAttribute("aria-selected", "true");
    slot.remove();
  });
});

describe("Sub-sheet counts", () => {
  it("counts each line of an alike group on its sheet, as the statement's own count does (Greptile review)", () => {
    const alike = {
      kind: "alike" as const, title: "Check the field of 2 lines", message: "", count: 2,
      lines: [
        { figure_id: 3, figure_ids: [3], printed_label: "Land", field_label: "Freehold land", reason: "", revisions: {}, statement: "SOFP" as const, concept_uuid: "land", period: "CY" as const, entity_scope: "Company" as const },
        { figure_id: 2, figure_ids: [2], printed_label: "Accumulated profits", field_label: "Retained earnings", reason: "", revisions: {}, statement: "SOFP" as const, concept_uuid: "re", period: "CY" as const, entity_scope: "Company" as const },
      ],
    };
    const nav = sheetsNavOf(template, [alike], [], 0, () => {});
    expect(nav?.sheets.map((s) => s.count)).toEqual([1, 1]);
  });
});
