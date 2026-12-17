import { act, fireEvent, render, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, afterEach, vi } from "vitest";
import type { RunDetail } from "../../api";
import { mockFetch } from "../../test-utils";
import { checks, needs, report, round, runDetail, sofp } from "./fixtures";
import { clearCommentDrafts, CommentBox, DraftUser } from "./CommentBox";
import { FigureDetail } from "./FigureDetail";
import { useRunAlerts } from "./useRunAlerts";
import { HIDDEN_POLL_MS, useRunData } from "./useRunData";

function Harness({ run, busy, waiting }: { run: RunDetail | null; busy: boolean; waiting: boolean }) {
  useRunAlerts(run, busy, waiting);
  return null;
}

const sampleRun = (status: string): RunDetail =>
  ({ id: 1, company: "Acme Sdn Bhd", status } as unknown as RunDetail);

describe("useRunAlerts", () => {
  const originalHidden = Object.getOwnPropertyDescriptor(document, "hidden");

  afterEach(() => {
    if (originalHidden) Object.defineProperty(document, "hidden", originalHidden);
    document.title = "XBRL Agent";
  });

  it("prefixes document.title when a run finishes in a hidden tab and restores on focus", () => {
    document.title = "Acme Sdn Bhd - XBRL Agent";
    Object.defineProperty(document, "hidden", { value: true, configurable: true });

    const { rerender } = render(<Harness run={sampleRun("extracting")} busy={true} waiting={false} />);
    expect(document.title).toBe("Acme Sdn Bhd - XBRL Agent");

    rerender(<Harness run={sampleRun("in_review")} busy={false} waiting={false} />);
    expect(document.title).toBe("In review - Acme Sdn Bhd - XBRL Agent");

    Object.defineProperty(document, "hidden", { value: false, configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
    expect(document.title).toBe("Acme Sdn Bhd - XBRL Agent");
  });

  it("marks Review required when a scope question opens while hidden", () => {
    document.title = "Acme Sdn Bhd - XBRL Agent";
    Object.defineProperty(document, "hidden", { value: true, configurable: true });

    const { rerender } = render(<Harness run={sampleRun("extracting")} busy={true} waiting={false} />);
    rerender(<Harness run={sampleRun("needs_answer")} busy={true} waiting={true} />);
    expect(document.title).toBe("Review required - Acme Sdn Bhd - XBRL Agent");
  });
});

describe("CommentBox draft persistence", () => {
  afterEach(() => {
    sessionStorage.clear();
  });

  it("clears the saved draft when submitting unmounts the box immediately", async () => {
    function Wrapper() {
      const [open, setOpen] = useState(true);
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>Reopen</button>
          {open && (
            <CommentBox
              draftKey="test-comment-draft"
              onAdd={async () => {
                setOpen(false);
              }}
            />
          )}
        </>
      );
    }

    const { getByLabelText, getByText } = render(<Wrapper />);
    fireEvent.change(getByLabelText("Comment for the agent"), { target: { value: "Wrong sign" } });
    expect(sessionStorage.getItem("test-comment-draft")).toContain("Wrong sign");

    fireEvent.click(getByText("Add comment"));
    await waitFor(() => expect(sessionStorage.getItem("test-comment-draft")).toBeNull());

    fireEvent.click(getByText("Reopen"));
    expect((getByLabelText("Comment for the agent") as HTMLTextAreaElement).value).toBe("");
  });

  it("preserves scope alongside text when switching targets and returning", async () => {
    const submitted: Array<[string, string]> = [];

    function Wrapper() {
      const [target, setTarget] = useState("line-a");
      return (
        <>
          <button type="button" onClick={() => setTarget("line-a")}>Line A</button>
          <button type="button" onClick={() => setTarget("line-b")}>Line B</button>
          <CommentBox
            scoped
            draftKey={`draft:${target}`}
            onAdd={async (text, scope) => {
              submitted.push([text, scope]);
            }}
          />
        </>
      );
    }

    const { getByLabelText, getByText } = render(<Wrapper />);
    fireEvent.change(getByLabelText("Comment for the agent"), { target: { value: "Applies to company" } });
    fireEvent.click(getByText("Company"));

    fireEvent.click(getByText("Line B"));
    expect((getByLabelText("Comment for the agent") as HTMLTextAreaElement).value).toBe("");

    fireEvent.click(getByText("Line A"));
    expect((getByLabelText("Comment for the agent") as HTMLTextAreaElement).value).toBe("Applies to company");

    fireEvent.click(getByText("Add comment"));
    await waitFor(() => expect(submitted).toEqual([["Applies to company", "company"]]));
  });

  it("does not erase another target's draft if an earlier submission finishes after switching", async () => {
    let finishFirst: (() => void) | undefined;

    function Wrapper() {
      const [target, setTarget] = useState("line-a");
      return (
        <>
          <button type="button" onClick={() => setTarget("line-b")}>Line B</button>
          <CommentBox
            draftKey={`draft:${target}`}
            onAdd={() => new Promise<void>((resolve) => { finishFirst = resolve; })}
          />
        </>
      );
    }

    sessionStorage.setItem("draft:line-b", JSON.stringify({ text: "Keep line B draft", scope: "figure" }));

    const { getByLabelText, getByText } = render(<Wrapper />);
    fireEvent.change(getByLabelText("Comment for the agent"), { target: { value: "Submit line A" } });
    fireEvent.click(getByText("Add comment"));

    fireEvent.click(getByText("Line B"));
    expect((getByLabelText("Comment for the agent") as HTMLTextAreaElement).value).toBe("Keep line B draft");

    finishFirst?.();
    await waitFor(() => expect(sessionStorage.getItem("draft:line-a")).toBeNull());
    expect((getByLabelText("Comment for the agent") as HTMLTextAreaElement).value).toBe("Keep line B draft");
    expect(sessionStorage.getItem("draft:line-b")).toContain("Keep line B draft");
  });

  it("keeps newer typing on the same target when a delayed earlier save completes", async () => {
    let finishFirst: (() => void) | undefined;

    const { getByLabelText, getByText } = render(
      <CommentBox
        draftKey="xbrl-comment:1:fig:u1:CY"
        onAdd={() => new Promise<void>((resolve) => { finishFirst = resolve; })}
      />,
    );

    const box = getByLabelText("Comment for the agent") as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "First draft A" } });
    fireEvent.click(getByText("Add comment"));

    // User keeps typing newer text while save A is still in flight.
    fireEvent.change(box, { target: { value: "Newer draft B" } });
    finishFirst?.();

    await waitFor(() => expect((getByText("Add comment") as HTMLButtonElement).disabled).toBe(false));
    expect(box.value).toBe("Newer draft B");
    expect(sessionStorage.getItem("xbrl-comment:1:fig:u1:CY")).toContain("Newer draft B");
  });

  it("isolates drafts per signed-in user and clears them on sign-out", () => {
    function Wrapper() {
      const [user, setUser] = useState("aina@firm.my");
      return (
        <DraftUser.Provider value={user}>
          <button type="button" onClick={() => setUser("budi@firm.my")}>Switch user</button>
          <CommentBox draftKey="xbrl-comment:1:fig:u1:CY" onAdd={async () => {}} />
        </DraftUser.Provider>
      );
    }

    const { getByLabelText, getByText } = render(<Wrapper />);
    const box = getByLabelText("Comment for the agent") as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "Aina private note" } });

    fireEvent.click(getByText("Switch user"));
    expect(box.value).toBe("");

    clearCommentDrafts();
    expect(sessionStorage.length).toBe(0);
  });

  it("keeps separate drafts for empty cells in different periods on the same row", () => {
    const emptyRow = { ...sofp.rows[0], cells: {} };
    const common = {
      runId: 1,
      statement: sofp,
      busy: false,
      changed: new Set<string>(),
      fields: [],
      agentComments: [],
      onChanged: async () => {},
      onSelect: () => {},
      onComment: async () => {},
    };

    const { getByLabelText, rerender } = render(
      <FigureDetail {...common} row={emptyRow} column={sofp.columns[0]} />,
    );
    fireEvent.change(getByLabelText("Comment for the agent"), { target: { value: "CY missing amount" } });

    rerender(<FigureDetail {...common} row={emptyRow} column={sofp.columns[1]} />);
    expect((getByLabelText("Comment for the agent") as HTMLTextAreaElement).value).toBe("");

    fireEvent.change(getByLabelText("Comment for the agent"), { target: { value: "PY missing amount" } });
    rerender(<FigureDetail {...common} row={emptyRow} column={sofp.columns[0]} />);
    expect((getByLabelText("Comment for the agent") as HTMLTextAreaElement).value).toBe("CY missing amount");
  });

  it("still clears the textarea after submit when sessionStorage throws", async () => {
    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    try {
      const { getByLabelText, getByText } = render(
        <CommentBox draftKey="xbrl-comment:1:fig:u1:CY" onAdd={async () => {}} />,
      );
      const box = getByLabelText("Comment for the agent") as HTMLTextAreaElement;
      fireEvent.change(box, { target: { value: "Blocked storage comment" } });
      fireEvent.click(getByText("Add comment"));
      await waitFor(() => expect(box.value).toBe(""));
    } finally {
      spy.mockRestore();
    }
  });
});

describe("hidden-tab polling and alerts", () => {
  const originalHidden = Object.getOwnPropertyDescriptor(document, "hidden");

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    if (originalHidden) Object.defineProperty(document, "hidden", originalHidden);
    document.title = "XBRL Agent";
  });

  it.each(["finished", "answered while hidden", "answered before return"])(
    "refreshes hidden-tab alerts when work is %s", async (scenario) => {
    vi.useFakeTimers({ shouldAdvanceTime: false });
    document.title = "Seri Maju - XBRL Agent";
    let status: "extracting" | "in_review" | "needs_answer" = "extracting";
    const fetch = mockFetch({
      "GET /api/runs/1": () => ({ body: { run: runDetail({ status }) } }),
      "GET /api/runs/1/statements/SOFP": { body: sofp },
      "GET /api/runs/1/checks": { body: { checks } },
      "GET /api/runs/1/needs-you": { body: needs },
      "GET /api/runs/1/comments": { body: { comments: [] } },
      "GET /api/runs/1/rounds": { body: { rounds: [round()], accept_all: { round_id: null, comment_ids: [] } } },
      "GET /api/runs/1/rounds/2": { body: { round: round(), report } },
      "GET /api/runs/1/events": { body: { events: [], last_id: 0, has_more: false } },
      "GET /api/runs/1/question": () => ({ body: { question: status === "needs_answer" ? { id: 1, status: "open" } : null } }),
      "GET /api/runs/1/questions": { body: { questions: [] } },
    });

    function HiddenRunHarness() {
      const data = useRunData(1, "SOFP", "report");
      const busy = data.run !== null && (data.run.status === "extracting" || data.run.status === "needs_answer");
      useRunAlerts(data.run, busy, Boolean(data.question));
      return data.question ? <p>Pending question</p> : null;
    }

    Object.defineProperty(document, "hidden", { value: true, configurable: true });
    const view = render(<HiddenRunHarness />);
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    status = scenario === "finished" ? "in_review" : "needs_answer";
    await act(async () => {
      await vi.advanceTimersByTimeAsync(HIDDEN_POLL_MS);
    });
    if (scenario === "finished") {
      expect(document.title).toBe("In review - Seri Maju - XBRL Agent");
    } else {
      expect(document.title).toBe("Review required - Seri Maju - XBRL Agent");
      expect(view.getByText("Pending question")).toBeInTheDocument();
      status = "extracting";
      if (scenario === "answered while hidden") {
        await act(async () => { await vi.advanceTimersByTimeAsync(HIDDEN_POLL_MS); });
        expect(document.title).toBe("Seri Maju - XBRL Agent");
        expect(view.queryByText("Pending question")).toBeNull();
      }
    }
    expect(fetch.mock.calls.filter(([u]) => u === "/api/runs/1").length).toBeGreaterThanOrEqual(2);

    Object.defineProperty(document, "hidden", { value: false, configurable: true });
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(view.queryByText("Pending question")).toBeNull();
    expect(document.title).toBe("Seri Maju - XBRL Agent");
  });
});
