import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { RunStage } from "../../api";
import { ActivityTab } from "./ActivityTab";
import { event } from "./fixtures";

const placing = "Placing the notes";
const share = "Share capital and related parties";
const stage = (name: string, status: string): RunStage => ({ name, status, started_at: null, finished_at: null, error: null });

const sideBySide = [
  event(1, "Started notes with gpt-6-luna.", { kind: "started" }),
  event(2, "Working on placing the notes.", { kind: "session", agent: placing }),
  event(3, "Working on share capital and related parties.", { kind: "session", agent: share }),
  event(4, "I'm reading notes 1 to 6.", { kind: "looked", agent: placing, pages: [22, 23] }),
  event(5, "I'm entering the share capital table.", { kind: "looked", agent: share, pages: [31] }),
  event(6, "I'm placing the accounting policies.", { kind: "looked", agent: placing }),
];
const agents = () => within(screen.getByRole("list", { name: "Agents" })).getAllByRole("listitem");

describe("ActivityTab", () => {
  it("lists each agent once, with where it is, and opens the steps of the one working now", () => {
    render(<ActivityTab events={sideBySide} busy onPage={() => {}} />);
    expect(agents().map((a) => a.querySelector(".nm")?.textContent)).toEqual([placing, share]);
    // Which model started is bookkeeping, not a step.
    expect(screen.queryByText("Started notes with gpt-6-luna.")).toBeNull();
    expect(agents()[0]).toHaveTextContent("I'm placing the accounting policies.");
    expect(agents()[1]).toHaveTextContent("I'm entering the share capital table.");
    // The last agent working is open; picking another shows its steps.
    expect(screen.getByRole("heading", { name: share })).toBeInTheDocument();
    fireEvent.click(agents()[0]);
    expect(screen.getByRole("heading", { name: placing })).toBeInTheDocument();
    expect(screen.getByText(/I'm reading notes 1 to 6\./)).toBeInTheDocument();
  });

  it("lists the open agent's steps newest first, with the step in progress at the top", () => {
    render(<ActivityTab events={sideBySide} busy onPage={() => {}} />);
    fireEvent.click(agents()[0]);
    const steps = [...document.querySelectorAll(".steps .st")].map((s) => s.textContent);
    expect(steps[0]).toContain("I'm placing the accounting policies.");
    expect(steps[steps.length - 1]).not.toContain("I'm placing the accounting policies.");
    expect(document.querySelector(".steps .st")).toHaveClass("cur");
  });

  it("names the figures agent's steps under its own name, not under another agent", () => {
    const events = [
      ...sideBySide,
      event(7, "Share capital and related parties: done, with 3 point(s) left open.", { kind: "finished", agent: share }),
      event(8, "I'm reviewing the statement pages.", { kind: "looked", source: "extraction", agent: "Figures", pages: [13, 14, 15, 19] }),
    ];
    render(<ActivityTab events={events} busy stages={[stage("extract", "working"), stage("notes", "working")]} onPage={() => {}} />);
    expect(agents().map((a) => a.querySelector(".nm")?.textContent)).toEqual([placing, share, "Figures"]);
    expect(agents()[1]).toHaveTextContent("Done, 3 points to check");
    expect(agents()[2]).toHaveTextContent("I'm reviewing the statement pages.");
  });

  it("keeps the points left open when the job's finished row follows the loop's completed row", () => {
    const events = [
      event(1, "Working on the statements.", { kind: "statement", agent: "Figures" }),
      event(2, "Finished.", { kind: "completed", agent: "Figures" }),
      event(3, "The statements are filled, with 3 points left open.", { kind: "finished", agent: "Figures" }),
    ];
    render(<ActivityTab events={events} busy={false} stages={[stage("extract", "done")]} onPage={() => {}} />);
    expect(agents()[0]).toHaveTextContent("Done, 3 points to check");
  });

  it("opens a fresh entry when the figures agent starts again, so it shows as working", () => {
    const events = [
      event(1, "Working on the statements.", { kind: "statement", agent: "Figures" }),
      event(2, "Stopped to ask.", { kind: "stopped", agent: "Figures" }),
      event(3, "Extraction is queued again.", { kind: "notice" }),
      event(4, "Working on the statements.", { kind: "statement", agent: "Figures" }),
      event(5, "I'm checking the payables.", { kind: "looked", agent: "Figures" }),
    ];
    render(<ActivityTab events={events} busy stages={[stage("extract", "working")]} onPage={() => {}} />);
    expect(agents()).toHaveLength(2);
    expect(agents()[0]).toHaveTextContent("Stopped");
    expect(agents()[1]).toHaveTextContent("I'm checking the payables.");
    expect(agents()[1].querySelector(".spin")).not.toBeNull();
  });

  it("opens a page from a run of pages", () => {
    const onPage = vi.fn();
    render(<ActivityTab events={[event(1, "I'm reading the statements.", { pages: [13, 14, 15, 19] })]} busy onPage={onPage} />);
    fireEvent.click(screen.getByRole("button", { name: "Pages 13–15" }));
    expect(onPage).toHaveBeenCalledWith(13);
    fireEvent.click(screen.getByRole("button", { name: "Page 19" }));
    expect(onPage).toHaveBeenCalledWith(19);
  });

  it("shows the time of an agent that finished with points to check, and keeps Review required for one that asked", () => {
    const done = [event(1, "Working on the statements.", { kind: "statement", agent: "Figures" }), event(2, "Filled, with 4 points left open.", { kind: "finished", agent: "Figures" })];
    const { rerender } = render(<ActivityTab events={done} busy={false} onPage={() => {}} />);
    expect(agents()[0]).toHaveTextContent("Done, 4 points to check");
    expect(screen.queryByText("Review required")).toBeNull();
    const asked = [event(3, "Working on the statements.", { kind: "statement", agent: "Figures" }), event(4, "Which layout?", { kind: "asked", agent: "Figures" })];
    rerender(<ActivityTab events={asked} busy waiting onPage={() => {}} />);
    expect(screen.getByText("Review required").closest("[data-kind]")).toHaveAttribute("data-kind", "attention");
  });

  it("times an agent to where it ended, not to a result written later", () => {
    const at = (s: string) => ({ agent: "Second reading of the figures", source: "extraction", created_at: `2026-12-22T04:00:${s}Z` });
    render(<ActivityTab busy={false} onPage={() => {}} events={[
      event(1, "Reading a second time.", { ...at("00"), kind: "statement" }),
      event(2, "The second reading is done.", { ...at("20"), kind: "completed" }),
      event(3, "It agrees with the first.", { ...at("50"), kind: "notice" }),
    ]} />);
    expect(agents()[0]).toHaveTextContent("00:20");
  });

  it("counts the pages read instead of listing each one", () => {
    const pages = [2, 1, 3].map((p, i) => event(i + 1, `Read page ${p} of 41.`, { kind: "page", source: "reading" }));
    render(<ActivityTab events={[...pages, event(9, "Page 4 could not be read: timeout", { kind: "page", source: "reading" })]} busy stages={[stage("read", "working")]} onPage={() => {}} />);
    expect(agents()[0]).toHaveTextContent("Reading the document");
    expect(agents()[0]).toHaveTextContent("Read 3 of 41 pages");
    expect(screen.queryByText(/Read page 2 of 41/)).toBeNull();
    expect(screen.getByText(/Page 4 could not be read/)).toBeInTheDocument();
  });

  it("shows an agent that has not started as waiting", () => {
    const events = [event(1, "The reports agent is queued.", { source: "reports" })];
    render(<ActivityTab events={events} busy stages={[stage("reports", "waiting")]} onPage={() => {}} />);
    expect(agents()[0]).toHaveTextContent("Reports");
    expect(within(agents()[0]).getByText("Queued")).toHaveAttribute("data-kind", "neutral");
  });

  it("shows a stage that starts again after a question as a fresh entry, with the stopped one saying why", () => {
    const events = [
      event(2, "Working on placing the notes.", { kind: "session", agent: placing }),
      event(3, "Working on share capital and related parties.", { kind: "session", agent: share }),
      event(4, "Stopped to ask about the standard.", { kind: "asked", agent: share }),
      event(5, "Stopped to ask.", { kind: "stopped", agent: share }),
      event(6, "Stopped to ask.", { kind: "stopped", agent: placing }),
      event(7, "Working on placing the notes.", { kind: "session", agent: placing }),
      event(8, "I'm placing the accounting policies.", { kind: "looked", agent: placing }),
    ];
    render(<ActivityTab events={events} busy onPage={() => {}} />);
    expect(agents()).toHaveLength(3);
    expect(agents()[1]).toHaveTextContent("Stopped to ask");
    expect(agents()[2]).toHaveTextContent("I'm placing the accounting policies.");
  });
});
