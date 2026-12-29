import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DocumentMap, ReadProgress, RunDocument, SuggestedSetup } from "../../api";
import { mockFetch, run, type Reply, pickOption, valueOf, choicesOf } from "../../test-utils";
import { SetupPage } from "./SetupPage";

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

const document: RunDocument = {
  filename: "Doc 4.pdf", sha256: "x", size_bytes: 10, page_count: 37, scanned_pages: 37,
  uploaded_by: "aina@firm.my", uploaded_at: "2026-11-18T09:00:00Z", pages: [],
};

const progress = (over: Partial<ReadProgress> = {}): ReadProgress => ({
  status: "working", started_at: "2026-11-18T09:00:00Z", finished_at: null, error: null,
  pages: { total: 37, read: 20, blank: 1, failed: 0, waiting: 16 }, map_saved: false, ...over,
});

const finding = (value: string | null, unsure = false) => ({ value, pages: [3], reason: "Shown on page 3.", unsure });

// The choices as the server sends them: values with labels, per standard.
const LABELS: Record<string, string> = {
  CuNonCu: "Current and non-current", OrderOfLiquidity: "Order of liquidity", Function: "By function", Nature: "By nature",
  BeforeTax: "Before tax", NetOfTax: "Net of tax", NotPrepared: "Not printed", Indirect: "Indirect", Direct: "Direct",
  Default: "Changes in equity", SoRE: "Retained earnings",
};
const choices = (mfrs: string[], mpers: string[] = mfrs) => ({
  MFRS: mfrs.map((value) => ({ value, label: LABELS[value] })),
  MPERS: mpers.map((value) => ({ value, label: LABELS[value] })),
});

const setup: SuggestedSetup = {
  company: finding("Bukit Indah Services Berhad"), year_end: finding("2021-12-31"), year: 2021,
  standard: finding("MFRS"), level: finding("Company"), unit: finding("RM"),
  statements: [
    { statement: "SOFP", found: true, pages: [14], layout: "CuNonCu", layouts: choices(["CuNonCu", "OrderOfLiquidity"]), reason: "Page 14 shows current and non-current sections.", unsure: false },
    { statement: "SOPL", found: true, pages: [15], layout: "Nature", layouts: choices(["Function", "Nature"]), reason: "Only income and expenditure are shown.", unsure: true },
    { statement: "SOCI", found: false, pages: [], layout: "NotPrepared", layouts: choices(["BeforeTax", "NetOfTax", "NotPrepared"]), reason: "No statement of comprehensive income is printed.", unsure: false },
    { statement: "SOCF", found: true, pages: [17], layout: "Direct", layouts: choices(["Indirect", "Direct"]), reason: "Cash received from members.", unsure: false },
    { statement: "SOCIE", found: true, pages: [16], layout: "Default", layouts: choices(["Default"], ["Default", "SoRE"]), reason: "Page 16.", unsure: false },
  ],
};

const map: DocumentMap = {
  saved_at: "2026-11-18T09:02:00Z",
  notes: [
    { number: "1", title: "General information", first_page: 18, last_page: 18 },
    { number: "3", title: "Significant accounting policies", first_page: 19, last_page: 23 },
  ],
  note_gaps: [],
  open_points: ["Note 2 is not in the list; find it or say why it is absent.", "The unit rests on fewer than two pages; check."],
};

function routes(read: ReadProgress, extra: Record<string, Reply | ((init: RequestInit | undefined) => Reply)> = {}) {
  return {
    "POST /api/runs/5/guidance/preview": { body: { firm: { version: 1, lines: [] }, company: null, company_id: null } },
    "GET /api/runs/5/document": { body: { document } },
    "GET /api/runs/5/read": { body: { read } },
    "GET /api/runs/5/events": {
      body: {
        events: [
          { id: 1, job_id: 1, source: "reading", kind: "transcribing", message: "Reading 37 pages.", created_at: "2026-11-18T09:00:01Z", has_data: false },
          { id: 2, job_id: 1, source: "reading", kind: "page", message: "Read page 1 of 37.", created_at: "2026-11-18T09:00:08Z", has_data: true },
        ],
        last_id: 2,
        has_more: false,
      },
    },
    "GET /api/runs/5/setup": { body: { setup } },
    "GET /api/runs/5/map": { body: { map } },
    ...extra,
  };
}

const ready = async () => {
  mockFetch(routes(progress({ status: "done", map_saved: true })));
  render(<SetupPage runId={5} />);
  await screen.findByRole("heading", { name: "Statements" });
};

describe("Setup page", () => {
  it("shows reading progress and the activity while reading, with only Stop in the header", async () => {
    mockFetch(routes(progress()));
    render(<SetupPage runId={5} />);
    expect(await screen.findByText("21 of 37 pages read")).toBeInTheDocument();
    expect(screen.getByText("Doc 4.pdf")).toBeInTheDocument();
    expect(screen.getByText("37 pages")).toBeInTheDocument();
    expect(screen.getByText("Reading 37 pages.")).toBeInTheDocument();
    expect(screen.getByText("Read page 1 of 37.")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "21");
    expect(screen.getByRole("button", { name: "Stop" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start run" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  });

  it("sets a page that could not be read apart in red", async () => {
    mockFetch(routes(progress(), {
      "GET /api/runs/5/events": { body: { has_more: false, events: [
        { id: 1, job_id: 1, source: "reading", kind: "page", message: "Read page 2 of 37.", created_at: "2026-11-30T10:00:04Z", has_data: false },
        { id: 2, job_id: 1, source: "reading", kind: "page", message: "Page 1 could not be read: The model's answer was malformed twice.", created_at: "2026-11-30T10:00:06Z", has_data: false },
      ], last_id: 2 } },
    }));
    render(<SetupPage runId={5} />);
    expect((await screen.findByText(/Page 1 could not be read/)).closest(".fl")).toHaveClass("error");
    expect(screen.getByText("Read page 2 of 37.").closest(".fl")).not.toHaveClass("error");
  });

  it("shows a failed reading with its reason and tries again", async () => {
    const retried: string[] = [];
    mockFetch(routes(progress({ status: "failed", error: "The model service did not answer for pages 20 to 24." }), {
      "POST /api/runs/5/read/retry": () => {
        retried.push("yes");
        return { status: 202, body: { read: progress({ status: "waiting" }) } };
      },
    }));
    render(<SetupPage runId={5} />);
    expect((await screen.findByText("Reading failed")).closest("[data-kind]")).toHaveAttribute("data-kind", "failure");
    expect(screen.getByText("The model service did not answer for pages 20 to 24.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start run" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(retried).toEqual(["yes"]));
  });

  it("fills the filing from the suggestion when reading is done", async () => {
    await ready();
    expect(screen.getByLabelText("Company")).toHaveValue("Bukit Indah Services Berhad");
    expect(screen.getByLabelText("Year end")).toHaveValue("2021-12-31");
    expect(screen.getByRole("radio", { name: "MFRS" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByRole("radio", { name: "Company" })).toHaveAttribute("aria-checked", "true");
    expect(valueOf(screen.getByLabelText("Amounts in"))).toBe("RM");
    expect(screen.getByRole("button", { name: "Start run" })).toBeEnabled();
    expect(screen.queryByText("Prior year")).not.toBeInTheDocument();
    expect(screen.queryByText("Reports")).not.toBeInTheDocument();
  });

  it("marks an unsure statement and the notes with a Check label", async () => {
    await ready();
    const line = (name: string) => screen.getByRole("button", { name }).closest(".line")!;
    expect(within(line("Profit or loss") as HTMLElement).getByText("Check")).toBeInTheDocument();
    expect(within(line("Financial position") as HTMLElement).queryByText("Check")).not.toBeInTheDocument();
    expect(within(line("Notes") as HTMLElement).getByText("Check")).toBeInTheDocument();
    expect(within(line("Notes") as HTMLElement).getByText("2 notes")).toBeInTheDocument();
  });

  it("offers Not printed for comprehensive income and starts it switched off", async () => {
    await ready();
    const layout = screen.getByLabelText("Comprehensive income layout");
    expect(valueOf(layout)).toBe("NotPrepared");
    expect(choicesOf(layout).map((o) => o.label)).toEqual(["Before tax", "Net of tax", "Not printed"]);
    expect(screen.getByRole("switch", { name: "Comprehensive income" })).toHaveAttribute("aria-checked", "false");
    expect(screen.getByRole("switch", { name: "Financial position" })).toHaveAttribute("aria-checked", "true");
    pickOption(layout, "NetOfTax");
    expect(screen.getByRole("switch", { name: "Comprehensive income" })).toHaveAttribute("aria-checked", "true");
  });

  it("offers Retained earnings for changes in equity only under MPERS", async () => {
    await ready();
    const options = () => choicesOf(screen.getByLabelText("Changes in equity layout")).map((o) => o.label);
    expect(options()).toEqual(["Changes in equity"]);
    fireEvent.click(screen.getByRole("radio", { name: "MPERS" }));
    expect(options()).toEqual(["Changes in equity", "Retained earnings"]);
    pickOption(screen.getByLabelText("Changes in equity layout"), "SoRE");
    // The statement is then named as printed: a statement of retained earnings.
    expect(screen.getByRole("button", { name: "Retained earnings" })).toBeInTheDocument();
    expect(valueOf(screen.getByLabelText("Retained earnings layout"))).toBe("SoRE");
    fireEvent.click(screen.getByRole("radio", { name: "MFRS" }));
    expect(valueOf(screen.getByLabelText("Changes in equity layout"))).toBe("Default");
  });

  it("shows a statement's page picture, its page number and the Reader's reason", async () => {
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Profit or loss" }));
    expect(screen.getByText("Page 15 of 37")).toBeInTheDocument();
    expect(screen.getByText("Only income and expenditure are shown.")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Profit or loss, page 15" })).toHaveAttribute("src", "/api/runs/5/pages/15/image");
  });

  it("edits the notes list: open points first, then remove, add and replace", async () => {
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Notes" }));
    expect(screen.getByText("Note 2 is not in the list; find it or say why it is absent.")).toBeInTheDocument();
    expect(screen.queryByText(/The unit rests/)).not.toBeInTheDocument();
    expect(screen.queryByRole("columnheader")).not.toBeInTheDocument();   // the list has no header row
    const titles = () => screen.getAllByRole("row").map((row) => row.children[1].textContent);
    expect(titles()).toEqual(["General information", "Significant accounting policies"]);

    fireEvent.click(screen.getByRole("button", { name: "Remove note 1" }));
    expect(titles()).toEqual(["Significant accounting policies"]);

    const add = screen.getByRole("button", { name: "Add" });
    fireEvent.change(screen.getByLabelText("Note number"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Note title"), { target: { value: "Basis of preparation" } });
    expect(add).toBeDisabled();   // no page yet
    fireEvent.change(screen.getByLabelText("Note pages"), { target: { value: "18" } });
    fireEvent.click(add);
    expect(titles()).toEqual(["Basis of preparation", "Significant accounting policies"]);

    fireEvent.change(screen.getByLabelText("Note number"), { target: { value: "3" } });
    fireEvent.change(screen.getByLabelText("Note title"), { target: { value: "Accounting policies" } });
    fireEvent.change(screen.getByLabelText("Note pages"), { target: { value: "19-24" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(titles()).toEqual(["Basis of preparation", "Accounting policies"]);
    expect(screen.getByText("p19–24")).toBeInTheDocument();
  });

  it("sends the confirmed setup and returns to the runs", async () => {
    let sent: unknown = null;
    mockFetch(routes(progress({ status: "done", map_saved: true }), {
      "POST /api/runs/5/setup": (init) => {
        sent = JSON.parse(String(init?.body));
        return { body: { run: run({ id: 5, status: "ready" }) } };
      },
    }));
    render(<SetupPage runId={5} />);
    await screen.findByRole("heading", { name: "Statements" });
    fireEvent.change(screen.getByLabelText("Company"), { target: { value: "Bukit Indah" } });
    fireEvent.click(screen.getByRole("radio", { name: "Group" }));
    pickOption(screen.getByLabelText("Amounts in"), "RM'000");
    fireEvent.click(screen.getByRole("switch", { name: "Cash flows" }));
    pickOption(screen.getByLabelText("Profit or loss layout"), "Function");
    // Start waits for the guidance of the company as now named.
    await waitFor(() => expect(screen.getByRole("button", { name: "Start run" })).not.toHaveAttribute("aria-disabled"));
    fireEvent.click(screen.getByRole("button", { name: "Start run" }));
    await waitFor(() => expect(window.location.hash).toBe("#/runs/5"));
    expect(sent).toEqual({
      guidance: { firm_version: 1, company_version: 0, company_id: null, company_lines: [""], filing: [""] },
      company: "Bukit Indah",
      year_end: "2021-12-31",
      standard: "MFRS",
      level: "Group",
      unit: "RM'000",
      statements: [
        { statement: "SOFP", layout: "CuNonCu", included: true, pages: [14] },
        { statement: "SOPL", layout: "Function", included: true, pages: [15] },
        { statement: "SOCI", layout: "NotPrepared", included: false, pages: [] },
        { statement: "SOCIE", layout: "Default", included: true, pages: [16] },
        { statement: "SOCF", layout: "Direct", included: false, pages: [17] },
      ],
      notes_included: true,
      notes: map.notes,
      first_statements: false,
      policies: "whole",
    });
  });

  it("asks how the accounting policies note is placed, offering As last year while last year's workbook is attached", async () => {
    let sent: { policies?: string } = {};
    const book = {
      filename: "last.xlsx", sha256: "x", uploaded_by: "aina@firm.my", uploaded_at: "2026-11-24T08:00:00Z",
      workbook: { standard: "MFRS", level: "Company", unit: "RM", year_end: "2020-12-31" }, imported_at: null, imported: null,
    };
    mockFetch(routes(progress({ status: "done", map_saved: true }), {
      "GET /api/runs/5/starting-workbook": { body: { starting_workbook: book } },
      "POST /api/runs/5/setup": (init) => {
        sent = JSON.parse(String(init?.body));
        return { body: { run: run({ id: 5, status: "ready" }) } };
      },
    }));
    render(<SetupPage runId={5} />);
    // With last year's workbook attached, the note follows last year unless the person picks otherwise.
    expect(await screen.findByRole("radio", { name: "As last year" })).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: "By topic" }));
    fireEvent.click(screen.getByRole("button", { name: "Start run" }));
    await waitFor(() => expect(sent.policies).toBe("by_topic"));
  });

  it("offers only Whole and By topic without last year's workbook, and hides the choice when the notes are off", async () => {
    await ready();
    expect(screen.getByRole("radio", { name: "Whole" })).toBeChecked();
    expect(screen.queryByRole("radio", { name: "As last year" })).toBeNull();
    fireEvent.click(screen.getByRole("switch", { name: "Notes" }));
    expect(screen.queryByRole("radio", { name: "Whole" })).toBeNull();
  });

  it("shows the server's refusal when the setup is refused", async () => {
    mockFetch(routes(progress({ status: "done", map_saved: true }), {
      "POST /api/runs/5/setup": { status: 422, body: { detail: "Switch on at least one statement." } },
    }));
    render(<SetupPage runId={5} />);
    await screen.findByRole("heading", { name: "Statements" });
    fireEvent.click(screen.getByRole("button", { name: "Start run" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Switch on at least one statement.");
    expect(screen.getByText("Not started").closest("[data-kind]")).toHaveAttribute("data-kind", "failure");
  });

  it("keeps asking for news after a failed ask and shows the failure until it answers", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let asks = 0;
      mockFetch(routes(progress(), {
        "GET /api/runs/5/read": () => {
          asks += 1;
          return asks === 1 ? { status: 503, body: { detail: "The server is busy." } } : { body: { read: progress() } };
        },
      }));
      render(<SetupPage runId={5} />);
      expect(await screen.findByText("The server is busy.")).toBeInTheDocument();
      expect(screen.getByText("Not updated").closest("[data-kind]")).toHaveAttribute("data-kind", "failure");
      await vi.advanceTimersByTimeAsync(3500);
      expect(await screen.findByText("21 of 37 pages read")).toBeInTheDocument();
      expect(screen.queryByText("The server is busy.")).not.toBeInTheDocument();
      expect(asks).toBeGreaterThan(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("offers Replace when ready or failed, never while reading", async () => {
    mockFetch(routes(progress()));
    const { unmount } = render(<SetupPage runId={5} />);
    await screen.findByText("21 of 37 pages read");
    expect(screen.queryByRole("button", { name: "Replace" })).not.toBeInTheDocument();
    unmount();
    mockFetch(routes(progress({ status: "failed", error: "Stopped." })));
    render(<SetupPage runId={5} />);
    expect(await screen.findByRole("button", { name: "Replace" })).toBeInTheDocument();
  });

  it("replaces the document: uploads a new run, deletes this one and opens the new setup", async () => {
    const calls: string[] = [];
    mockFetch(routes(progress({ status: "done", map_saved: true }), {
      "POST /api/runs": () => {
        calls.push("upload");
        return { body: { run: run({ id: 9, status: "reading" }), document } };
      },
      "DELETE /api/runs/5": () => {
        calls.push("delete");
        return { status: 204 };
      },
    }));
    render(<SetupPage runId={5} />);
    await screen.findByRole("heading", { name: "Statements" });
    const file = new File(["%PDF-1.7"], "Other.pdf", { type: "application/pdf" });
    fireEvent.change(screen.getByLabelText("Replacement file"), { target: { files: [file] } });
    await waitFor(() => expect(window.location.hash).toBe("#/runs/9/setup"));
    expect(calls).toEqual(["upload", "delete"]);
  });

  it("shows a refused replacement and keeps this run", async () => {
    mockFetch(routes(progress({ status: "done", map_saved: true }), {
      "POST /api/runs": { status: 422, body: { detail: "This file is not a PDF, so choose the PDF of the financial statements." } },
    }));
    render(<SetupPage runId={5} />);
    await screen.findByRole("heading", { name: "Statements" });
    fireEvent.change(screen.getByLabelText("Replacement file"), { target: { files: [new File(["x"], "x.pdf")] } });
    expect(await screen.findByText("This file is not a PDF, so choose the PDF of the financial statements.")).toBeInTheDocument();
    expect(screen.getByText("Not replaced").closest("[data-kind]")).toHaveAttribute("data-kind", "failure");
  });

  it("sets a statement's pages with Other page, checked against the page count", async () => {
    let sent: { statements: { statement: string; pages: number[] }[] } | null = null;
    mockFetch(routes(progress({ status: "done", map_saved: true }), {
      "POST /api/runs/5/setup": (init) => {
        sent = JSON.parse(String(init?.body));
        return { body: { run: run({ id: 5, status: "ready" }) } };
      },
    }));
    render(<SetupPage runId={5} />);
    await screen.findByRole("heading", { name: "Statements" });
    fireEvent.click(screen.getByRole("button", { name: "Financial position" }));
    fireEvent.click(screen.getByRole("button", { name: "Other page" }));
    const input = screen.getByLabelText("Financial position pages");
    fireEvent.change(input, { target: { value: "38" } });               // the document has 37 pages
    expect(screen.getByRole("button", { name: "Set" })).toBeDisabled();
    fireEvent.change(input, { target: { value: "20-21" } });
    fireEvent.click(screen.getByRole("button", { name: "Set" }));
    expect(screen.getByText("Page 20 of 37")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Financial position, page 20" })).toHaveAttribute("src", "/api/runs/5/pages/20/image");
    fireEvent.click(screen.getByRole("button", { name: "Start run" }));
    await waitFor(() => expect(sent).not.toBeNull());
    expect(sent!.statements.find((s) => s.statement === "SOFP")?.pages).toEqual([20, 21]);
  });

  it("shows a note whose title was not found as Not found with a Check label", async () => {
    mockFetch(routes(progress({ status: "done", map_saved: true }), {
      "GET /api/runs/5/map": { body: { map: { ...map, notes: [{ number: "7", title: "", first_page: 25, last_page: 25 }] } } },
    }));
    render(<SetupPage runId={5} />);
    await screen.findByRole("heading", { name: "Statements" });
    fireEvent.click(screen.getByRole("button", { name: "Notes" }));
    const row = screen.getByText("Not found").closest("tr")!;
    expect(within(row).getByText("Check")).toBeInTheDocument();
    expect(within(row).getByText("p25").closest("td")).toHaveClass("nw");
  });

  describe("question cards", () => {
    const cards: SuggestedSetup["questions"] = [
      {
        field: "unit", statement: null, question: "Are the amounts in RM or RM thousands?", reason: "No unit is printed above the statements.", pages: [7],
        choices: [
          { value: "RM", label: "RM", effect: "Figures are filed as printed, in RM", suggested: true },
          { value: "RM'000", label: "RM thousands", effect: "Figures are filed as printed, in RM thousands", suggested: false },
        ],
      },
      {
        field: "layout", statement: "SOPL", question: "Which layout does the statement of profit or loss use?", reason: "Only income and expenditure are shown.", pages: [15],
        choices: [
          { value: "Function", label: "By function", layout: "Function", included: true, effect: "", suggested: false },
          { value: "Nature", label: "By nature", layout: "Nature", included: true, effect: "", suggested: true },
          { value: null, label: "Not printed", layout: "Nature", included: false, effect: "", suggested: false },
        ],
      },
    ];
    const asked = async () => {
      mockFetch(routes(progress({ status: "done", map_saved: true }), { "GET /api/runs/5/setup": { body: { setup: { ...setup, questions: cards } } } }));
      render(<SetupPage runId={5} />);
      await screen.findByRole("heading", { name: "Statements" });
    };

    it("asks each card in turn, locking its field and Start run until answered", async () => {
      await asked();
      expect(screen.getByRole("heading", { name: "Are the amounts in RM or RM thousands?" })).toBeInTheDocument();
      expect(screen.getByLabelText("Amounts in")).toBeDisabled();
      expect(screen.getByLabelText("Profit or loss layout")).toBeDisabled();
      expect(screen.getByLabelText("Financial position layout")).toBeEnabled();
      expect(screen.getByRole("button", { name: "Start run" })).toHaveAttribute("aria-disabled", "true");

      fireEvent.click(screen.getByRole("button", { name: /RM thousands/ }));
      expect(valueOf(screen.getByLabelText("Amounts in"))).toBe("RM'000");
      expect(screen.getByLabelText("Amounts in")).toBeEnabled();
      expect(screen.getByRole("heading", { name: "Which layout does the statement of profit or loss use?" })).toBeInTheDocument();

      fireEvent.keyDown(window.document.body, { key: "3" });
      expect(valueOf(screen.getByLabelText("Profit or loss layout"))).toBe("Nature");
      expect(screen.getByRole("switch", { name: "Profit or loss" })).toHaveAttribute("aria-checked", "false");
      expect(screen.queryByRole("heading", { name: /Which layout/ })).toBeNull();
      expect(screen.getByRole("button", { name: "Start run" })).not.toHaveAttribute("aria-disabled");
    });

    it("shows the page a card's reason points to in the Source panel", async () => {
      await asked();
      const source = screen.getByRole("heading", { name: "Source" }).closest("section")!;
      expect(within(source).getByText("Choose a statement or a page to see it here.")).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Page 7" }));
      // The page shows in the Source panel beside the form, not in a dialog over it.
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(within(source).getByText("Page 7 of 37")).toBeInTheDocument();
      expect(within(source).getByRole("img", { hidden: true })).toHaveAttribute("src", expect.stringContaining("/pages/7"));
      // Choosing a statement replaces it.
      fireEvent.click(screen.getByRole("button", { name: "Financial position" }));
      expect(screen.queryByText("Page 7 of 37")).toBeNull();
    });

    it("leaves the field to the person when they answer in their own words", async () => {
      await asked();
      fireEvent.change(screen.getByLabelText("Something else"), { target: { value: "Check with the partner" } });
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      expect(screen.getByLabelText("Amounts in")).toBeEnabled();
      expect(valueOf(screen.getByLabelText("Amounts in"))).toBe("RM");
    });
  });

  describe("reporting period and amounts in millions", () => {
    const reason = "Every statement has one column of amounts, and note 1 says the company was incorporated on 3 March 2026.";
    const first = { value: "yes", pages: [9], reason, unsure: false };
    const open = async (over: Partial<SuggestedSetup> = {}) => {
      const sent: { body: Record<string, unknown> | null } = { body: null };
      mockFetch(routes(progress({ status: "done", map_saved: true }), {
        "GET /api/runs/5/setup": { body: { setup: { ...setup, ...over } } },
        "POST /api/runs/5/setup": (init) => {
          sent.body = JSON.parse(String(init?.body));
          return { body: { run: run({ id: 5, status: "ready" }) } };
        },
      }));
      render(<SetupPage runId={5} />);
      await screen.findByRole("heading", { name: "Statements" });
      return sent;
    };
    const start = async () => {
      fireEvent.click(screen.getByRole("button", { name: "Start run" }));
      await waitFor(() => expect(window.location.hash).toBe("#/runs/5"));
    };
    const period = (name: string) => within(screen.getByRole("radiogroup", { name: "Reporting period" })).getByRole("radio", { name });

    it("starts at this year and last year and sends this year only when chosen", async () => {
      const sent = await open();
      expect(period("This year and last year")).toHaveAttribute("aria-checked", "true");
      expect(period("This year only")).toHaveAttribute("aria-checked", "false");
      expect(screen.queryByRole("heading", { name: /first financial statements/ })).toBeNull();
      fireEvent.click(period("This year only"));
      expect(period("This year only")).toHaveAttribute("aria-checked", "true");
      await start();
      expect(sent.body).toMatchObject({ first_statements: true });
    });

    it("fills in the Reader's suggestion of this year only and marks it to check, without stopping the setup", async () => {
      const sent = await open({ first_statements: first });
      expect(screen.queryByRole("heading", { name: /first financial statements/ })).toBeNull();
      expect(period("This year only")).toHaveAttribute("aria-checked", "true");
      expect(period("This year only")).toBeEnabled();
      // The reason shows in the hint of the "Check" label.
      expect(Array.from(window.document.querySelectorAll(".hint-card")).some((hint) => hint.textContent === reason)).toBe(true);
      expect(screen.getByRole("button", { name: "Start run" })).not.toHaveAttribute("aria-disabled");
      await start();
      expect(sent.body).toMatchObject({ first_statements: true });
    });

    it("lets the person change the suggestion back to both years", async () => {
      const sent = await open({ first_statements: first });
      fireEvent.click(period("This year and last year"));
      await start();
      expect(sent.body).toMatchObject({ first_statements: false });
    });

    it("does not ask when the Reader saw last year's figures", async () => {
      await open({ first_statements: { value: "no", pages: [14], reason: "Page 14 has two columns of amounts.", unsure: false } });
      expect(screen.queryByRole("heading", { name: /first financial statements/ })).toBeNull();
      expect(period("This year and last year")).toHaveAttribute("aria-checked", "true");
      expect(screen.getByRole("button", { name: "Start run" })).not.toHaveAttribute("aria-disabled");
    });

    it("offers RM millions and sends it as printed", async () => {
      const sent = await open();
      const amounts = screen.getByLabelText("Amounts in");
      expect(choicesOf(amounts).map((o) => o.label)).toEqual(["RM", "RM thousands", "RM millions"]);
      pickOption(amounts, "RM'000,000");
      await start();
      expect(sent.body).toMatchObject({ unit: "RM'000,000" });
    });

    it("starts on RM millions when the Reader read millions", async () => {
      await open({ unit: finding("RM'000,000") });
      expect(valueOf(screen.getByLabelText("Amounts in"))).toBe("RM'000,000");
    });
  });

  describe("guidance for the suggested company", () => {
    const g = (lines: string[]) => ({ company_id: 4, version: 1, lines, saved_by: "a", saved_at: "2026-11-22T09:00:00Z", source: "typed", comment_id: null, restored_from: null });

    it("shows the company's guidance when the suggested name is a company already known", async () => {
      mockFetch(routes(progress({ status: "done", map_saved: true }), {
        "POST /api/runs/5/guidance/preview": { body: { firm: g([]), company: g(["Goods in transit are part of inventories."]), company_id: 4, company_from_suggestion: true } },
        "GET /api/companies/4/guidance": { body: { company: { id: 4, name: "Bukit Indah" }, guidance: g(["Goods in transit are part of inventories."]), versions: [] } },
      }));
      render(<SetupPage runId={5} />);
      expect(await screen.findByRole("heading", { name: "Company conventions for this and future filings" })).toBeInTheDocument();
      expect(await screen.findByDisplayValue("Goods in transit are part of inventories.")).toBeInTheDocument();
    });

    it("offers an empty company editor for a new company", async () => {
      mockFetch(routes(progress({ status: "done", map_saved: true }), {
        "POST /api/runs/5/guidance/preview": { body: { firm: g([]), company: null, company_id: null, company_from_suggestion: false } },
      }));
      render(<SetupPage runId={5} />);
      await screen.findByRole("heading", { name: "Statements" });
      await new Promise((resolve) => setTimeout(resolve, 20));
      expect(await screen.findByLabelText("Company conventions")).toHaveValue("");
    });
  });
});

it("drops the previous company's draft when the company changes", async () => {
  const firm = { version: 2, lines: ["Firm choice"] };
  mockFetch(routes(progress({ status: "done", map_saved: true }), {
    "POST /api/runs/5/guidance/preview": init => {
      const changed = JSON.parse(String(init?.body)).company === "new company";
      return { body: { firm, company_id: changed ? null : 1,
        company: changed ? null : { lines: ["Original company"], version: 1 } } };
    },
  }));
  render(<SetupPage runId={5} />);
  fireEvent.change(await screen.findByDisplayValue("Original company"), { target: { value: "Draft" } });
  fireEvent.change(screen.getByLabelText("Company"), { target: { value: "BUKIT INDAH SERVICES BERHAD." } });
  expect(screen.getByLabelText("Company conventions")).toHaveValue("Draft");
  fireEvent.change(screen.getByLabelText("Company"), { target: { value: "New company" } });
  await waitFor(() => expect(screen.getByLabelText("Company conventions")).toHaveValue(""));
  fireEvent.change(screen.getByLabelText("This filing only"), { target: { value: "Check this year" } });
  fireEvent.click(screen.getByText("Clear filing instructions"));
  expect(screen.getByLabelText("This filing only")).toHaveValue("");
});

it("keeps what was typed for a new company while its name is finished", async () => {
  mockFetch(routes(progress({ status: "done", map_saved: true }), {
    "POST /api/runs/5/guidance/preview": { body: { firm: { version: 1, lines: [] }, company: null, company_id: null } },
  }));
  render(<SetupPage runId={5} />);
  fireEvent.change(await screen.findByLabelText("Company conventions"), { target: { value: "Typed choice" } });
  fireEvent.change(screen.getByLabelText("Company"), { target: { value: "New company Sdn Bhd" } });
  expect(screen.getByLabelText("Company conventions")).toBeEnabled();
  await new Promise((resolve) => setTimeout(resolve, 400));
  expect(screen.getByLabelText("Company conventions")).toHaveValue("Typed choice");
});

it("shows a returning company's saved conventions read-only and keeps them on start", async () => {
  let sent: { guidance?: unknown } = {};
  mockFetch(routes(progress({ status: "done", map_saved: true }), {
    "POST /api/runs/5/guidance/preview": { body: { firm: { version: 1, lines: [] }, company_id: 7, unlinked: true,
      company: { version: 2, lines: ["Retained choice"] } } },
    "POST /api/runs/5/setup": (init) => {
      sent = JSON.parse(String(init?.body));
      return { body: { run: run({ id: 5, status: "ready" }) } };
    },
  }));
  render(<SetupPage runId={5} />);
  expect(await screen.findByText("Retained choice")).toBeInTheDocument();
  expect(screen.queryByLabelText("Company conventions")).toBeNull();
  await waitFor(() => expect(screen.getByRole("button", { name: "Start run" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "Start run" }));
  await waitFor(() => expect(sent.guidance).toEqual({ firm_version: 1, company_id: 7, company_version: null, company_lines: [], filing: [""] }));
});
