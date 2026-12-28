import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Note, RunDetail } from "../../api";
import { NavSlot } from "../../components/AppShell";
import { admin, mockFetch, pickOption, choicesOf } from "../../test-utils";
import { needs, report, round, runDetail, sofp } from "./fixtures";
import { allNotes, contingent, corp, heading, instruments, noteFields, noteReports, related1, revenue, reviewOf, summary } from "./noteFixtures";
import { RunPage } from "./RunPage";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

type Over = { detail?: Partial<RunDetail>; notes?: Note[]; extra?: Record<string, unknown>; house?: Parameters<typeof reviewOf>[1] };

// The server's notes as they now are: changes answered by `answer` and `echoLook` are kept here, so
// the note and its review text read back as changed.
let live = new Map<number, Note>();
let house: Parameters<typeof reviewOf>[1] = {};

/** The server's answer to a change: the note with a new revision, kept so later reads see it. */
const answer = (n: Note) => {
  const next = { ...n, revision: (live.get(n.id)?.revision ?? n.revision) + 1 };
  live.set(n.id, next);
  return { body: { note: next } };
};

function routes({ detail = {}, notes = allNotes, extra = {}, house: style = {} }: Over = {}) {
  live = new Map(notes.map((n) => [n.id, n]));
  house = style;
  const byId: Record<string, unknown> = {};
  for (const n of notes) {
    byId[`GET /api/runs/1/notes/${n.id}`] = () => ({ body: { note: live.get(n.id) } });
    byId[`GET /api/runs/1/notes/${n.id}/review`] = () => ({ body: { review: reviewOf(live.get(n.id)!, house) } });
  }
  return {
    "GET /api/runs/1": { body: { run: runDetail(detail) } },
    "GET /api/runs/1/statements/SOFP": { body: sofp },
    "GET /api/runs/1/checks": { body: { checks: [] } },
    "GET /api/runs/1/needs-you": { body: needs },
    "GET /api/runs/1/comments": { body: { comments: [] } },
    "GET /api/runs/1/rounds": { body: { rounds: [], accept_all: { round_id: null, comment_ids: [] } } },
    "GET /api/runs/1/rounds/2": { body: { round: round(), report } },
    "GET /api/runs/1/events": { body: { events: [], last_id: 0, has_more: false } },
    "GET /api/runs/1/question": { body: { question: null } },
    "GET /api/runs/1/questions": { body: { questions: [] } },
    "GET /api/runs/1/notes": { body: { notes: notes.map(summary) } },
    "GET /api/runs/1/notes/fields": { body: { fields: noteFields } },
    "GET /api/runs/1/notes/reports": { body: { reports: noteReports } },
    ...byId,
    ...extra,
  } as Parameters<typeof mockFetch>[0];
}

const posts = (fetch: ReturnType<typeof mockFetch>, path: string) =>
  fetch.mock.calls.filter(([url, init]) => init?.method === "POST" && String(url) === path).map(([, init]) => (init?.body ? JSON.parse(String(init.body)) : null));

function show(over: Over = {}) {
  const fetch = mockFetch(routes(over));
  const slot = document.createElement("nav");
  document.body.appendChild(slot);
  render(
    <NavSlot.Provider value={slot}>
      <RunPage runId={1} user={admin} />
    </NavSlot.Provider>,
  );
  return { fetch, nav: within(slot) };
}

async function openNote(nav: ReturnType<typeof within>, template: string, note?: string) {
  fireEvent.click(await nav.findByRole("button", { name: new RegExp(`^${template}`) }));
  if (note) fireEvent.click(await nav.findByRole("button", { name: new RegExp(`^${note}`) }));
}

/** The server's answer to a look change: the note, and the history row it wrote (900 plus the new revision). */
const echoLook = (n: Note) => (init: RequestInit | undefined) => {
  const out = answer({ ...(live.get(n.id) ?? n), blocks: JSON.parse(String(init?.body)).blocks });
  return { body: { ...out.body, history_id: 900 + out.body.note.revision } };
};
const reply = (n: Note) => () => answer(n);

describe("Notes screen", () => {
  it("lists notes by template with counts, and opens a note on the page", async () => {
    const { nav } = show();
    expect(await nav.findByRole("button", { name: /^List of notes\s*2$/ })).toBeInTheDocument();
    await openNote(nav, "List of notes", "Revenue");
    expect(await screen.findByText("17. Revenue")).toBeInTheDocument();
    // Orange is kept for "Review required": a note's flag is a grey label.
    expect(screen.getByText("Check formatting").closest("[data-kind]")).toHaveAttribute("data-kind", "neutral");
    expect(nav.getByRole("button", { name: /^Not placed/ })).toBeInTheDocument();
  });

  it("sends a look change for the chosen scope and redraws the note", async () => {
    const { fetch, nav } = show({ extra: { "POST /api/runs/1/notes/2/look": echoLook(revenue) } });
    await openNote(nav, "List of notes", "Revenue");
    fireEvent.click(await screen.findByText("11,930,400"));
    fireEvent.click(screen.getByRole("radio", { name: "Row" }));
    expect(screen.getByRole("heading", { name: "Row: Sale of hardware" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Bold" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/look")).toHaveLength(1));
    const sent = posts(fetch, "/api/runs/1/notes/2/look")[0].blocks;
    expect(sent[2].rows[1].cells.map((c: { look: { bold: boolean } }) => c.look.bold)).toEqual([true, true, true]);
    expect(sent[2].rows[2].cells[0].look.bold).toBe(false);
    // The page redraws from the server's new review text.
    await waitFor(() => expect(screen.getByText("Sale of hardware").tagName).toBe("STRONG"));
    expect(screen.getByRole("button", { name: "Bold" })).toHaveAttribute("aria-pressed", "true");
  });

  it("undoes the person's own look change with the button and with Cmd+Z", async () => {
    const { fetch, nav } = show({
      extra: { "POST /api/runs/1/notes/2/look": echoLook(revenue), "POST /api/runs/1/notes/2/undo": reply(revenue) },
    });
    await openNote(nav, "List of notes", "Revenue");
    expect(await screen.findByRole("button", { name: "Undo" })).toHaveAttribute("aria-disabled", "true");
    fireEvent.click(screen.getByText("17. Revenue"));
    fireEvent.click(screen.getByRole("button", { name: "Underline" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).not.toHaveAttribute("aria-disabled"));
    fireEvent.click(screen.getByRole("button", { name: "Underline" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/look")).toHaveLength(2));
    fireEvent.keyDown(window, { key: "z", metaKey: true });
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/undo")).toEqual([{ history_id: 900 + revenue.revision + 2 }]));
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/undo")).toHaveLength(2));
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).toHaveAttribute("aria-disabled", "true"));
  });

  it("sets bold with Ctrl+B on the selected block, and says pressed only for buttons that stay on or off", async () => {
    const { fetch, nav } = show({ extra: { "POST /api/runs/1/notes/2/look": echoLook(revenue) } });
    await openNote(nav, "List of notes", "Revenue");
    const toolbar = await screen.findByRole("toolbar", { name: "Format" });
    // One Tab stop for the whole toolbar: the browser moves along it with the arrow keys.
    expect(toolbar).toHaveAttribute("focusgroup", "toolbar wrap");
    expect(within(toolbar).getByRole("button", { name: "Increase indent" })).not.toHaveAttribute("aria-pressed");
    expect(within(toolbar).getByRole("button", { name: "Undo" })).not.toHaveAttribute("aria-pressed");
    expect(within(toolbar).getByRole("button", { name: "Bold" })).toHaveAttribute("aria-pressed", "false");
    const figure = screen.getByText("11,930,400");
    fireEvent.click(figure);
    fireEvent.keyDown(figure, { key: "b", ctrlKey: true });
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/look")).toHaveLength(1));
    await waitFor(() => expect(within(toolbar).getByRole("button", { name: "Bold" })).toHaveAttribute("aria-pressed", "true"));
  });

  it("keeps an undo for each of two quick changes, so both can be taken back", async () => {
    const { fetch, nav } = show({ extra: { "POST /api/runs/1/notes/2/look": echoLook(revenue), "POST /api/runs/1/notes/2/undo": reply(revenue) } });
    await openNote(nav, "List of notes", "Revenue");
    fireEvent.click(await screen.findByText("11,930,400"));
    fireEvent.click(screen.getByRole("button", { name: "Bold" }));
    fireEvent.click(screen.getByRole("button", { name: "Italic" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/look")).toHaveLength(2));
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).not.toHaveAttribute("aria-disabled"));
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/undo")).toHaveLength(1));
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).not.toHaveAttribute("aria-disabled"));
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/undo")).toHaveLength(2));
    const [first, second] = posts(fetch, "/api/runs/1/notes/2/undo").map((b) => b.history_id);
    expect(first).toBeGreaterThan(second);
  });

  it("builds a change made during an undo on the undo's result, so the undone style stays undone", async () => {
    const { fetch, nav } = show({ extra: { "POST /api/runs/1/notes/2/look": echoLook(revenue), "POST /api/runs/1/notes/2/undo": reply(revenue) } });
    await openNote(nav, "List of notes", "Revenue");
    fireEvent.click(await screen.findByText("11,930,400"));
    fireEvent.click(screen.getByRole("button", { name: "Bold" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).not.toHaveAttribute("aria-disabled"));
    // Undo the bold, and set italic before the undo has come back.
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    fireEvent.click(screen.getByRole("button", { name: "Italic" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/look")).toHaveLength(2));
    const bolds = (blocks: unknown) => (JSON.stringify(blocks).match(/"bold":true/g) ?? []).length;
    expect(bolds(posts(fetch, "/api/runs/1/notes/2/look")[1].blocks)).toBe(bolds(revenue.blocks));
  });

  it("draws the server's review text, with the house style's double line", async () => {
    const cell = () => screen.getByText("18,642,300").closest("td") as HTMLElement;
    const first = show();
    await openNote(first.nav, "List of notes", "Revenue");
    await screen.findByText("18,642,300");
    expect(cell().getAttribute("style")).toContain("border-bottom: 2.5px solid");
    fireEvent.click(cell());
    expect(screen.getByText("Double underline shown as thick border")).toBeInTheDocument();
    cleanup();
    const second = show({ house: { double: "single_bottom_border" } });
    await openNote(second.nav, "List of notes", "Revenue");
    await screen.findByText("18,642,300");
    expect(cell().getAttribute("style")).toContain("border-bottom: 0.75px solid");
    fireEvent.click(cell());
    expect(screen.getByText("Double underline shown as single border")).toBeInTheDocument();
  });

  it("draws no styling at all when the field fits mTool only without it", async () => {
    const { nav } = show({ house: { tier: "flat" } });
    await openNote(nav, "List of notes", "Revenue");
    const total = (await screen.findByText("18,642,300")).closest("table") as HTMLElement;
    expect(total.querySelectorAll("[style]")).toHaveLength(0);
  });

  it("selects a block, a cell, a row and a column on the review text", async () => {
    const { nav } = show();
    await openNote(nav, "List of notes", "Revenue");
    const heading = (await screen.findByText("17. Revenue")).closest("[role=button]") as HTMLElement;
    fireEvent.click(heading);
    expect(heading).toHaveAttribute("aria-pressed", "true");
    expect(heading).toHaveClass("hit");
    const hits = () => Array.from(document.querySelectorAll("td.hit")).map((c) => c.textContent);
    fireEvent.click(screen.getByText("10,412,900"));
    expect(heading).not.toHaveClass("hit");
    expect(hits()).toEqual(["10,412,900"]);
    fireEvent.click(screen.getByRole("radio", { name: "Row" }));
    expect(hits()).toEqual(["Sale of hardware", "11,930,400", "10,412,900"]);
    fireEvent.click(screen.getByRole("radio", { name: "Column" }));
    expect(hits()).toEqual(["2024", "10,412,900", "5,792,900", "16,205,800"]);
    // A look the agent was not sure of is marked on its cell.
    expect(screen.getByText("6,711,900").closest("td")).toHaveClass("ns");
    fireEvent.keyDown(screen.getByText("6,711,900").closest("td")!, { key: "Enter" });
    expect(hits()).toEqual(["2025", "11,930,400", "6,711,900", "18,642,300"]);
  });

  it("never undoes a field change or Confirm: undo takes back only the person's own look changes", async () => {
    const { fetch, nav } = show({
      extra: {
        "POST /api/runs/1/notes/2/look": echoLook(revenue),
        "POST /api/runs/1/notes/2/confirm": () => answer({ ...live.get(2)!, format_state: "fine" }),
        "POST /api/runs/1/notes/2/field": () => answer({ ...live.get(2)!, field: { node_uuid: "f-other", label: "Disclosure of other notes" } }),
      },
    });
    await openNote(nav, "List of notes", "Revenue");
    fireEvent.click(await screen.findByText("17. Revenue"));
    fireEvent.click(screen.getByRole("button", { name: "Underline" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).not.toHaveAttribute("aria-disabled"));
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/confirm")).toHaveLength(1));
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).toHaveAttribute("aria-disabled", "true"));
    fireEvent.keyDown(window, { key: "z", ctrlKey: true });
    // A new look change can be undone again; a field change after it ends that.
    fireEvent.click(screen.getByRole("button", { name: "Underline" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).not.toHaveAttribute("aria-disabled"));
    pickOption(screen.getByRole("combobox", { name: "Field" }), "f-other");
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/field")).toHaveLength(1));
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).toHaveAttribute("aria-disabled", "true"));
    fireEvent.keyDown(window, { key: "z", metaKey: true });
    expect(posts(fetch, "/api/runs/1/notes/2/undo")).toEqual([]);
  });

  it("moves a note to another field, or out of every field", async () => {
    const { fetch, nav } = show({ extra: { "POST /api/runs/1/notes/2/field": reply({ ...revenue, field: null, template_id: null }) } });
    await openNote(nav, "List of notes", "Revenue");
    const field = await screen.findByRole("combobox", { name: "Field" });
    expect(choicesOf(field).find((o) => /Significant accounting policies/.test(o.label))?.disabled).toBe(true);
    pickOption(field, "f-other");
    pickOption(field, "");
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/field")).toEqual([{ node_uuid: "f-other" }, { node_uuid: null }]));
  });

  it("confirms a note that needs checking", async () => {
    const { fetch, nav } = show({ extra: { "POST /api/runs/1/notes/2/confirm": reply({ ...revenue, format_state: "fine" }) } });
    await openNote(nav, "List of notes", "Revenue");
    fireEvent.click(await screen.findByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/confirm")).toHaveLength(1));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull());
  });

  it("keeps Copy for mTool off for a field that is too long or a note not placed, and copies otherwise", async () => {
    const { nav } = show({ extra: { "GET /api/runs/1/notes/2/prepared": { body: { prepared: { node_uuid: "f-rev", revision: `r${revenue.revision}`, html: "<p>17. Revenue</p>", tier: "full", chars: 18, limit: 32767 } } } } });
    await openNote(nav, "List of notes", "Financial instruments");
    expect(await screen.findByText(instruments.blocks[0].kind === "heading" ? instruments.blocks[0].text : "")).toBeInTheDocument();
    expect(screen.getByText("Too long for mTool").closest("[data-kind]")).toHaveAttribute("data-kind", "failure");
    expect(screen.getByRole("button", { name: "Copy for mTool" })).toHaveAttribute("aria-disabled", "true");
    await openNote(nav, "Not placed");
    expect(await screen.findByText("24. Contingent liabilities")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy for mTool" })).toHaveAttribute("aria-disabled", "true");
    await openNote(nav, "List of notes", "Revenue");
    await screen.findByText("17. Revenue");
    document.execCommand = vi.fn(() => true);
    fireEvent.click(screen.getByRole("button", { name: "Copy for mTool" }));
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("shows a skeleton while notes are being placed", async () => {
    const working = { stages: [{ name: "notes", status: "working", started_at: null, finished_at: null, error: null }] };
    const first = show({ detail: { status: "extracting", ...working } });
    await openNote(first.nav, "List of notes");
    await waitFor(() => expect(screen.getByRole("status", { name: "Notes are being placed" })).toBeInTheDocument());
    expect(screen.getByRole("button", { name: "Copy for mTool" })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("button", { name: "Bold" })).toHaveAttribute("aria-disabled", "true");
  });

  it("says when a template has no notes", async () => {
    const second = show({ notes: [contingent] });
    await openNote(second.nav, "Issued capital");
    expect(await screen.findByText("The agents found no notes for this sheet.")).toBeInTheDocument();
  });

  it("switches between the parts of a split note, and shows its figures", async () => {
    const { nav } = show();
    await openNote(nav, "Related parties", "Related parties, part 1");
    expect(await screen.findByText("22. Related parties")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Figures" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Advance to a director, 2025" })).toHaveTextContent("42,000");
    fireEvent.click(screen.getByRole("radio", { name: "Part 2" }));
    expect(await screen.findByText("(b) Compensation of key management personnel")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Part 2" })).toHaveAttribute("aria-checked", "true");
  });

  it("shows a gap, a missing field, and Keep on a not sure look", async () => {
    const { fetch, nav } = show({ extra: { "POST /api/runs/1/notes/2/look": echoLook(revenue) } });
    await openNote(nav, "List of notes", "Trade receivables");
    fireEvent.click(await screen.findByText("Page 24 ends here"));
    expect(screen.getByRole("heading", { name: "Gap in source" })).toBeInTheDocument();
    await openNote(nav, "Accounting policies");
    expect(await screen.findByText("No note in the report fills this field.")).toBeInTheDocument();
    expect(screen.getByText("Missing")).toBeInTheDocument();
    await openNote(nav, "List of notes", "Revenue");
    const row = (await screen.findByText("Paragraph, alignment")).closest(".gl") as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: "Keep" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/look")[0].blocks[1].look.unsure).toEqual([]));
  });

  it("comments on part of a note with its block and scope", async () => {
    const { fetch, nav } = show({ extra: { "POST /api/runs/1/comments": { body: { comment: {} } } } });
    await openNote(nav, "List of notes", "Revenue");
    fireEvent.click(await screen.findByText("2025"));
    fireEvent.click(screen.getByRole("radio", { name: "Column" }));
    fireEvent.click(screen.getByRole("button", { name: "Columns misaligned" }));
    fireEvent.click(screen.getByRole("button", { name: "Add comment" }));
    await waitFor(() =>
      expect(posts(fetch, "/api/runs/1/comments")).toEqual([{ target: { kind: "note", note_id: 2, note_part: { block: "p27b2", scope: "column", row: null, column: 1 } }, text: "Columns misaligned" }]),
    );
    fireEvent.click(screen.getByRole("button", { name: "Redo from source" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/comments")[1]).toEqual({ target: { kind: "note", note_id: 2, note_part: null }, text: "Redo from source" }));
  });

  it("picks among many parts from a dropdown, and keeps the field and Copy in the header", async () => {
    const parts = Array.from({ length: 8 }, (_, i) => ({ ...related1, id: 40 + i, part: i + 1, parts: 8, figures: null, blocks: [heading(30, i, `Part ${i + 1} of the note`)] }));
    const { nav } = show({ notes: [corp, ...parts] });
    await openNote(nav, "Related parties", "Related parties, part 1");
    const pick = await screen.findByRole("combobox", { name: "Part" });
    expect(screen.queryByRole("radio", { name: "Part 1" })).toBeNull();
    expect(choicesOf(pick).map((o) => o.label)).toContain("Part 8 of 8");
    expect(screen.getByRole("combobox", { name: "Field" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy for mTool" })).toBeInTheDocument();
    pickOption(pick, "44");
    expect(await screen.findByText("Part 5 of the note")).toBeInTheDocument();
    // Each part's link names its part in full to a screen reader; a cut-short name shows in a hint (browser only).
    expect(nav.getByRole("button", { name: /^Related parties, part 5/ })).toBeInTheDocument();
  });

  it("asks a person to check a note placed with doubt, counts it, and Confirm settles it", async () => {
    const unsure = { ...corp, certainty: "unsure" as const, certainty_reason: "The note reads like a basis of preparation note." };
    const { fetch, nav } = show({ notes: [unsure, revenue], extra: { "POST /api/runs/1/notes/1/confirm": () => answer({ ...unsure, certainty: "sure" }) } });
    expect(await nav.findByRole("button", { name: /^Corporate information\s*1$/ })).toBeInTheDocument();
    await openNote(nav, "Corporate information");
    expect((await screen.findByText("Check note")).closest("[data-kind]")).toHaveAttribute("data-kind", "neutral");
    expect(screen.getByText("The note reads like a basis of preparation note.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/1/confirm")).toHaveLength(1));
    await waitFor(() => expect(screen.queryByText("Check note")).toBeNull());
  });

  it("sends one look change at a time, and undoes by the history row the server names", async () => {
    const { fetch, nav } = show({ extra: { "POST /api/runs/1/notes/2/look": echoLook(revenue), "POST /api/runs/1/notes/2/undo": reply(revenue) } });
    await openNote(nav, "List of notes", "Revenue");
    fireEvent.click(await screen.findByText("11,930,400"));
    fireEvent.click(screen.getByRole("button", { name: "Bold" }));
    // The toolbar stays usable while the first change is on its way, and the keyboard stays where it was.
    // A quick second change waits its turn: it is sent after the first, never raced and never dropped.
    expect(screen.getByRole("button", { name: "Italic" })).not.toHaveAttribute("aria-disabled");
    fireEvent.click(screen.getByRole("button", { name: "Italic" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/look")).toHaveLength(2));
    const [first, second] = posts(fetch, "/api/runs/1/notes/2/look");
    expect(JSON.stringify(second.blocks)).not.toEqual(JSON.stringify(first.blocks));
    await waitFor(() => expect(screen.getByRole("button", { name: "Undo" })).not.toHaveAttribute("aria-disabled"));
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/undo")).toEqual([{ history_id: 900 + revenue.revision + 2 }]));
    expect(fetch.mock.calls.some(([url]) => String(url).endsWith("/history"))).toBe(false);
  });

  it("gives no undo for a look change whose history row the server does not name", async () => {
    const { fetch, nav } = show({ extra: { "POST /api/runs/1/notes/2/look": (init: RequestInit | undefined) => answer({ ...live.get(2)!, blocks: JSON.parse(String(init?.body)).blocks }) } });
    await openNote(nav, "List of notes", "Revenue");
    fireEvent.click(await screen.findByText("11,930,400"));
    fireEvent.click(screen.getByRole("button", { name: "Bold" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/2/look")).toHaveLength(1));
    await waitFor(() => expect(screen.getByRole("button", { name: "Bold" })).not.toHaveAttribute("aria-disabled"));
    expect(screen.getByRole("button", { name: "Undo" })).toHaveAttribute("aria-disabled", "true");
  });

  it("says so when the notes cannot be read, rather than showing no notes", async () => {
    show({ extra: { "GET /api/runs/1/notes": { status: 500, body: { detail: "The notes could not be read." } } } });
    expect(await screen.findByText("The notes could not be read.")).toBeInTheDocument();
  });

  it("copies only the text on screen: a newer field text is drawn first", async () => {
    const reviews = () => fetch.mock.calls.filter(([url]) => String(url) === "/api/runs/1/notes/2/review").length;
    const { fetch, nav } = show({ extra: { "GET /api/runs/1/notes/2/prepared": { body: { prepared: { node_uuid: "f-rev", revision: "r99", html: "<p>17. Revenue</p>", tier: "full", chars: 18, limit: 32767 } } } } });
    await openNote(nav, "List of notes", "Revenue");
    await screen.findByText("17. Revenue");
    const before = reviews();
    document.execCommand = vi.fn(() => true);
    fireEvent.click(screen.getByRole("button", { name: "Copy for mTool" }));
    expect(await screen.findByText(/The field changed since it was drawn/)).toBeInTheDocument();
    expect(document.execCommand).not.toHaveBeenCalled();
    expect(reviews()).toBe(before + 1);
  });

  it("opens the notes from a Needs you item on the notes as a whole", async () => {
    const whole = { items: [{ kind: "agent_comment" as const, title: "The notes", message: "Notes 3 and 4 are missing from the PDF.", statement: "NOTES" as const }], passed: 0 };
    show({ extra: { "GET /api/runs/1/needs-you": { body: whole } } });
    fireEvent.click(await screen.findByRole("button", { name: /^The notes/ }));
    expect(await screen.findByRole("heading", { name: "Corporate information", level: 2 })).toBeInTheDocument();
  });

  it("opens a note that is in no field on what it is, its pages and Confirm, with nothing that cannot work", async () => {
    const nowhere = { ...noteReports[0], id: 40, note_id: null, note_number: "12", pages: [26], after_block: null, reason: "This note is in no field." };
    const item = { items: [{ kind: "unplaced_note" as const, title: "Note 12", message: nowhere.reason, report_id: 40 }], passed: 0 };
    const { fetch } = show({ extra: {
      "GET /api/runs/1/needs-you": { body: item }, "GET /api/runs/1/notes/reports": { body: { reports: [...noteReports, nowhere] } },
      "POST /api/runs/1/notes/reports/40/leave-empty": { body: { report: { ...nowhere, status: "settled", settled_by: "a@example.com" } } } } });
    fireEvent.click(await screen.findByRole("button", { name: /^Note 12/ }));
    expect(await screen.findByRole("heading", { name: "Note 12", level: 2 })).toBeInTheDocument();
    expect(screen.getByText("No field holds this text.")).toBeInTheDocument();
    expect(screen.queryByRole("combobox", { name: "Place" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Leave empty" })).toBeNull();
    expect(document.querySelector(".pages")!.children).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/notes/reports/40/leave-empty")).toHaveLength(1));
  });

  it("comments on a missing field from its panel", async () => {
    const { fetch, nav } = show({ extra: { "POST /api/runs/1/comments": { body: { comment: {} } } } });
    await openNote(nav, "Accounting policies");
    expect(await screen.findByText("No note in the report fills this field.")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Note 2.4 covers the judgements." } });
    fireEvent.click(screen.getByRole("button", { name: "Add comment" }));
    await waitFor(() => expect(posts(fetch, "/api/runs/1/comments")).toEqual([{ target: { kind: "statement", statement: "NOTES", report_id: 32 }, text: "Note 2.4 covers the judgements." }]));
  });
});

describe("noteFigureLabel", () => {
  it("names a figure by its printed words, and by its field where two rows print the same words", async () => {
    const { noteFigureLabel } = await import("./NoteWork");
    const row = (label: string, printed: string) => ({ label, printed_label: printed }) as unknown as import("../../api").StatementRow;
    const shares = row("Number of shares issued, Ordinary shares", "Issued and paid-up ordinary shares");
    const amount = row("Amount of shares outstanding, Ordinary shares", "Issued and paid-up ordinary shares");
    const advance = row("Amounts due from directors", "Advance to a director");
    const rows = [shares, amount, advance];
    expect(rows.map((r) => noteFigureLabel(rows, r))).toEqual([
      "Number of shares issued, Ordinary shares", "Amount of shares outstanding, Ordinary shares", "Advance to a director"]);
  });
});
